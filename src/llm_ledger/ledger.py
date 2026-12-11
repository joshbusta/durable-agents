"""The LLM call ledger: one JSONL line per LLM call that actually executes.

Line format (stable; `/tokens` and `token_report` read it):
    {"seq", "ts", "mode", "model", "prompt_tokens", "completion_tokens", "segment"}
The current segment lives in a sidecar file `<ledger>.segment` so it survives a proxy restart.
"""

from __future__ import annotations

import json
import os
import re
import threading
from datetime import UTC, datetime
from pathlib import Path

DEFAULT_SEGMENT = "unmarked"
_LABEL_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9:._-]{0,63}")


def default_ledger_path() -> str:
    return os.environ.get("LLM_LEDGER_PATH") or f"data/llm_calls.{os.environ.get('AGENT_ID') or 'local'}.jsonl"


class Ledger:
    def __init__(self, path: str | os.PathLike[str] | None = None) -> None:
        self.path = Path(path or default_ledger_path())
        self.segment_path = self.path.with_name(self.path.name + ".segment")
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

    def segment(self) -> str:
        if self.segment_path.exists():
            return self.segment_path.read_text().strip() or DEFAULT_SEGMENT
        return DEFAULT_SEGMENT

    def mark(self, label: str) -> str:
        """Start a new segment, e.g. `durable:pre-crash`, `durable:post-restart`, `baseline:run1`."""
        if not isinstance(label, str) or not _LABEL_RE.fullmatch(label):
            raise ValueError(f"invalid segment label {label!r}: use letters, digits and :._- (max 64)")
        with self._lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.segment_path.with_name(self.segment_path.name + ".tmp")
            tmp.write_text(label + "\n")
            os.replace(tmp, self.segment_path)
        return label

    def append(self, *, mode: str, model: str, prompt_tokens: int, completion_tokens: int) -> dict:
        with self._lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            line = {
                "seq": len(self.read()) + 1,
                "ts": datetime.now(UTC).isoformat(timespec="milliseconds"),
                "mode": mode,
                "model": model,
                "prompt_tokens": int(prompt_tokens),
                "completion_tokens": int(completion_tokens),
                "segment": self.segment(),
            }
            with self.path.open("a+b") as f:
                f.seek(0, os.SEEK_END)
                if f.tell():
                    f.seek(-1, os.SEEK_END)
                    if f.read(1) != b"\n":
                        f.write(b"\n")  # terminate a partial line so the new record stays parseable
                f.write((json.dumps(line) + "\n").encode())
                f.flush()
                os.fsync(f.fileno())
            return line
