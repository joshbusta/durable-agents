"""Late paper entries: a duplicate that turns up while the agent is down (T-12).

The worker's `POST /paper-entries`, the supervisor and `scripts/inject_paper_duplicate.py` all go
through `add_late_entry`. Only the synthetic entries in `fixtures.LATE_ENTRIES` can be added.
"""

from __future__ import annotations

import os

from src.fixtures import LATE_ENTRIES
from src.graph.conn import connect
from src.graph.repo import upsert_entry

LATE_BY_ID = {e.id: e for e in LATE_ENTRIES}


def add_late_entry(entry_id: str, path: str | os.PathLike[str] | None = None) -> bool:
    """MERGE a late entry (`late: true`) into `$RELATE_PATH` (or `path`). True if it was new."""
    entry = LATE_BY_ID.get(entry_id)
    if entry is None:
        raise ValueError(f"{entry_id!r} is not a late paper entry (allowed: {sorted(LATE_BY_ID)})")
    with connect(path) as conn:
        return upsert_entry(conn, entry)
