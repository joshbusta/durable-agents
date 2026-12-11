"""The agent's four CrewAI tools, in the order the agent should call them."""

from src.tools.fetch_emr_state import fetch_emr_state
from src.tools.load_queue import load_queue
from src.tools.reconcile_entry import reconcile_entry
from src.tools.write_entry import write_entry

ALL_TOOLS = [load_queue, fetch_emr_state, reconcile_entry, write_entry]

__all__ = ["ALL_TOOLS", "fetch_emr_state", "load_queue", "reconcile_entry", "write_entry"]
