"""T-26 Plan B: publish one run's LLM ledger to Nasiko as a single flow, through the Flows API.

Used only if the T-09 deploy (the agent running on Nasiko) is not ready. It runs after the run, never from
workflow code, and reads the ledger read-only. Under `$NASIKO_URL/api`:
  POST /flows                      {flow_id, title, session_id: run_id}
  POST /flows/{flow_id}/steps      one per durable LedgerRecord of the run, in ts order:
                                   agent_name "llm:<model>", depth = boot index (0, 1, ...),
                                   input_summary "done · boot <n> · hash <12> · <prompt>/<completion> tok · $<usd>[ · RE-RUN]"
  POST /flows/{flow_id}/complete   {status, total_tokens_used, total_cost_usd, total_invocations}
Re-run and totals come from src/token_report.py (`annotate`, `side`). Nasiko steps take no token field, so
per-call tokens live in the step text and the totals on the flow. Steps can only be added (Nasiko stores them as
`running`, with no route to finish one), so each step text starts with "done ·" and the flow is completed.

`flow_id` = "durable-agents-<run_id>", so publishing again never makes a second flow. The Flows API has no
update: a finished (or timed-out) flow is skipped; a still-running one (an earlier publish died midway) gets
its missing steps appended and is completed. Auth: `Authorization: Bearer $NASIKO_TOKEN`; the token is never
printed.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Iterable
from dataclasses import dataclass

import httpx

from src.contracts import LedgerRecord, validate_run_id
from src.token_report import annotate, side

FLOW_PREFIX = "durable-agents-"


class PublishError(RuntimeError):
    pass


@dataclass(frozen=True)
class Request:
    method: str
    path: str
    body: dict | None = None


def flow_id(run_id: str) -> str:
    return FLOW_PREFIX + validate_run_id(run_id)


def run_records(records: Iterable[LedgerRecord], run_id: str) -> list[LedgerRecord]:
    """The durable worker's calls for this run (the naive baseline is not part of the run)."""
    return [r for r in records if r.run_id == run_id and r.segment == "durable"]


def step_summary(r: LedgerRecord, boot: int, rerun: bool) -> str:
    text = (
        f"done · boot {boot} · hash {r.prompt_hash[:12]} · {r.prompt_tokens}/{r.completion_tokens} tok · ${r.usd:.6f}"
    )
    return text + " · RE-RUN" if rerun else text


def plan(records: Iterable[LedgerRecord], run_id: str) -> list[Request]:
    """POST /flows, the steps, then /complete. Raises ValueError if the run has no durable ledger records."""
    fid = flow_id(run_id)
    recs = run_records(records, run_id)
    if not recs:
        raise ValueError(f"no durable ledger records for {run_id}")
    totals = side(recs)
    return [
        Request(
            "POST", "/flows", {"flow_id": fid, "title": f"EMR downtime reconciliation {run_id}", "session_id": run_id}
        ),
        *(
            Request(
                "POST",
                f"/flows/{fid}/steps",
                {"agent_name": f"llm:{r.model}", "depth": boot, "input_summary": step_summary(r, boot, rerun)},
            )
            for r, boot, rerun in annotate(recs)
        ),
        Request(
            "POST",
            f"/flows/{fid}/complete",
            {
                "status": "completed",
                "total_tokens_used": totals["tokens"],
                "total_cost_usd": totals["usd"],
                "total_invocations": totals["calls"],
            },
        ),
    ]


def render(requests: list[Request], base: str = "$NASIKO_URL") -> str:
    """The exact requests, for --dry-run. The live run first GETs the flow and skips if it is finished."""
    fid = requests[0].body["flow_id"]
    lines = ["Authorization: Bearer $NASIKO_TOKEN", f"GET {base}/api/flows/{fid}"]
    for r in requests:
        lines.append(f"{r.method} {base}/api{r.path} {json.dumps(r.body, ensure_ascii=False)}")
    return "\n".join(lines)


def make_client(url: str, token: str, transport: httpx.BaseTransport | None = None) -> httpx.Client:
    return httpx.Client(
        base_url=url.rstrip("/") + "/api",
        headers={"Authorization": f"Bearer {token}"},
        timeout=30.0,
        transport=transport,
    )


def _send(client: httpx.Client, r: Request) -> httpx.Response:
    resp = client.request(r.method, r.path, json=r.body)
    if resp.status_code >= 400:
        raise PublishError(f"{r.method} {r.path} -> {resp.status_code}: {resp.text[:200]}")
    return resp


def publish(client: httpx.Client, requests: list[Request], say: Callable[[str], None] = print) -> str:
    """Send the plan unless the flow already exists; returns "published", "resumed" or "skipped"."""
    create, steps, complete = requests[0], requests[1:-1], requests[-1]
    fid = create.body["flow_id"]
    existing = client.get(f"/flows/{fid}")
    if existing.status_code == 200:
        flow, have = existing.json().get("flow") or {}, len(existing.json().get("steps") or [])
        status = flow.get("status")
        if status != "running" or have > len(steps):
            say(f"flow {fid} already exists (status {status}, {have} steps); skipped, nothing sent")
            return "skipped"
        say(f"flow {fid} is still running with {have} of {len(steps)} steps; appending the rest")
        todo, outcome = [*steps[have:], complete], "resumed"
    elif existing.status_code == 404:
        resp = client.request(create.method, create.path, json=create.body)
        if resp.status_code == 409:
            say(f"flow {fid} already exists (409 on create); skipped")
            return "skipped"
        if resp.status_code >= 400:
            raise PublishError(f"POST /flows -> {resp.status_code}: {resp.text[:200]}")
        todo, outcome = [*steps, complete], "published"
    else:
        raise PublishError(f"GET /flows/{fid} -> {existing.status_code}: {existing.text[:200]}")
    for r in todo:
        _send(client, r)
    say(f"flow {fid} {outcome}: {len(steps)} steps, {complete.body['total_tokens_used']} tokens")
    return outcome
