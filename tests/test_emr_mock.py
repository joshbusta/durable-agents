import json

import pytest

from src import emr_mock
from src import fixtures as fx
from src.contracts import EmrClient, write_key
from src.emr_mock import EmrUnavailable, MockEmr, record_from_entry

KEY = write_key("devin-emr-1", "E-004")


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    monkeypatch.delenv("EMR_MODE", raising=False)
    monkeypatch.delenv("AGENT_ID", raising=False)
    emr_mock.reset_flaky_counters()
    yield
    emr_mock.reset_flaky_counters()


@pytest.fixture
def emr(tmp_path):
    return MockEmr(tmp_path / "emr.devin.json")


def test_seeds_from_fixtures_and_filters(emr):
    assert isinstance(emr, EmrClient)
    assert emr.all_records() == fx.EMR_RECORDS
    assert [r.id for r in emr.get_records(["P-002", "P-003"])] == ["EMR-1002", "EMR-1003"]
    assert emr.get_records(["P-004"]) == []


def test_existing_file_is_not_reseeded(tmp_path):
    path = tmp_path / "emr.json"
    MockEmr(path, initial_records=[])
    assert MockEmr(path).all_records() == []


def test_same_write_key_twice_gives_one_record(emr, tmp_path):
    rec = record_from_entry(fx.entries_by_id()["E-004"], KEY)
    first = emr.write(rec, KEY)
    again = MockEmr(emr.path).write(rec.model_copy(update={"dose": "999 mg"}), KEY)
    assert first == again and first.write_key == KEY and first.source == "agent"
    assert [r.write_key for r in emr.all_records()].count(KEY) == 1
    assert len(emr.all_records()) == len(fx.EMR_RECORDS) + 1
    assert emr.find_by_write_key(KEY) == first
    assert emr.find_by_write_key("nope") is None
    assert not list(tmp_path.glob("*.tmp"))
    assert json.loads(emr.path.read_text())["records"][-1]["id"] == f"EMR-{KEY}"


def test_record_id_collision_with_other_key_raises(emr):
    rec = record_from_entry(fx.entries_by_id()["E-004"], KEY)
    emr.write(rec, KEY)
    with pytest.raises(ValueError):
        emr.write(rec, write_key("devin-emr-2", "E-004"))


def test_down_always_raises(emr, monkeypatch):
    monkeypatch.setenv("EMR_MODE", "down")
    for _ in range(5):
        with pytest.raises(EmrUnavailable):
            emr.get_records(["P-001"])
    with pytest.raises(EmrUnavailable):
        emr.write(record_from_entry(fx.entries_by_id()["E-001"], KEY), KEY)
    assert len(emr.all_records()) == len(fx.EMR_RECORDS)


def test_flaky_fails_twice_per_operation_then_succeeds(emr, monkeypatch):
    monkeypatch.setenv("EMR_MODE", "flaky")
    for op in (lambda e: e.get_records(["P-002"]), lambda e: e.find_by_write_key(KEY)):
        for _ in range(emr_mock.FLAKY_FAILURES):
            with pytest.raises(EmrUnavailable):
                op(MockEmr(emr.path))  # fresh instance per call, as tools do
        op(MockEmr(emr.path))
        op(emr)
    assert emr.get_records(["P-002"])[0].id == "EMR-1002"


def test_mode_file_overrides_env(tmp_path, monkeypatch):
    monkeypatch.setenv("AGENT_ID", "devin")
    monkeypatch.setenv("EMR_MODE", "down")
    emr = MockEmr(tmp_path / "emr.devin.json")
    assert emr.mode_file == tmp_path / "emr_mode.devin"
    emr.mode_file.write_text("up\n")
    assert emr.get_records(["P-002"])
    emr.mode_file.write_text("down")
    with pytest.raises(EmrUnavailable):
        emr.get_records(["P-002"])
    emr.mode_file.write_text("bogus")
    with pytest.raises(ValueError):
        emr.mode()


def test_default_mode_is_up(emr):
    assert emr.mode().value == "up"
