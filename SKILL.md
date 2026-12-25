---
name: delegate-agents
description: Ask Claude Code or Codex for an answer, review, or implementation through its local CLI. Use only when the user explicitly requests delegation to one of these agents.
---

# Delegate to Claude Code or Codex

Only delegate when the user explicitly requests it. Use the requested target
(`claude` or `codex`). Keep the brief focused and omit credentials and unrelated
private context. The target CLI uses its own account and provider.

Resolve [scripts/delegate.py](scripts/delegate.py) relative to this SKILL.md.
Set `skill_dir` to the directory containing this file. Run from the project
the user wants to inspect or change.

```sh
python3 "$skill_dir/scripts/delegate.py" codex --mode ask --cwd "$PWD" \
  --prompt "Review the parser for edge cases. Give file and line references."
```

Choose the least access the task needs.

- `pure` for standalone questions. Claude has no tools unless images are supplied.
  Codex gets a read-only sandbox and a request to avoid inspecting files.
- `ask` (default) for project questions and reviews without edits.
- `edit` for authorized changes in place. Avoid concurrent edits to those files.
- `worktree` for authorized work on a new branch from HEAD. Uncommitted changes
  are excluded. Use separate worktrees for explicitly requested parallel edits.

Write modes allow shell commands. A worktree separates Git changes but does
not isolate the process. Claude can access the parent directories of supplied
images. Only grant additional directories when the task requires them.

For a long brief use stdin or `--prompt-file`. For follow-ups pass `--resume`
with the returned session ID and reuse the reported working directory as
`--cwd`. Resuming a worktree does not create another checkout. Use `--help`
for options and `--json` for structured output.

Check the exit status and verify the answer or changes. For a worktree, inspect
the status, untracked files and any commits, then run relevant tests. Report
the branch and directory. Preserve unmerged work and only merge or remove it
with authorization.
