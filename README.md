<div align="center">

# ChartOnce

*Durable EMR downtime reconciliation*

**A durable agent that types paper downtime records back into a mock EMR exactly once:<br/>
killed mid-run, it resumes without re-paying for finished work and flags late duplicates for a clinician.**

![Python 3.11-3.13](https://img.shields.io/badge/python-3.11--3.13-3776AB?logo=python&logoColor=white)
![CrewAI](https://img.shields.io/badge/CrewAI-agent-FF5A50)
![Diagrid / Dapr Workflows](https://img.shields.io/badge/Diagrid%20%2F%20Dapr-workflows-0D2192?logo=dapr&logoColor=white)
![Relate by Neo4j](https://img.shields.io/badge/Relate%20by%20Neo4j-graph-4581C3?logo=neo4j&logoColor=white)
![Nasiko](https://img.shields.io/badge/Nasiko-tracing-6E40C9)
![Synthetic data only](https://img.shields.io/badge/data-synthetic%20only-2EA44F)
![make check: 297 passed](https://img.shields.io/badge/make%20check-297%20passed-brightgreen)

</div>

When an EMR (electronic medical record) system goes down, nurses chart medications, orders and vitals on paper.
After recovery someone has to type it all back in, and a crash halfway through is the worst moment: re-running from
the start costs money again and risks writing the same medication twice. This agent reconciles the paper queue
against the EMR as a **durable workflow**. We kill it mid-write, add a second paper copy of an entry while it is
down, and restart it with the same run ID: the finished steps replay from history instead of running again, only
the interrupted step re-runs, and that step re-checks the EMR and the paper log before writing, so the late
duplicate is **flagged for a clinician instead of written twice**. All patients are synthetic; the agent does
administrative reconciliation only and never makes a clinical judgment.

> [!NOTE]
> **Results at a glance**: live crash run `cc-emr-31` on gpt-4o-mini ([details](#measured-live-crash-run-cc-emr-31)).
> - **41.8% fewer tokens** than a naive restart: 6,903 vs 11,860 (4,957 saved, $0.0009).
> - **0 completed LLM calls re-billed**: the 4 calls finished before the crash were replayed from workflow history.
> - **0 duplicates**: E-004 was flagged as a duplicate of E-004P, not written twice, and `make verify-graph` found
>   0 duplicate nodes or relationships.

**Contents:**
[The idea](#the-idea-resume-then-check-before-every-write) ·
[Architecture](#architecture) ·
[Sponsor tools](#how-the-four-sponsor-tools-are-used-and-why) ·
[Claims and evidence](#what-we-claim-and-the-evidence) ·
[Synthetic data and limits](#synthetic-data-and-what-this-is-not) ·
[Quickstart](#quickstart) ·
[Credit](#credit)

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

## Architecture

```mermaid
flowchart LR
    dash["Dashboard<br/>chaos buttons, tokens, provenance"]
    nasiko["Nasiko<br/>A2A adapter, LLM gateway traces"]
    subgraph worker["Worker process"]
        api["Worker HTTP API"]
        runner["DaprWorkflowAgentRunner"]
        agent["CrewAI agent"]
        tools["4 tools<br/>load_queue, fetch_emr_state,<br/>reconcile_entry, write_entry"]
        rules["rules.py<br/>plain rules, no LLM"]
    end
    catalyst[("Diagrid Catalyst<br/>workflow history")]
    proxy["LLM proxy + ledger<br/>one line per executed call"]
    openai["OpenAI gpt-4o-mini"]
    relate[("Relate graph<br/>chart, paper log, decisions,<br/>writes, flags")]
    emr[("Mock EMR<br/>JSON file")]

    dash -->|HTTP| api
    nasiko -.->|"run, status, report"| api
    api --> runner
    runner -->|"each LLM and tool call is an activity"| catalyst
    runner --> agent
    agent --> tools
    agent -->|LLM calls| proxy
    proxy --> openai
    tools --> rules
    tools -->|"MERGE on stable IDs"| relate
    tools -->|"check-then-write"| emr
```

The crash demo, step by step (`CRASH_AT=write_entry:E-004`):

```mermaid
sequenceDiagram
    autonumber
    actor Op as Operator
    participant W as Worker (CrewAI + Dapr runner)
    participant C as Diagrid Catalyst
    participant G as Relate graph
    participant E as Mock EMR
    Op->>W: Start run (run ID cc-emr-31)
    W->>C: Checkpoint each finished LLM and tool call
    W->>E: write_entry E-001 to E-003, checking before each write
    Note over W: write_entry(E-004) starts, nothing written yet
    Op->>W: Kill worker
    Op->>G: Add paper entry E-004P while the worker is down
    Op->>W: Restart with the same run ID
    C-->>W: Replay finished activities from history (no new LLM calls)
    W->>G: Re-run write_entry(E-004): re-read the paper log
    W->>E: Re-read the EMR
    G-->>W: E-004P is a second paper copy of E-004
    W->>G: MERGE Flag DUPLICATE citing E-004 and E-004P
    Note over W,E: E-004 is not written. The flag waits for a clinician.
```

![Dashboard: run status, tokens durable vs naive, provenance](docs/img/dashboard.png)

*Dashboard layout, shot over the test fixtures (fake worker): its numbers are sample data, not a measured run.
The measured numbers are in [Measured: live crash run `cc-emr-31`](#measured-live-crash-run-cc-emr-31).*

The full design, including the execution flow and the idempotency rules, is in
[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## How the four sponsor tools are used, and why

| Tool | What it does here | Why |
|---|---|---|
| **CrewAI** | One agent (gpt-4o-mini) with four `@tool`s: `load_queue`, `fetch_emr_state`, `reconcile_entry`, `write_entry` (`src/agent.py`, `src/tools/`). | The agent decides the order of work; the tools hold all side effects and rules, so they can be made idempotent. |
| **Diagrid / Dapr Workflows** | `DaprWorkflowAgentRunner` (`diagrid.agent.crewai`) turns each LLM and tool call into a durable activity; workflow history lives in Diagrid Catalyst (`src/app.py`). Locally it runs under `diagrid dev run`. The same worker also runs with only Catalyst's endpoints and an API token, with no local CLI or sidecar (crash test `cc-emr-9`), and that is how the Nasiko container connects. | This is the "resume" half: crash recovery without re-paying for finished work. Activity payloads carry opaque IDs only (see below). |
| **Relate by Neo4j** | Embedded graph DB holding the synthetic chart, the paper downtime log, every decision, EMR write and flag, and the provenance between them (`src/graph/`). All writes `MERGE` on stable IDs. | The "check" half needs fresh, local state to re-read before each write, and the provenance graph shows *why* each write happened or was blocked. `make verify-graph` proves there are no duplicates after a crash. |
| **Nasiko** | Hosting and tracing for the agent's LLM calls. `nasiko/` packages the agent as an uploadable container (`Dockerfile`, `entrypoint.sh`; zip from `scripts/build_nasiko_zip.py`). An A2A adapter (`nasiko/a2a_server.py`) gives it an agent card and the chat commands `run / status / report <run id>`, and records each run's inbound W3C `traceparent`. When the container runs on Nasiko, the LLM proxy sends live calls to Nasiko's LLM gateway with that `traceparent`, so each call shows up in Nasiko's traces with its tokens. `scripts/publish_nasiko.py` is a fallback that publishes a run's ledger as one Nasiko flow. | Judges should be able to see the pre-crash and post-restart calls, with tokens per call, in a tool we did not write. **Status:** the container was uploaded to hosted Nasiko and started. A full traced crash run there was not completed: the free plan has no writable volume for the graph. The publisher has not been run against a live Nasiko. The token numbers below come from our own ledger. |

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

The report counts a call as re-run when the same prompt hash appears under two process boots.

### Measured: live crash run `cc-emr-31`

Setup:
- Model: gpt-4o-mini, live calls.
- The worker was killed inside `write_entry(E-004)`.
- While it was down, a second paper copy, `E-004P`, was added.
- It was restarted with the same run ID.

The naive baseline runs the same agent, tools and prompts without durability. It is killed at the same point
and restarted from zero (`make baseline RUN_ID=cc-emr-31`).

| | LLM calls | Tokens | Cost | Process boots |
|---|---|---|---|---|
| Durable resume | 5 | 6,903 | $0.0012 | 2 |
| Naive restart | 9 | 11,860 | $0.0021 | 2 |
| **Saved by resuming** | **4** | **4,957 (41.8%)** | **$0.0009** | |

- **Replayed, not re-billed.** The 4 LLM calls finished before the crash came back from workflow history after
  the restart and were not billed again. The crash landed inside a tool step, so in this run no LLM call was
  re-billed at all. The only work repeated was that `write_entry` step, which uses no tokens.
- **Written once, duplicate caught.** E-001 was written to the EMR once. E-004 was not written: the re-run step
  re-read the paper log, found E-004P and opened a `DUPLICATE` flag citing both entries.
- **The saving depends on where the crash lands.** The more work that finished before the crash, the more a naive
  restart pays for again. This is a 4-entry scenario, so the absolute numbers are small.

An earlier live crash test, `cc-emr-7`, was killed while LLM call #3 was in flight. It made 3 calls before the
crash and 3 after. Exactly 1 call was re-run: the interrupted one, paid for twice.

## Synthetic data, and what this is not

<details>
<summary>Opaque IDs in workflow history, synthetic data only, not a compliance claim</summary>

Workflow history is stored in Diagrid Catalyst (cloud), so tool inputs and outputs carry **opaque IDs only**
(`P-003`, `E-004`, `write_key`, decision outcomes). Medication, dose and notes stay in the local Relate graph and
mock EMR, and tools look them up by ID. This keeps clinical-looking detail out of activity payloads. It is **not a
HIPAA or other compliance claim**: the project uses about five hand-written synthetic patients only, never real or
"de-identified" data, and nothing talks to a real clinical system. Every conflict is flagged for a clinician and
never auto-resolved.

</details>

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

<details>
<summary>Live crash demo (Diagrid account and OpenAI key needed)</summary>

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

</details>

Use a fresh run ID for each new run: a finished ID can only be attached to. The scripted 3-act demo, with
fallbacks and a pre-demo checklist, is in [docs/DEMO.md](docs/DEMO.md); how it works is in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## Credit

Built from Diagrid's CrewAI agent quickstart
([`diagridio/catalyst-quickstarts`](https://github.com/diagridio/catalyst-quickstarts), `agents/crewai`, the
"Venue Scout" agent and its crash-recovery test). The unchanged quickstart files `main.py`, `crash_test.py` and
`dev-crash-test.yaml` are kept as the baseline crash-test reference (`make l1-app`, `make crash-test`).
Built for Durable Agents Hack Day, Dec 11, 2026.
