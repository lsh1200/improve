"""Drive a real Claude Code session against this repo's copy of improve.

    sandbox = new_sandbox({"stats.py": "..."})
    card = start("/improve add a median function", sandbox)
    review = reply(card, "yes")

`start` runs the message in a fresh `claude -p` session; `reply` continues that same
session with `--resume`. Each returns a Step with the final text, the wall time, the
token usage and cost from Claude Code's JSON output, and the session id.

Why a sandbox: a user skill beats a project skill of the same name, so the session runs
in a temp folder holding a copy of this repo's skill in `.claude/skills/improve/`, with
`--setting-sources project,local` so the installed copy under ~/.claude is never loaded.
Every step checks that the session listed `improve` and ran in that sandbox, and that
the sandbox copy still matches the repo.

Confinement (settings()): file tools write only inside the project (permission rules, and the session_guard.py hook
on every tool call); the shell runs in Claude Code's own Bash sandbox (macOS Seatbelt) with no network and no way out,
writing only to the project and Claude Code's per-user temp folder, which CLAUDE_CODE_TMPDIR puts in a short
folder of the sandbox's own (/tmp/isb-*/claude-<uid>, removed with the sandbox). Reads: ~/.claude/skills, ~/.claude/improve-data and this checkout are denied to the shell and
the file tools; the rest of the machine stays readable to the shell. Live checks: see the ticket 22 report.
"""

import hashlib
import json
import os
import re
import shlex
import shutil
import sys
import subprocess
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
from drivers import SKILL_FILES, output_lines
SKILL_SUBDIR = Path(".claude") / "skills" / "improve"

DEFAULT_MODEL = "claude-opus-5-5"
DEFAULT_EFFORT = "high"
DEFAULT_BUDGET_USD = 2.0
DEFAULT_TIMEOUT_S = 1200
# Every shell command is allowed: Claude Code's Bash sandbox (settings()) is the boundary. Narrower rules left real
# work refused: with no one to answer a prompt, `python3 -m csvsummary data/orders.csv; echo "exit=$?"` was denied as
# needing approval (2026-12-10).
DEFAULT_ALLOWED_TOOLS = ["Read", "Edit", "Write", "Glob", "Grep", "Bash"]


# Lean session flags (measured: about half the tokens per card): per-machine text
# moves out of the system prompt so fresh sessions share a cached prefix, no MCP servers, and only the built-in
# tools a card or a practice run uses.
LEAN_ARGS = ["--exclude-dynamic-system-prompt-sections", "--strict-mcp-config",
             "--tools", "Read,Edit,Write,Glob,Grep,Bash,PowerShell,Skill"]


@dataclass
class Options:
    model: str = DEFAULT_MODEL
    effort: str = DEFAULT_EFFORT
    max_budget_usd: float = DEFAULT_BUDGET_USD
    timeout_s: int = DEFAULT_TIMEOUT_S
    allowed_tools: list = field(default_factory=lambda: list(DEFAULT_ALLOWED_TOOLS))
    lean: bool = True       # False: the full configuration, for numbers that must describe real use
    plugin_dirs: list = field(default_factory=list)   # e.g. pstack's folder; user plugins are off otherwise
    transcript: object = None  # a file path or a callable taking the text: each turn's raw stream-json output
    tools: list = None      # the only built-in tools the session has (lean only); None: those in LEAN_ARGS
    persist: bool = True    # False: no session file is kept (a session that is never resumed)
    denied_tools: list = field(default_factory=list)  # deny rules, e.g. Read(//abs/path/**); deny beats allow
    guard: bool = True      # the session_guard.py hook: no tool touches PROTECTED, writes only inside the sandbox
    shell_only: list = None  # with the guard: the only exact Bash commands that may run (None: no shell, unless...)
    sandboxed_shell: bool = False  # ...this: any shell command, confined by Claude Code's Bash sandbox (quality runs)
    log_command: dict = None  # with the guard: {"script", "data"}, the improve log command it also allows (see the hook)
    read_only: list = None   # with the guard: folders inside the sandbox no tool may write to
    list_dirs: bool = False  # with the guard: also `ls -1A -- "<one folder inside the sandbox>"` (session_guard.LISTING)


@dataclass
class Step:
    message: str            # what was sent
    text: str               # the final assistant text of the turn (the card, or the run's last message)
    all_text: str           # every assistant text block of the turn, in order
    session_id: str
    sandbox: Path
    options: Options
    wall_s: float           # measured around the CLI call, startup included
    duration_ms: int        # Claude Code's own turn time
    duration_api_ms: int
    cost_usd: float
    usage: dict             # input, output, cache read and cache creation tokens
    num_turns: int
    is_error: bool
    permission_denials: list
    skills: list            # skills the session listed at start
    tool_calls: list = field(default_factory=list)  # {"name", "input"} of every tool call, in order
    guard: list = field(default_factory=list)       # the guard hook's log lines for this turn: every call it judged

    @property
    def tokens(self):
        u = self.usage
        return sum(u.get(k, 0) for k in ("input_tokens", "output_tokens", "cache_read_input_tokens", "cache_creation_input_tokens"))

    def summary(self):
        u = self.usage
        return (f"{self.wall_s:6.1f}s wall · {self.duration_ms / 1000:6.1f}s CC · in {u.get('input_tokens', 0)} "
                f"out {u.get('output_tokens', 0)} cache-read {u.get('cache_read_input_tokens', 0)} "
                f"cache-write {u.get('cache_creation_input_tokens', 0)} · ${self.cost_usd:.3f}")


def skill_digest(root):
    """Hash of the skill files under root, to prove the sandbox copy is this repo's."""
    h = hashlib.sha256()
    root = Path(root)
    for name in SKILL_FILES:
        p = root / name
        paths = sorted(p.rglob("*")) if p.is_dir() else [p]
        for f in paths:
            if f.is_file():
                h.update(f.relative_to(root).as_posix().encode())
                h.update(f.read_bytes().replace(b"\r\n", b"\n"))
    return h.hexdigest()


def new_sandbox(files=None, parent=None, home=None, scaffold=None):
    """A project folder with this repo's improve installed as a project skill, plus `files`. It is recorded,
    so remove_sandbox can clean up what it causes under `home` (default: the user's home).

    Layout: <root>/project is the project (the session's working directory), <root>/tmp/session-tmp names
    the short /tmp/isb-* folder that holds Claude Code's per-user temp folder (with the project, the only places its
    sandboxed shell may write), <root>/guard the guard's config and
    log; a case's setup may put more folders beside the project (qs-cost-report:
    ../improve-data, ../qs-skills), which the session may read. <root> sits outside the user's home.
    `scaffold`: a case's scaffold.sh, run with bash in the still-empty project (it copies the practice project and
    may make its own git history). The skill goes in afterwards and is kept out of git through .git/info/exclude."""
    import opencode_session  # it imports this module
    base = Path(parent) if parent else opencode_session.sandbox_root()
    opencode_session.refuse_home(base, "a sandbox")  # before anything is created
    base.mkdir(parents=True, exist_ok=True)
    root = Path(tempfile.mkdtemp(prefix="improve-sbx-", dir=base))
    sandbox = root / "project"
    sandbox.mkdir()
    (root / "tmp").mkdir()
    # Claude Code's per-user temp folder (CLAUDE_CODE_TMPDIR) must have a short path, or Claude Code falls back to
    # the shared /tmp/claude-<uid> (seen 2026-12-10 with a /var/folders root): a short folder of its own under /tmp.
    short = tempfile.mkdtemp(prefix="isb-", dir="/tmp" if os.name != "nt" else None)
    (root / "tmp" / "session-tmp").write_text(short, encoding="utf-8")
    _record(sandbox, home)
    if scaffold:
        subprocess.run(["bash", str(scaffold)], cwd=sandbox, check=True, capture_output=True)
    skill_dir = sandbox / SKILL_SUBDIR
    skill_dir.mkdir(parents=True)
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
    # Commit the starting files so a run can show its diff as proof (unless the scaffold made the history).
    git = ["git", "-c", "core.autocrlf=false", "-c", "user.name=improve-test", "-c", "user.email=improve-test@example.invalid"]
    made_history = (sandbox / ".git").exists()
    if not made_history:
        subprocess.run(["git", "init", "-q"], cwd=sandbox, check=True)
    with open(sandbox / ".git" / "info" / "exclude", "a", encoding="utf-8") as f:
        f.write("\n.claude/\n.improve-data/\n")
    if not made_history:
        subprocess.run(git + ["add", "-A"], cwd=sandbox, check=True)
        subprocess.run(git + ["commit", "-q", "--allow-empty", "-m", "start"], cwd=sandbox, check=True)
    return sandbox


def beside(sandbox):
    """The folders a case's setup put beside the project, which the session may read (not the TMPDIR)."""
    root = Path(sandbox).parent
    if Path(sandbox).name != "project" or not (root / "tmp").is_dir():  # not this driver's layout: nothing beside
        return []
    return sorted(p for p in root.iterdir() if p.is_dir() and p.name not in ("project", "tmp", "guard"))


def session_tmp(sandbox):
    """The sandbox's own short folder for Claude Code's per-user temp folder (<it>/claude-<uid>)."""
    return Path((Path(sandbox).parent / "tmp" / "session-tmp").read_text(encoding="utf-8"))


def improve_data_dir(sandbox):
    """IMPROVE_DATA_DIR: the case's seeded ../improve-data when it has one, else <project>/.improve-data."""
    seeded = Path(sandbox).parent / "improve-data"
    return seeded if seeded.is_dir() else Path(sandbox) / ".improve-data"


def parse_stream(lines):
    """Fold Claude Code's stream-json lines into the fields a Step needs."""
    init, result, texts, calls = {}, {}, [], []
    for line in lines:
        line = line.strip()
        if not line.startswith("{"):
            continue
        event = json.loads(line)
        kind = event.get("type")
        if kind == "system" and event.get("subtype") == "init":
            init = event
        elif kind == "assistant":
            for block in event.get("message", {}).get("content", []):
                if block.get("type") == "text" and block.get("text", "").strip():
                    texts.append(block["text"])
                elif block.get("type") == "tool_use":
                    calls.append({"id": block.get("id", ""), "name": block.get("name", ""),
                                  "input": block.get("input", {})})
        elif kind == "result":
            result = event
    if not result:
        raise RuntimeError("no result event in Claude Code output")
    return {
        "init": init,
        "text": result.get("result") or (texts[-1] if texts else ""),
        "all_text": "\n\n".join(texts),
        "session_id": result.get("session_id", ""),
        "duration_ms": result.get("duration_ms", 0),
        "duration_api_ms": result.get("duration_api_ms", 0),
        "cost_usd": result.get("total_cost_usd", 0.0),
        "usage": {k: v for k, v in result.get("usage", {}).items() if isinstance(v, int)},
        "num_turns": result.get("num_turns", 0),
        "is_error": bool(result.get("is_error")),
        "permission_denials": result.get("permission_denials", []),
        "tool_calls": calls,
    }


def _claude():
    exe = shutil.which("claude")
    if not exe:
        raise RuntimeError("claude CLI not found on PATH")
    return exe


FILE_TOOLS = ("Edit", "Write", "NotebookEdit")
# What a session may never read, through a file tool or the shell: the user's installed skills and improve data,
# and this checkout (it holds the quality cases' checklists).
PRIVATE = ["~/.claude/skills", "~/.claude/improve-data", str(REPO)]
GUARD = Path(__file__).resolve().parent / "session_guard.py"
# What no test session may read or write: the user's own improve data and installed skills.
PROTECTED = [Path.home() / ".claude" / "improve-data", Path.home() / ".claude" / "skills"]


def guard_dir(sandbox):
    """The guard's config and decision log for a sandbox: <root>/guard, beside the project and outside both places
    a session may write (the project through the file tools; the project and <root>/tmp from the shell)."""
    return Path(sandbox).parent / "guard"


def write_guard_config(sandbox, options):
    d = guard_dir(sandbox)
    d.mkdir(parents=True, exist_ok=True)
    tools = list(options.tools) if options.tools else LEAN_ARGS[-1].split(",")
    cfg = {"sandbox": str(Path(sandbox).resolve()), "home": str(Path.home()), "log": str(d / "log.jsonl"),
           "protect": [str(p) for p in PROTECTED], "shell_only": options.shell_only, "tools": tools,
           "sandboxed_shell": options.sandboxed_shell, "list_dirs": options.list_dirs,
           "log_command": options.log_command, "read_only": options.read_only}
    path = d / f"config-{time.time_ns()}.json"
    path.write_text(json.dumps(cfg), encoding="utf-8")
    return path


def unjudged(tool_calls, guard):
    """The turn's tool calls with no guard decision for the same tool-call id and tool."""
    judged = {(g.get("tool_use_id"), g.get("tool")) for g in guard if g.get("event", "PreToolUse") == "PreToolUse"}
    return [c for c in tool_calls if (c.get("id"), c.get("name")) not in judged]


def settings(guard_config=None):
    """The session's --settings.

    File tools: writes outside the working directory are refused in every permission mode, deny always beats
    allow, PRIVATE is a Read deny rule, and with a guard config the session_guard.py hook judges every tool call (a
    failure to run it blocks the call).

    Shell: Claude Code's own Bash sandbox (macOS Seatbelt) with no way out: no unsandboxed retry
    (allowUnsandboxedCommands false), no excluded command, no session at all when the sandbox cannot start, no
    network (no domain allowed), PRIVATE unreadable. Its writes go to the working directory and Claude Code's
    per-user temp folder, which the docs say is always writable; _run moves that folder into the sandbox's own short
    folder with CLAUDE_CODE_TMPDIR (session_tmp). Reads elsewhere on the machine are not closed."""
    out = {"permissions": {"blockWritesOutsideWorkingDirectories": True,
                           "deny": [f"Read({p if p.startswith('~') else '/' + p}/**)" for p in PRIVATE]},
           "sandbox": {"enabled": True, "failIfUnavailable": True, "allowUnsandboxedCommands": False,
                       "autoAllowBashIfSandboxed": True, "excludedCommands": [],
                       "filesystem": {"denyRead": list(PRIVATE)}}}
    if guard_config:
        hook = " ".join(shlex.quote(str(a)) for a in (sys.executable, GUARD, guard_config))
        handler = {"type": "command", "command": hook, "timeout": 30, "onFailure": "block"}
        # PreToolUse does not see shell commands a skill injects while loading; PreSkillShellCommand does.
        out["hooks"] = {"PreToolUse": [{"matcher": "*", "hooks": [handler]}],
                        "PreSkillShellCommand": [{"matcher": "Bash|PowerShell", "hooks": [handler]}]}
    return json.dumps(out)


def allow_rules(allowed_tools, sandbox=None):
    """The allow rules: a file tool is approved only under the sandbox's real path (`//` marks an absolute path in
    a rule), since a bare `Edit` or `Write` would also approve paths outside it; with no sandbox, not at all."""
    rules = []
    for tool in allowed_tools:
        if tool in FILE_TOOLS:
            if sandbox is not None:
                rules.append(f"{tool}(/{Path(sandbox).resolve()}/**)")
        else:
            rules.append(tool)
    if sandbox is not None:  # a case's folders beside the project, read only
        rules += [f"Read(/{p.resolve()}/**)" for p in beside(sandbox)]
    return rules


def command(options, resume=None, sandbox=None, guard_config=None):
    """CLI arguments after the executable. The message goes on stdin: claude is a .CMD shim on Windows,
    and cmd.exe cuts an argument at its first newline (and escapes `!`). Anything that would ask for permission
    is denied (`--permission-prompts none`)."""
    cmd = ["-p", "--output-format", "stream-json", "--verbose",
           "--setting-sources", "project,local",
           "--settings", settings(guard_config), "--permission-prompts", "none",
           "--model", options.model, "--effort", options.effort,
           "--max-budget-usd", str(options.max_budget_usd),
           "--permission-mode", "acceptEdits",
           "--allowedTools", *allow_rules(options.allowed_tools, sandbox)]
    if options.denied_tools:
        cmd += ["--disallowedTools", *options.denied_tools]
    if options.lean:
        cmd += LEAN_ARGS[:-1] + [",".join(options.tools)] if options.tools else LEAN_ARGS
    if not options.persist:
        cmd += ["--no-session-persistence"]
    if options.denied_tools:
        cmd += ["--disallowedTools", *options.denied_tools]
    for d in options.plugin_dirs:
        cmd += ["--plugin-dir", str(d)]
    return cmd + ["--resume", resume] if resume else cmd


def _run(message, sandbox, options, resume=None):
    sandbox = Path(sandbox)
    if skill_digest(sandbox / SKILL_SUBDIR) != skill_digest(REPO):
        raise RuntimeError(f"sandbox skill at {sandbox / SKILL_SUBDIR} no longer matches {REPO}")
    # CLAUDE_CODE_TMPDIR: Claude Code's per-user temp folder (always writable from the sandboxed shell, and the
    # shell's $TMPDIR) goes inside the sandbox root instead of /tmp/claude-<uid>.
    env = dict(os.environ, IMPROVE_DATA_DIR=str(improve_data_dir(sandbox)), CLAUDE_CODE_TMPDIR=str(session_tmp(sandbox)))
    config = write_guard_config(sandbox, options) if options.guard else None
    log = guard_dir(sandbox) / "log.jsonl"
    seen = log.stat().st_size if log.exists() else 0
    began = time.monotonic()
    proc = subprocess.run([_claude()] + command(options, resume, sandbox, config), cwd=sandbox, env=env, input=message,
                          capture_output=True, text=True, encoding="utf-8", errors="replace",
                          timeout=options.timeout_s)
    wall = time.monotonic() - began
    if callable(options.transcript):  # a runner's writer (eval_quality writes through its output root)
        options.transcript(proc.stdout)
    elif options.transcript:
        Path(options.transcript).write_text(proc.stdout, encoding="utf-8")
    try:
        parsed = parse_stream(output_lines(proc.stdout))
    except (RuntimeError, json.JSONDecodeError) as e:
        raise RuntimeError(f"claude exited {proc.returncode}: {e}\nstderr: {proc.stderr[-2000:]}") from e
    init = parsed.pop("init")
    if options.guard:
        with open(log, "rb") if log.exists() else open(os.devnull, "rb") as f:
            f.seek(seen if log.exists() else 0)
            parsed["guard"] = [json.loads(l) for l in output_lines(f.read().decode("utf-8")) if l.strip()]
        if parsed["tool_calls"] and not parsed["guard"]:  # the hook never ran: the session was not guarded
            raise RuntimeError(f"the guard hook judged none of the turn's {len(parsed['tool_calls'])} tool calls")
    if not resume:
        if "improve" not in init.get("skills", []):
            raise RuntimeError(f"session did not list the improve skill: {init.get('skills')}")
        if Path(init.get("cwd", "")).resolve() != sandbox.resolve():
            raise RuntimeError(f"session ran in {init.get('cwd')}, not the sandbox {sandbox}")
    return Step(message=message, sandbox=sandbox, options=options, wall_s=wall,
                skills=init.get("skills", []), **parsed)


def start(message, sandbox, options=None):
    """Run `message` in a fresh session in `sandbox`; return the turn as a Step."""
    return _run(message, sandbox, options or Options())


def reply(previous, message):
    """Continue the session of the `previous` Step with `message`; return the turn as a Step."""
    return _run(message, previous.sandbox, previous.options, resume=previous.session_id)


def project_name(sandbox):
    """The name Claude Code gives a project's folder under ~/.claude/projects: the project's real path with every
    character other than a letter or digit turned into '-'. Different paths can share a name."""
    return re.sub(r"[^A-Za-z0-9]", "-", str(Path(sandbox).resolve()))


# Every sandbox this process made: {the path new_sandbox returned: its project folder under ~/.claude/projects}.
# The driver deletes nothing under ~/.claude; left_projects() lists what Claude Code made there for the user.
_LIVE = {}
_MADE = []  # (home, project folder name) of every sandbox made, removed or not


def _record(sandbox, home):
    _LIVE[str(sandbox)] = True
    _MADE.append((Path(home) if home else None, project_name(sandbox)))


def remove_sandbox(sandbox):
    """Delete a sandbox this driver made, given by the very path new_sandbox returned (an alias or any other folder
    is refused). Nothing outside the sandbox is touched: Claude Code's folders under ~/.claude/projects stay, and
    left_projects() lists them."""
    key = str(sandbox)
    if key not in _LIVE or Path(sandbox).is_symlink():
        raise ValueError(f"not a sandbox this driver made in this run: {sandbox}")
    del _LIVE[key]
    try:
        shutil.rmtree(session_tmp(sandbox), ignore_errors=True)
    except OSError:
        pass
    shutil.rmtree(Path(sandbox).parent, ignore_errors=True)  # the project, its tmp and its guard folder


def left_projects(home=None):
    """The folders Claude Code made under <home>/.claude/projects for this process's sandboxes and that still
    exist, for the run report: the user deletes them, the driver never does."""
    found = []
    for made_home, name in _MADE:
        if (made_home or Path.home()) != Path(home or Path.home()):
            continue
        path = Path(home or Path.home()) / ".claude" / "projects" / name
        if os.path.lexists(path) and path not in found:
            found.append(path)
    return found
