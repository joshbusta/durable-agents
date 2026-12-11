# Changes

The architecture changelog, as **one file per PR** (AGENTS.md rule 10), so parallel PRs never conflict.

- File name: the PR's branch name with `/` replaced by `-`, e.g. `cc-T-07-phase2.md`.
- Content: one or more lines `- YYYY-MM-DD: T-XX <what changed and why it matters to others> (<agent-id>)`.
- Never edit another PR's file. To correct an entry, add a line to your own file.
- Read them all, sorted by date then text: `cat docs/changes/*-*.md | sort`
