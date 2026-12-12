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

Layers: L1 baseline crash test · L2 own agent + tools · L3 Relate graph · L4 Nasiko proof + tokens-saved · L5 one stand-out feature (paper duplicate caught by check-then-write after a crash; then clinician approval) · L6 dashboard (chaos controls, status, tokens, provenance), polish, rehearse.

Each layer ends with the crash test green and a git tag (`l1-green` … `l6-green`).

**Worker API rule (L2 onward).** Every demo action (start/attach run, kill, EMR mode, add paper entry, approve) and every read the dashboard shows (health, run status, tokens, provenance) is an HTTP endpoint on the worker, listed in ARCHITECTURE §5b.
- An endpoint whose backing task has not landed returns 501, not 404.
- CLI scripts may stay, but must call the same function as the endpoint.
- Only actions that must happen while the worker is down (restart, adding a paper entry while down) live on the supervisor (T-18).
- The dashboard (T-15) talks HTTP only and never opens `.rl`, EMR or ledger files.
- A task that backs an endpoint changes only that endpoint in `src/worker_api.py`.

## Critical path to a qualifying demo

**T-01 (L1 green) → T-02 (contracts) → T-03 (fixtures/rules/mock EMR) → T-04 (domain tools + crash test, `l2-green`)**

At `l2-green` we have a qualifying Diagrid demo with our own domain. Everything after it adds the full challenge (Relate, Nasiko) and the stand-out feature. Nothing domain-specific merges before `l1-green`.

## Schedule (Dec 11, starting ~12:15)

| Time | cc | devin |
|---|---|---|
| 12:15–12:45 | T-01 **L1 green** (needs human for `diagrid login`) | T-02 contracts |
| 12:45–1:15 | prep T-04 (`src/crash.py`, dev yaml), start Docker, ask mentors Q1–Q3; review + merge-ready T-02 | T-02 → PR; start T-03 |
| 1:15–2:30 | T-04 domain tools on stubs → `l2-green`, then T-17 worker HTTP API | T-03 → T-06 (2nd session if available: T-05) |
| 2:30–3:00 | T-07 Relate wiring → `l3-green` | finish T-06, then T-05 |
| 3:00–4:00 | T-09 Nasiko, T-11 measure → `l4-green` | T-08, T-10 |
| 4:00+ | T-13 stand-out → `l5-green`, T-18 supervisor (optional), T-16 rehearse → `l6-green`, T-14 stretch | T-12, T-15 dashboard (can start earlier against mocks of §5b) |

Checkpoints: L1 by 12:45 · L2–L3 by 3:00 · L4 by 4:00 · L5–L6 after. If a checkpoint slips, cut from the end (T-14, T-18, T-15, then T-09 → fall back to the ledger + token report without Nasiko UI), never from the critical path. Without T-18, T-13 adds the paper duplicate with the T-12 CLI script.

## In Progress

### T-37: README for a general audience (no "judges") (human, 17:20)
- Layer: L6   | Owner: cc   | Branch: cc/T-37-general-audience   | Est: 5m   | Claimed: 17:20
- Touches: README.md (wording only), docs/changes/cc-T-37-general-audience.md
- Spec (human): remove mentions of judges; present the README to a general audience. "Sponsor" wording is fine (human, 17:22).
- Status: PR #34 open (https://github.com/joshbusta/durable-agents/pull/34), waiting on human merge.
- Handoff (cc, 17:23): the one README mention (Nasiko row) now reads "Anyone checking a run…". Verify: `grep -i judge README.md` finds nothing on the branch. Left: docs/PITCH.md still has "judge Q&A" (presenter-only doc, untouched).

### T-36: README dashboard screenshot from the real cc-emr-31 run (human, 17:05)
- Layer: L6   | Owner: cc   | Branch: cc/T-36-real-screenshot   | Est: 15m   | Claimed: 17:05
- Touches: docs/img/dashboard.png, README.md (image caption only), docs/changes/cc-T-36-real-screenshot.md
- Spec (human): replace the fixture screenshot with one of the real cc-emr-31 run (worker on cc's port over copies of data/evidence/2026-12-11-cc-emr-31; demo files and emr-42 untouched).
- Status: **merged** (PR #33).
- Handoff (cc, 17:15): real 1280×720 shot (41.8%, E-003 contradiction, E-004 duplicate). Verify: open docs/img/dashboard.png on the branch; `make check` 297. How: temp dev file with RELATE/EMR/LLM_LEDGER_PATH/BASELINE_DATA_DIR on copies, mock proxy on 8011 (the worker refuses to start without a reachable proxy), `Google Chrome --headless=new --window-size=1280,720 --virtual-time-budget=10000 --screenshot`. Gotcha: tool log is in-process memory, so it is empty in a re-served run. Supersedes the T-35 request (the fixture shot is replaced).

### T-34: README header uses the new app name ChartOnce (human, 16:50)
- Layer: L6   | Owner: cc   | Branch: cc/T-34-chartonce-name   | Est: 5m   | Claimed: 16:50
- Touches: README.md (header + dashboard image caption), docs/PITCH.md (titles + spoken intro; human 16:58), docs/changes/cc-T-34-chartonce-name.md. ARCHITECTURE title renamed on main directly.
- Spec (human): the README header is "ChartOnce", the new name for the app.
- Status: **merged** (PR #31).
- Handoff (cc, 16:52): H1 is `ChartOnce`, old title kept as italic subtitle. Verify: README on the branch, line 3. Left: ARCHITECTURE/PITCH titles still say the old name (human to decide).

### T-32: README polish for judges (human, 16:31)
- Layer: L6   | Owner: cc   | Branch: cc/T-32-readme-polish   | Est: 0.5h   | Claimed: 16:31
- Touches: README.md (layout only: header + badges, results callout, Mermaid diagrams, TOC, <details>, image placeholder `docs/img/dashboard.png` that devin's T-33 adds), docs/changes/cc-T-32-readme-polish.md
- Spec (human): polish only, no changes to claims or numbers. Mermaid must render on GitHub; every link must resolve. PR, no merge.
- Status: **merged** (PR #30).
- Handoff (cc, 16:45):
  - Works: header + 7 badges, results callout, contents line, Mermaid flowchart + crash sequence, `<details>` for live quickstart and data/limits, dashboard image slot.
  - Verify: `make check` (297); Mermaid via `npx @mermaid-js/mermaid-cli@11` (system Chrome via a puppeteer config, no Chromium download); every original README line still present (script check in the PR).
  - Left: `docs/img/dashboard.png` (devin T-33). The `make check` badge is static (no CI): bump it if the count changes.
  - Gotchas: `graph` is reserved in Mermaid as a node ID. ARCHITECTURE §5 keeps its ASCII flow (PR branches don't edit it).

### T-31: README measured results + sponsor-tool table up to date (human, 16:20)
- Layer: L6   | Owner: cc   | Branch: cc/T-31-readme-results   | Est: 0.5h   | Claimed: 16:20
- Touches: README.md (results section + sponsor-tool table, incl. the Nasiko row), docs/changes/cc-T-31-readme-results.md. **Takes over T-28** (devin, blocked, not started) at the human's request: Devin, please do not start T-28.
- Spec (human): add the measured improvement data to the README and make the sponsor-tool table match what we actually used.
- Status: **merged** (PR #27).
- Handoff (cc, 16:30):
  - Works: README "Measured" section from live run `cc-emr-31` + baseline attempt `a20261212T001654Z-6d8bb5`: durable 5 calls / 6,903 tok / $0.0012 vs naive 9 / 11,860 / $0.0021, saved 4,957 tok (41.8%). Crash landed inside a tool step, so 0 LLM calls re-billed (4 replayed). Sponsor table: Nasiko row = honest status, Diagrid row = CLI-free Catalyst mode.
  - Verify: `make check` (293 passed); `make token-report ARGS="--run-id cc-emr-31 --ledger data/llm_calls.jsonl"` (ledger is local; `make demo-reset` moves it to `data/bak-<stamp>-llm_calls.jsonl`).
  - Left: update the Nasiko status line if a traced crash run on Nasiko happens. verify-graph for cc-emr-31 done (0 duplicates), added to the PR.
  - Gotchas: the baseline child logs `LLM_MODE=mock` from .env, but the proxy decides: all ledger lines are `mode=live`.

### T-25: Contract: accept `nasiko-emr-<n>` run IDs (human, 14:43)
- Layer: L4   | Owner: cc   | Branch: cc/T-25-nasiko-run-id   | Est: 20m   | Claimed: 14:44
- Why: T-22's adapter accepts only `nasiko-emr-<n>`; the worker (`validate_run_id`), the ledger (`find_run_id`) and the mock LLM (`src/llm_ledger/mock.py`) accept only `(cc|devin)-emr-<n>|emr-42`, so every Nasiko run got a 400.
- Touches: src/contracts.py (`_RUN_ID_RE` + messages only), src/llm_ledger/mock.py (its run-ID regex + message), tests/test_contracts.py, tests/test_llm_ledger.py (one case), docs/changes/cc-T-25-nasiko-run-id.md
- Acceptance: `make check`; `validate_run_id("nasiko-emr-1")` ok, `find_run_id` finds it, the mock plans a `nasiko-emr-<n>` run; `emr-42` and the old forms unchanged.
- Status: **PR open**, waiting for human merge: https://github.com/joshbusta/durable-agents/pull/22. T-09 is stacked on it (merged in, not rebased).
- Handoff (cc, 14:52): Works: `_RUN_ID_RE = (?:cc|devin|nasiko)-emr-\d+|emr-42` in contracts + the mock LLM's copy; old forms unchanged. Verify: `make check` (211 on the branch). Live: the T-09 stand-in ran `nasiko-emr-1` end to end on Catalyst app ID `emr-reconciler-nasiko` (crash + resume, 1 re-run, 0 duplicates). Gotcha: `nasiko-emr-1` is now a finished instance on that app ID; start real Nasiko runs at `nasiko-emr-2`.

### T-09: Nasiko integration (**required**, human decision 14:10)
- Layer: L4   | Owner: cc   | Branch: cc/T-09-nasiko   | Est: 1.5h   | Claimed: 13:41, re-scoped 14:10
- Depends on: T-05b (merged). Needs Docker Desktop.
- Goal: a durable crash run visible in Nasiko with per-LLM-call tokens, the pre-crash vs. post-restart split, and proof that only the interrupted call is re-billed.
- Plan A (timebox 60 min from Nasiko reachable): package the agent for Nasiko (`nasiko/`: A2A entrypoint, AgentCard.json, Dockerfile) and run it there. LLM calls go through our ledger proxy inside the container, which injects the inbound A2A `traceparent` (per run_id) into Nasiko's gateway. Hard blockers → Plan B: no persistent volume across restart (Q-B), or no headless Dapr sidecar to Catalyst from the container (Q-C).
- Plan B (fallback, always ships): agent stays local; `scripts/publish_nasiko.py --run-id …` publishes the ledger to Nasiko after a run (OTLP spans with token attributes, or the Flows API), never from workflow code.
- Touches: nasiko/Dockerfile, nasiko/entrypoint.sh, nasiko/README.md, scripts/build_nasiko_zip.py, src/llm_ledger/proxy.py + src/llm_ledger/traceparent.py (env-gated gateway upstream + traceparent from T-22's registry, default off), tests/test_proxy_gateway.py, src/app.py (env-gated `setup_telemetry` only), .gitignore (`dist/`), .env.example, docs/changes/cc-T-09-nasiko.md; Plan B only: src/tracing.py, scripts/publish_nasiko.py. **Not** nasiko/a2a_server.py, nasiko/AgentCard.json (devin, T-22) or docs/DEMO.md (devin, T-23).
- Progress (cc, 14:55): Q-B yes (hosted Nasiko has a persistent mount, default /workspace). **Q-C yes, verified**: the worker needs no Diagrid CLI or sidecar, only `DAPR_GRPC_ENDPOINT`/`DAPR_HTTP_ENDPOINT`/`DAPR_API_TOKEN` (outbound gRPC to Catalyst); crash test `cc-emr-9` passed that way (load_queue not re-run, fetch_emr_state re-ran once, attach 200, verify-graph 0 duplicates). Container = proxy + worker restart loop + devin's T-22 adapter.
- Acceptance: after a `cc-emr-<n>` crash run, Nasiko shows the pre-crash and post-restart calls with tokens per LLM call, and only the interrupted call appears twice. Local demo unchanged (local crash test re-run at the end).
- Status: **merged** (PR #28, 16:26; test merge on main: `make check` 297 passed). ARCHITECTURE §2/§4 Q1 updated. Hosted Nasiko: uploaded + started on free-app (no writable volume → `/dev/shm` fallback mode, see nasiko/README.md); no full traced crash run there. Earlier status: **Waiting on human**: (1) `NASIKO_URL`/`NASIKO_EMAIL`/`NASIKO_PASSWORD` in `.env` (not there at 15:05); (2) `diagrid agent create emr-reconciler-nasiko` (see Questions); (3) the zip upload + deploy settings in the dashboard (nasiko/README.md table).
- Update (cc, 14:52): zip rebuilt (T-25 + T-09 + T-22 @958d69e), human uploading. Auth = `A2A_AUTH=platform` (`nasiko/platform_ingress.py`, human-confirmed; devin builds no second one). Stand-in on `emr-reconciler-nasiko`: `nasiko-emr-1` held call #3 → everything killed → restart on the same workspace, no re-seed → re-attach → completed; 12 calls, 2 boots, 1 re-run, 2 replayed, 0 duplicates. Transient: 14:45-14:47 `emr-reconciler` refused new instances ("failed to create workflow instance: context canceled") right after `emr-reconciler-nasiko` was created; OK again at 14:51 (`cc-emr-12`). Force-push refused, so T-09 merges T-25 instead of rebasing.
- Handoff (cc, 15:05):
  - Works: proxy gateway path (upstream override, traceparent+tracestate from T-22's registry, hold on 403/missing); `nasiko/Dockerfile` + `entrypoint.sh` (proxy + worker restart loop + devin's adapter, state on `/workspace`, seed only if empty); `scripts/build_nasiko_zip.py` (allowlist + secret scan, 44 files, 274 KB). Local stand-in of the zip's entrypoint (mock, no Docker): A2A `run cc-emr-10` → worker killed while the proxy held LLM call #3 → loop restart → A2A re-attach → completed; ledger 2 boots, **1 re-run, 2 replayed**, each tool START once, verify-graph 0 duplicates, 2 EMR agent records; second full boot on the same workspace did not re-seed and re-attach (A2A 1.0 `SendMessage`) returned the result.
  - Verify: `make check` (204 passed); `uv run pytest -q tests/test_proxy_gateway.py`; stand-in steps at the end of nasiko/README.md.
  - Left: deploy on Nasiko in mock (prove /workspace survives `nasiko restart`, crash/re-attach), then one live gpt-4o-mini crash run `cc-emr-1<nn>` and check per-call tokens in Nasiko observe; PR; ARCHITECTURE §2 Nasiko row + §4 Q1 after merge. Plan B (publish ledger via Flows API) stays the fallback.
  - Gotchas: Q-A hosted; Q-B persistent mount `/workspace`; Q-C yes (no CLI/sidecar needed); Q-D kill = `nasiko restart` while the proxy holds call #3 (a real container crash), re-attach = send `run <id>` again. Nasiko's gateway 403s calls for a finished flow, and T-22 answers "still running" after 150 s, so later calls wait in the proxy for the next `run <id>` (request to devin filed). Run IDs `cc-emr-1<nn>` (frozen contract rejects `nasiko-emr-<n>`). Docker Desktop was hung at 14:05 (`docker ps` never returned), so no local image build. From Nasiko's source: Flows API steps take no token field (tokens only in step text / flow totals); OTLP ingest needs an external-agent credential.

### T-11: Measure durable vs. naive (real numbers)
- Layer: L4   | Owner: **devin** (report + `/tokens` wiring; reassigned by human 13:55)   | Branch: devin/T-11-measure   | Est: 0.5h   | Claimed: 14:00
- Split: devin wires `/tokens` to `summarize()` and produces the report (after T-10b). **cc** runs the live durable crash run and the live baseline on the laptop (only cc can run Diagrid) and posts the ledger counts in TASKS.md.
- Depends on: T-07, T-10 (T-09 too, if Nasiko is unblocked)
- Touches: docs/TASKS.md (numbers in the handoff), src/worker_api.py (`/tokens` only), RESUME_BULLETS.md (local, untracked)
- Steps:
  0. Wire `GET /tokens` to T-10's `summarize()`, replacing the 501.
  1. One live (`gpt-4o-mini`) durable crash run, `cc-emr-<n>`, through the proxy with ledger marks.
  2. One live baseline run.
  3. Run `make token-report`.
  4. Record the measured calls, tokens, $ and recovery time in the handoff and update `RESUME_BULLETS.md` (check `.git/info/exclude` first).
- Acceptance: the `make token-report` output is pasted into the handoff. Tag `l4-green`.
- Status: devin part **merged** in PR #16 (https://github.com/joshbusta/durable-agents/pull/16): `GET /tokens?run_id=` returns `src.token_report.summarize($LLM_LEDGER_PATH, run_id)` (422 on a bad run_id, empty totals when there is no ledger). Steps 1-4 (live runs + numbers) are cc's; see T-10b's handoff for the commands.
- Handoff: _(empty)_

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

### T-03 (spec, done, see Done): ★ Synthetic fixtures + rules + mock EMR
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
  - Worker API rule: T-04 ships `/crash/run` and `/crash/kill`. The rest of ARCHITECTURE §5b is T-17.
- Acceptance:
  - `CRASH_AT=fetch_emr_state uv run diagrid dev run -f dev-emr.cc.yaml --approve`, then `curl -X POST localhost:8001/crash/run -H 'Content-Type: application/json' -d '{"id":"cc-emr-1","kill_after_seconds":5}'`. Restart, then re-issue.
  - `load_queue` lines do not reappear after the restart, and `fetch_emr_state` runs once more.
  - All entries are processed and the re-issue returns 200.
  - `make check` is green.
  - Tag `l2-green`.
- Handoff: _(empty)_

### T-05 (spec, done, see Done): LLM proxy (mock + live passthrough) + call ledger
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
  - Worker API rule: `/ledger/mark` stays on the proxy. The worker's `GET /tokens` (§5b) only **reads** `$LLM_LEDGER_PATH`, so keep the ledger line format stable. No extra proxy work.
- Gotcha: the exact request shape the Diagrid runner sends is unverified. cc confirms it during T-04/T-07 and files a Request if it differs.
- Acceptance: `make check`. The tests drive the server with the `openai` client against a full mock sequence for the fixture queue and assert ledger lines and segments.
- Handoff: _(empty)_

### T-06 (spec, done, see Done): Relate graph: connection, MERGE-only repo, seed, verify-graph, provenance
- Layer: L3   | Owner: devin   | Branch: devin/T-06-relate-graph   | Est: 2h
- Depends on: T-03 (fixtures)
- Touches: src/graph/, scripts/seed_graph.py, scripts/verify_graph.py, tests/test_graph.py, Makefile (`seed`, `verify-graph` stub lines only), pyproject.toml + uv.lock (add `relate-db` only)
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

### T-07 (spec, done, see Done): Wire Relate + mock EMR into the tools
- Layer: L3   | Owner: cc   | Branch: cc/T-07-wire-relate   | Est: 1h
- Depends on: T-04, T-06 (and T-03)
- Touches: src/tools/, src/app.py, src/worker_api.py (`/paper-entries`, `/provenance` only), src/stubs.py (delete)
- Contents:
  - Replace the stubs with `RelateDowntimeLog` + `MockEmr`.
  - Switch `/provenance` to the T-06 provenance query, and `/paper-entries` to `paper_entries.add_late_entry` (T-12).
  - Tools write the `Step`, `Decision`, `EmrWrite` and `Flag` nodes.
  - `write_entry` does check-then-write per ARCHITECTURE §5.
- Acceptance:
  - Run `RELATE_PATH=data/memory.cc.rl make seed`, then the T-04 crash test with `cc-emr-<n>`. After it, `RELATE_PATH=data/memory.cc.rl make verify-graph` shows 0 duplicates.
  - The provenance query lists one `EmrWrite` per `STILL_NEEDED` entry, plus a `Flag` for the `CONTRADICTED` entry.
  - Tag `l3-green`.
- Handoff: _(empty)_

### T-10 (spec, done, see Done): Naive baseline run + token report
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
  - Expose `summarize(ledger_path, app_log_path=None) -> dict` (shape: `/tokens` in ARCHITECTURE §5b), importable from `scripts/token_report.py` or `src/llm_ledger/report.py`. The CLI prints from it, and the worker's `/tokens` (wired in T-11) returns it.
- Acceptance: `make check`. `uv run python scripts/token_report.py --ledger tests/fixtures/ledger_sample.jsonl` prints the comparison table.
- Handoff: _(empty)_

### T-12 (spec, done, see Done): Paper-duplicate scenario (injection + end-to-end offline test)
- Layer: L5   | Owner: devin   | Branch: devin/T-12-paper-duplicate   | Est: 1h
- Depends on: T-06 (and T-03)
- Touches: src/paper_entries.py, scripts/inject_paper_duplicate.py, tests/test_paper_duplicate.py
- Contents:
  - `src/paper_entries.py: add_late_entry(entry_id) -> bool` accepts only IDs in `fixtures.LATE_ENTRIES`. It MERGEs the entry (`late: true`) into `$RELATE_PATH` with a fresh connection, returns whether it was new, and a second call is a no-op. The worker's `/paper-entries` (T-07), the supervisor (T-18) and the script all call it (Worker API rule).
  - `inject_paper_duplicate.py` is a thin CLI over `add_late_entry("E-004P")`. It **refuses** to run if `localhost:$APP_PORT` answers, because Relate allows one writer per file.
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
  2. While the app is dead, add E-004P from the dashboard. The dashboard routes the request to the supervisor's `POST /paper-entries` (T-18). Fallback without T-15/T-18: `uv run python scripts/inject_paper_duplicate.py`.
  3. Restart with the same ID (supervisor `POST /worker/restart`, or by hand).
- Acceptance:
  - After the restart, the `write_entry E-004` log shows `FLAGGED_DUPLICATE`.
  - The mock EMR has exactly one record per written entry and none for E-004.
  - `make verify-graph` is clean.
  - The provenance query shows the flag.
  - Tag `l5-green`.
- Handoff: _(empty)_

### T-16: Demo runbook, rehearsal, backup recording
- Layer: L6   | Owner: cc   | Branch: cc/T-16-rehearsal   | Est: 1h
- Depends on: T-13 (T-15 and T-18 optional)
- Touches: docs/DEMO.md, Makefile (`demo-reset` stub line only)
- Contents:
  - The demo is driven from the dashboard (T-15) when it is available, with curl from `test.http` as the fallback. Live-smoke T-15 against the real worker here.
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

### T-18: Worker supervisor (optional) — **CUT (human, 13:55)**
- Cut: the T-12 CLI script (`scripts/inject_paper_duplicate.py`) is the demo path for adding E-004P while the worker is down. Re-confirmed CUT (human, 14:12): the dashboard's script hint is the official E-004P path; ARCHITECTURE §2/§5 updated.
- Layer: L6   | Owner: cc   | Branch: cc/T-18-supervisor   | Est: 1h
- Depends on: T-17 (and T-12 for `add_late_entry`)
- Touches: scripts/supervisor.py, tests/test_supervisor.py, Makefile (new `supervisor` target only), .env.example (`SUPERVISOR_PORT`), AGENTS.md (one port-table row and the env var list: `SUPERVISOR_PORT` 8031 cc / 8131 devin / 8030 demo; via the PR, not direct to main)
- Contents:
  - An always-alive FastAPI process on `$SUPERVISOR_PORT`. It launches the worker (`diagrid dev run -f dev-emr.<agent>.yaml --approve`, with `.env` loaded) as a child process and keeps its pid.
  - `GET /worker` → `{state: up|down|starting, pid, restarts}`. "up" means the worker's `/health` answers.
  - `POST /worker/start` and `POST /worker/restart`. Before starting, it confirms the old pid has exited and `$APP_PORT` is free, because Relate allows one writer per file (AGENTS.md). It never starts a second worker.
  - `POST /paper-entries {entry_id}`: calls `paper_entries.add_late_entry` **only while the worker is down**, and returns 409 while it is up.
  - Optional flags:
    - `--auto-restart-after N` (seconds after an unexpected exit)
    - `--resume-id <id>`: after a restart, re-POSTs `/crash/run` with the same ID to attach
  - The supervisor never calls an LLM and never touches workflow history.
- Acceptance:
  - `make check`, with the child process mocked in tests.
  - Live run on `cc-emr-<n>` with `CRASH_AT=write_entry:E-004`: kill from the dashboard, add E-004P through the supervisor, restart through the supervisor. The run resumes with the same ID, `write_entry E-004` shows `FLAGGED_DUPLICATE`, and `make verify-graph` is clean.
- Handoff: _(empty)_

## Blocked

### T-28: README Nasiko line reflects what shipped (human, 15:07) — **superseded by T-31 (cc), 16:20**
- Layer: L5   | Owner: devin   | Branch: devin/T-28-readme-nasiko   | Est: 0.25h
- Depends on: T-09 merged (cc). **Do not start before T-09 merges.**
- Touches: README.md (Nasiko row only), docs/changes/devin-T-28-readme-nasiko.md
- Spec (human): change the README's Nasiko "Integration status: in progress (T-09)" to what actually shipped: Plan A (runs on Nasiko) or Plan B (publisher), using the wording from cc's T-09 handoff, not a guess.
- Handoff: _(empty)_

### T-08: Tracing interface + Nasiko backend — **CUT: folded into T-09 (cc) (human, 13:55)**
- Layer: L4   | Owner: devin   | Branch: devin/T-08-tracing   | Est: 1h
- Depends on: T-02 · **Blocked on mentor question Q1** (below). The `Tracer` interface, `NoopTracer` and `JsonlTracer` can be built now. Only the Nasiko backend waits.
- Touches: src/tracing.py, tests/test_tracing.py
- Acceptance: `make check`. The Nasiko backend is tested against mocked HTTP (`httpx.MockTransport`).
- Handoff: _(empty)_

### T-14: Clinician approval via custom workflow (stretch)
- Layer: L5   | Owner: cc   | Branch: cc/T-14-approval   | Est: 2h
- Depends on: T-13 · **Blocked on mentor question Q2.**
- Touches: src/approval_workflow.py, src/worker_api.py (`/approve`, replacing the T-17 501), src/graph/repo.py (`record_approval`; coordinate via Requests if T-06 is still open)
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

### T-35: dashboard shows the app name ChartOnce (human, 16:36)
- Layer: L6   | Owner: devin   | Branch: devin/T-35-chartonce-dashboard   | Est: 15m   | Claimed: 16:40
- Touches: src/dashboard/static/index.html (header/title only), tests/test_dashboard.py (one marker), docs/img/dashboard.png, docs/changes/devin-T-35-chartonce-dashboard.md
- Spec (human): make the new name ChartOnce prevalent and visible in the UI. Looks only; README header is cc's T-34.
- Status: **merged** (PR #32).
- Handoff (devin): dashboard tab title + favicon, logo and large "ChartOnce" header (tagline "EMR downtime reconciliation"), banner "ChartOnce worker down"; screenshot re-shot. Verify: `make check` (297 passed). Left: nasiko/AgentCard.json still names the agent `emr-downtime-reconciler` (what Nasiko shows); renaming it waits for a human decision since cc's T-09 registration uses that card.

### T-33: dashboard visual polish (human, 16:27)
- Layer: L6   | Owner: devin   | Branch: devin/T-33-dashboard-polish   | Est: 1h   | Claimed: 16:30
- Touches: src/dashboard/static/index.html (looks only), docs/img/dashboard.png (new), docs/changes/devin-T-33-dashboard-polish.md
- Spec (human): change only how it looks: same endpoints, buttons, IDs and polls. Dark theme with one accent colour, consistent spacing, system font stack; worker up green / down red with flatlined heartbeat / stale panels greyed; big-number token cards (durable vs naive, saved %); provenance table with the FLAGGED row highlighted and cited entries as chips; readable at 1280×720. Screenshot from a mock run. PR, no merge.
- Status: **merged** (PR #29).
- Handoff (devin): restyled `src/dashboard/static/index.html` only; same endpoints, poll, buttons and element IDs (new styling-only IDs `worker-pill`, `*-panel`). Verify: `make check` (297 passed); screenshot `docs/img/dashboard.png` at 1280×720 from a fake worker over `tests/fixtures`. Left: cc takes one live look on the real worker (kill → red/flatline/greyed panels → restart) before the rehearsal. Gotcha: the FLAGGED highlight keys on provenance `status == "FLAGGED"` (what `src/graph/repo.py` maps both FLAGGED_* outcomes to).

### T-29: docs/PITCH.md (human, 15:27)
- Layer: L6   | Owner: devin   | Branch: devin/T-29-pitch   | Est: 45m   | Claimed: 15:30
- Touches: docs/PITCH.md (new), docs/changes/devin-T-29-pitch.md
- Spec (human): 3-minute spoken script matching DEMO.md's three acts; one-slide outline (problem → design → the number); judge Q&A with short honest answers (@persist, Diagrid retry vs outage, the re-billed call, HIPAA, crash after the EMR write, rules vs LLM). Numbers as `make token-report` field-name placeholders, no invented figures.
- Status: **merged** (PR #26).
- Handoff (devin, 15:50): `docs/PITCH.md` has the script (~350 spoken words, same acts and timings as DEMO.md), one slide, and 6 Q&A answers. Numbers are `{durable.tokens}`-style placeholders for `make token-report --json` fields; on demo day read them from `make token-report ARGS="--run-id emr-42 --ledger data/llm_calls.jsonl"`. Left: a timed read-through by the presenter. Gotcha: if the report prints `no complete baseline`, say no savings number (the script says so).

### T-26b: Plan B steps read as finished (human, 15:27)
- Layer: L4   | Owner: devin   | Branch: devin/T-26b-done-steps   | Est: 15m   | Claimed: 15:30
- Touches: src/nasiko_publish.py, tests/test_nasiko_publish.py, docs/changes/devin-T-26b-done-steps.md
- Spec (human): if the Flows API can set a step's status, mark each step done; otherwise start each input_summary with "done ·" and complete the flow with the totals. Nasiko's flows.rs has no step-status route (only POST /flows/{id}/steps, inserted as `running`), so: the "done ·" prefix.
- Status: **merged** (PR #25).
- Handoff (devin, 15:45): did the fallback, not a status update: Nasiko's Flows API has no route to set a step's status (steps are inserted `running`). Every step's text now starts with `done · `, and the flow is completed with the totals as before. Verify: `uv run pytest -q tests/test_nasiko_publish.py` (9). Gotcha: in Nasiko's data the steps' `status` stays `running`.

### T-27: `make preflight` (human, 15:10)
- Layer: L5   | Owner: devin   | Branch: devin/T-27-preflight   | Est: 0.5h   | Claimed: 15:35
- Touches: scripts/preflight.py (new), Makefile (`preflight` line only), tests/test_preflight.py (new), docs/changes/devin-T-27-preflight.md
- Spec (human): read-only pre-demo check, pass/fail for: worker /health, LLM proxy up, ledger path writable, demo graph seeded, EMR mode = up, emr-42 not already used (via the worker API), dashboard reachable, NASIKO_URL reachable.
- Status: **merged** (PR #24); live check by cc pending.
- Handoff (devin, 15:50):
  - Works: `make preflight` prints PASS/FAIL for the 8 checks, exit 1 if any fails. GET only, creates no file, demo defaults (`data/`, 8000/8010/8020, `emr-42`), `.env` not read. Also FAILs if the proxy's `/health` reports a ledger other than `data/llm_calls.jsonl`.
  - Verify: `make check`, `uv run pytest -q tests/test_preflight.py` (7).
  - Gotchas: with the worker up, "graph seeded" only proves `data/memory.rl` exists (the worker holds the only connection); with it down, the emr-42 check FAILs as "cannot check". So run it once with everything up, after `make demo-reset`. `NASIKO_URL` must be exported in that shell.
  - Live check by cc: run `make preflight` on the laptop before the rehearsal with worker, proxy and dashboard up; expect 8/8.
  - Resume note: Added a one-command read-only pre-demo gate (8 PASS/FAIL checks over worker, proxy, ledger, graph, EMR, demo run ID, dashboard, Nasiko), covered by 7 offline tests.

### T-26: Plan B Nasiko publisher (human, 15:10)
- Layer: L4   | Owner: devin   | Branch: devin/T-26-nasiko-publish   | Est: 1h   | Claimed: 15:12
- Touches: src/nasiko_publish.py (new), scripts/publish_nasiko.py (new; human moved it from T-09's Plan B list to T-26, 15:10), tests/test_nasiko_publish.py (new), docs/changes/devin-T-26-nasiko-publish.md. **Not** nasiko/, src/llm_ledger/, src/app.py, src/tracing.py (cc, T-09).
- Spec (human): fallback if T-09's Nasiko deploy misses the 15:30 cutoff. `scripts/publish_nasiko.py --run-id <id> [--ledger PATH] [--dry-run]` publishes the run's LedgerRecords as one Nasiko flow via the Flows API under `$NASIKO_URL/api`: POST /flows, one POST /flows/{id}/steps per record (ts order, agent_name `llm:<model>`, depth = boot index, input_summary `boot <n> · hash <12> · <p>/<c> tok · $<usd>` + `RE-RUN`), POST /flows/{id}/complete with totals. Deterministic flow_id (re-publish never makes a 2nd flow). Auth `NASIKO_URL` + `NASIKO_TOKEN` (Bearer) from env only, never ~/.nasiko/config.json, never logged. `--dry-run` sends nothing. Re-run rules from src/token_report.py. MockTransport tests incl. the cc-emr-7 shape.
- Status: **merged** (PR #23). Not run against a live Nasiko; token source still a human decision.
- Handoff (devin, 15:35):
  - Works: `scripts/publish_nasiko.py` publishes the run's **durable** ledger lines as one flow `durable-agents-<run_id>` (create, one step per call in ts order with depth = boot index and ` · RE-RUN` on the re-billed call, complete with totals). Re-publish: finished flow → skipped, nothing sent; a half-published `running` flow → only the missing steps, then complete. `--dry-run` prints the exact requests, sends nothing, needs no token. API shapes from Nasiko's `server/src/flows.rs`.
  - Publish cc-emr-7: `NASIKO_URL=<nasiko base URL> NASIKO_TOKEN=<token> uv run python scripts/publish_nasiko.py --run-id cc-emr-7 --ledger data/llm_calls.cc.jsonl` (add `--dry-run` first to see the requests).
  - Verify: `make check` (286 passed), `uv run pytest -q tests/test_nasiko_publish.py` (9).
  - **Human decision still open: the token source.** `NASIKO_TOKEN` must be a credential Nasiko's `Claims` extractor accepts as `Authorization: Bearer` (a user session JWT works; whether an API/agent token does is unverified). Env only, never `~/.nasiko/config.json` or `.env`.
  - Gotchas: flows the sweeper timed out can't be resumed (skipped); naive-baseline lines are not published; `src/token_report.annotate()` is new and `side()` uses it (same output).
  - Resume note: Built a fallback Nasiko publisher that turns the append-only LLM ledger into one idempotent Nasiko flow per run (deterministic flow ID, resumable partial publish, re-billed call marked), covered by 9 offline tests.

### T-24: Judge-facing README (human, 14:12)
- Layer: L6   | Owner: devin   | Branch: devin/T-24-readme   | Est: 30m   | Claimed: 14:51
- Touches: README.md, docs/changes/devin-T-24-readme.md
- Spec (human): pitch, the four sponsor tools and why, "resume, then check before every write", honest claims pointing to `make token-report`, the §6b synthetic-data note, quickstart, credit to the Diagrid quickstart.
- Status: **Merged** (PR #21): https://github.com/joshbusta/durable-agents/pull/21. Update the README's Nasiko line once cc lands T-09.
- Handoff (devin, 15:05):
  - Works: README for judges: pitch, resume-then-check, sponsor-tool table, claims + `make token-report` evidence, §6b note (explicitly not a compliance claim), offline + live quickstart, Diagrid quickstart credit.
  - Verify: run the offline quickstart block in README (seed, verify-graph, token-report on the fixture); `make check` (199 passed).
  - Left (cc/human): update the Nasiko row once T-09 lands (now "in progress"); paste live T-11 numbers if you want them in the README (only `cc-emr-7` counts are quoted). README links docs/DEMO.md (#20) and nasiko/ (#19).
  - Resume note: Wrote the judge-facing README that states only measured, honest durability claims backed by a reproducible token-report command.

### T-23: Demo runbook + reset (human, 14:12)
- Layer: L5   | Owner: devin   | Branch: devin/T-23-demo-runbook   | Est: 1h   | Claimed: 14:36
- Touches: scripts/demo_reset.py (new), Makefile (`demo-reset` line only), tests/test_demo_reset.py (new), docs/DEMO.md, docs/changes/devin-T-23-demo-runbook.md
- Spec (human): `make demo-reset` backs up and recreates data/memory.rl + the demo EMR file, reseeds, EMR mode up, prints the exact emr-42 purge command (DaprWorkflowClient.purge_workflow); refuses if the worker answers /health. docs/DEMO.md: 3-act script, commands, dashboard clicks, timing, talking points, fallbacks, pre-demo checklist. **Needs live check by cc** (purge).
- Status: **Merged** (PR #20): https://github.com/joshbusta/durable-agents/pull/20. **Needs live check by cc** (purge command, one rehearsal of docs/DEMO.md).
- Handoff (devin, 14:50):
  - Works: `make demo-reset` refuses while `localhost:8000/health` answers; else moves `data/{memory.rl,emr.json,llm_calls.jsonl}` to `data/bak-<stamp>-*`, recreates + seeds, EMR mode `up`, prints the emr-42 terminate/purge one-liner. `ARGS=--dry-run` changes nothing. `docs/DEMO.md`: terminals, checklist, 3 acts, fallbacks, curl.
  - Verify: `make check` (204 passed), or `uv run pytest -q tests/test_demo_reset.py`.
  - cc: (1) run the printed purge command with the demo worker's Dapr env (worker up, before Start) and fix the one-liner in `scripts/demo_reset.py` if Catalyst needs other env; (2) rehearse DEMO.md once on `cc-emr-<n>` with cc's ports; (3) T-09 adds the Nasiko section to DEMO.md.
  - Gotchas: the reset also backs up the demo ledger (else a rehearsal's emr-42 lines skew the report and block `make baseline RUN_ID=emr-42`). Demo values are hard defaults; `.env` is not read. A2A adapter on 8030 in the demo.
  - Resume note: Built a one-command demo reset (backup, reseed, EMR mode, durable-instance purge) with a lock-safety refusal, plus a 3-act runbook with timed fallbacks, covered by 5 offline tests.

### T-22: A2A adapter for Nasiko (human, 14:12)
- Layer: L4   | Owner: devin   | Branch: devin/T-22-a2a-adapter   | Est: 1h   | Claimed: 14:16
- Touches (new files only): nasiko/a2a_server.py, nasiko/AgentCard.json, tests/test_a2a.py, docs/changes/devin-T-22-a2a-adapter.md. Not src/app.py, src/tracing.py, the Dockerfile or anything else on cc's T-09 branch.
- Spec (human): A2A server (port 8000) serving `/.well-known/agent-card.json` and JSON-RPC `message/send`; "run <id>" → worker `POST /crash/run`, "status <id>" → `GET /runs/{id}`, "report <id>" → `GET /tokens` + `GET /provenance`; worker 202 → "still running, ask again". Inbound W3C `traceparent` written to `$TRACEPARENT_REGISTRY` keyed by run_id, overwritten on every request (cc's proxy reads it). Tests with httpx.MockTransport.
- Status: **Merged** (PR #19, merged by devin on the human's "Merge #19 when green", 14:43): https://github.com/joshbusta/durable-agents/pull/19. **Needs live check by cc** on Nasiko. Final: `make check` 259 passed, `tests/test_a2a.py` 60.
- Handoff (devin, 14:35):
  - Works: `uv run python nasiko/a2a_server.py [--host] [--port 8000] [--worker $WORKER_URL]`; card at `/.well-known/agent-card.json` (version 0.1.0, `url` = `$A2A_PUBLIC_URL` or request base); JSON-RPC `message/send` (0.3, completed Task like Nasiko's crewai example) and `SendMessage` (1.0). "run/status/report <id>" → worker; 202 / read timeout → "still running, ask again"; worker down → text, not an error. Traceparent registry `$TRACEPARENT_REGISTRY` (default `data/traceparents.json`): `{run_id: {traceparent, tracestate, updated_at}}`, atomic overwrite per request; bad/missing header never clobbers. Format in `docs/changes/devin-T-22-a2a-adapter.md`.
  - Verify: `make check` (214 passed), or `uv run pytest -q tests/test_a2a.py`.
  - cc: (1) T-09 proxy: read the registry per LLM call by `find_run_id` and forward `traceparent`; (2) Dockerfile CMD `python nasiko/a2a_server.py --host 0.0.0.0` with `WORKER_URL` pointing at the worker; (3) External-agent option: set `A2A_PUBLIC_URL` to the tunnel URL; (4) add the new vars to `.env.example`.
  - Gotchas: `nasiko-emr-<n>` is not a valid run ID (frozen contract: `(cc|devin)-emr-N|emr-42`), so the worker returns 400; use `cc-emr-<n>`. `A2A_PORT` 8000 = demo `APP_PORT`: move one of them on the laptop. No a2a-sdk dependency (hand-rolled JSON-RPC on FastAPI/httpx).
  - Resume note: Exposed the durable agent to Nasiko over the A2A protocol (agent card + JSON-RPC message/send) as a thin HTTP adapter that propagates the inbound W3C trace context per run for gateway tracing, covered by 15 offline tests.
- Handoff update (devin, 14:40, human decision on #19): card declares an HTTP bearer scheme and stays public; with `A2A_TOKEN` set, `POST /` needs `Authorization: Bearer $A2A_TOKEN` (401 otherwise, constant-time, never logged). **Refuses to start (exit 2) when bound beyond 127.0.0.1/localhost/::1 or with `TUNNEL=1` and no `A2A_TOKEN`**. Only `^nasiko-emr-\d+$` run IDs (others get help text, no worker call); `A2A_MAX_RUNS_PER_HOUR` (10) new runs/hour, re-attach free; worker client hook allows only run/status/tokens/provenance. Verify: `make check` (251 passed), `uv run pytest -q tests/test_a2a.py` (52).
  - cc (T-09): ~~blocked on a contract change~~ superseded 14:45, see next update.
  - Resume note: Exposed the durable agent to Nasiko over A2A as a thin HTTP adapter with bearer auth, fail-closed startup when exposed, a forwarding allow-list and a new-run rate limit, propagating W3C trace context per run; covered by 52 offline tests.
- Handoff update (devin, 14:55, human decision 14:43): `run` stays open until the run finishes, capped by `A2A_RUN_WAIT_SECONDS` (120): polls `GET /runs/<id>` every 2 s through worker restarts, then "still running, ask again". No `A2A_RUN_ID_PATTERN`, no `A2A_AUTH` mode: cc's T-25 makes the worker accept `nasiko-emr-<n>`, and cc's `nasiko/platform_ingress.py` handles Nasiko auth with the adapter on loopback, unchanged. Verify: `make check` (257 passed), `uv run pytest -q tests/test_a2a.py` (58).
  - cc (T-09): your one-message-one-flow request is done; Nasiko's request timeout must exceed `A2A_RUN_WAIT_SECONDS`, or lower it.

### T-10c: one baseline per run ID, enforced in code (human decision on #16, 13:42)
- Layer: L4   | Owner: devin   | Branch: devin/T-10c-baseline-attempt   | Est: 0.75h   | Claimed: 13:45
- Touches: src/contracts.py (LedgerRecord: optional `baseline_attempt` + naive boot-id convention; contract change), scripts/baseline_run.py, src/token_report.py, scripts/token_report.py, tests/test_token_report.py, tests/test_contracts.py, docs/changes/devin-T-10c-baseline-attempt.md
- Spec (human): baseline refuses if the ledger already has naive records for the run ("baseline already recorded for <run_id>; use --replace to discard it and re-run"); `--replace` starts a new `baseline_attempt`, old one ignored, not deleted (ledger stays append-only); token_report counts only the latest complete attempt per run and prints which one; test: two attempts == latest alone. No edits to src/llm_ledger/ (cc).
- Status: **merged** in PR #18 (https://github.com/joshbusta/durable-agents/pull/18); ARCHITECTURE updated. **Needs crash test by cc.** **Contract change flagged for cc** (optional `LedgerRecord.baseline_attempt`).
- Handoff (devin, 14:10; replaces the 13:55 note after the human's #18 decision: Option 2, done-markers):
  - Works: `baseline_run.py` refuses a 2nd baseline for a run ID (stderr message as specified, exit 3); `--replace` / `make baseline RUN_ID=… ARGS=--replace` starts a new attempt `a<UTC>-<hex6>`; children use boot_id `naive_boot_id(attempt, n)` = `<attempt>__r<n>`, from which `LedgerRecord` fills `baseline_attempt` (cc's proxy unchanged). Only after run 2 exits 0 it writes `<data-dir>/baseline_done/<run_id>.<attempt>.json` atomically: `{run_id, baseline_attempt, finished_at, ledger_records, final_answer_sha256}`. `summarize()` uses the latest attempt with a marker whose `ledger_records` matches the ledger; others are listed as "incomplete attempt <id> ignored (...)" or superseded; with none it prints "no complete baseline for <run_id>" and no savings. `GET /tokens` returns `baseline {used, ignored}`.
  - Verify: `make check` (199 passed), or `uv run pytest -q tests/test_token_report.py -k "attempt or baseline or marker or savings"`.
  - cc: live T-11: `make baseline RUN_ID=cc-emr-<n>` twice (2nd refused), then `ARGS=--replace`; `make token-report ARGS="--run-id cc-emr-<n>"` must name the newer attempt. The report and the baseline must agree on `<data-dir>`: default `$BASELINE_DATA_DIR` or `data/naive`.
  - Gotchas: the worker's `/tokens` reads markers from `$BASELINE_DATA_DIR`/`data/naive` relative to its cwd. Pre-T-10c naive lines have no attempt, so they never count.
  - Resume note: Made durable-vs-naive token savings tamper-resistant: one baseline per run ID, and the report counts only an attempt with an atomic done-marker whose record count matches the append-only ledger, so a partial or repeated run never inflates savings. Covered by 12 offline tests and an offline proxy run.

### T-05b: Ledger on `LedgerRecord` + caller attribution + live crash test (follow-up to T-05)
- Layer: L4   | Owner: cc   | Branch: cc/T-05b-ledger   | Est: 1h   | Claimed: 14:05
- Depends on: T-05 (merged, PR #10), L4 contract (`LedgerRecord`, on main)
- Touches: src/llm_ledger/ledger.py, src/llm_ledger/proxy.py, scripts/run_llm_proxy.py, tests/test_llm_ledger.py, src/agent.py (`configure_llm_routing` only), Makefile (`llm-proxy` line only), .env.example, docs/changes/cc-T-05b-ledger.md. Not `src/llm_ledger/report.py` / `scripts/token_report.py` / `scripts/baseline_run.py` (T-10b, devin).
- Contents:
  - The proxy writes `LedgerRecord` lines. Callers identify themselves by URL path `/c/<segment>/<agent_id>/<pid>/<boot_id>/v1`, which `configure_llm_routing` builds from `LLM_BASE_URL` (proxy root) with a per-process `boot_id`. `run_id` comes from `find_run_id(messages)`, `prompt_hash` from `prompt_hash(messages, tools)`, and `usd` from `PRICE_IN_PER_MTOK`/`PRICE_OUT_PER_MTOK` (live only).
  - Segment marks (`/ledger/mark`) are replaced by `segment` + `boot_id`. Coordinate with T-10b.
- Acceptance: `make check`. Live (`gpt-4o-mini`) crash test on `cc-emr-<n>`: the ledger shows the pre-crash calls under boot_id A, exactly one re-run hash under boot_id B, and no repeats of finished calls. Counts in the handoff.
- Status: **merged** (PR #15, https://github.com/joshbusta/durable-agents/pull/15). ARCHITECTURE §2 proxy row updated on main.
- Handoff (cc):
  - Works:
    - The proxy writes `LedgerRecord` lines. Callers use `/c/<segment>/<agent_id>/<pid>/<boot_id>/v1` (`src/llm_ledger/caller.py`); plain `/v1` returns 400.
    - **run_id attribution:** the first run ID in the system/user messages (`find_run_id`). The task prompt always names it, and the runner gives no other channel (no headers, one `OPENAI_BASE_URL` per process).
    - `boot_id` is random once per process. `configure_llm_routing(segment)`: worker `durable`, baseline `naive`.
    - `LLM_SLOW_CALL=<n>` holds the n-th call of a run once, after it is ledgered (chaos knob for crashing mid-LLM-call).
    - `make run`: command-line env now wins over `.env`.
  - **Live crash test `cc-emr-7`** (gpt-4o-mini, killed while LLM call #3 was held):
    - Boot A (pid 18721): 3 calls, 3021+164 tokens, $0.000552.
    - Boot B (pid 19009): 3 calls, 4631+285 tokens, $0.000866.
    - **Exactly 1 re-run hash** (`56523a590680`, 1084+124 tokens, $0.000237). 2 replayed. **0 finished calls repeated.**
    - Total 6 calls, 7652+449 tokens, $0.001417.
    - Each tool START once across both processes. Attach 200. `verify-graph` 0 duplicates. 2 EMR agent records.
  - Verify:
    1. `make check` (153 passed).
    2. Start the proxy: `LLM_MODE=live LLM_PROXY_PORT=8011 LLM_LEDGER_PATH=data/llm_calls.cc.jsonl LLM_SLOW_CALL=3 LLM_SLOW_SECONDS=25 make llm-proxy`.
    3. Start the worker: `LLM_BASE_URL=http://localhost:8011/v1 LLM_MODE=live CRASH_AT=none make run`, then `/crash/run {"id":"cc-emr-<n>"}`.
    4. When the proxy prints `SLOW LLM CALL`, `POST /crash/kill`. Restart and re-attach.
    5. Group the ledger by `boot_id`.
  - Left: T-10b (devin) reads these lines. After #15 merges, cc updates ARCHITECTURE on main (§2 proxy row, §4 Q1 after T-09).
  - Gotchas:
    - A crash inside a **tool** re-runs 0 LLM calls (the LLM turn that asked for the tool is already in history). Use `LLM_SLOW_CALL` to show the 1-re-run case.
    - Live gpt-4o-mini batches tool calls, so a run is ~5 distinct prompts, not 11.
    - The proxy keeps running across worker restarts; restart the proxy to re-arm `LLM_SLOW_CALL`.
    - In `.env`, never put a comment after an empty value (`KEY=   # …`): python-dotenv reads the comment as the value.
  - Resume note: (cc) Built an attributed per-call LLM ledger (boot ID + prompt hash) that proves, in a live gpt-4o-mini crash test, exactly 1 interrupted call re-billed and 0 completed calls repeated after a hard kill and resume.

### T-15: Dashboard (chaos controls + run status + tokens + provenance)
- Layer: L6   | Owner: devin   | Branch: devin/T-15-dashboard   | Est: 2h
- Depends on: the endpoint contract in ARCHITECTURE §5b only, so it can start now against mocks. A live smoke test needs T-17 merged. T-18 (supervisor) is optional.
- Replaces the earlier "Chaos panel" spec. Under the Worker API rule, the dashboard no longer writes the mode file or runs scripts itself.
- Touches: scripts/dashboard.py, src/dashboard/ (FastAPI app + `static/index.html`), tests/test_dashboard.py, Makefile (new `dashboard` target only)
- Contents:
  - A separate process: a small FastAPI app on `$CHAOS_PORT`. It serves one page and proxies, server-side, to `--worker` (default `http://localhost:$APP_PORT`) and an optional `--supervisor` (default `http://localhost:$SUPERVISOR_PORT`, ignored if unreachable), for `--run-id`. Proxying server-side avoids CORS and makes "worker down" testable.
  - **HTTP only.** It never imports `src.app` or `src.tools` and never opens `.rl`, EMR or ledger files.
  - Chaos buttons:
    - Start / re-attach run (`POST /crash/run` with the same `--run-id`)
    - Kill (`POST /crash/kill`)
    - EMR up / down / flaky (`POST /emr/mode`)
    - Add paper entry E-004P: goes to the worker if it is up, else to the supervisor's `POST /paper-entries` if reachable, else disabled with the hint "run scripts/inject_paper_duplicate.py".
    - Approve: disabled while `/approve` returns 501.
    - Restart worker: shown only when the supervisor is reachable (`POST /worker/restart`).
  - Panels, polled about every 1s:
    - Run status (`GET /runs/{id}`): workflow status, per-step status, last 20 `>>> TOOL` lines.
    - Tokens durable vs naive (`GET /tokens`): calls, tokens, $, replayed vs re-run. Shows "pending" on 501. Uses AGENTS.md's wording ("no completed step is re-billed; only the interrupted step re-runs").
    - Provenance table (`GET /provenance`): write_key, status, entry, entry source, decision, rule, approved_by.
  - **Worker down:** when `GET /health` fails or takes longer than 1s, show a red "worker down" banner. Disable the buttons that need the worker. Keep the last-known panels, marked stale with the time of the last good read. Show the supervisor's worker state if it is reachable. Return to normal by itself when `/health` answers again.
  - **Worker "EKG" (a fun nod to the healthcare angle):** a small heart-monitor strip in the header, showing the worker's liveness as a heartbeat.
    - While `/health` answers, a green trace scrolls with a regular beat.
    - When the worker is down, the trace goes flat, the label reads "worker down", and the strip turns red. When `/health` answers again, the beat resumes.
    - It is driven only by the same `/health` poll as the banner, with no new endpoint. Plain canvas or SVG with no extra JS dependency.
    - No sound by default. If a beep is added, it must be opt-in and muted on load.
    - Label it "worker heartbeat". It is decoration for a process monitor, not a clinical display, and it shows no patient data.
- Acceptance: `make check`. `tests/test_dashboard.py` uses TestClient, with the worker and supervisor mocked by `httpx.MockTransport`, and covers:
  - worker up: all panels render
  - worker unreachable: the "worker down" state (which also drives the EKG flatline), worker buttons disabled, stale panels kept
  - paper entry routed to the supervisor while the worker is down
  - 501 from `/tokens` and `/approve`

  Marked "needs live smoke by cc" (done in T-16).
- Status: **merged** (PR #17, https://github.com/joshbusta/durable-agents/pull/17). ARCHITECTURE §2 updated on main (`arch: T-15`). Needs live smoke by cc (T-16).
- Handoff (devin):
  - Works: `make dashboard ARGS="--run-id <id> [--worker http://localhost:$APP_PORT] [--supervisor …]"` serves the page on `$CHAOS_PORT`. Panels: tokens (durable vs naive, saved, AGENTS.md claim), provenance (with flag + cites), and run status (steps + last 20 tool lines). Chaos buttons: run, kill, EMR up/down/flaky, E-004P (worker → supervisor → script hint), approve (disabled on 501), and restart (supervisor only). Worker-down state: banner, stale panels, disabled buttons, heartbeat flatline, and auto-recovery.
  - Verify: `make check` (163 passed); `uv run pytest -q tests/test_dashboard.py` (18 tests, worker/supervisor via `httpx.MockTransport`).
  - Left (cc, T-16 live smoke):
    1. Start the worker on `$APP_PORT`, then `make dashboard ARGS="--run-id cc-emr-<n>"`.
    2. Click Start, kill mid-run, and check that the banner and flatline show with panels kept stale.
    3. Restart the worker and check the panels go live again.
    4. Add E-004P while the worker is down. Without T-18 the button is disabled with the script hint, so run the script.
  - Gotchas: for the demo (`emr-42`, worker on 8000 per `dev-emr.demo.yaml`), T-16 must pass `--worker http://localhost:8000`, because the default follows `$APP_PORT` (8001 in cc's `.env`). `/api/run` answers 202 when the worker is still waiting on the run (>30s), so click again to attach. Cross-origin POSTs are refused (403). HTTP-only is enforced by `test_dashboard_is_http_only` (AST import check). Tokens/provenance render #16/#13 fields when present and degrade on current main. `/approve` is probed with `POST {}` at most every 10s, which is harmless while it is a 501 stub; T-14 should make an empty body a 422, not an action. `SUPERVISOR_PORT` is not in `.env.example` (not in T-15's touches); add it with T-18.
  - Resume note: Built a live ops dashboard for the durable agent (token savings, provenance with clinician-review flags, crash/chaos controls, worker heartbeat) as a pure HTTP client that keeps stale state through worker crashes, covered by 16 offline tests.

### T-10b: token_report + baseline_run on `LedgerRecord` (follow-up to T-10)
- Layer: L4   | Owner: devin   | Branch: devin/T-10b-ledger-report   | Est: 1h   | Claimed: 14:00
- Depends on: T-10 (merged, PR #11), the L4 contract (on main). The proxy side comes in cc's T-05b; build against `LedgerRecord` fixtures meanwhile.
- Touches: src/llm_ledger/report.py, scripts/token_report.py, scripts/baseline_run.py, tests/test_token_report.py, tests/fixtures/ledger_sample.jsonl, docs/changes/devin-T-10b-ledger-report.md
- Contents: read `LedgerRecord` lines instead of the old `{seq, segment-mark}` lines. Per run_id: **re-run** = a `prompt_hash` under ≥2 `boot_id`s; **replayed** = first-boot calls whose hash never reappears. Durable vs naive by `segment`. The baseline routes through the proxy with segment `naive`, using the same caller path as the worker (`/c/naive/<agent_id>/<pid>/<boot_id>/v1`; use the helper T-05b adds). Keep the `summarize()` shape for `/tokens` (T-11). Wording per AGENTS.md: "no completed step is re-billed; only the interrupted step re-runs".
- Acceptance: `make check`; `uv run python scripts/token_report.py --ledger tests/fixtures/ledger_sample.jsonl` prints durable vs naive with re-run and replayed counts.
- Status: **merged** (PR #16, https://github.com/joshbusta/durable-agents/pull/16, after cc's #15). ARCHITECTURE §2/§5b updated on main (`arch: T-10b`). Needs crash test by cc. Open question for the human: if the baseline runs twice for the same run ID, the report sums both runs (no attempt ID in `LedgerRecord`), so for now the rule is one baseline per run ID.
- Handoff (devin):
  - Works: `src/token_report.py` `summarize(ledger_path=None, run_id=None)` → `{run_id, durable, naive, saved, claim}`; each side `{calls, prompt_tokens, completion_tokens, tokens, usd, replayed, rerun, boots}`. Re-run = a call whose `prompt_hash` already appeared under an earlier `boot_id`; replayed = a first-boot call whose hash never reappears; `saved` is null until both sides have calls; with `run_id=None` it uses the newest durable run. `scripts/token_report.py` re-exports `summarize` and prints `Durable resume: X calls / Y tokens / $Z. Naive restart: … Saved: N tokens ($M, P%).` The baseline takes the durable run's ID, recreates its own seeded files under `data/naive/`, and each child calls `<proxy root>/c/naive/<agent_id>/<pid>/<boot_id>/v1`.
  - Verify: `make check` (147 passed); `uv run python scripts/token_report.py --ledger tests/fixtures/ledger_sample.jsonl`.
  - Gotchas: **merge #15 before #16.** Following cc's request, the baseline now calls `configure_llm_routing(segment="naive")`, the same line as #15. #16 merged together with #15 passes `make check` (155 passed), but on main alone the baseline child would fail. The tests chdir to tmp, so `.env` no longer leaks into later tests. Offline e2e (#15 + #16, mock proxy on 8111, `CRASH_AT=write_entry:E-004`, run `devin-emr-41`) gave naive: 21 calls, 37,241 tokens, 2 boots, 2 re-run hashes, 8 "replayed". The hash rule undercounts naive waste: after the restart, tool results differ (E-001..E-003 already written), so prompts diverge from the 3rd call on. Compare calls/tokens, not re-run counts, for naive. `src/llm_ledger/` is cc's per the human, so `summarize` lives in `src/token_report.py`, not `src/llm_ledger/report.py`. That module is untouched and superseded, and cc may delete it (ARCHITECTURE §5b will point at the new module after merge). The baseline cannot reach the proxy until T-05b accepts the `/c/...` path. It builds the caller URL itself because T-05b's helper isn't on main; switch to it when it lands. Still not `agent.kickoff` (runner activities without Dapr, same requests), as in T-10.
  - Left (cc): **demo numbers must come from a LIVE run that cc executes**: a live durable crash run `cc-emr-<n>`, then `make baseline RUN_ID=cc-emr-<n>` (same ID), then `make token-report ARGS="--run-id cc-emr-<n>"`. Paste the output into T-11.
  - Resume note: Built the durable-vs-naive token accounting (per-run re-run/replayed detection from prompt hashes across process boots, `$` cost, % saved) behind `GET /tokens` and a CLI, covered by 13 offline tests on a synthetic ledger. Real savings: [TBD: measure, live run by cc].
- Handoff: _(empty)_

### T-21: write_entry crash-timing guarantee + post-hoc duplicate flag + tests
- Layer: L5   | Owner: devin   | Branch: devin/T-21-write-timing   | Est: 1h   | Claimed: 13:45
- Depends on: T-07, T-12 (merged). **Needs crash test by cc.**
- Touches: src/tools/write_entry.py, tests/test_write_timing.py (new), docs/changes/devin-T-21-write-timing.md
- Contents (human's spec; ask under Questions if the scope is unclear):
  - **Crash-timing guarantee:** exactly one EMR record per write_key, whatever point inside `write_entry` the process dies at (before the EMR write, between the EMR write and `record_write`, after `record_write`). Prove each window with a test that simulates the crash and re-runs the tool.
  - **Post-hoc duplicate flag:** if a late paper duplicate (E-004P) appears after the write already landed, the re-run (`ALREADY_WRITTEN` path) still raises an OPEN DUPLICATE Flag citing both entries. Never undoes or auto-resolves the write.
- Acceptance: `make check`. Then cc runs the crash test.
- Status: **merged** (PR #14, https://github.com/joshbusta/durable-agents/pull/14). ARCHITECTURE §5/§7 updated on main (`arch: T-21`). **Needs crash test by cc.**
- Handoff (devin):
  - Works: (a) with `kill_after_seconds`, `slow_point` now kills on the tool's own thread (`crash._die` → `os._exit(1)` after `armed` seconds; the `arm_self_kill` daemon thread is gone). So `CRASH_AT=write_entry:E-004` always dies before any EMR access, even if kill_after > `CRASH_DELAY_SECONDS`. (b) Both `ALREADY_WRITTEN` paths re-read the downtime log. A late paper duplicate raises an OPEN `Flag {kind: DUPLICATE}` (or CONTRADICTION if the dose differs) citing e.g. E-004 + E-004P; the outcome stays `ALREADY_WRITTEN` with `flag_id`/`cited_entry_ids`, and the write is never undone. A clinician's flag status survives re-runs.
  - Verify: `make check` (155 passed); `uv run pytest -q tests/test_write_timing.py tests/test_crash.py`.
  - cc crash test: (1) `CRASH_AT=write_entry:E-004`, `POST /crash/run` with `kill_after_seconds` greater than `CRASH_DELAY_SECONDS`: the log shows `>>> CRASH` and no `>>> TOOL write_entry … COMPLETE` for E-004, and `data/emr.cc.json` has no record for `cc-emr-<n>:write:E-004`. Restart with the same ID: exactly one record, `make verify-graph` OK. (2) Post-hoc: let E-004 write, kill during a later step, inject E-004P, and restart. If `write_entry:E-004` re-runs, it returns ALREADY_WRITTEN with a DUPLICATE flag. (It only re-runs if E-004's write was the interrupted step, so aim the kill right after it, e.g. `CRASH_AT=none` plus a manual kill.)
  - Gotchas: `src/crash.py` and `tests/test_crash.py` were outside the listed Touches; the human allowed `src/crash.py` "if needed". Only paper entries trigger the post-hoc flag: `check_before_write(entry, [], others, key)` gets no EMR records, because the agent's own record is there.
  - Left: after merge, devin updates ARCHITECTURE §5 (write_entry steps) and the §3 crash notes on main.
  - Resume note: Made the EMR write-back exactly-once under any crash point, as measured by 10 offline crash-window tests (kill before/after the write, after the graph record, and self-kill timing), by moving the self-kill onto the tool thread and adding a post-hoc duplicate flag so late paper double-documentation is never hidden.

> **L4 plan (human, 13:55): the proof layer.** Diagrid discards token usage, so the LLM proxy + ledger is the only token record. Contract: `LedgerRecord` in `src/contracts.py` (one JSONL line per LLM call that actually executes; re-run = same `prompt_hash` under two `boot_id`s).
> - **cc:** T-05b ledger on `LedgerRecord` + live crash test (follow-up to T-05, merged in PR #10), then T-09 Nasiko integration attempt (30-min timebox).
> - **devin:** T-20 provenance shows flags + cited paper entries; T-21 `write_entry` crash-timing guarantee + post-hoc duplicate flag; T-10b/T-11 token_report + baseline_run on `LedgerRecord`.
> - **CUT:** T-18 supervisor (the T-12 CLI inject script is the demo path), T-08 (its Nasiko backend is folded into T-09).

### T-20: Provenance query shows flags + the cited paper entries
- Layer: L5   | Owner: devin   | Branch: devin/T-20-provenance-flags   | Est: 0.75h   | Claimed: 13:35
- Depends on: T-06, T-07 (merged)
- Touches: src/graph/queries.py (provenance query), tests/test_graph.py, docs/changes/devin-T-20-provenance-flags.md. Not `src/worker_api.py`: `/provenance` passes the rows through unchanged.
- Contents: each provenance row also carries the Flag behind a FLAGGED write (`flag_id`, `kind`, `status`) and the IDs of every paper entry the flag cites (e.g. E-004 + E-004P), opaque IDs only (§6b). Keep the existing columns and the `$run_id` filter; rows for unflagged writes keep the flag columns null.
- Acceptance: `make check`, with tests for a CONTRADICTION flag (cites E-003) and a DUPLICATE flag (cites E-004 + E-004P).
- Status: **merged** (PR #13, https://github.com/joshbusta/durable-agents/pull/13). ARCHITECTURE §6 query updated on main (`arch: T-20`).
- Handoff (devin):
  - Works: `provenance(conn, run_id)` rows gain `flag_id`, `flag_kind`, `flag_status`, `cites` (sorted cited DowntimeEntry IDs). All four are null for unflagged writes, still one row per write. `provenance_line(row)` returns `E-004 | FLAGGED | DUPLICATE | cites E-004, E-004P | decision STILL_NEEDED | not yet approved`. `/provenance` passes the new columns through unchanged.
  - Verify: `make check` (145 passed); `uv run pytest -q tests/test_graph.py -k end_to_end`.
  - Gotchas: the columns are named `flag_kind`/`flag_status` because `status` is already the write status. The Flag is joined via `EmrWrite.flag_id`, so a write must pass `flag_id` to `record_write` (write_entry already does).
  - Left: after merge, devin updates the §6 provenance query on main. Read-only query, no crash test needed.
  - Resume note: Made the provenance graph query surface the clinician-review punchline: each write row carries its flag kind/status and the cited paper entries. Covered by an end-to-end Relate test asserting the DUPLICATE (E-004 + E-004P) and CONTRADICTION (E-003) rows.

### T-17: Worker HTTP API (every demo action is an endpoint)
- Layer: L2   | Owner: cc   | Branch: cc/T-17-worker-api   | Est: 1h   | Claimed: 13:40
- Depends on: T-04 (merged, `l2-green`). Must keep the L2 crash test green.
- Touches: src/worker_api.py (new `APIRouter`), src/app.py (`include_router` + `app.state.workflow_client`), src/tools/_common.py (ring buffer of `>>> TOOL` lines), src/graph/conn.py (process-wide lock in `connect()`: a 2nd Relate connection in the same process fails at once with `storage locked`, so a dashboard poll could fail a tool), tests/test_worker_api.py, test.http, docs/changes/cc-T-17-worker-api.md. `/paper-entries` → `paper_entries.add_late_entry`; `/provenance` → `src.graph.queries.provenance`.
- Contents: implements every worker endpoint in ARCHITECTURE §5b.
  - `GET /health` → `{agent_id, pid}`.
  - `GET /runs/{id}`: workflow status from `DaprWorkflowClient`, per-step status, and the last 20 `>>> TOOL` lines (kept in a ring buffer in the worker).
  - `GET|POST /emr/mode`: reads/writes `<dir of EMR_PATH>/emr_mode.<AGENT_ID>`, the same file `MockEmr` reads (T-03). Rejects values outside `EmrMode`.
  - `POST /paper-entries {entry_id}`: only IDs in `LATE_ENTRIES`. Adds to the stub log until T-07. Idempotent.
  - `GET /provenance?run_id=`: rows shaped like the §6 provenance query, from the stub log until T-07.
  - `GET /tokens` and `POST /approve`: return 501 with `{"pending": "T-11"}` / `{"pending": "T-14"}`.
  - The endpoints add no LLM calls and leave the workflow untouched. They read and change state only through the same deps the tools use (`src/tools/deps.py`).
- Acceptance:
  - `make check`: `tests/test_worker_api.py` hits each endpoint with FastAPI TestClient, with the runner mocked. It covers 501 on `/tokens` and `/approve`, 422 on a bad mode or entry ID, and idempotent `/paper-entries`.
  - `test.http` has one request per endpoint.
  - The crash test still passes, and afterwards `curl localhost:8001/health`, `/runs/cc-emr-<n>`, `/emr/mode` and `/provenance?run_id=cc-emr-<n>` return 200.
- Status: **Done.** PR #12 merged (4e0a805). ARCHITECTURE §2/§3/§5b updated on main.
- Handoff (cc):
  - Works: all §5b worker endpoints in `src/worker_api.py`. Response shapes (for T-15):
    - `/health` → `{agent_id, pid}`.
    - `/runs/{id}` → `{id, status, steps: [{step, status}], tool_log}`. `status` is the Dapr status name, `NOT_FOUND` or `UNKNOWN`. `steps` = `load_queue`, `fetch_emr_state`, `reconcile_entry:E-n` (decision), `write_entry:E-n` (outcome).
    - `/emr/mode` → `{mode}`. `/paper-entries` → `{entry_id, added}`. `/provenance` → `{run_id, rows}`.
    - `/tokens` and `/approve` → 501 `{pending}`. Bad input → 422 `{error}` (or FastAPI's 422 for a bad body).
  - Fix in `src/graph/conn.py`: `connect()` holds a process-wide lock. Relate refuses a 2nd connection even in the same process (`storage locked`), so a dashboard poll could have failed a tool.
  - Live, `cc-emr-5` crash test with a 0.5s poller on 4 endpoints throughout: 233 × 200, 0 × 500, 0 `storage locked`. Only `write_entry E-004` re-ran. Attach 200. `verify-graph` 0 duplicates. 2 EMR agent records.
  - Verify: `make check` (106 passed). The live steps are in PR #12. Afterwards: `curl localhost:8001/health`, `/runs/cc-emr-<n>`, `/emr/mode`, `/provenance?run_id=cc-emr-<n>`.
  - Left: after the merge, cc updates ARCHITECTURE §2 (worker API row) and §5b on main. `/tokens` is wired in T-11, `/approve` in T-14.
  - Gotchas:
    - `tool_log` holds only lines printed by the **current** process. After a restart it shows just the re-run step, because replayed tools never print.
    - `POST /emr/mode` with `flaky` re-arms the 2 failures each time.
    - The mode file `data/emr_mode.cc` persists. Delete it on reset (T-16 `demo-reset`).
    - `/paper-entries` works on the worker only while it is up. While it is down, use the supervisor (T-18) or the T-12 script.
  - Resume note: (cc) Found and fixed a same-process lock contention in the embedded graph DB that would have failed agent tool calls under dashboard polling; proven with a regression test and a live crash run under 0.5s polling (233/233 live responses OK).

### T-10: Naive baseline run + token report
- Layer: L4   | Owner: devin   | Branch: devin/T-10-baseline-report   | Est: 1.5h   | Claimed: 13:45
- Touches: scripts/baseline_run.py, scripts/token_report.py, src/llm_ledger/report.py (new file only), tests/test_token_report.py, tests/fixtures/ledger_sample.jsonl, Makefile (`baseline`, `token-report` stub lines only), docs/changes/devin-T-10-baseline-report.md
- Status: **Done (needs crash test by cc).** PR #11 merged (7d1d95f).
- Handoff (devin):
  - Works:
    - `src.llm_ledger.report.summarize(ledger_path, app_log_path=None, baseline_log_path=None, run_id=None)` returns `{durable, naive, saved, claim}` for `/tokens` (T-17).
    - `make token-report ARGS="--app-log … --baseline-log …"` prints the table.
    - `make baseline RUN_ID=devin-emr-<n>` runs the naive full restart: `baseline:run1` is killed at `CRASH_AT`, then `baseline:run2` starts from zero.
  - Verify:
    - `make check` (97 passed).
    - `uv run python scripts/token_report.py --ledger tests/fixtures/ledger_sample.jsonl`
  - Deviation: the baseline child runs the Diagrid runner's own `call_llm_activity`/`execute_tool_activity` in a plain loop instead of `agent.kickoff`. Kickoff sends ReAct text with a different prompt, so it is neither mock-compatible nor a like-for-like token comparison.
  - For cc:
    - Run the baseline with the app stopped (or with its own RELATE_PATH/EMR_PATH) and a fresh run ID, with the proxy up and `LLM_BASE_URL` set.
    - Append the app log across restarts (`tee -a`) so replayed/re-run can be counted from `>>> APP START` lives.
  - Gotchas:
    - `saved` is `null` until the ledger has both `durable*` and `baseline*` segments.
    - Mock token counts are estimates (T-05); T-11 measures live.
  - Left: crash test by cc; T-17 wires `/tokens` to `summarize()`.
  - Resume note: Built a durable-vs-naive token/$ report and a crash-matched naive baseline. In a local mock run with `CRASH_AT=write_entry:E-004`, the naive restart paid for 21 LLM calls vs 10 + the interrupted turn for durable [cc to measure on Diagrid].

### T-05: LLM proxy (mock + live passthrough) + call ledger
- Layer: L2   | Owner: devin   | Branch: devin/T-05-llm-proxy   | Est: 1.5h   | Claimed: 13:30
- Touches: src/llm_ledger/, scripts/run_llm_proxy.py, tests/test_llm_ledger.py, Makefile (`llm-proxy` stub line only), docs/changes/devin-T-05-llm-proxy.md, .env.example (`MOCK_CALLS_PER_TURN` line)
- Status: **Done (needs crash test by cc).** PR #10 merged (50cb0be).
- Handoff (devin):
  - Works: `make llm-proxy` (`scripts/run_llm_proxy.py`, reads `./.env` for unset vars) serves `POST /v1/chat/completions`, `POST /ledger/mark {label}` and `GET /health` on `$LLM_PROXY_PORT`.
    - Mock mode: native tool calls in the order load_queue → fetch_emr_state → reconcile_entry ×N → write_entry ×N (every entry) → summary. It retries a tool result starting with `Error` up to 3×, and an entry whose reconcile never succeeds gets no write (reported as ERROR). `MOCK_CALLS_PER_TURN` batches calls.
    - Live mode: forwards to OpenAI and ledgers the real `usage`.
    - Ledger line: `{seq, ts, mode, model, prompt_tokens, completion_tokens, segment}`. The segment lives in `<ledger>.segment`.
  - Verify: `make check` (102 passed). Manual check: `LLM_MODE=mock LLM_PROXY_PORT=8111 LLM_LEDGER_PATH=data/llm_calls.devin.jsonl make llm-proxy`, then `curl -XPOST localhost:8111/v1/chat/completions -H 'content-type: application/json' -d '{"model":"gpt-4o-mini","messages":[{"role":"user","content":"run_id devin-emr-7"}]}'` returns a `load_queue` tool call and one ledger line.
  - For cc (crash test): run `make llm-proxy` and set `LLM_BASE_URL=http://localhost:8011/v1` for the app.
    - Mark segments around the crash: `curl -XPOST localhost:8011/ledger/mark -d '{"label":"durable:pre-crash"}' -H 'content-type: application/json'`, then `durable:post-restart` after the restart.
    - Expected: the post-restart segment holds only the calls that were not finished (the interrupted turn + the rest).
  - Gotchas:
    - The mock finds the run_id by regex (`cc-emr-<n>|devin-emr-<n>|emr-42`) in the user/system messages, and returns 400 without one.
    - `stream=true` returns 400 (the runner never streams).
    - Mock token counts are a deterministic ~chars/4 estimate, not real tokens. Use live for real numbers (T-11).
    - The proxy default port is 8010 when `LLM_PROXY_PORT` is unset.
  - Left: crash test with the proxy (cc). Then T-10 (devin) builds `summarize()` on this ledger.
  - Resume note: Built an OpenAI-compatible mock/live LLM proxy with a per-call JSONL token ledger. It is the only token record for the durable runner and is verified through the real litellm path, covered by 15 offline tests.

### T-19: Conflict-free docs (changelog files per PR; ARCHITECTURE body edits go to main)
- Layer: process   | Owner: cc   | Branch: cc/T-19-docs-no-conflicts   | Est: 0.25h   | Claimed: 13:25 (human asked for it)
- Touches: AGENTS.md (rules 5, 6, new rule 10, DoD #4), docs/ARCHITECTURE.md (header sentence, §7 layout line, Changelog section → pointer), docs/changes/ (new)
- Why: every PR appended to the one changelog list at the bottom of ARCHITECTURE.md, so parallel PRs from cc and devin always conflicted.
- Status: **Done.** PR #9 merged (522b776).
- Handoff (cc):
  - Works:
    - The new rules (once #9 merges): **PR branches never edit `docs/ARCHITECTURE.md` or `docs/TASKS.md`.** ARCHITECTURE body edits go to `main` as a small `arch: T-XX …` commit right after your PR merges (AGENTS.md rule 5).
    - Each PR that changes behavior/interfaces/layout adds `docs/changes/<branch name, / → ->.md` (rule 10).
    - The 10 old changelog lines were moved verbatim into `docs/changes/`.
  - Verify: `make check` (no code change). `cat docs/changes/*-*.md | sort` lists all entries. PR #8 already follows the new rules and is mergeable alongside #9.
  - Left: nothing. After #8 merges, cc pushes #8's ARCHITECTURE body edits to main.
  - Gotchas:
    - **devin:** if an open branch of yours edits ARCHITECTURE.md, move the changelog line into `docs/changes/<your-branch>.md`, restore ARCHITECTURE.md to main's version on the branch, and push the body edit to main after the merge.
    - Direct pushes to main still need `git pull --rebase` first. TASKS.md can still conflict between direct pushes, but a rebase of a small commit is trivial.

### T-07: Wire Relate + mock EMR into the tools
- Layer: L3   | Owner: cc   | Branch: cc/T-07-phase2 (phase 1 was cc/T-07-wire-backends)   | Est: 1h   | Claimed: 12:46, phase 2 13:05
- Touches (phase 2): src/tools/deps.py, src/stubs.py (delete), tests/test_tools.py, dev-emr.cc.yaml + dev-emr.demo.yaml (`RELATE_PATH`/`EMR_PATH` env lines only), docs/ARCHITECTURE.md. Not `src/app.py` / `src/worker_api.py` (T-17 is unclaimed; `/paper-entries` + `/provenance` wiring moves to T-17, since the endpoints don't exist yet).
- Status: **Done.** Phase 1 PR #6, phase 2 PR #8 merged (a0bdae4); tagged `l3-green`. ARCHITECTURE updated on main (2968816).
- Handoff (cc, phase 2):
  - Works: `build_deps()` defaults to `RelateDowntimeLog` at `$RELATE_PATH` (fallback `data/memory.<AGENT_ID>.rl`). `src/stubs.py` is deleted. Tool tests run on a seeded temp `.rl`, and late entries go in via `repo.upsert_entry`. The dev yamls set `RELATE_PATH`/`EMR_PATH` (demo: `data/memory.rl`, `data/emr.json`).
  - Crash test `cc-emr-4`, `CRASH_AT=write_entry:E-004`, `kill_after_seconds: 5`:
    - Across both processes, every tool START appears once except `write_entry E-004` (2: the interrupted step).
    - EMR has exactly 2 agent records (E-001, E-004).
    - `make verify-graph`: `OK: 0 duplicates`.
    - Provenance: 4 EmrWrites (DONE/SKIPPED/FLAGGED/DONE), plus an OPEN CONTRADICTION Flag citing E-003.
    - Attach returned 200.
  - Verify: `make check` (75 passed). `rm -f data/emr.cc.json data/memory.cc.rl && RELATE_PATH=data/memory.cc.rl make seed && CRASH_AT=write_entry:E-004 make run`, then `/crash/run {"id":"cc-emr-<n>","kill_after_seconds":5}`, restart, re-issue. Stop the app, then `RELATE_PATH=data/memory.cc.rl make verify-graph`.
  - Left: `/paper-entries` and `/provenance` wiring moved to T-17 (the endpoints don't exist yet). Tag `l3-green` after #8 merges.
  - Gotchas:
    - **Seed before every fresh run.** `list_queue` reads the graph, so an unseeded `.rl` gives an empty queue.
    - Reset both files together (`data/emr.cc.json` + `data/memory.cc.rl`).
    - Stop the app before `make seed` / `make verify-graph` (one opener per `.rl`).
    - Only `load_queue` and `fetch_emr_state` write `Step` nodes (2 per run). The per-entry tools record Decision/EmrWrite/Flag instead.
  - Resume note: (cc) Crash test on the Relate-backed agent: killed mid-write, resumed with the same workflow ID, 1 of 10 tool executions re-ran, 0 duplicate graph nodes/edges, 0 duplicate EMR writes.
- Handoff (cc, phase 1):
  - Works: tools run on the real `MockEmr` (JSON, survives crashes), `src.rules` and `src.fixtures`, all wired in `src/tools/deps.py::build_deps()`. The log is still `InMemoryDowntimeLog` over the fixtures.
  - Crash test `cc-emr-3`, `CRASH_AT=write_entry:E-004`, `kill_after_seconds: 5`:
    - E-001's write landed before the crash and was not repeated.
    - Only `write_entry E-004` re-ran.
    - `data/emr.cc.json` has exactly 2 agent records (`EMR-cc-emr-3:write:E-001`, `…:E-004`).
    - Attach returned 200.
  - Verify: `make check` (62 passed). `rm -f data/emr.cc.json && CRASH_AT=write_entry:E-004 make run`, then `/crash/run {"id":"cc-emr-<n>","kill_after_seconds":5}`, restart, re-issue.
  - Phase 2 (after #5):
    - `log=RelateDowntimeLog()` in `build_deps`, then delete `src/stubs.py`.
    - Point tests at a temp `.rl`.
    - `make seed` before running, stop the app, crash test, then `make verify-graph`.
    - Tag `l3-green`.
  - Gotchas:
    - **The EMR file persists between runs.** A new run ID against an old `data/emr.cc.json` correctly sees earlier agent writes as already in the EMR (`SKIPPED_DONE`). Delete it before a fresh scenario (`make demo-reset` in T-16).
    - Live LLM finding: without the stricter prompt, `gpt-4o-mini` skipped `write_entry` for DONE_ON_PAPER and reported the outcome itself. The prompt now forbids that. The mock LLM (T-05) should also call `write_entry` for every entry.

### T-12: Paper-duplicate scenario (injection + end-to-end offline test)
- Layer: L5   | Owner: devin   | Branch: devin/T-12-paper-duplicate   | Est: 1h   | Claimed: 12:54
- Touches: src/paper_entries.py, scripts/inject_paper_duplicate.py, tests/test_paper_duplicate.py
- Status: **Done.** PR #7 merged (744d787).
- Handoff (devin):
  - Works: `src/paper_entries.py: add_late_entry(entry_id, path=None) -> bool` (ValueError for IDs outside `LATE_ENTRIES`). `scripts/inject_paper_duplicate.py [ENTRY_ID]` (default E-004P) exits 2 if `localhost:$APP_PORT` answers. The offline test runs the real `reconcile_entry_impl` / `write_entry_impl` on MockEmr + RelateDowntimeLog + rules: E-004 STILL_NEEDED → inject → FLAGGED_DUPLICATE, no EMR write, and one OPEN DUPLICATE Flag citing E-004 + E-004P. A re-run returns the same result.
  - Verify: `make check` (82 passed). `RELATE_PATH=data/memory.devin.rl make seed && RELATE_PATH=data/memory.devin.rl APP_PORT=8101 uv run python scripts/inject_paper_duplicate.py && RELATE_PATH=data/memory.devin.rl make verify-graph`.
  - For T-07/T-17: switch `/paper-entries` to `add_late_entry` (returns `added`). Map its ValueError to 422.
  - Gotchas: the CLI reads `RELATE_PATH`/`APP_PORT` from `./.env` when they are unset. `APP_PORT` otherwise defaults to 8000 (the demo port), so set it for agent runs or the refusal check looks at the wrong port. Late entries never appear in `list_queue`.
  - Left: T-13 on Diagrid (cc).
  - Resume note: Built a fault-injection path for the paper-duplicate scenario. It is proven by an offline end-to-end test in which check-then-write flags the duplicate (0 EMR writes, 0 graph duplicates on re-run), covered by 10 tests.

### T-06: Relate graph: connection, MERGE-only repo, seed, verify-graph, provenance
- Layer: L3   | Owner: devin   | Branch: devin/T-06-relate-graph   | Est: 2h   | Claimed: 12:45
- Touches: src/graph/, scripts/seed_graph.py, scripts/verify_graph.py, tests/test_graph.py, Makefile (`seed`, `verify-graph` stub lines only), pyproject.toml + uv.lock (add `relate-db` only)
- Status: **Done.** PR #5 merged (8efaa69).
- Handoff (devin):
  - Works: `src/graph/conn.py` (`with connect() as conn`, fresh per call). `src/graph/repo.py` (`RelateDowntimeLog` implements `DowntimeLog`, MERGE-only; `upsert_entry(conn, entry) -> bool` for T-12). `src/graph/seed.py`. `src/graph/queries.py` (`provenance(conn, run_id=None)`, `duplicate_report`). `make seed` / `make verify-graph` are real now. Adds `relate-db==1.6.0`.
  - Verify: `make check` (72 passed) `&& RELATE_PATH=data/memory.devin.rl uv run python scripts/seed_graph.py` (run twice) `&& RELATE_PATH=data/memory.devin.rl make verify-graph` → `OK: 0 duplicates`.
  - For T-07: `Deps(emr=MockEmr(os.environ["EMR_PATH"]), log=RelateDowntimeLog(), reconcile=lambda run_id, e, r: rules.reconcile(e, r, run_id), check_before_write=rules.check_before_write)`. Run `make seed` before the first run, because `list_queue` reads the graph.
  - Gotchas:
    - `make seed` / `make verify-graph` use `$RELATE_PATH` from the environment, falling back to `.env` only when it is unset.
    - `verify-graph` exits 1 if the file is missing.
    - Relate locks the file to one opener, so stop the app before running `verify-graph` / `seed`.
    - If `reconcile_entry` re-runs *after* its write landed (e.g. the LLM calls it again), the fresh EMR now holds the written record. The Decision would then be overwritten to DONE_ON_PAPER. A Dapr replay doesn't re-run finished activities, so this only matters for a naive re-run.
  - Left: T-07 wiring + crash test (cc).
  - Resume note: Built a MERGE-only Relate provenance graph plus a duplicate verifier (0 duplicates after double seed and a replayed end-to-end run), covered by 12 offline tests.

### T-03: ★ Synthetic fixtures + rules + mock EMR
- Layer: L2   | Owner: devin   | Branch: devin/T-03-rules-emr   | Est: 1.5h   | Claimed: 12:38
- Touches: src/fixtures.py, src/rules.py, src/emr_mock.py, tests/test_rules.py, tests/test_emr_mock.py
- Status: **Done.** PR #3 merged (b8e3e8c).
- Handoff (devin):
  - Works: `src/fixtures.py` contains 5 fake patients, encounters, orders, meds, 3 EMR records and `DOWNTIME_QUEUE` E-001..E-004. `EXPECTED_DECISIONS` maps them to STILL_NEEDED / DONE_ON_PAPER / CONTRADICTED / STILL_NEEDED. `E_004P` (`late=True`) is in `LATE_ENTRIES` only. `src/rules.py` has pure `reconcile` / `check_before_write`. `src/emr_mock.py` has `MockEmr(path)`, implementing `EmrClient`. It writes atomically, is idempotent by `write_key`, and supports up/down/flaky modes.
  - Verify: `make check` (60 passed on main after merge).
  - Interface notes for T-04: `rules.reconcile(entry, emr_records, run_id)` takes an extra `run_id` (needed for `ReconcileResult.decision_id`). Build the written record with `emr_mock.record_from_entry(entry, write_key)`, whose ID is `EMR-<write_key>`. Down/flaky failures raise `emr_mock.EmrUnavailable`. `MockEmr(path)` seeds itself from `fixtures.EMR_RECORDS` when the file doesn't exist. Reset = delete `$EMR_PATH`.
  - Gotchas: the mode file is `<dir of EMR_PATH>/emr_mode.<AGENT_ID>` and is re-read on every call. The flaky counter is per process and per (EMR path, operation), so the 3rd attempt of each op succeeds; tests call `emr_mock.reset_flaky_counters()`. Vitals never count as a conflict. `check_before_write` puts the `write_key` match before the duplicate check, so a retry after a successful write returns ALREADY_WRITTEN, not FLAG_DUPLICATE.
  - Left: nothing for T-03. Not runtime code, so no crash test needed.
  - Resume note: Built deterministic, LLM-free reconciliation rules and an idempotent, fault-injectable mock EMR (up/down/flaky), covered by 23 offline tests.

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

- cc → devin (T-10b): `tests/test_token_report.py` runs `token_report.main()`, which calls `load_dotenv(./.env)` and leaks the developer's `.env` into `os.environ` for every later test. With a local `.env` containing `LLM_BASE_URL=   # comment`, `test_baseline_needs_the_proxy` fails (python-dotenv reads the comment as the URL). Please isolate it, e.g. `monkeypatch.chdir(tmp_path)` before `main()`, or patch `load_dotenv`. Also: PR #15 already changes `scripts/baseline_run.py` to `configure_llm_routing(segment="naive")`, and `/ledger/mark` is now a no-op, so drop the `mark()` calls in T-10b.
- devin → cc (T-21 / PR #14, Devin Review finding): the post-hoc duplicate flag returns `ALREADY_WRITTEN` with a non-null `flag_id`. The mock's final summary in `src/llm_ledger/mock.py` counts only `FLAGGED*` outcomes, so please also count write results whose `flag_id` is set. Provenance already shows it via PR #13.

- cc → devin (T-22): T-09 runs your adapter as the container entrypoint (`python nasiko/a2a_server.py --host 0.0.0.0 --port $PORT --worker http://127.0.0.1:$APP_PORT`) and the proxy reads `$TRACEPARENT_REGISTRY` in your format, forwarding `traceparent` + `tracestate`. Note: Nasiko's gateway refuses calls for a **finished** flow, and your "still running, ask again" reply ends the flow, so LLM calls after it wait in the proxy until the next `run <id>` message. That works, but a run then spans several flows. If cheap, keep the request open until the run ends (e.g. re-POST /crash/run on 202 up to `A2A_RUN_TIMEOUT_SECONDS`) so one message = one flow.
- cc → devin (T-23): T-09 documents the Nasiko path in `nasiko/README.md` (not docs/DEMO.md, which is yours); please link it from the DEMO.md Nasiko/fallback section.

- cc → devin (T-22, 14:45): for an UPLOADED Nasiko agent, the platform sends no bearer (agent_proxy.rs strips `authorization`; card credentials go to External agents only) and the server is the sole ingress. So T-09 runs your adapter on 127.0.0.1:8002 behind `nasiko/platform_ingress.py` (0.0.0.0:8000, `A2A_AUTH=platform`, POST needs Nasiko's `x-user-id`). If you want it first-class, an explicit `A2A_AUTH=platform` mode in a2a_server.py would replace the ingress; no change needed otherwise. → **devin (human decision 14:43):** the ingress stays separate for today; we can fold it into the adapter after the event. The adapter stays on loopback, unchanged.

- cc → devin (T-23, 15:40): DEMO.md terminal W needs `LLM_LEDGER_PATH=data/llm_calls.jsonl` too: dev-emr.demo.yaml does not set it, so `make run` takes .env's cc ledger and `/tokens` (dashboard token panel) reads the wrong file. Verified while starting the backup-video stack.

- cc → devin (T-35, 16:58): `docs/img/dashboard.png` is shot over `tests/fixtures`, but the header says run `cc-emr-7`, a real run whose measured numbers differ (README: 3 + 3 calls; screenshot: 12 calls, 38.7% saved). Judges see it beside the measured 41.8% (cc-emr-31). Please use a clearly fake run ID in the fixture shot (e.g. `devin-emr-0`); cc's T-34 adds a README caption saying the image is sample data meanwhile.

## Questions for human

- Please connect Devin to the GitHub repo `joshbusta/durable-agents` (private). An OpenAI key in Devin's secret store is optional, because Devin works with `LLM_MODE=mock`.
- Can you run a second Devin session? If so, T-05 can run in parallel with T-03 → T-06.
- `diagrid login` needs you in a browser at the start of T-01, and Docker Desktop needs to be started before T-09.
- (cc, T-09) Please run once: `diagrid agent create emr-reconciler-nasiko --project durable-agents --wait`, then give the container its token as a Nasiko secret (cc can print the command; the token is never shown in chat). A separate Catalyst app ID keeps the Nasiko container from picking up the laptop worker's workflow activities. My attempt was blocked by the permission classifier.
- (cc, T-09, 14:45) **Blocks every Nasiko run:** T-22 now accepts only `nasiko-emr-<n>`, but `validate_run_id` (and `find_run_id`, which the ledger and traceparent lookup use) accept only `(cc|devin)-emr-<n>|emr-42`; verified: `run nasiko-emr-1` → worker 400. Proposed one-line contract change: `_RUN_ID_RE = (?:cc|devin|nasiko)-emr-\d+|emr-42` + tests (T-25). Who does it? → **human 14:43:** cc does it as T-25; T-22 keeps `^nasiko-emr-\d+$`.

## Known-good checkpoints

_(git tags that demo correctly, with the command that demos them)_

- `l1-green` (851a4da): unchanged quickstart crash test. `make l1-app`, then follow `make crash-test` with a fresh `cc-l1-<n>`.
- `l2-green` (ace4b22): domain agent on stubs. `CRASH_AT=fetch_emr_state make run`, then `/crash/run {"id":"cc-emr-<n>","kill_after_seconds":5}`, restart, re-issue.
- `l3-green` (a0bdae4): tools on the Relate graph + JSON MockEmr. `rm -f data/emr.cc.json data/memory.cc.rl && RELATE_PATH=data/memory.cc.rl make seed && CRASH_AT=write_entry:E-004 make run`, then `/crash/run {"id":"cc-emr-<n>","kill_after_seconds":5}`, restart, re-issue; stop the app, then `RELATE_PATH=data/memory.cc.rl make verify-graph` (0 duplicates).
