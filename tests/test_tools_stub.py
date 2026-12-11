"""T-04 tool logic against the in-memory stubs: offline, no LLM, no Dapr."""

import json

import pytest

from src.contracts import write_key
from src.stubs import STUB_LATE_DUPLICATE, InMemoryEmr
from src.tools import ALL_TOOLS
from src.tools.deps import set_deps, stub_deps
from src.tools.fetch_emr_state import fetch_emr_state_impl
from src.tools.load_queue import load_queue_impl
from src.tools.reconcile_entry import reconcile_entry_impl
from src.tools.write_entry import write_entry_impl

RUN = "cc-emr-900"


@pytest.fixture
def deps(monkeypatch):
    monkeypatch.setenv("CRASH_AT", "none")
    d = stub_deps()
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


def test_tool_names_are_the_contract_names():
    # The runner names tools by the function __name__ (ARCHITECTURE §3).
    assert [t.func.__name__ for t in ALL_TOOLS] == ["load_queue", "fetch_emr_state", "reconcile_entry",
                                                     "write_entry"]


def test_full_run_outcomes(deps):
    queue, decisions, writes = _run_all(deps)
    assert queue["entry_ids"] == ["E-001", "E-002", "E-003", "E-004"]
    assert decisions == {"E-001": "STILL_NEEDED", "E-002": "DONE_ON_PAPER", "E-003": "CONTRADICTED",
                         "E-004": "STILL_NEEDED"}
    assert {k: v["outcome"] for k, v in writes.items()} == {
        "E-001": "WRITTEN", "E-002": "SKIPPED_DONE", "E-003": "FLAGGED_CONFLICT", "E-004": "WRITTEN"}
    assert writes["E-003"]["flag_id"] == f"{RUN}:flag:E-003"
    assert len(deps.log.decisions) == 4 and len(deps.log.writes) == 4


def test_rerun_of_write_is_idempotent(deps):
    _run_all(deps)
    again = json.loads(write_entry_impl(RUN, "E-001", deps))
    assert again["outcome"] == "ALREADY_WRITTEN"
    agent_records = [r for r in deps.emr.get_records(["P-001"]) if r.source == "agent"]
    assert len(agent_records) == 1 and agent_records[0].write_key == write_key(RUN, "E-001")


def test_paper_duplicate_injected_before_rerun_is_flagged_not_written(deps):
    # The L5 story: reconcile said STILL_NEEDED, then a late paper entry appears while the app
    # is down; the re-run write_entry re-reads the log and flags instead of writing twice.
    assert json.loads(reconcile_entry_impl(RUN, "E-004", deps))["outcome"] == "STILL_NEEDED"
    deps.log.inject(STUB_LATE_DUPLICATE)
    result = json.loads(write_entry_impl(RUN, "E-004", deps))
    assert result["outcome"] == "FLAGGED_DUPLICATE"
    assert result["cited_entry_ids"] == ["E-004", "E-004P"]
    assert [r for r in deps.emr.get_records(["P-004"]) if r.source == "agent"] == []


def test_outputs_carry_opaque_ids_only(deps):
    queue, _, writes = _run_all(deps)
    blob = json.dumps(queue) + json.dumps(writes) + reconcile_entry_impl(RUN, "E-003", deps)
    for detail in ("SYN-MED", " mg", "RN-"):
        assert detail not in blob


def test_rejects_bad_run_id_and_unqueued_entry(deps):
    with pytest.raises(ValueError):
        load_queue_impl("inc-42", deps)
    with pytest.raises(ValueError):
        write_entry_impl(RUN, "E-004P", deps)  # in the log, but not in the queue


def test_flaky_dependency_is_retried_inside_the_tool(deps, monkeypatch):
    monkeypatch.setenv("TOOL_RETRY_FIRST_DELAY", "0")
    calls = {"n": 0}
    real = InMemoryEmr.get_records

    def flaky(self, patient_ids):
        calls["n"] += 1
        if calls["n"] <= 2:
            raise ConnectionError("EMR flaky")
        return real(self, patient_ids)

    monkeypatch.setattr(InMemoryEmr, "get_records", flaky)
    load_queue_impl(RUN, deps)
    snapshot = json.loads(fetch_emr_state_impl(RUN, deps))
    assert calls["n"] == 3 and snapshot["record_ids"] == ["R-002", "R-003"]
