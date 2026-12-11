# Demo runbook (human only: instance `emr-42`, port 8000)

A 3-minute live demo in three acts, plus fallbacks and a pre-demo checklist. Rehearse on `cc-emr-<n>` with
cc's ports, never on `emr-42`: a finished instance ID can only be attached to, so `emr-42` is used once.

Demo values (AGENTS.md "Runtime isolation", `dev-emr.demo.yaml`): worker `:8000`, proxy `:8010`,
dashboard `:8020`, A2A adapter `:8030` (it cannot share 8000 with the worker), `data/memory.rl`, `data/emr.json`,
`data/llm_calls.jsonl`. `.env` holds cc's values, so every command below sets the demo values on the command line
(command-line env wins over `.env`).

## Terminals

| Terminal | Command |
|---|---|
| P (proxy) | `AGENT_ID=demo LLM_MODE=live LLM_PROXY_PORT=8010 LLM_LEDGER_PATH=data/llm_calls.jsonl make llm-proxy` |
| W (worker) | `CRASH_AT=write_entry:E-004 CRASH_DELAY_SECONDS=20 LLM_BASE_URL=http://localhost:8010/v1 make run DEV_FILE=dev-emr.demo.yaml` |
| D (dashboard) | `make dashboard ARGS="--run-id emr-42 --worker http://localhost:8000 --port 8020"`, browser at http://localhost:8020 |
| N (Nasiko, optional) | `A2A_TOKEN=<token> TUNNEL=1 WORKER_URL=http://localhost:8000 A2A_PUBLIC_URL=<tunnel URL or container URL> uv run python nasiko/a2a_server.py --port 8030` (needs PR #19, which refuses to start exposed without `A2A_TOKEN`; Nasiko registers the token from the card's bearer scheme and only drives `nasiko-emr-<n>` IDs, never `emr-42`; cc's T-09 owns the Nasiko side) |
| S (spare) | the inject script and the curl fallbacks |

## Pre-demo checklist (T-30 min)

- [ ] **Docker up** (Nasiko, if used): `docker ps` lists the Nasiko containers.
- [ ] **OpenAI key set**: `OPENAI_API_KEY` in `.env` (the proxy in live mode passes calls through to OpenAI).
- [ ] **Nasiko model key set** in Nasiko's LLM gateway settings, and the agent card loads:
      `curl -s localhost:8030/.well-known/agent-card.json | head`.
- [ ] **Old worker dead**: `curl -s localhost:8000/health` fails (Relate allows one writer per file).
- [ ] **`emr-42` purged, BEFORE the reset** (skip if `emr-42` was never started): start the worker (terminal W)
      on the old files, run `make demo-reset ARGS=--purge-command` and run the command it prints in a terminal with
      the worker's Dapr env (needs cc's Diagrid login); it prints `emr-42: not found` or `emr-42: purged`. Then stop
      the worker. Purging after the reset is unsafe: a pending `emr-42` resumes as soon as the worker starts and
      would write into the fresh EMR. *Needs live check by cc (T-23).*
- [ ] **Reset**: `make demo-reset`. It refuses while the worker answers `/health`; it moves the old graph, EMR and
      ledger to `data/bak-<stamp>-*`, reseeds, sets EMR mode `up`, and reminds you that `emr-42` must already be purged.
- [ ] **Proxy up** (terminal P) and **ledger path** is `data/llm_calls.jsonl`: the proxy's first line reads
      `>>> LLM proxy: mode=live port=8010 ledger=data/llm_calls.jsonl`.
- [ ] **Naive baseline recorded** (runs offline from Diagrid, ~1-2 min, live tokens):
      `AGENT_ID=demo LLM_BASE_URL=http://localhost:8010/v1 CRASH_AT=write_entry:E-004 make baseline RUN_ID=emr-42`.
      A second run is refused (exit 3); `ARGS=--replace` redoes it.
- [ ] **Worker up** (terminal W).
- [ ] **Dashboard up** (terminal D): banner green, EMR `up`, provenance panel empty.
- [ ] **Backup video** open in a player, paused at 0:00.
- [ ] Terminal S has the inject command typed, not run:
      `RELATE_PATH=data/memory.rl APP_PORT=8000 uv run python scripts/inject_paper_duplicate.py`.

## Act 1: what it does (0:00-0:45)

**Do:** dashboard, click **Start / re-attach run**. Terminal W prints the tool lines `load_queue`,
`fetch_emr_state`, `reconcile_entry` ×N, then `write_entry` for E-001..E-003, then
`>>> SLOW POINT write_entry:E-004: working for ~20s. KILL THE APP NOW ...`.

**Say:**
- "The EMR was down. Nurses charted four entries on paper. After recovery this agent reconciles them against
  the EMR, which is a mock with synthetic patients."
- "Plain rules decide still needed, already done, or contradicted. No LLM makes a clinical call; conflicts go to a
  clinician."
- "Every LLM call and tool call is a Dapr workflow activity, checkpointed in Diagrid Catalyst."

## Act 2: crash, paper duplicate, resume (0:45-1:50)

**Do:**
1. While the slow point is running (20 s window), click **Kill worker**. The banner turns red, the heartbeat
   flatlines, and panels show "stale". Terminal W exits.
2. Terminal S: run the inject command. It prints `E-004P added to data/memory.rl`. (The dashboard's
   **Add paper entry E-004P** button is disabled while the worker is down and shows this script as its hint.)
3. Terminal W: same command again (up arrow, Enter). When the banner is green, click **Start / re-attach run**
   (a 202 "still running; click again to attach" is normal: click again later).

**Say:**
- "We just killed it in the middle of writing E-004 to the EMR. The write had not happened yet."
- "While it was down, someone found a second paper copy of E-004 and added it. That is a real double-documentation
  risk."
- "Same run ID, so Diagrid replays the finished steps from history. Watch the terminal: the first lines do not
  run again. Only the interrupted `write_entry` re-runs."
- "Before every write it re-reads the EMR and the paper log. So the resumed step sees E-004P."

## Act 3: proof (1:50-3:00)

**Do:**
1. Dashboard **Provenance** panel: point at
   `E-004 | FLAGGED | DUPLICATE | cites E-004, E-004P | decision STILL_NEEDED | not yet approved`.
2. Dashboard **Tokens** panel: durable resume vs naive restart, and "Saved: N tokens ($M, P%)".
3. Nasiko (if up): in the agent chat send `report emr-42` (or show the run's traces with per-call tokens).

**Say:**
- "E-004 was not written twice. It was flagged as a duplicate, citing both paper entries, for a clinician to decide."
- "Tokens come from our LLM-call ledger, one line per call that actually ran. No completed call is re-billed; only
  the interrupted call re-runs. A naive restart pays for the whole run again."
- "Relate holds the chart, the decisions and this provenance; Nasiko shows the same calls as traces."

## Fallbacks

| Failure | Do instead |
|---|---|
| Dashboard down | Use curl from terminal S (below). Kill = `POST /crash/kill`, or start with `kill_after_seconds` so the worker kills itself. |
| Worker will not restart | Check `curl -s localhost:8000/health` fails, no stray `python -m src.app` process (`pgrep -fa src.app`), then re-run terminal W. |
| E-004P inject refuses "the app is answering" | The worker is still up: kill it first, then inject. |
| Nasiko down | `make token-report ARGS="--run-id emr-42 --ledger data/llm_calls.jsonl"` in terminal S: the same durable vs naive numbers from the ledger. |
| Live demo fails | Switch to the backup video and narrate the same three acts. |

curl equivalents (worker on 8000):

```bash
curl -s localhost:8000/health
curl -s -X POST localhost:8000/crash/run -H 'Content-Type: application/json' -d '{"id":"emr-42"}'
curl -s -X POST localhost:8000/crash/run -H 'Content-Type: application/json' -d '{"id":"emr-42","kill_after_seconds":5}'  # self-kill 5 s into the slow point
curl -s -X POST localhost:8000/crash/kill
curl -s localhost:8000/runs/emr-42
curl -s 'localhost:8000/provenance?run_id=emr-42'
curl -s 'localhost:8000/tokens?run_id=emr-42'
curl -s -X POST localhost:8000/emr/mode -H 'Content-Type: application/json' -d '{"mode":"up"}'
```

## After the demo

`make demo-reset` again only for a second showing, and only after purging `emr-42` (or use a fresh `cc-emr-<n>`
with cc's ports).
