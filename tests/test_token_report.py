"""T-10b: token report on LedgerRecord lines (summarize + CLI) and the naive baseline, offline."""

import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from src import emr_mock
from src.contracts import LedgerRecord
from src.graph.conn import connect, rows
from src.graph.seed import seed
from src.token_report import CLAIM, headline, side, summarize
from src.tools.deps import build_deps, set_deps

ROOT = Path(__file__).resolve().parents[1]
SAMPLE = ROOT / "tests/fixtures/ledger_sample.jsonl"
RUN = "devin-emr-31"
STEPS = (
    [("load_queue", None), ("fetch_emr_state", None)]
    + [("reconcile_entry", e) for e in ("E-001", "E-002", "E-003", "E-004")]
    + [("write_entry", e) for e in ("E-001", "E-002", "E-003", "E-004")]
)


def _load_script(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(autouse=True)
def prices(monkeypatch, tmp_path):
    monkeypatch.setenv("PRICE_IN_PER_MTOK", "0.15")
    monkeypatch.setenv("PRICE_OUT_PER_MTOK", "0.60")
    monkeypatch.chdir(tmp_path)  # the scripts' main() loads ./.env; never leak the developer's into os.environ


# Sample (synthetic, LedgerRecord lines) for SAMPLE_RUN: durable boot-a makes calls 1-10 and dies inside
# call 10; boot-b re-runs call 10 and makes the final call 11. Naive boot-c makes calls 1-10 and dies;
# boot-d restarts from zero (1-11). Plus one line for another run and one with no run_id.
SAMPLE_RUN = "cc-emr-7"


def test_summarize_sample_ledger():
    s = summarize(SAMPLE, SAMPLE_RUN)
    assert s["claim"] == CLAIM == "no completed step is re-billed; only the interrupted step re-runs"
    d, n = s["durable"], s["naive"]
    assert {k: d[k] for k in ("calls", "replayed", "rerun", "boots")} == {
        "calls": 12,
        "replayed": 9,
        "rerun": 1,
        "boots": 2,
    }
    assert {k: n[k] for k in ("calls", "replayed", "rerun", "boots")} == {
        "calls": 21,
        "replayed": 0,
        "rerun": 10,
        "boots": 2,
    }
    assert (d["prompt_tokens"], d["completion_tokens"], d["tokens"]) == (13120, 450, 13570)
    assert (n["prompt_tokens"], n["completion_tokens"], n["tokens"]) == (21400, 720, 22120)
    assert d["usd"] == round((13120 * 0.15 + 450 * 0.60) / 1e6, 6)
    assert s["saved"] == {"calls": 9, "tokens": 8550, "usd": round(n["usd"] - d["usd"], 6), "pct": 38.7}
    for t in (d, n):
        assert set(t) >= {"calls", "prompt_tokens", "completion_tokens", "usd", "replayed", "rerun"}


def test_default_run_is_the_newest_durable_run():
    assert summarize(SAMPLE)["run_id"] == SAMPLE_RUN
    other = summarize(SAMPLE, "cc-emr-6")
    assert (other["durable"]["calls"], other["naive"]["calls"], other["saved"]) == (1, 0, None)
    assert summarize(SAMPLE, "devin-emr-404")["durable"]["calls"] == 0


def _rec(boot, h, ts, segment="durable", run="devin-emr-5"):
    return LedgerRecord(
        ts=f"2026-12-11T15:00:{ts:02d}.000Z",
        run_id=run,
        agent_id="devin",
        pid=1,
        boot_id=boot,
        segment=segment,
        mode="mock",
        model="mock",
        prompt_hash=h * 64,
        prompt_tokens=100,
        completion_tokens=10,
        usd=0.0,
    )


def test_rerun_and_replayed_rules():
    # One boot: nothing is a re-run or replayed, even if a hash repeats inside it (a retry).
    assert {k: side([_rec("A", "a", 1), _rec("A", "a", 2)])[k] for k in ("rerun", "replayed")} == {
        "rerun": 0,
        "replayed": 0,
    }
    # Crash between LLM calls: the next boot only makes new calls.
    t = side([_rec("A", "a", 1), _rec("A", "b", 2), _rec("B", "c", 3)])
    assert (t["rerun"], t["replayed"], t["boots"]) == (0, 2, 2)
    # Two restarts: a hash seen under A, then B, then C is billed 3 times (2 re-runs). Order is by ts.
    t = side([_rec("C", "a", 5), _rec("A", "a", 1), _rec("B", "a", 3), _rec("A", "b", 2)])
    assert (t["calls"], t["rerun"], t["replayed"], t["boots"]) == (4, 2, 1, 3)


def test_torn_and_foreign_lines_are_skipped(tmp_path):
    ledger = tmp_path / "ledger.jsonl"
    ledger.write_text('{"seq": 1, "segment": "durable:pre-crash"}\n\n' + SAMPLE.read_text() + '{"ts": "2026-12')
    assert summarize(ledger, SAMPLE_RUN) == summarize(SAMPLE, SAMPLE_RUN)


def test_missing_ledger_is_all_zero(tmp_path):
    s = summarize(tmp_path / "nope.jsonl")
    assert s["run_id"] is None and s["durable"]["calls"] == s["naive"]["calls"] == 0 and s["saved"] is None
    assert "Saved: n/a" in headline(s)


def test_headline():
    assert headline(summarize(SAMPLE, SAMPLE_RUN)) == (
        "Durable resume: 12 calls / 13,570 tokens / $0.0022. Naive restart: 21 calls / 22,120 tokens / $0.0036. "
        "Saved: 8,550 tokens ($0.0014, 38.7%)."
    )


def test_cli_prints_the_comparison():
    out = subprocess.run(
        [sys.executable, "scripts/token_report.py", "--ledger", str(SAMPLE)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    for text in (
        "run cc-emr-7",
        "durable (resume)",
        "naive (full restart)",
        "re-run",
        "replayed",
        headline(summarize(SAMPLE)),
        CLAIM,
    ):
        assert text in out
    assert "zero duplicated tokens" not in out


def test_cli_json_matches_summarize(capsys):
    mod = _load_script("token_report")
    mod.main(["--ledger", str(SAMPLE), "--run-id", SAMPLE_RUN, "--json"])
    assert json.loads(capsys.readouterr().out) == mod.summarize(SAMPLE, SAMPLE_RUN) == summarize(SAMPLE, SAMPLE_RUN)


def test_baseline_orchestration_uses_fresh_data_and_restarts(tmp_path, monkeypatch):
    mod = _load_script("baseline_run")
    monkeypatch.setenv("LLM_BASE_URL", "http://localhost:8111/v1")
    monkeypatch.setenv("AGENT_ID", "devin")
    for var in ("RELATE_PATH", "EMR_PATH"):
        monkeypatch.setenv(var, "untouched")
    data = tmp_path / "naive"
    data.mkdir()
    (data / "emr.devin.json").write_text("stale")
    calls = []
    monkeypatch.setattr(
        mod, "_spawn", lambda run_id, kill_after: calls.append((run_id, kill_after)) or (1 if kill_after else 0)
    )
    assert mod.main(["--run-id", RUN, "--kill-after", "3", "--data-dir", str(data)]) == 0
    assert calls == [(RUN, 3), (RUN, 0)]
    assert os.environ["RELATE_PATH"] == str(data / "memory.devin.rl")
    assert os.environ["EMR_PATH"] == str(data / "emr.devin.json")
    assert not (data / "emr.devin.json").exists()  # recreated empty by the first write
    with connect(os.environ["RELATE_PATH"]) as conn:
        assert rows(conn, "MATCH (e:DowntimeEntry) RETURN count(e) AS n")[0]["n"] >= 4


def test_baseline_child_routes_as_naive(monkeypatch):
    import src.agent

    mod = _load_script("baseline_run")
    seen = {}
    monkeypatch.setattr(src.agent, "configure_llm_routing", lambda **kw: seen.update(kw))
    monkeypatch.setattr(src.agent, "build_agent", lambda: "agent")
    monkeypatch.setattr(mod, "run_loop", lambda agent, run_id, max_iter: f"{agent}:{run_id}")
    assert mod.child(RUN, 0) == 0
    assert seen == {"segment": "naive"}


def test_baseline_needs_the_proxy(monkeypatch):
    mod = _load_script("baseline_run")
    monkeypatch.delenv("LLM_BASE_URL", raising=False)
    with pytest.raises(SystemExit, match="LLM proxy"):
        mod.main(["--run-id", RUN])


def test_baseline_loop_sends_the_runners_requests(tmp_path, monkeypatch):
    """run_loop drives the runner's own activities: native tools, every write_entry, real tool results."""
    import litellm

    from src.agent import build_agent

    monkeypatch.setenv("OPENAI_API_KEY", "mock-key")
    monkeypatch.setenv("CRASH_AT", "none")
    monkeypatch.setenv("EMR_MODE", "up")
    monkeypatch.setenv("TOOL_RETRY_FIRST_DELAY", "0")
    monkeypatch.delenv("AGENT_ID", raising=False)
    emr_mock.reset_flaky_counters()
    rl = tmp_path / "memory.devin.rl"
    with connect(rl) as conn:
        seed(conn)
    set_deps(build_deps(emr_path=str(tmp_path / "emr.devin.json"), relate_path=str(rl)))
    requests = []

    def fake_completion(model, messages, tools=None, **_):
        requests.append({"model": model, "messages": messages, "tools": tools})
        n = sum(1 for m in messages if m["role"] == "tool")
        if n < len(STEPS):
            tool, entry = STEPS[n]
            args = {"run_id": RUN} | ({"entry_id": entry} if entry else {})
            tc = SimpleNamespace(id=f"call_{n + 1}", function=SimpleNamespace(name=tool, arguments=json.dumps(args)))
            msg = SimpleNamespace(content=None, tool_calls=[tc])
        else:
            msg = SimpleNamespace(content="done", tool_calls=None)
        return SimpleNamespace(choices=[SimpleNamespace(message=msg)])

    monkeypatch.setattr(litellm, "completion", fake_completion)
    try:
        assert _load_script("baseline_run").run_loop(build_agent(), RUN) == "done"
    finally:
        set_deps(None)

    assert len(requests) == len(STEPS) + 1
    assert {t["function"]["name"] for t in requests[0]["tools"]} == {s[0] for s in STEPS}
    assert requests[0]["messages"][0]["role"] == "system"
    assert RUN in requests[0]["messages"][1]["content"]
    writes = [
        json.loads(m["content"]) for m in requests[-1]["messages"] if m["role"] == "tool" and m["name"] == "write_entry"
    ]
    assert [w["outcome"] for w in writes] == ["WRITTEN", "SKIPPED_DONE", "FLAGGED_CONFLICT", "WRITTEN"]


def test_baseline_refuses_the_workers_data_files(monkeypatch, tmp_path):
    mod = _load_script("baseline_run")
    monkeypatch.setenv("AGENT_ID", "cc")
    worker_rl = tmp_path / "memory.cc.rl"
    worker_rl.write_text("worker graph")
    monkeypatch.setenv("RELATE_PATH", str(worker_rl))
    monkeypatch.setenv("EMR_PATH", str(tmp_path / "emr.cc.json"))
    with pytest.raises(SystemExit, match="worker"):
        mod.prepare_data(tmp_path)
    assert worker_rl.read_text() == "worker graph"
