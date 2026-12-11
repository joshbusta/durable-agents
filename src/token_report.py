"""Durable vs naive LLM cost for one run, from the proxy ledger (`LedgerRecord` lines, T-10b).

Read-only. Diagrid's runner discards token usage, so the ledger is the only token record. A
replayed LLM activity never reaches the proxy, so it has no line. Per run_id and segment:
  - re-run   = a call whose prompt_hash already appeared under an earlier boot_id (billed again)
  - replayed = a first-boot call whose prompt_hash never appears under a later boot_id
               (finished before the crash, billed once, not repeated after the restart)
Backs `GET /tokens` (src/worker_api.py) and `scripts/token_report.py`.
"""

from __future__ import annotations

import json
import os
from collections.abc import Iterable
from pathlib import Path

from pydantic import ValidationError

from src.contracts import LedgerRecord

CLAIM = "no completed step is re-billed; only the interrupted step re-runs"
SEGMENTS = ("durable", "naive")


def default_ledger_path() -> str:
    return os.environ.get("LLM_LEDGER_PATH") or f"data/llm_calls.{os.environ.get('AGENT_ID') or 'local'}.jsonl"


def read_records(path: str | Path) -> list[LedgerRecord]:
    """Every valid line; a torn last line (the proxy died mid-append) or a foreign line is skipped."""
    p = Path(path)
    if not p.exists():
        return []
    out = []
    for line in p.read_text(encoding="utf-8", errors="replace").splitlines():
        if not line.strip():
            continue
        try:
            out.append(LedgerRecord.model_validate(json.loads(line)))
        except (json.JSONDecodeError, ValidationError, TypeError):
            continue
    return out


def side(records: Iterable[LedgerRecord]) -> dict:
    """Totals for one segment of one run, in ts order."""
    recs = sorted(records, key=lambda r: r.ts)
    boots: list[str] = []
    hash_boots: dict[str, set[str]] = {}
    rerun = 0
    for r in recs:
        if r.boot_id not in boots:
            boots.append(r.boot_id)
        seen = hash_boots.setdefault(r.prompt_hash, set())
        if seen - {r.boot_id}:
            rerun += 1
        seen.add(r.boot_id)
    first = boots[0] if boots else None
    replayed = (
        sum(1 for r in recs if r.boot_id == first and hash_boots[r.prompt_hash] == {first}) if len(boots) > 1 else 0
    )
    prompt = sum(r.prompt_tokens for r in recs)
    completion = sum(r.completion_tokens for r in recs)
    return {
        "calls": len(recs),
        "prompt_tokens": prompt,
        "completion_tokens": completion,
        "tokens": prompt + completion,
        "usd": round(sum(r.usd for r in recs), 6),
        "replayed": replayed,
        "rerun": rerun,
        "boots": len(boots),
    }


def _latest_run(records: list[LedgerRecord]) -> str | None:
    """The newest durable run in the ledger (else the newest run of any segment)."""
    for pool in ([r for r in records if r.segment == "durable"], records):
        named = sorted((r for r in pool if r.run_id), key=lambda r: r.ts)
        if named:
            return named[-1].run_id
    return None


def summarize(ledger_path: str | Path | None = None, run_id: str | None = None) -> dict:
    """`{run_id, durable, naive, saved, claim}`; each side `{calls, prompt_tokens, completion_tokens,
    tokens, usd, replayed, rerun, boots}`. `saved` (naive minus durable) is None until both sides have
    calls. `run_id=None` picks the newest durable run in the ledger."""
    records = read_records(ledger_path or default_ledger_path())
    run_id = run_id or _latest_run(records)
    mine = [r for r in records if r.run_id == run_id] if run_id else []
    sides = {seg: side(r for r in mine if r.segment == seg) for seg in SEGMENTS}
    durable, naive = sides["durable"], sides["naive"]
    saved = None
    if durable["calls"] and naive["calls"]:
        tokens = naive["tokens"] - durable["tokens"]
        saved = {
            "calls": naive["calls"] - durable["calls"],
            "tokens": tokens,
            "usd": round(naive["usd"] - durable["usd"], 6),
            "pct": round(100 * tokens / naive["tokens"], 1) if naive["tokens"] else 0.0,
        }
    return {"run_id": run_id, "durable": durable, "naive": naive, "saved": saved, "claim": CLAIM}


def headline(s: dict) -> str:
    """`Durable resume: X calls / Y tokens / $Z. Naive restart: ... Saved: N tokens ($M, P%).`"""

    def part(t: dict) -> str:
        return f"{t['calls']} calls / {t['tokens']:,} tokens / ${t['usd']:.4f}"

    saved = s["saved"]
    tail = (
        f"Saved: {saved['tokens']:,} tokens (${saved['usd']:.4f}, {saved['pct']}%)."
        if saved
        else f"Saved: n/a (the ledger needs both durable and naive calls for {s['run_id'] or 'a run'})."
    )
    return f"Durable resume: {part(s['durable'])}. Naive restart: {part(s['naive'])}. {tail}"
