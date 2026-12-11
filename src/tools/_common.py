"""Shared helpers for the tool modules: queue lookup and log lines."""

from __future__ import annotations

from src.contracts import DowntimeEntry
from src.tools.deps import Deps


def log_line(tool: str, phase: str, run_id: str, entry_id: str | None = None, detail: str = "") -> None:
    """`>>> TOOL <name> START|COMPLETE ...`: the markers the crash test and token report count."""
    who = f"run={run_id}" + (f" entry={entry_id}" if entry_id else "")
    print(f">>> TOOL {tool} {phase} {who}" + (f" -> {detail}" if detail else ""), flush=True)


def queued_entry(deps: Deps, run_id: str, entry_id: str) -> DowntimeEntry:
    """The entry, only if it is in this run's queue (the LLM cannot invent or widen the scope)."""
    for e in deps.log.list_queue(run_id):
        if e.id == entry_id:
            return e
    raise ValueError(f"entry {entry_id!r} is not in the downtime queue for {run_id}")
