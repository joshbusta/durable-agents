"""Pure reconciliation rules. No LLM, no I/O, no clock: same inputs, same result, zero tokens.

`rule` and `reason` strings name rules and opaque IDs only (ARCHITECTURE §6b).
"""

from __future__ import annotations

from collections.abc import Iterable

from src.contracts import (
    CheckOutcome,
    CheckVerdict,
    Decision,
    DowntimeEntry,
    EmrRecord,
    EntryKind,
    ReconcileResult,
    decision_id,
)

RULE_ALREADY_IN_EMR = "R1_ALREADY_IN_EMR"
RULE_DISCONTINUED = "R2_DISCONTINUED_IN_EMR"
RULE_DOSE_MISMATCH = "R3_DOSE_MISMATCH_IN_EMR"
RULE_NOT_IN_EMR = "R4_NOT_IN_EMR"


def _same_patient_code(entry: DowntimeEntry, other: DowntimeEntry | EmrRecord) -> bool:
    return other.patient_id == entry.patient_id and other.code == entry.code


def _is_equivalent(entry: DowntimeEntry, rec: EmrRecord) -> bool:
    return (
        _same_patient_code(entry, rec)
        and rec.kind == entry.kind
        and rec.dose == entry.dose
        and rec.recorded_at == entry.recorded_at
        and rec.status == "active"
    )


def _emr_contradiction(entry: DowntimeEntry, emr_records: Iterable[EmrRecord]) -> tuple[str, EmrRecord] | None:
    """A discontinued or different-dose medication/order in the EMR. Vitals legitimately vary, so never conflict."""
    if entry.kind == EntryKind.VITALS:
        return None
    related = [r for r in emr_records if _same_patient_code(entry, r) and r.kind != EntryKind.VITALS]
    for rec in related:
        if rec.status == "discontinued":
            return RULE_DISCONTINUED, rec
    for rec in related:
        if rec.dose != entry.dose:
            return RULE_DOSE_MISMATCH, rec
    return None


def reconcile(entry: DowntimeEntry, emr_records: Iterable[EmrRecord], run_id: str) -> ReconcileResult:
    """Classify one paper entry against current EMR state.

    Precedence: an equivalent EMR record (DONE_ON_PAPER) > discontinued or dose mismatch (CONTRADICTED)
    > otherwise STILL_NEEDED.
    """
    records = list(emr_records)
    base = {"run_id": run_id, "entry_id": entry.id, "decision_id": decision_id(run_id, entry.id)}

    for rec in records:
        if _is_equivalent(entry, rec):
            return ReconcileResult(
                **base,
                outcome=Decision.DONE_ON_PAPER,
                rule=RULE_ALREADY_IN_EMR,
                reason=f"equivalent EMR record {rec.id}",
                matched_record_id=rec.id,
            )

    hit = _emr_contradiction(entry, records)
    if hit:
        rule, rec = hit
        return ReconcileResult(
            **base,
            outcome=Decision.CONTRADICTED,
            rule=rule,
            reason=f"conflicts with EMR record {rec.id}; flag for clinician",
            matched_record_id=rec.id,
        )

    return ReconcileResult(**base, outcome=Decision.STILL_NEEDED, rule=RULE_NOT_IN_EMR, reason="no matching EMR record")


def check_before_write(
    entry: DowntimeEntry,
    emr_records: Iterable[EmrRecord],
    downtime_entries: Iterable[DowntimeEntry],
    write_key: str,
) -> CheckVerdict:
    """Re-check fresh state immediately before an EMR write (check-then-write, ARCHITECTURE §5).

    1. EMR already holds a record with this `write_key`  -> ALREADY_WRITTEN
    2. Another paper entry, same patient/kind/code/dose  -> FLAG_DUPLICATE (e.g. late E-004P)
    3. Another paper entry, same patient/code, other dose -> FLAG_CONFLICT
    4. EMR gained an equivalent record                    -> FLAG_DUPLICATE
    5. EMR gained a discontinued/different-dose record   -> FLAG_CONFLICT
    6. Otherwise                                          -> WRITE
    Flags are never auto-resolved; a clinician decides.
    """
    records = list(emr_records)
    others = [e for e in downtime_entries if e.id != entry.id and _same_patient_code(entry, e)]

    for rec in records:
        if rec.write_key == write_key:
            return CheckVerdict(
                verdict=CheckOutcome.ALREADY_WRITTEN,
                reason=f"EMR record {rec.id} already has this write_key",
                existing_record_id=rec.id,
            )

    dupes = sorted(e.id for e in others if e.kind == entry.kind and e.dose == entry.dose)
    if dupes:
        return CheckVerdict(
            verdict=CheckOutcome.FLAG_DUPLICATE,
            reason="paper entry duplicated by " + ", ".join(dupes),
            cited_entry_ids=[entry.id, *dupes],
        )

    conflicts = sorted(e.id for e in others if e.kind != EntryKind.VITALS and e.dose != entry.dose)
    if conflicts and entry.kind != EntryKind.VITALS:
        return CheckVerdict(
            verdict=CheckOutcome.FLAG_CONFLICT,
            reason="paper entry contradicted by " + ", ".join(conflicts),
            cited_entry_ids=[entry.id, *conflicts],
        )

    for rec in records:
        if _is_equivalent(entry, rec):
            return CheckVerdict(
                verdict=CheckOutcome.FLAG_DUPLICATE,
                reason=f"equivalent EMR record {rec.id} appeared",
                existing_record_id=rec.id,
                cited_entry_ids=[entry.id],
            )

    hit = _emr_contradiction(entry, records)
    if hit:
        rule, rec = hit
        return CheckVerdict(
            verdict=CheckOutcome.FLAG_CONFLICT,
            reason=f"{rule}: EMR record {rec.id}",
            existing_record_id=rec.id,
            cited_entry_ids=[entry.id],
        )

    return CheckVerdict(verdict=CheckOutcome.WRITE, reason="no duplicate or conflict found")
