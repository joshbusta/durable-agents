from __future__ import annotations

from crewai.tools import tool

from src.contracts import EmrSnapshot, validate_run_id
from src.crash import slow_point
from src.tools._common import log_line
from src.tools.deps import Deps, get_deps
from src.tools.retry import with_retries


def fetch_emr_state_impl(run_id: str, deps: Deps | None = None) -> str:
    deps = deps or get_deps()
    validate_run_id(run_id)
    log_line("fetch_emr_state", "START", run_id)
    slow_point("fetch_emr_state")
    # Patients come from the queue, not from the LLM's arguments.
    patient_ids = sorted({e.patient_id for e in deps.log.list_queue(run_id)})
    records = with_retries("fetch_emr_state", lambda: deps.emr.get_records(patient_ids))
    snapshot = EmrSnapshot(run_id=run_id, patient_ids=patient_ids, record_ids=sorted(r.id for r in records))
    deps.log.record_step(run_id, "fetch_emr_state", "DONE")
    log_line("fetch_emr_state", "COMPLETE", run_id, detail=f"{len(records)} records")
    return snapshot.model_dump_json()


@tool("fetch_emr_state")
def fetch_emr_state(run_id: str) -> str:
    """Read the current mock-EMR state for the queued patients. Call this SECOND, after load_queue.
    Returns JSON {run_id, patient_ids, record_ids} (opaque IDs only)."""
    return fetch_emr_state_impl(run_id)
