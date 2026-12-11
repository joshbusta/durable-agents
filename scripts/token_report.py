"""Durable vs naive tokens/$ for one run, from the LLM ledger: `make token-report`.

    uv run python scripts/token_report.py [--ledger data/llm_calls.devin.jsonl] [--run-id devin-emr-7] [--baseline-dir data/naive] [--json]

The logic lives in src/token_report.py (also behind GET /tokens); `summarize` is re-exported here.
"""

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from dotenv import load_dotenv

from src.token_report import baseline_lines, default_ledger_path, headline, summarize

__all__ = ["main", "render", "summarize"]

HEADER = f"{'':22}{'calls':>7}{'prompt':>10}{'completion':>12}{'usd':>12}{'replayed':>10}{'re-run':>8}{'boots':>7}"


def _row(label: str, t: dict) -> str:
    return (
        f"{label:22}{t['calls']:>7}{t['prompt_tokens']:>10}{t['completion_tokens']:>12}{t['usd']:>12.6f}"
        f"{t['replayed']:>10}{t['rerun']:>8}{t['boots']:>7}"
    )


def render(s: dict) -> str:
    return "\n".join(
        [
            f"run {s['run_id'] or '(none in ledger)'}",
            HEADER,
            _row("durable (resume)", s["durable"]),
            _row("naive (full restart)", s["naive"]),
            *baseline_lines(s),
            "",
            headline(s),
            f"Durable resume: {s['claim']}.",
        ]
    )


def main(argv: list[str] | None = None) -> int:
    load_dotenv(Path.cwd() / ".env", override=False)
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--ledger", default=None, help="LLM ledger JSONL (default: $LLM_LEDGER_PATH)")
    ap.add_argument("--run-id", default=None, help="run to report (default: newest durable run in the ledger)")
    ap.add_argument(
        "--baseline-dir", default=None, help="baseline_run --data-dir (default: $BASELINE_DATA_DIR or data/naive)"
    )
    ap.add_argument("--json", action="store_true", help="print summarize() as JSON")
    args = ap.parse_args(argv)
    s = summarize(args.ledger or default_ledger_path(), args.run_id, args.baseline_dir)
    print(json.dumps(s, indent=2) if args.json else render(s))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
