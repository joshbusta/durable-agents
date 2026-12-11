"""The scripted, deterministic mock LLM (`LLM_MODE=mock`).

It picks the next tool call(s) only from the tool results already in `messages` (native OpenAI
`tools`/`tool_calls`, the only shape the Diagrid runner sends):
    load_queue -> fetch_emr_state -> reconcile_entry per entry -> write_entry per entry -> summary
`write_entry` is called for EVERY entry, including DONE_ON_PAPER / CONTRADICTED ones. A tool result
starting with "Error:" (the runner's format for a tool exception) is retried, at most MAX_ATTEMPTS
times per call. An entry whose reconcile_entry never succeeds gets no write_entry and is reported as
ERROR. Tool-call IDs are derived from the history, so a re-run of the same turn after a crash returns
the same calls.
"""

from __future__ import annotations

import json
import re
from collections import Counter
from typing import Any

RUN_ID_RE = re.compile(r"\b(?:(?:cc|devin|nasiko)-emr-\d+|emr-42)\b")
MAX_ATTEMPTS = 3

Step = tuple[str, str | None]  # (tool name, entry_id or None)


def find_run_id(messages: list[dict[str, Any]]) -> str:
    for role in ("user", "system"):
        for m in messages:
            if m.get("role") == role and isinstance(m.get("content"), str):
                found = RUN_ID_RE.search(m["content"])
                if found:
                    return found.group(0)
    raise ValueError("no run_id (cc-emr-<n>, devin-emr-<n>, nasiko-emr-<n> or emr-42) in the system/user messages")


def _step(name: str, args: dict[str, Any]) -> Step:
    return name, args.get("entry_id")


def _parse_args(raw: Any) -> dict[str, Any]:
    if isinstance(raw, dict):
        return raw
    try:
        parsed = json.loads(raw or "{}")
    except (TypeError, json.JSONDecodeError):
        return {}
    return parsed if isinstance(parsed, dict) else {}


def _ok_json(content: Any) -> dict[str, Any] | None:
    if not isinstance(content, str) or content.startswith("Error"):
        return None
    try:
        parsed = json.loads(content)
    except json.JSONDecodeError:
        return None
    return parsed if isinstance(parsed, dict) else None


def next_turn(messages: list[dict[str, Any]], calls_per_turn: int = 1) -> dict[str, Any]:
    """Return the assistant message for the next turn: `{"content", "tool_calls"}` (OpenAI shape)."""
    run_id = find_run_id(messages)
    issued: dict[str, Step] = {}
    attempts: Counter[Step] = Counter()
    done: dict[Step, dict[str, Any]] = {}
    for m in messages:
        if m.get("role") == "assistant":
            for tc in m.get("tool_calls") or []:
                fn = tc.get("function") or {}
                step = _step(fn.get("name", ""), _parse_args(fn.get("arguments")))
                issued[tc.get("id", "")] = step
                attempts[step] += 1
        elif m.get("role") == "tool" and m.get("tool_call_id") in issued:
            result = _ok_json(m.get("content"))
            if result is not None:
                done[issued[m["tool_call_id"]]] = result

    plan: list[Step] = [("load_queue", None)]
    queue = done.get(("load_queue", None))
    if queue is not None:
        entry_ids = [e for e in queue.get("entry_ids", []) if isinstance(e, str)]
        plan += [("fetch_emr_state", None)]
        plan += [("reconcile_entry", e) for e in entry_ids]
        plan += [("write_entry", e) for e in entry_ids]

    todo = [s for s in plan if s not in done and attempts[s] < MAX_ATTEMPTS]
    # write_entry only after its reconcile_entry succeeded (in an earlier turn): never write without a decision
    todo = [s for s in todo if s[0] != "write_entry" or ("reconcile_entry", s[1]) in done]
    if todo:
        if todo[0] == ("load_queue", None):
            todo = todo[:1]  # the rest of the plan depends on its result
        n = len(issued)
        tool_calls = []
        for i, (name, entry_id) in enumerate(todo[: max(1, calls_per_turn)]):
            args = {"run_id": run_id} if entry_id is None else {"run_id": run_id, "entry_id": entry_id}
            tool_calls.append(
                {
                    "id": f"call_{n + i + 1:03d}",
                    "type": "function",
                    "function": {"name": name, "arguments": json.dumps(args)},
                }
            )
        return {"role": "assistant", "content": None, "tool_calls": tool_calls}

    lines = []
    flags = 0
    for name, entry_id in plan:
        if name != "write_entry":
            continue
        outcome = done.get((name, entry_id), {}).get("outcome", "ERROR")
        flags += str(outcome).startswith("FLAGGED")
        lines.append(f"{entry_id}: {outcome}")
    if queue is None:
        lines.append("load_queue failed")
    lines.append(f"Flags for clinician review: {flags}")
    return {"role": "assistant", "content": "\n".join(lines)}


def estimate_tokens(payload: Any) -> int:
    """Deterministic stand-in for token counts in mock mode: ~4 characters per token."""
    return max(1, len(json.dumps(payload, sort_keys=True)) // 4)
