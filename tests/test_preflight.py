"""T-27: make preflight, offline (httpx.MockTransport, tmp data dir)."""

import importlib.util
from pathlib import Path

import httpx
import pytest

from src.graph.conn import connect
from src.graph.seed import seed

_spec = importlib.util.spec_from_file_location("preflight", Path(__file__).parents[1] / "scripts" / "preflight.py")
preflight = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(preflight)

NASIKO = "https://nasiko.test"


@pytest.fixture
def data(tmp_path, monkeypatch):
    with connect(tmp_path / "memory.rl") as conn:
        seed(conn)
    (tmp_path / "emr_mode.demo").write_text("up\n")
    monkeypatch.setenv("NASIKO_URL", NASIKO)
    return tmp_path


class Fake:
    """The demo services; `down` lists hosts that refuse connections."""

    def __init__(self, data: Path, down=(), run_status="NOT_FOUND", mode="up", ledger=None):
        self.down, self.run_status, self.mode = set(down), run_status, mode
        self.ledger = str(ledger or data / "llm_calls.jsonl")
        self.methods = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.methods.append(request.method)
        host = f"{request.url.host}:{request.url.port}" if request.url.port else request.url.host
        if host in self.down:
            raise httpx.ConnectError("refused", request=request)
        path = request.url.path
        routes = {
            ("localhost:8000", "/health"): {"agent_id": "demo", "pid": 7},
            ("localhost:8000", "/emr/mode"): {"mode": self.mode},
            ("localhost:8000", "/runs/emr-42"): {"id": "emr-42", "status": self.run_status},
            ("localhost:8010", "/health"): {"mode": "live", "ledger": self.ledger, "calls": 0},
            ("localhost:8020", "/"): {},
        }
        if (host, path) in routes:
            return httpx.Response(200, json=routes[(host, path)])
        if host == "nasiko.test":
            return httpx.Response(404)
        return httpx.Response(500)


def _run(data, fake, *args):
    lines = []
    code = preflight.main(["--data-dir", str(data), *args], httpx.MockTransport(fake), lines.append)
    return code, {line.split("  ")[1].strip(): line for line in lines if line[:4] in ("PASS", "FAIL")}


def test_all_pass_with_only_get_requests(data):
    fake = Fake(data)
    code, checks = _run(data, fake)
    assert code == 0, checks
    assert len(checks) == 8 and all(line.startswith("PASS") for line in checks.values())
    assert set(fake.methods) == {"GET"}
    assert "contents not readable while the worker holds it" in checks["demo graph seeded"]
    assert "HTTP 404" in checks["NASIKO_URL reachable"]  # any HTTP answer = reachable
    assert not (data / "llm_calls.jsonl").exists()  # read-only: nothing created


def test_worker_down_reads_the_graph_and_mode_file_but_cannot_check_emr_42(data):
    code, checks = _run(data, Fake(data, down={"localhost:8000"}))
    assert code == 1
    assert checks["worker /health"].startswith("FAIL")
    assert checks["demo graph seeded"].startswith("PASS") and "Patient=" in checks["demo graph seeded"]
    assert checks["EMR mode = up"].startswith("PASS")
    assert (
        checks["emr-42 not already used"].startswith("FAIL") and "worker is down" in checks["emr-42 not already used"]
    )


def test_unseeded_graph_fails(tmp_path, monkeypatch):
    monkeypatch.setenv("NASIKO_URL", NASIKO)
    code, checks = _run(tmp_path, Fake(tmp_path))
    assert code == 1 and checks["demo graph seeded"].startswith("FAIL")


def test_used_emr_42_and_emr_down_fail(data):
    code, checks = _run(data, Fake(data, run_status="COMPLETED", mode="down"))
    assert code == 1
    assert checks["emr-42 not already used"].startswith("FAIL") and "purge" in checks["emr-42 not already used"]
    assert checks["EMR mode = up"].startswith("FAIL")


def test_proxy_writing_another_ledger_fails(data):
    code, checks = _run(data, Fake(data, ledger=data / "llm_calls.cc.jsonl"))
    assert code == 1 and "the proxy writes" in checks["ledger path writable"]


def test_unwritable_ledger_dir_fails(data, monkeypatch):
    monkeypatch.setattr(preflight.os, "access", lambda path, mode: False)
    code, checks = _run(data, Fake(data))
    assert code == 1 and "not writable" in checks["ledger path writable"]


def test_services_down_and_nasiko_unset_fail(data, monkeypatch):
    monkeypatch.delenv("NASIKO_URL")
    code, checks = _run(data, Fake(data, down={"localhost:8010", "localhost:8020"}))
    assert code == 1
    for name in ("LLM proxy up", "dashboard reachable", "NASIKO_URL reachable"):
        assert checks[name].startswith("FAIL"), name
    assert "NASIKO_URL not set" in checks["NASIKO_URL reachable"]
