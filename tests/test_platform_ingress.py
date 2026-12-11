"""T-09: the Nasiko platform ingress in front of the loopback A2A adapter. Offline."""

import httpx
from fastapi.testclient import TestClient

from nasiko import platform_ingress

TP = "00-" + "a" * 32 + "-" + "b" * 16 + "-01"
RPC = {"jsonrpc": "2.0", "id": "1", "method": "message/send", "params": {}}


def app_with(seen):
    def handler(request: httpx.Request):
        seen.append(request)
        return httpx.Response(200, json={"ok": True, "path": request.url.path})

    return TestClient(platform_ingress.create_app("http://adapter", transport=httpx.MockTransport(handler)))


def test_post_without_nasiko_user_header_is_refused_and_not_forwarded():
    seen = []
    r = app_with(seen).post("/", json=RPC, headers={"traceparent": TP})
    assert r.status_code == 401 and seen == []


def test_post_from_nasiko_proxy_is_forwarded_with_trace_headers_only():
    seen = []
    r = app_with(seen).post("/", json=RPC, headers={"traceparent": TP, "x-user-id": "u1", "authorization": "Bearer x",
                                                     "cookie": "s=1"})
    assert r.status_code == 200
    h = seen[0].headers
    assert h["traceparent"] == TP and h["x-user-id"] == "u1"
    assert "authorization" not in h and "cookie" not in h


def test_card_is_public():
    seen = []
    r = app_with(seen).get("/.well-known/agent-card.json")
    assert r.status_code == 200 and seen[0].url.path == "/.well-known/agent-card.json"


def test_refuses_to_start_without_platform_mode(monkeypatch):
    monkeypatch.delenv("A2A_AUTH", raising=False)
    assert platform_ingress.main() == 2
