"""Read-only graph queries: provenance (ARCHITECTURE §6) and the duplicate check behind `make verify-graph`."""

from __future__ import annotations

import relate

from src.graph.conn import rows

PROVENANCE = """
MATCH (w:EmrWrite)-[:FROM_ENTRY]->(e:DowntimeEntry)
WHERE $run_id IS NULL OR w.id STARTS WITH $run_id + ':write:'
OPTIONAL MATCH (d:Decision)-[:LED_TO]->(w)
OPTIONAL MATCH (a:Approval)-[:APPROVES]->(w)
RETURN w.id AS write_key, w.status AS status, w.source AS written_by,
       e.id AS entry, e.source AS entry_source,
       d.outcome AS decision, d.rule AS rule,
       coalesce(a.approver, 'not yet approved') AS approved_by
ORDER BY entry, write_key
"""

# Stable key per label; everything else is keyed by `id`.
NODE_KEYS: dict[str, str] = {"Medication": "code"}


def provenance(conn: relate.Connection, run_id: str | None = None) -> list[dict]:
    return rows(conn, PROVENANCE, {"run_id": run_id})


def duplicate_report(conn: relate.Connection) -> list[dict]:
    """One row per label and relationship type: `total` vs `distinct` keys (or (a, b) pairs).
    `dupes > 0` means a MERGE went wrong (or a node is missing its key)."""
    report = []
    labels = sorted(r["label"] for r in rows(conn, "CALL db.labels() YIELD label RETURN label"))
    for label in labels:
        key = NODE_KEYS.get(label, "id")
        r = rows(conn, f"MATCH (n:`{label}`) RETURN count(n) AS total, count(DISTINCT n.`{key}`) AS distinct")[0]
        report.append({"kind": "node", "name": f"{label}.{key}", **r, "dupes": r["total"] - r["distinct"]})
    types = sorted(
        r["relationshipType"]
        for r in rows(conn, "CALL db.relationshipTypes() YIELD relationshipType RETURN relationshipType")
    )
    for rel in types:
        r = rows(
            conn,
            f"MATCH (a)-[r:`{rel}`]->(b) RETURN count(r) AS total, count(DISTINCT [elementId(a), elementId(b)]) AS distinct",
        )[0]
        report.append({"kind": "rel", "name": rel, **r, "dupes": r["total"] - r["distinct"]})
    return report
