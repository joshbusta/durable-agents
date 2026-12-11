"""T-05: the LLM proxy driven by the `openai` client, the way the runner drives it (native tool calls)."""

import json
import socket
import threading
import time

import httpx
import openai
import pytest
import uvicorn
from fastapi.testclient import TestClient

from src import emr_mock
from src.agent import task_description
from src.graph.conn import connect
from src.graph.repo import RelateDowntimeLog
from src.graph.seed import seed
from src.llm_ledger import mock
from src.llm_ledger.ledger import Ledger
from src.llm_ledger.proxy import create_app
from src.tools.deps import build_deps
from src.tools.fetch_emr_state import fetch_emr_state_impl
from src.tools.load_queue import load_queue_impl
from src.tools.reconcile_entry import reconcile_entry_impl
from src.tools.write_entry import write_entry_impl

RUN = "devin-emr-5"
TOOLS = [
    {"type": "function", "function": {"name": n, "description": n, "parameters": {"type": "object", "properties": {}}}}
    for n in ("load_queue", "fetch_emr_state", "reconcile_entry", "write_entry")
]
EXPECTED_TOOLS = (
    [("load_queue", None), ("fetch_emr_state", None)]
    + [("reconcile_entry", e) for e in ("E-001", "E-002", "E-003", "E-004")]
    + [("write_entry", e) for e in ("E-001", "E-002", "E-003", "E-004")]
)
EXPECTED_OUTCOMES = {"E-001": "WRITTEN", "E-002": "SKIPPED_DONE", "E-003": "FLAGGED_CONFLICT", "E-004": "WRITTEN"}


@pytest.fixture
def ledger_path(tmp_path):
    return tmp_path / "llm_calls.devin.jsonl"


@pytest.fixture
def client(ledger_path, monkeypatch):
    monkeypatch.delenv("MOCK_CALLS_PER_TURN", raising=False)
    with TestClient(create_app(mode="mock", ledger_path=ledger_path)) as c:
        yield c


@pytest.fixture
def llm(client):
    return openai.OpenAI(base_url="http://testserver/v1", api_key="mock-key", http_client=client)


@pytest.fixture
def deps(tmp_path, monkeypatch):
    monkeypatch.setenv("CRASH_AT", "none")
    monkeypatch.setenv("EMR_MODE", "up")
    monkeypatch.setenv("TOOL_RETRY_FIRST_DELAY", "0")
    monkeypatch.delenv("AGENT_ID", raising=False)
    emr_mock.reset_flaky_counters()
    rl = tmp_path / "memory.devin.rl"
    with connect(rl) as conn:
        seed(conn)
    return build_deps(emr_path=str(tmp_path / "emr.devin.json"), log=RelateDowntimeLog(rl))


def _impls(deps):
    return {
        "load_queue": lambda a: load_queue_impl(a["run_id"], deps),
        "fetch_emr_state": lambda a: fetch_emr_state_impl(a["run_id"], deps),
        "reconcile_entry": lambda a: reconcile_entry_impl(a["run_id"], a["entry_id"], deps),
        "write_entry": lambda a: write_entry_impl(a["run_id"], a["entry_id"], deps),
    }


def _start(run_id=RUN):
    return [
        {"role": "system", "content": "You are an EMR downtime reconciliation clerk."},
        {"role": "user", "content": task_description(run_id)},
    ]


def _turn(llm, messages, impls, executed, fail=None):
    """One LLM activity plus its tool activities, appended to `messages` like the runner does."""
    choice = llm.chat.completions.create(model="gpt-4o-mini", messages=messages, tools=TOOLS).choices[0]
    msg = choice.message
    if not msg.tool_calls:
        messages.append({"role": "assistant", "content": msg.content})
        return msg.content
    messages.append(
        {
            "role": "assistant",
            "tool_calls": [
                {
                    "id": tc.id,
                    "type": "function",
                    "function": {"name": tc.function.name, "arguments": tc.function.arguments},
                }
                for tc in msg.tool_calls
            ],
        }
    )
    for tc in msg.tool_calls:
        args = json.loads(tc.function.arguments)
        executed.append((tc.function.name, args.get("entry_id")))
        if fail and fail(tc.function.name):
            content = "Error: EMR unavailable"
        else:
            content = impls[tc.function.name](args)
        messages.append({"role": "tool", "tool_call_id": tc.id, "name": tc.function.name, "content": content})
    return None


def _run(llm, messages, impls, executed, max_turns=40, fail=None):
    for _ in range(max_turns):
        final = _turn(llm, messages, impls, executed, fail)
        if final is not None:
            return final
    raise AssertionError("the mock never gave a final answer")


def test_full_mock_sequence_for_the_fixture_queue(llm, deps, ledger_path):
    executed = []
    final = _run(llm, _start(), _impls(deps), executed)

    assert executed == EXPECTED_TOOLS
    for entry_id, outcome in EXPECTED_OUTCOMES.items():
        assert f"{entry_id}: {outcome}" in final
    assert "Flags for clinician review: 1" in final

    lines = Ledger(ledger_path).read()
    assert len(lines) == len(EXPECTED_TOOLS) + 1  # one call per tool turn + the final summary
    assert [line["seq"] for line in lines] == list(range(1, len(lines) + 1))
    assert {line["mode"] for line in lines} == {"mock"}
    assert {line["model"] for line in lines} == {"gpt-4o-mini"}
    assert {line["segment"] for line in lines} == {"unmarked"}
    assert all(line["prompt_tokens"] > 0 and line["completion_tokens"] > 0 for line in lines)
    prompts = [line["prompt_tokens"] for line in lines]
    assert prompts == sorted(prompts)  # history grows every turn
    assert set(lines[0]) == {"seq", "ts", "mode", "model", "prompt_tokens", "completion_tokens", "segment"}


def test_segments_split_a_durable_resume_from_a_naive_restart(client, llm, deps, ledger_path):
    impls = _impls(deps)
    assert client.post("/ledger/mark", json={"label": "durable:pre-crash"}).json() == {"segment": "durable:pre-crash"}
    messages, executed = _start(), []
    for _ in range(6):
        _turn(llm, messages, impls, executed)
    # crash: finished turns are replayed from history, so only the remaining calls reach the proxy
    client.post("/ledger/mark", json={"label": "durable:post-restart"})
    _run(llm, messages, impls, executed)
    assert executed == EXPECTED_TOOLS

    client.post("/ledger/mark", json={"label": "baseline:run1"})
    naive = []
    _run(llm, _start("devin-emr-6"), impls, naive)  # a naive restart pays for every call again

    counts = {}
    for line in Ledger(ledger_path).read():
        counts[line["segment"]] = counts.get(line["segment"], 0) + 1
    assert counts == {"durable:pre-crash": 6, "durable:post-restart": 5, "baseline:run1": 11}
    assert client.get("/health").json()["segment"] == "baseline:run1"


def test_rerun_of_the_interrupted_turn_returns_the_same_calls(llm, deps):
    messages, executed = _start(), []
    for _ in range(3):
        _turn(llm, messages, _impls(deps), executed)
    a = llm.chat.completions.create(model="gpt-4o-mini", messages=messages, tools=TOOLS).choices[0].message
    b = llm.chat.completions.create(model="gpt-4o-mini", messages=messages, tools=TOOLS).choices[0].message
    assert [(t.id, t.function.name, t.function.arguments) for t in a.tool_calls] == [
        (t.id, t.function.name, t.function.arguments) for t in b.tool_calls
    ]
    assert a.tool_calls[0].function.name == "reconcile_entry"


def test_several_tool_calls_per_turn(llm, deps, ledger_path, monkeypatch):
    monkeypatch.setenv("MOCK_CALLS_PER_TURN", "4")
    executed = []
    final = _run(llm, _start(), _impls(deps), executed)
    assert executed == EXPECTED_TOOLS
    assert "E-004: WRITTEN" in final
    assert len(Ledger(ledger_path).read()) == 5  # load | fetch+3 reconciles | 1 reconcile+3 writes | 1 write | final


def test_tool_errors_are_retried_then_reported(llm, deps):
    executed = []
    final = _run(llm, _start(), _impls(deps), executed, fail=lambda name: name == "write_entry")
    writes = [e for name, e in executed if name == "write_entry"]
    assert writes == [e for e in EXPECTED_OUTCOMES for _ in range(mock.MAX_ATTEMPTS)]
    assert "E-001: ERROR" in final


def test_no_write_without_a_successful_reconcile(llm, deps, ledger_path):
    executed = []
    final = _run(llm, _start(), _impls(deps), executed, fail=lambda name: name == "reconcile_entry")
    assert [name for name, _ in executed].count("write_entry") == 0
    assert all(f"{e}: ERROR" in final for e in EXPECTED_OUTCOMES)
    assert len(Ledger(ledger_path).read()) < 25  # fits the runner's default AGENT_MAX_ITER


def test_partial_ledger_line_does_not_block_later_calls(ledger_path):
    ledger = Ledger(ledger_path)
    ledger.append(mode="mock", model="m", prompt_tokens=1, completion_tokens=1)
    with ledger_path.open("a") as f:
        f.write('{"seq": 2, "ts": "2026-')  # torn write
    line = ledger.append(mode="mock", model="m", prompt_tokens=2, completion_tokens=2)
    assert line["seq"] == 2
    assert [x["prompt_tokens"] for x in ledger.read()] == [1, 2]


def test_proxy_survives_restart_with_seq_and_segment(ledger_path):
    with TestClient(create_app(mode="mock", ledger_path=ledger_path)) as c:
        c.post("/ledger/mark", json={"label": "durable:pre-crash"})
        c.post("/v1/chat/completions", json={"model": "m", "messages": _start()})
    with TestClient(create_app(mode="mock", ledger_path=ledger_path)) as c:
        c.post("/v1/chat/completions", json={"model": "m", "messages": _start()})
    assert [(x["seq"], x["segment"]) for x in Ledger(ledger_path).read()] == [
        (1, "durable:pre-crash"),
        (2, "durable:pre-crash"),
    ]


@pytest.mark.parametrize(
    ("body", "status"),
    [
        ({"model": "m", "messages": [{"role": "user", "content": "no id here"}]}, 400),
        ({"model": "m", "messages": _start(), "stream": True}, 400),
    ],
)
def test_bad_requests_are_rejected_and_not_billed(client, ledger_path, body, status):
    assert client.post("/v1/chat/completions", json=body).status_code == status
    assert Ledger(ledger_path).read() == []


@pytest.mark.parametrize("label", ["", "has space", "x" * 65, None])
def test_mark_rejects_bad_labels(client, label):
    assert client.post("/ledger/mark", json={"label": label}).status_code == 422


def test_live_mode_passes_through_and_records_real_usage(ledger_path, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    seen = []

    def upstream(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if json.loads(request.content)["model"] == "broken":
            return httpx.Response(429, json={"error": {"message": "rate limited"}})
        return httpx.Response(
            200,
            json={
                "id": "chatcmpl-1",
                "object": "chat.completion",
                "created": 1,
                "model": "gpt-4o-mini-2024-07-18",
                "choices": [{"index": 0, "message": {"role": "assistant", "content": "hi"}, "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 123, "completion_tokens": 7, "total_tokens": 130},
            },
        )

    app = create_app(
        mode="live", ledger_path=ledger_path, http_client=httpx.Client(transport=httpx.MockTransport(upstream))
    )
    with TestClient(app) as c:
        ok = c.post("/v1/chat/completions", json={"model": "gpt-4o-mini", "messages": _start(), "tools": TOOLS})
        bad = c.post("/v1/chat/completions", json={"model": "broken", "messages": _start()})
    assert ok.status_code == 200
    assert ok.json()["choices"][0]["message"]["content"] == "hi"
    assert bad.status_code == 429
    assert str(seen[0].url) == "https://api.openai.com/v1/chat/completions"
    assert seen[0].headers["authorization"] == "Bearer sk-test"
    assert json.loads(seen[0].content)["tools"] == TOOLS
    lines = Ledger(ledger_path).read()
    assert [(x["mode"], x["model"], x["prompt_tokens"], x["completion_tokens"]) for x in lines] == [
        ("live", "gpt-4o-mini-2024-07-18", 123, 7)
    ]


def test_live_mode_needs_an_api_key(ledger_path, monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    with pytest.raises(RuntimeError, match="OPENAI_API_KEY"):
        create_app(mode="live", ledger_path=ledger_path)


def test_litellm_reaches_the_proxy_through_openai_base_url(ledger_path, monkeypatch):
    """The runner's exact path: litellm.completion(model, messages, tools) with only OPENAI_BASE_URL set."""
    monkeypatch.setenv("LITELLM_LOCAL_MODEL_COST_MAP", "True")
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    server = uvicorn.Server(
        uvicorn.Config(create_app(mode="mock", ledger_path=ledger_path), host="127.0.0.1", port=port, log_level="error")
    )
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    try:
        for _ in range(100):
            if server.started:
                break
            time.sleep(0.05)
        monkeypatch.setenv("OPENAI_BASE_URL", f"http://127.0.0.1:{port}/v1")
        monkeypatch.setenv("OPENAI_API_KEY", "mock-key")
        import litellm

        response = litellm.completion(model="gpt-4o-mini", messages=_start(), tools=TOOLS)
    finally:
        server.should_exit = True
        thread.join(timeout=5)
    call = response.choices[0].message.tool_calls[0]
    assert call.function.name == "load_queue"
    assert json.loads(call.function.arguments) == {"run_id": RUN}
    assert len(Ledger(ledger_path).read()) == 1
