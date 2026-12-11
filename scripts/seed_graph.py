"""Seed $RELATE_PATH from src/fixtures.py. Idempotent: run it as often as you like."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.graph.conn import connect, relate_path, rows
from src.graph.seed import seed


def main() -> int:
    with connect() as conn:
        seed(conn)
        counts = rows(conn, "MATCH (n) UNWIND labels(n) AS label RETURN label, count(*) AS n ORDER BY label")
    print(f"seeded {relate_path()}: " + ", ".join(f"{c['label']}={c['n']}" for c in counts))
    return 0


if __name__ == "__main__":
    sys.exit(main())
