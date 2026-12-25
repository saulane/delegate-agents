# Delegate Agents

Ask another coding agent for a second opinion, or give it a change to make on a separate Git branch. For example, while working in Gemini CLI you can say:

> Ask Codex to review the parser for missing edge cases. Leave the files unchanged.

Codex, Gemini CLI and Claude Code can load this skill. The two agents it can **call** are Claude Code and Codex. You can also run [delegate.py](scripts/delegate.py) directly.

## What you need

- Python 3.9 or later. The script uses only the standard library.
- The target CLI (`claude` or `codex`) on your PATH, already signed in.
- Git with at least one commit for worktree mode.

The target uses its existing model and account settings. Its provider may receive your prompt and project context, and normal usage charges may apply. Keep secrets out of the brief.

## Install with an agent

Open this repository in your coding agent and paste this instruction:

> Install delegate-agents for the CLI I am using. Follow the table below and respect any custom skill directory already configured. Check Python and the target CLI. Create a new delegate-agents folder under the chosen skills directory. Copy only SKILL.md and scripts/delegate.py, keeping the scripts subfolder. Stop if the destination already exists. Run the installed script with python3 and --help to verify it. Report the installed path and any missing prerequisites. Do not change credentials or start a model request.

| Host | User skill directory |
| --- | --- |
| [Codex](https://developers.openai.com/codex/skills/) | `~/.agents/skills/` |
| [Gemini CLI](https://geminicli.com/docs/cli/skills/) | `~/.gemini/skills/` or the shared `~/.agents/skills/` |
| [Claude Code](https://code.claude.com/docs/en/skills) | `~/.claude/skills/` |

For Codex and Gemini together, one copy in the shared directory is enough. If your setup already uses `~/.codex/skills/`, you can use that directory for Codex.

## Install by hand

From the repository root on macOS or Linux, choose the directory from the table. This example uses the shared directory.

```sh
(
  set -e
  base="$HOME/.agents/skills"
  dest="$base/delegate-agents"
  mkdir -p "$base"
  mkdir "$dest"
  mkdir "$dest/scripts"
  cp SKILL.md "$dest/"
  cp scripts/delegate.py "$dest/scripts/"
  python3 "$dest/scripts/delegate.py" --help
)
```

Start a new session so the host can discover the skill. To uninstall, remove only the installed `delegate-agents` folder.

## Run it directly

From this repository, try a standalone question or point the script at a Git project.

```sh
python3 scripts/delegate.py claude --mode pure --prompt "When is a retry safe?"

python3 scripts/delegate.py codex --mode ask --cwd . \
  --prompt "Review scripts/delegate.py for error handling gaps."
```

| Mode | What happens |
| --- | --- |
| `pure` | Claude runs without tools unless you supply images. Codex is asked to avoid file access in a read-only sandbox. |
| `ask` (default) | The agent can inspect the project for a review or question. |
| `edit` | The agent can change files and run commands in the selected directory. |
| `worktree` | The agent edits a new Git checkout of HEAD on a new branch. Local uncommitted changes stay behind. |

Use write modes only in trusted projects. Claude defaults to accepting edits and preapproving shell commands in these modes. A worktree keeps changes separate but is not a security sandbox. Review the reported branch and checkout before merging. Save your changes before cleaning up the temporary checkout.

The script prints the answer, working directory and session ID when available. For a follow-up, pass `--resume ID` with the same agent, mode and reported `--cwd`. Use `--ephemeral` for a one-off session or `--json` for automation. Treat output as private because it can contain local paths, session IDs and project details.
