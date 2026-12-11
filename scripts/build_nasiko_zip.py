"""Build the Nasiko upload zip (T-09): `uv run python scripts/build_nasiko_zip.py [--out PATH] [--a2a-ref REF]`.

Allowlist only, so .env, data/, .venv/ and .git/ can never get in. Layout Nasiko expects: Dockerfile
and AgentCard.json at the zip root (copied from nasiko/), plus pyproject.toml, uv.lock, src/, the three
scripts the container runs, and nasiko/. The A2A adapter (nasiko/a2a_server.py, nasiko/AgentCard.json)
is devin's T-22; until it is merged, `--a2a-ref origin/devin/T-22-a2a-adapter` takes it from git.
Refuses to write the zip if any file looks like it holds a key. Limits (Nasiko): < 100 MB zipped,
< 1,000 files, < 200 MB unzipped.
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ("scripts/seed_graph.py", "scripts/verify_graph.py", "scripts/run_llm_proxy.py")
A2A_FILES = ("nasiko/a2a_server.py", "nasiko/AgentCard.json")
SECRET_RE = re.compile(rb"sk-[A-Za-z0-9_-]{20,}|eyJ[A-Za-z0-9_-]{20,}\.[A-Za-z0-9_-]{20,}|-----BEGIN [A-Z ]*PRIVATE KEY")
MAX_FILES, MAX_UNZIPPED = 1000, 200 * 1024 * 1024


def collect(a2a_ref: str | None) -> dict[str, bytes]:
    files: dict[str, bytes] = {}

    def add(rel: str) -> None:
        files[rel] = (ROOT / rel).read_bytes()

    for rel in ("pyproject.toml", "uv.lock", *SCRIPTS):
        add(rel)
    for p in sorted((ROOT / "src").rglob("*.py")):
        if "__pycache__" not in p.parts:
            add(p.relative_to(ROOT).as_posix())
    for p in sorted((ROOT / "nasiko").iterdir()):
        if p.is_file() and p.suffix in (".py", ".sh", ".json", ".md", "") and not p.name.startswith("."):
            add(p.relative_to(ROOT).as_posix())
    for rel in A2A_FILES:
        if a2a_ref:
            files[rel] = subprocess.run(["git", "show", f"{a2a_ref}:{rel}"], cwd=ROOT, check=True,
                                        capture_output=True).stdout
        elif rel not in files:
            sys.exit(f"{rel} is missing (devin's T-22). Merge PR #19 or pass --a2a-ref origin/devin/T-22-a2a-adapter")
    files["Dockerfile"] = files["nasiko/Dockerfile"]
    files["AgentCard.json"] = files["nasiko/AgentCard.json"]
    return files


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", default=str(ROOT / "dist" / "nasiko-emr-reconciler.zip"))
    ap.add_argument("--a2a-ref", default=None, help="git ref to take nasiko/a2a_server.py + AgentCard.json from")
    args = ap.parse_args(argv)
    files = collect(args.a2a_ref)
    leaks = [rel for rel, data in files.items() if SECRET_RE.search(data)]
    if leaks:
        sys.exit(f"refusing to build: possible secret in {', '.join(leaks)}")
    total = sum(len(d) for d in files.values())
    if len(files) > MAX_FILES or total > MAX_UNZIPPED:
        sys.exit(f"too big for Nasiko: {len(files)} files, {total} bytes")
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for rel in sorted(files):
            info = zipfile.ZipInfo(rel, date_time=(2026, 12, 11, 0, 0, 0))
            info.external_attr = (0o755 if rel.endswith(".sh") else 0o644) << 16
            z.writestr(info, files[rel], zipfile.ZIP_DEFLATED)
    print(f"wrote {out}: {len(files)} files, {total} bytes unzipped, {out.stat().st_size} bytes zipped")
    return 0


if __name__ == "__main__":
    sys.exit(main())
