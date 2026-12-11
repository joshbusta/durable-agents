import json
import os
import socket
import subprocess
import sys
from pathlib import Path

import pytest

from src import fixtures as fx
from src import rules
from src.contracts import Decision, FlagKind, WriteOutcome, flag_id, write_key
from src.emr_mock import MockEmr
from src.graph.conn import connect, rows
from src.graph.queries import duplicate_report
from src.graph.repo import RelateDowntimeLog
from src.graph.seed import seed
from src.paper_entries import add_late_entry
from src.tools.deps import Deps
from src.tools.reconcile_entry import reconcile_entry_impl
from src.tools.write_entry import write_entry_impl

RUN = "devin-emr-12"
ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def db(tmp_path, monkeypatch):
    path = tmp_path / "memory.devin.rl"
    monkeypatch.setenv("RELATE_PATH", str(path))
    with connect() as conn:
        seed(conn)
    return path


@pytest.fixture
def deps(db, tmp_path, monkeypatch):
    monkeypatch.setenv("CRASH_AT", "none")
    monkeypatch.delenv("EMR_MODE", raising=False)
    monkeypatch.delenv("AGENT_ID", raising=False)
    return Deps(
        emr=MockEmr(tmp_path / "emr.devin.json"),
        log=RelateDowntimeLog(),
        reconcile=lambda run_id, entry, records: rules.reconcile(entry, records, run_id),
        check_before_write=rules.check_before_write,
    )


def test_add_late_entry_is_idempotent(db):
    assert add_late_entry("E-004P") is True
    assert add_late_entry("E-004P") is False
    with connect() as conn:
        found = rows(conn, "MATCH (e:DowntimeEntry {id: 'E-004P'}) RETURN e.late AS late")
        assert found == [{"late": True}]
        assert all(r["dupes"] == 0 for r in duplicate_report(conn))


@pytest.mark.parametrize("entry_id", ["E-001", "E-999", ""])
def test_add_late_entry_rejects_non_late_ids(db, entry_id):
    with pytest.raises(ValueError, match="not a late paper entry"):
        add_late_entry(entry_id)
    with connect() as conn:
        assert rows(conn, "MATCH (e:DowntimeEntry) RETURN count(e) AS n")[0]["n"] == len(fx.DOWNTIME_QUEUE)


def test_late_entry_never_joins_the_queue(db):
    add_late_entry("E-004P")
    assert "E-004P" not in {e.id for e in RelateDowntimeLog().list_queue(RUN)}


def test_paper_duplicate_caught_by_check_then_write(deps):
    records_before = deps.emr.get_records([p["id"] for p in fx.PATIENTS])

    decided = json.loads(reconcile_entry_impl(RUN, "E-004", deps))
    assert decided["outcome"] == Decision.STILL_NEEDED.value

    assert add_late_entry("E-004P") is True  # arrives "while the agent is down"

    result = json.loads(write_entry_impl(RUN, "E-004", deps))
    assert result["outcome"] == WriteOutcome.FLAGGED_DUPLICATE.value
    assert result["flag_id"] == flag_id(RUN, "E-004")
    assert sorted(result["cited_entry_ids"]) == ["E-004", "E-004P"]

    assert deps.emr.find_by_write_key(write_key(RUN, "E-004")) is None
    assert deps.emr.get_records([p["id"] for p in fx.PATIENTS]) == records_before

    with connect() as conn:
        flag = rows(
            conn,
            "MATCH (f:Flag {id: $id})-[:CITES]->(e:DowntimeEntry) "
            "RETURN f.kind AS kind, f.status AS status, collect(e.id) AS cited",
            {"id": flag_id(RUN, "E-004")},
        )
        assert len(flag) == 1
        assert flag[0]["kind"] == FlagKind.DUPLICATE.value
        assert flag[0]["status"] == "OPEN"
        assert sorted(flag[0]["cited"]) == ["E-004", "E-004P"]


def test_rerun_after_crash_does_not_duplicate_anything(deps):
    reconcile_entry_impl(RUN, "E-004", deps)
    add_late_entry("E-004P")
    first = json.loads(write_entry_impl(RUN, "E-004", deps))
    again = json.loads(write_entry_impl(RUN, "E-004", deps))  # the interrupted step re-runs
    assert again == first
    assert deps.emr.find_by_write_key(write_key(RUN, "E-004")) is None
    with connect() as conn:
        assert rows(conn, "MATCH (f:Flag) RETURN count(f) AS n")[0]["n"] == 1
        assert all(r["dupes"] == 0 for r in duplicate_report(conn))


def test_without_the_duplicate_e004_is_written_once(deps):
    reconcile_entry_impl(RUN, "E-004", deps)
    result = json.loads(write_entry_impl(RUN, "E-004", deps))
    assert result["outcome"] == WriteOutcome.WRITTEN.value
    assert deps.emr.find_by_write_key(write_key(RUN, "E-004")) is not None


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _inject(env, *args, cwd=ROOT):
    return subprocess.run(
        [sys.executable, str(ROOT / "scripts/inject_paper_duplicate.py"), *args],
        cwd=cwd,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )


def test_inject_script_adds_once(db):
    env = {**os.environ, "APP_PORT": str(_free_port())}
    first = _inject(env)
    assert first.returncode == 0, first.stdout + first.stderr
    assert "E-004P added to" in first.stdout
    second = _inject(env)
    assert second.returncode == 0
    assert "E-004P already in" in second.stdout
    bad = _inject(env, "E-001")
    assert bad.returncode == 2
    assert "not a late paper entry" in bad.stdout


def test_inject_script_refuses_while_app_is_up(db):
    with socket.socket() as server:
        server.bind(("127.0.0.1", 0))
        server.listen()
        env = {**os.environ, "APP_PORT": str(server.getsockname()[1])}
        refused = _inject(env)
    assert refused.returncode == 2
    assert "refusing" in refused.stdout
    with connect() as conn:
        assert rows(conn, "MATCH (e:DowntimeEntry {id: 'E-004P'}) RETURN count(e) AS n")[0]["n"] == 0


def test_inject_script_reads_unset_vars_from_dotenv(db, tmp_path):
    (tmp_path / ".env").write_text(f"RELATE_PATH={db}\nAPP_PORT={_free_port()}\n")
    env = {k: v for k, v in os.environ.items() if k not in ("RELATE_PATH", "APP_PORT")}
    added = _inject(env, cwd=tmp_path)
    assert added.returncode == 0, added.stdout + added.stderr
    assert f"E-004P added to {db}" in added.stdout
