# Durable EMR downtime reconciliation

When an EMR (electronic medical record) system goes down, nurses chart medications, orders and vitals on paper.
After recovery someone has to type it all back in, and a crash halfway through is the worst moment: re-running from
the start costs money again and risks writing the same medication twice. This agent reconciles the paper queue
against the EMR as a **durable workflow**. We kill it mid-write, add a second paper copy of an entry while it is
down, and restart it with the same run ID: the finished steps replay from history instead of running again, only
the interrupted step re-runs, and that step re-checks the EMR and the paper log before writing, so the late
duplicate is **flagged for a clinician instead of written twice**. All patients are synthetic; the agent does
administrative reconciliation only and never makes a clinical judgment.

## The idea: resume, then check before every write

1. **Resume.** Every LLM call and every tool call is a Dapr workflow activity, checkpointed in Diagrid Catalyst.
   After a crash, restarting with the same instance ID replays completed activities from history (no new LLM call,
   no new side effect) and re-runs only the one that was interrupted.
2. **Check before every write.** The re-run step must not trust anything it saw before the crash. `write_entry`
   looks up its deterministic `write_key` (`<run_id>:write:<entry_id>`): if the EMR already has it, it returns the
   recorded result. Otherwise it re-reads the EMR and the downtime log with plain rules (no LLM) right before
   writing. A paper duplicate that appeared during the outage, like `E-004P` for `E-004`, becomes an open
   `DUPLICATE` flag citing both entries, and nothing is written.

The result reads like this in the provenance report:

```text
E-004 | FLAGGED | DUPLICATE | cites E-004, E-004P | decision STILL_NEEDED | not yet approved
```

## How the four sponsor tools are used, and why

| Tool | What it does here | Why |
|---|---|---|
| **CrewAI** | One agent with four `@tool`s: `load_queue`, `fetch_emr_state`, `reconcile_entry`, `write_entry` (`src/agent.py`, `src/tools/`). | The agent decides the order of work; the tools hold all side effects and rules, so they can be made idempotent. |
| **Diagrid / Dapr Workflows** | `DaprWorkflowAgentRunner` (`diagrid.agent.crewai`) turns each LLM and tool call into a durable activity; workflow history lives in Diagrid Catalyst (`src/app.py`). | This is the "resume" half: crash recovery without re-paying for finished work. Activity payloads carry opaque IDs only (see below). |
| **Relate by Neo4j** | Embedded graph DB holding the synthetic chart, the paper downtime log, every decision, EMR write and flag, and the provenance between them (`src/graph/`). All writes `MERGE` on stable IDs. | The "check" half needs fresh, local state to re-read before each write, and the provenance graph shows *why* each write happened or was blocked. `make verify-graph` proves there are no duplicates after a crash. |
| **Nasiko** | Tracing and token accounting for the agent's LLM calls. An A2A adapter (`nasiko/a2a_server.py`) exposes the agent to Nasiko and records each run's inbound W3C `traceparent` so the LLM proxy can forward it to Nasiko's gateway. | Judges should be able to see the pre-crash and post-restart calls, with tokens per call, in a tool we did not write. Integration status: in progress (T-09). |

Supporting pieces we built: a JSON-file **mock EMR** with `up` / `down` / `flaky` modes (`src/emr_mock.py`), pure
**rules** (`src/rules.py`), an OpenAI-compatible **LLM proxy** that writes one ledger line per call that actually
executes (`src/llm_ledger/`), a **naive baseline** that runs the same scenario without durability, and a
**dashboard** with chaos buttons, run status, tokens and provenance (`make dashboard`).

## What we claim, and the evidence

- **No completed call is re-billed; only the interrupted call re-runs.** Not "zero duplicated tokens": the
  interrupted call is paid for twice.
- **Each needed entry is written to the EMR exactly once**, even when the crash lands inside `write_entry`.
- **A paper duplicate added during the outage is flagged, not written.**

Evidence is the LLM-call ledger, not the framework's own counters (the Diagrid runner discards `usage`):

```bash
make baseline RUN_ID=<run id>          # the same scenario without durability, killed at the same point, restarted from zero
make token-report ARGS="--run-id <run id>"
# Durable resume: X calls / Y tokens / $Z. Naive restart: ... Saved: N tokens ($M, P%).
```

The report counts a call as re-run when the same prompt hash appears under two process boots. Live crash test
`cc-emr-7` (gpt-4o-mini, killed while LLM call #3 was in flight): 3 calls before the crash, 3 after, exactly 1
re-run. Demo-day numbers come from the live run, not from estimates.

## Synthetic data, and what this is not

Workflow history is stored in Diagrid Catalyst (cloud), so tool inputs and outputs carry **opaque IDs only**
(`P-003`, `E-004`, `write_key`, decision outcomes). Medication, dose and notes stay in the local Relate graph and
mock EMR, and tools look them up by ID. This keeps clinical-looking detail out of activity payloads. It is **not a
HIPAA or other compliance claim**: the project uses about five hand-written synthetic patients only, never real or
"de-identified" data, and nothing talks to a real clinical system. Every conflict is flagged for a clinician and
never auto-resolved.

## Quickstart

Requirements: Python 3.11-3.13, [uv](https://docs.astral.sh/uv/). The live run also needs a
[Diagrid account](https://catalyst.diagrid.io/) with the [Diagrid CLI](https://docs.diagrid.io/getting-started/install-cli),
and an OpenAI key.

Offline (no accounts, no keys; the LLM is a deterministic mock):

```bash
uv sync
make check                                                                     # lint + unit tests
RELATE_PATH=data/memory.local.rl make seed && RELATE_PATH=data/memory.local.rl make verify-graph
make token-report ARGS="--ledger tests/fixtures/ledger_sample.jsonl --baseline-dir tests/fixtures"  # fixture numbers
```

Live crash demo (each in its own terminal; values are the defaults in `.env.example`):

```bash
cp .env.example .env              # set OPENAI_API_KEY, LLM_BASE_URL=http://localhost:8011/v1, LLM_MODE=live (or mock: free)
uv run diagrid login
make llm-proxy                    # LLM proxy + ledger on :8011
make seed
CRASH_AT=write_entry:E-004 make run                         # worker on :8001 under Diagrid
make dashboard ARGS="--run-id cc-emr-1"                     # http://localhost:8021

curl -s -X POST localhost:8001/crash/run -H 'Content-Type: application/json' \
  -d '{"id":"cc-emr-1","kill_after_seconds":5}'             # the worker kills itself inside write_entry(E-004)
uv run python scripts/inject_paper_duplicate.py            # while the worker is down: add E-004P
CRASH_AT=write_entry:E-004 make run                         # restart; the run resumes by itself
curl -s -X POST localhost:8001/crash/run -H 'Content-Type: application/json' -d '{"id":"cc-emr-1"}'  # attach
curl -s 'localhost:8001/provenance?run_id=cc-emr-1'
make baseline RUN_ID=cc-emr-1 && make token-report ARGS="--run-id cc-emr-1"
make verify-graph
```

Use a fresh run ID for each new run: a finished ID can only be attached to. The scripted 3-act demo, with
fallbacks and a pre-demo checklist, is in `docs/DEMO.md`; how it works is in `docs/ARCHITECTURE.md`.

## Credit

Built from Diagrid's CrewAI agent quickstart
([`diagridio/catalyst-quickstarts`](https://github.com/diagridio/catalyst-quickstarts), `agents/crewai`, the
"Venue Scout" agent and its crash-recovery test). The unchanged quickstart files `main.py`, `crash_test.py` and
`dev-crash-test.yaml` are kept as the baseline crash-test reference (`make l1-app`, `make crash-test`).
Built for Durable Agents Hack Day, Dec 11, 2026.
