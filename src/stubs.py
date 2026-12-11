"""In-memory stand-in for T-06's RelateDowntimeLog, backed by the real T-03 fixtures.

TEMPORARY: T-07 phase 2 replaces this with RelateDowntimeLog and deletes the file. The EMR,
rules and fixtures are already the real ones (src/emr_mock.py, src/rules.py, src/fixtures.py).
State lives in process memory: decisions, writes and flags recorded here do not survive a
crash until the Relate graph lands. EMR writes DO survive (MockEmr is a JSON file).
"""

from __future__ import annotations

import threading
from collections.abc import Sequence

from src.contracts import DowntimeEntry, FlagKind, ReconcileResult, WriteResult, flag_id, step_id


class InMemoryDowntimeLog:
    """DowntimeLog stand-in. record_* are keyed by deterministic IDs (MERGE semantics)."""

    def __init__(self, queue: Sequence[DowntimeEntry] | None = None) -> None:
        if queue is None:
            from src.fixtures import DOWNTIME_QUEUE

            queue = DOWNTIME_QUEUE
        self._lock = threading.Lock()
        self._queue = list(queue)
        self._entries: dict[str, DowntimeEntry] = {e.id: e for e in self._queue}
        self.steps: dict[str, str] = {}
        self.decisions: dict[str, ReconcileResult] = {}
        self.writes: dict[str, WriteResult] = {}
        self.flags: dict[str, tuple[FlagKind, list[str]]] = {}

    def inject(self, entry: DowntimeEntry) -> None:
        """Add a late paper entry to the log (not to the queue). Idempotent by entry ID."""
        with self._lock:
            self._entries[entry.id] = entry

    def list_queue(self, run_id: str) -> list[DowntimeEntry]:
        return list(self._queue)

    def get_entry(self, entry_id: str) -> DowntimeEntry | None:
        return self._entries.get(entry_id)

    def find_matching(self, patient_id: str, code: str, exclude_id: str) -> list[DowntimeEntry]:
        with self._lock:
            return [e for e in self._entries.values()
                    if e.patient_id == patient_id and e.code == code and e.id != exclude_id]

    def record_step(self, run_id: str, step: str, status: str) -> None:
        self.steps[step_id(run_id, step)] = status

    def record_decision(self, result: ReconcileResult) -> None:
        self.decisions[result.decision_id] = result

    def record_write(self, result: WriteResult) -> None:
        self.writes[result.write_key] = result

    def record_flag(self, run_id: str, entry_id: str, kind: FlagKind, cited_entry_ids: Sequence[str]) -> str:
        fid = flag_id(run_id, entry_id)
        self.flags[fid] = (kind, list(cited_entry_ids))
        return fid
