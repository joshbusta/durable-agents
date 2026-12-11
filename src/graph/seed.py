"""Idempotent seed of the synthetic chart + initial paper queue from src/fixtures.py.

Late entries (E-004P) are NOT seeded; T-12 adds them with `repo.upsert_entry`.
"""

from __future__ import annotations

import relate

from src import fixtures
from src.graph.repo import upsert_entry


def seed(conn: relate.Connection) -> None:
    conn.execute(
        "UNWIND $rows AS row MERGE (p:Patient {id: row.id}) "
        "SET p.display_name = row.display_name, p.synthetic_mrn = row.synthetic_mrn",
        {"rows": fixtures.PATIENTS},
    )
    conn.execute(
        "UNWIND $rows AS row MERGE (enc:Encounter {id: row.id}) SET enc.unit = row.unit "
        "WITH enc, row MATCH (p:Patient {id: row.patient_id}) MERGE (p)-[:HAS_ENCOUNTER]->(enc)",
        {"rows": fixtures.ENCOUNTERS},
    )
    conn.execute(
        "UNWIND $rows AS row MERGE (m:Medication {code: row.code}) SET m.name = row.name",
        {"rows": fixtures.MEDICATIONS},
    )
    conn.execute(
        "UNWIND $rows AS row MERGE (o:Order {id: row.id}) SET o.kind = row.kind, o.dose = row.dose "
        "WITH o, row MATCH (enc:Encounter {id: row.encounter_id}) MERGE (enc)-[:HAS_ORDER]->(o) "
        "WITH o, row MATCH (m:Medication {code: row.code}) MERGE (o)-[:FOR_MED]->(m)",
        {"rows": fixtures.ORDERS},
    )
    for entry in fixtures.DOWNTIME_QUEUE:
        upsert_entry(conn, entry)
