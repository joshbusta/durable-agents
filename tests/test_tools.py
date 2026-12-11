"""Tool logic against the real backends (Relate graph, rules, JSON MockEmr): offline, no LLM, no Dapr."""

import json

import pytest

from src import emr_mock
from src.contracts import write_key
from src.fixtures import E_004P, EXPECTED_DECISIONS
from src.graph.conn import connect
from src.graph.queries import duplicate_report, provenance
from src.graph.repo import upsert_entry
from src.graph.seed import seed
from src.tools import ALL_TOOLS
from src.tools.deps import build_deps, set_deps
from src.tools.fetch_emr_state import fetch_emr_state_impl
from src.tools.load_queue import load_queue_impl
from src.tools.reconcile_entry import reconcile_entry_impl
from src.tools.write_entry import write_entry_impl

RUN = "cc-emr-900"


@pytest.fixture
def relate_path(tmp_path, monkeypatch):
    path = str(tmp_path / "memory.test.rl")
    monkeypatch.setenv("RELATE_PATH", path)
    with connect(path) as conn:
        seed(conn)
    return path


@pytest.fixture
def emr_path(tmp_path, monkeypatch, relate_path):
    monkeypatch.setenv("CRASH_AT", "none")
    monkeypatch.setenv("EMR_MODE", "up")
    monkeypatch.setenv("TOOL_RETRY_FIRST_DELAY", "0")
    monkeypatch.delenv("AGENT_ID", raising=False)  # no mode file next to the tmp EMR
    emr_mock.reset_flaky_counters()
    return str(tmp_path / "emr.test.json")


@pytest.fixture
def deps(emr_path, relate_path):
    d = build_deps(emr_path=emr_path, relate_path=relate_path)
    set_deps(d)
    yield d
    set_deps(None)


def _run_all(deps):
    queue = json.loads(load_queue_impl(RUN, deps))
    json.loads(fetch_emr_state_impl(RUN, deps))
    decisions, writes = {}, {}
    for eid in queue["entry_ids"]:
        decisions[eid] = json.loads(reconcile_entry_impl(RUN, eid, deps))["outcome"]
        writes[eid] = json.loads(write_entry_impl(RUN, eid, deps))
    return queue, decisions, writes


def _agent_records(deps, patient_id):
    return [r for r in deps.emr.get_records([patient_id]) if r.source == "agent"]


def test_tool_names_are_the_contract_names():
    # The runner names tools by the function __name__ (ARCHITECTURE §3).
    assert [t.func.__name__ for t in ALL_TOOLS] == ["load_queue", "fetch_emr_state", "reconcile_entry",
                                                     "write_entry"]


def test_full_run_matches_fixture_expectations(deps):
    queue, decisions, writes = _run_all(deps)
    assert queue["entry_ids"] == ["E-001", "E-002", "E-003", "E-004"]
    assert decisions == {k: v.value for k, v in EXPECTED_DECISIONS.items()}
    assert {k: v["outcome"] for k, v in writes.items()} == {
        "E-001": "WRITTEN", "E-002": "SKIPPED_DONE", "E-003": "FLAGGED_CONFLICT", "E-004": "WRITTEN"}
    assert writes["E-001"]["emr_record_id"] == emr_mock.emr_record_id(write_key(RUN, "E-001"))
    assert writes["E-003"]["flag_id"] == f"{RUN}:flag:E-003"


def test_write_is_exactly_once_across_a_process_restart(emr_path, relate_path):
    # First "process": the write lands in the JSON EMR, then the process dies.
    first = build_deps(emr_path=emr_path, relate_path=relate_path)
    json.loads(reconcile_entry_impl(RUN, "E-001", first))
    assert json.loads(write_entry_impl(RUN, "E-001", first))["outcome"] == "WRITTEN"
    # Fresh "process": new deps, same EMR and graph files. The interrupted write re-runs.
    second = build_deps(emr_path=emr_path, relate_path=relate_path)
    again = json.loads(write_entry_impl(RUN, "E-001", second))
    assert again["outcome"] == "ALREADY_WRITTEN"
    assert len(_agent_records(second, "P-001")) == 1
    with connect(relate_path) as conn:
        assert [r for r in duplicate_report(conn) if r["dupes"]] == []
        rows = provenance(conn, RUN)
    assert [(r["entry"], r["status"], r["decision"]) for r in rows] == [("E-001", "DONE", "STILL_NEEDED")]


def test_paper_duplicate_added_before_rerun_is_flagged_not_written(deps, relate_path):
    # The L5 story: reconcile said STILL_NEEDED, then a late paper entry appears while the app
    # is down; the re-run write_entry re-reads the log and flags instead of writing twice.
    assert json.loads(reconcile_entry_impl(RUN, "E-004", deps))["outcome"] == "STILL_NEEDED"
    with connect(relate_path) as conn:
        assert upsert_entry(conn, E_004P)
    result = json.loads(write_entry_impl(RUN, "E-004", deps))
    assert result["outcome"] == "FLAGGED_DUPLICATE"
    assert result["cited_entry_ids"] == ["E-004", "E-004P"]
    assert _agent_records(deps, "P-004") == []


def test_outputs_carry_opaque_ids_only(deps):
    queue, _, writes = _run_all(deps)
    blob = json.dumps(queue) + json.dumps(writes) + reconcile_entry_impl(RUN, "E-003", deps)
    for detail in ("MED-", "VS-BP", " mg", "units", "RN-SYN", "Synthetic "):
        assert detail not in blob


def test_rejects_bad_run_id_and_unqueued_entry(deps):
    with pytest.raises(ValueError):
        load_queue_impl("inc-42", deps)
    with pytest.raises(ValueError):
        write_entry_impl(RUN, "E-004P", deps)  # a late paper entry, never in the queue


def test_flaky_emr_is_retried_inside_the_tool(emr_path, relate_path, monkeypatch, capsys):
    d = build_deps(emr_path=emr_path, relate_path=relate_path)  # seeds the EMR file while the mode is still up
    monkeypatch.setenv("EMR_MODE", "flaky")
    load_queue_impl(RUN, d)
    snapshot = json.loads(fetch_emr_state_impl(RUN, d))
    assert snapshot["record_ids"] == ["EMR-1002", "EMR-1003"]  # queued patients only (P-005 is not queued)
    assert capsys.readouterr().out.count(">>> RETRY fetch_emr_state") == 2


def test_down_emr_fails_the_tool_after_bounded_retries(emr_path, relate_path, monkeypatch):
    d = build_deps(emr_path=emr_path, relate_path=relate_path)
    monkeypatch.setenv("EMR_MODE", "down")
    with pytest.raises(emr_mock.EmrUnavailable):
        fetch_emr_state_impl(RUN, d)


def test_full_run_leaves_a_clean_provenance_graph(deps, relate_path):
    _run_all(deps)
    _run_all(deps)  # a second pass (e.g. a naive re-run) MERGEs onto the same nodes
    with connect(relate_path) as conn:
        assert [r for r in duplicate_report(conn) if r["dupes"]] == []
        rows = provenance(conn, RUN)
    assert [(r["entry"], r["status"]) for r in rows] == [
        ("E-001", "DONE"), ("E-002", "SKIPPED"), ("E-003", "FLAGGED"), ("E-004", "DONE")]


def test_default_log_is_the_relate_graph(monkeypatch, tmp_path):
    from src.graph.repo import RelateDowntimeLog
    from src.tools.deps import default_relate_path

    monkeypatch.delenv("RELATE_PATH", raising=False)
    monkeypatch.setenv("AGENT_ID", "cc")
    assert default_relate_path() == "data/memory.cc.rl"
    assert isinstance(build_deps(emr_path=str(tmp_path / "emr.json")).log, RelateDowntimeLog)
