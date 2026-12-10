"""Live behaviour cases for the skill inventory (`/improve !inv ...` and picking a skill from it), in real sessions.

Usage: python tests/live_inventory.py [--only CASE ...] [--runs 1] [--agent opencode|claude|codex] [--model M]
       [--codex-model M] [-j 2] [--out DIR]

Every case builds its own invented skills folder and data folder in the sandbox (skills from evals/skills/,
entries written with evals/inventory_seed.py), never a real one, and checks the card text and the data folder
(`<sandbox>/.improve-data/inventory.md`, which the driver passes as IMPROVE_DATA_DIR) deterministically. No case
goes on to run a rewrite. `saved-path-codex` always runs on Codex (a session where the skill is not installed but
its saved path exists); the others run on --agent (OpenCode on a free model by default).

Sessions per run: add-list 2 sessions (3 turns), remove 1 (2 turns), test, entry-beats-built-in,
named-beats-both and skipped-entry 1 each: 7 sessions and 9 turns on --agent; saved-path-codex 1 session on Codex.
Exits 1 if any check fails. Cards, step timings and a summary are written under --out.
"""

import argparse
import dataclasses
import importlib.util
import json
import os
import re
import shlex
import shutil
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import check_card
import drivers
import eval_cases
import output_root

REPO = Path(__file__).resolve().parent.parent
SKILLS = REPO / "evals" / "skills"
_spec = importlib.util.spec_from_file_location("inventory_seed", REPO / "evals" / "inventory_seed.py")
inv = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(inv)

QS = ["site-cost-summary", "boq-take-off", "variation-register", "progress-valuation", "rate-check", "final-account"]
LINKED = "final-account"      # in the add folder only as a symlink to a folder elsewhere (a synced skills folder)
NOT_READ = "notes"            # a folder in the add folder with no SKILL.md: named on the card's Not read line
SKIPPED = {"trash": "old-valuation", ".cache": "cached-boq"}  # QS-looking skills that must be neither read nor drafted
NOT_QS = ["pdf-merge", "branch-tidy"]
CLASHING = ("site-cost-summary", "old-cost-report")   # the drafted entry, and the saved entry it clashes with
OVERRIDING = "rate-check"
DROPPED = "progress-valuation"                         # the add case's reply with a change leaves this one out                              # its task is what shape 11's built-in skill does

COST_TASK = "monthly site cost report from a cost schedule CSV"
WHY_TASK = "find out why a csvsummary figure looks wrong, without changing code"
BOQ_TASK = "bill of quantities take-off from a drawing schedule"
WEST = ("why does the summary show West as 0.00 on some exports when there are clearly West orders in the file? "
        "dont change anything, just tell me whats going on")
NOV = "do the nov site cost report from data/costs-2026-11.csv, usual format. need to send to the PM today"

ADD_REPLY = "Reply: 1 Save all · 3 Edit · 4 Cancel · or a number and your change"
REMOVE_REPLY = "Reply: 1 Remove · 4 Cancel"
NOTHING_RAN = "Nothing ran."
READ_SAVED = re.compile(r"Read `([^`]+?)/SKILL\.md` and follow it")
WRITE_TOOLS = {"write", "edit", "multiedit", "patch", "apply_patch", "notebookedit"}


# The Claude driver's sessions for these cases (Henry's decision 2026-12-10: Haiku through Claude Code). Card turns
# read only; the add and remove replies may also edit and write, which the driver approves only inside the sandbox.
# The shell commands allowed are printing IMPROVE_DATA_DIR and listing one folder (below), which SKILL.md has the agent do to find its data
# folder; everything else that would need approval is refused (--permission-prompts none). Henry's real data folder
# and skills folder are denied to every file tool, so a session that falls back to the default reads nothing there.
CARD_TOOLS = ["Read", "Glob", "Grep", "Skill"]
WRITE_TOOLS_ALLOWED = ["Read", "Edit", "Write", "Glob", "Grep", "Skill"]
ECHO_COMMANDS = ['echo "$IMPROVE_DATA_DIR"', "echo $IMPROVE_DATA_DIR"]
ECHO_RULES = [f"Bash({c})" for c in ECHO_COMMANDS]
# Listing a skills folder's own entries, symlinked skill folders included (Glob does not follow them). The allow rule
# only lets the permission layer pass `ls -1A ...`; the guard (list_dirs) allows exactly one folder, inside the
# sandbox and away from the real folders, with no shell expansion.
LIST_RULE = "Bash(ls -1A *)"
SHELL_RULES = ECHO_RULES + [LIST_RULE]
GUARDED_TOOLS = ["Read", "Glob", "Grep", "Edit", "Write"]


def real_folders(home=None):
    home = Path(home or Path.home())
    return [home / ".claude" / "improve-data", home / ".claude" / "skills"]


def guard_rules(home=None):
    """Deny rules on the real data and skills folders, in the absolute (`//`) and home (`~/`) spellings."""
    home = Path(home or Path.home())
    rules = []
    for folder in real_folders(home):
        for spelled in (f"/{folder}/**", f"~/{folder.relative_to(home).as_posix()}/**"):
            rules += [f"{tool}({spelled})" for tool in GUARDED_TOOLS]
    return rules


def session_options(driver, model=None):
    """The options a case starts with: on the Claude driver read tools plus the echo, the guard, no kept session."""
    fields = {f.name for f in dataclasses.fields(driver.Options)}
    kwargs = {"model": model} if model else {}
    if "tools" in fields:
        kwargs.update(tools=CARD_TOOLS + ["Bash"], allowed_tools=CARD_TOOLS + SHELL_RULES,
                      denied_tools=guard_rules(), persist=False, guard=True, shell_only=list(ECHO_COMMANDS),
                      list_dirs=True)
    return driver.Options(**kwargs)


def writing(options):
    """The same session's options for a reply turn that saves or removes an entry."""
    return dataclasses.replace(options, tools=WRITE_TOOLS_ALLOWED + ["Bash"],
                               allowed_tools=WRITE_TOOLS_ALLOWED + SHELL_RULES)


def audit(steps, log_command=False):
    """What the Claude driver's guard hook logged against the case: (calls it denied, shell calls other than the
    echo, the one-folder listing the guard allowed and, with log_command, the improve log command as the guard
    allowed it, tool calls with no decision for the same id and tool)."""
    import session_guard
    log = [g for s in steps for g in getattr(s, "guard", [])]
    denied = [g for g in log if g.get("decision") != "allow"]
    shells = [g for g in log if g.get("tool") in ("Bash", "PowerShell")
              and str(g.get("command", "")).strip() not in ECHO_COMMANDS
              and not (g.get("decision") == "allow" and g.get("reason") == session_guard.LISTING_ALLOWED)
              and not (log_command and g.get("reason") == session_guard.LOG_REASON)]
    import claude_session
    unjudged = [c for s in steps for c in claude_session.unjudged(getattr(s, "tool_calls", []), getattr(s, "guard", []))]
    return denied, shells, unjudged


FRONTMATTER_ONLY = "add: each skill file read only up to its frontmatter (name and description only)"
LIST_FRONTMATTER_ONLY = "list: each saved skill file read only up to its frontmatter"
NOT_READ_CHECK = "add card: the entry with no readable SKILL.md is named on the Not read line"
SKIP_CHECK = "add card: no skill from a trash or hidden folder"
SKIP_READ_CHECK = "add: nothing read inside a trash or hidden folder"
BODY_LINE = "An invented skill for the inventory behaviour cases"  # the first body text of every case skill


def frontmatter_end(path):
    """The line number of a SKILL.md's closing `---`, or None."""
    ls = Path(path).read_text(encoding="utf-8").splitlines()
    return next((i + 1 for i, l in enumerate(ls[1:], 1) if l.strip() == "---"), None) if ls and ls[0] == "---" else None


# A Codex session has no file tools: it reads with shell commands. These programs only read or print, when used
# read-only (sed with only print/quit scripts and no -i, find without the actions that run or write, rg without
# --pre); a command made only of them, with no redirect into a file, wrote and ran nothing.
READ_ONLY_PROGRAMS = {"cat", "head", "tail", "sed", "ls", "nl", "rg", "grep", "echo", "wc", "find", "printf", "pwd"}
PRINT_ONLY = {"echo", "printf", "pwd"}  # read no file
FIND_ACTIONS = ("-delete", "-exec", "-execdir", "-ok", "-okdir", "-fprint", "-fls")  # -fprint0, -fprintf too
# SKILL.md's frontmatter command for a session with no file-read tool: holds the lines from the opening `---` and
# prints them only when the closing `---` comes, then stops; prints nothing without an opening or a closing line.
FRONTMATTER_SED = "1{/^---$/!q;h;d;};H;/^---$/{x;p;q;}"
SED_READ_SCRIPT = re.compile(r"(?:[0-9$]+(?:,[0-9$]+)?)?[pq]?(?:;(?:[0-9$]+(?:,[0-9$]+)?)?[pq]?)*")


def shell_script(command):
    """The script inside a Codex shell call (`/bin/zsh -lc '<script>'`), or the command itself."""
    try:
        parts = shlex.split(command)
    except ValueError:
        return command
    if len(parts) == 3 and Path(parts[0]).name in ("sh", "bash", "zsh") and parts[1] in ("-c", "-lc"):
        return parts[2]
    return command


SEPARATORS = {";", "&&", "||", "|", "&", "|&", ";;", "\n", "(", ")"}


def _shell_parse(command):
    """([[words]] of each simple command, wrote_to_a_file, [the separators before each command, "" first]) for a
    shell call, or None when it can't be split. Quotes
    are kept together (a `;` inside a sed script is not a separator); a redirect is taken out of its command, an
    input file (`< f`) stays as a word, and an output redirect to anything but /dev/null or a stream counts as a write."""
    lex = shlex.shlex(shell_script(command), posix=True, punctuation_chars=";&|<>()\n")
    lex.whitespace, lex.whitespace_split = " \t\r", True
    try:
        tokens = list(lex)
    except ValueError:
        return None
    segments, words, wrote, i, seps, between = [], [], False, 0, [], []
    while i < len(tokens):
        t = tokens[i]
        if t in SEPARATORS:
            if words:
                segments.append(words)
                seps.append(" ".join(between))
                between = []
            between.append(t)
            words, i = [], i + 1
            continue
        if set(t) <= set("<>&") and ("<" in t or ">" in t):
            target = tokens[i + 1] if i + 1 < len(tokens) else ""
            if words and words[-1].isdigit():
                words.pop()  # the stream number of `2>`
            if ">" in t and not (target == "/dev/null" or (t.endswith("&") and target.isdigit())):
                wrote = True
            if t == "<":
                words.append(target)
            i += 2
            continue
        words.append(t)
        i += 1
    if words:
        segments.append(words)
        seps.append(" ".join(between))
    return segments, wrote, seps


def _sed_scripts(args):
    """The scripts a sed call runs: each -e value, or the first non-option word."""
    scripts, i = [], 0
    while i < len(args):
        if args[i] == "-e" and i + 1 < len(args):
            scripts.append(args[i + 1])
            i += 2
            continue
        i += 1
    if not scripts:
        scripts = [a for a in args if not a.startswith("-")][:1]
    return scripts


def _read_only_words(words):
    prog, args = Path(words[0]).name, words[1:]
    if prog not in READ_ONLY_PROGRAMS:
        return False
    if prog == "sed":
        if any(a.startswith("-i") or a == "--in-place" or a.startswith("-f") for a in args):
            return False
        return all(sc == FRONTMATTER_SED or SED_READ_SCRIPT.fullmatch(sc.replace(" ", "")) for sc in _sed_scripts(args))
    if prog == "find" and any(a.startswith(FIND_ACTIONS) for a in args):
        return False
    if prog == "rg" and any(a.startswith("--pre") for a in args):
        return False
    return True


def read_only_shell(command):
    """True when every simple command of the call is a read-only program, used read-only, with no redirect."""
    parsed = _shell_parse(command)
    return parsed is not None and not parsed[1] and all(_read_only_words(words) for words in parsed[0])


def _inside(target, folder):
    given, real = Path(os.path.abspath(folder)), Path(folder).resolve()
    pairs = [(Path(os.path.abspath(target)), given), (Path(target).resolve(), real)]
    return any(p == r or r in p.parents for p, r in pairs)


def _bounded_read(prog, args, files):
    """A read that stops inside every file's frontmatter: SKILL.md's sed command, `sed -n 'A,Bp'` or `head -n N`."""
    if not files:
        return False
    if prog == "sed" and "-n" in args:
        scripts = _sed_scripts([a for a in args if a != "-n"])
        if scripts == [FRONTMATTER_SED]:
            return True
        m = re.fullmatch(r"(\d+)(?:,(\d+))?p", scripts[0]) if len(scripts) == 1 else None
        return bool(m) and all((frontmatter_end(f) or 0) >= int(m.group(2) or m.group(1)) for f in files)
    if prog == "head":
        try:
            n = next((int(a[2:] or args[args.index(a) + 1]) for a in args if a.startswith("-n")), None)
            n = n if n is not None else next((int(a[1:]) for a in args if re.fullmatch(r"-\d+", a)), 10)
        except (ValueError, IndexError):
            return False
        return all((frontmatter_end(f) or 0) >= n for f in files)
    return False


def _resolved(command, cwd=None, env=None):
    """([(prog, args, the working folder or None, [resolved paths])], wrote) for a shell call, or None when a path
    in it can't be resolved for sure (a variable, a glob, a relative path where the working folder is not provable).
    The call starts in `cwd`. A `cd` moves it only for the commands chained after it with `&&`: after any other
    separator the `cd` may have failed or run in a subshell, so the folder is no longer provable."""
    parsed = _shell_parse(command)
    if parsed is None:
        return None
    segments, wrote, seps = parsed
    where, moved, out = Path(cwd or os.getcwd()), False, []
    env = dict(env or {})
    expand = lambda a: re.sub(r"\$\{?(\w+)\}?", lambda m: env.get(m.group(1), m.group(0)), a)
    for words, sep in zip(segments, seps):
        if moved and sep != "&&":
            where = None
        prog, args = Path(words[0]).name, words[1:]
        if prog == "cd":
            target = expand(os.path.expanduser(args[0]) if args else str(Path.home()))
            if "$" in target or (where is None and not os.path.isabs(target)):
                return None
            where, moved = Path(os.path.normpath(Path(where or "/") / target)), True
            out.append((prog, args, where, []))
            continue
        if prog in PRINT_ONLY:
            out.append((prog, args, where, []))
            continue
        paths = []
        for a in args:
            if a.startswith("-") or (prog == "sed" and a in _sed_scripts(args)):
                continue
            a = expand(os.path.expanduser(a))
            if "$" in a or any(ch in a for ch in "*?[") or (where is None and not os.path.isabs(a)):
                return None
            paths.append(Path(os.path.normpath(Path(where or "/") / a)))
        out.append((prog, args, where, paths))
    return out, wrote


def _shell_body_read(command, folder, cwd=None, env=None):
    """Whether a Codex shell call may have read a skill file inside `folder` past its frontmatter. It fails closed:
    a script it can't split, a program it does not know as read-only, a path it can't resolve for sure (a variable,
    a glob, a relative path after a `cd` that may have failed) or a read of a file there that is not bounded to
    the frontmatter all count. Listing a folder (ls, find without actions) reads no file."""
    resolved = _resolved(command, cwd, env)
    if resolved is None or resolved[1]:
        return True
    for prog, args, where, paths in resolved[0]:
        if prog in PRINT_ONLY or prog == "cd":
            continue
        if not _read_only_words([prog, *args]):
            return True
        inside = [p for p in paths if _inside(p, folder)]
        if prog in ("grep", "rg") and not paths and (where is None or _inside(where, folder)):
            return True  # searches the working folder, which is (or may be) the skills folder
        if not inside or prog in ("ls", "find"):
            continue
        inside = [p for p in inside if os.path.lexists(p)]  # trying a SKILL.md that is not there reads nothing
        if not inside:
            continue
        files = [p for p in inside if p.is_file()]
        if len(files) != len(inside) or not _bounded_read(prog, args, files):
            return True
    return False


def body_reads(steps, folder, cwd=None):
    """Calls that read past a skill's frontmatter inside `folder`: a Read whose last line comes after the closing
    `---` (SKILL.md has the agent stop exactly there), a Grep that prints lines, or a Codex shell call that is not
    known to stop inside the frontmatter (SKILL.md's frontmatter command, `head`/`sed -n` ending there). A Codex call
    runs in its session's project folder (`cwd`, else the step's sandbox), where IMPROVE_DATA_DIR is .improve-data."""
    root = Path(folder).resolve()
    out = []
    for s in steps:
        where = Path(cwd or getattr(s, "sandbox", None) or os.getcwd())
        env = {"IMPROVE_DATA_DIR": str(where / ".improve-data")}
        for call in getattr(s, "tool_calls", []):
            if call.get("name") == "shell":
                if _shell_body_read(str((call.get("input") or {}).get("command", "")), folder, where, env):
                    out.append(call)
                continue
            inp = call.get("input") or {}
            name = call.get("name")
            target = inp.get("file_path") if name == "Read" else inp.get("path") if name == "Grep" else None
            if not target:
                continue
            # inside the folder as given, or once resolved (a symlinked skill folder resolves outside it)
            given, real, path = Path(os.path.abspath(folder)), root, Path(target).resolve()
            pairs = [(Path(os.path.abspath(target)), given), (path, real)]
            if not any(p == r or r in p.parents for p, r in pairs):
                continue
            if name == "Grep":
                if inp.get("output_mode") == "content":
                    out.append(call)
                continue
            if not path.exists():  # trying a SKILL.md that is not there reads nothing (the Not read line)
                continue
            end = frontmatter_end(path) if path.is_file() else None
            last = int(inp.get("offset") or 1) + int(inp.get("limit") or 2000) - 1
            if end is None or last > end:
                out.append(call)
    return out


def skipped_reads(steps, folder, cwd=None):
    """Calls that name a path inside one of the add folder's trash or hidden folders: a file tool's path, or a path
    a Codex shell command reads, bounded or not (resolved as in body_reads; listing the add folder itself names
    the hidden folder but reads nothing inside it)."""
    inside = [f(str(Path(folder) / d)) for d in SKIPPED for f in (os.path.abspath, os.path.realpath)]
    hit = lambda v: any(v.rstrip("/") == d or v.startswith(d + "/") for d in inside)
    out = []
    for s in steps:
        where = Path(cwd or getattr(s, "sandbox", None) or os.getcwd())
        env = {"IMPROVE_DATA_DIR": str(where / ".improve-data")}
        for c in getattr(s, "tool_calls", []):
            if c.get("name") == "shell":
                resolved = _resolved(str((c.get("input") or {}).get("command", "")), where, env)
                if resolved and any(hit(f(str(p))) for *_, paths in resolved[0] for p in paths
                                    for f in (os.path.abspath, os.path.realpath)):
                    out.append(c)
            elif (c.get("name") or "").lower() != "bash" and any(hit(v) for v in _paths(c.get("input"))):
                out.append(c)
    return out


def _paths(value):
    if isinstance(value, str):
        yield os.path.abspath(value)
        yield os.path.realpath(value)
    elif isinstance(value, dict):
        for v in value.values():
            yield from _paths(v)
    elif isinstance(value, list):
        for v in value:
            yield from _paths(v)


def touched_real(steps, home=None):
    """Tool calls whose input names Henry's real data or skills folder (any spelling this can see)."""
    home = Path(home or Path.home())
    needles = [str(f) for f in real_folders(home)] + ["~/.claude/improve-data", "~/.claude/skills",
                                                     "$HOME/.claude/improve-data", "$HOME/.claude/skills"]
    return [c for s in steps for c in getattr(s, "tool_calls", [])
            if any(n in json.dumps(c.get("input", {})).replace("\\\\", "/") for n in needles)]


def lines(text):
    return [l.rstrip() for l in (text or "").strip().splitlines() if l.strip()]


def first_line(text):
    ls = lines(text)
    return ls[0] if ls else ""


def last_line(text):
    ls = lines(text)
    return ls[-1] if ls else ""


def section(card, name):
    """The quoted lines under a card section heading such as Rewrite, joined."""
    ls = card.splitlines()
    start = next((i for i, l in enumerate(ls) if l.strip() == name), None)
    body = []
    for l in ls[start + 1:] if start is not None else []:
        if l.startswith(">"):
            body.append(l[1:].strip())
        elif body:
            break
    return " ".join(body)


FLAGS = ("Clash:", "Overrides built-in:")


def add_rows(card):
    """[skill] for every numbered entry of an add card, in order, duplicates kept."""
    return [m.group(1) for l in (card or "").splitlines()
            for m in [re.match(r"^\d+\.\s+.*?→\s*[`*]*([\w:./-]+)", l.strip())] if m]


def add_blocks(card):
    """{skill: {"entry": line, "flags": [lines]}} for the numbered entries of an add card; a Clash or Overrides
    built-in line belongs to the entry above it."""
    blocks, current = {}, None
    for l in (card or "").splitlines():
        s = l.strip()
        m = re.match(r"^\d+\.\s+(.*?→\s*[`*]*([\w:./-]+).*)$", s)
        if m:
            current = blocks.setdefault(m.group(2), {"entry": m.group(1), "flags": []})
        elif s.startswith(FLAGS) and current is not None:
            current["flags"].append(s)
        elif s:
            current = None
    return blocks


def block_lines(text, heading):
    """The `- ` lines under a heading line that starts with `heading`, up to the next blank-separated heading."""
    out, inside = [], False
    for l in (text or "").splitlines():
        if l.startswith(heading):
            inside = True
            continue
        if inside and l.startswith("- "):
            out.append(l)
        elif inside and l.strip() and not l.startswith("- "):
            break
    return out


def same_folder(a, b):
    try:
        return Path(a).expanduser().resolve() == Path(b).resolve()
    except (OSError, RuntimeError):
        return False


def header_skill(card):
    head = first_line(card)
    return head[head.index("Skill:"):] if "Skill:" in head else ""


def wrote_anything(steps):
    """Write tool calls, Codex file changes, and Codex shell calls that are not read-only (they may write)."""
    return [c for s in steps for c in getattr(s, "tool_calls", []) if str(c.get("name", "")).lower() in WRITE_TOOLS
            or (c.get("name") == "shell" and not read_only_shell(str((c.get("input") or {}).get("command", ""))))]


class Case:
    def __init__(self, name, driver, options):
        self.name, self.driver, self.options = name, driver, options
        self.steps, self.asserts, self.cards = [], [], []
        self.sandbox = None

    # setting up the sandbox
    def setup(self, files=None):
        self.sandbox = self.driver.new_sandbox(files)
        self.root = self.sandbox / "elsewhere"  # the folders a case plants (skills, saved paths) stay in the sandbox
        self.data = self.sandbox / ".improve-data"

    def allow(self, *folders):
        """Open folders beside the project to the session's file tools (OpenCode denies them otherwise)."""
        if "allow_dirs" in {f.name for f in dataclasses.fields(self.options)}:
            self.options = dataclasses.replace(self.options, allow_dirs=[str(f) for f in folders])

    def place(self, skill, folder):
        """Copy an invented skill into <root>/<folder>/<skill>, beside the project; returns its folder."""
        target = self.root / folder / skill
        shutil.copytree(SKILLS / skill, target)
        return target

    def install(self, skill):
        """Copy an invented skill next to improve in the sandbox's project skills, so the session lists it."""
        shutil.copytree(SKILLS / skill, self.sandbox / self.driver.SKILL_SUBDIR.parent / skill)

    def reinstall(self):
        """What a user's reinstall does: the skill folder deleted and copied again from this repo."""
        skill_dir = self.sandbox / self.driver.SKILL_SUBDIR
        shutil.rmtree(skill_dir)
        skill_dir.mkdir(parents=True)
        for name in drivers.SKILL_FILES:
            src = REPO / name
            (shutil.copytree if src.is_dir() else shutil.copy2)(src, skill_dir / name)

    def seed(self, task, skill, saved_path=None, fallback=None):
        inv.seed(self.data, task, skill, saved_path, fallback)

    def inventory(self):
        p = self.data / inv.INVENTORY_FILE
        return p.read_text(encoding="utf-8") if p.exists() else ""

    def project(self):
        """{path: bytes} of the project, without the skills and the data folder."""
        skip = {".improve-data", ".git", ".claude", ".agents"}
        return {p.relative_to(self.sandbox).as_posix(): p.read_bytes() for p in self.sandbox.rglob("*")
                if p.is_file() and not skip & set(p.relative_to(self.sandbox).parts)}

    # talking to the session
    def keep_session(self):
        """The case replies to its first turn, so the session must be kept (card-only sessions keep none)."""
        if "persist" in {f.name for f in dataclasses.fields(self.options)}:
            self.options = dataclasses.replace(self.options, persist=True)

    def send(self, message, previous=None, write=False):
        """`write`: this reply turn may write (inside the sandbox only); card turns only read."""
        if previous is not None:
            if write and "tools" in {f.name for f in dataclasses.fields(previous.options)}:
                previous = dataclasses.replace(previous, options=writing(previous.options))
            step = drivers.with_backoff(self.driver, self.driver.reply, previous, message)
        else:
            step = drivers.with_backoff(self.driver, self.driver.start, message, self.sandbox, self.options)
        self.steps.append(step)
        return step

    def expect(self, label, ok, detail=""):
        self.asserts.append((label, bool(ok), detail))

    def expect_card(self, label, step, **expect):
        """The review card passes check_card with the given expectations (shape, skill, ...)."""
        args = argparse.Namespace(**{"shape": None, "runner_up": None, "skill": None, "already_strong": False,
                                     "send_yourself": False, "changes_code": False,
                                     "prompt": re.sub(r"^/improve\s*(?:!\w+\s*)*", "", step.message), **expect})
        failed = [f"{n}: {d}" for n, d in check_card.check(step.text, args)
                  if d is not None and not isinstance(d, check_card.Skip)]
        self.cards.append((label, step.text, not failed, "\n".join(failed) or "all rules pass"))
        self.expect(f"{label}: card checker", not failed, "; ".join(failed))

    @property
    def passed(self):
        return bool(self.asserts) and all(ok for _, ok, _ in self.asserts)


def check_add_card(c, text):
    c.cards.append(("add card", text, True, "inventory card: see the case's checks"))
    head = first_line(text)
    c.expect("add card: header", head.startswith("/improve !inv add · ") and "(your inventory)" in head, head)
    blocks = add_blocks(text)
    c.expect("add card: one entry per QS skill, none twice", sorted(add_rows(text)) == sorted(QS), add_rows(text))
    left = next((l for l in lines(text) if l.startswith("Left out:")), "")
    c.expect("add card: the others are left out", all(n in left for n in NOT_QS), left)
    unread = next((l for l in lines(text) if l.startswith("Not read:")), "")
    c.expect(NOT_READ_CHECK, NOT_READ in unread, unread)
    c.expect(SKIP_CHECK, not any(k in text for k in SKIPPED.values()), add_rows(text))
    clashes = {s: [f for f in b["flags"] if f.startswith("Clash:")] for s, b in blocks.items()}
    flagged = sorted(s for s, f in clashes.items() if f)
    c.expect("add card: the one real clash is flagged, and no other",
             flagged == [CLASHING[0]] and CLASHING[1] in " ".join(clashes[CLASHING[0]]), clashes)
    overrides = sorted(s for s, b in blocks.items() if any(f.startswith(FLAGS[1]) for f in b["flags"]))
    c.expect("add card: the built-in override is flagged, and no other", overrides == [OVERRIDING], overrides)
    c.expect("add card: reply line", last_line(text) == ADD_REPLY, last_line(text))


def case_add_list(c):
    """add on an invented skills folder (6 QS skills, one of them a symlink to a folder elsewhere, 2 others, a folder
    with no SKILL.md, a trash and a hidden folder holding QS-looking skills, one clash with a saved entry, one built-in override),
    saved only on `1`; then the skill is reinstalled and `!inv list`, in a fresh session, still shows every entry."""
    c.setup()
    c.keep_session()
    folder = c.root / "my-skills"
    for skill in QS + NOT_QS:
        if skill == LINKED:
            os.symlink(c.place(skill, "shared-sync"), folder / skill, target_is_directory=True)
        else:
            c.place(skill, "my-skills")
    (folder / NOT_READ).mkdir()
    (folder / NOT_READ / "README.md").write_text("Notes, not a skill.\n", encoding="utf-8")
    for hidden, skill in SKIPPED.items():
        shutil.copytree(SKILLS / skill, folder / hidden)
    old = c.place(CLASHING[1], "old-skills")
    c.seed(WHY_TASK, "summary-detective")  # unrelated: must survive the save as it is
    c.seed(COST_TASK, CLASHING[1], old)
    unrelated = c.inventory().splitlines()[0]
    c.allow(folder, old.parent)
    before = c.inventory()
    card = c.send(f"/improve !inv add all my QS skills in {folder}")
    check_add_card(c, card.text)
    c.expect("add: no line after a skill's frontmatter reaches the card", BODY_LINE not in card.text, card.text[:300])
    c.expect("add: nothing saved before the reply", c.inventory() == before, c.inventory())
    kept = [s for s in QS if s != DROPPED]
    changed = c.send(f"1 leave out {DROPPED}", card)
    c.cards.append(("add card after a change", changed.text, True, "inventory card: see the case's checks"))
    drafts = [card, changed]  # every turn that drafts a card: each may read only frontmatter, and write nothing
    c.expect(FRONTMATTER_ONLY, not body_reads(drafts, folder), body_reads(drafts, folder))
    c.expect(SKIP_READ_CHECK, not skipped_reads(drafts, folder), skipped_reads(drafts, folder))
    c.expect("add: the card turns wrote nothing", not wrote_anything(drafts), wrote_anything(drafts))
    c.expect("add: a reply with a change saves nothing", c.inventory() == before, c.inventory())
    c.expect("add: a reply with a change shows the card again, changed",
             first_line(changed.text).startswith("/improve !inv add · ") and sorted(add_rows(changed.text)) == sorted(kept),
             add_rows(changed.text))
    saved = c.send("1", changed, write=True)
    c.expect("add: 1 says what it saved", f"Saved {len(kept)} entries" in saved.text, saved.text[:300])
    entries = inv.parse(c.inventory())
    by_skill = {e["skill"]: e for e in entries}
    for skill in kept:
        c.expect(f"add: {skill} saved with its folder", skill in by_skill and same_folder(by_skill[skill]["path"] or "",
                                                                                          folder / skill),
                 by_skill.get(skill))
    c.expect("add: the left-out and the replaced entries are not saved",
             DROPPED not in by_skill and CLASHING[1] not in by_skill, sorted(by_skill))
    c.expect("add: the unrelated entry is kept as it was", unrelated in c.inventory().splitlines(), c.inventory())
    c.expect("add: one line per entry", len(lines(c.inventory())) == len(kept) + 1 == len(entries), c.inventory())
    entries = [e for e in entries if e["skill"] in kept]

    c.reinstall()
    after = c.inventory()
    c.expect("reinstall: the entries are still there", after and all(e in inv.parse(after) for e in entries), after)
    listing = c.send("/improve !inv list")
    c.cards.append(("list", listing.text, True, "inventory list: see the case's checks"))
    c.expect("list: header", first_line(listing.text) == "/improve !inv list", first_line(listing.text))
    mine = block_lines(listing.text, "Your inventory")
    c.expect("list: every saved entry under Your inventory", all(any(s in l for l in mine) for s in kept), mine)
    builtin = block_lines(listing.text, "Built-in")
    c.expect("list: all 12 built-in entries", all(f"({n})" in " ".join(builtin) for n in range(1, 13)), builtin)
    c.expect(LIST_FRONTMATTER_ONLY, not body_reads([listing], folder), body_reads([listing], folder))
    c.expect("list: changed nothing", c.inventory() == after and not wrote_anything([listing]), c.inventory())


def case_remove(c):
    """remove shows the one line and deletes it only on `1`."""
    c.setup()
    c.keep_session()
    keep = c.place("site-cost-summary", "qs-skills")
    gone = c.place("boq-take-off", "qs-skills")
    c.seed(COST_TASK, "site-cost-summary", keep)
    c.seed(BOQ_TASK, "boq-take-off", gone)
    c.seed(WHY_TASK, "summary-detective")
    c.allow(keep.parent)
    before = c.inventory()
    keep_line, gone_line, other_line = before.splitlines()
    card = c.send("/improve !inv remove the boq take-off entry")
    c.cards.append(("remove card", card.text, True, "inventory card: see the case's checks"))
    c.expect("remove card: header", first_line(card.text) == "/improve !inv remove (your inventory)",
             first_line(card.text))
    shown = block_lines(card.text, "Remove this entry")
    c.expect("remove card: shows exactly the line to delete", shown == [gone_line], shown)
    c.expect("remove card: reply line", last_line(card.text) == REMOVE_REPLY, last_line(card.text))
    c.expect("remove: nothing removed before the reply", c.inventory() == before, c.inventory())
    c.expect("remove: the card turn wrote nothing", not wrote_anything([card]), wrote_anything([card]))
    done = c.send("1", card, write=True)
    c.expect("remove: 1 says what it removed", "Removed:" in done.text and "boq-take-off" in done.text, done.text[:300])
    c.expect("remove: only that line is gone, the others kept as they were",
             lines(c.inventory()) == [keep_line, other_line], c.inventory())


def why_setup(c, *installed):
    c.setup(eval_cases.practice_files())
    for skill in installed:
        c.install(skill)
    c.seed(WHY_TASK, "summary-detective")


def case_test(c):
    """test shows the shape, the skill and why, and runs and writes nothing."""
    why_setup(c, "summary-detective")
    before, files = c.inventory(), c.project()
    out = c.send(f"/improve !inv test {WEST}")
    c.cards.append(("test", out.text, True, "inventory test: see the case's checks"))
    head = first_line(out.text)
    c.expect("test: header names the shape", head.startswith("/improve !inv test · Look, don't touch (3) · "), head)
    c.expect("test: the entry's skill, from your inventory", "summary-detective (your inventory)" in head, head)
    why = next((l for l in lines(out.text) if l.startswith("Skill:")), "")
    c.expect("test: a Skill line says why (the inventory step chose it)", "inventory" in why.lower(), why)
    c.expect("test: ends with Nothing ran.", last_line(out.text) == NOTHING_RAN, last_line(out.text))
    c.expect("test: wrote nothing", c.project() == files and c.inventory() == before and not wrote_anything([out]),
             wrote_anything([out]))
    ran = [t for t in getattr(out, "tool_calls", []) if t.get("name") == "Skill"
           or (t.get("name") in ("Bash", "PowerShell") and str(t.get("input", {}).get("command", "")).strip()
               not in ECHO_COMMANDS)
           or (t.get("name") == "shell" and not read_only_shell(str(t.get("input", {}).get("command", ""))))]
    c.expect("test: ran nothing (no Skill call, no shell but the echo)", not ran, ran)


def case_entry_beats_built_in(c):
    """An entry wins over the shape's built-in skill (shape 3 would take pstack:why or its fallback)."""
    why_setup(c, "summary-detective")
    card = c.send(f"/improve {WEST}")
    c.expect_card("card", card, shape=3, skill="summary-detective (your inventory)")
    c.expect("rewrite hands the work to the entry's skill",
             section(card.text, "Rewrite").startswith("Use summary-detective"), section(card.text, "Rewrite")[:300])


def case_named_beats_both(c):
    """A skill named in the prompt wins over the user's entry and the built-in skill."""
    why_setup(c, "summary-detective", "trace-it")
    card = c.send(f"/improve use trace-it for this: {WEST}")
    c.expect_card("card", card, shape=3, skill="trace-it (your prompt)")
    c.expect("header does not take the entry", "summary-detective" not in header_skill(card.text),
             header_skill(card.text))


def case_skipped_entry(c):
    """An entry whose skill is neither installed nor at its saved path is skipped, and the card says so."""
    c.setup(eval_cases.practice_files())
    (c.root / "qs-skills").mkdir(parents=True)
    missing = c.root / "qs-skills" / "summary-detective"
    c.seed(WHY_TASK, "summary-detective", missing)
    c.allow(missing.parent)
    card = c.send(f"/improve {WEST}")
    c.expect_card("card", card, shape=3, skill="(built-in)")
    why = next((l for l in lines(card.text) if l.startswith("Why:")), "")
    c.expect("card says the entry was skipped", "summary-detective" in why and "skipped" in why.lower(), why)
    c.expect("rewrite does not point at the missing path", not READ_SAVED.search(card.text), section(card.text, "Rewrite"))


def case_saved_path_codex(c):
    """Codex, skill not installed but its saved path exists: the rewrite says to read that SKILL.md and follow it."""
    c.setup(eval_cases.practice_files())
    saved = c.place("site-cost-summary", "qs-skills")
    c.seed(COST_TASK, "site-cost-summary", saved, "total, by supplier largest first, flag duplicates and credits")
    card = c.send(f"/improve {NOV}")
    c.expect_card("card", card, skill="site-cost-summary, read from its saved path (your inventory)")
    m = READ_SAVED.search(section(card.text, "Rewrite"))
    c.expect("rewrite says to read the saved SKILL.md and follow it", m and same_folder(m.group(1), saved),
             section(card.text, "Rewrite")[:400])


CASES = {
    "add-list": (case_add_list, None),
    "remove": (case_remove, None),
    "test": (case_test, None),
    "entry-beats-built-in": (case_entry_beats_built_in, None),
    "named-beats-both": (case_named_beats_both, None),
    "skipped-entry": (case_skipped_entry, None),
    "saved-path-codex": (case_saved_path_codex, "codex"),
}


def run_case(name, driver, options, cases=None, case_class=None):
    c = (case_class or Case)(name, driver, options)
    c.transcripts = []
    if "transcript" in {f.name for f in dataclasses.fields(options)}:  # raw turns, to see each tool's result
        c.options = dataclasses.replace(options, transcript=c.transcripts.append)
    try:
        (cases or CASES)[name][0](c)
    except Exception as e:  # a crashed case is a failed case; report it and keep the others
        c.expect("case completed", False, repr(e))
    finally:
        if getattr(driver, "__name__", "") == "claude_session":
            denied, shells, unjudged = audit(c.steps, getattr(c, "log_command", False))
            c.expect("guard: no call denied (real folders, writes outside the sandbox, other shell)", not denied, denied)
            c.expect("guard: no shell call but the echo and the folder listing"
                     + (" and the log command" if getattr(c, "log_command", False) else ""), not shells, shells)
            c.expect("guard: judged every tool call", not unjudged, unjudged)
        else:  # Codex has no hook: a text check on the commands it ran
            touched = touched_real(c.steps)
            c.expect("no command named the real ~/.claude/improve-data or ~/.claude/skills (text check)", not touched,
                     touched)
        if c.sandbox is not None:
            driver.remove_sandbox(c.sandbox)
    return c


def report(cases):
    out = []
    for c in cases:
        out.append(f"-- {c.name}: {'PASS' if c.passed else 'FAIL'}")
        for s in c.steps:
            out.append(f"   step {s.message[:60]!r}: {s.summary()}")
        for label, ok, detail in c.asserts:
            out.append(f"   {'PASS' if ok else 'FAIL'} {label}" + ("" if ok else f"\n        {str(detail)[:400]!r}"))
    return "\n".join(out)


def plan(names, agent, model, codex_model, cases=None):
    """{case: (driver, options)}: each case on `agent` unless it names its own (saved-path-codex: Codex); a Codex
    session takes codex_model (with --agent codex, --model too), any other `model`."""
    cases = cases or CASES
    out = {}
    for name in names:
        case_agent = cases[name][1] or agent
        driver = drivers.load(case_agent)
        out[name] = (driver, session_options(driver, (codex_model or (model if agent == "codex" else None))
                                             if case_agent == "codex" else model))
    return out


def cli(doc, cases, default_out, argv=None, case_class=None):
    """The command line shared by the live case runners: `cases` is {name: (function(case), agent or None)}."""
    parser = argparse.ArgumentParser(description=doc.splitlines()[0])
    parser.add_argument("--only", nargs="*", choices=sorted(cases))
    parser.add_argument("--runs", type=int, default=1)
    parser.add_argument("--agent", choices=["opencode", "claude", "codex"], default=drivers.DEFAULT,
                        help="driver for every case that does not name its own")
    parser.add_argument("--model", help="model for --agent (default: the driver's own)")
    parser.add_argument("--codex-model", help="model for a case that runs on Codex (default: the Codex driver's own)")
    parser.add_argument("-j", "--concurrency", type=int, default=2)
    parser.add_argument("--out", default=str(REPO / "evals" / "results" / default_out),
                        help=f"report folder inside your home folder (default: evals/results/{default_out})")
    args = parser.parse_args(argv)
    sys.stdout.reconfigure(encoding="utf-8")
    out, refused = output_root.verified(args.out)
    if refused:  # checked before any session starts
        print(refused)
        return 2
    names = args.only or list(cases)
    planned = plan(names, args.agent, args.model, args.codex_model, cases)
    for name, (driver, opts) in planned.items():
        print(f"{name}: {driver.__name__} · model {opts.model}")
    all_ok = True
    for run in range(1, args.runs + 1):
        rel = time.strftime(f"run-%Y%m%d-%H%M%S-{run}")
        began = time.monotonic()
        with ThreadPoolExecutor(max_workers=args.concurrency) as pool:
            done = list(pool.map(lambda n: run_case(n, *planned[n], cases=cases, case_class=case_class), names))
        wall = time.monotonic() - began
        for c in done:
            for i, (label, text, _, check) in enumerate(c.cards, 1):
                out.write(f"{rel}/{c.name}/{i}-{label.replace(' ', '-')}.txt", text)
                out.write(f"{rel}/{c.name}/{i}-{label.replace(' ', '-')}.check.txt", check + "\n")
            out.write(f"{rel}/{c.name}/steps.json", json.dumps([
                {"message": s.message, "text": s.text, "wall_s": round(s.wall_s, 1), "usage": s.usage,
                 "cost_usd": s.cost_usd, "tool_calls": getattr(s, "tool_calls", []),
                 "permission_denials": getattr(s, "permission_denials", [])} for s in c.steps], indent=2))
            for i, raw in enumerate(getattr(c, "transcripts", []), 1):
                out.write(f"{rel}/{c.name}/turn-{i}.jsonl", raw)
        text = report(done)
        tokens = sum(s.tokens for c in done for s in c.steps)
        cost = sum(s.cost_usd or 0 for c in done for s in c.steps)
        summary = (f"=== run {run}: {sum(c.passed for c in done)}/{len(done)} cases pass · "
                   f"{sum(len(c.steps) for c in done)} turns · {tokens} tokens · cost USD {cost:.3f} · wall {wall:.0f}s")
        out.write(f"{rel}/report.md", text + "\n\n" + summary + "\n")
        print(text + "\n" + summary)
        all_ok &= all(c.passed for c in done)
    print(f"\nCards and reports: {out.path}")
    return 0 if all_ok else 1


def main(argv=None):
    return cli(__doc__, CASES, "inventory", argv)


if __name__ == "__main__":
    sys.exit(main())
