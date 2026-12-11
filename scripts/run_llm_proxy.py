"""Run the LLM proxy + ledger: `make llm-proxy`.

Reads LLM_MODE, LLM_PROXY_PORT, LLM_LEDGER_PATH (and OPENAI_API_KEY for live) from the environment;
variables not already set come from ./.env. Point the app at it with LLM_BASE_URL=http://localhost:<port>/v1.
"""

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import uvicorn
from dotenv import load_dotenv

from src.llm_ledger.ledger import default_ledger_path
from src.llm_ledger.proxy import create_app


def main() -> None:
    load_dotenv(Path.cwd() / ".env", override=False)
    port = int(os.environ.get("LLM_PROXY_PORT", "8010"))
    print(f">>> LLM proxy: mode={os.environ.get('LLM_MODE', 'mock')} port={port} ledger={default_ledger_path()}")
    uvicorn.run(create_app(), host="127.0.0.1", port=port, log_level="warning")


if __name__ == "__main__":
    main()
