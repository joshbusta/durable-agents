from __future__ import annotations

from crewai.tools import tool

from src.contracts import validate_run_id
from src.crash import slow_point
from src.tools._common import log_line, queued_entry
from src.tools.deps import Deps, get_deps
from src.tools.retry import with_retries


def reconcile_entry_impl(run_id: str, entry_id: str, deps: Deps | None = None) -> str:
    deps = deps or get_deps()
    validate_run_id(run_id)
    log_line("reconcile_entry", "START", run_id, entry_id)
    slow_point("reconcile_entry", entry_id)
    entry = queued_entry(deps, run_id, entry_id)
    records = with_retries("reconcile_entry", lambda: deps.emr.get_records([entry.patient_id]))
    result = deps.reconcile(run_id, entry, records)
    deps.log.record_decision(result)
    log_line("reconcile_entry", "COMPLETE", run_id, entry_id, result.outcome.value)
    return result.model_dump_json()


@tool("reconcile_entry")
def reconcile_entry(run_id: str, entry_id: str) -> str:
    """Classify ONE queued entry with plain rules: STILL_NEEDED, DONE_ON_PAPER or CONTRADICTED.
    Call once per entry_id from load_queue. Returns JSON with the decision (opaque IDs only)."""
    return reconcile_entry_impl(run_id, entry_id)
