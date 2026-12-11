# Make targets for the durable EMR downtime agent. See AGENTS.md "Definition of done".
# Targets marked "not yet" are stubs: the named task replaces exactly its own stub line.
SHELL := /bin/bash
DEV_FILE ?= dev-emr.cc.yaml

# Lint only our own code, never the unchanged quickstart files (main.py, crash_test.py).
LINT_PATHS := $(wildcard src scripts tests)

.PHONY: dashboard help check lint test crash-test l1-app verify-graph run llm-proxy seed baseline token-report demo-reset preflight

help:
	@grep -E '^[a-z0-9-]+:.*?## ' $(MAKEFILE_LIST) | awk 'BEGIN{FS=":.*?## "}{printf "  %-14s %s\n",$$1,$$2}'

check: lint test ## Lint + unit tests (offline, LLM_MODE=mock)

lint: ## ruff over src/ scripts/ tests/
	uv run ruff check $(LINT_PATHS)

test: ## pytest with LLM_MODE=mock
	LLM_MODE=mock uv run pytest -q

l1-app: ## L1: run the unchanged quickstart crash app under Diagrid (reads .env)
	set -a; source .env; set +a; uv run diagrid dev run -f dev-crash-test.yaml --approve

crash-test: ## Print the crash-test procedure
	@echo "Crash test (cc only, needs Diagrid login). Use a fresh ID each time: cc-l1-<n> (L1) or cc-emr-<n> (L2+)."
	@echo "  1. Terminal A: make l1-app   (L1)   or   CRASH_AT=fetch_emr_state make run   (L2+, id cc-emr-<n>)"
	@echo "  2. Terminal B: curl -s -X POST localhost:8001/crash/run -H 'Content-Type: application/json' \\"
	@echo "       -d '{\"id\":\"cc-l1-1\",\"prompt\":\"Find a venue in Austin for a company gala\",\"kill_after_seconds\":8}'"
	@echo "     L2+: -d '{\"id\":\"cc-emr-<n>\",\"kill_after_seconds\":5}'"
	@echo "     The app kills itself inside the slow step (TOOL 2); B sees a connection reset."
	@echo "  3. Terminal A: confirm the process is gone, then start it again with the same command."
	@echo "  4. Watch A: the slow step re-runs once, the finished step's lines do NOT reappear, the run completes."
	@echo "  5. Terminal B: re-issue the same curl (attach) -> 200 with result."
	@echo "  6. make verify-graph"

verify-graph: ## Fail on duplicate nodes/edges in $$RELATE_PATH
	@if [ -z "$$RELATE_PATH" ] && [ -f .env ]; then set -a; . ./.env; set +a; fi; uv run python scripts/verify_graph.py

run: ## Run the domain app under Diagrid (DEV_FILE=dev-emr.cc.yaml; .env fills unset vars; CRASH_AT picks the crash point)
	@# Command-line env wins over .env (T-05b): snapshot it, source .env, then restore the snapshot.
	snap="$$(export -p)"; set -a; source .env; set +a; eval "$$snap"; uv run diagrid dev run -f $(DEV_FILE) --approve

llm-proxy: ## Run the mock/live LLM proxy + ledger
	uv run python scripts/run_llm_proxy.py

seed: ## Seed the Relate graph from src/fixtures.py
	@if [ -z "$$RELATE_PATH" ] && [ -f .env ]; then set -a; . ./.env; set +a; fi; uv run python scripts/seed_graph.py

baseline: ## Naive full-restart baseline, once per run (RUN_ID=<the durable run ID>; ARGS=--replace to redo)
	uv run python scripts/baseline_run.py --run-id $${RUN_ID:?set RUN_ID=<agent>-emr-<n>} $(ARGS)

token-report: ## Durable vs naive tokens/$ report from the ledger (ARGS="--run-id cc-emr-<n>")
	uv run python scripts/token_report.py $(ARGS)

dashboard: ## Demo dashboard on $$CHAOS_PORT, HTTP client of the worker (ARGS="--run-id devin-emr-<n>")
	uv run python scripts/dashboard.py $(ARGS)

demo-reset: ## Back up + recreate the demo graph, EMR and ledger, reseed, EMR up; prints the emr-42 purge (T-23)
	uv run python scripts/demo_reset.py $(ARGS)

preflight: ## Read-only pre-demo check: PASS/FAIL for worker, proxy, ledger, graph, EMR mode, emr-42, dashboard, Nasiko (T-27)
	uv run python scripts/preflight.py $(ARGS)
