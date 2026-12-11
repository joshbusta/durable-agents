import pytest

from src import fixtures as fx
from src import rules
from src.contracts import CheckOutcome, Decision, EmrRecord, EntryKind, write_key

RUN = "devin-emr-1"
ENTRIES = fx.entries_by_id()
CLINICAL_STRINGS = {m["code"] for m in fx.MEDICATIONS} | {m["name"] for m in fx.MEDICATIONS} | {"mg", "units"}


def test_fixtures_shape():
    assert [p["id"] for p in fx.PATIENTS] == ["P-001", "P-002", "P-003", "P-004", "P-005"]
    assert [e.id for e in fx.DOWNTIME_QUEUE] == ["E-001", "E-002", "E-003", "E-004"]
    assert all(not e.late for e in fx.DOWNTIME_QUEUE)
    assert fx.E_004P.late and fx.E_004P not in fx.DOWNTIME_QUEUE
    e4 = ENTRIES["E-004"]
    assert (fx.E_004P.patient_id, fx.E_004P.code, fx.E_004P.dose) == (e4.patient_id, e4.code, e4.dose)
    patient_ids = {p["id"] for p in fx.PATIENTS}
    assert {e.patient_id for e in fx.ALL_ENTRIES} <= patient_ids
    assert {r.patient_id for r in fx.EMR_RECORDS} <= patient_ids
    assert {e.encounter_id for e in fx.ALL_ENTRIES} <= {enc["id"] for enc in fx.ENCOUNTERS}


@pytest.mark.parametrize("entry", fx.DOWNTIME_QUEUE, ids=lambda e: e.id)
def test_reconcile_fixture_queue(entry):
    result = rules.reconcile(entry, fx.EMR_RECORDS, RUN)
    assert result.outcome is fx.EXPECTED_DECISIONS[entry.id]
    assert result.run_id == RUN and result.entry_id == entry.id
    assert result.decision_id == f"{RUN}:reconcile:{entry.id}"
    assert not any(s in result.rule + result.reason for s in CLINICAL_STRINGS)


def test_reconcile_rules_and_matches():
    assert rules.reconcile(ENTRIES["E-002"], fx.EMR_RECORDS, RUN).matched_record_id == "EMR-1002"
    r3 = rules.reconcile(ENTRIES["E-003"], fx.EMR_RECORDS, RUN)
    assert (r3.rule, r3.matched_record_id) == (rules.RULE_DISCONTINUED, "EMR-1003")
    assert rules.reconcile(ENTRIES["E-001"], fx.EMR_RECORDS, RUN).rule == rules.RULE_NOT_IN_EMR


def test_reconcile_dose_mismatch_is_contradicted():
    e = ENTRIES["E-004"]
    rec = EmrRecord(id="EMR-X", patient_id=e.patient_id, kind=EntryKind.ORDER, code=e.code, dose="8 mg")
    result = rules.reconcile(e, [rec], RUN)
    assert (result.outcome, result.rule) == (Decision.CONTRADICTED, rules.RULE_DOSE_MISMATCH)


def test_reconcile_vitals_never_contradicted():
    e = ENTRIES["E-002"]
    other = EmrRecord(id="EMR-V", patient_id=e.patient_id, kind=EntryKind.VITALS, code=e.code, dose="140/90")
    assert rules.reconcile(e, [other], RUN).outcome is Decision.STILL_NEEDED


def test_reconcile_is_pure_and_deterministic():
    before = [r.model_copy() for r in fx.EMR_RECORDS]
    a = rules.reconcile(ENTRIES["E-001"], fx.EMR_RECORDS, RUN)
    b = rules.reconcile(ENTRIES["E-001"], iter(fx.EMR_RECORDS), RUN)
    assert a == b and fx.EMR_RECORDS == before


def _check(entry_id, emr=fx.EMR_RECORDS, entries=fx.DOWNTIME_QUEUE):
    return rules.check_before_write(ENTRIES[entry_id], emr, entries, write_key(RUN, entry_id))


def test_check_write_when_clean():
    assert _check("E-004").verdict is CheckOutcome.WRITE
    assert _check("E-001").verdict is CheckOutcome.WRITE


def test_check_already_written_wins():
    key = write_key(RUN, "E-004")
    rec = EmrRecord(id="EMR-W", patient_id="P-004", kind=EntryKind.MED_ADMIN, code="MED-ONDA", write_key=key)
    v = _check("E-004", emr=[*fx.EMR_RECORDS, rec], entries=fx.ALL_ENTRIES)
    assert (v.verdict, v.existing_record_id) == (CheckOutcome.ALREADY_WRITTEN, "EMR-W")


def test_check_late_paper_duplicate_is_flagged():
    v = _check("E-004", entries=fx.ALL_ENTRIES)
    assert v.verdict is CheckOutcome.FLAG_DUPLICATE
    assert v.cited_entry_ids == ["E-004", "E-004P"]


def test_check_conflicting_paper_entry_is_flagged():
    other = fx.E_004P.model_copy(update={"id": "E-004Q", "dose": "8 mg"})
    v = _check("E-004", entries=[*fx.DOWNTIME_QUEUE, other])
    assert (v.verdict, v.cited_entry_ids) == (CheckOutcome.FLAG_CONFLICT, ["E-004", "E-004Q"])


def test_check_emr_changed_since_reconcile():
    e = ENTRIES["E-004"]
    same = EmrRecord(
        id="EMR-S", patient_id=e.patient_id, kind=e.kind, code=e.code, dose=e.dose, recorded_at=e.recorded_at
    )
    v = _check("E-004", emr=[same])
    assert (v.verdict, v.existing_record_id) == (CheckOutcome.FLAG_DUPLICATE, "EMR-S")

    stopped = same.model_copy(update={"id": "EMR-D", "status": "discontinued", "recorded_at": None})
    v = _check("E-004", emr=[stopped])
    assert (v.verdict, v.existing_record_id) == (CheckOutcome.FLAG_CONFLICT, "EMR-D")


def test_check_ignores_entry_itself_and_other_patients():
    v = _check("E-001", entries=[*fx.ALL_ENTRIES, ENTRIES["E-001"]])
    assert v.verdict is CheckOutcome.WRITE
