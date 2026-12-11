from __future__ import annotations

from crewai.tools import tool

from src.contracts import QueueSummary, validate_run_id
from src.crash import slow_point
from src.tools._common import log_line
from src.tools.deps import Deps, get_deps


def load_queue_impl(run_id: str, deps: Deps | None = None) -> str:
    deps = deps or get_deps()
    validate_run_id(run_id)
    log_line("load_queue", "START", run_id)
    slow_point("load_queue")
    entries = deps.log.list_queue(run_id)
    summary = QueueSummary(run_id=run_id, entry_ids=[e.id for e in entries],
                           patient_ids=sorted({e.patient_id for e in entries}))
    deps.log.record_step(run_id, "load_queue", "DONE")
    log_line("load_queue", "COMPLETE", run_id, detail=f"{len(entries)} entries")
    return summary.model_dump_json()


@tool("load_queue")
def load_queue(run_id: str) -> str:
    """Load the EMR-downtime paper queue for this run. Call this FIRST.
    Returns JSON {run_id, entry_ids, patient_ids} (opaque IDs only)."""
    return load_queue_impl(run_id)
