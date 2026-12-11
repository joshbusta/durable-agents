"""JSON-file mock EMR implementing `contracts.EmrClient`. The only "external system" we write to.

Mode (`up` | `down` | `flaky`) is read on every call: the file `<EMR_PATH dir>/emr_mode.<AGENT_ID>` wins
(the chaos panel writes it), else `$EMR_MODE`, else `up`. `flaky` fails the first 2 calls per operation
in this process, then succeeds, which fits inside the Diagrid runner's 3-attempt activity retry.
"""

from __future__ import annotations

import json
import os
import tempfile
from collections import Counter
from collections.abc import Sequence
from pathlib import Path

from src.contracts import DowntimeEntry, EmrMode, EmrRecord

FLAKY_FAILURES = 2

# Per process, not per instance: tools open a fresh MockEmr per call, and retries happen in the same process.
_flaky_calls: Counter[tuple[str, str]] = Counter()


class EmrUnavailable(RuntimeError):
    pass


def reset_flaky_counters() -> None:
    _flaky_calls.clear()


def emr_record_id(write_key: str) -> str:
    return f"EMR-{write_key}"


def record_from_entry(entry: DowntimeEntry, write_key: str) -> EmrRecord:
    """The EMR record the agent writes for a paper entry. Deterministic: same inputs, same record."""
    return EmrRecord(
        id=emr_record_id(write_key),
        patient_id=entry.patient_id,
        kind=entry.kind,
        code=entry.code,
        dose=entry.dose,
        recorded_at=entry.recorded_at,
        write_key=write_key,
        source="agent",
    )


class MockEmr:
    def __init__(
        self,
        path: str | os.PathLike[str],
        initial_records: Sequence[EmrRecord] | None = None,
        mode_file: str | os.PathLike[str] | None = None,
    ) -> None:
        self.path = Path(path)
        if mode_file is not None:
            self.mode_file: Path | None = Path(mode_file)
        else:
            agent_id = os.environ.get("AGENT_ID")
            self.mode_file = self.path.parent / f"emr_mode.{agent_id}" if agent_id else None
        if not self.path.exists():
            if initial_records is None:
                from src.fixtures import EMR_RECORDS

                initial_records = EMR_RECORDS
            self._save(list(initial_records))

    # --- EmrClient -----------------------------------------------------------------

    def get_records(self, patient_ids: Sequence[str]) -> list[EmrRecord]:
        self._gate("get_records")
        wanted = set(patient_ids)
        return [r for r in self._load() if r.patient_id in wanted]

    def find_by_write_key(self, key: str) -> EmrRecord | None:
        self._gate("find_by_write_key")
        return next((r for r in self._load() if r.write_key == key), None)

    def write(self, record: EmrRecord, write_key: str) -> EmrRecord:
        """Idempotent by `write_key`: a repeat returns the stored record and writes nothing."""
        self._gate("write")
        records = self._load()
        for r in records:
            if r.write_key == write_key:
                return r
        if any(r.id == record.id for r in records):
            raise ValueError(f"EMR record id {record.id!r} already exists with a different write_key")
        stored = record.model_copy(update={"write_key": write_key, "source": record.source or "agent"})
        self._save([*records, stored])
        return stored

    # --- helpers -------------------------------------------------------------------

    def mode(self) -> EmrMode:
        raw = None
        if self.mode_file is not None and self.mode_file.exists():
            raw = self.mode_file.read_text().strip()
        if not raw:
            raw = os.environ.get("EMR_MODE") or EmrMode.UP.value
        return EmrMode(raw.strip().lower())

    def all_records(self) -> list[EmrRecord]:
        """Unconditional read for tests and verification scripts (ignores mode)."""
        return self._load()

    def _gate(self, op: str) -> None:
        mode = self.mode()
        if mode is EmrMode.DOWN:
            raise EmrUnavailable(f"EMR is down ({op})")
        if mode is EmrMode.FLAKY:
            key = (str(self.path.resolve()), op)
            _flaky_calls[key] += 1
            if _flaky_calls[key] <= FLAKY_FAILURES:
                raise EmrUnavailable(f"EMR flaky: {op} attempt {_flaky_calls[key]} failed")

    def _load(self) -> list[EmrRecord]:
        data = json.loads(self.path.read_text())
        return [EmrRecord.model_validate(r) for r in data["records"]]

    def _save(self, records: list[EmrRecord]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = json.dumps({"records": [r.model_dump(mode="json") for r in records]}, indent=2, sort_keys=True)
        fd, tmp = tempfile.mkstemp(dir=self.path.parent, prefix=f".{self.path.name}.", suffix=".tmp")
        try:
            with os.fdopen(fd, "w") as f:
                f.write(payload)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, self.path)
        except BaseException:
            Path(tmp).unlink(missing_ok=True)
            raise
