"""Fresh Relate connection per call. Connections are thread-bound and a `.rl` file allows one writer,
so nothing here keeps a global connection: open, use, close."""

from __future__ import annotations

import os
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import relate


def relate_path(path: str | os.PathLike[str] | None = None) -> str:
    resolved = path or os.environ.get("RELATE_PATH")
    if not resolved:
        raise RuntimeError("RELATE_PATH is not set (e.g. data/memory.devin.rl)")
    return str(resolved)


@contextmanager
def connect(path: str | os.PathLike[str] | None = None) -> Iterator[relate.Connection]:
    p = relate_path(path)
    Path(p).parent.mkdir(parents=True, exist_ok=True)
    conn = relate.connect(p)
    try:
        yield conn
    finally:
        conn.close()


def rows(conn: relate.Connection, query: str, params: dict | None = None) -> list[dict]:
    return [dict(r) for r in conn.execute(query, params or {})]
