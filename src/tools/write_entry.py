"""write_entry: exactly-once write-back with check-then-write (ARCHITECTURE §5).

Runs on fresh state every time it executes, including the re-run after a crash, because the
orchestrator cannot tell it crashed. Plain rules, no LLM, zero tokens. Conflicts are flagged
for a clinician and never auto-resolved.
"""

from __future__ import annotations

from crewai.tools import tool

from src.contracts import (
    CheckOutcome,
    Decision,
    FlagKind,
    WriteOutcome,
    WriteResult,
    validate_run_id,
    write_key,
)
from src.crash import slow_point
from src.emr_mock import record_from_entry
from src.tools._common import log_line, queued_entry
from src.tools.deps import Deps, get_deps
from src.tools.retry import with_retries

# Paper-entry verdicts that still raise a flag after the write already landed.
POST_HOC_FLAGS = {CheckOutcome.FLAG_DUPLICATE: FlagKind.DUPLICATE, CheckOutcome.FLAG_CONFLICT: FlagKind.CONTRADICTION}


def write_entry_impl(run_id: str, entry_id: str, deps: Deps | None = None) -> str:
    deps = deps or get_deps()
    validate_run_id(run_id)
    log_line("write_entry", "START", run_id, entry_id)
    slow_point("write_entry", entry_id)
    entry = queued_entry(deps, run_id, entry_id)
    key = write_key(run_id, entry.id)

    def done(outcome: WriteOutcome, emr_record_id: str | None = None, flag: str | None = None,
             cited: list[str] | None = None) -> str:
        result = WriteResult(run_id=run_id, entry_id=entry.id, write_key=key, outcome=outcome,
                             emr_record_id=emr_record_id, flag_id=flag, cited_entry_ids=cited or [])
        deps.log.record_write(result)
        log_line("write_entry", "COMPLETE", run_id, entry_id, outcome.value)
        return result.model_dump_json()

    def already_written(emr_record_id: str | None) -> str:
        # The write landed in an earlier execution. Never undo it, but re-read the downtime log:
        # a paper duplicate that appeared since (e.g. E-004P while we were down) still gets a
        # post-hoc OPEN flag, so double documentation is never hidden.
        others = deps.log.find_matching(entry.patient_id, entry.code, exclude_id=entry.id)
        verdict = deps.check_before_write(entry, [], others, key) if others else None
        if verdict and verdict.verdict in POST_HOC_FLAGS:
            cited = verdict.cited_entry_ids or [entry.id, *[o.id for o in others]]
            fid = deps.log.record_flag(run_id, entry.id, POST_HOC_FLAGS[verdict.verdict], cited)
            return done(WriteOutcome.ALREADY_WRITTEN, emr_record_id=emr_record_id, flag=fid, cited=cited)
        return done(WriteOutcome.ALREADY_WRITTEN, emr_record_id=emr_record_id)

    # 1. Idempotency: did an earlier execution of this exact write already land?
    existing = with_retries("write_entry:find", lambda: deps.emr.find_by_write_key(key))
    if existing:
        return already_written(existing.id)

    # 2. Re-read the EMR now and re-apply the reconcile rules to the fresh state.
    records = with_retries("write_entry:read", lambda: deps.emr.get_records([entry.patient_id]))
    fresh = deps.reconcile(run_id, entry, records)
    if fresh.outcome == Decision.DONE_ON_PAPER:
        return done(WriteOutcome.SKIPPED_DONE, emr_record_id=fresh.matched_record_id)
    if fresh.outcome == Decision.CONTRADICTED:
        fid = deps.log.record_flag(run_id, entry.id, FlagKind.CONTRADICTION, [entry.id])
        return done(WriteOutcome.FLAGGED_CONFLICT, emr_record_id=fresh.matched_record_id, flag=fid,
                    cited=[entry.id])

    # 3. Re-read the downtime log: did a paper duplicate appear (e.g. while we were down)?
    others = deps.log.find_matching(entry.patient_id, entry.code, exclude_id=entry.id)
    verdict = deps.check_before_write(entry, records, others, key)
    if verdict.verdict == CheckOutcome.ALREADY_WRITTEN:
        return already_written(verdict.existing_record_id)
    if verdict.verdict == CheckOutcome.FLAG_DUPLICATE:
        cited = verdict.cited_entry_ids or [entry.id, *[o.id for o in others]]
        fid = deps.log.record_flag(run_id, entry.id, FlagKind.DUPLICATE, cited)
        return done(WriteOutcome.FLAGGED_DUPLICATE, flag=fid, cited=cited)
    if verdict.verdict == CheckOutcome.FLAG_CONFLICT:
        cited = verdict.cited_entry_ids or [entry.id]
        fid = deps.log.record_flag(run_id, entry.id, FlagKind.CONTRADICTION, cited)
        return done(WriteOutcome.FLAGGED_CONFLICT, emr_record_id=verdict.existing_record_id, flag=fid,
                    cited=cited)

    # 4. Write once. The record ID is deterministic and the EMR write is idempotent by key.
    record = record_from_entry(entry, key)
    stored = with_retries("write_entry:write", lambda: deps.emr.write(record, key))
    return done(WriteOutcome.WRITTEN, emr_record_id=stored.id)


@tool("write_entry")
def write_entry(run_id: str, entry_id: str) -> str:
    """Write ONE queued entry back to the EMR exactly once. Re-checks the EMR and the paper log
    right before acting: writes it, skips it if already done, or flags it for a clinician.
    Call once per entry_id, after reconcile_entry for that entry. Returns JSON (opaque IDs only)."""
    return write_entry_impl(run_id, entry_id)
