"""Shared contracts: enums, data models, deterministic IDs, Protocols and tool signatures.

Frozen: changing anything here is its own task and needs a changelog file in docs/changes/ (AGENTS.md rule 10).

Tool inputs and outputs are stored in Diagrid workflow history (cloud), so they carry
opaque IDs and outcomes only. Clinical detail (code, dose, names) stays in the local
graph and mock EMR and is looked up by ID (ARCHITECTURE §6b). All data is synthetic.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Sequence
from enum import Enum
from typing import Literal, Protocol, runtime_checkable

from pydantic import BaseModel, ConfigDict, Field, model_validator

# --- Enums -------------------------------------------------------------------------


class EmrMode(str, Enum):
    UP = "up"
    DOWN = "down"
    FLAKY = "flaky"


class Decision(str, Enum):
    STILL_NEEDED = "STILL_NEEDED"
    DONE_ON_PAPER = "DONE_ON_PAPER"
    CONTRADICTED = "CONTRADICTED"


class WriteOutcome(str, Enum):
    WRITTEN = "WRITTEN"
    ALREADY_WRITTEN = "ALREADY_WRITTEN"
    FLAGGED_DUPLICATE = "FLAGGED_DUPLICATE"
    FLAGGED_CONFLICT = "FLAGGED_CONFLICT"
    SKIPPED_DONE = "SKIPPED_DONE"


class EntryKind(str, Enum):
    MED_ADMIN = "MED_ADMIN"
    ORDER = "ORDER"
    VITALS = "VITALS"


class FlagKind(str, Enum):
    DUPLICATE = "DUPLICATE"
    CONTRADICTION = "CONTRADICTION"


class CheckOutcome(str, Enum):
    """Result of `rules.check_before_write()` (T-03)."""

    WRITE = "WRITE"
    ALREADY_WRITTEN = "ALREADY_WRITTEN"
    FLAG_DUPLICATE = "FLAG_DUPLICATE"
    FLAG_CONFLICT = "FLAG_CONFLICT"


# --- Models ------------------------------------------------------------------------


class _Model(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", use_enum_values=False)


class DowntimeEntry(_Model):
    """A paper record made during the outage. Local only, never in tool output."""

    id: str
    patient_id: str
    encounter_id: str
    kind: EntryKind
    code: str
    dose: str | None = None
    recorded_at: str
    recorded_by: str
    source: Literal["paper"] = "paper"
    late: bool = False


class EmrRecord(_Model):
    """A record in the mock EMR. Local only, never in tool output."""

    id: str
    patient_id: str
    kind: EntryKind
    code: str
    dose: str | None = None
    status: Literal["active", "discontinued"] = "active"
    recorded_at: str | None = None
    write_key: str | None = None
    source: str | None = None


class QueueSummary(_Model):
    """`load_queue` output."""

    run_id: str
    entry_ids: list[str]
    patient_ids: list[str]


class EmrSnapshot(_Model):
    """`fetch_emr_state` output."""

    run_id: str
    patient_ids: list[str]
    record_ids: list[str]


class ReconcileResult(_Model):
    """`reconcile_entry` output. `rule`/`reason` must name rules and IDs, not clinical detail."""

    run_id: str
    entry_id: str
    decision_id: str
    outcome: Decision
    rule: str
    reason: str = ""
    matched_record_id: str | None = None


class WriteResult(_Model):
    """`write_entry` output."""

    run_id: str
    entry_id: str
    write_key: str
    outcome: WriteOutcome
    emr_record_id: str | None = None
    flag_id: str | None = None
    cited_entry_ids: list[str] = Field(default_factory=list)


class CheckVerdict(_Model):
    """Verdict of the check-then-write re-read, made by plain rules (no LLM)."""

    verdict: CheckOutcome
    reason: str = ""
    existing_record_id: str | None = None
    cited_entry_ids: list[str] = Field(default_factory=list)


TOOL_OUTPUT_MODELS: dict[str, type[BaseModel]] = {
    "load_queue": QueueSummary,
    "fetch_emr_state": EmrSnapshot,
    "reconcile_entry": ReconcileResult,
    "write_entry": WriteResult,
}

# --- Deterministic IDs -------------------------------------------------------------

_RUN_ID_RE = re.compile(r"(?:cc|devin|nasiko)-emr-\d+|emr-42")  # nasiko-: the Nasiko container (T-25)


def _part(name: str, value: str) -> str:
    if not isinstance(value, str) or not value or ":" in value:
        raise ValueError(f"{name} must be a non-empty string without ':', got {value!r}")
    return value


def validate_run_id(run_id: str) -> str:
    """Return `run_id` if it is `cc-emr-<n>`, `devin-emr-<n>`, `nasiko-emr-<n>` or `emr-42`; else raise ValueError."""
    if not isinstance(run_id, str) or not _RUN_ID_RE.fullmatch(run_id):
        raise ValueError(f"invalid run_id {run_id!r}: expected cc-emr-<n>, devin-emr-<n>, nasiko-emr-<n> or emr-42")
    return run_id


def step_id(run_id: str, step: str) -> str:
    return f"{_part('run_id', run_id)}:{_part('step', step)}"


def decision_id(run_id: str, entry_id: str) -> str:
    return f"{_part('run_id', run_id)}:reconcile:{_part('entry_id', entry_id)}"


def write_key(run_id: str, entry_id: str) -> str:
    return f"{_part('run_id', run_id)}:write:{_part('entry_id', entry_id)}"


def flag_id(run_id: str, entry_id: str) -> str:
    return f"{_part('run_id', run_id)}:flag:{_part('entry_id', entry_id)}"


# --- LLM call ledger (L4) -----------------------------------------------------------

LEDGER_SEGMENTS = ("durable", "naive")
LEDGER_MODES = ("mock", "live")
# Path prefix the proxy requires on every call: <proxy root>/c/<segment>/<agent_id>/<pid>/<boot_id>/v1
LEDGER_CALLER_PATH = "/c/{segment}/{agent_id}/{pid}/{boot_id}/v1"
# A naive baseline child's boot_id is `<baseline_attempt>__r<n>` (T-10c), so its ledger lines carry the
# attempt with no new proxy channel: LedgerRecord derives `baseline_attempt` from such a boot_id.
BASELINE_ATTEMPT_SEP = "__r"
_BASELINE_ATTEMPT_RE = re.compile(r"[A-Za-z0-9-]{1,48}")


def naive_boot_id(attempt: str, child: int) -> str:
    """boot_id for child `child` (1 = killed run, 2 = restart from zero) of baseline attempt `attempt`."""
    if not _BASELINE_ATTEMPT_RE.fullmatch(attempt or "") or child < 1:
        raise ValueError(f"invalid baseline attempt {attempt!r} / child {child!r}")
    return f"{attempt}{BASELINE_ATTEMPT_SEP}{child}"


class LedgerRecord(_Model):
    """One JSONL line in `$LLM_LEDGER_PATH` per LLM call that ACTUALLY EXECUTES (written by the proxy).

    Diagrid's runner discards token usage, so this ledger is the only token record (ARCHITECTURE §3).
    A replayed LLM activity never reaches the proxy, so it never gets a line.

    Attribution (how the proxy knows who called):
    - `segment`, `agent_id`, `pid`, `boot_id` come from the URL path. Each caller points
      `OPENAI_BASE_URL` at `<proxy root>` + `LEDGER_CALLER_PATH`: the durable worker with
      segment "durable" (src/agent.py configure_llm_routing), the naive baseline with "naive".
      `boot_id` is random, created once per process start (outside workflow code), so a restarted
      worker gets a new one while its pid may even repeat. The proxy rejects calls without this
      prefix, so no line is ever unattributed.
    - `run_id` is the first workflow instance ID (`validate_run_id` pattern) found in the system/user
      messages: the task prompt always names it (src/agent.py task_description). There is no other
      channel: the runner calls litellm with no headers, and OPENAI_BASE_URL is per process, not
      per run. None only if no message names a run (the mock refuses such calls).
    - `prompt_hash` = `prompt_hash(messages, tools)`. A re-run LLM activity gets its input from
      workflow history, so it hashes identically in the new process.

    Reading the ledger for one run_id:
    - re-run = a prompt_hash that appears under two (or more) boot_ids: billed more than once.
    - replayed = a call from the first boot_id whose hash never appears under a later boot_id:
      finished before the crash, billed once, not repeated after the restart.
    `usd` = tokens x `PRICE_IN_PER_MTOK` / `PRICE_OUT_PER_MTOK` for live calls; 0.0 for mock calls,
    whose token counts are deterministic estimates, not billed usage.
    `baseline_attempt` (optional, T-10c): which baseline run of this run_id a naive line belongs to.
    Filled from a `naive_boot_id()` boot_id when not given; None for durable lines and older ledgers.
    Re-running the baseline (`--replace`) starts a new attempt; reports count only the latest complete one.
    """

    ts: str  # ISO-8601 UTC with milliseconds, set by the proxy
    run_id: str | None
    agent_id: str
    pid: int = Field(ge=0)
    boot_id: str = Field(min_length=1)
    segment: Literal["durable", "naive"]
    mode: Literal["mock", "live"]
    model: str
    prompt_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    prompt_tokens: int = Field(ge=0)
    completion_tokens: int = Field(ge=0)
    usd: float = Field(ge=0)
    baseline_attempt: str | None = Field(default=None, pattern=r"^[A-Za-z0-9-]{1,48}$")

    @model_validator(mode="before")
    @classmethod
    def _attempt_from_boot_id(cls, data):
        if isinstance(data, dict) and data.get("segment") == "naive" and not data.get("baseline_attempt"):
            attempt, sep, child = str(data.get("boot_id", "")).rpartition(BASELINE_ATTEMPT_SEP)
            if sep and child.isdigit() and _BASELINE_ATTEMPT_RE.fullmatch(attempt):
                data = {**data, "baseline_attempt": attempt}
        return data


def prompt_hash(messages: Sequence[dict], tools: Sequence[dict] | None = None) -> str:
    """sha256 of the canonical JSON of {messages, tools}: sorted keys, no whitespace, UTF-8."""
    canonical = json.dumps({"messages": list(messages), "tools": list(tools or [])}, sort_keys=True,
                           separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def find_run_id(messages: Sequence[dict]) -> str | None:
    """The first run ID named in a system or user message (LedgerRecord attribution rule)."""
    for m in messages:
        if m.get("role") not in ("system", "user"):
            continue
        content = m.get("content")
        text = content if isinstance(content, str) else json.dumps(content)
        found = _RUN_ID_RE.search(text or "")
        if found:
            return found.group(0)
    return None


# --- Protocols ---------------------------------------------------------------------


@runtime_checkable
class EmrClient(Protocol):
    """The mock EMR (T-03 `MockEmr`). `write` must be idempotent by `write_key`."""

    def get_records(self, patient_ids: Sequence[str]) -> list[EmrRecord]: ...

    def find_by_write_key(self, key: str) -> EmrRecord | None: ...

    def write(self, record: EmrRecord, write_key: str) -> EmrRecord: ...


@runtime_checkable
class DowntimeLog(Protocol):
    """Downtime queue + provenance ledger (T-06 `RelateDowntimeLog`). All `record_*` MERGE on stable IDs."""

    def list_queue(self, run_id: str) -> list[DowntimeEntry]: ...

    def get_entry(self, entry_id: str) -> DowntimeEntry | None: ...

    def find_matching(self, patient_id: str, code: str, exclude_id: str) -> list[DowntimeEntry]: ...

    def record_step(self, run_id: str, step: str, status: str) -> None: ...

    def record_decision(self, result: ReconcileResult) -> None: ...

    def record_write(self, result: WriteResult) -> None: ...

    def record_flag(self, run_id: str, entry_id: str, kind: FlagKind, cited_entry_ids: Sequence[str]) -> str: ...


# --- Tool signatures (implemented as CrewAI @tools in src/tools/, T-04) ------------


def load_queue(run_id: str) -> str:
    """Load the downtime queue for `run_id`.

    Returns `QueueSummary` JSON: `{run_id, entry_ids, patient_ids}`. Opaque IDs only.
    """
    raise NotImplementedError("contract stub; implemented in src/tools/ (T-04)")


def fetch_emr_state(run_id: str) -> str:
    """Read current EMR state for the queued patients (the slow, flaky-able step).

    Returns `EmrSnapshot` JSON: `{run_id, patient_ids, record_ids}`. Opaque IDs only.
    """
    raise NotImplementedError("contract stub; implemented in src/tools/ (T-04)")


def reconcile_entry(run_id: str, entry_id: str) -> str:
    """Classify one entry with plain rules (no LLM) and record the decision.

    Returns `ReconcileResult` JSON: `{run_id, entry_id, decision_id, outcome, rule, reason,
    matched_record_id}`. Opaque IDs only.
    """
    raise NotImplementedError("contract stub; implemented in src/tools/ (T-04)")


def write_entry(run_id: str, entry_id: str) -> str:
    """Write one entry back to the EMR exactly once, via check-then-write on `write_key`.

    Returns `WriteResult` JSON: `{run_id, entry_id, write_key, outcome, emr_record_id,
    flag_id, cited_entry_ids}`. Opaque IDs only. Conflicts are flagged, never auto-resolved.
    """
    raise NotImplementedError("contract stub; implemented in src/tools/ (T-04)")


TOOL_SIGNATURES = {
    "load_queue": load_queue,
    "fetch_emr_state": fetch_emr_state,
    "reconcile_entry": reconcile_entry,
    "write_entry": write_entry,
}
