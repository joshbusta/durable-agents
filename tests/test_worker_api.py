"""Worker HTTP API (ARCHITECTURE §5b) on the real backends (seeded temp Relate graph, JSON MockEmr).

Offline: no Dapr, no LLM. The router is mounted on a bare FastAPI app with a fake workflow client,
so src.app (which builds the runner) is never imported.
"""

import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from dapr.ext.workflow import WorkflowStatus
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src import emr_mock
from src.contracts import EmrMode
from src.graph.conn import connect
from src.graph.seed import seed
from src.tools.deps import build_deps, set_deps
from src.tools.fetch_emr_state import fetch_emr_state_impl
from src.tools.load_queue import load_queue_impl
from src.tools.reconcile_entry import reconcile_entry_impl
from src.tools.write_entry import write_entry_impl
from src.worker_api import router


class FakeWorkflowClient:
    def __init__(self, status=WorkflowStatus.RUNNING, error: Exception | None = None):
        self.status, self.error = status, error

    def get_workflow_state(self, instance_id, *, fetch_payloads=True):
        if self.error:
            raise self.error
        return None if self.status is None else SimpleNamespace(runtime_status=self.status)


@pytest.fixture
def deps(tmp_path, monkeypatch):
    relate_path = str(tmp_path / "memory.test.rl")
    monkeypatch.setenv("RELATE_PATH", relate_path)
    monkeypatch.setenv("AGENT_ID", "test")  # mode file: <tmp>/emr_mode.test
    monkeypatch.setenv("EMR_MODE", "up")
    monkeypatch.setenv("CRASH_AT", "none")
    monkeypatch.setenv("TOOL_RETRY_FIRST_DELAY", "0")
    emr_mock.reset_flaky_counters()
    with connect(relate_path) as conn:
        seed(conn)
    d = build_deps(emr_path=str(tmp_path / "emr.test.json"), relate_path=relate_path)
    set_deps(d)
    yield d
    set_deps(None)


@pytest.fixture
def app(deps):
    a = FastAPI()
    a.include_router(router)
    a.state.workflow_client = FakeWorkflowClient()
    return a


@pytest.fixture
def client(app):
    return TestClient(app)


def _run_all(run_id, deps):
    load_queue_impl(run_id, deps)
    fetch_emr_state_impl(run_id, deps)
    for eid in ("E-001", "E-002", "E-003", "E-004"):
        reconcile_entry_impl(run_id, eid, deps)
        write_entry_impl(run_id, eid, deps)


def test_health(client):
    body = client.get("/health").json()
    assert body["agent_id"] == "test" and isinstance(body["pid"], int)


def test_run_status_before_any_tool_ran(client):
    body = client.get("/runs/cc-emr-901").json()
    assert body == {"id": "cc-emr-901", "status": "RUNNING", "steps": [], "tool_log": []}


def test_run_status_after_a_full_run(client, deps):
    _run_all("cc-emr-902", deps)
    _run_all("cc-emr-9020", deps)  # a run whose ID shares a prefix must not leak into the first
    body = client.get("/runs/cc-emr-902").json()
    steps = {s["step"]: s["status"] for s in body["steps"]}
    assert list(steps)[:2] == ["load_queue", "fetch_emr_state"]
    assert steps["reconcile_entry:E-003"] == "CONTRADICTED"
    assert steps["write_entry:E-001"] == "WRITTEN"
    assert steps["write_entry:E-003"] == "FLAGGED_CONFLICT"
    assert len(steps) == 2 + 4 + 4
    assert len(body["tool_log"]) == 20  # last 20 of this run's 20 START/COMPLETE lines
    assert all(" run=cc-emr-902 " in ln + " " for ln in body["tool_log"])
    assert body["tool_log"][-1].startswith(">>> TOOL write_entry COMPLETE run=cc-emr-902 entry=E-004")


@pytest.mark.parametrize("fake, expected", [
    (FakeWorkflowClient(status=None), "NOT_FOUND"),
    (FakeWorkflowClient(status=WorkflowStatus.COMPLETED), "COMPLETED"),
    (FakeWorkflowClient(error=RuntimeError("sidecar not ready")), "UNKNOWN"),
    (None, "UNKNOWN"),
])
def test_run_status_maps_workflow_state(app, client, fake, expected):
    app.state.workflow_client = fake
    assert client.get("/runs/cc-emr-903").json()["status"] == expected


def test_run_status_rejects_bad_run_id(client):
    assert client.get("/runs/inc-42").status_code == 422


def test_emr_mode_round_trip_uses_the_file_mockemr_reads(client, deps, tmp_path):
    assert client.get("/emr/mode").json() == {"mode": "up"}
    assert client.post("/emr/mode", json={"mode": "down"}).json() == {"mode": "down"}
    assert (tmp_path / "emr_mode.test").read_text() == "down"
    assert deps.emr.mode() is EmrMode.DOWN  # the tools' own EMR client sees it
    assert client.get("/emr/mode").json() == {"mode": "down"}


def test_emr_mode_rejects_unknown_values(client):
    assert client.post("/emr/mode", json={"mode": "sideways"}).status_code == 422


def test_switching_to_flaky_rearms_the_two_failures(client, deps, capsys):
    load_queue_impl("cc-emr-904", deps)
    for _ in range(2):  # the second click must fail twice again, not pass straight through
        client.post("/emr/mode", json={"mode": "flaky"})
        capsys.readouterr()
        fetch_emr_state_impl("cc-emr-904", deps)
        assert capsys.readouterr().out.count(">>> RETRY fetch_emr_state") == 2


def test_paper_entries_is_idempotent_and_visible_to_check_then_write(client, deps):
    assert client.post("/paper-entries", json={"entry_id": "E-004P"}).json() == {"entry_id": "E-004P", "added": True}
    assert client.post("/paper-entries", json={"entry_id": "E-004P"}).json() == {"entry_id": "E-004P", "added": False}
    e004 = deps.log.get_entry("E-004")
    assert [e.id for e in deps.log.find_matching(e004.patient_id, e004.code, exclude_id="E-004")] == ["E-004P"]
    assert [e.id for e in deps.log.list_queue("cc-emr-905")] == ["E-001", "E-002", "E-003", "E-004"]


@pytest.mark.parametrize("entry_id", ["E-001", "E-999", ""])
def test_paper_entries_rejects_ids_outside_late_entries(client, entry_id):
    assert client.post("/paper-entries", json={"entry_id": entry_id}).status_code == 422


def test_provenance_rows_filtered_by_run(client, deps):
    _run_all("cc-emr-906", deps)
    _run_all("cc-emr-907", deps)
    body = client.get("/provenance", params={"run_id": "cc-emr-906"}).json()
    assert body["run_id"] == "cc-emr-906"
    assert [(r["entry"], r["status"], r["decision"]) for r in body["rows"]] == [
        ("E-001", "DONE", "STILL_NEEDED"), ("E-002", "SKIPPED", "DONE_ON_PAPER"),
        ("E-003", "FLAGGED", "CONTRADICTED"), ("E-004", "DONE", "STILL_NEEDED")]
    assert all(r["write_key"].startswith("cc-emr-906:write:") for r in body["rows"])
    assert len(client.get("/provenance").json()["rows"]) == 8


def test_provenance_rejects_bad_run_id(client):
    assert client.get("/provenance", params={"run_id": "nope"}).status_code == 422


@pytest.mark.parametrize("method, path, task", [("post", "/approve", "T-14")])
def test_unbacked_endpoints_return_501(client, method, path, task):
    r = getattr(client, method)(path)
    assert r.status_code == 501 and r.json() == {"pending": task}


def test_in_process_graph_access_queues_instead_of_failing(deps):
    # Relate refuses a 2nd open connection even in the same process ("storage locked"), so a
    # dashboard poll racing a tool write must wait for the lock in connect(), not fail the tool.
    errors, started = [], threading.Event()

    def hold():
        with connect():
            started.set()
            time.sleep(0.3)

    def poll():
        try:
            deps.log.list_queue("cc-emr-908")
        except Exception as e:  # noqa: BLE001
            errors.append(e)

    holder = threading.Thread(target=hold)
    holder.start()
    started.wait(2)
    poller = threading.Thread(target=poll)
    poller.start()
    holder.join()
    poller.join()
    assert errors == []


def test_tokens_reads_the_ledger(client, monkeypatch):
    sample = Path(__file__).parent / "fixtures" / "ledger_sample.jsonl"
    monkeypatch.setenv("LLM_LEDGER_PATH", str(sample))
    monkeypatch.setenv("BASELINE_DATA_DIR", str(sample.parent))  # fixtures/baseline_done marks the naive attempt
    body = client.get("/tokens", params={"run_id": "cc-emr-7"}).json()
    assert (body["durable"]["calls"], body["naive"]["calls"], body["durable"]["rerun"]) == (12, 21, 1)
    assert body["saved"]["tokens"] == 8550
    assert client.get("/tokens").json()["run_id"] == "cc-emr-7"
    assert client.get("/tokens", params={"run_id": "nope"}).status_code == 422


def test_tokens_without_a_ledger_is_empty_not_an_error(client, monkeypatch, tmp_path):
    monkeypatch.setenv("LLM_LEDGER_PATH", str(tmp_path / "none.jsonl"))
    r = client.get("/tokens")
    assert r.status_code == 200 and r.json()["durable"]["calls"] == 0 and r.json()["saved"] is None
