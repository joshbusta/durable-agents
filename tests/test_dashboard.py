"""T-15 dashboard: TestClient against the dashboard, worker and supervisor mocked with httpx.MockTransport."""

from __future__ import annotations

import ast
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from src.dashboard import app as dash

RUN = "devin-emr-77"
WORKER = "http://worker"
SUP = "http://sup"

TOKENS = {
    "run_id": RUN,
    "durable": {
        "calls": 12,
        "prompt_tokens": 13120,
        "completion_tokens": 450,
        "usd": 0.0022,
        "replayed": 9,
        "rerun": 1,
    },
    "naive": {"calls": 21, "prompt_tokens": 21400, "completion_tokens": 720, "usd": 0.0036, "replayed": 0, "rerun": 10},
    "saved": {"calls": 9, "tokens": 8550, "usd": 0.0014, "pct": 38.7},
}
PROVENANCE = {
    "run_id": RUN,
    "rows": [
        {
            "write_key": f"{RUN}:write:E-004",
            "status": "FLAGGED",
            "entry": "E-004",
            "entry_source": "paper",
            "decision": "STILL_NEEDED",
            "rule": "R-STILL-NEEDED",
            "approved_by": "not yet approved",
            "flag_kind": "DUPLICATE",
            "flag_status": "OPEN",
            "cites": ["E-004", "E-004P"],
        }
    ],
}
RUN_STATUS = {
    "id": RUN,
    "status": "RUNNING",
    "steps": [{"step": "load_queue", "status": "DONE"}],
    "tool_log": [">>> TOOL load_queue START"],
}


class World:
    """Mock worker + supervisor. Flip `worker_up` / `sup_up`; every request lands in `calls`."""

    def __init__(self, tokens_status: int = 200, sup_up: bool = False):
        self.worker_up = True
        self.sup_up = sup_up
        self.tokens_status = tokens_status
        self.calls: list[tuple[str, str]] = []

    def __call__(self, req: httpx.Request) -> httpx.Response:
        host, path, method = req.url.host, req.url.path, req.method
        self.calls.append((method, f"{host}{path}"))
        if host == "sup":
            if not self.sup_up:
                raise httpx.ConnectError("supervisor down", request=req)
            if path == "/worker":
                return httpx.Response(200, json={"state": "down", "pid": None, "restarts": 1})
            if path == "/paper-entries":
                return httpx.Response(200, json={"entry_id": "E-004P", "added": True})
            if path == "/worker/restart":
                return httpx.Response(200, json={"state": "starting"})
        if not self.worker_up:
            raise httpx.ConnectError("worker down", request=req)
        routes = {
            ("GET", "/health"): (200, {"agent_id": "devin", "pid": 4242}),
            ("GET", f"/runs/{RUN}"): (200, RUN_STATUS),
            ("GET", "/tokens"): (self.tokens_status, TOKENS if self.tokens_status == 200 else {"pending": "T-11"}),
            ("GET", "/provenance"): (200, PROVENANCE),
            ("GET", "/emr/mode"): (200, {"mode": "up"}),
            ("POST", "/emr/mode"): (200, {"mode": "flaky"}),
            ("POST", "/approve"): (501, {"pending": "T-14"}),
            ("POST", "/paper-entries"): (200, {"entry_id": "E-004P", "added": True}),
            ("POST", "/crash/run"): (202, {"id": RUN, "message": "still running"}),
        }
        if (method, path) == ("POST", "/crash/kill"):
            self.worker_up = False
            raise httpx.RemoteProtocolError("server disconnected", request=req)
        status, body = routes.get((method, path), (404, {"error": "no route"}))
        return httpx.Response(status, json=body)


def client(world: World, supervisor: str | None = None) -> TestClient:
    return TestClient(dash.create_app(WORKER, RUN, supervisor, transport=httpx.MockTransport(world)))


def test_worker_up_renders_every_panel():
    s = client(World()).get("/api/state").json()
    assert s["worker"] == {"up": True, "checked": s["worker"]["checked"], "agent_id": "devin", "pid": 4242}
    p = s["panels"]
    assert p["tokens"]["data"]["saved"]["tokens"] == 8550
    assert p["provenance"]["data"]["rows"][0]["cites"] == ["E-004", "E-004P"]
    assert p["run"]["data"]["status"] == "RUNNING"
    assert p["emr_mode"]["data"] == {"mode": "up"}
    assert not any(slot["stale"] for slot in p.values())
    assert s["buttons"] == {
        "run": True,
        "kill": True,
        "emr_mode": True,
        "paper_entry": {"enabled": True, "via": "worker"},
        "approve": False,
        "restart_worker": False,
    }
    assert s["claim"] == "no completed step is re-billed; only the interrupted step re-runs"


def test_reads_are_scoped_to_the_run():
    world = World()
    c = client(world)
    c.get("/api/state")
    assert ("GET", f"worker/runs/{RUN}") in world.calls
    assert not any(m == "POST" and p != "worker/approve" for m, p in world.calls)  # polling never acts


def test_worker_down_keeps_stale_panels_and_disables_worker_buttons():
    world = World()
    c = client(world)
    first = c.get("/api/state").json()
    world.worker_up = False
    s = c.get("/api/state").json()
    assert s["worker"]["up"] is False
    for name in ("tokens", "provenance", "run"):
        assert s["panels"][name]["stale"] is True
        assert s["panels"][name]["data"] == first["panels"][name]["data"]
        assert s["panels"][name]["as_of"] == first["panels"][name]["as_of"]
    b = s["buttons"]
    assert (b["run"], b["kill"], b["emr_mode"], b["approve"]) == (False, False, False, False)
    assert b["paper_entry"] == {"enabled": False, "via": None, "hint": "run scripts/inject_paper_duplicate.py"}
    world.worker_up = True
    back = c.get("/api/state").json()
    assert back["worker"]["up"] and not back["panels"]["tokens"]["stale"]


def test_slow_health_counts_as_down(monkeypatch):
    world = World()
    seen = {}

    def slow(req):
        if req.url.path == "/health":
            seen["timeout"] = req.extensions["timeout"]["read"]
            raise httpx.ReadTimeout("slow", request=req)
        return world(req)

    c = TestClient(dash.create_app(WORKER, RUN, transport=httpx.MockTransport(slow)))
    assert c.get("/api/state").json()["worker"]["up"] is False
    assert seen["timeout"] == dash.HEALTH_TIMEOUT == 1.0


def test_worker_down_before_any_read_is_not_stale():
    world = World()
    world.worker_up = False
    s = client(world).get("/api/state").json()
    assert all(slot == {"data": None, "as_of": None, "stale": False} for slot in s["panels"].values())


def test_paper_entry_goes_to_the_supervisor_while_the_worker_is_down():
    world = World(sup_up=True)
    c = client(world, SUP)
    world.worker_up = False
    s = c.get("/api/state").json()
    assert s["supervisor"]["reachable"] and s["supervisor"]["state"] == "down"
    assert s["buttons"]["paper_entry"] == {"enabled": True, "via": "supervisor"}
    assert s["buttons"]["restart_worker"] is True
    r = c.post("/api/paper-entry")
    assert r.status_code == 200 and r.headers["X-Routed-Via"] == "supervisor"
    assert ("POST", "sup/paper-entries") in world.calls
    assert ("POST", "worker/paper-entries") not in world.calls


def test_paper_entry_goes_to_the_worker_when_up():
    world = World(sup_up=True)
    r = client(world, SUP).post("/api/paper-entry")
    assert r.headers["X-Routed-Via"] == "worker"
    assert ("POST", "worker/paper-entries") in world.calls


def test_paper_entry_with_nothing_reachable_points_at_the_script():
    world = World()
    world.worker_up = False
    r = client(world).post("/api/paper-entry")
    assert r.status_code == 503 and r.json()["hint"] == "run scripts/inject_paper_duplicate.py"


def test_unreachable_supervisor_is_ignored():
    s = client(World(sup_up=False), SUP).get("/api/state").json()
    assert s["supervisor"] == {"reachable": False}
    assert s["buttons"]["restart_worker"] is False


def test_tokens_501_shows_pending():
    s = client(World(tokens_status=501)).get("/api/state").json()
    assert s["panels"]["tokens"]["data"] == {"pending": "T-11"}


def test_approve_501_keeps_the_button_disabled_and_is_probed_sparingly():
    world = World()
    c = client(world)
    for _ in range(3):
        assert c.get("/api/state").json()["buttons"]["approve"] is False
    assert world.calls.count(("POST", "worker/approve")) == 1
    r = c.post("/api/approve", json={"write_key": f"{RUN}:write:E-001"})
    assert r.status_code == 501 and r.json() == {"pending": "T-14"}


def test_chaos_buttons_relay_to_the_worker():
    world = World()
    c = client(world)
    assert c.post("/api/run").status_code == 202
    assert c.post("/api/emr-mode", json={"mode": "flaky"}).json() == {"mode": "flaky"}
    assert c.post("/api/emr-mode", json={"mode": "sideways"}).status_code == 422
    assert c.post("/api/kill").json() == {"killed": True}
    assert c.post("/api/run").status_code == 503


def test_restart_needs_a_supervisor():
    assert client(World()).post("/api/worker/restart").status_code == 503
    assert client(World(sup_up=True), SUP).post("/api/worker/restart").json() == {"state": "starting"}


def test_index_page_has_the_panels_and_heartbeat():
    html = client(World()).get("/").text
    for marker in ('id="tokens"', 'id="provenance"', 'id="run"', "worker heartbeat", 'id="banner"', "<title>ChartOnce", "<h1>ChartOnce"):
        assert marker in html
    assert "<audio" not in html  # no sound


def test_bad_run_id_is_rejected():
    with pytest.raises(ValueError):
        dash.create_app(WORKER, "not a run id")


def test_dashboard_is_http_only():
    """It never imports the worker, the tools, or anything that opens .rl/EMR/ledger files."""
    root = Path(__file__).resolve().parents[1]
    banned = ("src.app", "src.tools", "src.graph", "src.emr_mock", "src.llm_ledger", "src.token_report", "relate")
    for f in [*(root / "src/dashboard").glob("*.py"), root / "scripts/dashboard.py"]:
        for node in ast.walk(ast.parse(f.read_text())):
            names = (
                [a.name for a in node.names]
                if isinstance(node, ast.Import)
                else [node.module or ""]
                if isinstance(node, ast.ImportFrom)
                else []
            )
            for n in names:
                assert not n.startswith(banned), f"{f.name} imports {n}"


def test_run_still_waiting_is_202_not_worker_down():
    def slow_run(req):
        if req.url.path == "/crash/run":
            raise httpx.ReadTimeout("still waiting", request=req)
        return World()(req)

    c = TestClient(dash.create_app(WORKER, RUN, transport=httpx.MockTransport(slow_run)))
    r = c.post("/api/run")
    assert r.status_code == 202 and r.json()["id"] == RUN


def test_cross_origin_posts_are_refused():
    world = World()
    c = client(world)
    assert c.post("/api/kill", headers={"Origin": "http://evil.example"}).status_code == 403
    assert ("POST", "worker/crash/kill") not in world.calls
    assert c.post("/api/kill", headers={"Origin": "http://testserver"}).json() == {"killed": True}
