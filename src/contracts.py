"""Shared contracts: enums, data models, deterministic IDs, Protocols and tool signatures.

Frozen: changing anything here is its own task and needs an ARCHITECTURE.md changelog line.

Tool inputs and outputs are stored in Diagrid workflow history (cloud), so they carry
opaque IDs and outcomes only. Clinical detail (code, dose, names) stays in the local
graph and mock EMR and is looked up by ID (ARCHITECTURE §6b). All data is synthetic.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from enum import Enum
from typing import Literal, Protocol, runtime_checkable

from pydantic import BaseModel, ConfigDict, Field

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

_RUN_ID_RE = re.compile(r"^(?:(?:cc|devin)-emr-\d+|emr-42)$")


def _part(name: str, value: str) -> str:
    if not isinstance(value, str) or not value or ":" in value:
        raise ValueError(f"{name} must be a non-empty string without ':', got {value!r}")
    return value


def validate_run_id(run_id: str) -> str:
    """Return `run_id` if it is `cc-emr-<n>`, `devin-emr-<n>` or `emr-42`; else raise ValueError."""
    if not isinstance(run_id, str) or not _RUN_ID_RE.match(run_id):
        raise ValueError(f"invalid run_id {run_id!r}: expected cc-emr-<n>, devin-emr-<n> or emr-42")
    return run_id


def step_id(run_id: str, step: str) -> str:
    return f"{_part('run_id', run_id)}:{_part('step', step)}"


def decision_id(run_id: str, entry_id: str) -> str:
    return f"{_part('run_id', run_id)}:reconcile:{_part('entry_id', entry_id)}"


def write_key(run_id: str, entry_id: str) -> str:
    return f"{_part('run_id', run_id)}:write:{_part('entry_id', entry_id)}"


def flag_id(run_id: str, entry_id: str) -> str:
    return f"{_part('run_id', run_id)}:flag:{_part('entry_id', entry_id)}"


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
