"""Reader for the per-run W3C trace-context registry written by the Nasiko A2A adapter (T-22, devin).

Nasiko's LLM gateway serves a call only if it carries the `traceparent` of a live flow that was
dispatched to this agent (403 otherwise). The runner's LLM calls run on Dapr worker threads, and after
a crash they run with no inbound request at all, so the header cannot travel with the call. Instead the
A2A adapter (`nasiko/a2a_server.py`) records the inbound headers per run in `$TRACEPARENT_REGISTRY`, and
the proxy reads the run's current entry for every live call (`wait_for`).

Format (docs/changes/devin-T-22-a2a-adapter.md): one JSON object, replaced atomically,
`{"<run_id>": {"traceparent": "00-<32 hex>-<16 hex>-<2 hex>", "tracestate": str | null, "updated_at": str}}`.
A re-attach after a restart is a new A2A request, so it overwrites the run's entry. Keep the file off
persistent storage: after a container restart an empty registry makes the proxy wait for the re-attach
instead of sending a dead flow's header. Unused unless `TRACEPARENT_REGISTRY` is set.
"""

from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path

TRACEPARENT_RE = re.compile(r"00-[0-9a-f]{32}-[0-9a-f]{16}-[0-9a-f]{2}")


def get(registry: str | os.PathLike[str], run_id: str) -> dict | None:
    """`{"traceparent": ..., "tracestate": ...}` for `run_id`, or None when absent or malformed."""
    try:
        data = json.loads(Path(registry).read_text())
    except (FileNotFoundError, ValueError, OSError):
        return None
    entry = data.get(run_id) if isinstance(data, dict) else None
    if not isinstance(entry, dict) or not TRACEPARENT_RE.fullmatch(str(entry.get("traceparent") or "")):
        return None
    state = entry.get("tracestate")
    return {"traceparent": entry["traceparent"], "tracestate": state if isinstance(state, str) and state else None}


def wait_for(registry: str | os.PathLike[str], run_id: str, exclude: str | None = None,
             timeout: float = 300.0, poll: float = 0.5) -> dict | None:
    """The run's current trace context whose `traceparent` is not `exclude` (a header the gateway
    refused), waiting up to `timeout` seconds for the adapter to record one. None on timeout."""
    deadline = time.monotonic() + timeout
    while True:
        entry = get(registry, run_id)
        if entry and entry["traceparent"] != exclude:
            return entry
        if time.monotonic() >= deadline:
            return None
        time.sleep(poll)


def headers(entry: dict) -> dict[str, str]:
    out = {"traceparent": entry["traceparent"]}
    if entry.get("tracestate"):
        out["tracestate"] = entry["tracestate"]
    return out
