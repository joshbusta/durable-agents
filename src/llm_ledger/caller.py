"""Caller identity for the LLM ledger: who is calling the proxy (LedgerRecord attribution).

Every caller routes through `<proxy root>/c/<segment>/<agent_id>/<pid>/<boot_id>/v1` (contracts.LEDGER_CALLER_PATH).
`boot_id` is random and created once per process start. That is process setup, not workflow code,
so the determinism rule does not apply. A restarted worker therefore gets a new boot_id, even if
the OS reuses its pid.
"""

from __future__ import annotations

import os
import re
import uuid

from src.contracts import LEDGER_CALLER_PATH, LEDGER_SEGMENTS

_BOOT_ID = uuid.uuid4().hex[:12]
NAME_RE = re.compile(r"[A-Za-z0-9_-]{1,64}")


def boot_id() -> str:
    """This process's boot ID: the same for every call until the process exits."""
    return _BOOT_ID


def proxy_root(base_url: str) -> str:
    """`http://host:port` from `LLM_BASE_URL` (which may end in `/v1`, as the T-05 docs say)."""
    return base_url.strip().rstrip("/").removesuffix("/v1")


def caller_base_url(base_url: str, segment: str, agent_id: str | None = None, pid: int | None = None,
                    boot: str | None = None) -> str:
    """The OPENAI_BASE_URL for this process: proxy root + /c/<segment>/<agent_id>/<pid>/<boot_id>/v1."""
    if segment not in LEDGER_SEGMENTS:
        raise ValueError(f"segment must be one of {LEDGER_SEGMENTS}, not {segment!r}")
    agent_id = agent_id or os.environ.get("AGENT_ID") or "local"
    if not NAME_RE.fullmatch(agent_id):
        raise ValueError(f"AGENT_ID {agent_id!r} must match {NAME_RE.pattern} to be used in the proxy path")
    path = LEDGER_CALLER_PATH.format(segment=segment, agent_id=agent_id, pid=pid if pid is not None else os.getpid(),
                                     boot_id=boot or boot_id())
    return proxy_root(base_url) + path
