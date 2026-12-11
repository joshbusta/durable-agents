"""T-22: the A2A adapter (nasiko/a2a_server.py) with the worker mocked by httpx.MockTransport."""

from __future__ import annotations

import json
import re
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from nasiko import a2a_server as a2a

RUN = "nasiko-emr-61"
WORKER = "http://worker"
TP1 = "00-4bf92f3577b34da6a3ce929d0e0e4736-00f067aa0ba902b7-01"
TP2 = "00-0af7651916cd43dd8448eb211c80319c-b7ad6b7169203331-01"

TOKENS = {
    "run_id": RUN,
    "durable": {"calls": 12, "prompt_tokens": 13120, "completion_tokens": 450, "tokens": 13570, "usd": 0.0022},
    "naive": {"calls": 21, "prompt_tokens": 36218, "completion_tokens": 1023, "tokens": 37241, "usd": 0.0058},
    "saved": {"calls": 9, "tokens": 23671, "usd": 0.0036, "pct": 63.6},
    "claim": "no completed step is re-billed; only the interrupted step re-runs",
    "baseline": {"used": {"id": "a1", "finished_at": "2026-12-11T22:04:54.214Z"}, "ignored": []},
}
ROW = {
    "entry": "E-004",
    "status": "FLAGGED",
    "flag_id": f"{RUN}:flag:E-004",
    "flag_kind": "DUPLICATE",
    "flag_status": "OPEN",
    "cites": ["E-004", "E-004P"],
    "decision": "STILL_NEEDED",
    "approved_by": "not yet approved",
}


class Worker:
    """Records requests; `routes` maps (method, path) to a response or an exception to raise."""

    def __init__(self, routes: dict):
        self.routes, self.seen = routes, []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.seen.append((request.method, request.url.path, dict(request.url.params), request.content))
        out = self.routes.get((request.method, request.url.path))
        if isinstance(out, Exception):
            raise out
        if out is None:
            return httpx.Response(404, json={"error": "no route"})
        status, body = out
        return httpx.Response(status, json=body)


@pytest.fixture
def make(tmp_path, monkeypatch):
    monkeypatch.setenv("TRACEPARENT_REGISTRY", str(tmp_path / "tp.json"))
    for var in ("A2A_PUBLIC_URL", "A2A_TOKEN", "A2A_MAX_RUNS_PER_HOUR", "TUNNEL", "A2A_AUTH", "A2A_RUN_ID_PATTERN"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("A2A_RUN_WAIT_SECONDS", "0")

    def _make(routes: dict):
        worker = Worker(routes)
        return TestClient(a2a.create_app(WORKER, transport=httpx.MockTransport(worker))), worker

    return _make


def send(client, text, method="message/send", headers=None, rpc_id=1):
    msg = {"kind": "message", "messageId": "m-1", "role": "user", "parts": [{"kind": "text", "text": text}]}
    body = {"jsonrpc": "2.0", "id": rpc_id, "method": method, "params": {"message": msg}}
    r = client.post("/", json=body, headers=headers or {})
    assert r.status_code == 200
    return r.json()


def reply_text(resp) -> str:
    task = resp["result"]
    assert task["kind"] == "task" and task["status"]["state"] == "completed"
    text = task["artifacts"][0]["parts"][0]["text"]
    assert task["status"]["message"]["parts"][0]["text"] == text
    return text


def test_agent_card_is_served_with_a_semver_version(make, monkeypatch):
    client, _ = make({})
    card = client.get("/.well-known/agent-card.json").json()
    assert re.fullmatch(r"\d+\.\d+\.\d+", card["version"])
    assert card["preferredTransport"] == "JSONRPC" and {s["id"] for s in card["skills"]} == {"run", "status", "report"}
    assert card["url"] == "http://testserver/"
    monkeypatch.setenv("A2A_PUBLIC_URL", "https://tunnel.example/")
    card = client.get("/.well-known/agent.json").json()
    assert card["url"] == card["supportedInterfaces"][0]["url"] == "https://tunnel.example/"


def test_run_forwards_to_crash_run(make):
    client, worker = make({("POST", "/crash/run"): (200, {"id": RUN, "result": "10 entries reconciled"})})
    text = reply_text(send(client, f"please run {RUN}"))
    assert text == f"{RUN} completed.\n10 entries reconciled"
    assert [(m, p) for m, p, _, _ in worker.seen] == [("GET", f"/runs/{RUN}"), ("POST", "/crash/run")]
    assert json.loads(worker.seen[1][3]) == {"id": RUN}


def test_worker_202_means_still_running(make):
    client, _ = make({("POST", "/crash/run"): (202, {"id": RUN, "message": "still running"})})
    assert "still running, ask again" in reply_text(send(client, f"run {RUN}"))


def test_worker_read_timeout_means_still_running(make):
    client, _ = make({("POST", "/crash/run"): httpx.ReadTimeout("slow")})
    assert "still running, ask again" in reply_text(send(client, f"run {RUN}"))


def test_worker_down_is_reported_not_raised(make):
    client, _ = make({("POST", "/crash/run"): httpx.ConnectError("refused")})
    text = reply_text(send(client, f"run {RUN}"))
    assert text.startswith(f"worker is down ({WORKER})") and f'"run {RUN}"' in text


def test_worker_error_is_passed_on(make):
    client, _ = make({("POST", "/crash/run"): (400, {"id": "x", "message": "invalid run_id"})})
    assert reply_text(send(client, "run nasiko-emr-3")) == "nasiko-emr-3 failed (worker 400): invalid run_id"


def test_status_lists_steps(make):
    body = {"id": RUN, "status": "RUNNING", "steps": [{"step": "load_queue", "status": "DONE"}], "tool_log": []}
    client, _ = make({("GET", f"/runs/{RUN}"): (200, body)})
    assert reply_text(send(client, f"status {RUN}")) == f"{RUN}: RUNNING\n  load_queue: DONE"


def test_report_combines_tokens_and_provenance(make):
    client, worker = make(
        {("GET", "/tokens"): (200, TOKENS), ("GET", "/provenance"): (200, {"run_id": RUN, "rows": [ROW]})}
    )
    text = reply_text(send(client, f"Report {RUN}"))
    assert "Durable resume: 12 calls / 13,570 tokens" in text and "Saved: 23,671 tokens" in text
    assert "Naive baseline attempt a1" in text
    assert "E-004 | FLAGGED | DUPLICATE | cites E-004, E-004P | decision STILL_NEEDED | not yet approved" in text
    assert [(m, p, q) for m, p, q, _ in worker.seen] == [
        ("GET", "/tokens", {"run_id": RUN}),
        ("GET", "/provenance", {"run_id": RUN}),
    ]


def test_traceparent_registry_is_overwritten_per_run(make, tmp_path):
    client, _ = make({("POST", "/crash/run"): (202, {}), ("GET", "/runs/nasiko-emr-62"): (200, {"status": "X"})})
    reg = tmp_path / "tp.json"
    send(client, f"run {RUN}", headers={"traceparent": TP1, "tracestate": "nasiko=1"})
    send(client, "status nasiko-emr-62", headers={"traceparent": TP1})
    first = json.loads(reg.read_text())
    assert first[RUN]["traceparent"] == TP1 and first[RUN]["tracestate"] == "nasiko=1"
    send(client, f"run {RUN}", headers={"traceparent": TP2})  # re-attach after a restart: new trace
    after = json.loads(reg.read_text())
    assert after[RUN]["traceparent"] == TP2 and after[RUN]["tracestate"] is None
    assert after["nasiko-emr-62"] == first["nasiko-emr-62"]
    assert set(after[RUN]) == {"traceparent", "tracestate", "updated_at"}
    send(client, f"run {RUN}", headers={"traceparent": "garbage"})
    send(client, f"run {RUN}")
    assert json.loads(reg.read_text()) == after  # missing/invalid traceparent never clobbers a good one
    assert [p.name for p in tmp_path.iterdir()] == ["tp.json"]  # no temp file left behind


def test_v1_send_message_shape(make):
    client, _ = make({("POST", "/crash/run"): (202, {})})
    msg = {"messageId": "m-2", "role": "ROLE_USER", "parts": [{"text": f"run {RUN}"}], "contextId": "ctx-9"}
    r = client.post("/", json={"jsonrpc": "2.0", "id": "a", "method": "SendMessage", "params": {"message": msg}})
    task = r.json()["result"]["task"]
    assert task["status"]["state"] == "TASK_STATE_COMPLETED" and task["contextId"] == "ctx-9"
    assert "still running, ask again" in task["artifacts"][0]["parts"][0]["text"]


def test_no_run_id_gets_help_without_calling_the_worker(make):
    client, worker = make({})
    assert reply_text(send(client, "hello")) == a2a.HELP and worker.seen == []


@pytest.mark.parametrize(
    "body,code",
    [
        (b"{not json", -32700),
        (json.dumps({"id": 1, "method": "message/send"}).encode(), -32600),
        (json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tasks/cancel", "params": {}}).encode(), -32601),
        (json.dumps({"jsonrpc": "2.0", "id": 1, "method": "message/send", "params": {}}).encode(), -32602),
    ],
)
def test_json_rpc_errors(make, body, code):
    client, _ = make({})
    r = client.post("/", content=body, headers={"content-type": "application/json"})
    assert r.json()["error"]["code"] == code


@pytest.mark.parametrize(
    "text,expected",
    [
        ("check the status of run nasiko-emr-3", ("status", "nasiko-emr-3")),
        ("Report on run nasiko-emr-3 please", ("report", "nasiko-emr-3")),
        ("please run nasiko-emr-42", ("run", "nasiko-emr-42")),
        ("run cc-emr-3", None),
        ("run emr-42", None),
        ("nasiko-emr-2 is done, now run nasiko-emr-3", ("run", "nasiko-emr-3")),
        ("nasiko-emr-3 status?", ("status", "nasiko-emr-3")),
        ("run nasiko-emr-3-extra", None),
        ("run xnasiko-emr-3_", None),
        ("status", None),
    ],
)
def test_parse_command(text, expected):
    assert a2a.parse_command(text) == expected


def test_status_question_never_starts_a_run(make):
    client, worker = make({("GET", "/runs/nasiko-emr-3"): (200, {"status": "COMPLETED", "steps": []})})
    send(client, "check the status of run nasiko-emr-3")
    assert [(m, p) for m, p, _, _ in worker.seen] == [("GET", "/runs/nasiko-emr-3")]


def test_worker_read_timeout_is_read_when_the_app_is_built(tmp_path, monkeypatch):
    seen = []

    def handler(request):
        seen.append(request.extensions["timeout"]["read"])
        return httpx.Response(202, json={})

    monkeypatch.setenv("TRACEPARENT_REGISTRY", str(tmp_path / "tp.json"))
    monkeypatch.setenv("A2A_WORKER_TIMEOUT", "7")  # as main() sets it from .env before create_app
    monkeypatch.setenv("A2A_RUN_WAIT_SECONDS", "0")
    client = TestClient(a2a.create_app(WORKER, transport=httpx.MockTransport(handler)))
    send(client, f"run {RUN}")
    assert seen and set(seen) == {7.0}


# --- auth, exposure, limits (human decision on #19) -------------------------------------------------------------


def test_card_is_public_and_advertises_bearer(make, monkeypatch):
    monkeypatch.setenv("A2A_TOKEN", "s3cret-token")
    client, _ = make({})
    card = client.get("/.well-known/agent-card.json").json()
    assert card["securitySchemes"]["bearer"] == {
        **card["securitySchemes"]["bearer"],
        "type": "http",
        "scheme": "bearer",
    }
    assert card["security"] == [{"bearer": []}]
    assert "s3cret-token" not in json.dumps(card)


@pytest.mark.parametrize(
    "auth,status",
    [(None, 401), ("Bearer wrong", 401), ("Basic s3cret-token", 401), ("bearer s3cret-token", 200)],
)
def test_bearer_token_required_when_set(make, monkeypatch, auth, status):
    monkeypatch.setenv("A2A_TOKEN", "s3cret-token")
    client, worker = make({("POST", "/crash/run"): (202, {})})
    body = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "message/send",
        "params": {"message": {"messageId": "m", "role": "user", "parts": [{"kind": "text", "text": f"run {RUN}"}]}},
    }
    r = client.post("/", json=body, headers={"Authorization": auth} if auth else {})
    assert r.status_code == status
    if status == 401:
        assert r.headers["www-authenticate"] == "Bearer" and worker.seen == []
    else:
        assert "still running" in reply_text(r.json())


def test_no_docs_or_openapi_routes(make):
    client, _ = make({})
    assert [client.get(p).status_code for p in ("/docs", "/redoc", "/openapi.json")] == [404, 404, 404]


@pytest.fixture
def no_uvicorn(monkeypatch):
    import uvicorn

    calls = []
    monkeypatch.setattr(uvicorn, "run", lambda app, **kw: calls.append(kw))
    for var in ("A2A_TOKEN", "TUNNEL", "A2A_HOST", "A2A_AUTH", "A2A_RUN_ID_PATTERN"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.chdir(Path(__file__).parent)  # no .env here
    return calls


@pytest.mark.parametrize("host,tunnel", [("0.0.0.0", ""), ("192.168.1.5", ""), ("127.0.0.1", "1")])
def test_refuses_to_start_exposed_without_token(no_uvicorn, monkeypatch, capsys, host, tunnel):
    monkeypatch.setenv("TUNNEL", tunnel)
    with pytest.raises(SystemExit) as e:
        a2a.main(["--host", host])
    assert e.value.code == 2 and no_uvicorn == [] and "A2A_TOKEN" in capsys.readouterr().err


def test_starts_when_local_or_token_set(no_uvicorn, monkeypatch, capsys):
    a2a.main(["--host", "127.0.0.1"])
    monkeypatch.setenv("A2A_TOKEN", "s3cret-token")
    monkeypatch.setenv("TUNNEL", "1")
    a2a.main(["--host", "0.0.0.0"])
    assert [kw["host"] for kw in no_uvicorn] == ["127.0.0.1", "0.0.0.0"]
    assert "s3cret-token" not in capsys.readouterr().out


def test_other_run_ids_are_never_forwarded(make):
    client, worker = make({})
    for text in ("run cc-emr-3", "status emr-42", "report devin-emr-1", "run nasiko-emr-3x"):
        assert reply_text(send(client, text)) == a2a.HELP
    assert worker.seen == []


def test_new_runs_are_rate_limited_but_reattach_is_free(make, monkeypatch):
    monkeypatch.setenv("A2A_MAX_RUNS_PER_HOUR", "2")
    client, worker = make(
        {
            ("POST", "/crash/run"): (202, {}),
            ("GET", "/runs/nasiko-emr-9"): (200, {"status": "RUNNING"}),  # started before this adapter
            ("GET", "/runs/nasiko-emr-1"): (200, {"status": "NOT_FOUND"}),
        }
    )
    assert "still running" in reply_text(send(client, "run nasiko-emr-1"))
    assert "still running" in reply_text(send(client, "run nasiko-emr-2"))
    assert reply_text(send(client, "run nasiko-emr-3")).startswith("refused: at most 2 new runs per hour")
    assert "still running" in reply_text(send(client, "run nasiko-emr-1"))  # re-attach
    assert "still running" in reply_text(send(client, "run nasiko-emr-9"))  # the worker already knows it
    posted = [json.loads(c)["id"] for m, p, _, c in worker.seen if m == "POST"]
    assert posted == ["nasiko-emr-1", "nasiko-emr-2", "nasiko-emr-1", "nasiko-emr-9"]
    assert all(m == "GET" for m, _, _, _ in worker.seen if m != "POST")


def test_rate_limit_window_rolls_over():
    now = [0.0]
    lim = a2a.RunLimiter(1, clock=lambda: now[0])
    assert lim.admit("nasiko-emr-1", lambda: False) and not lim.admit("nasiko-emr-2", lambda: False)
    now[0] = 3600.0
    assert lim.admit("nasiko-emr-2", lambda: False)


def test_status_and_report_are_read_only(make):
    client, worker = make(
        {
            ("GET", f"/runs/{RUN}"): (200, {"status": "COMPLETED", "steps": []}),
            ("GET", "/tokens"): (200, TOKENS),
            ("GET", "/provenance"): (200, {"rows": []}),
        }
    )
    send(client, f"status {RUN}")
    send(client, f"report {RUN}")
    assert {m for m, _, _, _ in worker.seen} == {"GET"}


@pytest.mark.parametrize(
    "method,path,ok",
    [
        ("POST", "/crash/run", True),
        ("GET", "/runs/nasiko-emr-1", True),
        ("GET", "/tokens", True),
        ("GET", "/provenance", True),
        ("POST", "/crash/kill", False),
        ("POST", "/emr/mode", False),
        ("GET", "/emr/mode", False),
        ("POST", "/paper-entries", False),
        ("POST", "/approve", False),
        ("GET", "/runs/cc-emr-1", False),
    ],
)
def test_only_run_status_tokens_provenance_are_forwarded(method, path, ok):
    assert a2a.forwarded_ok(method, path) is ok


def test_client_hook_blocks_anything_else(tmp_path, monkeypatch):
    seen = []
    monkeypatch.setenv("TRACEPARENT_REGISTRY", str(tmp_path / "tp.json"))
    app = a2a.create_app(WORKER, transport=httpx.MockTransport(lambda r: seen.append(r) or httpx.Response(200)))
    hook_client = next(
        c.cell_contents
        for route in app.routes
        if getattr(route, "path", None) == "/"
        for c in (route.endpoint.__closure__ or ())
        if isinstance(c.cell_contents, httpx.Client)
    )
    with pytest.raises(PermissionError):
        hook_client.post("/crash/kill")
    assert seen == []


# --- configurable run-ID pattern, A2A_AUTH modes, capped run wait (human decisions on #19, 14:38) ----------------


def test_run_id_pattern_is_configurable(make, monkeypatch):
    monkeypatch.setenv("A2A_RUN_ID_PATTERN", r"^cc-emr-1\d\d$")
    client, worker = make({("POST", "/crash/run"): (200, {"result": "ok"})})
    assert reply_text(send(client, "run nasiko-emr-3")).startswith('Send "run <id>"')
    assert reply_text(send(client, "run cc-emr-12")).startswith('Send "run <id>"')
    assert reply_text(send(client, "run cc-emr-123")).startswith("cc-emr-123 completed.")
    assert [p for m, p, _, _ in worker.seen] == ["/runs/cc-emr-123", "/crash/run"]
    assert a2a.forwarded_ok("GET", "/runs/cc-emr-123", a2a.run_id_regexes(r"^cc-emr-1\d\d$")[1])
    assert not a2a.forwarded_ok("GET", "/runs/cc-emr-123")


@pytest.mark.parametrize(
    "pattern", [r"nasiko-emr-\d+", r"^nasiko-emr-\d+", r"nasiko-emr-\d+$", r"^nasiko-emr-\d+\$", "^(oops$"]
)
def test_unanchored_or_bad_pattern_refuses_to_start(no_uvicorn, monkeypatch, capsys, pattern):
    monkeypatch.setenv("A2A_RUN_ID_PATTERN", pattern)
    with pytest.raises(SystemExit) as e:
        a2a.main(["--host", "127.0.0.1"])
    assert e.value.code == 2 and no_uvicorn == [] and "A2A_RUN_ID_PATTERN" in capsys.readouterr().err


def test_platform_mode_skips_bearer_but_keeps_limits(make, monkeypatch):
    monkeypatch.setenv("A2A_AUTH", "platform")
    monkeypatch.setenv("A2A_TOKEN", "s3cret-token")  # ignored in platform mode
    monkeypatch.setenv("A2A_MAX_RUNS_PER_HOUR", "1")
    client, worker = make({("POST", "/crash/run"): (200, {"result": "ok"})})
    assert reply_text(send(client, "run nasiko-emr-1")).startswith("nasiko-emr-1 completed.")
    assert reply_text(send(client, "run nasiko-emr-2")).startswith("refused: at most 1 new runs per hour")
    assert reply_text(send(client, "run cc-emr-3")) == a2a.HELP
    assert [m for m, _, _, _ in worker.seen].count("POST") == 1


def test_bearer_mode_is_the_default(make, monkeypatch):
    monkeypatch.setenv("A2A_TOKEN", "s3cret-token")
    client, worker = make({})
    body = {"jsonrpc": "2.0", "id": 1, "method": "message/send", "params": {"message": {"parts": [{"text": "x"}]}}}
    assert client.post("/", json=body).status_code == 401 and worker.seen == []


def test_platform_mode_starts_exposed_with_one_warning(no_uvicorn, monkeypatch, capsys):
    monkeypatch.setenv("A2A_AUTH", "platform")
    a2a.main(["--host", "0.0.0.0"])
    err = capsys.readouterr().err
    assert [kw["host"] for kw in no_uvicorn] == ["0.0.0.0"] and err.count("WARN") == 1


def test_platform_mode_refused_with_tunnel(no_uvicorn, monkeypatch, capsys):
    monkeypatch.setenv("A2A_AUTH", "platform")
    monkeypatch.setenv("TUNNEL", "1")
    monkeypatch.setenv("A2A_TOKEN", "s3cret-token")
    with pytest.raises(SystemExit) as e:
        a2a.main(["--host", "127.0.0.1"])
    assert e.value.code == 2 and no_uvicorn == [] and "TUNNEL=1" in capsys.readouterr().err


def test_unknown_auth_mode_refuses_to_start(no_uvicorn, monkeypatch, capsys):
    monkeypatch.setenv("A2A_AUTH", "none")
    with pytest.raises(SystemExit) as e:
        a2a.main(["--host", "127.0.0.1"])
    assert e.value.code == 2 and no_uvicorn == [] and "A2A_AUTH" in capsys.readouterr().err


@pytest.fixture
def fake_time(monkeypatch):
    now = [0.0]
    monkeypatch.setattr(a2a, "_clock", lambda: now[0])
    monkeypatch.setattr(a2a, "_sleep", lambda s: now.__setitem__(0, now[0] + s))
    return now


class Script:
    """Worker transport answering each (method, path) from a list of responses/exceptions, in order."""

    def __init__(self, routes: dict):
        self.routes, self.seen = {k: list(v) for k, v in routes.items()}, []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.seen.append((request.method, request.url.path))
        queue = self.routes[(request.method, request.url.path)]
        item = queue.pop(0) if len(queue) > 1 else queue[0]
        if isinstance(item, Exception):
            raise item
        return httpx.Response(item[0], json=item[1])


def _wait_client(script, monkeypatch, wait="120"):
    monkeypatch.setenv("A2A_RUN_WAIT_SECONDS", wait)
    return TestClient(a2a.create_app(WORKER, transport=httpx.MockTransport(script)))


def test_run_waits_for_completion_by_polling(make, fake_time, monkeypatch):
    script = Script(
        {
            ("GET", f"/runs/{RUN}"): [
                (200, {"status": "NOT_FOUND"}),
                (200, {"status": "RUNNING"}),
                (200, {"status": "RUNNING"}),
                (200, {"status": "COMPLETED"}),
            ],
            ("POST", "/crash/run"): [(202, {}), (200, {"result": "3 written, 1 flagged"})],
        }
    )
    text = reply_text(send(_wait_client(script, monkeypatch), f"run {RUN}"))
    assert text == f"{RUN} completed.\n3 written, 1 flagged"
    assert [m for m, _ in script.seen] == ["GET", "POST", "GET", "GET", "GET", "POST"]
    assert fake_time[0] == 3 * a2a.POLL_SECONDS


def test_run_wait_survives_a_worker_restart(make, fake_time, monkeypatch):
    script = Script(
        {
            ("GET", f"/runs/{RUN}"): [
                (200, {"status": "RUNNING"}),
                httpx.ConnectError("refused"),
                httpx.ConnectError("refused"),
                (200, {"status": "COMPLETED"}),
            ],
            ("POST", "/crash/run"): [httpx.RemoteProtocolError("worker died"), (200, {"result": "done"})],
        }
    )
    assert reply_text(send(_wait_client(script, monkeypatch), f"run {RUN}")) == f"{RUN} completed.\ndone"


def test_run_wait_is_capped(make, fake_time, monkeypatch):
    script = Script({("GET", f"/runs/{RUN}"): [(200, {"status": "RUNNING"})], ("POST", "/crash/run"): [(202, {})]})
    text = reply_text(send(_wait_client(script, monkeypatch, "10"), f"run {RUN}"))
    assert "still running, ask again" in text
    assert fake_time[0] == 10.0 and [m for m, _ in script.seen].count("POST") == 1


def test_run_wait_cap_with_worker_still_down_says_so(make, fake_time, monkeypatch):
    script = Script(
        {
            ("GET", f"/runs/{RUN}"): [(200, {"status": "RUNNING"}), httpx.ConnectError("refused")],
            ("POST", "/crash/run"): [httpx.RemoteProtocolError("worker died")],
        }
    )
    assert reply_text(send(_wait_client(script, monkeypatch, "6"), f"run {RUN}")).startswith("worker is down")


def test_first_post_read_timeout_is_capped_at_the_wait(make, fake_time, monkeypatch):
    monkeypatch.setenv("A2A_WORKER_TIMEOUT", "150")
    reads = []

    def handler(request):
        if request.method == "POST":
            reads.append(request.extensions["timeout"]["read"])
        return httpx.Response(202 if request.method == "POST" else 200, json={"status": "RUNNING"})

    monkeypatch.setenv("A2A_RUN_WAIT_SECONDS", "10")
    send(TestClient(a2a.create_app(WORKER, transport=httpx.MockTransport(handler))), f"run {RUN}")
    assert reads == [10.0]


def test_run_sent_while_the_worker_restarts_waits_for_it(make, fake_time, monkeypatch):
    script = Script(
        {
            ("GET", f"/runs/{RUN}"): [httpx.ConnectError("refused"), (200, {"status": "RUNNING"})],
            ("POST", "/crash/run"): [(200, {"result": "done"})],
        }
    )
    assert reply_text(send(_wait_client(script, monkeypatch), f"run {RUN}")) == f"{RUN} completed.\ndone"
    assert fake_time[0] == a2a.POLL_SECONDS
