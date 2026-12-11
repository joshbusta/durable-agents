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
| Env | `LLM_MODE=mock` first, then `live`; `DAPR_GRPC_ENDPOINT=https://grpc-prj14699478.cloud.r1.diagrid.io:443`; `DAPR_HTTP_ENDPOINT=https://http-prj14699478.cloud.r1.diagrid.io:443`; `LLM_SLOW_CALL=3`; `LLM_SLOW_SECONDS=60` |
| Secret | `DAPR_API_TOKEN` = the API token of the Catalyst app ID **`emr-reconciler-nasiko`**. Never reuse `emr-reconciler`: the laptop worker would pick up the container's workflow activities. |
| Model | gpt-4o-mini via Nasiko's LLM router (your key under "Set up a model key"). Free tier: 50 model calls/day. A live run is about 6 calls. |

Get the token without printing it: `diagrid appid get emr-reconciler-nasiko --project durable-agents -o json | jq -r .status.apiToken | pbcopy`.

## Demo: crash on Nasiko and prove that only the interrupted call is re-billed

Run IDs are `cc-emr-1<nn>` (101, 102, …). `validate_run_id` is a frozen contract, and the separate app ID keeps these instance IDs apart from the laptop's.

1. Chat `run cc-emr-101`. The proxy ledgers LLM call #3 and then holds it for 60 s (`LLM_SLOW_CALL`).
2. While it is held, run `nasiko restart <agent>` (or Restart in the UI). This is a real container crash: the worker, proxy and adapter all die, and `/workspace` survives.
3. When the agent is back, chat `run cc-emr-101` again to re-attach. Dapr replays the finished steps from Catalyst, and only call #3 runs again.
4. Chat `report cc-emr-101`. The ledger shows 2 boots and `re-run 1`, and no finished call appears twice. In Nasiko's observe/usage view, the gateway's per-call token rows for the two flows should match the ledger lines.

The honest claim: no completed step is re-billed; only the interrupted step re-runs.

Local stand-in (no Docker): unzip into a scratch dir and run `sh nasiko/entrypoint.sh` with `PATH=<repo>/.venv/bin:$PATH PORT=8090 WORKSPACE=<scratch>/workspace LLM_MODE=mock LLM_SLOW_CALL=3` plus the three `DAPR_*` vars. Verified Dec 11 on `cc-emr-10`: 2 boots, 1 re-run, 2 replayed, each tool started once, verify-graph 0 duplicates, and a second boot on the same workspace did not re-seed.
