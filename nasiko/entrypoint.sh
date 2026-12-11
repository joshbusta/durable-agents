#!/bin/sh
# Container entrypoint for the durable EMR reconciler on Nasiko (T-09). Three processes:
#   1. LLM proxy + ledger (127.0.0.1:$LLM_PROXY_PORT): every LLM call that actually executes gets one
#      ledger line; live calls go to Nasiko's LLM gateway with the run's traceparent.
#   2. The unchanged worker (python -m src.app on $APP_PORT), in a restart loop: /crash/kill and the
#      self-kill end the process, the loop brings it back, and Dapr resumes the run from Catalyst.
#   3. The A2A adapter (nasiko/a2a_server.py, T-22 by devin): on loopback behind nasiko/platform_ingress.py
#      ($PORT) with A2A_AUTH=platform, or directly on $PORT with A2A_TOKEN.
# All state (Relate graph, mock EMR, ledger) lives on Nasiko's persistent mount, $WORKSPACE.
set -eu

: "${PORT:=8000}"
: "${WORKSPACE:=/workspace}"
: "${AGENT_ID:=nasiko}"
: "${APP_PORT:=8001}"
: "${LLM_PROXY_PORT:=8011}"
: "${LLM_MODE:=mock}"
: "${RELATE_PATH:=$WORKSPACE/memory.rl}"
: "${EMR_PATH:=$WORKSPACE/emr.json}"
: "${LLM_LEDGER_PATH:=$WORKSPACE/llm_calls.jsonl}"
: "${CRASH_AT:=none}"
: "${WORKER_RESTART_DELAY:=3}"
export PORT WORKSPACE AGENT_ID APP_PORT LLM_PROXY_PORT LLM_MODE RELATE_PATH EMR_PATH LLM_LEDGER_PATH CRASH_AT

# Nasiko injects OPENAI_BASE_URL / OPENAI_API_KEY for its LLM gateway. The proxy sends upstream there;
# the worker is pointed at the proxy instead (configure_llm_routing overrides OPENAI_BASE_URL).
if [ -n "${OPENAI_BASE_URL:-}" ]; then
  export LLM_UPSTREAM_BASE_URL="${LLM_UPSTREAM_BASE_URL:-$OPENAI_BASE_URL}"
  export TRACEPARENT_REGISTRY="${TRACEPARENT_REGISTRY:-/tmp/traceparents.json}"  # not persistent, on purpose
fi
export LLM_UPSTREAM_API_KEY="${LLM_UPSTREAM_API_KEY:-${OPENAI_API_KEY:-}}"
export LLM_BASE_URL="http://127.0.0.1:$LLM_PROXY_PORT/v1"

for v in DAPR_GRPC_ENDPOINT DAPR_HTTP_ENDPOINT DAPR_API_TOKEN; do
  eval "val=\${$v:-}"
  [ -n "$val" ] || echo ">>> WARNING: $v is not set; the worker cannot reach Diagrid Catalyst" >&2
done

mkdir -p "$WORKSPACE"
echo ">>> nasiko entrypoint: agent_id=$AGENT_ID llm_mode=$LLM_MODE workspace=$WORKSPACE" \
     "gateway=$([ -n "${LLM_UPSTREAM_BASE_URL:-}" ] && echo yes || echo no) boot=$(date -u +%FT%TZ)"
echo ">>> workspace before start: $(ls -A "$WORKSPACE" | tr '\n' ' ')"
# Seed only an empty workspace: a restart must never wipe the graph, the EMR or the ledger.
if [ ! -e "$RELATE_PATH" ]; then
  python scripts/seed_graph.py
fi

python scripts/run_llm_proxy.py &

# Chaos for hosts where the container itself must not be restarted (Nasiko Free: no persistent storage,
# so only a WORKER PROCESS crash keeps the files). Once the proxy is holding LLM call #$LLM_SLOW_CALL
# (already ledgered and billed), kill the worker; the loop below restarts it and Dapr resumes the run.
if [ "${KILL_WORKER_AT_HELD_CALL:-0}" = "1" ]; then
  python - <<'PY' &
import json, os, time, urllib.request
health = f"http://127.0.0.1:{os.environ['LLM_PROXY_PORT']}/health"
kill = f"http://127.0.0.1:{os.environ['APP_PORT']}/crash/kill"
while True:
    try:
        if json.load(urllib.request.urlopen(health, timeout=2)).get("slow_call_used"):
            print(f">>> CHAOS: proxy is holding LLM call #{os.environ.get('LLM_SLOW_CALL')} (already billed): "
                  "killing the worker process now", flush=True)
            try:
                urllib.request.urlopen(urllib.request.Request(kill, method="POST"), timeout=3)
            except Exception:
                pass
            break
    except Exception:
        pass
    time.sleep(0.5)
PY
fi

(
  while true; do
    echo ">>> worker start; workspace: $(ls -A "$WORKSPACE" | tr '\n' ' ')"
    python -m src.app || true
    echo ">>> worker exited; restarting in ${WORKER_RESTART_DELAY}s (same Catalyst app ID, runs resume)"
    sleep "$WORKER_RESTART_DELAY"
  done
) &

WORKER="http://127.0.0.1:$APP_PORT"
if [ -n "${A2A_TOKEN:-}" ]; then
  # Bearer mode (devin's T-22 default when exposed): only callers that send the token get in.
  exec python nasiko/a2a_server.py --host 0.0.0.0 --port "$PORT" --worker "$WORKER"
elif [ "${A2A_AUTH:-}" = "platform" ]; then
  # Uploaded to Nasiko: its proxy sends no bearer, and its server is the sole ingress, so the adapter stays
  # on loopback and nasiko/platform_ingress.py (x-user-id required on POST) faces the platform network.
  : "${A2A_INTERNAL_PORT:=8002}"
  export A2A_UPSTREAM="http://127.0.0.1:$A2A_INTERNAL_PORT"
  export A2A_PUBLIC_URL="${A2A_PUBLIC_URL:-http://localhost:$PORT/}"
  python nasiko/a2a_server.py --host 127.0.0.1 --port "$A2A_INTERNAL_PORT" --worker "$WORKER" &
  exec python nasiko/platform_ingress.py
else
  echo ">>> refusing to start: set A2A_AUTH=platform (deployed on Nasiko) or A2A_TOKEN (exposed elsewhere)" >&2
  exit 2
fi
