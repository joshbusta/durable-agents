"""The LLM call ledger: one `LedgerRecord` JSONL line per LLM call that actually executes.

The line format is `src.contracts.LedgerRecord` (frozen, L4). `/tokens` and `token_report` read it.
Appends are fsynced and tolerate a torn last line left by a crash.
"""

from __future__ import annotations

import json
import os
import threading
from pathlib import Path

from src.contracts import LedgerRecord


def default_ledger_path() -> str:
    return os.environ.get("LLM_LEDGER_PATH") or f"data/llm_calls.{os.environ.get('AGENT_ID') or 'local'}.jsonl"


def usd(prompt_tokens: int, completion_tokens: int) -> float:
    """List price from PRICE_IN_PER_MTOK / PRICE_OUT_PER_MTOK (defaults: gpt-4o-mini, $0.15 / $0.60 per 1M)."""
    price_in = float(os.environ.get("PRICE_IN_PER_MTOK", "0.15"))
    price_out = float(os.environ.get("PRICE_OUT_PER_MTOK", "0.60"))
    return round((prompt_tokens * price_in + completion_tokens * price_out) / 1_000_000, 8)


class Ledger:
    def __init__(self, path: str | os.PathLike[str] | None = None) -> None:
        self.path = Path(path or default_ledger_path())
        self._lock = threading.Lock()

    def read(self) -> list[dict]:
        if not self.path.exists():
            return []
        lines = []
        for raw in self.path.read_text().splitlines():
            try:
                lines.append(json.loads(raw))
            except json.JSONDecodeError:
                continue  # a partial line left by a crash or a full disk; never block later calls
        return lines

    def records(self) -> list[LedgerRecord]:
        """Every parseable line that matches the contract (older or foreign lines are skipped)."""
        out = []
        for line in self.read():
            try:
                out.append(LedgerRecord.model_validate(line))
            except ValueError:
                continue
        return out

    def append(self, record: LedgerRecord) -> LedgerRecord:
        with self._lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self.path.open("a+b") as f:
                f.seek(0, os.SEEK_END)
                if f.tell():
                    f.seek(-1, os.SEEK_END)
                    if f.read(1) != b"\n":
                        f.write(b"\n")  # terminate a partial line so the new record stays parseable
                f.write((record.model_dump_json() + "\n").encode())
                f.flush()
                os.fsync(f.fileno())
        return record
