"""Reset the demo (human only, instance emr-42): back up and recreate the demo graph, EMR and ledger.

Usage: make demo-reset   (or: uv run python scripts/demo_reset.py [--data-dir data] [--port 8000] [--dry-run])
       make demo-reset ARGS=--purge-command   prints only the emr-42 purge command, changes nothing

Order (emr-42 must be purged BEFORE the reset): a pending emr-42 resumes by itself when the worker starts, so
purging it after the reset would let a resumed write land in the fresh EMR. So: worker up on the OLD files ->
purge -> stop the worker -> make demo-reset -> start the worker.

1. Refuses if the demo worker answers http://localhost:<port>/health: it holds the Relate file (one writer).
2. Moves data/memory.rl, data/emr.json and data/llm_calls.jsonl to data/bak-<UTC stamp>-<name> (still
   gitignored), so a rehearsal's emr-42 calls never leak into the demo's token report.
3. Recreates data/emr.json from src/fixtures.py, seeds data/memory.rl, writes "up" to data/emr_mode.demo.
4. Prints the purge command again, as a reminder that emr-42 must already be purged.

Demo values are the defaults on purpose (AGENTS.md "Runtime isolation", dev-emr.demo.yaml); .env holds cc's
values, so it is NOT read here.
"""

from __future__ import annotations

import argparse
import os
import shutil
import sys
from datetime import UTC, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import httpx

DEMO_RUN_ID = "emr-42"
DEMO_AGENT_ID = "demo"
DEMO_PORT = 8000
FILES = ("memory.rl", "emr.json", "llm_calls.jsonl")

PURGE_COMMAND = (
    'uv run python -c "from dapr.ext.workflow import DaprWorkflowClient as C; c = C(); '
    "s = c.get_workflow_state('{run_id}'); print('{run_id}:', s.runtime_status.name if s else 'not found'); "
    "s and s.runtime_status.name in ('RUNNING', 'PENDING', 'SUSPENDED') and c.terminate_workflow('{run_id}'); "
    "s and c.wait_for_workflow_completion('{run_id}', timeout_in_seconds=30); "
    "s and c.purge_workflow('{run_id}', recursive=True); print('{run_id}: purged' if s else '')\""
)


def worker_answers(port: int) -> bool:
    try:
        httpx.get(f"http://localhost:{port}/health", timeout=1.0)
    except httpx.HTTPError:
        return False
    return True


def backup(data_dir: Path, stamp: str, dry_run: bool) -> list[tuple[Path, Path]]:
    moved = []
    for name in FILES:
        src = data_dir / name
        if src.exists():
            dst = data_dir / f"bak-{stamp}-{name}"
            if not dry_run:
                shutil.move(src, dst)
            moved.append((src, dst))
    return moved


def recreate(data_dir: Path) -> str:
    from src.emr_mock import MockEmr
    from src.graph.conn import connect, rows
    from src.graph.seed import seed

    emr = MockEmr(data_dir / "emr.json", mode_file=data_dir / f"emr_mode.{DEMO_AGENT_ID}")
    tmp = emr.mode_file.with_name(emr.mode_file.name + ".tmp")
    tmp.write_text("up\n")
    os.replace(tmp, emr.mode_file)
    with connect(data_dir / "memory.rl") as conn:
        seed(conn)
        counts = rows(conn, "MATCH (n) UNWIND labels(n) AS label RETURN label, count(*) AS n ORDER BY label")
    return (
        f"EMR {emr.path} ({len(emr.all_records())} records, mode {emr.mode().value}); "
        f"graph {data_dir / 'memory.rl'}: " + ", ".join(f"{c['label']}={c['n']}" for c in counts)
    )


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Reset the demo graph, EMR and ledger (T-23)")
    p.add_argument("--data-dir", type=Path, default=Path("data"))
    p.add_argument("--port", type=int, default=DEMO_PORT, help="demo worker port to check (default 8000)")
    p.add_argument("--dry-run", action="store_true", help="show what would move; change nothing")
    p.add_argument("--purge-command", action="store_true", help="print only the emr-42 purge command and exit")
    args = p.parse_args(argv)
    if args.purge_command:
        print(PURGE_COMMAND.format(run_id=DEMO_RUN_ID))
        return 0

    if worker_answers(args.port):
        print(
            f"refusing: the worker answers http://localhost:{args.port}/health and holds "
            f"{args.data_dir / 'memory.rl'} (one writer per .rl file). Stop it (Ctrl-C the make run), then retry."
        )
        return 2
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    for src, dst in backup(args.data_dir, stamp, args.dry_run):
        print(f"{'would move' if args.dry_run else 'moved'} {src} -> {dst}")
    if args.dry_run:
        return 0
    args.data_dir.mkdir(parents=True, exist_ok=True)
    print("recreated " + recreate(args.data_dir))
    print(
        f"\n{DEMO_RUN_ID} must already be purged from Diagrid: a pending run resumes by itself when the worker starts "
        "and would write into these fresh files. If you have not purged it, do NOT start the worker on these files: "
        "start it on the backed-up files, purge, stop it, and run make demo-reset again. Purge command (needs cc's "
        "Diagrid login; run it where the demo worker's Dapr env is set):"
    )
    print("  " + PURGE_COMMAND.format(run_id=DEMO_RUN_ID))
    return 0


if __name__ == "__main__":
    sys.exit(main())
