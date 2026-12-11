"""Naive full-restart baseline (T-10): the same agent, tools and LLM requests, no Dapr.

    uv run python scripts/baseline_run.py --run-id devin-emr-<n> [--kill-after 2] | tee -a logs/baseline.log

Needs the LLM proxy (`make llm-proxy`) and LLM_BASE_URL. Steps:
  1. POST /ledger/mark baseline:run1, run a child that kills itself at CRASH_AT (kill_after seconds
     into the slow point, as POST /crash/run does).
  2. POST /ledger/mark baseline:run2, run a fresh child from zero with no checkpoint: every LLM call is paid again.
The child drives the Diagrid runner's own activities (call_llm_activity / execute_tool_activity) in a
plain loop, so its prompts and tool calls are byte-for-byte those of the durable run: plain
`agent.kickoff` sends ReAct text with a different prompt and would not be a fair comparison.
Run it with the app stopped, or with its own RELATE_PATH/EMR_PATH (one writer per .rl file).
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import httpx
from dotenv import load_dotenv

from src.contracts import validate_run_id

DEFAULT_MAX_ITER = 25


def proxy_root() -> str:
    base = os.environ.get("LLM_BASE_URL", "").strip().rstrip("/")
    if not base:
        raise SystemExit("baseline_run needs the LLM proxy: run `make llm-proxy` and set LLM_BASE_URL")
    return base.removesuffix("/v1")


def mark(label: str) -> None:
    r = httpx.post(f"{proxy_root()}/ledger/mark", json={"label": label}, timeout=10)
    r.raise_for_status()
    print(f">>> BASELINE ledger segment {label}", flush=True)


def run_loop(agent, run_id: str, max_iterations: int = DEFAULT_MAX_ITER) -> str:
    """The runner's agent_workflow loop without Dapr: same activities, nothing checkpointed."""
    from crewai import Task
    from diagrid.agent.crewai import DaprWorkflowAgentRunner
    from diagrid.agent.crewai.models import (
        CallLlmInput,
        CallLlmOutput,
        ExecuteToolInput,
        ExecuteToolOutput,
        Message,
        MessageRole,
    )
    from diagrid.agent.crewai.workflow import call_llm_activity, execute_tool_activity

    from src.agent import EXPECTED_OUTPUT, task_description

    class _ConfigOnly(DaprWorkflowAgentRunner):
        def __init__(self, agent):  # skip the Dapr runtime / sidecar setup
            self._agent = agent

    cfg = _ConfigOnly(agent)
    cfg._register_agent_tools()
    task = Task(description=task_description(run_id), expected_output=EXPECTED_OUTPUT, agent=agent)
    agent_config, task_config = cfg._get_agent_config(), cfg._get_task_config(task)
    messages = [
        Message(
            role=MessageRole.USER,
            content=f"Please complete the following task:\n\n{task.description}\n\nExpected output: {task.expected_output}",
        )
    ]
    for _ in range(max_iterations):
        out = CallLlmOutput.from_dict(
            call_llm_activity(None, CallLlmInput(agent_config, task_config, messages).to_dict())
        )
        if out.error:
            raise RuntimeError(out.error)
        messages.append(out.message)
        if out.is_final:
            return out.message.content or ""
        for tc in out.message.tool_calls:
            tool_in = ExecuteToolInput(tool_call=tc, agent_role=agent_config.role, session_id=run_id)
            tr = ExecuteToolOutput.from_dict(execute_tool_activity(None, tool_in.to_dict())).tool_result
            content = f"Error: {tr.error}" if tr.error else ("" if tr.result is None else str(tr.result))
            messages.append(
                Message(role=MessageRole.TOOL, content=content, tool_call_id=tr.tool_call_id, name=tr.tool_name)
            )
    raise RuntimeError(f"no final answer after {max_iterations} LLM calls")


def child(run_id: str, kill_after: int) -> int:
    from src.agent import build_agent, configure_llm_routing
    from src.crash import crash_target, note_self_kill

    print(f">>> BASELINE START pid={os.getpid()} run={run_id} crash_at={crash_target()}", flush=True)
    configure_llm_routing(segment="naive")  # ledger lines: segment "naive" (T-05b)
    note_self_kill(kill_after)
    result = run_loop(build_agent(), run_id, int(os.environ.get("AGENT_MAX_ITER", str(DEFAULT_MAX_ITER))))
    print(f">>> BASELINE RUN {run_id} COMPLETED\n{result}", flush=True)
    return 0


def _spawn(run_id: str, kill_after: int) -> int:
    cmd = [
        sys.executable,
        str(Path(__file__).resolve()),
        "--child",
        "--run-id",
        run_id,
        "--kill-after",
        str(kill_after),
    ]
    return subprocess.run(cmd, check=False).returncode


def main(argv: list[str] | None = None) -> int:
    load_dotenv(Path.cwd() / ".env", override=False)
    ap = argparse.ArgumentParser(description="Naive full-restart baseline run")
    ap.add_argument("--run-id", required=True, help="e.g. devin-emr-<n>; use a fresh ID, not the durable run's")
    ap.add_argument("--kill-after", type=int, default=2, help="seconds into the CRASH_AT slow point to crash run1")
    ap.add_argument("--child", action="store_true", help=argparse.SUPPRESS)
    args = ap.parse_args(argv)
    run_id = validate_run_id(args.run_id)
    if args.child:
        return child(run_id, args.kill_after)

    proxy_root()
    mark("baseline:run1")
    code1 = _spawn(run_id, args.kill_after)
    if code1 == 0:
        print(">>> BASELINE warning: run1 finished without crashing (is CRASH_AT set?)", flush=True)
    else:
        print(f">>> BASELINE run1 crashed (exit {code1}); restarting from zero", flush=True)
    mark("baseline:run2")
    code2 = _spawn(run_id, 0)
    print(f">>> BASELINE run2 exit {code2}", flush=True)
    return code2


if __name__ == "__main__":
    raise SystemExit(main())
