# Architecture: ChartOnce, the durable EMR downtime reconciliation agent

This is the living description of how the system works **right now** and where it is heading. Update it **on `main`, right after** the PR that changes behavior, interfaces or layout is merged (AGENTS.md rule 5). PR branches never edit this file. The changelog lives in `docs/changes/`, one file per PR (rule 10). Mark each item **[built]**, **[in progress]** or **[planned]**.

## 1. One-paragraph summary

During an EMR outage, staff record medications, orders and vitals on paper. Afterwards a reconciliation run starts as a durable workflow with a fixed instance ID (demo: `emr-42`). One CrewAI agent wrapped by Diagrid's `DaprWorkflowAgentRunner` loads the queue of paper `DowntimeEntry` records, fetches the current state of a **mock** EMR, and classifies each entry with plain rules as `STILL_NEEDED`, `DONE_ON_PAPER` or `CONTRADICTED`. It then writes each still-needed entry back to the EMR exactly once, using check-then-write keyed by a deterministic `write_key`, and flags every conflict for a clinician. Every LLM call and tool call is a Dapr activity checkpointed to Diagrid Catalyst, so after a crash, finished calls are replayed from history and only the interrupted call runs again. Relate holds the synthetic chart, the downtime log and the provenance/idempotency ledger. Nasiko and an LLM-call ledger record the traces and token use that prove it. All data is synthetic. The agent does administrative reconciliation only.

## 2. Components

| Component | Role | Status |
|---|---|---|
| CrewAI `Agent` + 4 `@tool`s (`src/agent.py`, `src/tools/`) | `load_queue`, `fetch_emr_state`, `reconcile_entry`, `write_entry` | [built] on the real `MockEmr` + `src.rules` + `RelateDowntimeLog` (T-07); crash test green with exactly-once writes and a clean graph (`cc-emr-4`, tag `l3-green`) |
| `DaprWorkflowAgentRunner` (`diagrid.agent.crewai`, package `diagrid[crewai]==0.5.0`) | Turns each LLM/tool call into a durable activity | [built] `src/app.py`, app ID `emr-reconciler`; crash test green (`cc-emr-1`) |
| Diagrid Catalyst | Stores workflow history in the cloud (code, graph and EMR stay local) | [built] project `durable-agents`, agents `venue-scout` (L1) and `emr-reconciler` |
| Relate (`relate-db`, file at `$RELATE_PATH`) | Synthetic chart + downtime log + decisions, writes, flags (provenance) + idempotency ledger | [built] `src/graph/` (T-06): `RelateDowntimeLog`, seed, provenance, `make verify-graph`; the tools' downtime log since T-07 phase 2 (`$RELATE_PATH`, default `data/memory.<AGENT_ID>.rl`; seed before a run) |
| Mock EMR (`src/emr_mock.py`, JSON file at `$EMR_PATH`) | The "external system" we write to. Mode switch `up` / `down` / `flaky` (flaky = first 2 calls fail, then succeed) | [built] T-03; wired into tools in T-07 |
| Rules (`src/rules.py`) | Pure functions: `reconcile()` and `check_before_write()`. No LLM, zero tokens | [built] T-03; wired into tools in T-07 |
| LLM proxy + ledger (`src/llm_ledger/`) | OpenAI-compatible endpoint. `LLM_MODE=mock`: scripted, deterministic, free. `live`: passes through to OpenAI. Writes one JSONL line per call that **actually executes**, so replayed calls never appear | [built] T-05, T-05b (PR #15): `make llm-proxy` on `$LLM_PROXY_PORT`. Callers use `POST /c/<segment>/<agent_id>/<pid>/<boot_id>/v1/chat/completions` (`src/llm_ledger/caller.py`; plain `/v1` returns 400), built by `configure_llm_routing(segment)` from `LLM_BASE_URL` with a random per-process `boot_id` (worker `durable`, baseline `naive`). Each line is a `LedgerRecord` (`src/contracts.py`): `ts, run_id, agent_id, pid, boot_id, segment, mode, model, prompt_hash, prompt_tokens, completion_tokens, usd`; `run_id` = first run ID in the messages, `usd` from `PRICE_IN/OUT_PER_MTOK` (live only). **Re-run = the same `prompt_hash` under two `boot_id`s.** `/ledger/mark` is a no-op. Chaos knob `LLM_SLOW_CALL`/`LLM_SLOW_SECONDS` holds the n-th call of a run once. Live crash test `cc-emr-7`: 3 calls boot A, 3 boot B, exactly 1 re-run hash |
| Nasiko container (`nasiko/Dockerfile`, `nasiko/entrypoint.sh`, `nasiko/platform_ingress.py`, `scripts/build_nasiko_zip.py`) | Runs worker + LLM proxy + A2A adapter as one uploaded Nasiko agent; live LLM calls go to Nasiko's gateway with the run's `traceparent` | [built] T-09 (PR #28; base in #22). Catalyst via `DAPR_GRPC_ENDPOINT`/`DAPR_HTTP_ENDPOINT`/`DAPR_API_TOKEN` only (no CLI; `cc-emr-9`). `A2A_AUTH=platform`: the ingress on `$PORT` is the auth (POST needs Nasiko's `x-user-id`, card public) in front of the adapter on 127.0.0.1:8002. Proxy: `LLM_UPSTREAM_BASE_URL` ← `OPENAI_BASE_URL`, `TRACEPARENT_REGISTRY` header injection, holds a call on 403 until a fresh header arrives. Free plan: no writable volume, read-only FS incl. `/tmp`, so `HOME`/`TMPDIR`/`WORKSPACE`/registry go to `/dev/shm` and `KILL_WORKER_AT_HELD_CALL=1` kills only the worker process (never Stop/Start/Restart). Uploaded and started on hosted Nasiko; no full traced crash run there yet (details: `nasiko/README.md`) |
| A2A adapter (`nasiko/a2a_server.py`, `nasiko/AgentCard.json`) | Nasiko's entry point: A2A JSON-RPC in front of the worker's §5b API | [built] T-22 (PR #19): `uv run python nasiko/a2a_server.py [--host] [--port] [--worker $WORKER_URL]` (`A2A_PORT` 8000, demo 8030). Card at `/.well-known/agent-card.json` (public, version 0.1.0, declares HTTP bearer); `POST /` JSON-RPC `message/send` (A2A 0.3) / `SendMessage` (1.0). "run <id>" → `POST /crash/run`, waiting up to `A2A_RUN_WAIT_SECONDS` (120) by polling `GET /runs/<id>` every 2 s, also through a worker restart, then "still running, ask again"; "status <id>" → `GET /runs/{id}`; "report <id>" → `GET /tokens` + `GET /provenance`. Only `nasiko-emr-<n>` IDs (worker accepts them from T-25); only those 4 worker endpoints, never chaos ones. With `A2A_TOKEN` set, `POST /` needs `Authorization: Bearer $A2A_TOKEN`; startup is refused (exit 2) on a non-loopback host or `TUNNEL=1` without it. `A2A_MAX_RUNS_PER_HOUR` (10) new runs, re-attach free. Writes the inbound `traceparent`/`tracestate` per run to `$TRACEPARENT_REGISTRY` (default `data/traceparents.json`, `{run_id: {traceparent, tracestate, updated_at}}`, atomic), which cc's proxy forwards to Nasiko's gateway. In the Nasiko container it stays on loopback behind cc's `nasiko/platform_ingress.py` (folding the ingress in is post-event); needs live check by cc |
| Plan B Nasiko publisher (`scripts/publish_nasiko.py`, `src/nasiko_publish.py`) | Fallback if the T-09 deploy isn't used: after a run, its ledger as one Nasiko flow | [built] T-26 (PR #23): `NASIKO_URL=… NASIKO_TOKEN=… uv run python scripts/publish_nasiko.py --run-id <id> [--ledger PATH] [--dry-run]`. Flows API under `$NASIKO_URL/api`: `GET /flows/{id}` (exists?), `POST /flows` {flow_id `durable-agents-<run_id>`, title, session_id run_id}, one `POST /flows/{id}/steps` per **durable** LedgerRecord in ts order (agent_name `llm:<model>`, depth = boot index, input_summary `done · boot <n> · hash <12> · <p>/<c> tok · $<usd>[ · RE-RUN]`, T-26b), `POST /flows/{id}/complete` with totals from `token_report.side()`. Re-run flag from `token_report.annotate()` (same rule as the report). Finished flow → skipped; half-published `running` flow → missing steps appended. Bearer from env only, never printed; `--dry-run` sends nothing. Steps stay `running` in Nasiko's data (the API has no step-status route), hence the `done ·` prefix and the completed flow. Token source: human decision; not checked live |
| Pre-demo check (`make preflight`, `scripts/preflight.py`) | Read-only go/no-go before the demo | [built] T-27 (PR #24): one PASS/FAIL line per check, exit 1 if any fails: worker `/health` (1 s), proxy `/health`, `data/llm_calls.jsonl` writable (FAIL if the proxy reports another ledger), graph seeded (worker down: `relate.connect(read_only=True)`, Patient and Order > 0; worker up: file present only), EMR mode = up (worker `GET /emr/mode`, else `data/emr_mode.demo`), `GET /runs/emr-42` = `NOT_FOUND`, dashboard `/`, `$NASIKO_URL` answers. GET only, demo defaults, `.env` not read |
| Baseline + token report scripts | Same scenario without Diagrid, restarted from zero, for the durable-vs-naive comparison | [built] T-10, T-10b: `make baseline RUN_ID=<the durable run ID>` (`scripts/baseline_run.py`: the runner's own `call_llm_activity`/`execute_tool_activity` in a plain loop, no Dapr; its own seeded files under `--data-dir data/naive`, refusing the worker's; each child is one boot via `configure_llm_routing(segment="naive")`, run 1 killed at `CRASH_AT`, run 2 from zero); `make token-report ARGS="--run-id …"` over `src.token_report.summarize` (re-run = hash already seen under an earlier boot_id, replayed = first-boot hash never seen again). T-10c: one baseline per run ID, enforced: a 2nd `make baseline` for a run with naive lines exits 3 ("baseline already recorded for <run_id>; use --replace to discard it and re-run"); `ARGS=--replace` starts a new attempt, ledger stays append-only. Children use boot_id `naive_boot_id(attempt, n)` = `<attempt>__r<n>`, from which `LedgerRecord.baseline_attempt` (optional) is derived. Only after run 2 exits 0 the baseline writes the **done-marker** `<data-dir>/baseline_done/<run_id>.<attempt>.json` atomically (temp + fsync + rename): `{run_id, baseline_attempt, finished_at, ledger_records, final_answer_sha256}`; `<data-dir>` = `--data-dir`, else `$BASELINE_DATA_DIR`, else `data/naive` (the report reads the same place). The report's naive side = the latest attempt (by `finished_at`) whose marker's `ledger_records` equals its ledger line count; others print "incomplete attempt <id> ignored" or superseded; none → "no complete baseline for <run_id>" and no savings; `src/llm_ledger/report.py` is superseded; needs crash test by cc |
| Worker HTTP API (`src/worker_api.py`, mounted in `src/app.py`) | Every demo action and read model as an endpoint on the worker (§5b) | [built] T-17 (PR #12). Live: 233/233 polls OK during a crash run |
| Dashboard (`scripts/dashboard.py`, `src/dashboard/`) | Separate process on `$CHAOS_PORT`, HTTP only. Chaos buttons, run status, tokens durable vs naive, provenance table; shows "worker down" when the worker is unreachable | [built] T-15: `make dashboard ARGS="--run-id <id> [--worker URL] [--supervisor URL]"` (worker default `localhost:$APP_PORT`; demo needs `--worker http://localhost:8000`). One poll `GET /api/state` (worker liveness: `/health` failing or >1s = down; last-known panels marked stale; button enablement); chaos buttons `POST /api/{run,kill,emr-mode,paper-entry,approve,worker/restart}`, cross-origin POSTs refused; E-004P via worker → supervisor → script hint; "worker heartbeat" EKG; T-33 look: dark theme, worker up/down pill, stale panels greyed, token number cards (durable / naive / saved %), FLAGGED provenance row highlighted with cited entries as chips; T-35: app name ChartOnce in tab title/favicon, header and worker-down banner; screenshot `docs/img/dashboard.png` (1280×720); needs live smoke by cc (T-16) |
| Supervisor (`scripts/supervisor.py`) | Optional, always-alive process on `$SUPERVISOR_PORT`. Starts/restarts the worker, and owns the actions that must happen while the worker is down (adding a late paper entry) | **CUT** (human, 13:55 / 14:12): not built. E-004P while the worker is down = the T-12 script (`scripts/inject_paper_duplicate.py`), which the dashboard shows as its hint |

## 3. Verified facts about the tools (checked Dec 11)

- `DaprWorkflowAgentRunner(agent=..., name=..., state_store=..., max_iterations=...)` wraps a **single CrewAI `Agent`, not a `Crew`**. Each LLM call and each tool execution becomes a durable activity. **Design: one agent with several tools.**
- The CrewAI runner has **no built-in human-approval or external-event hook**. Approval needs a custom Dapr workflow using `ctx.wait_for_external_event(...)` (pattern reference: `catalyst-quickstarts/workflow/python`; Diagrid's HolmesGPT runner also has durable approvals). This is a later-layer task (T-14) pending mentor question Q2.
- The runner's activity **retry policy is hard-coded**: 3 attempts, 1s first interval, backoff 2.0, max 30s. Outages longer than about 3s make the activity fail. The demo shows retries with a dependency that fails twice and then succeeds (`EMR_MODE=flaky`). The long outage in the demo is the **killed worker**, not a long retry.
- On restart the orchestrator replays deterministically and **cannot detect that it crashed**. So there is no "re-verify after resume" step. Instead, **every side-effecting tool re-checks current state immediately before acting** (check-then-write, keyed by a deterministic idempotency key), with plain rules, not an LLM, so it costs zero tokens. The interrupted or not-yet-run tool therefore always sees fresh state.
- The quickstart's crash demo (`crash_test.py`, from `diagridio/catalyst-quickstarts/agents/crewai`): `POST /crash/run` with `{id, prompt, kill_after_seconds}`. Resending the same ID attaches to the existing run (200 = result, 202 = try again). `POST /crash/kill` does `os._exit(1)`. `CRASH_DELAY_SECONDS` sets the slow step's length. The slow tool is second, so the crash lands between two known points.
- `dapr-ext-workflow` (`DaprWorkflowClient`) comes in as a dependency of `diagrid` 0.5.0 and is what makes attach-by-ID possible.
- **Runner internals (read from `diagrid/agent/crewai/{runner,workflow}.py` 0.5.0, Dec 11):**
  - The LLM activity calls `litellm.completion(model=<agent.llm as str>, messages, tools)` with **no `base_url`**. A `base_url` on a CrewAI `LLM` is ignored. To route through our proxy, set `OPENAI_BASE_URL` in the app's environment (the app copies `LLM_BASE_URL` into it).
  - Requests are OpenAI chat completions with **native `tools`**: a system prompt built from role, goal, backstory and task, then `user`, `assistant` (with `tool_calls`) and `tool` messages. Never ReAct text.
  - **Token usage is discarded.** `CallLlmOutput` holds only the message and `is_final`, so per-call tokens must come from our proxy ledger (T-05), not from workflow history.
  - **Tool exceptions are never retried by Dapr.** `execute_tool_activity` catches them and returns `ToolResult.error`, so the activity completes and the LLM sees the error (costing an extra LLM turn). Only exceptions from the LLM activity hit the retry policy. So flaky-dependency retries live **inside the tool** (`src/tools/retry.py`: bounded, logged `>>> RETRY`). This is allowed because activities may be non-deterministic.
  - Tool names are the Python function `__name__`. Multiple tool calls in one LLM turn run **sequentially**, one activity each.
  - Default `max_iterations` is 25 (the agent's `max_iter`).
  - Built-in OpenTelemetry: spans such as `LLM.completion`, plus gRPC instrumentation, are exported when `OTEL_EXPORTER_OTLP_ENDPOINT` (and optionally `OTEL_SERVICE_NAME`) is set. If not set, it is a no-op. This is a candidate path for Nasiko (Q1).
- Relate: one writer per `.rl` file; connections are bound to one thread (open one per tool call); each `execute()` is durable once it returns. A second connection fails at once with `storage locked`, **even from the same process**, so `src/graph/conn.connect()` holds a process-wide lock (T-17): endpoint reads queue behind tool writes. Use `MERGE` on stable IDs only and set changing fields with `SET`.

## 4. Open questions (resolve with mentors, then move to section 3)

- [x] **Q1 Nasiko:** For a CrewAI agent wrapped by `DaprWorkflowAgentRunner`, what is the fastest supported way to get per-LLM-call and per-tool-call spans with token counts into Nasiko: A2A gateway, routing LLM calls through Nasiko, an OTel exporter, or the Flows API (`POST /api/flows`, `/api/flows/{id}/steps`)? Does a run resumed with the same instance ID show as one trace or two? *(Kept behind `src/tracing.py` until answered.)*
  - **Answer (T-09, cc):** run the agent on Nasiko as an A2A agent and route its LLM calls through Nasiko's LLM gateway, forwarding the inbound W3C `traceparent` (the gateway answers 403 without it). Flows API publisher is the fallback (T-26, not run live). One trace or two after a resume: not verified (no full crash run on hosted Nasiko).
- [ ] **Q2 Diagrid approval:** To add a clinician approval wait, should the runner's workflow run as a child of a custom parent workflow that calls `ctx.wait_for_external_event`, or is there a supported hook in 0.5.0? Can the runner's workflow be started as a child workflow?
- [ ] **Q3 Diagrid retry:** Can the runner's hard-coded activity retry policy be overridden in 0.5.0? (Plan assumes no.)

## 5. Execution flow (target)

```
POST /crash/run {id: run_id, kill_after_seconds?}   (CRASH_AT picks where the slow point + self-kill are armed;
                                                      the self-kill runs on the tool's own thread, before its side effect, T-21)
  └─ runner (durable workflow, instance ID = run_id)
     ├─ activity: LLM turn
     ├─ activity: load_queue(run_id)           fast  → MERGE Run, Step; returns entry IDs only
     ├─ activity: LLM turn
     ├─ activity: fetch_emr_state(run_id)      SLOW  → mock EMR read (flaky-able); L2 crash window
     ├─ activity: reconcile_entry(run_id, E-n) ×N    → rules.reconcile(); MERGE Decision
     ├─ activity: write_entry(run_id, E-n)     ×N    → check-then-write:
     │      1. EMR record with write_key exists?          → ALREADY_WRITTEN (return recorded result), but still re-read
     │         the downtime log: a late paper duplicate/conflict → MERGE an OPEN Flag (post-hoc, T-21); the write stays
     │      2. re-read EMR + downtime log (rules, no LLM)
     │      3. paper duplicate / contradiction found?     → MERGE Flag, FLAGGED_* (never auto-resolved)
     │      4. else write EMR once, MERGE EmrWrite{status: DONE}
     ├─ wait: clinician approval                (stretch, T-14; mechanism per Q2)
     └─ final LLM turn → summary
```

The L5 stand-out scenario: `CRASH_AT=write_entry:E-004`. The agent has already decided E-004 is `STILL_NEEDED` (that decision is in history and is replayed, not re-checked). While the app is dead, `scripts/inject_paper_duplicate.py` adds `E-004P`, a late paper entry for the same medication. On restart, the interrupted `write_entry(E-004)` re-runs, re-reads the downtime log, finds `E-004P` and flags it instead of double-documenting the medication.

In the demo, E-004P is added while the worker is down with the T-12 CLI script (`scripts/inject_paper_duplicate.py`); the dashboard's E-004P button shows that command as its hint. The supervisor route (T-18) is CUT.

## 5b. Worker HTTP API [built, T-17]

Every demo action and every read the dashboard needs is an HTTP endpoint on the worker (`$APP_PORT`). The dashboard and scripts call these endpoints. They never open the `.rl`, EMR or ledger files themselves, because Relate allows one writer per file and the worker is that writer. An endpoint whose backing task has not landed returns **501** (never 404), so the dashboard can grey out its button. Responses carry opaque IDs and statuses only (§6b).

| Endpoint | Body / params | Returns | Real from |
|---|---|---|---|
| `GET /health` | — | `{agent_id, pid}`. The dashboard treats a failure or a >1s response as "worker down" | T-17 |
| `POST /crash/run` | `{id, kill_after_seconds?}` | Starts the run, or attaches to the existing one by ID (200 = result, 202 = still running) | T-04 (built) |
| `POST /crash/kill` | — | `os._exit(1)` | T-04 (built) |
| `GET /runs/{id}` | — | `{id, status, steps: [{step, status}], tool_log: [last 20 ">>> TOOL" lines]}`. `status` is the `DaprWorkflowClient` runtime status name, `NOT_FOUND` or `UNKNOWN`. `steps` (from the graph): `load_queue`, `fetch_emr_state`, `reconcile_entry:E-n` (decision), `write_entry:E-n` (outcome). `tool_log` holds only lines this process printed, so after a restart replayed tools never appear | T-17 |
| `GET /emr/mode`, `POST /emr/mode` | `{mode: up\|down\|flaky}` | `{mode}`. Reads/writes T-03's mode file `<dir of EMR_PATH>/emr_mode.<AGENT_ID>`. Switching to `flaky` re-arms its 2 failures | T-17 |
| `POST /paper-entries` | `{entry_id}`, only IDs in `fixtures.LATE_ENTRIES` (synthetic, no free text) | `{entry_id, added: bool}`. Idempotent MERGE via `paper_entries.add_late_entry` | T-17 (on Relate via `paper_entries.add_late_entry`, built in T-12) |
| `GET /provenance` | `?run_id=` | `{run_id, rows}`: rows of the §6 provenance query | T-17 (`src.graph.queries.provenance`) |
| `GET /tokens` | `?run_id=` (default: newest durable run) | `{run_id, durable, naive, saved, claim}`; each side `{calls, prompt_tokens, completion_tokens, tokens, usd, replayed, rerun, boots}`, `saved` `{calls, tokens, usd, pct}` or null until both sides have calls (or no complete baseline); `baseline` `{used: {id, finished_at} | null, ignored: [{id, reason}]}` (T-10c). Reads `$LLM_LEDGER_PATH` read-only via `src.token_report.summarize(ledger_path, run_id, baseline_dir=None)`, done-markers from `$BASELINE_DATA_DIR` or `data/naive`; 422 on a bad run_id | T-10b (built) |
| `POST /approve` | `{write_key, approver}` | Approval recorded | 501 until T-14 |

**[CUT, not built]** Supervisor (`$SUPERVISOR_PORT`, T-18): `GET /worker` (`{state: up|down|starting, pid, restarts}`), `POST /worker/start`, `POST /worker/restart` (first confirms the old pid has exited and `$APP_PORT` is free), and `POST /paper-entries` (same body as the worker's; **409 while the worker is up**).

## 6. Graph schema (Relate)

All data is synthetic. Nodes (key property in bold):
- `Patient {`**id**` (e.g. P-003), display_name, synthetic_mrn}`
- `Encounter {`**id**`, unit}`
- `Medication {`**code**`, name}`
- `Order {`**id**`, kind, dose}`
- `DowntimeEntry {`**id**` (e.g. E-004), kind, code, dose, recorded_at, recorded_by, source: 'paper', late: bool}`
- `Run {`**id**` = workflow instance ID}`
- `Step {`**id** = `run_id:step_name`, `status}`
- `Decision {`**id** = `run_id:reconcile:entry_id`, `outcome, rule, reason}`. Outcome: `STILL_NEEDED` | `DONE_ON_PAPER` | `CONTRADICTED`
- `EmrWrite {`**id** = `write_key` = `run_id:write:entry_id`, `status, source: 'agent', emr_record_id}`. Status: `PENDING` → `DONE` | `FLAGGED` | `SKIPPED`
- `Flag {`**id** = `run_id:flag:entry_id`, `kind: DUPLICATE | CONTRADICTION, status: OPEN}`
- `Approval {`**id**`, approver, approved_at}` (stretch)

Relationships:
- `(Patient)-[:HAS_ENCOUNTER]->(Encounter)`, `(Encounter)-[:HAS_ORDER]->(Order)`, `(Order)-[:FOR_MED]->(Medication)`
- `(DowntimeEntry)-[:FOR_ENCOUNTER]->(Encounter)`
- `(Run)-[:HAS_STEP]->(Step)`, `(Run)-[:MADE]->(Decision)`, `(Decision)-[:ABOUT]->(DowntimeEntry)`
- `(Decision)-[:LED_TO]->(EmrWrite | Flag)`
- `(EmrWrite)-[:FROM_ENTRY]->(DowntimeEntry)`
- `(Flag)-[:CITES]->(DowntimeEntry)` (both the original and the duplicate or contradicting entry)
- `(Approval)-[:APPROVES]->(EmrWrite)`

Write pattern (always):
```cypher
MERGE (w:EmrWrite {id: $write_key})
SET w.status = $status, w.emr_record_id = $emr_record_id
WITH w
MERGE (e:DowntimeEntry {id: $entry_id})
MERGE (w)-[:FROM_ENTRY]->(e)
```

Provenance query (for each write: source, decision behind it, who approved it, and the Flag behind a FLAGGED write with every paper entry it cites; T-20). One row per write; the four flag columns are null for unflagged writes. `src.graph.queries.provenance_line(row)` renders a row as `E-004 | FLAGGED | DUPLICATE | cites E-004, E-004P | decision STILL_NEEDED | not yet approved`:
```cypher
MATCH (w:EmrWrite)-[:FROM_ENTRY]->(e:DowntimeEntry)
WHERE $run_id IS NULL OR w.id STARTS WITH $run_id + ':write:'
OPTIONAL MATCH (d:Decision)-[:LED_TO]->(w)
OPTIONAL MATCH (a:Approval)-[:APPROVES]->(w)
OPTIONAL MATCH (f:Flag) WHERE f.id = w.flag_id
OPTIONAL MATCH (f)-[:CITES]->(c:DowntimeEntry)
WITH w, e, d, a, f, c ORDER BY c.id
RETURN w.id AS write_key, w.status AS status, w.source AS written_by,
       e.id AS entry, e.source AS entry_source,
       d.outcome AS decision, d.rule AS rule,
       coalesce(a.approver, 'not yet approved') AS approved_by,
       f.id AS flag_id, f.kind AS flag_kind, f.status AS flag_status, collect(c.id) AS cites
ORDER BY entry, write_key
```

### 6b. Design principle: opaque IDs in activity payloads

Workflow history is stored in Diagrid Catalyst (cloud), so tool inputs and outputs carry **opaque IDs only** (`P-003`, `E-004`, `write_key`, decision outcomes). Clinical details (medication, dose, notes) stay in the local Relate graph and mock EMR, and tools look them up by ID. This is a cheap design choice to keep clinical-looking detail out of activity payloads. It is **not a compliance claim**, and the project uses synthetic data only.

## 7. Repo layout (target)

```
AGENTS.md  CLAUDE.md  .env.example  Makefile
docs/ARCHITECTURE.md  docs/TASKS.md  docs/DEMO.md  docs/PITCH.md  docs/img/dashboard.png
docs/changes/         # changelog, one file per PR (AGENTS.md rule 10)
main.py  crash_test.py  dev-crash-test.yaml   # unchanged quickstart, kept as the L1 regression reference
dev-emr.cc.yaml  dev-emr.demo.yaml            # appID emr-reconciler
src/contracts.py      # shared pydantic models, enums, ID helpers, Protocols, tool signatures (frozen)
src/fixtures.py       # hand-written synthetic patients + downtime queue
src/rules.py          # reconcile() and check_before_write(), pure
src/emr_mock.py       # JSON-file mock EMR with up/down/flaky
src/llm_ledger/       # OpenAI-compatible mock/passthrough proxy + JSONL ledger
src/graph/            # relate connection (conn), DowntimeLog repo (MERGE-only), seed, queries (provenance, duplicate report)
src/tools/            # @tool wrappers, one file per tool (+ deps.py: the one place backends are wired; retry.py; _common.py)
src/agent.py          # build_agent(), configure_llm_routing() (LLM_BASE_URL -> OPENAI_BASE_URL)
src/crash.py          # CRASH_AT slow point + self-kill (moved from crash_test.py); the kill fires inside slow_point(), so never after the side effect
src/app.py            # runner + /crash/run, /crash/kill (+ /approve, stretch)
src/tracing.py        # Tracer interface (Noop / JSONL / Nasiko)
src/worker_api.py     # §5b endpoints (APIRouter mounted by app.py)
src/paper_entries.py  # add_late_entry(): shared by the worker, the supervisor and the inject script
src/dashboard/        # dashboard FastAPI app + static page (HTTP client of §5b only)
nasiko/a2a_server.py  nasiko/AgentCard.json   # A2A adapter (T-22) in front of §5b; card version x.y.z
scripts/seed_graph.py scripts/verify_graph.py scripts/run_llm_proxy.py
scripts/baseline_run.py scripts/token_report.py scripts/inject_paper_duplicate.py   # summarize() lives in src/token_report.py
scripts/dashboard.py scripts/supervisor.py
scripts/demo_reset.py # make demo-reset (T-23): refuses while the demo worker answers /health; backs up data/{memory.rl,emr.json,llm_calls.jsonl} to data/bak-<stamp>-*, reseeds, EMR mode up, prints the emr-42 purge one-liner (purge BEFORE the reset); runbook in docs/DEMO.md
tests/
data/                 # *.rl, *.json, *.jsonl, gitignored
```

## 8. Runtime conventions

See AGENTS.md "Runtime isolation" for per-agent IDs, files and ports. Demo instance ID: `emr-42`, owned by the human. **Never use it in rehearsals**, because a finished instance can only be attached to. If it is burned, purge it with `DaprWorkflowClient.purge_workflow("emr-42")` before the demo. Demo graph: `data/memory.rl`. Reset before the demo with `make demo-reset` (T-23), after purging `emr-42`; the script, timings and fallbacks are in `docs/DEMO.md`. Catalyst app ID for the domain app: `emr-reconciler`.

## Changelog

One file per PR in [`docs/changes/`](changes/) (AGENTS.md rule 10). Read them all, sorted by date: `cat docs/changes/*-*.md | sort`.
