"""Bounded retries INSIDE a tool, for flaky dependencies (the mock EMR in `flaky` mode).

Why here and not in Dapr: the runner's execute_tool_activity catches tool exceptions and
returns them as ToolResult.error, so the activity "succeeds" and Dapr's retry policy never
fires for tools (ARCHITECTURE §3). Without this, a flaky call would hand an error to the LLM
and cost an extra LLM turn. Retrying inside the activity is allowed: activities may be
non-deterministic; only the orchestrator must not be.
"""

from __future__ import annotations

import os
import time
from collections.abc import Callable
from typing import TypeVar

T = TypeVar("T")


def with_retries(label: str, fn: Callable[[], T], attempts: int | None = None, first_delay: float | None = None) -> T:
    attempts = attempts or int(os.environ.get("TOOL_RETRY_ATTEMPTS", "3"))
    delay = first_delay if first_delay is not None else float(os.environ.get("TOOL_RETRY_FIRST_DELAY", "0.5"))
    for attempt in range(1, attempts + 1):
        try:
            return fn()
        except Exception as e:
            if attempt == attempts:
                print(f">>> RETRY {label}: attempt {attempt}/{attempts} failed ({e}); giving up", flush=True)
                raise
            print(f">>> RETRY {label}: attempt {attempt}/{attempts} failed ({e}); retrying in {delay:.1f}s",
                  flush=True)
            time.sleep(delay)
            delay *= 2
    raise AssertionError("unreachable")
