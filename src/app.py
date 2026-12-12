"""The domain app: the reconciliation agent as a durable Diagrid workflow, with crash-demo endpoints.

Endpoints follow the quickstart's crash_test.py (kept unchanged as the L1 reference):
  POST /crash/run   {id, kill_after_seconds?}  start run `id`, or attach to it if it exists
  POST /crash/kill                              os._exit(1): demo scaffolding, never in a real service
Where the crash lands is chosen by CRASH_AT (src/crash.py). Every other demo action and dashboard
read lives in src/worker_api.py (ARCHITECTURE §5b).
"""

from __future__ import annotations

import asyncio
import json
import os
from contextlib import asynccontextmanager

import uvicorn
from crewai import Task
from dapr.ext.workflow import DaprWorkflowClient
from diagrid.agent.crewai import DaprWorkflowAgentRunner
from fastapi import FastAPI
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from src.agent import EXPECTED_OUTPUT, build_agent, configure_llm_routing, task_description
from src.contracts import validate_run_id
from src.crash import crash_target, note_self_kill
from src.worker_api import router as worker_router

configure_llm_routing()
if os.environ.get("OTEL_EXPORTER_OTLP_ENDPOINT"):
    # The CrewAI runner only installs a TracerProvider in serve mode; we use start() + run_async, so
    # without this its LLM.completion / Tool.execute spans are no-ops (T-09). No-op when unset.
    from diagrid.agent.core.telemetry import setup_telemetry

    setup_telemetry(os.environ.get("OTEL_SERVICE_NAME") or "emr-reconciler")
agent = build_agent()
runner = DaprWorkflowAgentRunner(name="emr-reconciler", agent=agent,
                                 max_iterations=int(os.environ.get("AGENT_MAX_ITER", "25")))
# Attach-by-ID needs the plain workflow client: run_async always schedules a new instance.
workflow_client = DaprWorkflowClient()
CRASH_WAIT_SECONDS = int(os.environ.get("CRASH_WAIT_SECONDS", "120"))


@asynccontextmanager
async def lifespan(app: FastAPI):
    runner.start()
    await asyncio.sleep(1)  # let the worker register before the first request (as the quickstart does)
    print(f">>> APP START pid={os.getpid()} agent_id={os.environ.get('AGENT_ID', '?')} "
          f"crash_at={crash_target()}", flush=True)
    yield
    runner.shutdown()


app = FastAPI(lifespan=lifespan)
app.state.workflow_client = workflow_client  # read by GET /runs/{id}
app.include_router(worker_router)


@app.get("/")
async def health():
    return {"message": "ok", "app": "emr-reconciler"}


class CrashRunRequest(BaseModel):
    id: str | None = None
    kill_after_seconds: int | None = None


def crash_response(instance_id, result=None, message=None, status_code: int = 200):
    return JSONResponse(status_code=status_code,
                        content={"id": instance_id, "result": result, "message": message})


@app.post("/crash/run")
async def crash_run(req: CrashRunRequest):
    try:
        run_id = validate_run_id((req.id or "").strip())
    except ValueError as e:
        return crash_response(req.id, message=str(e), status_code=400)

    try:
        existing = await asyncio.to_thread(workflow_client.get_workflow_state, run_id)
        if existing is None:
            task = Task(description=task_description(run_id), expected_output=EXPECTED_OUTPUT, agent=agent)
            stream = runner.run_async(task=task, session_id=run_id, workflow_id=run_id)
            await anext(stream)
            await stream.aclose()
            note_self_kill(req.kill_after_seconds)
            print(f">>> RUN {run_id} scheduled (kill_after_seconds={req.kill_after_seconds})", flush=True)
        else:
            print(f">>> Attaching to the existing run {run_id} instead of starting a second one", flush=True)

        state = await asyncio.to_thread(workflow_client.wait_for_workflow_completion, run_id,
                                        timeout_in_seconds=CRASH_WAIT_SECONDS)
    except TimeoutError:
        return crash_response(run_id, message=f"still running as {run_id}, re-issue POST /crash/run "
                                              "with the same id to attach", status_code=202)
    except Exception as e:  # noqa: BLE001
        print(f">>> Error in run {run_id}: {e}", flush=True)
        return crash_response(run_id, message=str(e), status_code=500)

    status_str = str(state.runtime_status) if state else ""
    if "COMPLETED" not in status_str:
        return crash_response(run_id, message=f"run {run_id} ended as {status_str}", status_code=500)
    payload = json.loads(state.serialized_output)
    if payload.get("status") != "completed" or payload.get("error"):
        reason = payload.get("error") or payload.get("status")
        print(f">>> Run {run_id} failed: {reason}", flush=True)
        return crash_response(run_id, message=f"run {run_id} failed: {reason}", status_code=500)
    print(f">>> RUN {run_id} COMPLETED", flush=True)
    return crash_response(run_id, result=payload.get("final_response"))


@app.post("/crash/kill")
async def crash_kill():
    print(">>> /crash/kill: killing this process to simulate a worker crash", flush=True)
    os._exit(1)


if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=int(os.environ.get("APP_PORT", "8001")))
