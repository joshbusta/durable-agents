"""Durable vs naive LLM cost for one run, from the proxy ledger (`LedgerRecord` lines, T-10b).

Read-only. Diagrid's runner discards token usage, so the ledger is the only token record. A
replayed LLM activity never reaches the proxy, so it has no line. Per run_id and segment:
  - re-run   = a call whose prompt_hash already appeared under an earlier boot_id (billed again)
  - replayed = a first-boot call whose prompt_hash never appears under a later boot_id
               (finished before the crash, billed once, not repeated after the restart)
Naive lines are grouped by `baseline_attempt` (T-10c). Only the latest attempt with a valid done-marker
(`<data-dir>/baseline_done/<run_id>.<attempt>.json`, ledger count cross-checked) counts: a repeated
baseline is never summed, and savings are never computed from a partial run. Backs `GET /tokens` (src/worker_api.py) and
`scripts/token_report.py`.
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


def annotate(records: Iterable[LedgerRecord]) -> list[tuple[LedgerRecord, int, bool]]:
    """Each record in ts order with its boot index (0 = first boot_id seen) and whether it is a re-run."""
    boots: dict[str, int] = {}
    hash_boots: dict[str, set[str]] = {}
    out = []
    for r in sorted(records, key=lambda r: r.ts):
        boot = boots.setdefault(r.boot_id, len(boots))
        seen = hash_boots.setdefault(r.prompt_hash, set())
        out.append((r, boot, bool(seen - {r.boot_id})))
        seen.add(r.boot_id)
    return out


def side(records: Iterable[LedgerRecord]) -> dict:
    """Totals for one segment of one run, in ts order."""
    ann = annotate(records)
    recs = [r for r, _, _ in ann]
    n_boots = 1 + max((b for _, b, _ in ann), default=-1)
    later = {r.prompt_hash for r, b, _ in ann if b > 0}
    replayed = sum(1 for r, b, _ in ann if b == 0 and r.prompt_hash not in later) if n_boots > 1 else 0
    rerun = sum(1 for _, _, again in ann if again)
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
        "boots": n_boots,
    }


DEFAULT_BASELINE_DIR = "data/naive"
MARKER_DIR = "baseline_done"


def default_baseline_dir() -> str:
    return os.environ.get("BASELINE_DATA_DIR") or DEFAULT_BASELINE_DIR


def marker_path(baseline_dir: str | Path, run_id: str, attempt: str) -> Path:
    """`<data-dir>/baseline_done/<run_id>.<baseline_attempt>.json`, written by baseline_run after run 2 exits 0."""
    return Path(baseline_dir) / MARKER_DIR / f"{run_id}.{attempt}.json"


def _marker_problem(
    baseline_dir: str | Path, run_id: str, attempt: str | None, ledger_count: int
) -> tuple[str | None, dict]:
    """(None, marker) if the attempt has a valid done-marker whose record count matches the ledger, else (why, {})."""
    if attempt is None:
        return "no attempt ID (pre-T-10c lines)", {}
    try:
        marker = json.loads(marker_path(baseline_dir, run_id, attempt).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return "no done-marker", {}
    except (OSError, ValueError):
        return "unreadable done-marker", {}
    if not isinstance(marker, dict) or marker.get("run_id") != run_id or marker.get("baseline_attempt") != attempt:
        return "done-marker is for another attempt", {}
    if marker.get("ledger_records") != ledger_count:
        return f"done-marker counts {marker.get('ledger_records')} records, ledger has {ledger_count}", {}
    return None, marker


def pick_attempt(
    naive: list[LedgerRecord], run_id: str | None, baseline_dir: str | Path
) -> tuple[list[LedgerRecord], dict]:
    """The naive lines of the latest attempt with a valid done-marker (by its finished_at); never a partial run.
    Returns them plus `{used: {id, finished_at} | None, ignored: [{id, reason}]}`."""
    groups: dict[str | None, list[LedgerRecord]] = {}
    for r in naive:
        groups.setdefault(r.baseline_attempt, []).append(r)
    complete, ignored = [], []
    for attempt, recs in sorted(groups.items(), key=lambda kv: max(r.ts for r in kv[1])):
        problem, marker = _marker_problem(baseline_dir, run_id or "", attempt, len(recs))
        if problem:
            ignored.append({"id": attempt, "reason": f"incomplete: {problem}"})
        else:
            complete.append((str(marker.get("finished_at", "")), attempt, recs))
    if not complete:
        return [], {"used": None, "ignored": ignored}
    complete.sort(key=lambda c: c[0])
    finished_at, attempt, recs = complete[-1]
    ignored += [{"id": a, "reason": "superseded by a later complete attempt"} for _, a, _ in complete[:-1]]
    return recs, {"used": {"id": attempt, "finished_at": finished_at}, "ignored": ignored}


def _latest_run(records: list[LedgerRecord]) -> str | None:
    """The newest durable run in the ledger (else the newest run of any segment)."""
    for pool in ([r for r in records if r.segment == "durable"], records):
        named = sorted((r for r in pool if r.run_id), key=lambda r: r.ts)
        if named:
            return named[-1].run_id
    return None


def summarize(
    ledger_path: str | Path | None = None, run_id: str | None = None, baseline_dir: str | Path | None = None
) -> dict:
    """`{run_id, durable, naive, saved, baseline, claim}`; each side `{calls, prompt_tokens, completion_tokens,
    tokens, usd, replayed, rerun, boots}`. `saved` (naive minus durable) is None until both sides have
    calls. `naive` counts only the latest baseline attempt with a valid done-marker under `baseline_dir`
    (default $BASELINE_DATA_DIR or data/naive); `baseline` says which, and which attempts were ignored.
    `run_id=None` picks the newest durable run in the ledger."""
    records = read_records(ledger_path or default_ledger_path())
    run_id = run_id or _latest_run(records)
    mine = [r for r in records if r.run_id == run_id] if run_id else []
    naive_recs, baseline = pick_attempt(
        [r for r in mine if r.segment == "naive"], run_id, baseline_dir or default_baseline_dir()
    )
    durable, naive = side(r for r in mine if r.segment == "durable"), side(naive_recs)
    saved = None
    if durable["calls"] and naive["calls"]:
        tokens = naive["tokens"] - durable["tokens"]
        saved = {
            "calls": naive["calls"] - durable["calls"],
            "tokens": tokens,
            "usd": round(naive["usd"] - durable["usd"], 6),
            "pct": round(100 * tokens / naive["tokens"], 1) if naive["tokens"] else 0.0,
        }
    return {
        "run_id": run_id,
        "durable": durable,
        "naive": naive,
        "saved": saved,
        "baseline": baseline,
        "claim": CLAIM,
    }


def baseline_lines(s: dict) -> list[str]:
    """Which naive baseline attempt the report used, and every attempt it ignored."""
    b = s.get("baseline") or {"used": None, "ignored": []}
    used = b["used"]
    out = [
        f"Naive baseline attempt {used['id']} (finished {used['finished_at']})."
        if used
        else f"no complete baseline for {s['run_id'] or 'this run'}"
    ]
    for ig in b["ignored"]:
        label = ig["id"] or "(no attempt ID)"
        if ig["reason"].startswith("incomplete"):
            out.append(f"incomplete attempt {label} ignored ({ig['reason'].removeprefix('incomplete: ')})")
        else:
            out.append(f"older attempt {label} ignored ({ig['reason']})")
    return out


def headline(s: dict) -> str:
    """`Durable resume: X calls / Y tokens / $Z. Naive restart: ... Saved: N tokens ($M, P%).`"""

    def part(t: dict) -> str:
        return f"{t['calls']} calls / {t['tokens']:,} tokens / ${t['usd']:.4f}"

    saved = s["saved"]
    tail = (
        f"Saved: {saved['tokens']:,} tokens (${saved['usd']:.4f}, {saved['pct']}%)."
        if saved
        else f"Saved: n/a (needs durable calls and a complete naive baseline for {s['run_id'] or 'a run'})."
    )
    return f"Durable resume: {part(s['durable'])}. Naive restart: {part(s['naive'])}. {tail}"
