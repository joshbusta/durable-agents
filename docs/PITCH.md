# ChartOnce: pitch (3 minutes) and judge Q&A

Spoken script for the live demo in `docs/DEMO.md`; the acts and timings match it. Numbers are never written here:
read them from `make token-report ARGS="--run-id emr-42 --ledger data/llm_calls.jsonl"` (or add `--json`) on demo
day and say them where the script shows a field name in `{braces}`:

| Placeholder | Report field (`--json`) | Meaning |
|---|---|---|
| `{durable.calls}` / `{durable.tokens}` / `{durable.usd}` | `durable.*` | LLM calls that actually ran in the crashed-and-resumed run |
| `{durable.rerun}` | `durable.rerun` | calls paid for twice (same prompt hash under two process boots) |
| `{durable.boots}` | `durable.boots` | worker processes that served the run (2 = one crash) |
| `{naive.calls}` / `{naive.tokens}` / `{naive.usd}` | `naive.*` | the same scenario, killed at the same point, restarted from zero |
| `{saved.tokens}` / `{saved.usd}` / `{saved.pct}` | `saved.*` | naive minus durable; `n/a` if there is no complete baseline |

If the report prints `no complete baseline`, say there is no savings number, not an estimate.

## Script

### Act 1: what it does (0:00-0:45)

> When a hospital's EMR goes down, nurses chart medications and orders on paper. When it comes back, someone has to
> put all of it back into the EMR. If that job crashes halfway, you either pay to start over or you risk charting
> the same medication twice.
>
> ChartOnce is an agent that does that reconciliation. The patients are synthetic and the EMR is a mock we own. For each paper
> entry, plain rules decide: still needed, already done, or contradicted. No LLM makes a clinical call, and every
> conflict goes to a clinician.
>
> Every LLM call and every tool call is a Dapr workflow activity, checkpointed in Diagrid Catalyst. [click Start]

### Act 2: crash, paper duplicate, resume (0:45-1:50)

> It's about to write entry E-004 to the EMR. [click Kill worker] We just killed it mid-write. The write hasn't
> happened.
>
> While it's down, someone finds a second paper copy of E-004 and adds it. [run the inject script] That's the real
> double-charting risk.
>
> Now restart it with the same run ID. [restart, click Start] Diagrid replays the finished steps from history, so
> those lines don't print again. Only the interrupted write runs again. And before every write it re-reads the EMR
> and the paper log, so the resumed step sees the new copy.

### Act 3: proof (1:50-3:00)

> [Provenance panel] E-004 was not written twice. It's flagged as a duplicate, citing both paper entries, waiting
> for a clinician.
>
> [Tokens panel] These numbers come from our own ledger, one line per LLM call that actually ran. The resumed run
> made {durable.calls} calls, {durable.tokens} tokens, ${durable.usd}. A naive restart of the same scenario made
> {naive.calls} calls, {naive.tokens} tokens. That's {saved.tokens} tokens, {saved.pct} percent, saved on one crash.
> No completed call is re-billed; only the interrupted call re-runs: here that's {durable.rerun}.
>
> Relate holds the chart, the decisions and this provenance graph. Nasiko shows the same calls as traces.
> Resume, then check before every write: that's how an agent survives a crash without paying twice or writing twice.

## One slide

**Title:** ChartOnce: resume, then check before every write

1. **Problem.** Paper charting during an EMR outage has to be reconciled afterwards. A crash mid-job means paying
   to start over, and a paper copy found during the outage can be charted twice.
2. **Design.** CrewAI agent → each LLM and tool call is a durable activity (Diagrid / Dapr Workflows): finished
   calls replay, only the interrupted one re-runs. `write_entry` checks before every write: idempotency key
   (`<run_id>:write:<entry_id>`), then re-reads the EMR and paper log with plain rules. Relate holds chart,
   decisions, flags and provenance. Nasiko traces the calls.
3. **The number.** One crash: durable {durable.tokens} tokens vs naive restart {naive.tokens} tokens, saved
   {saved.tokens} ({saved.pct}%). Re-billed calls: {durable.rerun}. Duplicate writes: 0 (`make verify-graph`), late
   paper duplicate flagged, not written.

## Judge Q&A

**Why not CrewAI's `@persist`?**
`@persist` saves a CrewAI Flow's state so a flow can be reloaded later. Our work happens inside one agent's loop of
LLM and tool calls. We needed every one of those calls checkpointed, so that after a process crash the finished
ones replay from history instead of running again. That's what `DaprWorkflowAgentRunner` gives us. Diagrid is also
this event's required durability layer.

**Does Diagrid retry the EMR outage?**
No. The runner catches tool errors and returns them to the agent as a result, so Dapr's retry policy never fires
for tools. The tool retries itself: up to 3 tries with backoff (`TOOL_RETRY_ATTEMPTS`), which is enough for our
`flaky` EMR mode. A long outage makes the tool give up, and the agent sees the error. What Diagrid adds is that the
run survives the worker crashing.

**What about the call that was re-billed?**
It's real, and we count it. If the process dies while an LLM call is in flight, that call never got checkpointed,
so it runs again and is paid twice. The report finds it by the same prompt hash under two process boots and shows
it as `durable.rerun`. In our live test run `cc-emr-7`, killed during LLM call 3, it was exactly 1. If the crash
lands inside a tool, as in this demo, the tool re-runs, and tools make no LLM calls. That's why we say "no
completed call is re-billed", never "zero duplicated tokens".

**HIPAA / real patient data?**
None. About five hand-written synthetic patients, never real or "de-identified" data, and nothing talks to a real
clinical system. Workflow history lives in Diagrid's cloud, so tool inputs and outputs carry opaque IDs only;
medication and dose stay in the local graph and mock EMR. That keeps clinical-looking detail out of payloads, but
it is not a HIPAA or compliance claim.

**What if the crash lands after the EMR write?**
The write carries a deterministic key, `<run_id>:write:<entry_id>`, stored on the EMR record. When the step re-runs,
its first move is to look that key up. If the record is there, it returns "already written" and writes nothing.
It still re-reads the paper log, so a duplicate that appeared meanwhile is flagged after the fact. The demo's kill
point is before the write so the duplicate is caught before writing, but both orders end with one EMR record.

**Why rules instead of an LLM for reconciliation?**
Three reasons. It runs again on every resume, so it has to give the same answer from the same state; rules do,
and cost zero tokens. Each decision names the rule that made it, so the provenance is auditable. And it keeps the
agent administrative: rules match codes and IDs, and anything that doesn't match cleanly goes to a clinician
instead of being decided by a model.
