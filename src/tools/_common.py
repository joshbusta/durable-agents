"""Shared helpers for the tool modules: queue lookup and log lines."""

from __future__ import annotations

import collections
import threading

from src.contracts import DowntimeEntry
from src.tools.deps import Deps

# Recent `>>> TOOL` lines from THIS process, for the worker's GET /runs/{id} (T-17). After a restart
# it holds only what ran since the restart: replayed tools never print, so they never appear here.
_TOOL_LINES: collections.deque[str] = collections.deque(maxlen=500)
_tool_lines_lock = threading.Lock()


def recent_tool_lines(run_id: str, limit: int = 20) -> list[str]:
    """The last `limit` `>>> TOOL` lines for `run_id`, oldest first."""
    marker = f" run={run_id}"
    with _tool_lines_lock:
        mine = [ln for ln in _TOOL_LINES if marker + " " in ln + " "]
    return mine[-limit:]


def log_line(tool: str, phase: str, run_id: str, entry_id: str | None = None, detail: str = "") -> None:
    """`>>> TOOL <name> START|COMPLETE ...`: the markers the crash test and token report count."""
    who = f"run={run_id}" + (f" entry={entry_id}" if entry_id else "")
    line = f">>> TOOL {tool} {phase} {who}" + (f" -> {detail}" if detail else "")
    with _tool_lines_lock:
        _TOOL_LINES.append(line)
    print(line, flush=True)


def queued_entry(deps: Deps, run_id: str, entry_id: str) -> DowntimeEntry:
    """The entry, only if it is in this run's queue (the LLM cannot invent or widen the scope)."""
    for e in deps.log.list_queue(run_id):
        if e.id == entry_id:
            return e
    raise ValueError(f"entry {entry_id!r} is not in the downtime queue for {run_id}")
