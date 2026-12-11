"""Plan B (T-26): publish one run's LLM ledger to Nasiko as a flow.

    NASIKO_URL=https://<nasiko> NASIKO_TOKEN=<token> uv run python scripts/publish_nasiko.py --run-id cc-emr-7 [--ledger PATH] [--dry-run]

NASIKO_URL and NASIKO_TOKEN come from the environment only (never ~/.nasiko/config.json, never .env). --dry-run
prints the exact requests and sends nothing. Logic: src/nasiko_publish.py.
"""

import argparse
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import httpx

from src.nasiko_publish import PublishError, make_client, plan, publish, render
from src.token_report import default_ledger_path, read_records


def main(argv: list[str] | None = None, transport: httpx.BaseTransport | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--run-id", required=True)
    ap.add_argument("--ledger", default=None, help="default: $LLM_LEDGER_PATH or data/llm_calls.<AGENT_ID>.jsonl")
    ap.add_argument("--dry-run", action="store_true", help="print the requests, send nothing")
    args = ap.parse_args(argv)
    ledger = args.ledger or default_ledger_path()
    try:
        requests = plan(read_records(ledger), args.run_id)
    except ValueError as e:
        print(f"{e} (ledger {ledger})", file=sys.stderr)
        return 1
    url = os.environ.get("NASIKO_URL", "").strip()
    if args.dry_run:
        print(render(requests, url.rstrip("/") or "$NASIKO_URL"))
        print(f"dry run: {len(requests) + 1} requests, nothing sent")
        return 0
    token = os.environ.get("NASIKO_TOKEN", "").strip()
    missing = [n for n, v in (("NASIKO_URL", url), ("NASIKO_TOKEN", token)) if not v]
    if missing:
        print(f"{' and '.join(missing)} not set: export them (read from the environment only).", file=sys.stderr)
        return 2
    try:
        with make_client(url, token, transport) as client:
            publish(client, requests)
    except (PublishError, httpx.HTTPError) as e:
        print(f"publish failed: {type(e).__name__}: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
