"""T-05/T-05b: the LLM proxy driven by the `openai` client, the way the runner drives it (native tool calls).

Ledger lines are `LedgerRecord`s (src/contracts.py); callers use the attributed path from caller.py."""

import json
import os
import socket
import threading
import time

import httpx
import openai
import pytest
import uvicorn
from fastapi.testclient import TestClient

from src import emr_mock
from src.agent import configure_llm_routing, task_description
from src.contracts import LedgerRecord, prompt_hash
from src.graph.conn import connect
from src.graph.repo import RelateDowntimeLog
from src.graph.seed import seed
from src.llm_ledger import mock
from src.llm_ledger.caller import caller_base_url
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


@pytest.fixture(autouse=True)
def _clean_proxy_env(monkeypatch):
    # Another test's script main() may have loaded the developer's ./.env into os.environ.
    for name in ("LLM_SLOW_CALL", "LLM_SLOW_SECONDS", "PRICE_IN_PER_MTOK", "PRICE_OUT_PER_MTOK", "LLM_BASE_URL"):
        monkeypatch.delenv(name, raising=False)


@pytest.fixture
def ledger_path(tmp_path):
    return tmp_path / "llm_calls.devin.jsonl"


@pytest.fixture
def client(ledger_path, monkeypatch):
    monkeypatch.delenv("MOCK_CALLS_PER_TURN", raising=False)
    with TestClient(create_app(mode="mock", ledger_path=ledger_path)) as c:
        yield c


def _llm(client, segment="durable", boot="bootA", pid=4242):
    base = caller_base_url("http://testserver/v1", segment, agent_id="devin", pid=pid, boot=boot)
    return openai.OpenAI(base_url=base, api_key="mock-key", http_client=client)


CALLER = "/c/durable/devin/4242/bootA/v1/chat/completions"


@pytest.fixture
def llm(client):
    return _llm(client)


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
    assert set(lines[0]) == set(LedgerRecord.model_fields)
    records = [LedgerRecord.model_validate(x) for x in lines]
    assert {(r.mode, r.model, r.segment, r.agent_id, r.pid, r.boot_id, r.run_id) for r in records} == {
        ("mock", "gpt-4o-mini", "durable", "devin", 4242, "bootA", RUN)}
    assert all(r.prompt_tokens > 0 and r.completion_tokens > 0 and r.usd == 0.0 for r in records)
    prompts = [r.prompt_tokens for r in records]
    assert prompts == sorted(prompts)  # history grows every turn
    assert len({r.prompt_hash for r in records}) == len(records)  # every turn is a new prompt


def test_boot_ids_split_a_durable_resume_and_expose_the_one_rerun(client, llm, deps, ledger_path):
    impls = _impls(deps)
    messages, executed = _start(), []
    for _ in range(6):
        _turn(llm, messages, impls, executed)
    # The 7th LLM call executes (billed, ledgered) but the worker dies before it sees the answer.
    llm.chat.completions.create(model="gpt-4o-mini", messages=messages, tools=TOOLS)
    # Restart: a new boot. The 6 finished turns are replayed from history and never reach the proxy;
    # the interrupted call re-runs with the SAME input (from history), then the run continues.
    _run(_llm(client, boot="bootB", pid=5151), messages, impls, executed)
    assert executed == EXPECTED_TOOLS

    naive = []  # a naive full restart pays for every call again
    _run(_llm(client, segment="naive", boot="bootN"), _start("devin-emr-6"), impls, naive)

    records = Ledger(ledger_path).records()
    durable = [r for r in records if r.segment == "durable"]
    by_boot = {b: [r.prompt_hash for r in durable if r.boot_id == b] for b in ("bootA", "bootB")}
    rerun = set(by_boot["bootA"]) & set(by_boot["bootB"])
    replayed = [h for h in by_boot["bootA"] if h not in by_boot["bootB"]]
    assert (len(by_boot["bootA"]), len(by_boot["bootB"]), len(rerun), len(replayed)) == (7, 5, 1, 6)
    assert {r.pid for r in durable if r.boot_id == "bootB"} == {5151}
    assert [(r.segment, r.run_id) for r in records if r.boot_id == "bootN"] == [("naive", "devin-emr-6")] * 11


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


def _rec(tokens):
    return LedgerRecord(ts="2026-12-11T14:00:00.000Z", run_id=RUN, agent_id="devin", pid=1, boot_id="b",
                        segment="durable", mode="mock", model="m", prompt_hash=prompt_hash([{"n": tokens}]),
                        prompt_tokens=tokens, completion_tokens=tokens, usd=0.0)


def test_partial_ledger_line_does_not_block_later_calls(ledger_path):
    ledger = Ledger(ledger_path)
    ledger.append(_rec(1))
    with ledger_path.open("a") as f:
        f.write('{"ts": "2026-')  # torn write
    ledger.append(_rec(2))
    assert [x.prompt_tokens for x in ledger.records()] == [1, 2]


def test_ledger_survives_a_proxy_restart(ledger_path):
    with TestClient(create_app(mode="mock", ledger_path=ledger_path)) as c:
        c.post(CALLER, json={"model": "m", "messages": _start()})
    with TestClient(create_app(mode="mock", ledger_path=ledger_path)) as c:
        c.post(CALLER.replace("bootA", "bootB"), json={"model": "m", "messages": _start()})
    records = Ledger(ledger_path).records()
    assert [r.boot_id for r in records] == ["bootA", "bootB"]
    assert records[0].prompt_hash == records[1].prompt_hash  # same input, same hash, across boots


@pytest.mark.parametrize(
    ("path", "body", "status"),
    [
        (CALLER, {"model": "m", "messages": [{"role": "user", "content": "no id here"}]}, 400),
        (CALLER, {"model": "m", "messages": _start(), "stream": True}, 400),
        ("/v1/chat/completions", {"model": "m", "messages": _start()}, 400),  # unattributed
        ("/chat/completions", {"model": "m", "messages": _start()}, 400),
        (CALLER.replace("/durable/", "/baseline/"), {"model": "m", "messages": _start()}, 400),
        (CALLER.replace("/bootA/", "/bad.boot/"), {"model": "m", "messages": _start()}, 400),
        (CALLER.replace("/4242/", "/abc/"), {"model": "m", "messages": _start()}, 422),
    ],
)
def test_bad_requests_are_rejected_and_not_billed(client, ledger_path, path, body, status):
    assert client.post(path, json=body).status_code == status
    assert Ledger(ledger_path).read() == []


def test_mark_is_a_validated_no_op(client, ledger_path):
    assert client.post("/ledger/mark", json={"label": "baseline:run1"}).json() == {
        "segment": "baseline:run1", "ignored": True}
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
        ok = c.post(CALLER, json={"model": "gpt-4o-mini", "messages": _start(), "tools": TOOLS})
        bad = c.post(CALLER, json={"model": "broken", "messages": _start()})
    assert ok.status_code == 200
    assert ok.json()["choices"][0]["message"]["content"] == "hi"
    assert bad.status_code == 429
    assert str(seen[0].url) == "https://api.openai.com/v1/chat/completions"
    assert seen[0].headers["authorization"] == "Bearer sk-test"
    assert json.loads(seen[0].content)["tools"] == TOOLS
    records = Ledger(ledger_path).records()
    assert [(r.mode, r.model, r.prompt_tokens, r.completion_tokens, r.run_id) for r in records] == [
        ("live", "gpt-4o-mini-2024-07-18", 123, 7, RUN)
    ]
    assert records[0].prompt_hash == prompt_hash(_start(), TOOLS)
    assert records[0].usd == pytest.approx((123 * 0.15 + 7 * 0.60) / 1e6)  # gpt-4o-mini list price defaults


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
        monkeypatch.setenv("LLM_BASE_URL", f"http://127.0.0.1:{port}/v1")
        monkeypatch.setenv("AGENT_ID", "devin")
        monkeypatch.delenv("OPENAI_BASE_URL", raising=False)
        monkeypatch.setenv("OPENAI_API_KEY", "mock-key")
        configure_llm_routing()  # exactly what src/app.py does at import
        import litellm

        response = litellm.completion(model="gpt-4o-mini", messages=_start(), tools=TOOLS)
    finally:
        server.should_exit = True
        thread.join(timeout=5)
    call = response.choices[0].message.tool_calls[0]
    assert call.function.name == "load_queue"
    assert json.loads(call.function.arguments) == {"run_id": RUN}
    [record] = Ledger(ledger_path).records()
    assert (record.segment, record.agent_id, record.run_id) == ("durable", "devin", RUN)
    assert record.pid == os.getpid()


def test_slow_call_holds_the_nth_call_of_a_run_once_per_proxy(ledger_path, monkeypatch):
    monkeypatch.setenv("LLM_SLOW_CALL", "2")
    monkeypatch.setenv("LLM_SLOW_SECONDS", "0.3")

    def timed(c, path):
        t = time.monotonic()
        assert c.post(path, json={"model": "m", "messages": _start()}).status_code == 200
        return time.monotonic() - t

    with TestClient(create_app(mode="mock", ledger_path=ledger_path)) as c:
        fast, slow = timed(c, CALLER), timed(c, CALLER)
        again = timed(c, CALLER.replace("bootA", "bootB"))  # the re-run after the restart is not held
        assert c.get("/health").json()["slow_call_used"] is True
    assert slow >= 0.3 > max(fast, again)
    assert len(Ledger(ledger_path).records()) == 3  # the held call was ledgered before the hold


def test_caller_base_url_and_boot_id(monkeypatch):
    from src.llm_ledger import caller

    monkeypatch.setenv("AGENT_ID", "cc")
    url = caller.caller_base_url("http://localhost:8011/v1/", "durable")
    assert url == f"http://localhost:8011/c/durable/cc/{os.getpid()}/{caller.boot_id()}/v1"
    assert caller.caller_base_url("http://localhost:8011", "naive", pid=7, boot="b").endswith("/c/naive/cc/7/b/v1")
    with pytest.raises(ValueError):
        caller.caller_base_url("http://x", "baseline")


def test_mock_plans_a_nasiko_run():
    """T-25: the scripted mock LLM must recognise nasiko-emr-<n> (the Nasiko container's run IDs)."""
    from src.llm_ledger.mock import find_run_id as mock_run_id

    assert mock_run_id([{"role": "user", "content": task_description("nasiko-emr-2")}]) == "nasiko-emr-2"
    turn = mock.next_turn([{"role": "user", "content": task_description("nasiko-emr-2")}], 1)
    assert turn["tool_calls"][0]["function"]["name"] == "load_queue"
    assert "nasiko-emr-2" in turn["tool_calls"][0]["function"]["arguments"]
