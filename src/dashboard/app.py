"""Demo dashboard (T-15): a separate FastAPI process on $CHAOS_PORT, an HTTP client of the worker API only.

It never imports src.app or src.tools and never opens .rl, EMR or ledger files (ARCHITECTURE §5b).
The browser talks only to this process, which calls the worker (and the optional supervisor)
server-side, so there is no CORS and "worker down" is just a failed or slow GET /health.

GET /api/state is the one poll: worker liveness, last-known panels (kept and marked stale while the
worker is down), and which buttons are enabled. The POST /api/* routes are the chaos buttons.
"""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import httpx
from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel

from src.contracts import EmrMode, validate_run_id

STATIC = Path(__file__).parent / "static"
HEALTH_TIMEOUT = 1.0  # a slower /health counts as "worker down" (§5b)
READ_TIMEOUT = 2.0
RUN_TIMEOUT = 30.0  # POST /crash/run waits up to CRASH_WAIT_SECONDS before answering 202
APPROVE_PROBE_SECONDS = 10.0
PANELS = ("run", "tokens", "provenance", "emr_mode")
CLAIM = "no completed step is re-billed; only the interrupted step re-runs"
INJECT_HINT = "run scripts/inject_paper_duplicate.py"
LATE_ENTRY = "E-004P"


class EmrModeBody(BaseModel):
    mode: EmrMode


class ApproveBody(BaseModel):
    write_key: str
    approver: str = "clinician"


def _now() -> str:
    return time.strftime("%H:%M:%S")


def create_app(
    worker: str, run_id: str, supervisor: str | None = None, transport: httpx.BaseTransport | None = None
) -> FastAPI:
    validate_run_id(run_id)
    client = httpx.Client(transport=transport, timeout=READ_TIMEOUT)
    worker = worker.rstrip("/")
    supervisor = supervisor.rstrip("/") if supervisor else None
    last: dict[str, dict[str, Any]] = {p: {"data": None, "as_of": None, "stale": False} for p in PANELS}
    approve_probe: dict[str, Any] = {"at": 0.0, "available": False}
    app = FastAPI(title="EMR downtime reconciliation dashboard")

    @app.middleware("http")
    async def same_origin_only(request: Request, call_next):
        """Chaos buttons kill/start the worker: refuse POSTs a page from another origin sends (CSRF)."""
        origin = request.headers.get("origin")
        if request.method == "POST" and origin and urlsplit(origin).netloc != request.headers.get("host"):
            return JSONResponse(status_code=403, content={"error": "cross-origin request refused"})
        return await call_next(request)

    def call(method: str, base: str, path: str, timeout: float = READ_TIMEOUT, **kw) -> httpx.Response | None:
        try:
            return client.request(method, base + path, timeout=timeout, **kw)
        except httpx.HTTPError:
            return None

    def worker_health() -> dict:
        r = call("GET", worker, "/health", timeout=HEALTH_TIMEOUT)
        if r is None or r.status_code != 200:
            return {"up": False, "checked": _now()}
        return {"up": True, "checked": _now(), **r.json()}

    def supervisor_state() -> dict:
        if not supervisor:
            return {"reachable": False}
        r = call("GET", supervisor, "/worker", timeout=HEALTH_TIMEOUT)
        if r is None or r.status_code != 200:
            return {"reachable": False}
        return {"reachable": True, **r.json()}

    def refresh(panel: str, path: str, params: dict | None = None) -> None:
        r = call("GET", worker, path, params=params)
        slot = last[panel]
        if r is None:
            slot["stale"] = slot["data"] is not None
        elif r.status_code == 501:
            slot.update(data={"pending": r.json().get("pending")}, as_of=_now(), stale=False)
        elif r.status_code == 200:
            slot.update(data=r.json(), as_of=_now(), stale=False)

    def approve_available() -> bool:
        if time.monotonic() - approve_probe["at"] >= APPROVE_PROBE_SECONDS:
            r = call("POST", worker, "/approve", json={})
            approve_probe.update(at=time.monotonic(), available=r is not None and r.status_code != 501)
        return approve_probe["available"]

    def paper_route(up: bool, sup: dict) -> dict:
        if up:
            return {"enabled": True, "via": "worker"}
        if sup["reachable"]:
            return {"enabled": True, "via": "supervisor"}
        return {"enabled": False, "via": None, "hint": INJECT_HINT}

    @app.get("/")
    def index() -> FileResponse:
        return FileResponse(STATIC / "index.html")

    @app.get("/api/state")
    def state() -> dict:
        health = worker_health()
        up = health["up"]
        if up:
            refresh("run", f"/runs/{run_id}")
            refresh("tokens", "/tokens", {"run_id": run_id})
            refresh("provenance", "/provenance", {"run_id": run_id})
            refresh("emr_mode", "/emr/mode")
        else:
            for slot in last.values():
                slot["stale"] = slot["data"] is not None
        sup = supervisor_state()
        return {
            "run_id": run_id,
            "claim": CLAIM,
            "worker": health,
            "supervisor": sup,
            "panels": last,
            "buttons": {
                "run": up,
                "kill": up,
                "emr_mode": up,
                "paper_entry": paper_route(up, sup),
                "approve": up and approve_available(),
                "restart_worker": sup["reachable"],
            },
        }

    def relay(r: httpx.Response | None, unreachable: str) -> JSONResponse:
        if r is None:
            return JSONResponse(status_code=503, content={"error": unreachable})
        try:
            body = r.json()
        except ValueError:
            body = {"text": r.text}
        return JSONResponse(status_code=r.status_code, content=body)

    @app.post("/api/run")
    def run() -> JSONResponse:
        try:
            r = client.post(worker + "/crash/run", timeout=RUN_TIMEOUT, json={"id": run_id})
        except httpx.ReadTimeout:
            # The worker accepted the run and is still waiting on it (CRASH_WAIT_SECONDS): not "down".
            return JSONResponse(
                status_code=202, content={"id": run_id, "message": "still running; click again to attach"}
            )
        except httpx.HTTPError:
            r = None
        return relay(r, "worker down")

    @app.post("/api/kill")
    def kill() -> JSONResponse:
        r = call("POST", worker, "/crash/kill")
        # The worker exits mid-request, so a dropped connection is the expected answer.
        return JSONResponse(content={"killed": True}) if r is None else relay(r, "worker down")

    @app.post("/api/emr-mode")
    def emr_mode(body: EmrModeBody) -> JSONResponse:
        return relay(call("POST", worker, "/emr/mode", json={"mode": body.mode.value}), "worker down")

    @app.post("/api/paper-entry")
    def paper_entry() -> JSONResponse:
        route = paper_route(worker_health()["up"], supervisor_state())
        if not route["enabled"]:
            return JSONResponse(status_code=503, content={"error": "worker and supervisor down", "hint": INJECT_HINT})
        base = worker if route["via"] == "worker" else supervisor
        res = relay(call("POST", base, "/paper-entries", json={"entry_id": LATE_ENTRY}), f"{route['via']} down")
        res.headers["X-Routed-Via"] = route["via"]
        return res

    @app.post("/api/approve")
    def approve(body: ApproveBody) -> JSONResponse:
        return relay(call("POST", worker, "/approve", json=body.model_dump()), "worker down")

    @app.post("/api/worker/restart")
    def restart_worker() -> JSONResponse:
        if not supervisor:
            return JSONResponse(status_code=503, content={"error": "no supervisor configured"})
        return relay(call("POST", supervisor, "/worker/restart", timeout=RUN_TIMEOUT), "supervisor down")

    return app
