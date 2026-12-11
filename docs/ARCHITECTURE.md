# Architecture: Durable Incident-Response Agent

This is the living description of how the system works **right now** and where it is heading. Update it in the same PR as any change to behavior, interfaces or layout, and add a changelog line at the bottom. Mark each item **[built]**, **[in progress]** or **[planned]**.

## 1. One-paragraph summary

An alert (e.g. "checkout latency spiking") starts a durable workflow with a fixed instance ID. A CrewAI agent wrapped by Diagrid's `DaprWorkflowAgentRunner` triages the alert, investigates a Relate graph of services, dependencies and recent deploys to find the likely cause, and proposes a remediation. The remediation waits for human approval and then runs exactly once. Every LLM call and tool call is a Dapr activity checkpointed to Diagrid Catalyst, so after a crash, finished calls are replayed from history and only the interrupted call runs again. Nasiko records the traces and token use that prove it.

## 2. Components

| Component | Role | Status |
|---|---|---|
| CrewAI `Agent` + `@tool`s | Reasoning + tools (triage, investigate, propose_fix, execute_fix) | [planned] |
| `DaprWorkflowAgentRunner` (`diagrid.agent.crewai`, package `diagrid[crewai]==0.5.0`) | Turns each LLM/tool call into a durable activity | [planned] |
| Diagrid Catalyst | Stores workflow history in the cloud (code + graph stay local) | [planned] |
| Relate (`relate-db`, file at `$RELATE_PATH`) | Service graph + audit trail + idempotency ledger | [planned] |
| Nasiko | Traces, per-step tokens, before/after comparison | [planned] |
| Chaos panel (`/chaos`) | Buttons: kill process, inject timeout, fake 429, send approval | [planned, stretch] |
| Baseline script | Same scenario without Diagrid, restarts from zero, for the tokens-saved number | [planned] |

## 3. Verified facts about the tools (checked Dec 11)

- `DaprWorkflowAgentRunner(agent=..., name=..., state_store=..., max_iterations=...)` wraps a **single CrewAI `Agent`, not a `Crew`**. Each tool execution becomes a durable activity.
- The CrewAI runner has **no built-in human-approval or external-event hook**. Approval therefore needs either a custom parent Dapr workflow using `ctx.wait_for_external_event(...)` or a design choice made in a later layer. (Diagrid's HolmesGPT runner does have durable approvals and can serve as a reference.)
- The quickstart's crash demo is `agents/crewai/crash_test.py` in `diagridio/catalyst-quickstarts`: `POST /crash/run` with `{id, prompt, kill_after_seconds}`. Resending the same ID attaches to the existing run (200 = result, 202 = try again).
- Relate: one writer per `.rl` file; connections are bound to one thread; each `execute()` is durable once it returns.

## 4. Open questions (resolve with mentors, then move to section 3)

- [ ] Nasiko: best way to get per-tool-call spans from CrewAI. Is it the A2A gateway, routing LLM calls through Nasiko, OTel directly, or the Flows API (`POST /api/flows`, `/api/flows/{id}/steps`)?
- [ ] Nasiko: does a resumed Diagrid run show up as the same trace/session or a new one?
- [ ] Diagrid: recommended way to sequence several runner-wrapped agents (child workflows?) and to add an approval wait.

## 5. Execution flow (target)

```
alert + instance_id ──▶ runner (durable workflow)
   ├─ activity: triage_alert          → MERGE Incident, Step
   ├─ activity: investigate_blast_radius → Cypher path query over Service/DEPENDS_ON/Deploy
   ├─ activity: propose_fix            → MERGE Decision, Action{status:PROPOSED}
   ├─ wait: human approval             (layer 4+; mechanism TBD per section 3)
   └─ activity: execute_fix            → check Action by key; act once; SET status DONE
```

## 6. Graph schema (Relate)

Nodes (key property in bold):
- `Incident {`**id**`, status, severity, title}`
- `Step {`**id** = `incident_id:step_name`, `status, started_at, finished_at}`
- `Service {`**name**`, owner, tier}`
- `Deploy {`**id**`, service, version, deployed_at}`
- `Decision {`**id**`, summary, confidence}`
- `Action {`**id** = idempotency key, `type, status, result}`. Status: `PROPOSED` → `APPROVED` → `DONE`
- `Approval {`**id**`, approver, approved_at}`

Relationships:
- `(Incident)-[:HAS_STEP]->(Step)`
- `(Incident)-[:AFFECTS]->(Service)`
- `(Service)-[:DEPENDS_ON]->(Service)`
- `(Deploy)-[:CHANGED]->(Service)`
- `(Step)-[:PRODUCED]->(Decision)`
- `(Decision)-[:BASED_ON]->(Deploy|Service)`
- `(Decision)-[:PROPOSES]->(Action)`
- `(Approval)-[:APPROVES]->(Action)`

Write pattern (always):
```cypher
MERGE (s:Step {id: $step_id})
SET s.status = $status, s.finished_at = $ts   // $ts computed inside the tool
WITH s
MERGE (i:Incident {id: $incident_id})
MERGE (i)-[:HAS_STEP]->(s)
```

## 7. Repo layout (target)

```
AGENTS.md  CLAUDE.md  .env.example  Makefile
docs/ARCHITECTURE.md  docs/TASKS.md
src/contracts.py      # shared pydantic models + tool signatures (frozen)
src/tools/            # @tool functions, one file per tool
src/graph/            # relate helpers, queries, schema
src/app.py            # runner + HTTP endpoints (/run, /crash/run, /approve)
src/chaos/            # chaos panel (stretch)
scripts/seed_graph.py scripts/baseline_run.py scripts/token_report.py
tests/
data/                 # *.rl, gitignored
```

## 8. Runtime conventions

See AGENTS.md "Runtime isolation". Demo instance ID: `inc-42`. Demo graph: `data/memory.rl`.

## Changelog

- 2026-12-11: initial architecture from the hackathon brief and the review of the Diagrid package.