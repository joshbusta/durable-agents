import json
import subprocess
import sys
from pathlib import Path

import pytest
import relate

from src import fixtures as fx
from src import rules
from src.contracts import (
    Decision,
    DowntimeLog,
    FlagKind,
    WriteOutcome,
    WriteResult,
    decision_id,
    flag_id,
    write_key,
)
from src.emr_mock import MockEmr
from src.graph.conn import connect, rows
from src.graph.queries import duplicate_report, provenance, provenance_line
from src.graph.repo import RelateDowntimeLog, upsert_entry
from src.graph.seed import seed

RUN = "devin-emr-1"
ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def db(tmp_path, monkeypatch):
    path = tmp_path / "memory.devin.rl"
    monkeypatch.setenv("RELATE_PATH", str(path))
    with connect() as conn:
        seed(conn)
    return path


@pytest.fixture
def log(db):
    return RelateDowntimeLog()


def _q(query, params=None):
    with connect() as conn:
        return rows(conn, query, params)


def _assert_no_dupes():
    with connect() as conn:
        bad = [r for r in duplicate_report(conn) if r["dupes"]]
    assert bad == []


def test_connect_requires_relate_path(monkeypatch):
    monkeypatch.delenv("RELATE_PATH", raising=False)
    with pytest.raises(RuntimeError, match="RELATE_PATH"), connect():
        pass


def test_seed_is_idempotent(db):
    with connect() as conn:
        seed(conn)
        seed(conn)
    counts = {r["label"]: r["n"] for r in _q("MATCH (n) UNWIND labels(n) AS label RETURN label, count(*) AS n")}
    assert counts == {"Patient": 5, "Encounter": 5, "Medication": 4, "Order": 4, "DowntimeEntry": 4}
    _assert_no_dupes()


def test_reads_round_trip_fixtures(log):
    assert isinstance(log, DowntimeLog)
    assert log.list_queue(RUN) == fx.DOWNTIME_QUEUE
    assert log.get_entry("E-003") == fx.entries_by_id()["E-003"]
    assert log.get_entry("E-404") is None
    assert log.get_entry("E-004P") is None


def test_late_entry_is_matchable_but_not_queued(log, db):
    assert log.find_matching("P-004", "MED-ONDA", exclude_id="E-004") == []
    with connect() as conn:
        assert upsert_entry(conn, fx.E_004P) is True
        assert upsert_entry(conn, fx.E_004P) is False
    assert [e.id for e in log.list_queue(RUN)] == ["E-001", "E-002", "E-003", "E-004"]
    assert log.find_matching("P-004", "MED-ONDA", exclude_id="E-004") == [fx.E_004P]
    assert log.find_matching("P-004", "MED-ACET", exclude_id="E-004") == []
    _assert_no_dupes()


def test_each_call_closes_its_connection(log, db):
    log.list_queue(RUN)
    log.record_step(RUN, "load_queue", "DONE")
    relate.connect(str(db)).close()  # would raise "storage locked" if a connection were kept open


def test_record_calls_are_replay_safe(log):
    entry = fx.entries_by_id()["E-003"]
    result = rules.reconcile(entry, fx.EMR_RECORDS, RUN)
    key = write_key(RUN, entry.id)
    write = WriteResult(
        run_id=RUN,
        entry_id=entry.id,
        write_key=key,
        outcome=WriteOutcome.FLAGGED_CONFLICT,
        flag_id=flag_id(RUN, entry.id),
        cited_entry_ids=[entry.id],
    )
    for _ in range(3):
        log.record_step(RUN, "reconcile_entry", "RUNNING")
        log.record_step(RUN, "reconcile_entry", "DONE")
        log.record_decision(result)
        fid = log.record_flag(RUN, entry.id, FlagKind.CONTRADICTION, [entry.id])
        log.record_write(write)
    assert fid == flag_id(RUN, entry.id)
    _assert_no_dupes()
    assert _q("MATCH (r:Run)-[:HAS_STEP]->(s:Step) RETURN r.id AS r, s.id AS s, s.status AS st") == [
        {"r": RUN, "s": f"{RUN}:reconcile_entry", "st": "DONE"}
    ]
    assert _q(
        "MATCH (:Run {id: $r})-[:MADE]->(d:Decision)-[:ABOUT]->(e:DowntimeEntry) "
        "RETURN d.id AS d, d.outcome AS o, e.id AS e",
        {"r": RUN},
    ) == [{"d": decision_id(RUN, "E-003"), "o": "CONTRADICTED", "e": "E-003"}]
    led_to = _q("MATCH (:Decision)-[:LED_TO]->(x) RETURN labels(x)[0] AS l, x.id AS id ORDER BY l")
    assert led_to == [{"l": "EmrWrite", "id": key}, {"l": "Flag", "id": fid}]
    assert _q("MATCH (f:Flag)-[:CITES]->(e) RETURN f.status AS s, f.kind AS k, e.id AS e") == [
        {"s": "OPEN", "k": "CONTRADICTION", "e": "E-003"}
    ]


def test_flag_status_survives_replay(log):
    log.record_flag(RUN, "E-004", FlagKind.DUPLICATE, ["E-004", "E-004P"])
    _q("MATCH (f:Flag) SET f.status = 'REVIEWED'")
    log.record_flag(RUN, "E-004", FlagKind.DUPLICATE, ["E-004P", "E-004"])
    assert _q("MATCH (f:Flag) RETURN f.status AS s") == [{"s": "REVIEWED"}]
    assert [r["e"] for r in _q("MATCH (:Flag)-[:CITES]->(e) RETURN e.id AS e ORDER BY e")] == ["E-004", "E-004P"]


def test_write_without_decision_has_no_led_to(log):
    log.record_write(
        WriteResult(run_id=RUN, entry_id="E-001", write_key=write_key(RUN, "E-001"), outcome=WriteOutcome.WRITTEN)
    )
    assert _q("MATCH ()-[r:LED_TO]->() RETURN count(r) AS n") == [{"n": 0}]
    assert _q("MATCH (d:Decision) RETURN count(d) AS n") == [{"n": 0}]


def test_duplicate_report_catches_dupes(db):
    with connect() as conn:
        conn.execute("CREATE (:Patient {id: 'P-001'})")
        conn.execute("MATCH (p:Patient {id: 'P-002'}), (e:Encounter {id: 'ENC-002'}) CREATE (p)-[:HAS_ENCOUNTER]->(e)")
        bad = {r["name"]: r["dupes"] for r in duplicate_report(conn) if r["dupes"]}
    assert bad == {"Patient.id": 1, "HAS_ENCOUNTER": 1}


def _full_run(log, emr, run_id, record_decisions=True):
    """What the tools do for one run (T-04 order), with the real T-03 rules and T-06 log.
    `record_decisions=False` mimics a resume: finished reconcile activities are replayed from history."""
    out = {}
    for entry in log.list_queue(run_id):
        records = emr.get_records([entry.patient_id])
        decision = rules.reconcile(entry, records, run_id)
        if record_decisions:
            log.record_decision(decision)
        key = write_key(run_id, entry.id)
        if emr.find_by_write_key(key):
            outcome, flag = WriteOutcome.ALREADY_WRITTEN, None
        elif decision.outcome is Decision.DONE_ON_PAPER:
            outcome, flag = WriteOutcome.SKIPPED_DONE, None
        elif decision.outcome is Decision.CONTRADICTED:
            outcome, flag = (
                WriteOutcome.FLAGGED_CONFLICT,
                log.record_flag(run_id, entry.id, FlagKind.CONTRADICTION, [entry.id]),
            )
        else:
            others = log.find_matching(entry.patient_id, entry.code, exclude_id=entry.id)
            verdict = rules.check_before_write(entry, records, others, key)
            if verdict.verdict.value == "FLAG_DUPLICATE":
                outcome = WriteOutcome.FLAGGED_DUPLICATE
                flag = log.record_flag(run_id, entry.id, FlagKind.DUPLICATE, verdict.cited_entry_ids)
            else:
                from src.emr_mock import record_from_entry

                emr.write(record_from_entry(entry, key), key)
                outcome, flag = WriteOutcome.WRITTEN, None
        log.record_write(WriteResult(run_id=run_id, entry_id=entry.id, write_key=key, outcome=outcome, flag_id=flag))
        out[entry.id] = outcome
    return out


def test_end_to_end_with_mock_emr_and_late_duplicate(log, tmp_path, monkeypatch):
    monkeypatch.delenv("EMR_MODE", raising=False)
    monkeypatch.delenv("AGENT_ID", raising=False)
    emr = MockEmr(tmp_path / "emr.devin.json")
    with connect() as conn:
        upsert_entry(conn, fx.E_004P)  # the paper duplicate arrives "while the app was down"
    first = _full_run(log, emr, RUN)
    assert first == {
        "E-001": WriteOutcome.WRITTEN,
        "E-002": WriteOutcome.SKIPPED_DONE,
        "E-003": WriteOutcome.FLAGGED_CONFLICT,
        "E-004": WriteOutcome.FLAGGED_DUPLICATE,
    }
    replay = _full_run(log, emr, RUN, record_decisions=False)  # writes re-run after a crash: nothing new
    assert replay["E-001"] is WriteOutcome.ALREADY_WRITTEN
    assert len([r for r in emr.all_records() if r.source == "agent"]) == 1
    _assert_no_dupes()
    with connect() as conn:
        prov = provenance(conn, RUN)
        assert provenance(conn, "devin-emr-2") == []
    assert [(r["entry"], r["status"], r["decision"]) for r in prov] == [
        ("E-001", "DONE", "STILL_NEEDED"),
        ("E-002", "SKIPPED", "DONE_ON_PAPER"),
        ("E-003", "FLAGGED", "CONTRADICTED"),
        ("E-004", "FLAGGED", "STILL_NEEDED"),
    ]
    assert {r["approved_by"] for r in prov} == {"not yet approved"}
    assert {r["written_by"] for r in prov} == {"agent"} and {r["entry_source"] for r in prov} == {"paper"}
    cites = _q("MATCH (f:Flag {id: $f})-[:CITES]->(e) RETURN e.id AS e ORDER BY e", {"f": flag_id(RUN, "E-004")})
    assert [c["e"] for c in cites] == ["E-004", "E-004P"]
    by_entry = {r["entry"]: r for r in prov}
    assert provenance_line(by_entry["E-004"]) == (
        "E-004 | FLAGGED | DUPLICATE | cites E-004, E-004P | decision STILL_NEEDED | not yet approved"
    )
    assert provenance_line(by_entry["E-003"]) == (
        "E-003 | FLAGGED | CONTRADICTION | cites E-003 | decision CONTRADICTED | not yet approved"
    )
    dup, conflict = by_entry["E-004"], by_entry["E-003"]
    assert (dup["flag_id"], dup["flag_kind"], dup["flag_status"], dup["cites"]) == (
        flag_id(RUN, "E-004"),
        "DUPLICATE",
        "OPEN",
        ["E-004", "E-004P"],
    )
    assert (conflict["flag_id"], conflict["flag_kind"], conflict["flag_status"], conflict["cites"]) == (
        flag_id(RUN, "E-003"),
        "CONTRADICTION",
        "OPEN",
        ["E-003"],
    )
    for unflagged in ("E-001", "E-002"):
        r = by_entry[unflagged]
        assert (r["flag_id"], r["flag_kind"], r["flag_status"], r["cites"]) == (None, None, None, None)
    assert len(prov) == 4  # the CITES fan-out never multiplies rows


def test_scripts_seed_twice_then_verify(tmp_path):
    env = {"RELATE_PATH": str(tmp_path / "memory.devin.rl"), "PATH": "/usr/bin:/bin"}
    for _ in range(2):
        seeded = subprocess.run(
            [sys.executable, "scripts/seed_graph.py"], cwd=ROOT, env=env, capture_output=True, text=True, check=False
        )
        assert seeded.returncode == 0, seeded.stderr
    verified = subprocess.run(
        [sys.executable, "scripts/verify_graph.py"], cwd=ROOT, env=env, capture_output=True, text=True, check=False
    )
    assert verified.returncode == 0, verified.stdout + verified.stderr
    assert "OK: 0 duplicates" in verified.stdout
    missing = subprocess.run(
        [sys.executable, "scripts/verify_graph.py"],
        cwd=ROOT,
        check=False,
        capture_output=True,
        text=True,
        env={**env, "RELATE_PATH": str(tmp_path / "nope.rl")},
    )
    assert missing.returncode == 1


def test_provenance_rows_are_opaque(log):
    log.record_write(
        WriteResult(run_id=RUN, entry_id="E-004", write_key=write_key(RUN, "E-004"), outcome=WriteOutcome.WRITTEN)
    )
    with connect() as conn:
        dumped = json.dumps(provenance(conn))
    assert not any(m["code"] in dumped or m["name"] in dumped for m in fx.MEDICATIONS)
