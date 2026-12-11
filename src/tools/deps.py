"""What the tools talk to: EMR client, downtime log, and the two rule functions.

The ONE place backends are wired. One process-wide set, built lazily:
  - EMR:   MockEmr (T-03), a JSON file at $EMR_PATH (default data/emr.<AGENT_ID>.json). Survives crashes.
  - rules: src.rules (T-03), pure, no LLM.
  - log:   RelateDowntimeLog (T-06) on the Relate file at $RELATE_PATH (default data/memory.<AGENT_ID>.rl).
           It opens a fresh connection per call, so it is safe across tool threads. Seed it first
           (`make seed`), because list_queue reads the queue from the graph.
Tests call `set_deps()` with their own set (e.g. `build_deps(emr_path=tmp, relate_path=tmp_rl)`).
"""

from __future__ import annotations

import os
import threading
from collections.abc import Callable, Sequence
from dataclasses import dataclass

from src.contracts import CheckVerdict, DowntimeEntry, DowntimeLog, EmrClient, EmrRecord, ReconcileResult


@dataclass
class Deps:
    emr: EmrClient
    log: DowntimeLog
    reconcile: Callable[[str, DowntimeEntry, Sequence[EmrRecord]], ReconcileResult]
    check_before_write: Callable[[DowntimeEntry, Sequence[EmrRecord], Sequence[DowntimeEntry], str], CheckVerdict]


def default_emr_path() -> str:
    return os.environ.get("EMR_PATH") or f"data/emr.{os.environ.get('AGENT_ID') or 'local'}.json"


def default_relate_path() -> str:
    return os.environ.get("RELATE_PATH") or f"data/memory.{os.environ.get('AGENT_ID') or 'local'}.rl"


def build_deps(emr_path: str | None = None, relate_path: str | None = None,
               log: DowntimeLog | None = None) -> Deps:
    from src import rules
    from src.emr_mock import MockEmr
    from src.graph.repo import RelateDowntimeLog

    return Deps(
        emr=MockEmr(emr_path or default_emr_path()),
        log=log if log is not None else RelateDowntimeLog(relate_path or default_relate_path()),
        # rules.reconcile takes run_id last (T-03); the tools call reconcile(run_id, entry, records).
        reconcile=lambda run_id, entry, records: rules.reconcile(entry, records, run_id),
        check_before_write=rules.check_before_write,
    )


_lock = threading.Lock()
_deps: Deps | None = None


def get_deps() -> Deps:
    global _deps
    with _lock:
        if _deps is None:
            _deps = build_deps()
        return _deps


def set_deps(deps: Deps | None) -> None:
    global _deps
    with _lock:
        _deps = deps
