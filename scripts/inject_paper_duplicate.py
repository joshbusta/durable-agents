"""Add the late paper duplicate E-004P to $RELATE_PATH while the app is down.

Usage: RELATE_PATH=data/memory.devin.rl APP_PORT=8101 uv run python scripts/inject_paper_duplicate.py [ENTRY_ID]
Refuses to run if something answers on localhost:$APP_PORT: Relate allows one writer per file.
Variables not already set are read from ./.env (as cc keeps them there).
"""

import os
import socket
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from dotenv import load_dotenv

from src.graph.conn import relate_path
from src.paper_entries import add_late_entry


def app_is_up(port: int) -> bool:
    with socket.socket() as s:
        s.settimeout(0.5)
        return s.connect_ex(("127.0.0.1", port)) == 0


def main(argv: list[str]) -> int:
    load_dotenv(Path.cwd() / ".env", override=False)
    entry_id = argv[1] if len(argv) > 1 else "E-004P"
    port = int(os.environ.get("APP_PORT", "8000"))
    if app_is_up(port):
        print(f"refusing: the app is answering on localhost:{port}; stop it first (one writer per .rl file)")
        return 2
    try:
        added = add_late_entry(entry_id)
    except ValueError as exc:
        print(f"refusing: {exc}")
        return 2
    print(f"{entry_id} {'added to' if added else 'already in'} {relate_path()}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
