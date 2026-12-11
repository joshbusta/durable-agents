"""Fail (exit 1) on duplicate nodes or relationships in $RELATE_PATH."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.graph.conn import connect, relate_path
from src.graph.queries import duplicate_report


def main() -> int:
    if not Path(relate_path()).exists():
        print(f"verify-graph: {relate_path()} does not exist (run `make seed`)")
        return 1
    with connect() as conn:
        report = duplicate_report(conn)
    print(f"verify-graph: {relate_path()}")
    print(f"{'kind':<5} {'name':<22} {'total':>6} {'distinct':>9} {'dupes':>6}")
    for r in report:
        print(f"{r['kind']:<5} {r['name']:<22} {r['total']:>6} {r['distinct']:>9} {r['dupes']:>6}")
    bad = [r for r in report if r["dupes"]]
    print("FAIL: duplicates found" if bad else "OK: 0 duplicates")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
