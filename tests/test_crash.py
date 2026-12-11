"""CRASH_AT parsing and the read-and-clear self-kill arming (src/crash.py)."""

from src import crash


def test_default_crash_point_is_the_second_tool(monkeypatch):
    monkeypatch.delenv("CRASH_AT", raising=False)
    assert crash.crash_target() == ("fetch_emr_state", None)
    assert crash.is_crash_point("fetch_emr_state")
    assert not crash.is_crash_point("load_queue")


def test_entry_specific_crash_point(monkeypatch):
    monkeypatch.setenv("CRASH_AT", "write_entry:E-004")
    assert crash.is_crash_point("write_entry", "E-004")
    assert not crash.is_crash_point("write_entry", "E-001")
    assert not crash.is_crash_point("fetch_emr_state")


def test_none_disables(monkeypatch):
    monkeypatch.setenv("CRASH_AT", "none")
    assert crash.crash_target() is None
    assert not crash.is_crash_point("fetch_emr_state")


def test_armed_kill_is_consumed_once(monkeypatch):
    monkeypatch.setenv("CRASH_AT", "fetch_emr_state")
    monkeypatch.setenv("CRASH_DELAY_SECONDS", "0")
    armed = []
    monkeypatch.setattr(crash.time, "sleep", lambda s: None)
    monkeypatch.setattr(crash, "_die", lambda s: armed.append(s))
    crash.note_self_kill(5)
    crash.slow_point("fetch_emr_state")
    crash.slow_point("fetch_emr_state")  # the re-run after restart must not arm a second kill
    assert armed == [5]
    crash.note_self_kill(0)  # zero / None disarms
    crash.slow_point("fetch_emr_state")
    assert armed == [5]
