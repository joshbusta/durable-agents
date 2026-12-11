"""Read-only pre-demo check (T-27): `make preflight`. Prints PASS/FAIL per check; exit 1 if any fails.

    uv run python scripts/preflight.py [--data-dir data] [--worker URL] [--proxy URL] [--dashboard URL] [--run-id emr-42]

Checks: worker /health, LLM proxy up, ledger path writable, demo graph seeded, EMR mode = up, emr-42 not
already used (GET /runs/emr-42 on the worker), dashboard reachable, NASIKO_URL reachable.
Only GET requests, no file is created or changed. Demo values are the defaults (AGENTS.md "Runtime isolation"),
and .env is not read (it holds cc's values), like `make demo-reset`.

The graph: while the worker is up it holds data/memory.rl (one connection per .rl file), so the check can only
see that the file is there; with the worker down it opens the file and counts the seeded chart nodes.
"""

from __future__ import annotations

import argparse
import os
import sys
from collections.abc import Callable
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import httpx

DEMO_RUN_ID = "emr-42"
DEMO_AGENT_ID = "demo"
HEALTH_TIMEOUT = 1.0  # the dashboard's rule: no answer within 1 s = worker down
TIMEOUT = 3.0

Check = tuple[bool, str, str]  # (ok, name, detail)


def _get(client: httpx.Client, url: str, timeout: float = TIMEOUT) -> httpx.Response | str:
    try:
        return client.get(url, timeout=timeout)
    except httpx.HTTPError as e:
        return f"unreachable ({type(e).__name__})"


def check_worker(client: httpx.Client, worker: str) -> tuple[Check, bool]:
    r = _get(client, f"{worker}/health", HEALTH_TIMEOUT)
    if isinstance(r, str) or r.status_code != 200:
        return (False, "worker /health", f"{worker}: {r if isinstance(r, str) else r.status_code}"), False
    body = r.json()
    return (True, "worker /health", f"{worker}: agent_id={body.get('agent_id')} pid={body.get('pid')}"), True


def check_proxy(client: httpx.Client, proxy: str) -> tuple[Check, dict]:
    r = _get(client, f"{proxy}/health")
    if isinstance(r, str) or r.status_code != 200:
        return (False, "LLM proxy up", f"{proxy}: {r if isinstance(r, str) else r.status_code}"), {}
    body = r.json()
    return (True, "LLM proxy up", f"{proxy}: mode={body.get('mode')} calls={body.get('calls')}"), body


def check_ledger(ledger: Path, proxy_health: dict) -> Check:
    reported = proxy_health.get("ledger")
    if reported and Path(reported).resolve() != ledger.resolve():
        return False, "ledger path writable", f"the proxy writes {reported}, the demo reads {ledger}"
    target = ledger if ledger.exists() else ledger.parent
    if not target.exists():
        return False, "ledger path writable", f"{ledger.parent} does not exist"
    if not os.access(target, os.W_OK):
        return False, "ledger path writable", f"{target} is not writable"
    return True, "ledger path writable", f"{ledger}" + ("" if ledger.exists() else " (created on the first call)")


def check_graph(graph: Path, worker_up: bool) -> Check:
    if not graph.exists() or graph.stat().st_size == 0:
        return False, "demo graph seeded", f"{graph} missing or empty: make demo-reset"
    if worker_up:
        return True, "demo graph seeded", f"{graph} present (contents not readable while the worker holds it)"
    import relate

    from src.graph.conn import rows

    try:
        conn = relate.connect(str(graph), read_only=True)  # no checkpoint of a crashed worker's changes
        try:
            n = {label: rows(conn, f"MATCH (n:{label}) RETURN count(n) AS n")[0]["n"] for label in ("Patient", "Order")}
        finally:
            conn.close()
    except Exception as e:  # noqa: BLE001 - a locked or unreadable file is a failed check, not a crash
        return False, "demo graph seeded", f"{graph}: {type(e).__name__}: {e}"
    ok = all(n.values())
    return (
        ok,
        "demo graph seeded",
        f"{graph}: Patient={n['Patient']} Order={n['Order']}" + ("" if ok else ": make demo-reset"),
    )


def check_emr_mode(client: httpx.Client, worker: str, worker_up: bool, mode_file: Path) -> Check:
    if worker_up:
        r = _get(client, f"{worker}/emr/mode")
        if isinstance(r, str) or r.status_code != 200:
            return False, "EMR mode = up", f"GET /emr/mode: {r if isinstance(r, str) else r.status_code}"
        mode, source = r.json().get("mode"), "worker"
    elif mode_file.exists():
        mode, source = mode_file.read_text().strip() or "up", str(mode_file)
    else:
        mode, source = "up", f"{mode_file} absent, worker default"
    return mode == "up", "EMR mode = up", f"{mode} ({source})"


def check_run_unused(client: httpx.Client, worker: str, worker_up: bool, run_id: str) -> Check:
    name = f"{run_id} not already used"
    if not worker_up:
        return False, name, "cannot check: the worker is down (start it, then re-run preflight)"
    r = _get(client, f"{worker}/runs/{run_id}")
    if isinstance(r, str) or r.status_code != 200:
        return False, name, f"GET /runs/{run_id}: {r if isinstance(r, str) else r.status_code}"
    status = r.json().get("status")
    if status == "NOT_FOUND":
        return True, name, "NOT_FOUND"
    return False, name, f"status {status}: purge it (make demo-reset ARGS=--purge-command)"


def check_dashboard(client: httpx.Client, dashboard: str) -> Check:
    r = _get(client, f"{dashboard}/")
    ok = not isinstance(r, str) and r.status_code == 200
    return ok, "dashboard reachable", f"{dashboard}: {r if isinstance(r, str) else r.status_code}"


def check_nasiko(client: httpx.Client, url: str) -> Check:
    if not url:
        return False, "NASIKO_URL reachable", "NASIKO_URL not set"
    r = _get(client, url)
    if isinstance(r, str):
        return False, "NASIKO_URL reachable", f"{url}: {r}"
    return True, "NASIKO_URL reachable", f"{url}: HTTP {r.status_code}"


def run_checks(
    client: httpx.Client, data_dir: Path, worker: str, proxy: str, dashboard: str, nasiko: str, run_id: str
) -> list[Check]:
    worker_check, up = check_worker(client, worker)
    proxy_check, proxy_health = check_proxy(client, proxy)
    return [
        worker_check,
        proxy_check,
        check_ledger(data_dir / "llm_calls.jsonl", proxy_health),
        check_graph(data_dir / "memory.rl", up),
        check_emr_mode(client, worker, up, data_dir / f"emr_mode.{DEMO_AGENT_ID}"),
        check_run_unused(client, worker, up, run_id),
        check_dashboard(client, dashboard),
        check_nasiko(client, nasiko),
    ]


def main(
    argv: list[str] | None = None, transport: httpx.BaseTransport | None = None, say: Callable[[str], None] = print
) -> int:
    p = argparse.ArgumentParser(description="Read-only pre-demo check (T-27)")
    p.add_argument("--data-dir", type=Path, default=Path("data"))
    p.add_argument("--worker", default="http://localhost:8000")
    p.add_argument("--proxy", default="http://localhost:8010")
    p.add_argument("--dashboard", default="http://localhost:8020")
    p.add_argument("--run-id", default=DEMO_RUN_ID)
    args = p.parse_args(argv)
    nasiko = os.environ.get("NASIKO_URL", "").strip().rstrip("/")
    with httpx.Client(transport=transport, follow_redirects=False) as client:
        checks = run_checks(
            client,
            args.data_dir,
            args.worker.rstrip("/"),
            args.proxy.rstrip("/"),
            args.dashboard.rstrip("/"),
            nasiko,
            args.run_id,
        )
    for ok, name, detail in checks:
        say(f"{'PASS' if ok else 'FAIL'}  {name:<24} {detail}")
    failed = sum(1 for ok, _, _ in checks if not ok)
    say(f"\n{len(checks) - failed}/{len(checks)} passed" + (f", {failed} FAILED" if failed else ": ready"))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
