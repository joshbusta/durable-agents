"""Durable vs. naive token report (T-10): `summarize()` backs `token_report.py` and the worker's `/tokens`.

Read-only. Inputs:
  - the LLM ledger written by the T-05 proxy: JSONL `{seq, ts, mode, model, prompt_tokens,
    completion_tokens, segment}`. Segments starting with `durable` are the durable run
    (`durable:pre-crash`, `durable:post-restart`); segments starting with `baseline` are the naive
    full restart (`baseline:run1`, `baseline:run2`).
  - optionally, app logs with the `>>> TOOL <name> START|COMPLETE run=<id> [entry=<id>]` markers.
    A process start (`>>> APP START` / `>>> BASELINE START`) begins a new "life". A step completed
    in an earlier life and never started again was replayed; a step started again in a later life re-ran.
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path

CLAIM = "no completed step is re-billed; only the interrupted step re-runs"
_TOOL_RE = re.compile(r">>> TOOL (\w+) (START|COMPLETE) run=(\S+)(?: entry=(\S+))?")
_LIFE_RE = re.compile(r">>> (?:APP|BASELINE) START\b")


def default_ledger_path() -> str:
    return os.environ.get("LLM_LEDGER_PATH") or f"data/llm_calls.{os.environ.get('AGENT_ID') or 'local'}.jsonl"


def read_ledger(path: str | os.PathLike[str]) -> list[dict]:
    p = Path(path)
    if not p.exists():
        return []
    lines = []
    for raw in p.read_text().splitlines():
        try:
            line = json.loads(raw)
        except json.JSONDecodeError:
            continue  # torn line from a crash
        if isinstance(line, dict):
            lines.append(line)
    return lines


def _prices() -> tuple[float, float]:
    return float(os.environ.get("PRICE_IN_PER_MTOK", "0.15")), float(os.environ.get("PRICE_OUT_PER_MTOK", "0.60"))


def _totals(lines: list[dict], price_in: float, price_out: float) -> dict:
    prompt = sum(int(x.get("prompt_tokens") or 0) for x in lines)
    completion = sum(int(x.get("completion_tokens") or 0) for x in lines)
    return {
        "calls": len(lines),
        "prompt_tokens": prompt,
        "completion_tokens": completion,
        "usd": round((prompt * price_in + completion * price_out) / 1_000_000, 6),
    }


def tool_counts(log_text: str, run_id: str | None = None) -> dict:
    """Tool executions from one app log (appended across restarts): executed, replayed, re-run."""
    lives: list[list[tuple[str, tuple[str, str | None]]]] = [[]]
    for line in log_text.splitlines():
        if _LIFE_RE.search(line):
            if lives[-1]:
                lives.append([])
            continue
        m = _TOOL_RE.search(line)
        if m and (run_id is None or m.group(3) == run_id):
            lives[-1].append((m.group(2), (m.group(1), m.group(4))))

    started_per_life = [{step for phase, step in life if phase == "START"} for life in lives]
    completed_per_life = [{step for phase, step in life if phase == "COMPLETE"} for life in lives]
    executed = sum(1 for life in lives for phase, _ in life if phase == "START")
    replayed: set = set()
    rerun = 0
    for i in range(1, len(lives)):
        earlier_started = set().union(*started_per_life[:i])
        earlier_completed = set().union(*completed_per_life[:i])
        rerun += len(started_per_life[i] & earlier_started)
        replayed |= earlier_completed - set().union(*started_per_life[i:])
    if len(lives) == 1:
        replayed = set()
    return {"executed": executed, "replayed": len(replayed), "rerun": rerun}


def _side(lines: list[dict], prefix: str, log_path, run_id, price_in, price_out) -> dict:
    mine = [x for x in lines if str(x.get("segment", "")).startswith(prefix)]
    side = _totals(mine, price_in, price_out)
    counts = {"replayed": None, "rerun": None}
    if log_path and Path(log_path).exists():
        c = tool_counts(Path(log_path).read_text(), run_id)
        counts = {"replayed": c["replayed"], "rerun": c["rerun"]}
    side.update(counts)
    segments: dict[str, list[dict]] = {}
    for x in mine:
        segments.setdefault(str(x["segment"]), []).append(x)
    side["segments"] = {name: _totals(seg, price_in, price_out) for name, seg in segments.items()}
    return side


def summarize(
    ledger_path: str | os.PathLike[str] | None = None,
    app_log_path: str | os.PathLike[str] | None = None,
    baseline_log_path: str | os.PathLike[str] | None = None,
    run_id: str | None = None,
) -> dict:
    """`{durable, naive, saved, claim}`; saved is None until both sides have calls; durable/naive are `{calls, prompt_tokens, completion_tokens, usd,
    replayed, rerun, segments}` (replayed/rerun are None without the matching log)."""
    price_in, price_out = _prices()
    lines = read_ledger(ledger_path or default_ledger_path())
    durable = _side(lines, "durable", app_log_path, run_id, price_in, price_out)
    naive = _side(lines, "baseline", baseline_log_path, None, price_in, price_out)
    saved = None  # only meaningful once both the durable and the naive run are in the ledger
    if durable["calls"] and naive["calls"]:
        saved = {k: round(naive[k] - durable[k], 6) for k in ("calls", "prompt_tokens", "completion_tokens", "usd")}
    return {"durable": durable, "naive": naive, "saved": saved, "claim": CLAIM}
