"""Scaffold checks that keep the repo's safety rails in place (AGENTS.md)."""

from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

REQUIRED_ENV_VARS = [
    "OPENAI_API_KEY",
    "MODEL",
    "LLM_MODE",
    "AGENT_ID",
    "RELATE_PATH",
    "EMR_PATH",
    "EMR_MODE",
    "LLM_LEDGER_PATH",
    "LLM_PROXY_PORT",
    "CRASH_AT",
    "CRASH_DELAY_SECONDS",
    "APP_PORT",
    "CHAOS_PORT",
]


def _env_example_keys() -> set[str]:
    keys = set()
    for line in (ROOT / ".env.example").read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            keys.add(line.split("=", 1)[0])
    return keys


def test_env_example_lists_every_variable():
    missing = [v for v in REQUIRED_ENV_VARS if v not in _env_example_keys()]
    assert not missing, f".env.example is missing {missing}"


def test_env_example_has_no_secret_values():
    for line in (ROOT / ".env.example").read_text().splitlines():
        if line.startswith("OPENAI_API_KEY="):
            assert line.split("=", 1)[1].split("#")[0].strip() == ""


def test_gitignore_keeps_secrets_and_local_state_out():
    ignored = (ROOT / ".gitignore").read_text().splitlines()
    for pattern in [".env", "data/*.rl", "data/*.json", "data/*.jsonl"]:
        assert pattern in ignored, f"{pattern} must be gitignored"
