"""T-26: Plan B publisher, offline (httpx.MockTransport, synthetic ledger)."""

import hashlib
import importlib.util
import json
from pathlib import Path

import httpx
import pytest

from src import nasiko_publish as np_
from src.contracts import LedgerRecord

_spec = importlib.util.spec_from_file_location(
    "publish_nasiko", Path(__file__).parents[1] / "scripts" / "publish_nasiko.py"
)
publish_nasiko = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(publish_nasiko)

RUN = "cc-emr-7"
FID = "durable-agents-cc-emr-7"
TOKEN = "test-token-never-printed"


def _h(name: str) -> str:
    return hashlib.sha256(name.encode()).hexdigest()


def _rec(minute: int, boot: str, h: str, p: int, c: int, usd: float, **kw) -> LedgerRecord:
    base = {
        "ts": f"2026-12-11T14:{minute:02d}:00.000Z",
        "run_id": RUN,
        "agent_id": "cc",
        "pid": 1,
        "boot_id": boot,
        "segment": "durable",
        "mode": "live",
        "model": "gpt-4o-mini",
        "prompt_hash": _h(h),
        "prompt_tokens": p,
        "completion_tokens": c,
        "usd": usd,
    }
    return LedgerRecord(**(base | kw))


# The live cc-emr-7 shape: boot A 3 calls, boot B 3 calls, one hash (h3, the interrupted call) in both.
CC_EMR_7 = [
    _rec(1, "boot-a", "h1", 400, 30, 0.000078),
    _rec(2, "boot-a", "h2", 530, 30, 0.0000975),
    _rec(3, "boot-a", "h3", 660, 30, 0.000117),
    _rec(4, "boot-b", "h3", 660, 30, 0.000117),
    _rec(5, "boot-b", "h4", 790, 30, 0.0001365),
    _rec(6, "boot-b", "h5", 920, 120, 0.000192),
]
NOISE = [
    _rec(7, "a1__r1", "h1", 400, 30, 0.000078, segment="naive"),
    _rec(8, "other", "h9", 1, 1, 0.0, run_id="cc-emr-6"),
]


def _ledger(tmp_path, records) -> str:
    p = tmp_path / "ledger.jsonl"
    p.write_text("".join(r.model_dump_json() + "\n" for r in records))
    return str(p)


class FakeNasiko:
    def __init__(self, existing: dict | None = None, create_status: int = 201):
        self.existing, self.create_status, self.seen = existing, create_status, []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content) if request.content else None
        self.seen.append((request.method, request.url.path, body, request.headers.get("authorization")))
        if request.method == "GET":
            return httpx.Response(200, json=self.existing) if self.existing else httpx.Response(404)
        if request.url.path == "/api/flows":
            return httpx.Response(self.create_status, json={"flow_id": FID})
        return httpx.Response(201 if request.url.path.endswith("/steps") else 200, json={})


def _publish(fake, records=CC_EMR_7, run_id=RUN):
    with np_.make_client("https://nasiko.test/", TOKEN, httpx.MockTransport(fake)) as client:
        return np_.publish(client, np_.plan(records, run_id), say=lambda _: None)


def test_cc_emr_7_publishes_one_flow_with_steps_in_ts_order():
    fake = FakeNasiko()
    assert _publish(fake, list(reversed(CC_EMR_7)) + NOISE) == "published"
    paths = [(m, p) for m, p, _, _ in fake.seen]
    assert paths == [
        ("GET", f"/api/flows/{FID}"),
        ("POST", "/api/flows"),
        *[("POST", f"/api/flows/{FID}/steps")] * 6,
        ("POST", f"/api/flows/{FID}/complete"),
    ]
    assert fake.seen[1][2] == {"flow_id": FID, "title": f"EMR downtime reconciliation {RUN}", "session_id": RUN}
    steps = [b for _, p, b, _ in fake.seen if p.endswith("/steps")]
    assert [s["depth"] for s in steps] == [0, 0, 0, 1, 1, 1]
    assert {s["agent_name"] for s in steps} == {"llm:gpt-4o-mini"}
    assert steps[0]["input_summary"] == f"done · boot 0 · hash {_h('h1')[:12]} · 400/30 tok · $0.000078"
    assert steps[3]["input_summary"] == f"done · boot 1 · hash {_h('h3')[:12]} · 660/30 tok · $0.000117 · RE-RUN"
    assert all(s["input_summary"].startswith("done · boot ") for s in steps)
    assert [s["input_summary"].endswith("RE-RUN") for s in steps] == [False, False, False, True, False, False]
    assert fake.seen[-1][2] == {
        "status": "completed",
        "total_tokens_used": 4230,
        "total_cost_usd": 0.000738,
        "total_invocations": 6,
    }
    assert {a for *_, a in fake.seen} == {f"Bearer {TOKEN}"}


def test_flow_id_is_deterministic_and_validated():
    assert np_.flow_id(RUN) == np_.flow_id(RUN) == FID
    assert np_.plan(CC_EMR_7, RUN) == np_.plan(list(reversed(CC_EMR_7)), RUN)
    with pytest.raises(ValueError):
        np_.flow_id("cc-emr-7; drop")


def test_republish_of_a_finished_flow_sends_nothing():
    fake = FakeNasiko(existing={"flow": {"flow_id": FID, "status": "completed"}, "steps": [{}] * 6})
    assert _publish(fake) == "skipped"
    assert [m for m, *_ in fake.seen] == ["GET"]


def test_409_on_create_is_skipped():
    fake = FakeNasiko(create_status=409)
    assert _publish(fake) == "skipped"
    assert [p for _, p, *_ in fake.seen] == [f"/api/flows/{FID}", "/api/flows"]


def test_partial_publish_is_resumed_with_the_missing_steps_only():
    fake = FakeNasiko(existing={"flow": {"flow_id": FID, "status": "running"}, "steps": [{}] * 2})
    assert _publish(fake) == "resumed"
    steps = [b for _, p, b, _ in fake.seen if p.endswith("/steps")]
    assert [s["input_summary"].split(" · ")[2] for s in steps] == [
        f"hash {_h(h)[:12]}" for h in ("h3", "h3", "h4", "h5")
    ]
    assert fake.seen[-1][1].endswith("/complete")


def test_no_records_for_the_run_is_an_error(tmp_path, capsys):
    ledger = _ledger(tmp_path, NOISE)
    assert publish_nasiko.main(["--run-id", RUN, "--ledger", ledger, "--dry-run"]) == 1
    assert "no durable ledger records for cc-emr-7" in capsys.readouterr().err


def test_dry_run_prints_the_requests_and_sends_nothing(tmp_path, capsys, monkeypatch):
    monkeypatch.setenv("NASIKO_URL", "https://nasiko.test")
    monkeypatch.setenv("NASIKO_TOKEN", TOKEN)

    def refuse(request):
        raise AssertionError("dry run sent a request")

    ledger = _ledger(tmp_path, CC_EMR_7)
    assert publish_nasiko.main(["--run-id", RUN, "--ledger", ledger, "--dry-run"], httpx.MockTransport(refuse)) == 0
    out = capsys.readouterr().out
    assert f"GET https://nasiko.test/api/flows/{FID}" in out
    assert out.count(f"POST https://nasiko.test/api/flows/{FID}/steps ") == 6
    assert "RE-RUN" in out and "Bearer $NASIKO_TOKEN" in out and TOKEN not in out


def test_missing_token_exits_with_a_clear_message(tmp_path, capsys, monkeypatch):
    monkeypatch.setenv("NASIKO_URL", "https://nasiko.test")
    monkeypatch.delenv("NASIKO_TOKEN", raising=False)
    assert publish_nasiko.main(["--run-id", RUN, "--ledger", _ledger(tmp_path, CC_EMR_7)]) == 2
    assert "NASIKO_TOKEN not set" in capsys.readouterr().err


def test_token_is_never_printed(tmp_path, capsys, monkeypatch):
    monkeypatch.setenv("NASIKO_URL", "https://nasiko.test")
    monkeypatch.setenv("NASIKO_TOKEN", TOKEN)
    ledger = _ledger(tmp_path, CC_EMR_7)
    assert publish_nasiko.main(["--run-id", RUN, "--ledger", ledger], httpx.MockTransport(FakeNasiko())) == 0

    def forbidden(request):
        return httpx.Response(403, text="trace belongs to another user")

    assert publish_nasiko.main(["--run-id", RUN, "--ledger", ledger], httpx.MockTransport(forbidden)) == 1
    out = capsys.readouterr()
    assert "403" in out.err and TOKEN not in out.out + out.err
