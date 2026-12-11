"""LedgerRecord contract (L4): shape, hashing and run_id attribution. Offline."""

import pytest
from pydantic import ValidationError

from src.contracts import LedgerRecord, find_run_id, prompt_hash

MSGS = [{"role": "system", "content": "You are a clerk."},
        {"role": "user", "content": "Reconcile the downtime queue for run_id cc-emr-12."}]
TOOLS = [{"type": "function", "function": {"name": "load_queue", "parameters": {"type": "object"}}}]


def _record(**over):
    base = {"ts": "2026-12-11T14:00:00.000Z", "run_id": "cc-emr-12", "agent_id": "cc", "pid": 4242,
            "boot_id": "b1", "segment": "durable", "mode": "live", "model": "gpt-4o-mini",
            "prompt_hash": prompt_hash(MSGS, TOOLS), "prompt_tokens": 100, "completion_tokens": 20,
            "usd": 0.000027}
    return LedgerRecord(**(base | over))


def test_prompt_hash_is_canonical_and_order_insensitive_for_keys():
    reordered = [{"content": m["content"], "role": m["role"]} for m in MSGS]
    assert prompt_hash(MSGS, TOOLS) == prompt_hash(reordered, TOOLS)
    assert prompt_hash(MSGS, TOOLS) != prompt_hash(MSGS + [{"role": "user", "content": "more"}], TOOLS)
    assert prompt_hash(MSGS) == prompt_hash(MSGS, [])
    assert len(prompt_hash(MSGS)) == 64


def test_find_run_id_reads_system_and_user_messages_only():
    assert find_run_id(MSGS) == "cc-emr-12"
    assert find_run_id([{"role": "assistant", "content": "cc-emr-9"}, {"role": "user", "content": "go"}]) is None
    assert find_run_id([{"role": "user", "content": [{"type": "text", "text": "run devin-emr-3"}]}]) == "devin-emr-3"


def test_record_round_trips_as_one_json_line():
    r = _record()
    line = r.model_dump_json()
    assert "\n" not in line
    assert LedgerRecord.model_validate_json(line) == r


@pytest.mark.parametrize("bad", [{"segment": "baseline"}, {"mode": "replay"}, {"prompt_hash": "abc"},
                                 {"prompt_tokens": -1}, {"usd": -0.1}, {"boot_id": ""}, {"extra": 1}])
def test_record_rejects_bad_values(bad):
    with pytest.raises(ValidationError):
        _record(**bad)


def test_record_is_frozen():
    with pytest.raises(ValidationError):
        _record().usd = 1.0
