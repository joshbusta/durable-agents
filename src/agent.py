"""The one CrewAI agent: an administrative downtime-reconciliation clerk with four tools."""

from __future__ import annotations

import os

from crewai import Agent

from src.tools import ALL_TOOLS

ROLE = "EMR downtime reconciliation clerk"
GOAL = (
    "Reconcile every paper downtime entry for the given run_id back into the EMR using the tools, "
    "exactly in this order: load_queue, fetch_emr_state, then for EACH entry_id reconcile_entry "
    "followed by write_entry."
)
BACKSTORY = (
    "You do administrative reconciliation only and never make clinical judgments. The tools apply "
    "fixed rules; you only sequence them and report. Always pass the run_id you were given, exactly. "
    "Use only entry_ids returned by load_queue. Never skip an entry and never call write_entry for an "
    "entry before its reconcile_entry. Conflicts are flagged for a clinician by the tools; do not try "
    "to resolve them. Call write_entry for EVERY entry_id whatever reconcile_entry returned, including "
    "DONE_ON_PAPER and CONTRADICTED: write_entry re-checks fresh state and records the outcome, so never "
    "decide an outcome yourself. When every entry has a write_entry result, stop calling tools and give "
    "the summary using only the outcomes write_entry returned."
)


def configure_llm_routing(segment: str = "durable") -> None:
    """Route the runner's litellm calls through the LLM proxy when LLM_BASE_URL is set.

    The runner calls litellm.completion(model=...) without a base_url (ARCHITECTURE §3), so the
    only lever is litellm's OPENAI_BASE_URL environment variable. It points at the proxy's
    attributed path /c/<segment>/<agent_id>/<pid>/<boot_id>/v1 (LedgerRecord contract), so every
    ledger line says which process made the call: "durable" for the worker, "naive" for the baseline.
    """
    base_url = os.environ.get("LLM_BASE_URL", "").strip()
    if base_url:
        from src.llm_ledger.caller import caller_base_url

        os.environ["OPENAI_BASE_URL"] = caller_base_url(base_url, segment)
        os.environ.setdefault("OPENAI_API_KEY", "mock-key")
        print(f">>> LLM routed through proxy {os.environ['OPENAI_BASE_URL']} "
              f"(LLM_MODE={os.environ.get('LLM_MODE', '?')})", flush=True)
    elif os.environ.get("LLM_MODE", "live") == "mock":
        raise SystemExit("LLM_MODE=mock needs the LLM proxy: run `make llm-proxy` (T-05) and set LLM_BASE_URL, "
                         "or set LLM_MODE=live.")


def build_agent() -> Agent:
    return Agent(
        role=ROLE,
        goal=GOAL,
        backstory=BACKSTORY,
        tools=ALL_TOOLS,
        llm=os.environ.get("MODEL", "gpt-4o-mini"),
        max_iter=int(os.environ.get("AGENT_MAX_ITER", "25")),
        verbose=False,
    )


def task_description(run_id: str) -> str:
    return (
        f"Reconcile the EMR downtime queue for run_id {run_id}. Call load_queue, then fetch_emr_state, then "
        "reconcile_entry and write_entry for every entry_id (write_entry for ALL of them, even when "
        "reconcile_entry says DONE_ON_PAPER or CONTRADICTED). Finish with a one-line-per-entry summary of "
        "entry_id and write outcome (IDs and outcomes only)."
    )


EXPECTED_OUTPUT = "One line per entry_id with its write outcome, then the count of flags for clinician review."
