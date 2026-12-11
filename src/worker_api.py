"""Worker HTTP API (ARCHITECTURE §5b): every demo action and dashboard read as an endpoint (T-17).

Mounted by src/app.py. The dashboard and scripts call these endpoints and never open the `.rl`, EMR or
ledger files themselves, because the worker is the one process that holds them.

Rules:
- No LLM calls, and the workflow itself is never touched (status reads only).
- State is read and changed only through the deps the tools use (src/tools/deps.py), plus
  `paper_entries.add_late_entry` (T-12) and `graph.queries.provenance` (T-06).
- Responses carry opaque IDs and statuses only (§6b).
- An endpoint whose backing task has not landed returns 501 `{"pending": "T-XX"}`, never 404.
- Endpoints are plain `def`, so FastAPI runs them in its threadpool; graph access queues on the
  process-wide lock in src/graph/conn.py instead of blocking the event loop.
"""

from __future__ import annotations

import os
from pathlib import Path

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from src import emr_mock
from src.contracts import EmrMode, validate_run_id
from src.graph.conn import connect, rows
from src.graph.queries import provenance
from src.paper_entries import add_late_entry
from src.token_report import default_ledger_path, summarize
from src.tools._common import recent_tool_lines
from src.tools.deps import get_deps

router = APIRouter()

TOOL_LINES_SHOWN = 20


def _error(status_code: int, message: str) -> JSONResponse:
    return JSONResponse(status_code=status_code, content={"error": message})


def _relate_path() -> str | None:
    return getattr(get_deps().log, "path", None)


# --- health --------------------------------------------------------------------------


@router.get("/health")
def health() -> dict:
    return {"agent_id": os.environ.get("AGENT_ID", "?"), "pid": os.getpid()}


# --- run status ----------------------------------------------------------------------

_STEPS = """
MATCH (r:Run {id: $run_id})-[:HAS_STEP]->(s:Step)
RETURN s.name AS step, s.status AS status
"""
_DECISIONS = """
MATCH (r:Run {id: $run_id})-[:MADE]->(d:Decision)-[:ABOUT]->(e:DowntimeEntry)
RETURN e.id AS entry, d.outcome AS status
ORDER BY entry
"""
_WRITES = """
MATCH (w:EmrWrite)-[:FROM_ENTRY]->(e:DowntimeEntry)
WHERE w.id STARTS WITH $run_id + ':write:'
RETURN e.id AS entry, w.outcome AS status
ORDER BY entry
"""
_STEP_ORDER = {"load_queue": 0, "fetch_emr_state": 1}


def _graph_steps(run_id: str) -> list[dict]:
    """Per-step status from the graph: run-level Step nodes, then one row per reconcile/write."""
    with connect(_relate_path()) as conn:
        steps = sorted(rows(conn, _STEPS, {"run_id": run_id}), key=lambda r: _STEP_ORDER.get(r["step"], 9))
        steps += [{"step": f"reconcile_entry:{r['entry']}", "status": r["status"]}
                  for r in rows(conn, _DECISIONS, {"run_id": run_id})]
        steps += [{"step": f"write_entry:{r['entry']}", "status": r["status"]}
                  for r in rows(conn, _WRITES, {"run_id": run_id})]
    return steps


def _workflow_status(request: Request, run_id: str) -> str:
    client = getattr(request.app.state, "workflow_client", None)
    if client is None:
        return "UNKNOWN"
    try:
        state = client.get_workflow_state(run_id, fetch_payloads=False)
    except Exception:  # noqa: BLE001 - sidecar not ready / unreachable: report, don't fail the poll
        return "UNKNOWN"
    if state is None:
        return "NOT_FOUND"
    status = state.runtime_status
    return getattr(status, "name", str(status))


@router.get("/runs/{run_id}")
def run_status(run_id: str, request: Request):
    try:
        validate_run_id(run_id)
    except ValueError as e:
        return _error(422, str(e))
    body: dict = {"id": run_id, "status": _workflow_status(request, run_id)}
    try:
        body["steps"] = _graph_steps(run_id)
    except Exception as e:  # noqa: BLE001 - keep the status visible even if the graph can't be read
        body["steps"] = []
        body["graph_error"] = type(e).__name__
    body["tool_log"] = recent_tool_lines(run_id, TOOL_LINES_SHOWN)
    return body


# --- EMR mode (chaos control) --------------------------------------------------------


class ModeRequest(BaseModel):
    mode: EmrMode


@router.get("/emr/mode")
def get_emr_mode():
    return {"mode": get_deps().emr.mode().value}


@router.post("/emr/mode")
def set_emr_mode(req: ModeRequest):
    mode_file = getattr(get_deps().emr, "mode_file", None)
    if mode_file is None:
        return _error(409, "no EMR mode file: set AGENT_ID so MockEmr uses <dir of EMR_PATH>/emr_mode.<AGENT_ID>")
    path = Path(mode_file)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(req.mode.value)
    tmp.replace(path)
    if req.mode is EmrMode.FLAKY:
        # Flaky = the first 2 calls per operation fail, counted per process. Re-arm it on every switch,
        # or a second "flaky" click in the same worker would show no failures.
        emr_mock.reset_flaky_counters()
    print(f">>> EMR MODE -> {req.mode.value}", flush=True)
    return {"mode": req.mode.value}


# --- late paper entries --------------------------------------------------------------


class PaperEntryRequest(BaseModel):
    entry_id: str


@router.post("/paper-entries")
def add_paper_entry(req: PaperEntryRequest):
    try:
        added = add_late_entry(req.entry_id, path=_relate_path())
    except ValueError as e:
        return _error(422, str(e))
    print(f">>> PAPER ENTRY {req.entry_id} added={added}", flush=True)
    return {"entry_id": req.entry_id, "added": added}


# --- provenance ----------------------------------------------------------------------


@router.get("/provenance")
def get_provenance(run_id: str | None = None):
    if run_id is not None:
        try:
            validate_run_id(run_id)
        except ValueError as e:
            return _error(422, str(e))
    with connect(_relate_path()) as conn:
        return {"run_id": run_id, "rows": provenance(conn, run_id)}


# --- tokens --------------------------------------------------------------------------


@router.get("/tokens")
def tokens(run_id: str | None = None):
    """Durable vs naive LLM cost from the proxy ledger (read-only; the proxy is its only writer)."""
    if run_id is not None:
        try:
            validate_run_id(run_id)
        except ValueError as e:
            return _error(422, str(e))
    return summarize(default_ledger_path(), run_id)


# --- not yet backed ------------------------------------------------------------------


@router.post("/approve")
def approve():
    return JSONResponse(status_code=501, content={"pending": "T-14"})
