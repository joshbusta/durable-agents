"""T-10: token report (summarize + CLI) and the naive baseline loop, offline."""

import importlib.util
import json
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from src import emr_mock
from src.graph.conn import connect
from src.graph.seed import seed
from src.llm_ledger.report import CLAIM, summarize, tool_counts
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


def _marker(tool, phase, entry, run=RUN):
    return f">>> TOOL {tool} {phase} run={run}" + (f" entry={entry}" if entry else "") + " -> x"


def _log(lives):
    """Each life: (start marker, steps completed, interrupted step or None)."""
    out = []
    for start, done, interrupted in lives:
        out.append(start)
        for tool, entry in done:
            out += [_marker(tool, "START", entry), _marker(tool, "COMPLETE", entry)]
        if interrupted:
            out.append(_marker(*interrupted[:1], "START", interrupted[1]))
    return "\n".join(out)


@pytest.fixture(autouse=True)
def prices(monkeypatch):
    monkeypatch.setenv("PRICE_IN_PER_MTOK", "0.15")
    monkeypatch.setenv("PRICE_OUT_PER_MTOK", "0.60")


def test_summarize_sample_ledger():
    s = summarize(SAMPLE)
    assert s["claim"] == CLAIM == "no completed step is re-billed; only the interrupted step re-runs"
    assert (s["durable"]["calls"], s["naive"]["calls"], s["saved"]["calls"]) == (11, 21, 10)
    assert s["durable"]["segments"]["durable:post-restart"]["calls"] == 1
    assert s["naive"]["segments"]["baseline:run2"]["calls"] == 11
    d = s["durable"]
    assert d["usd"] == round((d["prompt_tokens"] * 0.15 + d["completion_tokens"] * 0.60) / 1e6, 6)
    assert s["saved"]["prompt_tokens"] == s["naive"]["prompt_tokens"] - d["prompt_tokens"] > 0
    assert d["replayed"] is None and d["rerun"] is None  # no app log given
    assert set(d) >= {"calls", "prompt_tokens", "completion_tokens", "usd", "replayed", "rerun"}


def test_tool_counts_durable_resume():
    log = _log(
        [
            (">>> APP START pid=1", STEPS[:9], STEPS[9]),  # crash inside write_entry:E-004
            (">>> APP START pid=2", [STEPS[9]], None),  # finished steps replayed, not logged again
        ]
    )
    noise = _marker("load_queue", "START", None, run="devin-emr-99")
    assert tool_counts(log + "\n" + noise, RUN) == {"executed": 11, "replayed": 9, "rerun": 1}


def test_tool_counts_naive_restart_reruns_everything():
    log = _log([(">>> BASELINE START pid=1", STEPS[:9], STEPS[9]), (">>> BASELINE START pid=2", STEPS, None)])
    assert tool_counts(log) == {"executed": 20, "replayed": 0, "rerun": 10}


def test_tool_counts_single_life_has_no_replay():
    assert tool_counts(_log([(">>> APP START pid=1", STEPS, None)])) == {"executed": 10, "replayed": 0, "rerun": 0}


def test_summarize_with_logs_and_torn_line(tmp_path):
    ledger = tmp_path / "ledger.jsonl"
    ledger.write_text(SAMPLE.read_text() + '{"seq": 99, "ts": "20')
    app_log, base_log = tmp_path / "app.log", tmp_path / "baseline.log"
    app_log.write_text(_log([(">>> APP START pid=1", STEPS[:9], STEPS[9]), (">>> APP START pid=2", [STEPS[9]], None)]))
    base_log.write_text(_log([(">>> BASELINE START pid=3", STEPS[:9], STEPS[9]), (">>> BASELINE START", STEPS, None)]))
    s = summarize(ledger, app_log, base_log, RUN)
    assert (s["durable"]["calls"], s["durable"]["replayed"], s["durable"]["rerun"]) == (11, 9, 1)
    assert (s["naive"]["calls"], s["naive"]["replayed"], s["naive"]["rerun"]) == (21, 0, 10)


def test_missing_ledger_is_all_zero(tmp_path):
    s = summarize(tmp_path / "nope.jsonl")
    assert s["durable"]["calls"] == s["naive"]["calls"] == 0 and s["saved"]["usd"] == 0


def test_cli_prints_the_comparison_table():
    out = subprocess.run(
        [sys.executable, "scripts/token_report.py", "--ledger", str(SAMPLE)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    for text in ("durable (resume)", "naive (full restart)", "baseline:run2", "saved by durability", CLAIM):
        assert text in out
    assert "zero duplicated tokens" not in out


def test_cli_json_matches_summarize(capsys):
    _load_script("token_report").main(["--ledger", str(SAMPLE), "--json"])
    assert json.loads(capsys.readouterr().out) == summarize(SAMPLE)


def test_baseline_orchestration_marks_segments_and_restarts(monkeypatch):
    mod = _load_script("baseline_run")
    monkeypatch.setenv("LLM_BASE_URL", "http://localhost:8111/v1")
    calls = []
    monkeypatch.setattr(
        mod.httpx,
        "post",
        lambda url, json, timeout: (
            calls.append(("mark", url, json["label"])) or SimpleNamespace(raise_for_status=lambda: None)
        ),
    )
    monkeypatch.setattr(
        mod,
        "_spawn",
        lambda run_id, kill_after: calls.append(("spawn", run_id, kill_after)) or (1 if kill_after else 0),
    )
    assert mod.main(["--run-id", RUN, "--kill-after", "3"]) == 0
    assert calls == [
        ("mark", "http://localhost:8111/ledger/mark", "baseline:run1"),
        ("spawn", RUN, 3),
        ("mark", "http://localhost:8111/ledger/mark", "baseline:run2"),
        ("spawn", RUN, 0),
    ]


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
