# AGENTS.md: rules for every coding agent in this repo

Read this file first, then `docs/ARCHITECTURE.md` (how the system works) and `docs/TASKS.md` (who is doing what). Do not start coding until you have read all three in this session.

## What we are building

A durable **EMR downtime reconciliation** agent for Durable Agents Hack Day (Dec 11, 2026). While an EMR (electronic medical record) system was down, staff recorded medications, orders and vitals on paper. After the outage, the agent works through the queue of paper `DowntimeEntry` records. It compares each one with the current state of a **mock** EMR, decides with plain rules whether it is still needed, already done, or contradicted, and writes each needed entry back exactly once. We deliberately kill it mid-run and prove it resumes without repeating finished work. Writing to the EMR always re-checks current state immediately before acting, so a paper duplicate that appears while the agent is down is caught, not written twice.

Scope and safety (non-negotiable):
- **Synthetic data only.** About 5 hand-written fake patients. No real, Synthea or "de-identified" data, ever.
- **Administrative reconciliation only.** The agent makes no clinical judgments. Every conflict is **flagged for a clinician and never auto-resolved**. Clinician approval of each write is a later-layer stretch goal.
- The EMR is a mock we own. Nothing talks to a real clinical system.

Stack (all four required; Diagrid is mandatory for eligibility):
- **CrewAI**: agent + `@tool` functions
- **Diagrid / Dapr Workflows**: durability (`DaprWorkflowAgentRunner` from `diagrid.agent.crewai`)
- **Relate by Neo4j**: embedded graph DB (`pip install relate-db`, Cypher)
- **Nasiko**: tracing and token accounting

Build order is layered. A layer is done only when the crash test still passes (see "Definition of done"). Never start a later layer while an earlier one is broken on `main`.

## Who works here

| Agent ID | Who | Where it runs | Best suited for |
|---|---|---|---|
| `cc` | Claude Code | The human's laptop | Anything that needs the local runtime: Diagrid CLI login, `diagrid dev run`, Docker/Nasiko, the real crash test, demo rehearsal, `RESUME_BULLETS.md` |
| `devin` | Devin | Its own cloud VM, clones from GitHub | Self-contained modules that can be tested offline: Relate schema + seed data + queries, tool logic with mocks, chaos panel UI, Nasiko Flows API client, baseline/token-report scripts, tests |
| `human` | The developer | — | Final say, merges to `main`, assigns tasks, owns the demo ID `emr-42` |

Devin **cannot** see untracked files, the human's local Docker, or the human's Diagrid login. Anything Devin needs must be committed and pushed (except secrets; see below). The **only** way the agents talk to each other is through git: `docs/TASKS.md`, `docs/ARCHITECTURE.md`, PR descriptions, and code.

## Coordination protocol (follow exactly)

1. **Sync first.** `git pull --rebase origin main` before reading `TASKS.md` and before every claim.
2. **Claim before coding.** Move the task to **In Progress** in `docs/TASKS.md` with your agent ID, branch name, and the files/directories you expect to touch. Commit only that change with the message `tasks: claim T-XX (<agent-id>)` and push it to `main` right away.
   - If the push is rejected, pull and look again. If someone else claimed the task first, pick a different one. Never overwrite another agent's claim.
3. **One task, one branch.** Branch names are `cc/T-XX-short-name` or `devin/T-XX-short-name`. Never commit to another agent's branch.
4. **Respect file ownership.** Do not edit files listed under "Touches" for a task another agent has in progress. If you need a change there, add a line under **Requests** in `TASKS.md` and work around it, for example with an interface stub in your own files.
5. **Direct-to-main exceptions.** Only `docs/TASKS.md` and `docs/ARCHITECTURE.md` may be pushed straight to `main`, and only in small commits. Everything else goes through a PR or branch that the human merges.
   - **PR branches never edit `docs/ARCHITECTURE.md` or `docs/TASKS.md`.** These are the files every agent writes, so editing them on a branch causes merge conflicts.
   - Update ARCHITECTURE on `main` instead, right after the human merges your PR: `git pull --rebase origin main`, edit, then push one small commit `arch: T-XX <what>`. If something must be described before its code merges, mark it **[in progress]**.
6. **Contracts are shared and frozen.** Shared data shapes and tool signatures live in `src/contracts.py`. Changing them is its own task. Announce it in that PR's changelog file (rule 10).
7. **Hand off in writing.** When you finish, stop, or get blocked, write a handoff note on the task in `TASKS.md` covering:
   - what works
   - the exact command that verifies it
   - what is left
   - gotchas
   - one optional "Resume note" (see below)

   Never leave a task In Progress without a note.
8. **Small and boring.** Keep PRs small. Do not refactor or reformat code you were not asked to touch, and do not rename shared files. Do not "improve" another agent's merged work without a task for it.
9. **When unsure, ask in `TASKS.md`** under **Questions for human** and pick other work. Do not guess on anything that changes the architecture.
10. **Changelog: one new file per PR, never a shared list.**
    - When a PR changes behavior, interfaces or file layout, it adds `docs/changes/<branch name with / replaced by ->.md`, for example `docs/changes/cc-T-07-phase2.md`.
    - The file holds one or more lines in the form `- YYYY-MM-DD: T-XX <what changed and why it matters to others> (<agent-id>)`.
    - Branch names are unique, so these files never collide. Never edit another PR's file, and never append to a shared changelog.

## Runtime isolation (so parallel runs never collide)

| Resource | `cc` | `devin` | Demo (human only) |
|---|---|---|---|
| Workflow instance IDs | `cc-emr-<n>` | `devin-emr-<n>` | `emr-42` |
| Relate file | `data/memory.cc.rl` | `data/memory.devin.rl` | `data/memory.rl` |
| Mock EMR file | `data/emr.cc.json` | `data/emr.devin.json` | `data/emr.json` |
| LLM ledger | `data/llm_calls.cc.jsonl` | `data/llm_calls.devin.jsonl` | `data/llm_calls.jsonl` |
| App port | 8001 | 8101 | 8000 |
| LLM proxy port | 8011 | 8111 | 8010 |
| Chaos panel port | 8021 | 8121 | 8020 |

- Set these with env vars `AGENT_ID`, `RELATE_PATH`, `EMR_PATH`, `LLM_LEDGER_PATH`, `APP_PORT`, `LLM_PROXY_PORT` and `CHAOS_PORT`. Never hard-code them.
- Never use `emr-42` outside the real demo. A finished instance ID can only be attached to, not re-run.
- `data/*.rl`, `data/*.json` and `data/*.jsonl` are gitignored. Seed data is committed as a script (`scripts/seed_graph.py`), not as a `.rl` file.
- Never open one `.rl` file from two processes. Relate allows one writer per file. After a crash, confirm the old process is dead before restarting.
- Devin does not run against the shared Diagrid Catalyst project unless the human explicitly gives it credentials for that task. Without them, Devin tests with mocks.

## Durability rules (non-negotiable)

- **The orchestrator stays deterministic.** No LLM calls, `datetime.now()`, `random` or `uuid4()` in workflow/orchestrator code. Those go inside tools/activities.
- **Finished activities are replayed, not re-run. The interrupted one runs again.** Every side-effecting tool must be idempotent.
- **Graph writes use `MERGE` on a stable ID only.** Set changing properties with `SET`. Never `MERGE` on a property that changes (like `status`), or you will get duplicates.
- **IDs are deterministic,** e.g. `step_id = f"{run_id}:{step_name}"`, `decision_id = f"{run_id}:reconcile:{entry_id}"`, `write_key = f"{run_id}:write:{entry_id}"` (the same pattern as an incident's `action_id = f"{incident_id}:rollback:{deploy_id}"`). Never generate random IDs inside a tool.
- **Open a fresh `relate.connect(RELATE_PATH)` inside each tool call.** Connections are bound to one thread, so never share a global connection.
- **External side effects check the graph first.** Before performing an action (e.g. an EMR write), look it up by idempotency key (`EmrWrite` node / EMR record with that `write_key`). If it is already `DONE`, return the recorded result instead of acting again. Then re-read the current EMR and downtime log (check-then-write), using plain rules and no LLM, so a step that runs after a crash always sees fresh state.
- **Use the same instance ID to resume.** A new ID starts a new, full-price run.
- **Be honest in claims.** Never write "zero duplicated tokens". The accurate claim is "no completed step is re-billed; only the interrupted step re-runs".

## Secrets and environment

- Never commit secrets. Keep `.env.example` up to date with every variable name.
- `cc` reads `.env` locally. Devin uses its own secret store; the human adds keys there.
- Variables: `OPENAI_API_KEY`, `MODEL` (cheap model, e.g. `gpt-4o-mini`), `LLM_MODE` (`live` | `mock`), `AGENT_ID`, `RELATE_PATH`, `EMR_PATH`, `EMR_MODE` (`up` | `down` | `flaky`), `LLM_LEDGER_PATH`, `LLM_PROXY_PORT`, `CRASH_AT`, `CRASH_DELAY_SECONDS`, `APP_PORT`, `CHAOS_PORT`, plus Nasiko/Exa variables as they are added.
- Use `LLM_MODE=mock` for tests and rehearsals so runs are free and deterministic.

## Definition of done (every task)

1. `make check` passes (lint + unit tests). Tests must run offline with `LLM_MODE=mock`.
2. If the task touches runtime code, the crash test still passes: start run → kill during the slow step → restart with the same ID → finished steps replay (their log lines do not reappear), the interrupted step re-runs once, and the run completes. Only `cc` can run this against Diagrid; Devin marks the task "needs crash test by cc".
3. The graph has no duplicates after the crash test (`make verify-graph`).
4. If behavior, interfaces or file layout changed: the PR adds its `docs/changes/` file (rule 10), and `docs/ARCHITECTURE.md` is updated on `main` right after the merge (rule 5).
5. The handoff note is written in `docs/TASKS.md`.

## Resume bullets (local only)

`RESUME_BULLETS.md` is untracked and exists only on the human's laptop. Only `cc` edits it. Devin contributes by adding a `Resume note:` line to its handoff notes with what it built and any measured result; `cc` gathers these into the file.

Rules for `cc` when updating it:
- Write in Google's XYZ format: "Accomplished [X] as measured by [Y], by doing [Z]."
- Use only real, measured numbers from this repo (token counts, cost, recovery time, test counts). Write `[TBD: measure]` instead of estimating.
- Keep exactly the top 10. Rank by impressiveness and relevance to AI Engineer, Software Engineer, AI Researcher and ML Engineer roles. Tag each with the roles it targets.
- Update after any milestone that changes a number or adds a capability. Move retired bullets to the "Candidate pool" section.
- Before touching it, check that `RESUME_BULLETS.md` is listed in `.git/info/exclude`. Never `git add` it.