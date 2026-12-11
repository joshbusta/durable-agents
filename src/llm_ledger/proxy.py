"""OpenAI-compatible proxy on $LLM_PROXY_PORT: scripted mock or live passthrough, plus the ledger.

The runner reaches it through OPENAI_BASE_URL (ARCHITECTURE §3) and discards `usage`, so the ledger
written here is the only per-call token record. Only calls that actually execute reach the proxy;
calls replayed from workflow history never do.
"""

from __future__ import annotations

import os
import time
from typing import Annotated

import httpx
from fastapi import Body, FastAPI, HTTPException
from fastapi.responses import JSONResponse

from src.llm_ledger import mock
from src.llm_ledger.ledger import Ledger

OPENAI_URL = "https://api.openai.com/v1/chat/completions"


def create_app(
    mode: str | None = None,
    ledger_path: str | os.PathLike[str] | None = None,
    http_client: httpx.Client | None = None,
) -> FastAPI:
    mode = mode or os.environ.get("LLM_MODE", "mock")
    if mode not in ("mock", "live"):
        raise ValueError(f"LLM_MODE must be mock or live, not {mode!r}")
    if mode == "live" and not os.environ.get("OPENAI_API_KEY") and http_client is None:
        raise RuntimeError("LLM_MODE=live needs OPENAI_API_KEY")
    ledger = Ledger(ledger_path)
    app = FastAPI(title="LLM proxy + ledger")

    @app.get("/health")
    def health() -> dict:
        return {"mode": mode, "ledger": str(ledger.path), "segment": ledger.segment(), "calls": len(ledger.read())}

    @app.post("/ledger/mark")
    def mark(body: Annotated[dict, Body()]) -> dict:
        try:
            return {"segment": ledger.mark(body.get("label"))}
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc

    def _mock(body: dict) -> dict:
        messages = body.get("messages") or []
        try:
            message = mock.next_turn(messages, int(os.environ.get("MOCK_CALLS_PER_TURN", "1")))
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        usage = {
            "prompt_tokens": mock.estimate_tokens({"messages": messages, "tools": body.get("tools")}),
            "completion_tokens": mock.estimate_tokens(message),
        }
        usage["total_tokens"] = usage["prompt_tokens"] + usage["completion_tokens"]
        line = ledger.append(mode="mock", model=body.get("model", "mock"), **_tokens(usage))
        return {
            "id": f"chatcmpl-mock-{line['seq']}",
            "object": "chat.completion",
            "created": int(time.time()),
            "model": body.get("model", "mock"),
            "choices": [
                {"index": 0, "message": message, "finish_reason": "tool_calls" if message.get("tool_calls") else "stop"}
            ],
            "usage": usage,
        }

    def _live(body: dict) -> JSONResponse | dict:
        client = http_client or httpx.Client(timeout=120)
        try:
            upstream = client.post(
                OPENAI_URL, json=body, headers={"Authorization": f"Bearer {os.environ.get('OPENAI_API_KEY', '')}"}
            )
        finally:
            if http_client is None:
                client.close()
        if upstream.status_code != 200:
            return JSONResponse(upstream.json(), status_code=upstream.status_code)
        data = upstream.json()
        ledger.append(mode="live", model=data.get("model", body.get("model", "?")), **_tokens(data.get("usage") or {}))
        return data

    @app.post("/v1/chat/completions")
    @app.post("/chat/completions")
    def chat_completions(body: Annotated[dict, Body()]):
        if body.get("stream"):
            raise HTTPException(400, "streaming is not supported by the proxy")
        return _mock(body) if mode == "mock" else _live(body)

    return app


def _tokens(usage: dict) -> dict:
    return {
        "prompt_tokens": int(usage.get("prompt_tokens") or 0),
        "completion_tokens": int(usage.get("completion_tokens") or 0),
    }
