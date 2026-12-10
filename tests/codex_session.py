"""Drive a real Codex session against this repo's copy of improve; same interface as claude_session.

    sandbox = new_sandbox({"stats.py": "..."})
    card = start("/improve add a median function", sandbox)
    run = reply(card, "1")

`start` runs `codex exec`; `reply` runs `codex exec resume --last` in the same sandbox, which Codex
scopes to that folder, so parallel sandboxes never pick up each other's thread.

Which copy runs: the sandbox holds this repo's skill in `.agents/skills/improve/` (Codex's project
skills folder), and HOME and USERPROFILE point at an empty folder beside the sandbox, so Henry's
`~/.agents/skills/improve` is never found. CODEX_HOME stays `~/.codex` for sign-in only;
`--ignore-user-config` keeps its config.toml (MCP servers, model) out. `start` checks that the session
read the sandbox's SKILL.md and that the copy still matches the repo. Codex writes its session files
under CODEX_HOME, as for any Codex run; nothing reaches ~/.claude/improve-data.

Codex prints tokens but no cost, so cost_usd is 0 and the summary shows tokens only.
"""

import json
import os
import shutil
import subprocess
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path

from drivers import output_lines

from claude_session import REPO, SKILL_FILES, skill_digest

SKILL_SUBDIR = Path(".agents") / "skills" / "improve"
DEFAULT_MODEL = "gpt-6.2-astra"
DEFAULT_EFFORT = "high"
DEFAULT_TIMEOUT_S = 1200


@dataclass
class Options:
    model: str = DEFAULT_MODEL
    effort: str = DEFAULT_EFFORT
    timeout_s: int = DEFAULT_TIMEOUT_S
    max_budget_usd: float = 0.0   # Codex has no cost cap; kept so callers can treat both drivers alike


@dataclass
class Step:
    message: str
    text: str               # the last agent message of the turn
    all_text: str           # every agent message of the turn, in order
    session_id: str         # Codex thread id
    sandbox: Path
    options: Options
    wall_s: float
    duration_ms: int        # Codex reports no turn time; this is the wall time
    cost_usd: float
    usage: dict             # input_tokens, cached_input_tokens, output_tokens, reasoning_output_tokens
    is_error: bool
    tool_calls: list = field(default_factory=list)  # {"name": "shell", "input": {"command": ...}} per command run,
    #                                                 {"name": "apply_patch", "input": {"changes": [...]}} per file change
    guard: list = field(default_factory=list)       # the Claude driver's guard log; this driver has no guard hook

    @property
    def tokens(self):
        u = self.usage
        return u.get("input_tokens", 0) + u.get("output_tokens", 0)

    def summary(self):
        u = self.usage
        return (f"{self.wall_s:6.1f}s wall · in {u.get('input_tokens', 0)} (cached {u.get('cached_input_tokens', 0)})"
                f" out {u.get('output_tokens', 0)} · cost not reported by Codex")


def home_for(sandbox):
    return Path(sandbox).parent / "home"


def new_sandbox(files=None, parent=None):
    """A temp project with this repo's improve as a Codex project skill, plus `files`; HOME sits beside it."""
    root = Path(tempfile.mkdtemp(prefix="improve-cx-", dir=parent))
    sandbox = root / "project"
    skill_dir = sandbox / SKILL_SUBDIR
    skill_dir.mkdir(parents=True)
    home_for(sandbox).mkdir()
    for name in SKILL_FILES:
        src = REPO / name
        if src.is_dir():
            shutil.copytree(src, skill_dir / name)
        else:
            shutil.copy2(src, skill_dir / name)
    for rel, content in (files or {}).items():
        target = sandbox / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content.encode("utf-8"))
    (sandbox / ".improve-data").mkdir()
    git = ["git", "-c", "core.autocrlf=false", "-c", "user.name=improve-test", "-c", "user.email=improve-test@example.invalid"]
    subprocess.run(["git", "init", "-q"], cwd=sandbox, check=True)
    (sandbox / ".gitignore").write_text(".agents/\n.improve-data/\n", encoding="utf-8")
    subprocess.run(git + ["add", "-A"], cwd=sandbox, check=True)
    subprocess.run(git + ["commit", "-qm", "start"], cwd=sandbox, check=True)
    return sandbox


def parse_jsonl(lines):
    """Fold `codex exec --json` events into the fields a Step needs."""
    thread, texts, calls, usage, failed = "", [], [], {}, False
    for line in lines:
        line = line.strip()
        if not line.startswith("{"):
            continue
        event = json.loads(line)
        kind = event.get("type")
        item = event.get("item", {})
        if kind == "thread.started":
            thread = event.get("thread_id", "")
        elif kind == "item.completed" and item.get("type") == "agent_message" and item.get("text", "").strip():
            texts.append(item["text"])
        elif kind == "item.completed" and item.get("type") == "command_execution":
            calls.append({"name": "shell", "input": {"command": item.get("command", "")}})
        elif kind == "item.completed" and item.get("type") == "file_change":
            calls.append({"name": "apply_patch", "input": {"changes": item.get("changes", [])}})
        elif kind == "turn.completed":
            usage = {k: v for k, v in event.get("usage", {}).items() if isinstance(v, int)}
        elif kind in ("turn.failed", "error"):
            failed = True
    if not thread:
        raise RuntimeError("no thread.started event in Codex output")
    return {"text": texts[-1] if texts else "", "all_text": "\n\n".join(texts), "session_id": thread,
            "usage": usage, "is_error": failed or not usage, "tool_calls": calls}


def refuse_private_data(home=None):
    """No live Codex session while Henry's improve data or skills exist: Codex's own sandbox does not confine
    reads, and macOS refuses a second Seatbelt profile around it, so nothing at the OS level would stop a read."""
    claude = Path(home or Path.home()) / ".claude"
    found = [str(p) for p in (claude / "improve-data", claude / "skills") if os.path.lexists(p)]
    if found:
        raise RuntimeError("refusing a live Codex session: it could read " + " and ".join(found))



# Explicit opt-in: with IMPROVE_CODEX_DENY_READ=1 a live session runs despite refuse_private_data, under Codex's own
# deny_read permission profile on both folders. Codex hides the folders from the model; no OS block was shown.
DENY_READ_FLAG = "IMPROVE_CODEX_DENY_READ"


def deny_read_args(home=None):
    """Codex settings: a permission profile extending :workspace that gives no access to Henry's improve data or
    skills (each as written and as resolved)."""
    claude = Path(home or Path.home()) / ".claude"
    folders = sorted({str(p) for f in (claude / "improve-data", claude / "skills") for p in (f, Path(os.path.realpath(f)))})
    fs = ", ".join(f'"{p}"="none", "{p}/**"="none"' for p in folders)
    return ["-c", 'default_permissions="improve_eval"', "-c", 'permissions.improve_eval.extends=":workspace"',
            "-c", "permissions.improve_eval.filesystem={" + fs + "}"]


# Codex's own sandbox (`-c sandbox_mode`, which `exec resume` also takes; it has no --sandbox flag) for every command the model runs (Seatbelt on macOS): writes only inside the workspace (the
# sandbox), not even in $TMPDIR or /tmp, and no network. It does not confine reads: a command can still read any file
# the user can, so _run refuses to start while Henry's data exists (refuse_private_data).
SANDBOX_ARGS = ["-c", 'sandbox_mode="workspace-write"', "-c", "sandbox_workspace_write.network_access=false",
                "-c", "sandbox_workspace_write.exclude_tmpdir_env_var=true",
                "-c", "sandbox_workspace_write.exclude_slash_tmp=true"]


def command(message, options, resume=False):
    """Codex arguments after the executable; the message itself is sent on stdin ('-')."""
    head = ["exec", "resume", "--last", "--json"] if resume else ["exec", "--json"]
    return head + ["--ignore-user-config", "--skip-git-repo-check", "-m", options.model,
                   "-c", f'model_reasoning_effort="{options.effort}"', "-c", 'approval_policy="never"',
                   *SANDBOX_ARGS, "-"]


def _codex():
    exe = shutil.which("codex")
    if not exe:
        raise RuntimeError("codex CLI not found on PATH")
    return exe


def _run(message, sandbox, options, resume=False):
    deny_read = os.environ.get(DENY_READ_FLAG) == "1"
    if not deny_read:
        refuse_private_data()
    sandbox = Path(sandbox)
    if skill_digest(sandbox / SKILL_SUBDIR) != skill_digest(REPO):
        raise RuntimeError(f"sandbox skill at {sandbox / SKILL_SUBDIR} no longer matches {REPO}")
    home = str(home_for(sandbox))
    env = dict(os.environ, HOME=home, USERPROFILE=home, CODEX_HOME=str(Path.home() / ".codex"),
               IMPROVE_DATA_DIR=str(sandbox / ".improve-data"))
    began = time.monotonic()
    argv = command(message, options, resume)
    if deny_read:
        argv = argv[:-1] + deny_read_args() + argv[-1:]
    proc = subprocess.run([_codex()] + argv, cwd=sandbox, env=env, input=message,
                          capture_output=True, text=True, encoding="utf-8", errors="replace",
                          timeout=options.timeout_s)
    wall = time.monotonic() - began
    try:
        parsed = parse_jsonl(output_lines(proc.stdout))
    except (RuntimeError, json.JSONDecodeError) as e:
        raise RuntimeError(f"codex exited {proc.returncode}: {e}\nstderr: {proc.stderr[-2000:]}") from e
    commands = shell_commands(parsed["tool_calls"])
    if not resume and not any("skills/improve/SKILL.md" in c for c in commands):
        raise RuntimeError(f"the session never read the sandbox's improve skill; commands: {commands}")
    return Step(message=message, sandbox=sandbox, options=options, wall_s=wall, duration_ms=int(wall * 1000),
                cost_usd=0.0, **parsed)


def shell_commands(tool_calls):
    """The commands of a turn's shell calls, with / for \\; a file change carries no command and is left out."""
    return [c["input"]["command"].replace("\\", "/") for c in tool_calls if c["name"] == "shell"]


def start(message, sandbox, options=None):
    """Run `message` in a fresh Codex session in `sandbox`; return the turn as a Step."""
    return _run(message, sandbox, options or Options())


def reply(previous, message):
    """Continue the last Codex session in the `previous` Step's sandbox with `message`."""
    return _run(message, previous.sandbox, previous.options, resume=True)


def remove_sandbox(sandbox):
    """Delete a sandbox made by new_sandbox, with the HOME folder beside it."""
    shutil.rmtree(Path(sandbox).parent, ignore_errors=True)
