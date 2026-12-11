"""Durable vs. naive tokens/$ report from the LLM ledger: `make token-report`.

    uv run python scripts/token_report.py --ledger data/llm_calls.devin.jsonl \
        [--app-log logs/app.log] [--baseline-log logs/baseline.log] [--run-id devin-emr-7] [--json]
"""

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from dotenv import load_dotenv

from src.llm_ledger.report import default_ledger_path, summarize

HEADER = f"{'':24}{'calls':>7}{'prompt':>10}{'completion':>12}{'usd':>12}{'replayed':>10}{'re-run':>8}"


def _row(label: str, t: dict) -> str:
    def n(v):
        return "-" if v is None else str(v)

    return (
        f"{label:24}{t['calls']:>7}{t['prompt_tokens']:>10}{t['completion_tokens']:>12}{t['usd']:>12.6f}"
        f"{n(t.get('replayed', '')):>10}{n(t.get('rerun', '')):>8}"
    )


def render(s: dict) -> str:
    out = [HEADER]
    for label, side in (("durable (resume)", s["durable"]), ("naive (full restart)", s["naive"])):
        out.append(_row(label, side))
        out += [_row(f"  {name}", {**seg, "replayed": "", "rerun": ""}) for name, seg in side["segments"].items()]
    if s["saved"]:
        out.append(_row("saved by durability", {**s["saved"], "replayed": "", "rerun": ""}))
    else:
        out.append("saved by durability     n/a: needs both durable:* and baseline:* segments in the ledger")
    out.append(f"\nDurable resume: {s['claim']}.")
    return "\n".join(out)


def main(argv: list[str] | None = None) -> int:
    load_dotenv(Path.cwd() / ".env", override=False)
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--ledger", default=None, help="LLM ledger JSONL (default: $LLM_LEDGER_PATH)")
    ap.add_argument("--app-log", default=None, help="durable app log, appended across restarts")
    ap.add_argument("--baseline-log", default=None, help="output of scripts/baseline_run.py")
    ap.add_argument("--run-id", default=None, help="count only this run's tool markers in --app-log")
    ap.add_argument("--json", action="store_true", help="print summarize() as JSON")
    args = ap.parse_args(argv)
    s = summarize(args.ledger or default_ledger_path(), args.app_log, args.baseline_log, args.run_id)
    print(json.dumps(s, indent=2) if args.json else render(s))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
