"""`RelateDowntimeLog`: the `DowntimeLog` Protocol on Relate (ARCHITECTURE §6).

Every write is `MERGE` on a stable ID plus `SET` for changing fields, so replaying any call is a no-op.
Every method opens its own connection (src/graph/conn.py).
"""

from __future__ import annotations

import os
from collections.abc import Sequence

import relate

from src.contracts import (
    DowntimeEntry,
    FlagKind,
    ReconcileResult,
    WriteOutcome,
    WriteResult,
    decision_id,
    flag_id,
    step_id,
)
from src.graph.conn import connect, rows

WRITE_STATUS: dict[WriteOutcome, str] = {
    WriteOutcome.WRITTEN: "DONE",
    WriteOutcome.ALREADY_WRITTEN: "DONE",
    WriteOutcome.FLAGGED_DUPLICATE: "FLAGGED",
    WriteOutcome.FLAGGED_CONFLICT: "FLAGGED",
    WriteOutcome.SKIPPED_DONE: "SKIPPED",
}

_ENTRY_RETURN = """
MATCH (p:Patient)-[:HAS_ENCOUNTER]->(enc:Encounter)<-[:FOR_ENCOUNTER]-(e:DowntimeEntry)
{where}
RETURN e.id AS id, p.id AS patient_id, enc.id AS encounter_id, e.kind AS kind, e.code AS code, e.dose AS dose,
       e.recorded_at AS recorded_at, e.recorded_by AS recorded_by, e.source AS source, e.late AS late
ORDER BY id
"""


def _entries(conn: relate.Connection, where: str, params: dict) -> list[DowntimeEntry]:
    return [DowntimeEntry.model_validate(r) for r in rows(conn, _ENTRY_RETURN.format(where=where), params)]


def upsert_entry(conn: relate.Connection, entry: DowntimeEntry) -> bool:
    """MERGE one paper entry with its patient/encounter edges. Returns True if the entry was new."""
    existed = rows(conn, "MATCH (e:DowntimeEntry {id: $id}) RETURN count(e) AS n", {"id": entry.id})[0]["n"]
    data = entry.model_dump(mode="json")
    conn.execute(
        """
        MERGE (p:Patient {id: $patient_id})
        MERGE (enc:Encounter {id: $encounter_id})
        MERGE (p)-[:HAS_ENCOUNTER]->(enc)
        MERGE (e:DowntimeEntry {id: $id})
        SET e.kind = $kind, e.code = $code, e.dose = $dose, e.recorded_at = $recorded_at,
            e.recorded_by = $recorded_by, e.source = $source, e.late = $late
        MERGE (e)-[:FOR_ENCOUNTER]->(enc)
        """,
        data,
    )
    return existed == 0


class RelateDowntimeLog:
    def __init__(self, path: str | os.PathLike[str] | None = None) -> None:
        self.path = path  # None -> $RELATE_PATH, resolved on every call

    # --- reads ---------------------------------------------------------------------

    def list_queue(self, run_id: str) -> list[DowntimeEntry]:
        """The initial paper queue: every non-late entry. Late entries (E-004P) are visible to
        `find_matching` only, so the check-then-write step sees them but the agent never queues them."""
        with connect(self.path) as conn:
            return _entries(conn, "WHERE e.late = false", {})

    def get_entry(self, entry_id: str) -> DowntimeEntry | None:
        with connect(self.path) as conn:
            found = _entries(conn, "WHERE e.id = $id", {"id": entry_id})
        return found[0] if found else None

    def find_matching(self, patient_id: str, code: str, exclude_id: str) -> list[DowntimeEntry]:
        with connect(self.path) as conn:
            return _entries(
                conn,
                "WHERE p.id = $patient_id AND e.code = $code AND e.id <> $exclude_id",
                {"patient_id": patient_id, "code": code, "exclude_id": exclude_id},
            )

    # --- writes (MERGE on stable IDs, SET changing fields) -------------------------

    def record_step(self, run_id: str, step: str, status: str) -> None:
        with connect(self.path) as conn:
            conn.execute(
                """
                MERGE (r:Run {id: $run_id})
                MERGE (s:Step {id: $step_id})
                SET s.name = $step, s.status = $status
                MERGE (r)-[:HAS_STEP]->(s)
                """,
                {"run_id": run_id, "step_id": step_id(run_id, step), "step": step, "status": status},
            )

    def record_decision(self, result: ReconcileResult) -> None:
        with connect(self.path) as conn:
            conn.execute(
                """
                MERGE (r:Run {id: $run_id})
                MERGE (d:Decision {id: $decision_id})
                SET d.outcome = $outcome, d.rule = $rule, d.reason = $reason,
                    d.matched_record_id = $matched_record_id
                MERGE (r)-[:MADE]->(d)
                MERGE (e:DowntimeEntry {id: $entry_id})
                MERGE (d)-[:ABOUT]->(e)
                """,
                result.model_dump(mode="json"),
            )

    def record_write(self, result: WriteResult) -> None:
        params = result.model_dump(mode="json") | {
            "status": WRITE_STATUS[result.outcome],
            "decision_id": decision_id(result.run_id, result.entry_id),
        }
        with connect(self.path) as conn:
            conn.execute(
                """
                MERGE (w:EmrWrite {id: $write_key})
                SET w.status = $status, w.outcome = $outcome, w.source = 'agent',
                    w.emr_record_id = $emr_record_id, w.flag_id = $flag_id
                WITH w
                MERGE (e:DowntimeEntry {id: $entry_id})
                MERGE (w)-[:FROM_ENTRY]->(e)
                """,
                params,
            )
            conn.execute(
                "MATCH (d:Decision {id: $decision_id}) MATCH (w:EmrWrite {id: $write_key}) MERGE (d)-[:LED_TO]->(w)",
                params,
            )

    def record_flag(self, run_id: str, entry_id: str, kind: FlagKind, cited_entry_ids: Sequence[str]) -> str:
        """Flags start OPEN and are never auto-resolved; a replay keeps whatever status a clinician set."""
        fid = flag_id(run_id, entry_id)
        params = {
            "flag_id": fid,
            "kind": FlagKind(kind).value,
            "cited": sorted(set(cited_entry_ids) | {entry_id}),
            "decision_id": decision_id(run_id, entry_id),
        }
        with connect(self.path) as conn:
            conn.execute(
                "MERGE (f:Flag {id: $flag_id}) SET f.kind = $kind, f.status = coalesce(f.status, 'OPEN')", params
            )
            conn.execute(
                """
                UNWIND $cited AS cid
                MERGE (e:DowntimeEntry {id: cid})
                WITH e
                MATCH (f:Flag {id: $flag_id})
                MERGE (f)-[:CITES]->(e)
                """,
                params,
            )
            conn.execute(
                "MATCH (d:Decision {id: $decision_id}) MATCH (f:Flag {id: $flag_id}) MERGE (d)-[:LED_TO]->(f)", params
            )
        return fid
