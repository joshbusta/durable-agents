"""Naive full-restart baseline (T-10b): the same agent, tools and LLM requests, no durability.

    uv run python scripts/baseline_run.py --run-id cc-emr-<n> [--kill-after 2] | tee -a logs/baseline.log

Use the SAME run ID as the durable run: the prompts then hash the same, and `token_report --run-id`
compares both sides. Needs the LLM proxy (`make llm-proxy`) and LLM_BASE_URL (the proxy root). Steps:
  1. Fresh, seeded data files of its own (`--data-dir`, default data/naive/), so it never touches the
     worker's .rl / EMR files and its first write_entry calls see the same state as the durable run's.
  2. run1: a child that kills itself at CRASH_AT (kill_after seconds into the slow point).
  3. run2: a fresh child from zero with no checkpoint: every LLM call is paid again.
Each child is its own boot: it calls the proxy at `<root>/c/naive/<agent_id>/<pid>/<boot_id>/v1`
(contracts.LEDGER_CALLER_PATH), so the proxy writes its ledger lines with segment "naive".
The child drives the Diagrid runner's own activities (call_llm_activity / execute_tool_activity) in a
plain loop, so its prompts and tool calls are byte-for-byte those of the durable run: plain
`agent.kickoff` sends ReAct text with a different prompt and would not be a fair comparison.
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from dotenv import load_dotenv

from src.contracts import LEDGER_CALLER_PATH, validate_run_id

DEFAULT_MAX_ITER = 25


def proxy_root() -> str:
    base = os.environ.get("LLM_BASE_URL", "").strip().rstrip("/")
    if not base:
        raise SystemExit("baseline_run needs the LLM proxy: run `make llm-proxy` and set LLM_BASE_URL")
    return base.removesuffix("/v1")


def caller_base_url(segment: str = "naive") -> str:
    """This process's OPENAI_BASE_URL: the proxy root + LEDGER_CALLER_PATH with a fresh boot_id."""
    return proxy_root() + LEDGER_CALLER_PATH.format(
        segment=segment, agent_id=os.environ.get("AGENT_ID") or "local", pid=os.getpid(), boot_id=uuid.uuid4().hex
    )


def prepare_data(data_dir: Path) -> None:
    """Fresh seeded Relate + EMR files under data_dir, exported to the children via RELATE_PATH/EMR_PATH."""
    from src.graph.conn import connect
    from src.graph.seed import seed

    agent = os.environ.get("AGENT_ID") or "local"
    data_dir.mkdir(parents=True, exist_ok=True)
    relate_path, emr_path = data_dir / f"memory.{agent}.rl", data_dir / f"emr.{agent}.json"
    for p in (relate_path, emr_path):
        p.unlink(missing_ok=True)
    with connect(str(relate_path)) as conn:
        seed(conn)
    os.environ["RELATE_PATH"], os.environ["EMR_PATH"] = str(relate_path), str(emr_path)
    print(f">>> BASELINE data {relate_path} {emr_path}", flush=True)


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
    configure_llm_routing()  # mock-mode guard; then point litellm at this boot's naive caller path
    os.environ["OPENAI_BASE_URL"] = caller_base_url("naive")
    print(f">>> BASELINE ledger caller {os.environ['OPENAI_BASE_URL']}", flush=True)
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
    ap.add_argument("--run-id", required=True, help="the durable run's ID, e.g. cc-emr-<n>")
    ap.add_argument("--kill-after", type=int, default=2, help="seconds into the CRASH_AT slow point to crash run1")
    ap.add_argument("--data-dir", default="data/naive", help="the baseline's own Relate/EMR files (recreated)")
    ap.add_argument("--child", action="store_true", help=argparse.SUPPRESS)
    args = ap.parse_args(argv)
    run_id = validate_run_id(args.run_id)
    if args.child:
        return child(run_id, args.kill_after)

    proxy_root()
    prepare_data(Path(args.data_dir))
    code1 = _spawn(run_id, args.kill_after)
    if code1 == 0:
        print(">>> BASELINE warning: run1 finished without crashing (is CRASH_AT set?)", flush=True)
    else:
        print(f">>> BASELINE run1 crashed (exit {code1}); restarting from zero", flush=True)
    code2 = _spawn(run_id, 0)
    print(f">>> BASELINE run2 exit {code2}", flush=True)
    return code2


if __name__ == "__main__":
    raise SystemExit(main())
