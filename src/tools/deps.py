"""What the tools talk to: EMR client, downtime log, and the two rule functions.

One process-wide set, built lazily. T-04 wires the in-memory stubs; T-07 swaps in
MockEmr (T-03) + RelateDowntimeLog (T-06) + src.rules (T-03) here and nowhere else.
Tests call `set_deps()` with a fresh set.
"""

from __future__ import annotations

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


_lock = threading.Lock()
_deps: Deps | None = None


def stub_deps() -> Deps:
    from src.stubs import InMemoryDowntimeLog, InMemoryEmr, stub_check_before_write, stub_reconcile

    return Deps(emr=InMemoryEmr(), log=InMemoryDowntimeLog(), reconcile=stub_reconcile,
                check_before_write=stub_check_before_write)


def get_deps() -> Deps:
    global _deps
    with _lock:
        if _deps is None:
            _deps = stub_deps()
        return _deps


def set_deps(deps: Deps | None) -> None:
    global _deps
    with _lock:
        _deps = deps
