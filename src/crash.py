"""Where the crash lands: the slow point and the self-kill, chosen by CRASH_AT.

Moved from the quickstart's crash_test.py (which stays unchanged as the L1 reference) and
generalised from "step 2" to any tool:

    CRASH_AT=fetch_emr_state        slow point at the start of fetch_emr_state (L2 default)
    CRASH_AT=write_entry:E-004      slow point at the start of write_entry for entry E-004 (L5)
    CRASH_AT=none                   no slow point

The slow point sleeps CRASH_DELAY_SECONDS so there is a window to aim a kill at. If the run
was started with kill_after_seconds, the slow point kills the process that many seconds
into its own sleep, on the tool's own thread, so the kill never lands after the slow point. As in the quickstart, the armed value is read AND cleared by the first
slow point that runs, so one request arms exactly one kill, and the fresh process after the
restart starts disarmed: the re-run slow point just sleeps and finishes.
"""

from __future__ import annotations

import os
import time

_armed_kill_seconds: int | None = None


def crash_target() -> tuple[str, str | None] | None:
    """Parse CRASH_AT into (tool, entry_id or None). None means no slow point."""
    raw = os.environ.get("CRASH_AT", "fetch_emr_state").strip()
    if not raw or raw.lower() == "none":
        return None
    tool, _, entry = raw.partition(":")
    return tool, (entry or None)


def is_crash_point(tool: str, entry_id: str | None = None) -> bool:
    target = crash_target()
    if target is None:
        return False
    t_tool, t_entry = target
    return t_tool == tool and (t_entry is None or t_entry == entry_id)


def note_self_kill(delay_seconds: int | None) -> None:
    """Record how far into the slow point this process should kill itself. None disarms."""
    global _armed_kill_seconds
    _armed_kill_seconds = delay_seconds if delay_seconds and delay_seconds > 0 else None


def _take_armed() -> int | None:
    global _armed_kill_seconds
    armed, _armed_kill_seconds = _armed_kill_seconds, None
    return armed


def _die(after_seconds: int) -> None:
    """os._exit(1): a real crash, not a shutdown. No finally blocks, no atexit, no flush of the tool."""
    print(f">>> CRASH: killing this process {after_seconds}s into the slow step (kill_after_seconds)", flush=True)
    os._exit(1)


def slow_point(tool: str, entry_id: str | None = None) -> None:
    """Sleep here if CRASH_AT names this tool (and entry); arm the self-kill if requested."""
    if not is_crash_point(tool, entry_id):
        return
    delay = int(os.environ.get("CRASH_DELAY_SECONDS", "10"))
    where = f"{tool}:{entry_id}" if entry_id else tool
    armed = _take_armed()
    if armed:
        # The kill runs on this thread, inside the slow point, so it always lands before whatever
        # the tool does next (for write_entry: before the EMR write), even if armed > delay.
        print(f">>> SLOW POINT {where}: working; this process kills itself {armed}s in "
              "(kill_after_seconds). It resumes on restart.", flush=True)
        time.sleep(armed)
        _die(armed)
        return
    print(f">>> SLOW POINT {where}: working for ~{delay}s. KILL THE APP NOW to test crash "
          "recovery (POST /crash/kill, or kill -9). It resumes on restart.", flush=True)
    time.sleep(delay)
