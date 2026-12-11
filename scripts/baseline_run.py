"""Naive full-restart baseline (T-10b): the same agent, tools and LLM requests, no durability.

    uv run python scripts/baseline_run.py --run-id cc-emr-<n> [--kill-after 2] [--replace] | tee -a logs/baseline.log

Use the SAME run ID as the durable run: the prompts then hash the same, and `token_report --run-id`
compares both sides. Needs the LLM proxy (`make llm-proxy`) and LLM_BASE_URL (the proxy root). Steps:
  1. Fresh, seeded data files of its own (`--data-dir`, default data/naive/), so it never touches the
     worker's .rl / EMR files and its first write_entry calls see the same state as the durable run's.
  2. run1: a child that kills itself at CRASH_AT (kill_after seconds into the slow point).
  3. run2: a fresh child from zero with no checkpoint: every LLM call is paid again.
Each child is its own boot: `configure_llm_routing(segment="naive")` (T-05b) points it at
`<root>/c/naive/<agent_id>/<pid>/<boot_id>/v1`, so the proxy writes its ledger lines with segment "naive".
One baseline per run ID (T-10c): it refuses if the ledger already has naive lines for the run. `--replace`
starts a new `baseline_attempt` (the children's boot_id is `naive_boot_id(attempt, n)`, so every ledger
line carries it); the old attempt stays in the append-only ledger and token_report ignores it.
Only after run 2 exits 0 it writes `<data-dir>/baseline_done/<run_id>.<attempt>.json` (temp file + rename):
{run_id, baseline_attempt, finished_at, ledger_records, final_answer_sha256}. token_report uses only an attempt
with such a marker whose ledger_records matches the ledger, so a failed or partial run never counts.
The child drives the Diagrid runner's own activities (call_llm_activity / execute_tool_activity) in a
plain loop, so its prompts and tool calls are byte-for-byte those of the durable run: plain
`agent.kickoff` sends ReAct text with a different prompt and would not be a fair comparison.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
import uuid
from datetime import UTC, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from dotenv import load_dotenv

from src.contracts import naive_boot_id, validate_run_id

DEFAULT_MAX_ITER = 25


def proxy_root() -> str:
    base = os.environ.get("LLM_BASE_URL", "").strip().rstrip("/")
    if not base:
        raise SystemExit("baseline_run needs the LLM proxy: run `make llm-proxy` and set LLM_BASE_URL")
    return base.removesuffix("/v1")


def new_attempt() -> str:
    """Baseline attempt ID: UTC time (sortable) + a random suffix. Process setup, not workflow code."""
    return datetime.now(UTC).strftime("a%Y%m%dT%H%M%SZ-") + uuid.uuid4().hex[:6]


def recorded_attempts(run_id: str) -> set[str | None]:
    """Baseline attempts the ledger already holds for run_id (None = lines from before T-10c)."""
    from src.token_report import default_ledger_path, read_records

    return {
        r.baseline_attempt for r in read_records(default_ledger_path()) if r.segment == "naive" and r.run_id == run_id
    }


def write_done_marker(data_dir: Path, run_id: str, attempt: str, final_answer: str) -> Path:
    """Atomic: write a temp file, fsync, rename. A crash leaves either no marker or a whole one."""
    from src.token_report import default_ledger_path, marker_path, read_records

    count = sum(
        1
        for r in read_records(default_ledger_path())
        if r.segment == "naive" and r.run_id == run_id and r.baseline_attempt == attempt
    )
    marker = marker_path(data_dir, run_id, attempt)
    marker.parent.mkdir(parents=True, exist_ok=True)
    body = {
        "run_id": run_id,
        "baseline_attempt": attempt,
        "finished_at": datetime.now(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z"),
        "ledger_records": count,
        "final_answer_sha256": hashlib.sha256(final_answer.encode("utf-8")).hexdigest(),
    }
    tmp = marker.with_name(f".{marker.name}.{os.getpid()}.tmp")
    with tmp.open("w", encoding="utf-8") as f:
        json.dump(body, f, sort_keys=True)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, marker)
    return marker


def answer_path(data_dir: Path, run_id: str, attempt: str) -> Path:
    """Where run 2 leaves its final answer for the parent (not a marker: no .json suffix)."""
    return Path(data_dir) / "baseline_done" / f".{run_id}.{attempt}.answer"


def prepare_data(data_dir: Path) -> None:
    """Fresh seeded Relate + EMR files under data_dir, exported to the children via RELATE_PATH/EMR_PATH."""
    from src.graph.conn import connect
    from src.graph.seed import seed

    agent = os.environ.get("AGENT_ID") or "local"
    data_dir.mkdir(parents=True, exist_ok=True)
    relate_path, emr_path = data_dir / f"memory.{agent}.rl", data_dir / f"emr.{agent}.json"
    worker_files = {Path(os.environ[k]).resolve() for k in ("RELATE_PATH", "EMR_PATH") if os.environ.get(k)}
    if {relate_path.resolve(), emr_path.resolve()} & worker_files:
        raise SystemExit(
            f"--data-dir {data_dir} holds the worker's RELATE_PATH/EMR_PATH; pick another (default data/naive)"
        )
    for p in (relate_path, emr_path):
        p.unlink(missing_ok=True)
    with connect(str(relate_path)) as conn:
        seed(conn)
    os.environ["RELATE_PATH"], os.environ["EMR_PATH"] = str(relate_path), str(emr_path)
    print(f">>> BASELINE data {relate_path} {emr_path}", flush=True)


def run_loop(agent, run_id: str, max_iterations: int = DEFAULT_MAX_ITER) -> str:
    """The runner's agent_workflow loop without Dapr: same activities, nothing checkpointed."""
    from crewai import Task
    from diagrid.agent.crewai import DaprWorkflowAgentRunner
    from diagrid.agent.crewai.models import (
        CallLlmInput,
        CallLlmOutput,
        ExecuteToolInput,
        ExecuteToolOutput,
        Message,
        MessageRole,
    )
    from diagrid.agent.crewai.workflow import call_llm_activity, execute_tool_activity

    from src.agent import EXPECTED_OUTPUT, task_description

    class _ConfigOnly(DaprWorkflowAgentRunner):
        def __init__(self, agent):  # skip the Dapr runtime / sidecar setup
            self._agent = agent

    cfg = _ConfigOnly(agent)
    cfg._register_agent_tools()
    task = Task(description=task_description(run_id), expected_output=EXPECTED_OUTPUT, agent=agent)
    agent_config, task_config = cfg._get_agent_config(), cfg._get_task_config(task)
    messages = [
        Message(
            role=MessageRole.USER,
            content=f"Please complete the following task:\n\n{task.description}\n\nExpected output: {task.expected_output}",
        )
    ]
    for _ in range(max_iterations):
        out = CallLlmOutput.from_dict(
            call_llm_activity(None, CallLlmInput(agent_config, task_config, messages).to_dict())
        )
        if out.error:
            raise RuntimeError(out.error)
        messages.append(out.message)
        if out.is_final:
            return out.message.content or ""
        for tc in out.message.tool_calls:
            tool_in = ExecuteToolInput(tool_call=tc, agent_role=agent_config.role, session_id=run_id)
            tr = ExecuteToolOutput.from_dict(execute_tool_activity(None, tool_in.to_dict())).tool_result
            content = f"Error: {tr.error}" if tr.error else ("" if tr.result is None else str(tr.result))
            messages.append(
                Message(role=MessageRole.TOOL, content=content, tool_call_id=tr.tool_call_id, name=tr.tool_name)
            )
    raise RuntimeError(f"no final answer after {max_iterations} LLM calls")


def child(run_id: str, kill_after: int, attempt: str | None = None, n: int = 1, answer_file: str | None = None) -> int:
    from src.agent import build_agent, configure_llm_routing
    from src.crash import crash_target, note_self_kill

    print(
        f">>> BASELINE START pid={os.getpid()} run={run_id} attempt={attempt} child={n} crash_at={crash_target()}",
        flush=True,
    )
    configure_llm_routing(segment="naive")  # ledger lines: segment "naive" (T-05b)
    if attempt and os.environ.get("LLM_BASE_URL"):
        from src.llm_ledger.caller import caller_base_url

        # same route, boot_id = <attempt>__r<n>: the proxy's LedgerRecord then carries baseline_attempt (T-10c)
        os.environ["OPENAI_BASE_URL"] = caller_base_url(
            os.environ["LLM_BASE_URL"], "naive", boot=naive_boot_id(attempt, n)
        )
        print(f">>> BASELINE routed through {os.environ['OPENAI_BASE_URL']}", flush=True)
    note_self_kill(kill_after)
    result = run_loop(build_agent(), run_id, int(os.environ.get("AGENT_MAX_ITER", str(DEFAULT_MAX_ITER))))
    if answer_file:
        Path(answer_file).parent.mkdir(parents=True, exist_ok=True)
        Path(answer_file).write_text(result, encoding="utf-8")
    print(f">>> BASELINE RUN {run_id} COMPLETED\n{result}", flush=True)
    return 0


def _spawn(run_id: str, kill_after: int, attempt: str, n: int, answer_file: Path | None = None) -> int:
    cmd = [
        sys.executable,
        str(Path(__file__).resolve()),
        "--child",
        "--run-id",
        run_id,
        "--kill-after",
        str(kill_after),
        "--attempt",
        attempt,
        "--n",
        str(n),
    ] + (["--answer-file", str(answer_file)] if answer_file else [])
    return subprocess.run(cmd, check=False).returncode


def main(argv: list[str] | None = None) -> int:
    load_dotenv(Path.cwd() / ".env", override=False)
    ap = argparse.ArgumentParser(description="Naive full-restart baseline run")
    ap.add_argument("--run-id", required=True, help="the durable run's ID, e.g. cc-emr-<n>")
    ap.add_argument("--kill-after", type=int, default=2, help="seconds into the CRASH_AT slow point to crash run1")
    ap.add_argument(
        "--data-dir",
        default=None,
        help="the baseline's own Relate/EMR files (recreated) + done-markers (default: $BASELINE_DATA_DIR or data/naive)",
    )
    ap.add_argument(
        "--replace",
        action="store_true",
        help="run a new baseline attempt; the recorded one is ignored by token_report, not deleted",
    )
    ap.add_argument("--child", action="store_true", help=argparse.SUPPRESS)
    ap.add_argument("--attempt", default=None, help=argparse.SUPPRESS)
    ap.add_argument("--n", type=int, default=1, help=argparse.SUPPRESS)
    ap.add_argument("--answer-file", default=None, help=argparse.SUPPRESS)
    args = ap.parse_args(argv)
    run_id = validate_run_id(args.run_id)
    if args.child:
        return child(run_id, args.kill_after, args.attempt, args.n, args.answer_file)

    proxy_root()
    previous = recorded_attempts(run_id)
    if previous and not args.replace:
        print(f"baseline already recorded for {run_id}; use --replace to discard it and re-run", file=sys.stderr)
        return 3
    attempt = new_attempt()
    print(
        f">>> BASELINE attempt {attempt} for {run_id}"
        + (f" (replaces {len(previous)} recorded attempt(s); ledger kept)" if previous else ""),
        flush=True,
    )
    from src.token_report import default_baseline_dir

    data_dir = Path(args.data_dir or default_baseline_dir())
    prepare_data(data_dir)
    code1 = _spawn(run_id, args.kill_after, attempt, 1)
    if code1 == 0:
        print(">>> BASELINE warning: run1 finished without crashing (is CRASH_AT set?)", flush=True)
    else:
        print(f">>> BASELINE run1 crashed (exit {code1}); restarting from zero", flush=True)
    answer = answer_path(data_dir, run_id, attempt)
    answer.parent.mkdir(parents=True, exist_ok=True)
    code2 = _spawn(run_id, 0, attempt, 2, answer)
    print(f">>> BASELINE run2 exit {code2}", flush=True)
    if code2 != 0 or not answer.exists():
        print(f">>> BASELINE attempt {attempt} INCOMPLETE: no done-marker, token_report ignores it", flush=True)
        return code2 or 1
    marker = write_done_marker(data_dir, run_id, attempt, answer.read_text(encoding="utf-8"))
    answer.unlink(missing_ok=True)
    print(f">>> BASELINE attempt {attempt} complete: {marker}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
