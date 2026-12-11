r"""T-22: A2A adapter for Nasiko, in front of the worker's existing HTTP API (ARCHITECTURE §5b).

    GET  /.well-known/agent-card.json   nasiko/AgentCard.json (also /.well-known/agent.json, older clients)
    POST /                              JSON-RPC 2.0: `message/send` (A2A 0.3 name) or `SendMessage` (1.0 name)

The message text names a command and a run ID:
    "run <id>"     -> POST {WORKER_URL}/crash/run {"id": <id>}   (start, or re-attach after a restart)
    "status <id>"  -> GET  {WORKER_URL}/runs/<id>
    "report <id>"  -> GET  {WORKER_URL}/tokens?run_id=<id> and GET {WORKER_URL}/provenance?run_id=<id>
"run" waits up to $A2A_RUN_WAIT_SECONDS (120) for the run to finish, polling GET /runs/<id> (also across a worker
restart), then answers "still running, ask again". Only run IDs matching $A2A_RUN_ID_PATTERN (^nasiko-emr-\d+$;
the Nasiko container sets ^cc-emr-1\d\d$, which the worker's frozen contract accepts).
The adapter forwards ONLY to those four worker endpoints (never /crash/kill, /emr/mode, /paper-entries: chaos
actions stay on the local dashboard), and starts at most $A2A_MAX_RUNS_PER_HOUR (10) NEW runs per hour;
re-attaching to a run the worker already knows is free. "status" and "report" are read-only GETs.

Auth, $A2A_AUTH:
    bearer (default)  with A2A_TOKEN set, JSON-RPC needs "Authorization: Bearer $A2A_TOKEN" (constant-time
                      compare, never logged). The card is public (Nasiko fetches it to register us) and declares
                      the HTTP bearer scheme; Nasiko's External agent stores the owner's token and sends it on every
                      forward. Without A2A_TOKEN it refuses to start unless bound to 127.0.0.1/localhost/::1 with
                      TUNNEL not 1.
    platform          no bearer check, for the Nasiko container only: Nasiko's proxy does not send the card's
                      credential to uploaded agents. Logs a WARN at startup; refused with TUNNEL=1, so the
                      laptop + tunnel path can never run without auth. The other limits still apply.

Every request naming a run ID records its inbound W3C `traceparent` in $TRACEPARENT_REGISTRY (default
data/traceparents.json), overwriting that run's entry, so a re-attach after a restart updates it. cc's
LLM proxy reads it to forward the trace to Nasiko's LLM gateway. Format: docs/changes/devin-T-22-a2a-adapter.md.

No LLM, graph or ledger access here: a pure HTTP client of the worker, so it works both inside a Nasiko
container and as a Nasiko "External agent" on the laptop behind a tunnel.

    uv run python nasiko/a2a_server.py [--host 127.0.0.1] [--port 8000] [--worker http://localhost:8001]
"""

from __future__ import annotations

import argparse
import asyncio
import hmac
import json
import os
import re
import sys
import threading
import time
import uuid
from collections import deque
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import httpx
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from src.graph.queries import provenance_line
from src.token_report import baseline_lines, headline

CARD_PATH = Path(__file__).with_name("AgentCard.json")
DEFAULT_WORKER = "http://localhost:8001"
DEFAULT_REGISTRY = "data/traceparents.json"
# /crash/run blocks up to the worker's CRASH_WAIT_SECONDS (120 s default) before answering 202.
DEFAULT_READ_TIMEOUT = "150"
DEFAULT_MAX_RUNS_PER_HOUR = "10"
DEFAULT_RUN_WAIT_SECONDS = "120"
DEFAULT_RUN_ID_PATTERN = r"^nasiko-emr-\d+$"
AUTH_MODES = ("bearer", "platform")
POLL_SECONDS = 2.0
_WAITING = {"RUNNING", "PENDING", "SUSPENDED", "NOT_FOUND", "UNKNOWN"}
_clock, _sleep = time.monotonic, time.sleep
LOCAL_HOSTS = {"127.0.0.1", "localhost", "::1"}

_VERB = re.compile(r"\b(run|status|report)\b", re.IGNORECASE)
_TRACEPARENT = re.compile(r"^[0-9a-f]{2}-(?!0{32})[0-9a-f]{32}-(?!0{16})[0-9a-f]{16}-[0-9a-f]{2}$")
_registry_lock = threading.Lock()


def run_id_regexes(pattern: str) -> tuple[re.Pattern, re.Pattern]:
    """(search-in-text regex, whole-ID regex) for an anchored pattern like ^nasiko-emr-\\d+$."""
    if not (pattern.startswith("^") and pattern.endswith("$") and not pattern.endswith("\\$")):
        raise ValueError(f"A2A_RUN_ID_PATTERN must be anchored with ^ and $: {pattern!r}")
    try:
        full = re.compile(pattern)
        search = re.compile(rf"(?<![\w-])((?:{pattern[1:-1]}))(?![\w-])")
    except re.error as e:
        raise ValueError(f"A2A_RUN_ID_PATTERN is not a valid regex: {e}") from e
    return search, full


def help_text(pattern: str) -> str:
    return f'Send "run <id>", "status <id>" or "report <id>", where <id> matches {pattern}.'


_RUN_ID, _RUN_ID_FULL = run_id_regexes(DEFAULT_RUN_ID_PATTERN)
HELP = help_text(DEFAULT_RUN_ID_PATTERN)


# --- traceparent registry ------------------------------------------------------------


def parse_command(text: str, run_id_re: re.Pattern = _RUN_ID) -> tuple[str, str] | None:
    """The first command word and the first whole nasiko-emr-<n> ID after it (else before it): "status of run
    nasiko-emr-3" is a status question, "nasiko-emr-2 is done, run nasiko-emr-3" runs nasiko-emr-3, and
    "nasiko-emr-3-extra" or "cc-emr-3" is no run ID."""
    verb = _VERB.search(text)
    run_id = verb and (run_id_re.search(text, verb.end()) or run_id_re.search(text))
    return (verb.group(1).lower(), run_id.group(1)) if run_id else None


def registry_path() -> Path:
    return Path(os.environ.get("TRACEPARENT_REGISTRY") or DEFAULT_REGISTRY)


def record_traceparent(run_id: str, traceparent: str | None, tracestate: str | None = None) -> bool:
    """Overwrite run_id's entry with this request's traceparent. Atomic replace, so a reader sees the
    old file or the new one, never half of one. A missing or malformed traceparent leaves the file alone."""
    tp = (traceparent or "").strip().lower()
    if not _TRACEPARENT.fullmatch(tp) or tp.startswith("ff"):
        return False
    path = registry_path()
    with _registry_lock:
        try:
            current = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(current, dict):
                current = {}
        except (OSError, ValueError):
            current = {}
        current[run_id] = {
            "traceparent": tp,
            "tracestate": tracestate or None,
            "updated_at": datetime.now(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z"),
        }
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(f".{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
        tmp.write_text(json.dumps(current, indent=2, sort_keys=True), encoding="utf-8")
        os.replace(tmp, path)
    return True


# --- commands -> worker --------------------------------------------------------------

_FORWARDED = {("POST", "/crash/run"), ("GET", "/tokens"), ("GET", "/provenance")}


def forwarded_ok(method: str, path: str, run_id_full: re.Pattern = _RUN_ID_FULL) -> bool:
    """The only worker calls this adapter may make: run, status, tokens, provenance."""
    if (method, path) in _FORWARDED:
        return True
    return method == "GET" and path.startswith("/runs/") and bool(run_id_full.fullmatch(path[len("/runs/") :]))


class RunLimiter:
    """At most `per_hour` NEW runs in any rolling hour. A run already started here, or one the worker
    already knows (re-attach after a restart), never counts."""

    def __init__(self, per_hour: int, clock: Callable[[], float] = time.monotonic) -> None:
        self.per_hour, self.clock = per_hour, clock
        self._started: deque[float] = deque()
        self._known: set[str] = set()
        self._lock = threading.Lock()

    def admit(self, run_id: str, worker_knows: Callable[[], bool]) -> bool:
        with self._lock:
            if run_id in self._known:
                return True
        if worker_knows():
            with self._lock:
                self._known.add(run_id)
            return True
        with self._lock:
            now = self.clock()
            while self._started and now - self._started[0] >= 3600:
                self._started.popleft()
            if run_id in self._known:
                return True
            if len(self._started) >= self.per_hour:
                return False
            self._started.append(now)
            self._known.add(run_id)
            return True


def worker_knows(client: httpx.Client, run_id: str) -> bool:
    r = client.get(f"/runs/{run_id}")
    return r.status_code == 200 and r.json().get("status") not in (None, "NOT_FOUND")


def _worker_error(r: httpx.Response) -> str:
    try:
        body = r.json()
        return str(body.get("message") or body.get("error") or body.get("detail") or body)
    except ValueError:
        return r.text[:200]


def _still_running(run_id: str) -> str:
    return f'{run_id} is still running, ask again ("run {run_id}" re-attaches, "status {run_id}" shows progress).'


def _run_result(run_id: str, r: httpx.Response) -> str:
    if r.status_code == 200:
        return f"{run_id} completed.\n{r.json().get('result') or ''}".rstrip()
    return f"{run_id} failed (worker {r.status_code}): {_worker_error(r)}"


def _post_run(client: httpx.Client, run_id: str, deadline: float) -> httpx.Response | None:
    """POST /crash/run; None if the worker answered 202 or not before the read timeout (capped at the deadline)."""
    remaining = deadline - _clock()
    timeout = client.timeout
    if remaining > 0 and timeout.read and remaining < timeout.read:
        timeout = httpx.Timeout(timeout.connect, read=remaining)
    try:
        r = client.post("/crash/run", json={"id": run_id}, timeout=timeout)
    except httpx.TimeoutException:
        return None
    return None if r.status_code == 202 else r


def do_run(client: httpx.Client, run_id: str, limiter: RunLimiter | None = None, wait_seconds: float = 0.0) -> str:
    """Start or re-attach, then wait up to wait_seconds for the end, polling GET /runs/<id>. A worker that goes
    down meanwhile is polled until it is back (the run resumes there), so one message can span a crash."""
    deadline = _clock() + wait_seconds
    while limiter:  # a worker mid-restart can't say whether the run is new: wait for it, within the cap
        try:
            admitted = limiter.admit(run_id, lambda: worker_knows(client, run_id))
            break
        except httpx.TransportError:
            if (remaining := deadline - _clock()) <= 0:
                raise
            _sleep(min(POLL_SECONDS, remaining))
    if limiter and not admitted:
        return (
            f"refused: at most {limiter.per_hour} new runs per hour (A2A_MAX_RUNS_PER_HOUR). "
            "Re-attaching to an existing run is always allowed."
        )
    down: httpx.TransportError | None = None
    try:
        r = _post_run(client, run_id, deadline)
    except httpx.TransportError as e:
        r, down = None, e
    if r is not None:
        return _run_result(run_id, r)
    while (remaining := deadline - _clock()) > 0:
        _sleep(min(POLL_SECONDS, remaining))
        try:
            s = client.get(f"/runs/{run_id}")
            down = None
            if s.status_code != 200 or s.json().get("status") in _WAITING:
                continue
            r = _post_run(client, run_id, deadline)  # finished: re-attach returns its result at once
        except httpx.TransportError as e:
            down = e
            continue
        if r is not None:
            return _run_result(run_id, r)
    if down is not None:
        raise down
    return _still_running(run_id)


def do_status(client: httpx.Client, run_id: str) -> str:
    r = client.get(f"/runs/{run_id}")
    if r.status_code != 200:
        return f"status of {run_id} unavailable (worker {r.status_code}): {_worker_error(r)}"
    body = r.json()
    lines = [f"{run_id}: {body.get('status', 'UNKNOWN')}"]
    lines += [f"  {s['step']}: {s['status']}" for s in body.get("steps") or []]
    if body.get("graph_error"):
        lines.append(f"  (graph unreadable: {body['graph_error']})")
    return "\n".join(lines)


def do_report(client: httpx.Client, run_id: str) -> str:
    lines = [f"Report for {run_id}"]
    t = client.get("/tokens", params={"run_id": run_id})
    if t.status_code == 200:
        s = t.json()
        lines += [headline(s), *baseline_lines(s)]
        if s.get("claim"):
            lines.append(s["claim"])
    else:
        lines.append(f"tokens unavailable (worker {t.status_code}): {_worker_error(t)}")
    p = client.get("/provenance", params={"run_id": run_id})
    if p.status_code == 200:
        rows = p.json().get("rows") or []
        lines.append("Provenance:" if rows else "Provenance: no EMR writes yet.")
        lines += [f"  {provenance_line(row)}" for row in rows]
    else:
        lines.append(f"provenance unavailable (worker {p.status_code}): {_worker_error(p)}")
    return "\n".join(lines)


COMMANDS = {"run": do_run, "status": do_status, "report": do_report}


def answer(
    client: httpx.Client,
    worker: str,
    command: str,
    run_id: str,
    limiter: RunLimiter | None = None,
    wait_seconds: float = 0.0,
) -> str:
    try:
        if command == "run":
            return do_run(client, run_id, limiter, wait_seconds)
        return COMMANDS[command](client, run_id)
    except httpx.TransportError:
        return f'worker is down ({worker}). Restart it, then send "{command} {run_id}" again; a run resumes.'


# --- A2A / JSON-RPC ------------------------------------------------------------------


def message_text(message: dict) -> str:
    """Text of all parts: 0.3 parts are {"kind": "text", "text": ...}, 1.0 parts are {"text": ...}."""
    parts = message.get("parts") if isinstance(message, dict) else None
    return " ".join(p["text"] for p in parts or [] if isinstance(p, dict) and isinstance(p.get("text"), str))


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def task_v03(incoming: dict, text: str, artifact: str) -> dict:
    """A completed Task, as Nasiko's crewai example returns (a2a-sdk `completed_task`)."""
    ctx = incoming.get("contextId") or str(uuid.uuid4())
    task_id = incoming.get("taskId") or str(uuid.uuid4())
    reply = {
        "kind": "message",
        "messageId": str(uuid.uuid4()),
        "role": "agent",
        "parts": [{"kind": "text", "text": text}],
        "contextId": ctx,
        "taskId": task_id,
    }
    return {
        "kind": "task",
        "id": task_id,
        "contextId": ctx,
        "status": {"state": "completed", "message": reply, "timestamp": _now()},
        "artifacts": [{"artifactId": str(uuid.uuid4()), "name": artifact, "parts": [{"kind": "text", "text": text}]}],
        "history": [incoming],
    }


def task_v1(incoming: dict, text: str, artifact: str) -> dict:
    """The same answer in A2A 1.0 shape: SendMessageResponse {task}."""
    ctx = incoming.get("contextId") or str(uuid.uuid4())
    task_id = incoming.get("taskId") or str(uuid.uuid4())
    reply = {"messageId": str(uuid.uuid4()), "role": "ROLE_AGENT", "parts": [{"text": text}], "contextId": ctx}
    return {
        "task": {
            "id": task_id,
            "contextId": ctx,
            "status": {"state": "TASK_STATE_COMPLETED", "message": reply, "timestamp": _now()},
            "artifacts": [{"artifactId": str(uuid.uuid4()), "name": artifact, "parts": [{"text": text}]}],
            "history": [incoming],
        }
    }


METHODS = {"message/send": task_v03, "SendMessage": task_v1}


def _rpc_error(rpc_id, code: int, message: str) -> JSONResponse:
    return JSONResponse({"jsonrpc": "2.0", "id": rpc_id, "error": {"code": code, "message": message}})


def agent_card(url: str) -> dict:
    card = json.loads(CARD_PATH.read_text(encoding="utf-8"))
    card["url"] = url
    for iface in card.get("supportedInterfaces") or []:
        iface["url"] = url
    return card


def bearer_ok(header: str, token: str) -> bool:
    scheme, _, value = header.partition(" ")
    return scheme.lower() == "bearer" and hmac.compare_digest(value.strip().encode(), token.encode())


def auth_mode() -> str:
    mode = (os.environ.get("A2A_AUTH") or "bearer").strip().lower()
    if mode not in AUTH_MODES:
        raise ValueError(f"A2A_AUTH must be one of {', '.join(AUTH_MODES)}, not {mode!r}")
    return mode


def startup_error(host: str) -> str | None:
    """Why the adapter must not start, or None. Exposed = bound beyond loopback, or TUNNEL=1."""
    try:
        mode = auth_mode()
        run_id_regexes(os.environ.get("A2A_RUN_ID_PATTERN") or DEFAULT_RUN_ID_PATTERN)
    except ValueError as e:
        return f"refusing to start: {e}"
    tunnel = os.environ.get("TUNNEL", "").strip() == "1"
    if mode == "platform":
        if tunnel:
            return "refusing to start: A2A_AUTH=platform with TUNNEL=1; a tunnel needs A2A_AUTH=bearer and A2A_TOKEN."
        return None
    if (host not in LOCAL_HOSTS or tunnel) and not os.environ.get("A2A_TOKEN"):
        how = " with TUNNEL=1" if host in LOCAL_HOSTS else ""
        return f"refusing to start: host {host!r}{how} exposes the adapter without auth. Set A2A_TOKEN."
    return None


def create_app(worker: str | None = None, transport: httpx.BaseTransport | None = None) -> FastAPI:
    mode = auth_mode()
    token = (os.environ.get("A2A_TOKEN") or None) if mode == "bearer" else None
    pattern = os.environ.get("A2A_RUN_ID_PATTERN") or DEFAULT_RUN_ID_PATTERN
    run_id_re, run_id_full = run_id_regexes(pattern)
    help_reply = help_text(pattern)
    wait_seconds = float(os.environ.get("A2A_RUN_WAIT_SECONDS") or DEFAULT_RUN_WAIT_SECONDS)
    worker = (worker or os.environ.get("WORKER_URL") or DEFAULT_WORKER).rstrip("/")
    base_path = httpx.URL(worker).path.rstrip("/")

    def only_forwarded(request: httpx.Request) -> None:
        path = request.url.path
        if base_path and path.startswith(base_path):
            path = path[len(base_path) :]
        if not forwarded_ok(request.method, path, run_id_full):
            raise PermissionError(f"A2A adapter never forwards {request.method} {path}")

    client = httpx.Client(
        base_url=worker,
        transport=transport,
        timeout=httpx.Timeout(10.0, read=float(os.environ.get("A2A_WORKER_TIMEOUT") or DEFAULT_READ_TIMEOUT)),
        event_hooks={"request": [only_forwarded]},
    )
    limiter = RunLimiter(int(os.environ.get("A2A_MAX_RUNS_PER_HOUR") or DEFAULT_MAX_RUNS_PER_HOUR))
    app = FastAPI(title="emr-downtime-reconciler A2A adapter", docs_url=None, redoc_url=None, openapi_url=None)

    @app.get("/.well-known/agent-card.json")
    @app.get("/.well-known/agent.json")
    def card(request: Request):
        return agent_card(os.environ.get("A2A_PUBLIC_URL") or str(request.base_url))

    @app.post("/")
    async def rpc(request: Request):
        if token and not bearer_ok(request.headers.get("authorization", ""), token):
            return JSONResponse(
                status_code=401, content={"error": "bearer token required"}, headers={"WWW-Authenticate": "Bearer"}
            )
        try:
            req = json.loads(await request.body())
        except ValueError:
            return _rpc_error(None, -32700, "Parse error")
        if not isinstance(req, dict) or req.get("jsonrpc") != "2.0" or not isinstance(req.get("method"), str):
            return _rpc_error(req.get("id") if isinstance(req, dict) else None, -32600, "Invalid Request")
        rpc_id, method = req.get("id"), req["method"]
        if method not in METHODS:
            return _rpc_error(rpc_id, -32601, f"Method not found: {method}")
        message = (req.get("params") or {}).get("message") if isinstance(req.get("params"), dict) else None
        text = message_text(message or {})
        if not text.strip():
            return _rpc_error(rpc_id, -32602, "Invalid params: params.message needs a text part")
        parsed = parse_command(text, run_id_re)
        if not parsed:
            return JSONResponse(
                {"jsonrpc": "2.0", "id": rpc_id, "result": METHODS[method](message, help_reply, "help")}
            )
        command, run_id = parsed
        record_traceparent(run_id, request.headers.get("traceparent"), request.headers.get("tracestate"))
        reply = await asyncio.to_thread(answer, client, worker, command, run_id, limiter, wait_seconds)
        print(f">>> A2A {command} {run_id}", flush=True)
        return JSONResponse(
            {"jsonrpc": "2.0", "id": rpc_id, "result": METHODS[method](message, reply, f"{command}_{run_id}")}
        )

    return app


def main(argv: list[str] | None = None) -> None:
    from dotenv import load_dotenv

    load_dotenv(Path.cwd() / ".env", override=False)
    p = argparse.ArgumentParser(description="A2A adapter for Nasiko (T-22)")
    p.add_argument("--host", default=os.environ.get("A2A_HOST", "127.0.0.1"), help="0.0.0.0 inside a container")
    p.add_argument("--port", type=int, default=int(os.environ.get("A2A_PORT", "8000")))
    p.add_argument("--worker", default=os.environ.get("WORKER_URL", DEFAULT_WORKER))
    args = p.parse_args(argv)
    error = startup_error(args.host)
    if error:
        print(error, file=sys.stderr)
        raise SystemExit(2)
    import uvicorn

    if auth_mode() == "platform":
        print(
            "WARN: A2A_AUTH=platform: no bearer check. Only for the Nasiko container, behind Nasiko's proxy.",
            file=sys.stderr,
            flush=True,
        )
        auth = "platform (Nasiko proxy)"
    else:
        auth = "bearer token" if os.environ.get("A2A_TOKEN") else "none (loopback only)"
    print(f">>> A2A adapter on {args.host}:{args.port} -> {args.worker}; auth: {auth}", flush=True)
    uvicorn.run(create_app(args.worker), host=args.host, port=args.port)


if __name__ == "__main__":
    main()
