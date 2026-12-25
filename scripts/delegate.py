#!/usr/bin/env python3
"""Unified delegation wrapper for local Claude Code (`claude`) and Codex (`codex`) CLIs.

Runs the target agent in its own harness using the user's locally configured
credentials and prints a structured header (including SESSION_ID and optional
git worktree details) followed by the agent's response.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any


def slugify(text: str) -> str:
    slug = re.sub(r"[^a-zA-Z0-9._-]+", "-", text.strip().lower()).strip("-")
    return slug[:40] or "task"


def run_capture(cmd: list[str], cwd: Path | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        cmd,
        cwd=str(cwd) if cwd else None,
        text=True,
        capture_output=True,
    )


def create_git_worktree(repo_dir: Path, agent: str, name: str | None) -> tuple[Path, str, Path]:
    top = run_capture(["git", "rev-parse", "--show-toplevel"], cwd=repo_dir)
    if top.returncode != 0:
        raise RuntimeError(
            f"--mode worktree requires a git repository (not found at {repo_dir}): {top.stderr.strip()}"
        )
    repo_root = Path(top.stdout.strip())
    ts = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    label = slugify(name) if name else ts
    branch = f"delegate/{agent}-{label}-{ts}" if name else f"delegate/{agent}-{ts}"
    wt_dir = Path(tempfile.mkdtemp(prefix=f"delegate-{agent}-")).resolve()
    res = run_capture(["git", "worktree", "add", "-b", branch, str(wt_dir), "HEAD"], cwd=repo_root)
    if res.returncode != 0:
        if wt_dir.is_dir() and not any(wt_dir.iterdir()):
            wt_dir.rmdir()
        raise RuntimeError(f"Failed to create git worktree: {res.stderr.strip()}")
    return wt_dir, branch, repo_root


def collect_git_summary(wt_dir: Path) -> dict[str, str]:
    status = run_capture(["git", "status", "--short"], cwd=wt_dir).stdout.strip()
    diff_stat = run_capture(["git", "diff", "--stat"], cwd=wt_dir).stdout.strip()
    log_head = run_capture(["git", "log", "-n", "3", "--oneline"], cwd=wt_dir).stdout.strip()
    return {
        "git_status": status,
        "git_diff_stat": diff_stat,
        "git_recent_commits": log_head,
    }


def load_prompt(args: argparse.Namespace) -> str:
    if args.prompt is not None:
        return args.prompt
    if args.prompt_file is not None:
        return Path(args.prompt_file).read_text(encoding="utf-8")
    if not sys.stdin.isatty():
        data = sys.stdin.read()
        if data.strip():
            return data
    raise SystemExit("Error: provide a prompt via --prompt, --prompt-file, or stdin.")


def run_claude(
    prompt: str,
    mode: str,
    cwd: Path,
    args: argparse.Namespace,
) -> dict[str, Any]:
    binary = shutil.which("claude")
    if not binary:
        raise RuntimeError("`claude` CLI not found in PATH.")

    cmd = [binary, "-p", "--output-format", "json"]

    if args.resume:
        cmd += ["--resume", args.resume]
    if args.model:
        cmd += ["--model", args.model]
    if args.effort:
        cmd += ["--effort", args.effort]
    if args.ephemeral:
        cmd += ["--no-session-persistence"]

    effective_prompt = prompt
    image_dirs: set[Path] = set()
    if args.image:
        img_lines = []
        for img in args.image:
            p = Path(img).resolve()
            image_dirs.add(p.parent)
            img_lines.append(f"- {p}")
        effective_prompt = (
            f"{prompt}\n\nAttached image files (inspect them with Read):\n" + "\n".join(img_lines)
        )

    if mode == "pure":
        if args.image:
            cmd += ["--permission-mode", "plan", "--tools", "Read", "--allowedTools", "Read"]
        else:
            cmd += ["--tools", ""]
    elif mode == "ask":
        cmd += ["--permission-mode", "plan", "--tools", "Read,Grep,Glob", "--allowedTools", "Read,Grep,Glob"]
    elif mode in ("edit", "worktree"):
        perm = args.permission_mode or "acceptEdits"
        cmd += ["--permission-mode", perm]
        if perm == "acceptEdits":
            cmd += ["--allowedTools", "Read,Edit,Write,Bash,Grep,Glob"]
    else:
        raise RuntimeError(f"Unknown mode: {mode}")

    for d in sorted(image_dirs):
        cmd += ["--add-dir", str(d)]
    for d in args.add_dir or []:
        cmd += ["--add-dir", str(Path(d).resolve())]

    proc = subprocess.run(
        cmd,
        input=effective_prompt,
        cwd=str(cwd),
        text=True,
        capture_output=True,
        timeout=args.timeout,
    )

    session_id = args.resume
    response_text = ""
    raw_meta: dict[str, Any] = {}

    stdout = proc.stdout.strip()
    if stdout:
        try:
            payload = json.loads(stdout)
            if isinstance(payload, dict):
                session_id = payload.get("session_id") or session_id
                response_text = payload.get("result") or ""
                raw_meta = {
                    k: payload[k]
                    for k in ("is_error", "num_turns", "duration_ms", "total_cost_usd", "subtype")
                    if k in payload
                }
            else:
                response_text = stdout
        except json.JSONDecodeError:
            response_text = stdout

    return {
        "agent": "claude",
        "exit_code": proc.returncode,
        "session_id": session_id,
        "response": response_text,
        "stderr": proc.stderr.strip(),
        "meta": raw_meta,
    }


def run_codex(
    prompt: str,
    mode: str,
    cwd: Path,
    args: argparse.Namespace,
) -> dict[str, Any]:
    binary = shutil.which("codex")
    if not binary:
        raise RuntimeError("`codex` CLI not found in PATH.")

    with tempfile.NamedTemporaryFile(prefix="codex-last-", suffix=".md", delete=False) as tf:
        last_msg_path = Path(tf.name)

    try:
        sandbox = "read-only" if mode in ("pure", "ask") else "workspace-write"
        cmd = [binary, "exec", "--sandbox", sandbox, "-C", str(cwd)]
        for directory in args.add_dir or []:
            cmd += ["--add-dir", str(Path(directory).resolve())]
        if args.resume:
            cmd.append("resume")
        cmd += ["--json", "--skip-git-repo-check", "-o", str(last_msg_path)]
        if args.model:
            cmd += ["--model", args.model]
        if args.effort:
            cmd += ["-c", f"model_reasoning_effort={args.effort}"]
        if args.ephemeral:
            cmd.append("--ephemeral")
        for img in args.image or []:
            cmd += ["-i", str(Path(img).resolve())]
        if args.resume:
            cmd.append(args.resume)
        cmd.append("-")

        effective_prompt = prompt
        if mode == "pure":
            effective_prompt = (
                "Answer directly without running shell commands or inspecting local files.\n\n"
                + prompt
            )

        proc = subprocess.run(
            cmd,
            input=effective_prompt,
            cwd=str(cwd),
            text=True,
            capture_output=True,
            timeout=args.timeout,
        )

        session_id = args.resume
        usage: dict[str, Any] = {}
        fallback_messages: list[str] = []
        for line in proc.stdout.splitlines():
            line = line.strip()
            if not line.startswith("{"):
                continue
            try:
                ev = json.loads(line)
            except json.JSONDecodeError:
                continue
            if ev.get("type") == "thread.started" and ev.get("thread_id"):
                session_id = ev["thread_id"]
            elif ev.get("type") == "turn.completed" and isinstance(ev.get("usage"), dict):
                usage = ev["usage"]
            elif ev.get("type") == "item.completed":
                item = ev.get("item") or {}
                if item.get("type") == "agent_message" and item.get("text"):
                    fallback_messages.append(item["text"])

        response_text = ""
        if last_msg_path.exists():
            response_text = last_msg_path.read_text(encoding="utf-8").strip()
        if not response_text and fallback_messages:
            response_text = fallback_messages[-1]

        return {
            "agent": "codex",
            "exit_code": proc.returncode,
            "session_id": session_id,
            "response": response_text,
            "stderr": proc.stderr.strip(),
            "meta": {"usage": usage} if usage else {},
        }
    finally:
        try:
            last_msg_path.unlink(missing_ok=True)
        except OSError:
            pass


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Delegate a task to local `claude` or `codex` CLI."
    )
    parser.add_argument("agent", choices=["claude", "codex"], help="Target local agent.")
    parser.add_argument(
        "--mode",
        choices=["pure", "ask", "edit", "worktree"],
        default="ask",
        help="Execution mode (default: ask).",
    )
    parser.add_argument("--prompt", help="Prompt text.")
    parser.add_argument("--prompt-file", help="Path to a file containing the prompt.")
    parser.add_argument("--cwd", default=os.getcwd(), help="Working directory (default: current).")
    parser.add_argument("--name", help="Short task slug used for worktree/branch naming.")
    parser.add_argument("--resume", help="Session/thread ID to resume.")
    parser.add_argument("--model", help="Optional model override.")
    parser.add_argument("--effort", help="Optional reasoning effort override.")
    parser.add_argument(
        "--permission-mode",
        help="Optional Claude permission mode override (e.g. acceptEdits, auto, dontAsk).",
    )
    parser.add_argument("--image", action="append", help="Attach image path (repeatable).")
    parser.add_argument("--add-dir", action="append", help="Extra directory access (repeatable).")
    parser.add_argument("--out", help="Write raw final response text to this file.")
    parser.add_argument("--ephemeral", action="store_true", help="Do not persist session.")
    parser.add_argument("--timeout", type=int, default=900, help="Timeout in seconds (default: 900).")
    parser.add_argument("--json", action="store_true", help="Output structured JSON.")
    args = parser.parse_args()

    if args.resume and args.ephemeral:
        parser.error("--resume requires a persistent session")
    if args.agent == "codex" and args.add_dir and args.mode in ("pure", "ask"):
        parser.error("Codex --add-dir grants write access and requires edit or worktree mode")
    if not shutil.which(args.agent):
        parser.error(f"{args.agent} CLI not found in PATH")
    prompt = load_prompt(args)
    target_cwd = Path(args.cwd).resolve()
    if not target_cwd.is_dir():
        raise SystemExit(f"Error: --cwd is not a directory: {target_cwd}")

    worktree_path: Path | None = None
    branch: str | None = None
    if args.mode == "worktree" and not args.resume:
        worktree_path, branch, _ = create_git_worktree(target_cwd, args.agent, args.name)
        run_cwd = worktree_path
    else:
        run_cwd = target_cwd

    if args.agent == "claude":
        result = run_claude(prompt, args.mode, run_cwd, args)
    else:
        result = run_codex(prompt, args.mode, run_cwd, args)

    result["mode"] = args.mode
    result["cwd"] = str(run_cwd)
    if worktree_path:
        result["worktree_path"] = str(worktree_path)
        result["branch"] = branch
        result.update(collect_git_summary(worktree_path))

    if args.out:
        out_path = Path(args.out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(result["response"], encoding="utf-8")

    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print(f"AGENT: {result['agent']}")
        print(f"MODE: {result['mode']}")
        print(f"EXIT_CODE: {result['exit_code']}")
        print(f"SESSION_ID: {result['session_id'] or 'none'}")
        print(f"CWD: {result['cwd']}")
        if worktree_path:
            print(f"WORKTREE: {worktree_path}")
            print(f"BRANCH: {branch}")
            if result.get("git_status"):
                print("GIT_STATUS:")
                print(result["git_status"])
            if result.get("git_diff_stat"):
                print("GIT_DIFF_STAT:")
                print(result["git_diff_stat"])
        print("--- RESPONSE ---")
        print(result["response"])
        if result["exit_code"] != 0 and result["stderr"]:
            print("--- STDERR ---", file=sys.stderr)
            print(result["stderr"], file=sys.stderr)

    return int(result["exit_code"])


if __name__ == "__main__":
    raise SystemExit(main())
