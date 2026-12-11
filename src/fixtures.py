"""Hand-written synthetic fixtures: 5 fake patients, the mock EMR's initial state and the downtime queue.

Every name, MRN and record here is invented. No real, Synthea or de-identified data.
"""

from __future__ import annotations

from src.contracts import Decision, DowntimeEntry, EmrRecord, EntryKind

PATIENTS: list[dict[str, str]] = [
    {"id": "P-001", "display_name": "Synthetic Alpha", "synthetic_mrn": "SYN-0001"},
    {"id": "P-002", "display_name": "Synthetic Bravo", "synthetic_mrn": "SYN-0002"},
    {"id": "P-003", "display_name": "Synthetic Charlie", "synthetic_mrn": "SYN-0003"},
    {"id": "P-004", "display_name": "Synthetic Delta", "synthetic_mrn": "SYN-0004"},
    {"id": "P-005", "display_name": "Synthetic Echo", "synthetic_mrn": "SYN-0005"},
]

ENCOUNTERS: list[dict[str, str]] = [
    {"id": "ENC-001", "patient_id": "P-001", "unit": "MED-SURG-4"},
    {"id": "ENC-002", "patient_id": "P-002", "unit": "MED-SURG-4"},
    {"id": "ENC-003", "patient_id": "P-003", "unit": "TELE-2"},
    {"id": "ENC-004", "patient_id": "P-004", "unit": "TELE-2"},
    {"id": "ENC-005", "patient_id": "P-005", "unit": "MED-SURG-4"},
]

MEDICATIONS: list[dict[str, str]] = [
    {"code": "MED-ACET", "name": "acetaminophen"},
    {"code": "MED-HEP", "name": "heparin"},
    {"code": "MED-ONDA", "name": "ondansetron"},
    {"code": "MED-METO", "name": "metoprolol"},
]

ORDERS: list[dict[str, str]] = [
    {"id": "ORD-001", "encounter_id": "ENC-001", "kind": "MED_ADMIN", "code": "MED-ACET", "dose": "650 mg"},
    {"id": "ORD-003", "encounter_id": "ENC-003", "kind": "MED_ADMIN", "code": "MED-HEP", "dose": "5000 units"},
    {"id": "ORD-004", "encounter_id": "ENC-004", "kind": "MED_ADMIN", "code": "MED-ONDA", "dose": "4 mg"},
    {"id": "ORD-005", "encounter_id": "ENC-005", "kind": "MED_ADMIN", "code": "MED-METO", "dose": "25 mg"},
]

# Mock EMR state at the end of the outage.
EMR_RECORDS: list[EmrRecord] = [
    # E-002 was already documented in the EMR (vitals entered at a working terminal).
    EmrRecord(
        id="EMR-1002",
        patient_id="P-002",
        kind=EntryKind.VITALS,
        code="VS-BP",
        dose="128/82",
        recorded_at="2026-12-11T07:15:00",
        source="emr",
    ),
    # Heparin was discontinued for P-003, so the paper administration E-003 contradicts the chart.
    EmrRecord(
        id="EMR-1003",
        patient_id="P-003",
        kind=EntryKind.ORDER,
        code="MED-HEP",
        dose="5000 units",
        status="discontinued",
        recorded_at="2026-12-11T06:00:00",
        source="emr",
    ),
    # Unrelated chart content so the snapshot is not trivially empty.
    EmrRecord(
        id="EMR-1005",
        patient_id="P-005",
        kind=EntryKind.MED_ADMIN,
        code="MED-METO",
        dose="25 mg",
        recorded_at="2026-12-10T21:00:00",
        source="emr",
    ),
]


def _entry(entry_id: str, patient: str, kind: EntryKind, code: str, dose: str, at: str, *, late: bool = False):
    return DowntimeEntry(
        id=entry_id,
        patient_id=patient,
        encounter_id="ENC-" + patient.removeprefix("P-"),
        kind=kind,
        code=code,
        dose=dose,
        recorded_at=at,
        recorded_by="RN-SYN-" + patient.removeprefix("P-"),
        late=late,
    )


DOWNTIME_QUEUE: list[DowntimeEntry] = [
    _entry("E-001", "P-001", EntryKind.MED_ADMIN, "MED-ACET", "650 mg", "2026-12-11T07:00:00"),
    _entry("E-002", "P-002", EntryKind.VITALS, "VS-BP", "128/82", "2026-12-11T07:15:00"),
    _entry("E-003", "P-003", EntryKind.MED_ADMIN, "MED-HEP", "5000 units", "2026-12-11T07:30:00"),
    # The demo conflict target: STILL_NEEDED, then E-004P is injected while the app is dead (T-12/T-13).
    _entry("E-004", "P-004", EntryKind.MED_ADMIN, "MED-ONDA", "4 mg", "2026-12-11T07:45:00"),
]

# Late paper entry for the same patient, medication and dose as E-004. Not in the initial queue: T-12 injects it.
E_004P: DowntimeEntry = _entry(
    "E-004P", "P-004", EntryKind.MED_ADMIN, "MED-ONDA", "4 mg", "2026-12-11T07:45:00", late=True
)

LATE_ENTRIES: list[DowntimeEntry] = [E_004P]
ALL_ENTRIES: list[DowntimeEntry] = DOWNTIME_QUEUE + LATE_ENTRIES

EXPECTED_DECISIONS: dict[str, Decision] = {
    "E-001": Decision.STILL_NEEDED,
    "E-002": Decision.DONE_ON_PAPER,
    "E-003": Decision.CONTRADICTED,
    "E-004": Decision.STILL_NEEDED,
}


def entries_by_id() -> dict[str, DowntimeEntry]:
    return {e.id: e for e in ALL_ENTRIES}
