# Task board

Shared log of current and completed work. Protocol is in AGENTS.md ("Coordination protocol"). Pull before reading, claim before coding, write a handoff note before leaving.

Task format:

```
### T-XX: <title>
- Layer: L1–L5   | Owner: cc | devin | unassigned   | Branch: cc/T-XX-name
- Depends on: T-YY
- Touches: src/tools/triage.py, tests/test_triage.py
- Acceptance: <observable check, including the exact command>
- Handoff: <what works / verify command / what's left / gotchas / Resume note>
```

Layers: L1 baseline crash test · L2 own agent + tools · L3 Relate graph · L4 Nasiko proof + tokens-saved · L5 one stand-out feature (exactly-once rollback or approval-survives-crash) · L6 polish/rehearse.

## In Progress

_(none)_

## Ready (claimable, dependencies met)

_(planner fills this)_

## Backlog

_(planner fills this)_

## Blocked

_(none)_

## Done

_(none)_

## Requests (cross-agent)

_(e.g. "devin → cc: please run crash test on T-05 branch")_

## Questions for human

_(none)_

## Known-good checkpoints

_(git tags that demo correctly, e.g. `l1-green`, with the command that demos them)_