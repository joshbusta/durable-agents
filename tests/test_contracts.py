import importlib
import inspect
import json
import sys
from pathlib import Path

import pytest
from pydantic import ValidationError

# Until T-01 adds pytest config, put the repo root on sys.path so `src` imports.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
c = importlib.import_module("src.contracts")

CLINICAL_FIELDS = {"code", "dose", "name", "display_name", "synthetic_mrn", "notes", "recorded_by"}


def test_enum_values():
    assert [m.value for m in c.EmrMode] == ["up", "down", "flaky"]
    assert [m.value for m in c.Decision] == ["STILL_NEEDED", "DONE_ON_PAPER", "CONTRADICTED"]
    assert [m.value for m in c.WriteOutcome] == [
        "WRITTEN",
        "ALREADY_WRITTEN",
        "FLAGGED_DUPLICATE",
        "FLAGGED_CONFLICT",
        "SKIPPED_DONE",
    ]
    assert [m.value for m in c.EntryKind] == ["MED_ADMIN", "ORDER", "VITALS"]
    assert [m.value for m in c.FlagKind] == ["DUPLICATE", "CONTRADICTION"]
    assert [m.value for m in c.CheckOutcome] == [
        "WRITE",
        "ALREADY_WRITTEN",
        "FLAG_DUPLICATE",
        "FLAG_CONFLICT",
    ]
    assert c.EmrMode("flaky") is c.EmrMode.FLAKY


def test_id_helpers_are_deterministic():
    assert c.step_id("devin-emr-1", "load_queue") == "devin-emr-1:load_queue"
    assert c.decision_id("devin-emr-1", "E-004") == "devin-emr-1:reconcile:E-004"
    assert c.write_key("devin-emr-1", "E-004") == "devin-emr-1:write:E-004"
    assert c.flag_id("devin-emr-1", "E-004") == "devin-emr-1:flag:E-004"
    assert c.write_key("emr-42", "E-001") == c.write_key("emr-42", "E-001")


@pytest.mark.parametrize("bad", ["", "a:b", None])
def test_id_helpers_reject_ambiguous_parts(bad):
    with pytest.raises(ValueError):
        c.write_key("devin-emr-1", bad)
    with pytest.raises(ValueError):
        c.step_id(bad, "load_queue")


@pytest.mark.parametrize("ok", ["cc-emr-1", "devin-emr-12", "nasiko-emr-3", "emr-42"])
def test_validate_run_id_accepts(ok):
    assert c.validate_run_id(ok) == ok


@pytest.mark.parametrize(
    "bad",
    ["", "emr-43", "emr-", "cc-emr-", "devin-emr-x", "human-emr-1", "cc-emr-1 ", "cc-emr-1\n", "xcc-emr-1", "nasiko-emr-",
     "nasiko-emr-x", "nasiko-emr-1-x", "xnasiko-emr-1", None]
)
def test_validate_run_id_rejects(bad):
    with pytest.raises(ValueError):
        c.validate_run_id(bad)


def _entry(**kw):
    base = {
        "id": "E-004",
        "patient_id": "P-003",
        "encounter_id": "ENC-003",
        "kind": c.EntryKind.MED_ADMIN,
        "code": "MED-X",
        "dose": "10 mg",
        "recorded_at": "2026-12-11T08:00:00",
        "recorded_by": "RN-SYN-1",
    }
    base.update(kw)
    return c.DowntimeEntry(**base)


def test_models_round_trip_and_defaults():
    e = _entry()
    assert e.source == "paper" and e.late is False
    assert c.DowntimeEntry.model_validate_json(e.model_dump_json()) == e

    r = c.EmrRecord(id="R-1", patient_id="P-003", kind="MED_ADMIN", code="MED-X")
    assert r.kind is c.EntryKind.MED_ADMIN
    assert r.status == "active" and r.write_key is None and r.source is None

    v = c.CheckVerdict(verdict="FLAG_DUPLICATE", cited_entry_ids=["E-004", "E-004P"])
    assert v.verdict is c.CheckOutcome.FLAG_DUPLICATE


def test_models_are_strict():
    with pytest.raises(ValidationError):
        _entry(source="emr")
    with pytest.raises(ValidationError):
        _entry(kind="SURGERY")
    with pytest.raises(ValidationError):
        _entry(extra_field=1)
    e = _entry()
    with pytest.raises(ValidationError):
        e.late = True


def test_tool_outputs_carry_opaque_ids_only():
    for name, model in c.TOOL_OUTPUT_MODELS.items():
        assert not CLINICAL_FIELDS & set(model.model_fields), name
    w = c.WriteResult(
        run_id="devin-emr-1",
        entry_id="E-004",
        write_key=c.write_key("devin-emr-1", "E-004"),
        outcome=c.WriteOutcome.FLAGGED_DUPLICATE,
        flag_id=c.flag_id("devin-emr-1", "E-004"),
        cited_entry_ids=["E-004", "E-004P"],
    )
    assert json.loads(w.model_dump_json()) == {
        "run_id": "devin-emr-1",
        "entry_id": "E-004",
        "write_key": "devin-emr-1:write:E-004",
        "outcome": "FLAGGED_DUPLICATE",
        "emr_record_id": None,
        "flag_id": "devin-emr-1:flag:E-004",
        "cited_entry_ids": ["E-004", "E-004P"],
    }


def test_tool_signatures():
    expected = {
        "load_queue": ["run_id"],
        "fetch_emr_state": ["run_id"],
        "reconcile_entry": ["run_id", "entry_id"],
        "write_entry": ["run_id", "entry_id"],
    }
    assert set(c.TOOL_SIGNATURES) == set(expected) == set(c.TOOL_OUTPUT_MODELS)
    for name, fn in c.TOOL_SIGNATURES.items():
        sig = inspect.signature(fn)
        assert list(sig.parameters) == expected[name]
        assert sig.return_annotation in (str, "str")
        assert fn.__doc__ and "Opaque IDs only" in fn.__doc__
        with pytest.raises(NotImplementedError):
            fn(*["devin-emr-1", "E-001"][: len(expected[name])])


class _FakeEmr:
    def __init__(self):
        self.by_key: dict[str, c.EmrRecord] = {}

    def get_records(self, patient_ids):
        return [r for r in self.by_key.values() if r.patient_id in patient_ids]

    def find_by_write_key(self, key):
        return self.by_key.get(key)

    def write(self, record, write_key):
        return self.by_key.setdefault(write_key, record.model_copy(update={"write_key": write_key}))


class _FakeLog:
    def __init__(self, entries):
        self.entries = {e.id: e for e in entries}

    def list_queue(self, run_id):
        return [e for e in self.entries.values() if not e.late]

    def get_entry(self, entry_id):
        return self.entries.get(entry_id)

    def find_matching(self, patient_id, code, exclude_id):
        return [
            e for e in self.entries.values() if e.patient_id == patient_id and e.code == code and e.id != exclude_id
        ]

    def record_step(self, run_id, step, status):
        pass

    def record_decision(self, result):
        pass

    def record_write(self, result):
        pass

    def record_flag(self, run_id, entry_id, kind, cited_entry_ids):
        return c.flag_id(run_id, entry_id)


def test_protocols_are_satisfied_by_fakes():
    emr = _FakeEmr()
    log = _FakeLog([_entry(), _entry(id="E-004P", late=True)])
    assert isinstance(emr, c.EmrClient)
    assert isinstance(log, c.DowntimeLog)
    assert not isinstance(object(), c.EmrClient)

    key = c.write_key("devin-emr-1", "E-004")
    rec = c.EmrRecord(id="R-9", patient_id="P-003", kind="MED_ADMIN", code="MED-X", source="agent")
    assert emr.write(rec, key) == emr.write(rec, key)
    assert len(emr.get_records(["P-003"])) == 1
    assert emr.find_by_write_key(key).write_key == key
    assert [e.id for e in log.find_matching("P-003", "MED-X", "E-004")] == ["E-004P"]


# --- T-10c: LedgerRecord.baseline_attempt -------------------------------------------------


def _ledger(**kw):
    from src.contracts import LedgerRecord

    base = {
        "ts": "2026-12-11T15:00:00.000Z",
        "run_id": "devin-emr-5",
        "agent_id": "devin",
        "pid": 1,
        "boot_id": "b1",
        "segment": "naive",
        "mode": "mock",
        "model": "mock",
        "prompt_hash": "a" * 64,
        "prompt_tokens": 1,
        "completion_tokens": 1,
        "usd": 0.0,
    }
    return LedgerRecord(**{**base, **kw})


def test_ledger_record_baseline_attempt_is_optional_and_derived_from_naive_boot_ids():
    from src.contracts import naive_boot_id

    assert naive_boot_id("a1-x", 2) == "a1-x__r2"
    assert _ledger().baseline_attempt is None  # older lines keep validating
    assert _ledger(boot_id=naive_boot_id("a1-x", 1)).baseline_attempt == "a1-x"
    assert _ledger(segment="durable", boot_id=naive_boot_id("a1-x", 1)).baseline_attempt is None
    assert _ledger(boot_id="b1", baseline_attempt="given").baseline_attempt == "given"
    assert "baseline_attempt" in _ledger().model_dump_json()


@pytest.mark.parametrize("attempt,child", [("", 1), ("has_underscore", 1), ("a:b", 1), ("ok", 0)])
def test_naive_boot_id_rejects_bad_parts(attempt, child):
    from src.contracts import naive_boot_id

    with pytest.raises(ValueError):
        naive_boot_id(attempt, child)


def test_find_run_id_finds_nasiko_run_ids():
    """T-25: the ledger attributes Nasiko container runs (and the proxy finds their traceparent) by this."""
    msgs = [{"role": "system", "content": "You reconcile."}, {"role": "user", "content": "Reconcile run nasiko-emr-7 now."}]
    assert c.find_run_id(msgs) == "nasiko-emr-7"
