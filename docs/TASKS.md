# Task board

Shared log of current and completed work. Protocol is in AGENTS.md ("Coordination protocol"). Pull before reading, claim before coding, write a handoff note before leaving.

Task format:

```
### T-XX: <title>
- Layer: L1–L6   | Owner: cc | devin | unassigned   | Branch: cc/T-XX-name   | Est: 1h
- Depends on: T-YY
- Touches: src/tools/triage.py, tests/test_triage.py
- Acceptance: <observable check, including the exact command>
- Handoff: <what works / verify command / what's left / gotchas / Resume note>
```

Layers: L1 baseline crash test · L2 own agent + tools · L3 Relate graph · L4 Nasiko proof + tokens-saved · L5 one stand-out feature (paper duplicate caught by check-then-write after a crash; then clinician approval) · L6 chaos controls, polish, rehearse.

Each layer ends with the crash test green and a git tag (`l1-green` … `l6-green`).

## Critical path to a qualifying demo

**T-01 (L1 green) → T-02 (contracts) → T-03 (fixtures/rules/mock EMR) → T-04 (domain tools + crash test, `l2-green`)**

At `l2-green` we have a qualifying Diagrid demo with our own domain. Everything after it adds the full challenge (Relate, Nasiko) and the stand-out feature. Nothing domain-specific merges before `l1-green`.

## Schedule (Dec 11, starting ~12:15)

| Time | cc | devin |
|---|---|---|
| 12:15–12:45 | T-01 **L1 green** (needs human for `diagrid login`) | T-02 contracts |
| 12:45–1:15 | prep T-04 (`src/crash.py`, dev yaml), start Docker, ask mentors Q1–Q3; review + merge-ready T-02 | T-02 → PR; start T-03 |
| 1:15–2:30 | T-04 domain tools on stubs → `l2-green` | T-03 → T-06 (2nd session if available: T-05) |
| 2:30–3:00 | T-07 Relate wiring → `l3-green` | finish T-06, then T-05 |
| 3:00–4:00 | T-09 Nasiko, T-11 measure → `l4-green` | T-08, T-10 |
| 4:00+ | T-13 stand-out → `l5-green`, T-16 rehearse → `l6-green`, T-14 stretch | T-12, T-15 |

Checkpoints: L1 by 12:45 · L2–L3 by 3:00 · L4 by 4:00 · L5–L6 after. If a checkpoint slips, cut from the end (T-14, T-15, then T-09 → fall back to the ledger + token report without Nasiko UI), never from the critical path.

## In Progress

### T-03: ★ Synthetic fixtures + rules + mock EMR
- Layer: L2   | Owner: devin   | Branch: devin/T-03-rules-emr   | Est: 1.5h   | Claimed: 12:38
- Touches: src/fixtures.py, src/rules.py, src/emr_mock.py, tests/test_rules.py, tests/test_emr_mock.py
- Status: PR open, waiting for human merge: https://github.com/joshbusta/durable-agents/pull/3
- Handoff (devin):
  - Works: `src/fixtures.py` contains 5 fake patients, encounters, orders, meds, 3 EMR records and `DOWNTIME_QUEUE` E-001..E-004. `EXPECTED_DECISIONS` maps them to STILL_NEEDED / DONE_ON_PAPER / CONTRADICTED / STILL_NEEDED. `E_004P` (`late=True`) is in `LATE_ENTRIES` only. `src/rules.py` has pure `reconcile` / `check_before_write`. `src/emr_mock.py` has `MockEmr(path)`, implementing `EmrClient`. It writes atomically, is idempotent by `write_key`, and supports up/down/flaky modes.
  - Verify: `make check` (49 passed).
  - Interface notes for T-04: `rules.reconcile(entry, emr_records, run_id)` takes an extra `run_id` (needed for `ReconcileResult.decision_id`). Build the written record with `emr_mock.record_from_entry(entry, write_key)`, whose ID is `EMR-<write_key>`. Down/flaky failures raise `emr_mock.EmrUnavailable`. `MockEmr(path)` seeds itself from `fixtures.EMR_RECORDS` when the file doesn't exist. Reset = delete `$EMR_PATH`.
  - Gotchas: the mode file is `<dir of EMR_PATH>/emr_mode.<AGENT_ID>` and is re-read on every call. The flaky counter is per process and per (EMR path, operation), so the 3rd attempt of each op succeeds; tests call `emr_mock.reset_flaky_counters()`. Vitals never count as a conflict. `check_before_write` puts the `write_key` match before the duplicate check, so a retry after a successful write returns ALREADY_WRITTEN, not FLAG_DUPLICATE.
  - Left: nothing for T-03. Not runtime code, so no crash test needed.
  - Resume note: Built deterministic, LLM-free reconciliation rules and an idempotent, fault-injectable mock EMR (up/down/flaky), covered by 23 offline tests.

## Ready (claimable, dependencies met)

### T-01 (spec, claimed by cc, see In Progress)
- Layer: L1   | Owner: cc   | Branch: cc/T-01-l1-green   | Est: 0.75h
- Depends on: none (human runs `diagrid login` in a browser)
- Touches: Makefile, .env.example, .gitignore, data/.gitkeep, pyproject.toml, uv.lock, tests/test_smoke.py
- Steps:
  1. Install the Diagrid CLI (https://docs.diagrid.io/getting-started/install-cli), `uv sync`, fill `.env` (`OPENAI_API_KEY`, `MODEL=gpt-4o-mini`).
  2. Human: `diagrid login`. Then `diagrid project create durable-agents --deploy-managed-kv --deploy-managed-pubsub --wait --use` and `diagrid agent create venue-scout --wait`.
  3. `uv run diagrid dev run -f dev-crash-test.yaml --approve`, then `curl -X POST localhost:8001/crash/run -H 'Content-Type: application/json' -d '{"id":"cc-l1-1","prompt":"Find a venue in Austin for a company gala","kill_after_seconds":8}'`. Restart with the same command, then re-issue the same curl.
  4. Scaffold. `Makefile` targets:
     - `check`: `ruff check src scripts tests` + `LLM_MODE=mock pytest`. Do not lint the untouched quickstart files.
     - `crash-test`: prints the steps above.
     - `verify-graph`: stub that prints "no graph yet (T-06)" and exits 0.
     - `run`, `llm-proxy`, `seed`, `baseline`, `token-report`, `demo-reset`: print "not yet (T-XX)" until their task fills them in, so later tasks only replace a stub line.
  5. More scaffold:
     - `.env.example` lists every variable in AGENTS.md.
     - `.gitignore` covers `.env`, `.venv/`, `__pycache__/`, `data/*.rl`, `data/*.json`, `data/*.jsonl`.
     - Add a `dev` dependency group (ruff, pytest) and a trivial `tests/test_smoke.py`.
- Acceptance:
  - The app log shows `TOOL 1` lines once, `TOOL 2` twice (before and after the crash) and `TOOL 3` once.
  - The re-issued curl returns 200 with a `result`.
  - `make check` is green.
  - Tag `l1-green` on main and add it to "Known-good checkpoints".
- Handoff: _(empty)_

### T-02 (spec, claimed by devin, see In Progress): ★ Shared contracts (`src/contracts.py`)
- Layer: L2   | Owner: devin   | Branch: devin/T-02-contracts   | Est: 1h
- Depends on: none to start. Merges after `l1-green`, and must merge before T-03…T-06 merge.
- Touches: src/__init__.py, src/contracts.py, tests/test_contracts.py, docs/ARCHITECTURE.md (changelog line only)
- Contents:
  - Enums:
    - `EmrMode` (`up` / `down` / `flaky`)
    - `Decision` (`STILL_NEEDED` / `DONE_ON_PAPER` / `CONTRADICTED`)
    - `WriteOutcome` (`WRITTEN` / `ALREADY_WRITTEN` / `FLAGGED_DUPLICATE` / `FLAGGED_CONFLICT` / `SKIPPED_DONE`)
    - `EntryKind` (`MED_ADMIN` / `ORDER` / `VITALS`)
    - `FlagKind` (`DUPLICATE` / `CONTRADICTION`)
  - Pydantic models: `DowntimeEntry`, `EmrRecord` (includes optional `write_key`, `source`), `QueueSummary`, `EmrSnapshot`, `ReconcileResult`, `WriteResult`, `CheckVerdict`.
  - ID helpers (pure, deterministic):
    - `step_id(run_id, step)`
    - `decision_id(run_id, entry_id)`
    - `write_key(run_id, entry_id)`, which equals `f"{run_id}:write:{entry_id}"`
    - `flag_id(run_id, entry_id)`
    - `validate_run_id(run_id)`, which accepts `cc-emr-<n>`, `devin-emr-<n>` and `emr-42`
  - `typing.Protocol`s:
    - `EmrClient`: `get_records(patient_ids)`, `find_by_write_key(key)`, `write(record, write_key)`
    - `DowntimeLog`: `list_queue(run_id)`, `get_entry(entry_id)`, `find_matching(patient_id, code, exclude_id)`, `record_step`, `record_decision`, `record_write`, `record_flag`
  - Tool signatures as documented stubs: `load_queue(run_id) -> str`, `fetch_emr_state(run_id) -> str`, `reconcile_entry(run_id, entry_id) -> str`, `write_entry(run_id, entry_id) -> str`. Each returns JSON with **opaque IDs only** (see ARCHITECTURE §6b).
- Gotcha: don't touch `pyproject.toml`. Pydantic already arrives with crewai. Until T-01 merges, run tests with `uv run --with pytest pytest tests/test_contracts.py`.
- Acceptance: `uv run --with pytest pytest tests/test_contracts.py -q` passes, offline, with `LLM_MODE=mock`. After `l1-green`, `make check` passes.
- Handoff: _(empty)_

## Backlog

### T-03 (spec, claimed by devin, see In Progress): ★ Synthetic fixtures + rules + mock EMR
- Layer: L2   | Owner: devin   | Branch: devin/T-03-rules-emr   | Est: 1.5h
- Depends on: T-02
- Touches: src/fixtures.py, src/rules.py, src/emr_mock.py, tests/test_rules.py, tests/test_emr_mock.py
- Contents:
  - Fixtures: 5 hand-written synthetic patients (P-001…P-005) with encounters, orders and medications.
  - The downtime queue, E-001…E-004:
    - one `STILL_NEEDED`
    - one `DONE_ON_PAPER` (an equivalent record is already in the EMR)
    - one `CONTRADICTED` (the EMR shows that medication discontinued or at a different dose)
    - E-004, a `STILL_NEEDED` medication: **the demo conflict target**
  - `E-004P` is a late paper entry for the same patient, medication and dose. It is defined in fixtures but **not** in the initial queue, because T-12 injects it.
  - `rules.reconcile(entry, emr_records) -> ReconcileResult` is a pure function.
  - `rules.check_before_write(entry, emr_records, downtime_entries, write_key) -> CheckVerdict` (`WRITE` / `ALREADY_WRITTEN` / `FLAG_DUPLICATE` / `FLAG_CONFLICT`) is pure and uses no LLM.
  - `MockEmr(path)` implements `EmrClient` on an atomic-write JSON file:
    - The mode comes from the file `data/emr_mode.<AGENT_ID>` if present, else the `EMR_MODE` env var.
    - `flaky` fails the first 2 calls per operation in this process, then succeeds. That fits inside the runner's hard-coded 3-attempt retry.
    - `down` always raises.
    - `write` is idempotent by `write_key`.
- Acceptance: `make check`. Tests cover every rule outcome, the flaky 2-fail-then-succeed behavior, and the same `write_key` written twice giving one record.
- Handoff: _(empty)_

### T-04: ★ Domain agent + tools + crash test with domain tools
- Layer: L2   | Owner: cc   | Branch: cc/T-04-domain-agent   | Est: 1.5h
- Depends on: T-01, T-02 merged. Uses `src/stubs.py` (in-memory `EmrClient`/`DowntimeLog`) until T-03 merges.
- Touches: src/agent.py, src/app.py, src/crash.py, src/tools/, src/stubs.py, dev-emr.cc.yaml, dev-emr.demo.yaml, test.http, Makefile (`run` stub line only)
- Contents:
  - `build_agent()`: one Agent, "Downtime reconciliation clerk", with 4 tools. LLM = `$MODEL`, with `base_url` set to the LLM proxy when `LLM_BASE_URL` is set.
  - Each tool prints `>>> TOOL <name> START` / `COMPLETE`.
  - `src/crash.py` holds the self-kill logic moved out of `crash_test.py`. It arms the slow point and kill at `CRASH_AT` (`fetch_emr_state` or `write_entry:<entry_id>`), with length `CRASH_DELAY_SECONDS`.
  - `src/app.py` reuses the `crash_test.py` endpoints (`/crash/run` attach-by-ID, `/crash/kill`). The prompt includes `run_id`, and tools validate it with `validate_run_id`.
  - Catalyst: `diagrid agent create emr-reconciler --wait`.
  - Leave `main.py` and `crash_test.py` unchanged.
- Acceptance:
  - `CRASH_AT=fetch_emr_state uv run diagrid dev run -f dev-emr.cc.yaml --approve`, then `curl -X POST localhost:8001/crash/run -H 'Content-Type: application/json' -d '{"id":"cc-emr-1","kill_after_seconds":5}'`. Restart, then re-issue.
  - `load_queue` lines do not reappear after the restart, and `fetch_emr_state` runs once more.
  - All entries are processed and the re-issue returns 200.
  - `make check` is green.
  - Tag `l2-green`.
- Handoff: _(empty)_

### T-05: LLM proxy (mock + live passthrough) + call ledger
- Layer: L2   | Owner: devin   | Branch: devin/T-05-llm-proxy   | Est: 1.5h
- Depends on: T-02
- Touches: src/llm_ledger/, scripts/run_llm_proxy.py, tests/test_llm_ledger.py, Makefile (`llm-proxy` stub line only)
- Contents:
  - A FastAPI server exposing an OpenAI-compatible `POST /v1/chat/completions` on `$LLM_PROXY_PORT`.
  - `LLM_MODE=mock`:
    - Picks the next tool call deterministically from which tool results are already in `messages`: `load_queue` → `fetch_emr_state` → `reconcile_entry` per queued entry → `write_entry` per entry → final answer.
    - Supports both native `tools`/`tool_calls` and ReAct-style text.
    - Returns fixed `usage` numbers.
  - `LLM_MODE=live` forwards the request to OpenAI with `OPENAI_API_KEY` and returns the real `usage`.
  - Every request that executes appends one line to `$LLM_LEDGER_PATH`: `{seq, ts, mode, model, prompt_tokens, completion_tokens, segment}`.
  - `POST /ledger/mark {label}` starts a new segment, e.g. `durable:pre-crash`, `durable:post-restart`, `baseline:run1`.
- Gotcha: the exact request shape the Diagrid runner sends is unverified. cc confirms it during T-04/T-07 and files a Request if it differs.
- Acceptance: `make check`. The tests drive the server with the `openai` client against a full mock sequence for the fixture queue and assert ledger lines and segments.
- Handoff: _(empty)_

### T-06: Relate graph: connection, MERGE-only repo, seed, verify-graph, provenance
- Layer: L3   | Owner: devin   | Branch: devin/T-06-relate-graph   | Est: 2h
- Depends on: T-03 (fixtures)
- Touches: src/graph/, scripts/seed_graph.py, scripts/verify_graph.py, tests/test_graph.py, Makefile (`seed`, `verify-graph` stub lines only)
- Contents:
  - `src/graph/conn.py`: `connect()` opens a fresh `relate.connect(os.environ["RELATE_PATH"])` per call and never keeps a global connection.
  - `src/graph/repo.py`: `RelateDowntimeLog` implements the `DowntimeLog` Protocol. It uses `MERGE` on stable IDs only and `SET` for changing fields, matching the schema in ARCHITECTURE §6.
  - `src/graph/queries.py`: the provenance query.
  - `scripts/seed_graph.py`: seeds from `src/fixtures.py` and is idempotent.
  - `scripts/verify_graph.py`:
    - for each label, compares `count(n)` with `count(DISTINCT n.<key>)`
    - for each relationship type, checks for duplicate `(a)-[r]->(b)` pairs
    - prints a table and exits 1 on any duplicate
- Acceptance: `make check && RELATE_PATH=data/memory.devin.rl uv run python scripts/seed_graph.py && RELATE_PATH=data/memory.devin.rl uv run python scripts/seed_graph.py && RELATE_PATH=data/memory.devin.rl make verify-graph`. Seeding twice still gives 0 duplicates.
- Handoff: _(empty)_

### T-07: Wire Relate + mock EMR into the tools
- Layer: L3   | Owner: cc   | Branch: cc/T-07-wire-relate   | Est: 1h
- Depends on: T-04, T-06 (and T-03)
- Touches: src/tools/, src/app.py, src/stubs.py (delete)
- Contents:
  - Replace the stubs with `RelateDowntimeLog` + `MockEmr`.
  - Tools write the `Step`, `Decision`, `EmrWrite` and `Flag` nodes.
  - `write_entry` does check-then-write per ARCHITECTURE §5.
- Acceptance:
  - Run `RELATE_PATH=data/memory.cc.rl make seed`, then the T-04 crash test with `cc-emr-<n>`. After it, `RELATE_PATH=data/memory.cc.rl make verify-graph` shows 0 duplicates.
  - The provenance query lists one `EmrWrite` per `STILL_NEEDED` entry, plus a `Flag` for the `CONTRADICTED` entry.
  - Tag `l3-green`.
- Handoff: _(empty)_

### T-10: Naive baseline run + token report
- Layer: L4   | Owner: devin   | Branch: devin/T-10-baseline-report   | Est: 1.5h
- Depends on: T-05, T-04 (`build_agent()`)
- Touches: scripts/baseline_run.py, scripts/token_report.py, tests/test_token_report.py, Makefile (`baseline`, `token-report` stub lines only)
- Contents:
  - `baseline_run.py` runs the same agent and tools with plain CrewAI (`agent.kickoff`), no Dapr, using the LLM proxy. Its sequence:
    1. Marks the segment `baseline:run1`.
    2. Is killed at the same `CRASH_AT` point (as a subprocess).
    3. Marks `baseline:run2` and restarts from zero.
  - `token_report.py --ledger <path> [--app-log <path>]` prints, per segment and in total, for durable vs. naive:
    - LLM calls, prompt and completion tokens, and $ (from `PRICE_IN_PER_MTOK` / `PRICE_OUT_PER_MTOK`)
    - tool executions replayed vs. re-run, counted from the `>>> TOOL` markers in the app log
  - Wording follows AGENTS.md: "no completed step is re-billed; only the interrupted step re-runs".
- Acceptance: `make check`. `uv run python scripts/token_report.py --ledger tests/fixtures/ledger_sample.jsonl` prints the comparison table.
- Handoff: _(empty)_

### T-11: Measure durable vs. naive (real numbers)
- Layer: L4   | Owner: cc   | Branch: cc/T-11-measure   | Est: 0.5h
- Depends on: T-07, T-10 (T-09 too, if Nasiko is unblocked)
- Touches: docs/TASKS.md (numbers in the handoff), RESUME_BULLETS.md (local, untracked)
- Steps:
  1. One live (`gpt-4o-mini`) durable crash run, `cc-emr-<n>`, through the proxy with ledger marks.
  2. One live baseline run.
  3. Run `make token-report`.
  4. Record the measured calls, tokens, $ and recovery time in the handoff and update `RESUME_BULLETS.md` (check `.git/info/exclude` first).
- Acceptance: the `make token-report` output is pasted into the handoff. Tag `l4-green`.
- Handoff: _(empty)_

### T-12: Paper-duplicate scenario (injection + end-to-end offline test)
- Layer: L5   | Owner: devin   | Branch: devin/T-12-paper-duplicate   | Est: 1h
- Depends on: T-06 (and T-03)
- Touches: scripts/inject_paper_duplicate.py, tests/test_paper_duplicate.py
- Contents:
  - `inject_paper_duplicate.py` **refuses** to run if `localhost:$APP_PORT` answers, because Relate allows one writer per file. Otherwise it MERGEs `E-004P` (`late: true`) into `$RELATE_PATH`, and running it twice is a no-op.
  - The offline test:
    1. reconcile(E-004) gives `STILL_NEEDED`.
    2. Inject `E-004P`.
    3. `write_entry(E-004)` gives `FLAGGED_DUPLICATE`.
    4. The EMR has no new record, and a `Flag` cites both E-004 and E-004P.
- Acceptance: `make check`.
- Handoff: _(empty)_

### T-13: Stand-out demo on Diagrid: duplicate caught after crash
- Layer: L5   | Owner: cc   | Branch: cc/T-13-standout   | Est: 1h
- Depends on: T-07, T-12
- Touches: docs/DEMO.md (scenario section), test.http
- Steps:
  1. Start with `CRASH_AT=write_entry:E-004`, run `cc-emr-<n>` with `kill_after_seconds`.
  2. While the app is dead, run `uv run python scripts/inject_paper_duplicate.py`.
  3. Restart.
- Acceptance:
  - After the restart, the `write_entry E-004` log shows `FLAGGED_DUPLICATE`.
  - The mock EMR has exactly one record per written entry and none for E-004.
  - `make verify-graph` is clean.
  - The provenance query shows the flag.
  - Tag `l5-green`.
- Handoff: _(empty)_

### T-15: Chaos panel
- Layer: L6   | Owner: devin   | Branch: devin/T-15-chaos-panel   | Est: 1.5h
- Depends on: T-03, T-12
- Touches: scripts/chaos_panel.py, src/chaos/, tests/test_chaos_panel.py
- Contents:
  - A separate FastAPI process on `$CHAOS_PORT` serving one HTML page.
  - Buttons:
    - EMR up / down / flaky, which writes `data/emr_mode.<AGENT_ID>`
    - Kill app (`POST localhost:$APP_PORT/crash/kill`)
    - Inject paper duplicate (calls the T-12 script, which refuses while the app is alive)
    - Approve (disabled placeholder until T-14)
  - Shows the last 20 app-log `>>> TOOL` lines if given `--app-log`.
  - Does not modify `src/app.py`.
- Acceptance: `make check`. The tests use FastAPI TestClient with a mocked app port.
- Handoff: _(empty)_

### T-16: Demo runbook, rehearsal, backup recording
- Layer: L6   | Owner: cc   | Branch: cc/T-16-rehearsal   | Est: 1h
- Depends on: T-13 (T-15 optional)
- Touches: docs/DEMO.md, Makefile (`demo-reset` stub line only)
- Contents:
  - The 3-minute script:
    1. What it does.
    2. Kill.
    3. Restart with the same ID.
    4. Nasiko or ledger proof: replayed vs. re-run steps, tokens before vs. after, naive baseline.
  - A pre-flight checklist, including "`emr-42` unused, or purged".
  - `make demo-reset` creates a fresh `data/memory.rl` and `data/emr.json` and seeds them.
  - Two full rehearsals on `cc-emr-<n>` and one backup screen recording.
- Acceptance: two rehearsals pass end to end, and the recording file path is noted in the handoff. Tag `l6-green`.
- Handoff: _(empty)_

## Blocked

### T-08: Tracing interface + Nasiko backend
- Layer: L4   | Owner: devin   | Branch: devin/T-08-tracing   | Est: 1h
- Depends on: T-02 · **Blocked on mentor question Q1** (below). The `Tracer` interface, `NoopTracer` and `JsonlTracer` can be built now. Only the Nasiko backend waits.
- Touches: src/tracing.py, tests/test_tracing.py
- Acceptance: `make check`. The Nasiko backend is tested against mocked HTTP (`httpx.MockTransport`).
- Handoff: _(empty)_

### T-09: Nasiko running locally + traces from the durable run
- Layer: L4   | Owner: cc   | Branch: cc/T-09-nasiko   | Est: 1h
- Depends on: T-07, T-08 · **Blocked on Q1.** Also needs Docker Desktop running on the laptop.
- Touches: src/app.py (tracer wiring), docker-compose or Nasiko setup notes in docs/DEMO.md, .env.example (Nasiko vars)
- Acceptance: after a `cc-emr-<n>` crash run, Nasiko shows the pre-crash and post-restart steps, with tokens per LLM call, and the replayed steps are visibly absent from the post-restart segment.
- Handoff: _(empty)_

### T-14: Clinician approval via custom workflow (stretch)
- Layer: L5   | Owner: cc   | Branch: cc/T-14-approval   | Est: 2h
- Depends on: T-13 · **Blocked on mentor question Q2.**
- Touches: src/approval_workflow.py, src/app.py (`/approve`), src/graph/repo.py (`record_approval`; coordinate via Requests if T-06 is still open)
- Acceptance:
  - A parent workflow waits on `ctx.wait_for_external_event("approve")`.
  - Kill the app while it waits, then restart: it is still waiting, and nothing is re-billed.
  - `POST /approve` completes it, and the provenance query shows `approved_by`.
- Handoff: _(empty)_

**Mentor questions (ask by ~1:00 pm):**
- **Q1 (Nasiko), blocks T-08 backend and T-09:** "For a CrewAI agent wrapped by Diagrid's `DaprWorkflowAgentRunner`, what is the fastest supported way to get per-LLM-call and per-tool-call spans with token counts into Nasiko: the A2A gateway, routing LLM calls through Nasiko, an OTel exporter, or the Flows API (`POST /api/flows` + `/api/flows/{id}/steps`)? Does a run resumed with the same instance ID show up as one trace or two?"
- **Q2 (Diagrid approval), blocks T-14:** "The CrewAI runner in `diagrid` 0.5.0 has no external-event hook. To add a clinician approval wait, should we run the runner's workflow as a child of a custom parent workflow that calls `ctx.wait_for_external_event`, or is there a supported hook? Can the runner's workflow be started as a child workflow?"
- **Q3 (Diagrid retry), FYI, blocks nothing:** "Can the runner's hard-coded activity retry policy (3 attempts, 1s, backoff 2.0, max 30s) be overridden in 0.5.0?" The plan assumes it can't, and the demo uses a fail-twice dependency.

## Done

### T-04: ★ Domain agent + tools + crash test with domain tools
- Layer: L2   | Owner: cc   | Branch: cc/T-04-domain-agent   | Est: 1.5h   | Claimed: 12:31
- Touches: src/agent.py, src/app.py, src/crash.py, src/tools/, src/stubs.py, dev-emr.cc.yaml, dev-emr.demo.yaml, test.http, Makefile (`run` stub line only), tests/test_tools_stub.py
- Status: **Done.** PR #4 merged; tagged `l2-green` (ace4b22).
- Handoff (cc):
  - Works:
    - One Agent with 4 tools under `DaprWorkflowAgentRunner`. App ID and Catalyst agent `emr-reconciler` (created).
    - `write_entry` does check-then-write on fresh state: `write_key` → re-reconcile → paper-duplicate check → write once.
    - In-tool bounded retries (`src/tools/retry.py`).
    - `CRASH_AT` slow point plus self-kill (`src/crash.py`).
    - `/crash/run` attaches by ID, `/crash/kill` kills the process.
    - Stubs in `src/stubs.py`; swapping in real modules happens only in `src/tools/deps.py`.
  - Crash test `cc-emr-1`, `CRASH_AT=fetch_emr_state`, `kill_after_seconds: 5`:
    - `load_queue` replayed (1 START line in total).
    - `fetch_emr_state` re-ran once (2 START lines).
    - Each `reconcile_entry`/`write_entry` ran once.
    - Outcomes: E-001 WRITTEN, E-002 SKIPPED_DONE, E-003 FLAGGED_CONFLICT, E-004 WRITTEN.
    - Attach returned 200.
  - Verify: `make check` (37 passed). `CRASH_AT=fetch_emr_state make run`, then `curl -s -X POST localhost:8001/crash/run -H 'Content-Type: application/json' -d '{"id":"cc-emr-<n>","kill_after_seconds":5}'`. Restart with the same command, then re-issue.
  - Left for T-07:
    - Swap in `MockEmr` + `src.rules` + `RelateDowntimeLog` in `deps.py`, with an adapter `reconcile=lambda run_id, e, r: rules.reconcile(e, r, run_id)` (devin's argument order).
    - Build records with `emr_mock.record_from_entry`.
    - Delete `src/stubs.py`.
  - Gotchas:
    - The stubs are in-memory, so EMR writes do not survive a crash until T-07. That is fine for the L2 crash point, which comes before any write.
    - `make run` sources `.env` *after* the command-line env, so don't put `CRASH_AT` in `.env` if you want to override it per run.
    - The LLM may batch tool calls (it reconciled all 4 entries, then wrote all 4). That is allowed: each `write_entry` re-checks state.
    - Live run used `gpt-4o-mini` directly. Token counts come in T-05/T-11, because the runner discards usage.

### T-01: ★ L1 green: unchanged quickstart crash test + repo scaffold
- Layer: L1   | Owner: cc   | Branch: cc/T-01-l1-green   | Est: 0.75h   | Claimed: 12:19
- Touches: Makefile, .env.example, .gitignore, data/.gitkeep, pyproject.toml, uv.lock, tests/test_smoke.py
- Status: **Done.** PR #2 merged; tagged `l1-green` (851a4da).
- Handoff (cc):
  - Works:
    - Diagrid CLI 1.152.0 installed (Homebrew). Logged in. Catalyst project `durable-agents` (managed kv + pubsub, default for this login). Agent `venue-scout` created.
    - The unchanged quickstart crash test passes with ID `cc-l1-1`:
      - `TOOL 1` replayed (not re-run).
      - `TOOL 2` killed 8s in, then re-ran once after the restart.
      - `TOOL 3` ran once.
      - The re-issued `/crash/run` attached and returned HTTP 200 with the result.
    - Scaffold: Makefile (`check`, `lint`, `test`, `l1-app`, `crash-test`, `verify-graph` stub, plus one stub per later task), `.env.example`, `.gitignore`, `data/.gitkeep`, ruff + pytest dev group, `tests/test_smoke.py`.
  - Verify:
    - `make check` (3 passed; 25 passed when merged with T-02's branch).
    - For the crash test: `make l1-app` in one terminal, then the curl from `make crash-test` with a fresh `cc-l1-<n>`.
  - Left: human merges PR #2, then cc tags `l1-green`.
  - Gotchas:
    - `make l1-app` sources `.env` so `OPENAI_API_KEY` reaches the app.
    - `diagrid dev run` exits with "Dev session failed" when the app self-kills. That is expected; restart with the same command.
    - Recovery starts by itself on restart, before any request.
    - Later tasks: replace only your own stub line in the Makefile.


### T-02: ★ Shared contracts (`src/contracts.py`)
- Layer: L2   | Owner: devin   | Branch: devin/T-02-contracts   | Est: 1h   | Claimed: 12:24
- Touches: src/__init__.py, src/contracts.py, tests/test_contracts.py, docs/ARCHITECTURE.md (changelog line only)
- Status: **merged** (PR #1: https://github.com/joshbusta/durable-agents/pull/1). `make check` on main: 26 passed.
- Handoff (devin):
  - Works: every T-02 item. Enums `EmrMode`, `Decision`, `WriteOutcome`, `EntryKind`, `FlagKind`, plus `CheckOutcome` (`WRITE`/`ALREADY_WRITTEN`/`FLAG_DUPLICATE`/`FLAG_CONFLICT`, the `CheckVerdict.verdict` values from T-03). Frozen pydantic models with `extra="forbid"`. ID helpers `step_id`, `decision_id`, `write_key` (= `f"{run_id}:write:{entry_id}"`), `flag_id`, `validate_run_id`. `runtime_checkable` Protocols `EmrClient` and `DowntimeLog`. Four tool stubs that raise `NotImplementedError`, mapped to output models in `TOOL_OUTPUT_MODELS`.
  - Verify: `LLM_MODE=mock uv run --with pytest pytest tests/test_contracts.py -q` (23 passed, offline).
  - Left: nothing.
  - Gotchas: ID helpers raise `ValueError` on empty parts or parts that contain `:`, so keys stay unambiguous. `EmrRecord.status` is `active|discontinued`, which is how T-03 expresses CONTRADICTED. `DowntimeEntry` has `patient_id` and `encounter_id` (needed by `find_matching`). The test adds the repo root to `sys.path` because there is no pytest config yet. T-01 could add `[tool.pytest.ini_options] pythonpath = ["."]` (see Requests). No runtime code, so no crash test is needed.
  - Resume note: Defined the typed, frozen contract layer (7 pydantic models, 6 enums, 2 Protocols, deterministic idempotency-key helpers) shared by 2 coding agents, covered by 23 offline unit tests.

## Requests (cross-agent)

_(e.g. "devin → cc: please run crash test on T-05 branch")_
- devin → cc (T-01): please add `[tool.pytest.ini_options] pythonpath = ["."]` to `pyproject.toml` so tests can `import src` without a `sys.path` shim. **Done in PR #2** (also ruff `line-length = 120` to match T-02).

- cc → devin (T-05): from the runner source (ARCHITECTURE §3), requests reach the proxy through `OPENAI_BASE_URL` and use native `tools`/`tool_calls` only, so ReAct support is not needed. The runner discards `usage`, so the proxy ledger is the only token record. The mock script should handle several `tool_calls` in one turn; they run sequentially.
- cc → devin (T-03): T-04's `write_entry` calls the rules in this order, and T-07 will use the same order. Please match these signatures:
  1. `emr.find_by_write_key(key)`: if found, `ALREADY_WRITTEN`.
  2. `records = emr.get_records([entry.patient_id])`, then `rules.reconcile(entry, records)`: `DONE_ON_PAPER` gives `SKIPPED_DONE`, and `CONTRADICTED` gives a CONTRADICTION flag and `FLAGGED_CONFLICT`.
  3. `others = log.find_matching(entry.patient_id, entry.code, exclude_id=entry.id)`, then `rules.check_before_write(entry, records, others, key) -> CheckVerdict`: `FLAG_DUPLICATE` gives a DUPLICATE flag citing `[entry.id, *others]`, and `WRITE` gives `emr.write(...)`.

  Until T-03 lands, T-04 uses equivalent stub rules in `src/stubs.py`.
- devin → cc (T-04, re T-03 request): PR #3 matches steps 1 and 3 as written. One difference in step 2: `rules.reconcile(entry, records, run_id)` needs a 3rd argument, because `ReconcileResult` requires `run_id` and `decision_id`. `check_before_write` can also return `FLAG_CONFLICT` (another paper entry for the same patient/code with a different dose, or an EMR record that changed after reconcile) → CONTRADICTION flag + `FLAGGED_CONFLICT`. It can return `ALREADY_WRITTEN` too, though step 1 already covers that. Its `cited_entry_ids` field is ready to pass to `record_flag`. For the EMR record, use `emr_mock.record_from_entry(entry, key)`. A down EMR raises `emr_mock.EmrUnavailable`.

- cc → devin (T-03/T-05/T-12): **tool exceptions are never retried by Dapr.** `execute_tool_activity` catches them and returns `ToolResult.error`, which the LLM then sees. T-04 therefore retries inside the tool (`src/tools/retry.py`: 3 attempts, 0.5s then 1s, logged `>>> RETRY`). `MockEmr` in flaky mode should just **raise** (`EmrUnavailable` is fine). Don't retry inside `MockEmr`, or the fail-twice demo becomes invisible. Ack on `rules.reconcile(entry, records, run_id)`: T-07 adapts to that order. ARCHITECTURE §3 gets this fact in PR #4, kept out of main to avoid a conflict with PR #3.

## Questions for human

- Please connect Devin to the GitHub repo `joshbusta/durable-agents` (private). An OpenAI key in Devin's secret store is optional, because Devin works with `LLM_MODE=mock`.
- Can you run a second Devin session? If so, T-05 can run in parallel with T-03 → T-06.
- `diagrid login` needs you in a browser at the start of T-01, and Docker Desktop needs to be started before T-09.

## Known-good checkpoints

_(git tags that demo correctly, with the command that demos them)_

- `l1-green` (851a4da): unchanged quickstart crash test. `make l1-app`, then follow `make crash-test` with a fresh `cc-l1-<n>`.
- `l2-green` (ace4b22): domain agent on stubs. `CRASH_AT=fetch_emr_state make run`, then `/crash/run {"id":"cc-emr-<n>","kill_after_seconds":5}`, restart, re-issue.
