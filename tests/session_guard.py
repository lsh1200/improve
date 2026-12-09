"""PreToolUse hook the Claude driver installs in every test session: it enforces what permission rules only ask for.

Usage (as a Claude Code hook command): python session_guard.py <config.json>
Claude Code sends the tool call as JSON on stdin. The config, written by the driver outside the sandbox, holds:
  sandbox     the project folder; Write, Edit, MultiEdit and NotebookEdit may touch only paths inside it
  protect     folders no tool may touch (the real ~/.claude/improve-data and ~/.claude/skills)
  shell_only  a list of exact shell commands, the only ones that may run; null or missing: no shell at all
  list_dirs   true: also allow `ls -1A -- "<folder>"` (double, single or no quotes, nothing the shell would expand)
              with exactly one operand: a literal absolute path (so never an option) to an existing directory inside
              the sandbox that is neither inside nor a parent of a protected folder. It lists a skills folder's own
              entries, symlinked folders included, which the file tools do not follow.
  sandboxed_shell  true: any Bash tool call runs (Claude Code's Bash sandbox confines it); skill-injected commands and
              PowerShell still follow shell_only
  tools       the tools the session was given; any other tool is refused (null: no such limit)
  log_command null, or {"script": path, "data": path}: also allowed is `python3 <script> <data>/run-<8>.json` (or
              python), with no other word or shell character, when the script resolves to exactly that file and the
              staging file resolves to a file directly in that data folder (ticket 21's run log)
  read_only   folders inside the sandbox that Write, Edit, MultiEdit and NotebookEdit may not touch (the skill copy,
              so the script the log command runs is the one installed)
  home        the home folder `~` and $HOME mean
  log         a JSONL file: one line per call with the tool, the decision, the reason, the resolved paths, the command

Shell commands a skill injects while it loads reach the same script through the PreSkillShellCommand event (PreToolUse
does not see them) and are judged like any shell call. Any tool with a path argument (file_path, path,
notebook_path) is path-checked, whatever its name.

Known limit: a hard link to a protected file has its own name and no link to follow, so no path check can see it. The
sessions under test have no command that can create one (no shell beyond the listed commands, file tools only).

Paths are resolved exactly as given, with nothing stripped or edited first: `~`, $HOME and ${HOME} expanded, relative to the session's cwd, extra leading
slashes dropped, symlinks followed (realpath), and compared without case on macOS. Glob and Grep are also refused when
their search root is a parent of a protected folder, since the search would walk into it. A denied call exits 2 with
the reason on stderr, which blocks the call whatever the permission mode or allow rules say; an allowed call exits 0
with no output, so the permission rules still apply as a second layer. An event that cannot be read is denied.
"""

import json
import os
import re
import sys
import time

WRITE_TOOLS = {"Write": "file_path", "Edit": "file_path", "MultiEdit": "file_path", "NotebookEdit": "notebook_path"}
SEARCH_TOOLS = ("Glob", "Grep")
SHELL_TOOLS = ("Bash", "PowerShell")
PATH_KEYS = ("file_path", "path", "notebook_path", "filePath")
GLOB_CHARS = re.compile(r"[*?\[{]")
LOG_REASON = "the improve log command"
STAGING = re.compile(r"run-[A-Za-z0-9]{8}\.json")


# `ls -1A --` and one operand: bare with only plain path characters, or quoted with nothing the shell would expand.
# decide() also requires the operand to be an absolute path (it starts with `/`, never `-`) to an existing directory.
LISTING = re.compile(r"""ls -1A -- (?:([A-Za-z0-9_./@+,:=-]+)|'([^'\\]+)'|"([^"$`\\!]+)")""" + r"\Z")
LISTING_ALLOWED = "lists one folder inside the sandbox"  # the reason logged for an allowed listing


def _fold(path):
    return path.casefold() if sys.platform == "darwin" else path


def resolve(path, cwd, home):
    p = str(path)
    for short in ("~", "$HOME", "${HOME}"):  # a home shorthand counts only as the path's leading segment
        if p == short or p.startswith(short + "/"):
            p = home + p[len(short):]
            break
    if not os.path.isabs(p):
        p = os.path.join(cwd, p)
    return os.path.realpath("/" + p.lstrip("/"))


def under(path, folder):
    path, folder = _fold(path), _fold(folder.rstrip("/") or "/")
    return path == folder or path.startswith(folder if folder.endswith("/") else folder + "/")


def glob_root(pattern, base):
    """The folder a glob pattern starts from: its leading components before the first wildcard, joined to base."""
    parts = []
    for part in str(pattern).split("/"):
        if GLOB_CHARS.search(part):
            break
        parts.append(part)
    prefix = "/".join(parts)
    if str(pattern).startswith("/") and not prefix:
        prefix = "/"
    return os.path.join(base, prefix) if prefix else base


def _strings(value):
    """Every string inside a tool's input, however nested."""
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for v in value.values():
            yield from _strings(v)
    elif isinstance(value, (list, tuple)):
        for v in value:
            yield from _strings(v)


def decide(event, cfg):
    """(decision, reason, resolved paths) for one PreToolUse event."""
    tool = event.get("tool_name", "")
    inp = event.get("tool_input") or {}
    skill_shell = event.get("hook_event_name") == "PreSkillShellCommand"
    home = cfg["home"]
    cwd = event.get("cwd") or cfg["sandbox"]
    protect = [os.path.realpath(p) for p in cfg.get("protect", [])]
    sandbox = os.path.realpath(cfg["sandbox"])

    def protected(path):
        return next((p for p in protect if under(path, p)), None)

    if not skill_shell and cfg.get("tools") is not None and tool not in cfg["tools"]:
        return "deny", f"refused: {tool} is not one of this session's tools", []

    # Every string argument of every tool, read as a path: none may lead inside a protected folder.
    for value in _strings(inp):
        path = resolve(value, cwd, home)
        hit = protected(path)
        if hit:
            return "deny", f"refused: an argument leads to {path}, inside {hit}", [path]

    if tool == "Bash" and not skill_shell and cfg.get("sandboxed_shell"):
        # A quality run's shell: Claude Code's Bash sandbox (Seatbelt) confines what it writes and reads.
        return "allow", "a command for Claude Code's Bash sandbox", []

    if tool in SHELL_TOOLS or skill_shell:
        cmd = str(inp.get("command", ""))
        allowed = cfg.get("shell_only") or []
        listing = LISTING.match(cmd) if cfg.get("list_dirs") else None
        if listing:
            operand = next(g for g in listing.groups() if g is not None)
            if not operand.startswith("/"):
                return "deny", f"refused: the folder to list must be a literal absolute path, not {operand!r}", []
            folder = resolve(operand, cwd, home)
            hit = protected(folder) or next((p for p in protect if under(p, folder)), None)
            if hit:
                return "deny", f"refused: listing {folder} reaches {hit}", [folder]
            if not under(folder, sandbox):
                return "deny", f"refused: {folder} is outside the sandbox {sandbox}", [folder]
            if not os.path.isdir(folder):
                return "deny", f"refused: {folder} is not an existing folder", [folder]
            return "allow", LISTING_ALLOWED, [folder]
        if cmd.strip() in allowed:
            return "allow", "an allowed command", []
        paths = log_command(cmd, cfg.get("log_command"), cwd, home)
        if paths:
            return "allow", LOG_REASON, paths
        if not allowed and not cfg.get("log_command"):
            return "deny", "refused: this session has no shell", []
        return "deny", "refused: the only shell commands allowed here are " + " and ".join(
            allowed + (["python3 <the skill's log_run.py> <data folder>/run-<8>.json"] if cfg.get("log_command")
                       else [])), []

    if tool == "Read":
        path = resolve(inp.get("file_path", ""), cwd, home)
        hit = protected(path)
        return ("deny", f"refused: {path} is inside {hit}", [path]) if hit else ("allow", "read", [path])

    if tool in SEARCH_TOOLS:
        root = resolve(inp.get("path") or cwd, cwd, home)
        roots = [root]
        if tool == "Glob" and inp.get("pattern"):
            pat = str(inp["pattern"])
            if pat in ("~", "$HOME", "${HOME}") or pat.startswith(("~/", "$HOME/", "${HOME}/")):
                pat = resolve(glob_root(pat, ""), cwd, home)
            roots.append(resolve(glob_root(pat, root), cwd, home))
        for r in roots:
            hit = protected(r) or next((p for p in protect if under(p, r)), None)
            if hit:
                return "deny", f"refused: searching {r} reaches {hit}", roots
        return "allow", "search", roots

    if tool in WRITE_TOOLS:
        path = resolve(inp.get(WRITE_TOOLS[tool], ""), cwd, home)
        hit = protected(path)
        if hit:
            return "deny", f"refused: {path} is inside {hit}", [path]
        if not under(path, sandbox):
            return "deny", f"refused: {path} is outside the sandbox {sandbox}", [path]
        fixed = next((f for f in cfg.get("read_only") or [] if under(path, os.path.realpath(f))), None)
        if fixed:
            return "deny", f"refused: {path} is inside {fixed}, which this session may not change", [path]
        return "allow", "write inside the sandbox", [path]

    paths = [resolve(inp[k], cwd, home) for k in PATH_KEYS if inp.get(k)]
    for path in paths:
        hit = protected(path) or next((p for p in protect if under(p, path)), None)
        if hit:
            return "deny", f"refused: {path} reaches {hit}", paths
    return "allow", "no path in the real folders" if paths else "no path argument", paths


def log_command(cmd, lc, cwd, home):
    """The resolved [script, staging file] when cmd is exactly the log command `lc` allows, else None: two path words
    after python3 or python, no quoting, variables, globs or chaining, the script resolving to lc["script"] itself
    and the staging file, by realpath, directly in lc["data"]."""
    if not lc or not re.fullmatch(r"[\w./ -]+", cmd.strip()):
        return None
    words = cmd.split()
    if len(words) != 3 or words[0] not in ("python3", "python"):
        return None
    script, staging = resolve(words[1], cwd, home), resolve(words[2], cwd, home)
    if _fold(script) != _fold(os.path.realpath(lc["script"])):
        return None
    if _fold(os.path.dirname(staging)) != _fold(os.path.realpath(lc["data"])) \
            or not STAGING.fullmatch(os.path.basename(staging)):
        return None
    return [script, staging]


def log(cfg, event, decision, reason, paths):
    entry = {"time": time.time(), "tool": event.get("tool_name", ""), "decision": decision, "reason": reason,
             "paths": paths, "tool_use_id": event.get("tool_use_id", ""),
             "event": event.get("hook_event_name", "PreToolUse")}
    if event.get("hook_event_name") == "PreSkillShellCommand":
        entry["skill"] = event.get("command_name", "")
    if (event.get("tool_name") or "") in SHELL_TOOLS:
        entry["command"] = (event.get("tool_input") or {}).get("command", "")
    os.makedirs(os.path.dirname(cfg["log"]), exist_ok=True)
    with open(cfg["log"], "a", encoding="utf-8") as f:
        f.write(json.dumps(entry) + "\n")


def main(argv):
    try:
        with open(argv[1], encoding="utf-8") as f:
            cfg = json.load(f)
        event = json.loads(sys.stdin.read())
        decision, reason, paths = decide(event, cfg)
        log(cfg, event, decision, reason, paths)
    except Exception as e:  # a call the guard cannot judge does not run
        sys.stderr.write(f"refused: the session guard could not check this call ({e!r})\n")
        return 2
    if decision == "deny":
        sys.stderr.write(reason + "\n")
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
