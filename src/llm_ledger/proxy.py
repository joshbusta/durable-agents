"""OpenAI-compatible proxy on $LLM_PROXY_PORT: scripted mock or live passthrough, plus the ledger.

The runner reaches it through OPENAI_BASE_URL (ARCHITECTURE §3) and discards `usage`, so the ledger
written here is the only per-call token record. Only calls that actually execute reach the proxy;
calls replayed from workflow history never do.

Callers must use the attributed path `/c/<segment>/<agent_id>/<pid>/<boot_id>/v1/chat/completions`
(`src.llm_ledger.caller.caller_base_url`, set by `src.agent.configure_llm_routing`). The plain
`/v1/chat/completions` returns 400, so no ledger line is ever unattributed (LedgerRecord contract).

Chaos knob for the L4 crash test: `LLM_SLOW_CALL=<n>` holds the n-th call of a run for
`LLM_SLOW_SECONDS` (default 15), once per proxy process. The hold starts AFTER the call is answered
upstream and ledgered, so a call that the worker never sees because it was killed is still on the
ledger: it was billed.
"""

from __future__ import annotations

import os
import re
import threading
import time
from datetime import UTC, datetime
from typing import Annotated

import httpx
from fastapi import Body, FastAPI, HTTPException
from fastapi.responses import JSONResponse

from src.contracts import LEDGER_SEGMENTS, LedgerRecord, find_run_id, prompt_hash
from src.llm_ledger import mock
from src.llm_ledger.caller import NAME_RE
from src.llm_ledger.ledger import Ledger, usd

OPENAI_URL = "https://api.openai.com/v1/chat/completions"
_LABEL_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9:._-]{0,63}")
CALLER_HINT = "call /c/<segment>/<agent_id>/<pid>/<boot_id>/v1/chat/completions (see src/llm_ledger/caller.py)"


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
    slow_call = int(os.environ.get("LLM_SLOW_CALL", "0") or 0)
    slow_seconds = float(os.environ.get("LLM_SLOW_SECONDS", "15"))
    slow_state = {"used": False}
    slow_lock = threading.Lock()
    app = FastAPI(title="LLM proxy + ledger")

    @app.get("/health")
    def health() -> dict:
        return {"mode": mode, "ledger": str(ledger.path), "calls": len(ledger.read()),
                "slow_call": slow_call or None, "slow_call_used": slow_state["used"]}

    @app.post("/ledger/mark")
    def mark(body: Annotated[dict, Body()]) -> dict:
        """Deprecated (T-05b): segments are now `segment` + `boot_id` on each line. Kept so older
        callers (the T-10 baseline) don't break; the label is validated and ignored."""
        label = body.get("label")
        if not isinstance(label, str) or not _LABEL_RE.fullmatch(label):
            raise HTTPException(422, f"invalid segment label {label!r}")
        return {"segment": label, "ignored": True}

    def _record(caller: dict, body: dict, model: str, rec_mode: str, usage: dict) -> LedgerRecord:
        messages = body.get("messages") or []
        pt, ct = int(usage.get("prompt_tokens") or 0), int(usage.get("completion_tokens") or 0)
        record = LedgerRecord(
            ts=datetime.now(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z"),
            run_id=find_run_id(messages),
            agent_id=caller["agent_id"], pid=caller["pid"], boot_id=caller["boot_id"], segment=caller["segment"],
            mode=rec_mode, model=model, prompt_hash=prompt_hash(messages, body.get("tools")),
            prompt_tokens=pt, completion_tokens=ct, usd=usd(pt, ct) if rec_mode == "live" else 0.0,
        )
        return ledger.append(record)

    def _maybe_hold(record: LedgerRecord) -> None:
        if not slow_call or record.run_id is None:
            return
        with slow_lock:
            if slow_state["used"]:
                return
            nth = sum(1 for r in ledger.records() if r.run_id == record.run_id)
            if nth != slow_call:
                return
            slow_state["used"] = True
        print(f">>> SLOW LLM CALL #{nth} run={record.run_id} boot={record.boot_id} hash={record.prompt_hash[:12]}: "
              f"ledgered, holding the answer {slow_seconds:g}s. KILL THE WORKER NOW.", flush=True)
        time.sleep(slow_seconds)

    def _mock(caller: dict, body: dict) -> dict:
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
        record = _record(caller, body, body.get("model", "mock"), "mock", usage)
        _maybe_hold(record)
        return {
            "id": f"chatcmpl-mock-{record.prompt_hash[:12]}",
            "object": "chat.completion",
            "created": int(time.time()),
            "model": body.get("model", "mock"),
            "choices": [
                {"index": 0, "message": message, "finish_reason": "tool_calls" if message.get("tool_calls") else "stop"}
            ],
            "usage": usage,
        }

    def _live(caller: dict, body: dict) -> JSONResponse | dict:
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
        record = _record(caller, body, data.get("model", body.get("model", "?")), "live", data.get("usage") or {})
        print(f">>> LLM live run={record.run_id} boot={record.boot_id} hash={record.prompt_hash[:12]} "
              f"tokens={record.prompt_tokens}+{record.completion_tokens} usd={record.usd:.6f}", flush=True)
        _maybe_hold(record)
        return data

    @app.post("/c/{segment}/{agent_id}/{pid}/{boot_id}/v1/chat/completions")
    def chat_completions(segment: str, agent_id: str, pid: int, boot_id: str, body: Annotated[dict, Body()]):
        if segment not in LEDGER_SEGMENTS:
            raise HTTPException(400, f"segment must be one of {LEDGER_SEGMENTS}")
        if not NAME_RE.fullmatch(agent_id) or not NAME_RE.fullmatch(boot_id) or pid < 0:
            raise HTTPException(400, f"bad caller path; {CALLER_HINT}")
        if body.get("stream"):
            raise HTTPException(400, "streaming is not supported by the proxy")
        caller = {"segment": segment, "agent_id": agent_id, "pid": pid, "boot_id": boot_id}
        return _mock(caller, body) if mode == "mock" else _live(caller, body)

    @app.post("/v1/chat/completions")
    @app.post("/chat/completions")
    def unattributed(body: Annotated[dict, Body()]):
        raise HTTPException(400, f"unattributed call refused: {CALLER_HINT}")

    return app
