"""Fresh Relate connection per call. Connections are thread-bound and a `.rl` file allows one writer,
so nothing here keeps a global connection: open, use, close.

A second connection to the same file fails at once with `storage locked`, even from the same process.
The worker opens connections from tool activities AND from HTTP endpoints (/runs, /provenance,
/paper-entries), so `connect()` holds a process-wide lock while a connection is open: in-process
callers queue instead of failing. Other processes are still refused (one opener per file)."""

from __future__ import annotations

import os
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import relate


def relate_path(path: str | os.PathLike[str] | None = None) -> str:
    resolved = path or os.environ.get("RELATE_PATH")
    if not resolved:
        raise RuntimeError("RELATE_PATH is not set (e.g. data/memory.devin.rl)")
    return str(resolved)


# Re-entrant so a nested connect() in one thread fails with Relate's own error instead of deadlocking.
_open_lock = threading.RLock()


@contextmanager
def connect(path: str | os.PathLike[str] | None = None) -> Iterator[relate.Connection]:
    p = relate_path(path)
    Path(p).parent.mkdir(parents=True, exist_ok=True)
    with _open_lock:
        conn = relate.connect(p)
        try:
            yield conn
        finally:
            conn.close()


def rows(conn: relate.Connection, query: str, params: dict | None = None) -> list[dict]:
    return [dict(r) for r in conn.execute(query, params or {})]
