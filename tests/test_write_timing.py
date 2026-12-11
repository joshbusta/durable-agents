"""write_entry exactly-once under crashes (T-21): where the kill lands, and the post-hoc duplicate flag.

Backends: JSON MockEmr and a seeded Relate file in tmp_path; offline, no LLM, no Dapr. A crash is
simulated by raising at the chosen point; a fresh `build_deps` stands in for the restarted process.
"""

import json

import pytest

from src import crash, emr_mock
from src.contracts import flag_id, write_key
from src.fixtures import E_004P
from src.graph.conn import connect, rows
from src.graph.queries import duplicate_report
from src.graph.repo import upsert_entry
from src.graph.seed import seed
from src.tools.deps import build_deps
from src.tools.reconcile_entry import reconcile_entry_impl
from src.tools.write_entry import write_entry_impl

RUN = "devin-emr-21"
KEY = write_key(RUN, "E-004")


class SimulatedCrash(BaseException):
    """BaseException, like os._exit, so no `except Exception` in the tool can swallow it."""


class Spy:
    """Delegates to a backend, logs each call, and optionally 'crashes' before/after one method."""

    def __init__(self, inner, events, crash_before=None, crash_after=None):
        self._inner, self._events = inner, events
        self._before, self._after = crash_before, crash_after

    def __getattr__(self, name):
        attr = getattr(self._inner, name)
        if not callable(attr):
            return attr

        def call(*args, **kwargs):
            self._events.append(name)
            if name == self._before:
                raise SimulatedCrash(f"before {name}")
            out = attr(*args, **kwargs)
            if name == self._after:
                raise SimulatedCrash(f"after {name}")
            return out

        return call


@pytest.fixture
def paths(tmp_path, monkeypatch):
    relate_path = str(tmp_path / "memory.devin.rl")
    with connect(relate_path) as conn:
        seed(conn)
    monkeypatch.setenv("RELATE_PATH", relate_path)
    monkeypatch.setenv("CRASH_AT", "none")
    monkeypatch.setenv("EMR_MODE", "up")
    monkeypatch.setenv("TOOL_RETRY_FIRST_DELAY", "0")
    monkeypatch.delenv("AGENT_ID", raising=False)
    emr_mock.reset_flaky_counters()
    crash.note_self_kill(None)
    yield str(tmp_path / "emr.devin.json"), relate_path
    crash.note_self_kill(None)


def _fresh(paths, events=None, emr_crash=(None, None), log_crash=(None, None)):
    d = build_deps(emr_path=paths[0], relate_path=paths[1])
    if events is not None:
        d.emr = Spy(d.emr, events, *emr_crash)
        d.log = Spy(d.log, events, *log_crash)
    return d


def _records_with_key(paths):
    return [r for r in build_deps(emr_path=paths[0], relate_path=paths[1]).emr.all_records() if r.write_key == KEY]


def _q(paths, query, params=None):
    with connect(paths[1]) as conn:
        return rows(conn, query, params)


def _assert_exactly_once(paths):
    assert len(_records_with_key(paths)) == 1
    assert _q(paths, "MATCH (w:EmrWrite {id: $k}) RETURN w.status AS s", {"k": KEY}) == [{"s": "DONE"}]
    with connect(paths[1]) as conn:
        assert [r for r in duplicate_report(conn) if r["dupes"]] == []


# --- a. CRASH_AT=write_entry:E-004 kills BEFORE the EMR write ------------------------------------


@pytest.mark.parametrize("armed", [1, 5, 600], ids=["kill<delay", "kill=delay", "kill>delay"])
def test_self_kill_lands_before_the_emr_write(paths, monkeypatch, armed):
    monkeypatch.setenv("CRASH_AT", "write_entry:E-004")
    monkeypatch.setenv("CRASH_DELAY_SECONDS", "5")
    events: list[str] = []
    monkeypatch.setattr(crash.time, "sleep", lambda s: events.append(f"sleep:{s}"))

    def die(after):
        events.append("kill")
        raise SimulatedCrash("os._exit")

    monkeypatch.setattr(crash, "_die", die)
    first = _fresh(paths, events)
    reconcile_entry_impl(RUN, "E-004", first)
    events.clear()
    crash.note_self_kill(armed)
    with pytest.raises(SimulatedCrash):
        write_entry_impl(RUN, "E-004", first)
    # The kill fired inside the slow point, before the tool touched the EMR at all.
    assert events == [f"sleep:{armed}", "kill"]
    assert _records_with_key(paths) == []
    assert _q(paths, "MATCH (w:EmrWrite) RETURN w.id AS id") == []

    # Restarted process: disarmed, so the slow point just sleeps, then the write lands once.
    events.clear()
    again = json.loads(write_entry_impl(RUN, "E-004", _fresh(paths, events)))
    assert again["outcome"] == "WRITTEN"
    assert events[0] == "sleep:5" and "kill" not in events
    assert events.index("write") > 0
    _assert_exactly_once(paths)


def test_slow_point_runs_before_any_emr_access(paths, monkeypatch):
    # The external kill (POST /crash/kill, kill -9) is aimed at the slow point's sleep, so that
    # sleep must come before the idempotency lookup, the re-read and the write.
    monkeypatch.setenv("CRASH_AT", "write_entry:E-004")
    monkeypatch.setenv("CRASH_DELAY_SECONDS", "7")
    events: list[str] = []
    monkeypatch.setattr(crash.time, "sleep", lambda s: events.append("slow_point"))
    d = _fresh(paths, events)
    reconcile_entry_impl(RUN, "E-004", d)
    events.clear()
    write_entry_impl(RUN, "E-004", d)
    emr_calls = [i for i, e in enumerate(events) if e in ("find_by_write_key", "get_records", "write")]
    assert events.count("slow_point") == 1 and emr_calls
    assert events.index("slow_point") < min(emr_calls)


# --- every crash window inside write_entry: exactly one EMR record per write_key --------------------


@pytest.mark.parametrize(
    ("window", "emr_crash", "log_crash", "rerun_outcome"),
    [
        ("before EMR write", ("write", None), (None, None), "WRITTEN"),
        ("between EMR write and record_write", (None, "write"), (None, None), "ALREADY_WRITTEN"),
        ("after record_write", (None, None), (None, "record_write"), "ALREADY_WRITTEN"),
    ],
)
def test_crash_window_rerun_is_exactly_once(paths, window, emr_crash, log_crash, rerun_outcome):
    first = _fresh(paths, [], emr_crash, log_crash)
    reconcile_entry_impl(RUN, "E-004", first)
    with pytest.raises(SimulatedCrash):
        write_entry_impl(RUN, "E-004", first)
    # The orchestrator cannot tell where it died, so it re-runs the whole tool, maybe more than once.
    for _ in range(2):
        out = json.loads(write_entry_impl(RUN, "E-004", _fresh(paths)))
        assert out["outcome"] == rerun_outcome
        assert out["flag_id"] is None
        rerun_outcome = "ALREADY_WRITTEN"
    _assert_exactly_once(paths)


# --- b. post-hoc duplicate flag on the ALREADY_WRITTEN path ---------------------------------------


def _flag_rows(paths):
    return _q(
        paths,
        "MATCH (f:Flag)-[:CITES]->(e:DowntimeEntry) RETURN f.id AS id, f.kind AS kind, f.status AS status, "
        "e.id AS cites ORDER BY cites",
    )


def test_late_duplicate_after_the_write_landed_is_flagged_post_hoc(paths):
    first = _fresh(paths, [], (None, "write"))  # dies right after the EMR write
    reconcile_entry_impl(RUN, "E-004", first)
    with pytest.raises(SimulatedCrash):
        write_entry_impl(RUN, "E-004", first)
    with connect(paths[1]) as conn:  # the paper duplicate is entered while the app is down
        assert upsert_entry(conn, E_004P)

    for _ in range(2):  # replay-safe: a second re-run adds nothing
        out = json.loads(write_entry_impl(RUN, "E-004", _fresh(paths)))
        assert out["outcome"] == "ALREADY_WRITTEN"
        assert out["flag_id"] == flag_id(RUN, "E-004")
        assert out["cited_entry_ids"] == ["E-004", "E-004P"]

    _assert_exactly_once(paths)  # the write is never undone
    fid = flag_id(RUN, "E-004")
    assert _flag_rows(paths) == [
        {"id": fid, "kind": "DUPLICATE", "status": "OPEN", "cites": "E-004"},
        {"id": fid, "kind": "DUPLICATE", "status": "OPEN", "cites": "E-004P"},
    ]
    assert _q(paths, "MATCH (w:EmrWrite {id: $k}) RETURN w.flag_id AS f", {"k": KEY}) == [{"f": fid}]


def test_post_hoc_flag_keeps_a_clinicians_status(paths):
    d = _fresh(paths)
    reconcile_entry_impl(RUN, "E-004", d)
    assert json.loads(write_entry_impl(RUN, "E-004", d))["outcome"] == "WRITTEN"
    with connect(paths[1]) as conn:
        upsert_entry(conn, E_004P)
    write_entry_impl(RUN, "E-004", d)
    _q(paths, "MATCH (f:Flag {id: $f}) SET f.status = 'REVIEWED'", {"f": flag_id(RUN, "E-004")})
    write_entry_impl(RUN, "E-004", _fresh(paths))
    assert {r["status"] for r in _flag_rows(paths)} == {"REVIEWED"}


def test_already_written_without_a_paper_duplicate_raises_no_flag(paths):
    d = _fresh(paths)
    reconcile_entry_impl(RUN, "E-004", d)
    write_entry_impl(RUN, "E-004", d)
    out = json.loads(write_entry_impl(RUN, "E-004", _fresh(paths)))
    assert (out["outcome"], out["flag_id"], out["cited_entry_ids"]) == ("ALREADY_WRITTEN", None, [])
    assert _flag_rows(paths) == []
