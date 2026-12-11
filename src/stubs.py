"""In-memory stand-ins for T-03 (fixtures, rules, MockEmr) and T-06 (RelateDowntimeLog).

TEMPORARY: T-07 deletes this file and wires the real modules in `src/tools/deps.py`.
Everything here is synthetic. State lives in process memory, so it does NOT survive a
crash; that is fine for the L2 crash test (the crash lands in fetch_emr_state, before any
write) and is exactly what T-03/T-06 fix.
"""

from __future__ import annotations

import threading
from collections.abc import Sequence

from src.contracts import (
    CheckOutcome,
    CheckVerdict,
    Decision,
    DowntimeEntry,
    EmrRecord,
    EntryKind,
    FlagKind,
    ReconcileResult,
    WriteResult,
    decision_id,
    flag_id,
    step_id,
)

# --- Synthetic fixture (mirrors the T-03 spec; T-03 owns the real one) -------------------

STUB_QUEUE: list[DowntimeEntry] = [
    # E-001: nothing in the EMR yet -> STILL_NEEDED -> WRITTEN
    DowntimeEntry(id="E-001", patient_id="P-001", encounter_id="ENC-001", kind=EntryKind.MED_ADMIN,
                  code="SYN-MED-ALPHA", dose="10 mg", recorded_at="2026-12-10T08:00", recorded_by="RN-A"),
    # E-002: an equivalent active record is already in the EMR -> DONE_ON_PAPER -> SKIPPED_DONE
    DowntimeEntry(id="E-002", patient_id="P-002", encounter_id="ENC-002", kind=EntryKind.MED_ADMIN,
                  code="SYN-MED-BETA", dose="5 mg", recorded_at="2026-12-10T08:30", recorded_by="RN-B"),
    # E-003: the EMR shows this medication discontinued -> CONTRADICTED -> FLAGGED_CONFLICT
    DowntimeEntry(id="E-003", patient_id="P-003", encounter_id="ENC-003", kind=EntryKind.MED_ADMIN,
                  code="SYN-MED-GAMMA", dose="2 mg", recorded_at="2026-12-10T09:00", recorded_by="RN-C"),
    # E-004: nothing in the EMR yet -> STILL_NEEDED. The demo conflict target (T-12/T-13).
    DowntimeEntry(id="E-004", patient_id="P-004", encounter_id="ENC-004", kind=EntryKind.MED_ADMIN,
                  code="SYN-MED-DELTA", dose="25 mg", recorded_at="2026-12-10T09:30", recorded_by="RN-D"),
]

# The late paper duplicate of E-004, injected only by tests / T-12 while the app is down.
STUB_LATE_DUPLICATE = DowntimeEntry(
    id="E-004P", patient_id="P-004", encounter_id="ENC-004", kind=EntryKind.MED_ADMIN,
    code="SYN-MED-DELTA", dose="25 mg", recorded_at="2026-12-10T09:31", recorded_by="RN-E", late=True,
)

STUB_EMR_SEED: list[EmrRecord] = [
    EmrRecord(id="R-002", patient_id="P-002", kind=EntryKind.MED_ADMIN, code="SYN-MED-BETA", dose="5 mg",
              status="active", source="emr"),
    EmrRecord(id="R-003", patient_id="P-003", kind=EntryKind.MED_ADMIN, code="SYN-MED-GAMMA", dose="2 mg",
              status="discontinued", source="emr"),
    EmrRecord(id="R-005", patient_id="P-005", kind=EntryKind.VITALS, code="SYN-VITALS-BP", status="active",
              source="emr"),
]


# --- Stub rules (same signatures as the T-03 spec; T-03 owns the real ones) -------------


def stub_reconcile(run_id: str, entry: DowntimeEntry, emr_records: Sequence[EmrRecord]) -> ReconcileResult:
    """R1 no matching record -> STILL_NEEDED; R2 same code+dose active -> DONE_ON_PAPER;
    R3 same code but discontinued or a different dose -> CONTRADICTED."""
    same = [r for r in emr_records if r.patient_id == entry.patient_id and r.code == entry.code]
    did = decision_id(run_id, entry.id)
    for r in same:
        if r.status == "active" and r.dose == entry.dose:
            return ReconcileResult(run_id=run_id, entry_id=entry.id, decision_id=did,
                                   outcome=Decision.DONE_ON_PAPER, rule="R2_equivalent_emr_record",
                                   reason=f"matches {r.id}", matched_record_id=r.id)
    if same:
        r = same[0]
        return ReconcileResult(run_id=run_id, entry_id=entry.id, decision_id=did,
                               outcome=Decision.CONTRADICTED, rule="R3_conflicting_emr_record",
                               reason=f"conflicts with {r.id}", matched_record_id=r.id)
    return ReconcileResult(run_id=run_id, entry_id=entry.id, decision_id=did,
                           outcome=Decision.STILL_NEEDED, rule="R1_no_emr_record", reason="no matching record")


def stub_check_before_write(entry: DowntimeEntry, emr_records: Sequence[EmrRecord],
                            downtime_entries: Sequence[DowntimeEntry], write_key: str) -> CheckVerdict:
    for r in emr_records:
        if r.write_key == write_key:
            return CheckVerdict(verdict=CheckOutcome.ALREADY_WRITTEN, reason=f"{r.id} has this write_key",
                                existing_record_id=r.id)
    dups = [e for e in downtime_entries
            if e.id != entry.id and e.patient_id == entry.patient_id and e.code == entry.code]
    if dups:
        return CheckVerdict(verdict=CheckOutcome.FLAG_DUPLICATE, reason="another paper entry for the same item",
                            cited_entry_ids=[entry.id, *[e.id for e in dups]])
    for r in emr_records:
        if r.patient_id == entry.patient_id and r.code == entry.code:
            return CheckVerdict(verdict=CheckOutcome.FLAG_CONFLICT, reason=f"EMR now has {r.id}",
                                existing_record_id=r.id, cited_entry_ids=[entry.id])
    return CheckVerdict(verdict=CheckOutcome.WRITE, reason="no record, no duplicate")


# --- Stub EmrClient / DowntimeLog -------------------------------------------------------


class InMemoryEmr:
    """EmrClient stand-in. `write` is idempotent by write_key."""

    def __init__(self, seed: Sequence[EmrRecord] = STUB_EMR_SEED) -> None:
        self._lock = threading.Lock()
        self._records: dict[str, EmrRecord] = {r.id: r for r in seed}

    def get_records(self, patient_ids: Sequence[str]) -> list[EmrRecord]:
        with self._lock:
            return [r for r in self._records.values() if r.patient_id in set(patient_ids)]

    def find_by_write_key(self, key: str) -> EmrRecord | None:
        with self._lock:
            return next((r for r in self._records.values() if r.write_key == key), None)

    def write(self, record: EmrRecord, write_key: str) -> EmrRecord:
        with self._lock:
            existing = next((r for r in self._records.values() if r.write_key == write_key), None)
            if existing:
                return existing
            stored = record.model_copy(update={"write_key": write_key})
            self._records[stored.id] = stored
            return stored


class InMemoryDowntimeLog:
    """DowntimeLog stand-in. record_* are keyed by deterministic IDs (MERGE semantics)."""

    def __init__(self, queue: Sequence[DowntimeEntry] = STUB_QUEUE) -> None:
        self._lock = threading.Lock()
        self._queue = list(queue)
        self._entries: dict[str, DowntimeEntry] = {e.id: e for e in queue}
        self.steps: dict[str, str] = {}
        self.decisions: dict[str, ReconcileResult] = {}
        self.writes: dict[str, WriteResult] = {}
        self.flags: dict[str, tuple[FlagKind, list[str]]] = {}

    def inject(self, entry: DowntimeEntry) -> None:
        """Add a late paper entry to the log (not to the queue). Tests / T-12 only."""
        with self._lock:
            self._entries[entry.id] = entry

    def list_queue(self, run_id: str) -> list[DowntimeEntry]:
        return list(self._queue)

    def get_entry(self, entry_id: str) -> DowntimeEntry | None:
        return self._entries.get(entry_id)

    def find_matching(self, patient_id: str, code: str, exclude_id: str) -> list[DowntimeEntry]:
        with self._lock:
            return [e for e in self._entries.values()
                    if e.patient_id == patient_id and e.code == code and e.id != exclude_id]

    def record_step(self, run_id: str, step: str, status: str) -> None:
        self.steps[step_id(run_id, step)] = status

    def record_decision(self, result: ReconcileResult) -> None:
        self.decisions[result.decision_id] = result

    def record_write(self, result: WriteResult) -> None:
        self.writes[result.write_key] = result

    def record_flag(self, run_id: str, entry_id: str, kind: FlagKind, cited_entry_ids: Sequence[str]) -> str:
        fid = flag_id(run_id, entry_id)
        self.flags[fid] = (kind, list(cited_entry_ids))
        return fid
