"""T-09: the proxy's Nasiko gateway path (upstream override + traceparent from the T-22 registry). Offline."""

import json
import threading
import time

import httpx
import pytest
from fastapi.testclient import TestClient

from src.contracts import LedgerRecord
from src.llm_ledger import traceparent
from src.llm_ledger.proxy import create_app

RUN = "cc-emr-101"
PATH = "/c/durable/nasiko/7/bootA/v1/chat/completions"
TP1 = "00-" + "a" * 32 + "-" + "b" * 16 + "-01"
TP2 = "00-" + "c" * 32 + "-" + "d" * 16 + "-01"
BODY = {"model": "gpt-4o-mini", "messages": [{"role": "user", "content": f"Reconcile run {RUN}."}]}
OK = {"model": "gpt-4o-mini", "choices": [{"index": 0, "message": {"role": "assistant", "content": "done"}}],
      "usage": {"prompt_tokens": 100, "completion_tokens": 7}}


def write_registry(path, run_id, tp, state=None):
    path.write_text(json.dumps({run_id: {"traceparent": tp, "tracestate": state, "updated_at": "2026-12-11T00:00:00Z"}}))


@pytest.fixture
def env(monkeypatch, tmp_path):
    for k in ("LLM_UPSTREAM_BASE_URL", "LLM_UPSTREAM_API_KEY", "TRACEPARENT_REGISTRY", "LLM_SLOW_CALL"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    monkeypatch.setenv("TRACEPARENT_WAIT_SECONDS", "2")
    return tmp_path


def proxy(tmp_path, handler):
    seen = []

    def record(request):
        seen.append(request)
        return handler(request)

    app = create_app(mode="live", ledger_path=tmp_path / "l.jsonl", http_client=httpx.Client(transport=httpx.MockTransport(record)))
    return TestClient(app), seen


def ledger(tmp_path):
    return [LedgerRecord.model_validate_json(x) for x in (tmp_path / "l.jsonl").read_text().splitlines()]


def test_default_is_unchanged_openai_with_no_trace_headers(env):
    client, seen = proxy(env, lambda r: httpx.Response(200, json=OK))
    assert client.post(PATH, json=BODY).status_code == 200
    assert str(seen[0].url) == "https://api.openai.com/v1/chat/completions"
    assert seen[0].headers["authorization"] == "Bearer sk-test"
    assert "traceparent" not in seen[0].headers


def test_upstream_override_and_registry_headers(env, monkeypatch):
    reg = env / "traceparents.json"
    write_registry(reg, RUN, TP1, "nasiko=1")
    monkeypatch.setenv("LLM_UPSTREAM_BASE_URL", "http://gateway:4000/v1/")
    monkeypatch.setenv("LLM_UPSTREAM_API_KEY", "agent-jwt")
    monkeypatch.setenv("TRACEPARENT_REGISTRY", str(reg))
    client, seen = proxy(env, lambda r: httpx.Response(200, json=OK))
    assert client.post(PATH, json=BODY).status_code == 200
    assert str(seen[0].url) == "http://gateway:4000/v1/chat/completions"
    assert seen[0].headers["authorization"] == "Bearer agent-jwt"
    assert seen[0].headers["traceparent"] == TP1 and seen[0].headers["tracestate"] == "nasiko=1"
    [rec] = ledger(env)
    assert (rec.run_id, rec.prompt_tokens, rec.completion_tokens, rec.mode) == (RUN, 100, 7, "live")


def test_403_holds_the_call_until_a_fresh_traceparent_then_ledgers_once(env, monkeypatch):
    """After a restart the old flow is dead: the gateway refuses, the proxy waits for the re-attach."""
    reg = env / "traceparents.json"
    write_registry(reg, RUN, TP1)
    monkeypatch.setenv("TRACEPARENT_REGISTRY", str(reg))
    monkeypatch.setenv("TRACEPARENT_WAIT_SECONDS", "10")
    client, seen = proxy(env, lambda r: httpx.Response(200 if r.headers["traceparent"] == TP2 else 403, json=OK))
    threading.Timer(0.7, write_registry, (reg, RUN, TP2)).start()
    t0 = time.monotonic()
    assert client.post(PATH, json=BODY).status_code == 200
    assert time.monotonic() - t0 >= 0.6
    assert [r.headers["traceparent"] for r in seen] == [TP1, TP2]
    assert len(ledger(env)) == 1  # the refused call was never served, so never ledgered


def test_no_registry_entry_times_out_with_503_and_no_upstream_call(env, monkeypatch):
    monkeypatch.setenv("TRACEPARENT_REGISTRY", str(env / "missing.json"))
    monkeypatch.setenv("TRACEPARENT_WAIT_SECONDS", "0.3")
    client, seen = proxy(env, lambda r: httpx.Response(200, json=OK))
    r = client.post(PATH, json=BODY)
    assert r.status_code == 503 and RUN in r.json()["error"]["message"]
    assert seen == [] and not (env / "l.jsonl").exists()


def test_registry_reader_ignores_other_runs_and_malformed_entries(tmp_path):
    reg = tmp_path / "r.json"
    assert traceparent.get(reg, RUN) is None
    reg.write_text("{not json")
    assert traceparent.get(reg, RUN) is None
    reg.write_text(json.dumps({"cc-emr-1": {"traceparent": TP1}, RUN: {"traceparent": "garbage"}}))
    assert traceparent.get(reg, RUN) is None
    assert traceparent.get(reg, "cc-emr-1") == {"traceparent": TP1, "tracestate": None}
    assert traceparent.headers({"traceparent": TP1, "tracestate": None}) == {"traceparent": TP1}
