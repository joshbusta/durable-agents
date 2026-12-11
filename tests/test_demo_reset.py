"""T-23: scripts/demo_reset.py backs up, recreates and reseeds the demo files; refuses while the worker is up."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

from src.emr_mock import MockEmr
from src.fixtures import EMR_RECORDS
from src.graph.conn import connect, rows

_spec = importlib.util.spec_from_file_location("demo_reset", Path(__file__).parents[1] / "scripts" / "demo_reset.py")
demo_reset = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(demo_reset)


@pytest.fixture
def stale(tmp_path):
    """A data dir after a rehearsal: an extra EMR record, an extra graph node, ledger lines, EMR down."""
    emr = MockEmr(tmp_path / "emr.json")
    data = json.loads(emr.path.read_text())
    data["records"].append({**data["records"][0], "id": "EMR-STALE"})
    emr.path.write_text(json.dumps(data))
    with connect(tmp_path / "memory.rl") as conn:
        conn.execute("MERGE (:Stale {id: 'x'})")
    (tmp_path / "llm_calls.jsonl").write_text('{"run_id": "emr-42"}\n')
    (tmp_path / "emr_mode.demo").write_text("down\n")
    return tmp_path


def test_reset_backs_up_and_recreates(stale, monkeypatch, capsys):
    monkeypatch.setattr(demo_reset, "worker_answers", lambda port: False)
    assert demo_reset.main(["--data-dir", str(stale)]) == 0
    out = capsys.readouterr().out
    backups = sorted(p.name.split("-", 2)[2] for p in stale.glob("bak-*"))
    assert backups == ["emr.json", "llm_calls.jsonl", "memory.rl"]
    assert not (stale / "llm_calls.jsonl").exists()
    emr = MockEmr(stale / "emr.json", mode_file=stale / "emr_mode.demo")
    assert len(emr.all_records()) == len(EMR_RECORDS) and emr.mode() == "up"
    with connect(stale / "memory.rl") as conn:
        assert rows(conn, "MATCH (n:Stale) RETURN n") == []
        assert rows(conn, "MATCH (e:DowntimeEntry) RETURN count(e) AS n")[0]["n"] > 0
    assert "purge_workflow('emr-42', recursive=True)" in out and "DaprWorkflowClient" in out
    bak = next(stale.glob("bak-*-emr.json"))
    assert any(r["id"] == "EMR-STALE" for r in json.loads(bak.read_text())["records"])


def test_refuses_while_worker_answers_health(stale, monkeypatch, capsys):
    seen = []
    monkeypatch.setattr(demo_reset, "worker_answers", lambda port: seen.append(port) or True)
    assert demo_reset.main(["--data-dir", str(stale), "--port", "8000"]) == 2
    assert seen == [8000] and "refusing" in capsys.readouterr().out
    assert not list(stale.glob("bak-*")) and (stale / "emr_mode.demo").read_text() == "down\n"


def test_dry_run_changes_nothing(stale, monkeypatch, capsys):
    monkeypatch.setattr(demo_reset, "worker_answers", lambda port: False)
    assert demo_reset.main(["--data-dir", str(stale), "--dry-run"]) == 0
    assert "would move" in capsys.readouterr().out and not list(stale.glob("bak-*"))


def test_worker_answers_is_false_when_nothing_listens():
    assert demo_reset.worker_answers(1) is False


def test_purge_command_compiles():
    cmd = demo_reset.PURGE_COMMAND.format(run_id="emr-42")
    code = cmd.split('-c "', 1)[1].rstrip('"')
    compile(code, "<purge>", "exec")


def test_purge_command_only_changes_nothing(stale, monkeypatch, capsys):
    monkeypatch.setattr(demo_reset, "worker_answers", lambda port: True)
    assert demo_reset.main(["--data-dir", str(stale), "--purge-command"]) == 0
    assert capsys.readouterr().out.startswith("uv run python -c") and not list(stale.glob("bak-*"))
