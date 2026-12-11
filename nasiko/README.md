# Running the durable EMR reconciler on Nasiko (T-09)

One container runs three processes (`nasiko/entrypoint.sh`):

1. **LLM proxy + ledger** on `127.0.0.1:8011`. In live mode it forwards each call to Nasiko's LLM gateway (`OPENAI_BASE_URL`, saved as `LLM_UPSTREAM_BASE_URL` before the worker is pointed at the proxy). Each call carries the run's `traceparent` from the T-22 registry, and each call that executes gets one `LedgerRecord` line.
2. **The unchanged worker** (`python -m src.app` on 8001) in a restart loop. It needs no Diagrid CLI and no sidecar: it reaches Catalyst over outbound gRPC with `DAPR_GRPC_ENDPOINT` / `DAPR_HTTP_ENDPOINT` / `DAPR_API_TOKEN`.
3. **The A2A adapter** (`nasiko/a2a_server.py`, T-22 by devin) on `$PORT` (8000).

All state (Relate graph, mock EMR, ledger) lives on the persistent mount `$WORKSPACE` (`/workspace`). The entrypoint seeds only an empty workspace, so a restart never wipes state. The traceparent registry is on `/tmp` on purpose. After a container restart the registry is empty, and the proxy holds the resumed run's LLM calls until the next `run <id>` message brings a live flow. Without the hold, the gateway would return 403 and the run would fail.

## Build and deploy

```bash
uv run python scripts/build_nasiko_zip.py            # add --a2a-ref origin/devin/T-22-a2a-adapter until PR #19 merges
# -> dist/nasiko-emr-reconciler.zip (allowlist only: never .env, data/, .venv, .git)
```

In the Nasiko dashboard, upload the zip with these settings:

| Setting | Value |
|---|---|
| Persistent storage | mount path `/workspace` |
| Container port | 8000 |
| Env | `A2A_AUTH=platform`; `LLM_MODE=mock` first, then `live`; `DAPR_GRPC_ENDPOINT=https://grpc-prj14699478.cloud.r1.diagrid.io:443`; `DAPR_HTTP_ENDPOINT=https://http-prj14699478.cloud.r1.diagrid.io:443`; `LLM_SLOW_CALL=3`; `LLM_SLOW_SECONDS=90` |
| Secret | `DAPR_API_TOKEN` = the API token of the Catalyst app ID **`emr-reconciler-nasiko`**. Never reuse `emr-reconciler`: the laptop worker would pick up the container's workflow activities. |
| Model | gpt-4o-mini via Nasiko's LLM router (your key under "Set up a model key"). Free tier: 50 model calls/day. A live run is about 6 calls. |

Get the token without printing it: `diagrid appid get emr-reconciler-nasiko --project durable-agents -o json | jq -r .status.apiToken | pbcopy`.

## Demo: crash on Nasiko and prove that only the interrupted call is re-billed

Run IDs are `nasiko-emr-<n>` (T-25; the only form the T-22 adapter accepts). The separate Catalyst app ID keeps these instance IDs apart from the laptop's.

1. Chat `run nasiko-emr-1`. In the logs, wait for `>>> SLOW LLM CALL #3 ... KILL THE WORKER NOW`: the proxy has ledgered call #3 and holds it for 90 s.
2. While it is held, press **Stop**, then **Start**. Not Restart: Restart may replace the container one instance at a time, so two workers could briefly share `/workspace` and the Catalyst app ID.
3. The new boot's logs show `>>> workspace before start: emr.json llm_calls.jsonl memory.rl` and **no** `seeded` line: `/workspace` survived.
4. Chat `run nasiko-emr-1` again to re-attach (live mode: within 5 minutes, `TRACEPARENT_WAIT_SECONDS`). Dapr replays the finished steps from Catalyst, and only call #3 runs again.
5. Chat `report nasiko-emr-1`: the durable side shows 2 boots, `re-run 1`, `replayed 2`. In Observe (Sessions / Traces / Flows / Spend), the run spans two flows. Call #3 appears in both: the one re-billed call.

Auth: Nasiko's agent proxy sends no bearer to uploaded agents and its server is the sole ingress, so with `A2A_AUTH=platform` the adapter stays on loopback and `nasiko/platform_ingress.py` faces the platform network (POST needs Nasiko's `x-user-id`). Outside Nasiko, set `A2A_TOKEN` instead.

The honest claim: no completed step is re-billed; only the interrupted step re-runs.

Local stand-in (no Docker): unzip into a scratch dir and run `sh nasiko/entrypoint.sh` with `PATH=<repo>/.venv/bin:$PATH PORT=8090 A2A_AUTH=platform WORKSPACE=<scratch>/workspace LLM_MODE=mock LLM_SLOW_CALL=3` plus the three `DAPR_*` vars, and send JSON-RPC to :8090 with an `x-user-id` header. Stop it by killing the entrypoint shell first (its loop restarts the worker). Verified Dec 11 on the `emr-reconciler-nasiko` identity with `nasiko-emr-1` (so start real runs at `nasiko-emr-2`): killed everything while call #3 was held, started again on the same workspace (no re-seed), re-attached, completed; ledger 12 calls, 2 boots, 1 re-run, 2 replayed; no tool started twice; verify-graph 0 duplicates.

## Findings on hosted Nasiko (Dec 11, 15:00-15:17)

- `--writable` (persistent `/workspace`) is refused on the Free plan: `Writable agents are not on Free. Upgrade to Individual to run writable agents.` A failed FIRST upload deletes the agent, so the CLI only says `not_found`; upload a new version of an existing agent to see the reason.
- The container's root filesystem is read-only, `/tmp` included, and it runs with `HOME=/nonexistent`. CrewAI creates `~/.local/share/...` at import, so always set `HOME` to a writable path (`HOME=/workspace` with `--writable`). Set `TRACEPARENT_REGISTRY=/dev/shm/traceparents.json` (`/dev/shm` is writable and not persistent).
- Upload with the CLI: `nasiko upload dist/nasiko-emr-reconciler.zip -n nasiko-emr-reconciler -v <x.y.z> --port 8000 --writable -e HOME=/workspace -e TRACEPARENT_REGISTRY=/dev/shm/traceparents.json -e A2A_AUTH=platform -e LLM_MODE=mock -e DAPR_GRPC_ENDPOINT=... -e DAPR_HTTP_ENDPOINT=... -e LLM_SLOW_CALL=3 -e LLM_SLOW_SECONDS=90`. `DAPR_API_TOKEN` comes from the vault secret of the same name on that cluster.
- Never run two deployed agents on the same Catalyst app ID: their workers would take each other's workflow activities. Stop one before starting the other.

## Fallback: worker-process crash without persistent storage (documented, not deployed)

For a plan without `--writable`: `-e HOME=/dev/shm -e WORKSPACE=/dev/shm/workspace -e TRACEPARENT_REGISTRY=/dev/shm/traceparents.json -e KILL_WORKER_AT_HELD_CALL=1` (plus the usual env). The entrypoint's watcher kills the **worker process** once the proxy is holding LLM call #`LLM_SLOW_CALL`. The restart loop brings the worker back on the same `/dev/shm` files (the log shows `>>> worker start; workspace: emr.json llm_calls.jsonl memory.rl` and no new `seeded` line), Dapr resumes, and you re-attach with `run <id>`.

**Never press Stop, Start or Restart in this mode.** Any container stop or restart wipes `/dev/shm`, and with it the graph, the EMR and the ledger, so exactly-once can no longer be shown. Verified 15:13: the agent starts, and `/dev/shm` is writable.
