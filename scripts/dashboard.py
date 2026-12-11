"""Run the demo dashboard (T-15): `make dashboard ARGS="--run-id devin-emr-<n>"`.

A separate process on $CHAOS_PORT. HTTP client of the worker API (§5b) only.
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from dotenv import load_dotenv


def main(argv: list[str] | None = None) -> None:
    load_dotenv(Path.cwd() / ".env", override=False)
    sup_port = os.environ.get("SUPERVISOR_PORT", "").strip()
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--run-id", required=True, help="the workflow instance ID to drive, e.g. devin-emr-<n>")
    p.add_argument("--worker", default=f"http://localhost:{os.environ.get('APP_PORT', '8001')}")
    p.add_argument(
        "--supervisor",
        default=f"http://localhost:{sup_port}" if sup_port else None,
        help="optional supervisor (T-18); ignored if unreachable",
    )
    p.add_argument("--port", type=int, default=int(os.environ.get("CHAOS_PORT", "8021")))
    args = p.parse_args(argv)

    import uvicorn

    from src.dashboard.app import create_app

    app = create_app(args.worker, args.run_id, args.supervisor)
    print(f">>> DASHBOARD http://localhost:{args.port} → worker {args.worker} run {args.run_id}", flush=True)
    uvicorn.run(app, host="127.0.0.1", port=args.port, log_level="warning")


if __name__ == "__main__":
    main()
