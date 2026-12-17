"""Drive a real OpenCode session (free models) against this repo's copy of improve; same interface as
claude_session and codex_session.

    sandbox = new_sandbox({"stats.py": "..."})
    card = start("/improve add a median function", sandbox)
    run = reply(card, "1")

`start` runs `opencode run --format json` in a fresh session; `reply` continues it with `--session <id>`.
Each returns a Step with the final text, every tool call, the wall time and the tokens (free models report
cost 0).

Which copy runs, and what the model can see. OpenCode looks for skills and instruction files
(`.claude/skills`, `.agents/skills`, AGENTS.md, CLAUDE.md) in the project AND in every folder above it, and
under the home folder. So:
- the sandbox holds this repo's skill in `.claude/skills/improve/` and sits under a root with none of those
  in any parent folder (`sandbox_root()`: not under the user profile, where the user's skills live);
  `new_sandbox` refuses a root that fails this check, and `start` checks it again;
- OPENCODE_TEST_HOME, HOME, USERPROFILE and the XDG folders point at an empty `home/` beside the project,
  so OpenCode's own config, sessions and logs stay there, never in the user's ~/.config/opencode;
- `--standalone` runs a private server with that environment instead of the user's background service;
- the permission config denies folders outside the project and web access; `--auto` approves the rest
  (edits and the shell inside the project);
- on macOS opencode runs under Seatbelt (`sandbox-exec`) with the user's home closed to reading and writing,
  so neither its tools nor any shell command it runs can read the user's files, whatever the path's spelling.
`start` checks that the session loaded the sandbox's improve (the skill tool or a read of its SKILL.md)
and that the copy still matches the repo.

The message is passed as an argument to opencode.exe itself (not the .cmd shim, which cuts an argument at
its first newline), so multi-line pastes arrive whole.
"""

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

from drivers import output_lines
from urllib.parse import urlsplit

from claude_session import REPO, SKILL_FILES, skill_digest

SKILL_SUBDIR = Path(".claude") / "skills" / "improve"
DEFAULT_MODEL = "opencode/seaglass-alpha-free"  # model pick: the one free model that passed 6 of 6 bake-off cards
DEFAULT_TIMEOUT_S = 1200
FOREIGN = [Path(".claude") / "skills", Path(".agents") / "skills", Path(".opencode"), Path("AGENTS.md"),
           Path("CLAUDE.md"), Path(".claude") / "CLAUDE.md"]
def permissions(allow_dirs=()):
    """Deny folders outside the project, the web, and shell commands that name the user profile. OpenCode's
    external_directory rule stops its file tools but not the shell (checked on Windows: `ls C:/Windows/Web` ran),
    so the shell gets deny patterns on the profile's path (on Windows also its forward-slash and Git Bash
    spellings). HOME and USERPROFILE already point at the sandbox's own home, so `~` and expanduser stay inside.
    Patterns miss other spellings (`/USERS/HENRY` reads the same folder on macOS); on macOS `seatbelt_profile`
    is the guard that holds."""
    home = str(Path.home())
    spellings = {home, home.lower()}
    if os.name == "nt":
        fwd = home.replace("\\", "/")
        spellings |= {fwd, "/" + fwd[0].lower() + fwd[2:], fwd.lower()}
    shell = {"*": "allow", **{f"*{s}*": "deny" for s in sorted(spellings)}}
    outside = "deny"
    if allow_dirs:  # a case that plants files beside the project (qs-cost-report's ../qs-skills) opens just those
        outside = {"*": "deny", **{str(Path(d)).replace("\\", "/") + "/*": "allow" for d in allow_dirs}}
    return {"permission": {"external_directory": outside, "webfetch": "deny", "websearch": "deny",
                           "bash": shell, "shell": shell}}


def seatbelt_profile(exe=None, home=None, allow_read=(), writable=None, mark=None):
    """macOS sandbox profiles (SBPL; a later rule wins over an earlier one).

    Session profile (`writable` None), for opencode and every command it runs: everything is allowed except
    reading or writing under the user's home; the folder holding `exe` and the folders in `allow_read` may still
    be read when they live there. The model needs the network to reach its provider and may write anywhere else.

    Collection profile (`writable` a folder), for the checks that copy and run what a session wrote: as above, and
    also no network at all and no writes anywhere except inside `writable` (plus /dev/null and the process's own
    descriptors), so the run's code cannot change the reference data, the checker or the run's own sandbox.

    Both deny writing anywhere under markers_root(), and with a `mark` folder (Confinement) reading its `mark`
    file, which lets the host find every process of the run later, however it detached."""
    home = real_path(home or Path.home())
    rules = ["(version 1)", "(allow default)"]
    if writable is not None:
        rules += ["(deny network*)", "(deny file-write*)",
                  f'(allow file-write* (subpath "{real_path(writable)}"))',
                  '(allow file-write* (literal "/dev/null") (literal "/dev/dtracehelper") (regex #"^/dev/fd/"))']
    rules.append(f'(deny file-read* file-write* (subpath "{home}"))')
    rules.append(f'(deny file-write* (subpath "{real_path(markers_root())}"))')  # every run's markers
    if mark is not None:
        rules.append(f'(deny file-read* (literal "{real_path(mark) / "mark"}"))')
    opened = ([real_path(exe).parent] if exe else []) + [real_path(d) for d in allow_read]
    for folder in opened:
        if folder == home or home in folder.parents:
            rules.append(f'(allow file-read* (subpath "{folder}"))')
    return "".join(rules)


def confine(argv, allow_read=(), writable=None, mark=None):
    """`argv` run inside Seatbelt on macOS (as is elsewhere): the session profile, or with `writable` the stricter
    collection profile (see seatbelt_profile)."""
    if sys.platform == "darwin":
        profile = seatbelt_profile(argv[0], allow_read=allow_read, writable=writable, mark=mark)
        return ["/usr/bin/sandbox-exec", "-p", profile] + list(argv)
    return list(argv)


def markers_root():
    """The one folder holding every confined run's marker files. Only the host writes it: every confined profile,
    session and collection alike, denies writing anywhere in it."""
    return sandbox_root() / "improve-markers"


class Confinement:
    """One confined run whose processes can all be found and killed, including any that left the process group
    or session (setsid, double fork). Its marker folder, made by the host under markers_root(), holds `mark` and
    `control`. No confined run can write under markers_root(); this run's profile also denies reading its own
    `mark`. A process belongs to the run when the kernel says it is sandboxed, may not read this `mark` and may
    read this `control` (another run reads this `mark`; another app's sandbox would deny both). Reading is denied
    only for the run's own mark, since a root closed to reading would make every run look like every other; the
    files are empty, so reading a sibling's reveals nothing. macOS only; elsewhere only the process group is
    killed, and only after a timeout, while its leader is alive.

        with Confinement() as c:
            proc = c.run(argv, cwd=..., env=..., timeout=...)  # returns once nothing of the run is alive"""

    def __init__(self, writable=None, allow_read=()):
        self.writable, self.allow_read = writable, allow_read
        root = markers_root()
        refuse_home(root, "a confinement marker")
        root.mkdir(parents=True, exist_ok=True)
        self.folder = Path(tempfile.mkdtemp(prefix="run-", dir=root))
        for name in ("mark", "control"):
            (self.folder / name).write_bytes(b"")
        # Resolved once, now: the sweep never looks the paths up again.
        self._mark, self._control = (str(real_path(self.folder / n)).encode() for n in ("mark", "control"))
        self.signalled = []  # (pid, start time) of every process this run's sweep killed

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        shutil.rmtree(self.folder, ignore_errors=True)

    def argv(self, argv):
        return confine(argv, allow_read=self.allow_read, writable=self.writable, mark=self.folder)

    def _marked(self, check, pid):
        return check(pid, None) == 1 and check(pid, self._mark) == 1 and check(pid, self._control) == 0

    def processes(self):
        """[(pid, start time)] of the run's processes still alive (macOS); [] elsewhere."""
        if sys.platform != "darwin":
            return []
        for path in (self._mark, self._control):  # without both files every unsandboxed process would look marked
            if not os.path.isfile(path):
                raise RuntimeError(f"confinement marker {path.decode()} is gone")
        check = _sandbox_check()
        return [(pid, started) for pid, started in _own_processes() if pid != os.getpid() and self._marked(check, pid)]

    def kill_all(self, timeout_s=30):
        """SIGKILL every process of the run until none is left; raise if some survive. Just before each signal
        the target is tested again: same pid, same start time, still marked; anything else is left alone."""
        deadline = time.monotonic() + timeout_s
        while True:
            alive = self.processes()
            if not alive:
                return
            check = _sandbox_check()
            for pid, started in alive:
                if _start_time(pid) == started and self._marked(check, pid):
                    try:
                        os.kill(pid, 9)
                        self.signalled.append((pid, started))
                    except ProcessLookupError:
                        pass
            if time.monotonic() > deadline:
                raise RuntimeError(f"processes of a confined run survived SIGKILL: {alive}")
            time.sleep(0.05)

    def run(self, argv, timeout=None, input=None, **kwargs):
        """Run `argv` confined in its own session; when it exits (or times out), kill everything of the run and
        wait until nothing is left, then return a CompletedProcess. Output is read until the direct child exits,
        so a detached descendant holding the pipes cannot keep the caller waiting."""
        kwargs = dict({"text": True, "encoding": "utf-8", "errors": "replace"}, **kwargs)
        proc = subprocess.Popen(self.argv(argv), stdin=subprocess.PIPE if input is not None else subprocess.DEVNULL,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                start_new_session=os.name != "nt", **kwargs)
        chunks = {"out": [], "err": []}
        readers = [threading.Thread(target=lambda s, k: chunks[k].append(s.read()), args=(stream, key), daemon=True)
                   for stream, key in ((proc.stdout, "out"), (proc.stderr, "err"))]
        for r in readers:
            r.start()
        if input is not None:
            proc.stdin.write(input)
            proc.stdin.close()
        timed_out = False
        try:
            proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            timed_out = True
            if sys.platform != "darwin" and os.name != "nt":  # leader alive and unreaped: its group id is ours
                os.killpg(proc.pid, 9)
        self.kill_all()
        proc.wait()
        for r in readers:
            r.join(timeout=10)
        if timed_out:
            raise subprocess.TimeoutExpired(argv, timeout, output="".join(chunks["out"]))
        return subprocess.CompletedProcess(argv, proc.returncode, "".join(chunks["out"]), "".join(chunks["err"]))


def _own_processes():
    """[(pid, start time)] of the user's processes."""
    rows = subprocess.run(["/bin/ps", "-axo", "pid=,uid=,lstart="], capture_output=True, text=True).stdout
    found = []
    for line in rows.splitlines():
        pid, uid, started = line.split(None, 2)
        if int(uid) == os.getuid():
            found.append((int(pid), started.strip()))
    return found


def _start_time(pid):
    """The process's start time as ps prints it, or None when it is gone."""
    out = subprocess.run(["/bin/ps", "-o", "lstart=", "-p", str(pid)], capture_output=True, text=True).stdout
    return out.strip() or None


def _sandbox_check():
    """check(pid, path or None) -> 1 denied / 0 allowed; with None, 1 when the process is sandboxed at all.
    sandbox_check's path is a variadic argument, which Apple's arm64 ABI passes on the stack: the five unused
    argument registers are filled so the path lands there (x86_64 reads it from the next register, also filled)."""
    import ctypes
    fn = ctypes.CDLL("/usr/lib/libSystem.B.dylib").sandbox_check
    fn.restype = ctypes.c_int
    no_report, path_filter = 0x40000000, 1

    def check(pid, path):
        if path is None:
            return fn(ctypes.c_int(pid), None, ctypes.c_int(0))
        if platform_machine() == "arm64":
            return fn(ctypes.c_int(pid), b"file-read-data", ctypes.c_int(path_filter | no_report),
                      *([ctypes.c_long(0)] * 5), ctypes.c_char_p(path))
        return fn(ctypes.c_int(pid), b"file-read-data", ctypes.c_int(path_filter | no_report), ctypes.c_char_p(path))
    return check


def platform_machine():
    import platform
    return platform.machine()


def launcher(exe):
    """The command line that starts opencode: inside Seatbelt on macOS, as is elsewhere."""
    return confine([exe])


def _identity(path):
    st = os.stat(path)
    return st.st_dev, st.st_ino


def real_path(path):
    """The path the filesystem reaches: symlinks resolved component by component before any `..` is applied
    (os.path.abspath would apply `..` to the text first and land somewhere else). Components that do not exist
    yet are kept as written below their nearest existing ancestor."""
    return Path(os.path.realpath(os.path.join(os.getcwd(), os.fspath(path))))


def under_home(path, home=None):
    """True when `path` (existing or not) lies in the user's home, whatever spelling reaches it: a symlink (also one
    followed by `..`), a different letter case on a case-insensitive disk, or a firmlink such as
    /System/Volumes/Data/Users/<name>. Decided on the real path only: it and each existing ancestor are compared
    with the real home folder by file identity."""
    home_id = _identity(real_path(home or Path.home()))
    real = real_path(path)
    for folder in (real, *real.parents):
        try:
            if _identity(folder) == home_id:
                return True
        except OSError:  # not created yet: its parents decide
            continue
    return False


def refuse_home(path, what):
    if under_home(path):
        raise RuntimeError(f"refusing {what} at {path}: it is inside the user's home, which OpenCode searches for "
                           f"skills and instruction files")


class RateLimited(RuntimeError):
    """The provider refused the call for rate or quota reasons; the caller should back off and retry."""


@dataclass
class Options:
    model: str = DEFAULT_MODEL
    effort: str = ""            # OpenCode's model variant (provider/model#variant); empty for the default
    timeout_s: int = DEFAULT_TIMEOUT_S
    max_budget_usd: float = 0.0  # free models: no cost; kept so callers can treat every driver alike
    transcript: object = None    # a file path or a callable taking the text: each turn's raw JSON events
    improve_data_dir: object = None  # IMPROVE_DATA_DIR for the session (default: <project>/.improve-data)
    allow_dirs: list = field(default_factory=list)  # folders outside the project the file tools may read
    expand_skill: bool = True    # send `/improve ...` expanded, as Claude Code does (False: literal, model finds it)


@dataclass
class Step:
    message: str
    text: str               # the last text part of the turn
    all_text: str           # every text part of the turn, in order
    session_id: str
    sandbox: Path
    options: Options
    wall_s: float
    duration_ms: int        # OpenCode reports no turn time; this is the wall time
    cost_usd: float
    usage: dict             # input, output, reasoning, cache_read, cache_write tokens, summed over the turn's steps
    is_error: bool
    tool_calls: list = field(default_factory=list)  # {"name", "input"} of every tool call, in order
    num_turns: int = 0      # model requests (OpenCode steps) in the turn
    errors: list = field(default_factory=list)      # error events, as text
    guard: list = field(default_factory=list)       # the Claude driver's guard log; this driver has no guard hook

    @property
    def tokens(self):
        u = self.usage
        return sum(u.get(k, 0) for k in ("input_tokens", "output_tokens", "cache_read_input_tokens",
                                         "cache_creation_input_tokens"))

    def summary(self):
        u = self.usage
        return (f"{self.wall_s:6.1f}s wall · in {u.get('input_tokens', 0)} out {u.get('output_tokens', 0)} "
                f"cache-read {u.get('cache_read_input_tokens', 0)} · {self.options.model} (free)")


def sandbox_root():
    """Where sandboxes go: IMPROVE_SANDBOX_ROOT, else the temp folder unless it is under the user profile, else
    <drive>/tmp/improve-sandboxes."""
    if os.environ.get("IMPROVE_SANDBOX_ROOT"):
        return Path(os.environ["IMPROVE_SANDBOX_ROOT"])
    temp, home = Path(tempfile.gettempdir()).resolve(), Path.home().resolve()
    if home != temp and home not in temp.parents:
        return temp
    return Path(home.anchor) / "tmp" / "improve-sandboxes"


def foreign_context(project):
    """Skill folders and instruction files OpenCode would pick up from the folders above `project`."""
    found = []
    for folder in Path(project).resolve().parents:
        found += [str(folder / rel) for rel in FOREIGN if (folder / rel).exists()]
    return found


def home_for(sandbox):
    return Path(sandbox).parent / "home"


def new_sandbox(files=None, parent=None, scaffold=None):
    """A project with this repo's improve as a project skill, plus `files`; an empty HOME sits beside it.

    `scaffold`: a case's scaffold.sh, run with bash in the still-empty project (it copies the practice project and
    runs the case's setup, which may make its own git history and write beside the project, e.g. ../improve-data).
    The skill goes in afterwards and is kept out of git through .git/info/exclude, so the case's history and
    `git status` show only what the case planted."""
    base = Path(parent) if parent else sandbox_root()
    refuse_home(base, "a sandbox")  # before anything is created
    leaks = foreign_context(base / "improve-oc-x" / "project")
    if leaks:
        raise RuntimeError(f"refusing a sandbox under {base}: OpenCode would also load {leaks}")
    base.mkdir(parents=True, exist_ok=True)
    root = Path(tempfile.mkdtemp(prefix="improve-oc-", dir=base))
    sandbox = root / "project"
    sandbox.mkdir()
    home_for(sandbox).mkdir()
    if scaffold:
        subprocess.run([bash(), str(scaffold)], cwd=sandbox, check=True, capture_output=True)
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
    git = ["git", "-c", "core.autocrlf=false", "-c", "user.name=improve-test", "-c", "user.email=improve-test@example.invalid"]
    made_history = (sandbox / ".git").exists()  # the scaffold made the history; keep the driver's files out of it
    if not made_history:
        subprocess.run(["git", "init", "-q"], cwd=sandbox, check=True)
    with open(sandbox / ".git" / "info" / "exclude", "a", encoding="utf-8") as f:
        f.write("\n.claude/\n.improve-data/\n")
    if not made_history:
        subprocess.run(git + ["add", "-A"], cwd=sandbox, check=True)
        subprocess.run(git + ["commit", "--allow-empty", "-qm", "start"], cwd=sandbox, check=True)
    return sandbox


def bash():
    """bash for the case scaffolds: on Windows Git Bash (not WSL's bash.exe in System32), elsewhere the one on PATH."""
    git = shutil.which("git")
    if git:
        for rel in ("../bin/bash.exe", "../../bin/bash.exe", "../usr/bin/bash.exe"):
            cand = (Path(git).parent / rel).resolve()
            if cand.exists():
                return str(cand)
    return shutil.which("bash") or "bash"


RATE_WORDS = ("rate limit", "rate_limit", "ratelimit", "429", "too many requests", "quota", "free usage",
              "usage limit")


def _error_text(event):
    err = event.get("error") or event.get("part", {}).get("error") or event
    if isinstance(err, dict):
        data = err.get("data") if isinstance(err.get("data"), dict) else {}
        return str(data.get("message") or err.get("message") or err.get("name") or json.dumps(err)[:500])
    return str(err)


def parse_events(lines):
    """Fold `opencode run --format json` events into the fields a Step needs."""
    session, texts, calls, errors = "", [], [], []
    usage = {"input_tokens": 0, "output_tokens": 0, "reasoning_tokens": 0, "cache_read_input_tokens": 0,
             "cache_creation_input_tokens": 0}
    cost, steps, stopped = 0.0, 0, False
    for line in lines:
        line = line.strip()
        if not line.startswith("{"):
            continue
        event = json.loads(line)
        session = session or event.get("sessionID", "")
        part = event.get("part") or {}
        kind = event.get("type")
        if kind == "text" and part.get("text", "").strip():
            texts.append(part["text"])
        elif kind == "tool_use":
            state = part.get("state") or {}
            calls.append({"name": part.get("tool", ""), "input": state.get("input") or {},
                          "output": str(state.get("output") or state.get("error") or "")})
        elif kind == "step_finish":
            steps += 1
            t = part.get("tokens") or {}
            usage["input_tokens"] += t.get("input", 0)
            usage["output_tokens"] += t.get("output", 0)
            usage["reasoning_tokens"] += t.get("reasoning", 0)
            usage["cache_read_input_tokens"] += (t.get("cache") or {}).get("read", 0)
            usage["cache_creation_input_tokens"] += (t.get("cache") or {}).get("write", 0)
            cost += part.get("cost") or 0.0
            stopped = part.get("reason") == "stop"
        elif kind == "error":
            errors.append(_error_text(event))
    if not session:
        raise RuntimeError(f"no session in OpenCode output; errors: {errors}")
    return {"text": texts[-1] if texts else "", "all_text": "\n\n".join(texts), "session_id": session,
            "usage": usage, "cost_usd": cost, "is_error": bool(errors) or not steps or not stopped,
            "tool_calls": calls, "errors": errors, "num_turns": steps}


def is_rate_limited(errors, stderr=""):
    text = " ".join(errors + [stderr]).lower()
    return any(w in text for w in RATE_WORDS)


def loaded_improve(tool_calls):
    """True when the turn loaded the improve skill: the skill tool, or a read of its SKILL.md."""
    for call in tool_calls:
        inp = call.get("input") or {}
        if call.get("name") == "skill" and str(inp.get("name", "")).split(":")[-1] == "improve":
            return True
        blob = json.dumps(inp).replace("\\\\", "/")
        if "skills/improve/SKILL.md" in blob:
            return True
    return False


def opencode_exe():
    """The opencode binary (OPENCODE_BIN overrides). On Windows opencode.exe itself rather than the .cmd shim, so
    arguments skip cmd.exe."""
    if os.environ.get("OPENCODE_BIN"):
        return os.environ["OPENCODE_BIN"]
    shim = shutil.which("opencode")
    if not shim:
        raise RuntimeError("opencode CLI not found on PATH")
    exe = Path(shim).parent / "node_modules" / "@opencode" / "cli" / "bin" / "opencode.exe"
    return str(exe) if exe.exists() else shim


def command(message, options, session=None):
    """Arguments after the executable."""
    model = options.model + (f"#{options.effort}" if options.effort else "")
    cmd = ["run", "--standalone", "--format", "json", "--model", model, "--auto"]
    return cmd + (["--session", session] if session else []) + [message]


def environment(sandbox, improve_data_dir=None, allow_dirs=()):
    home = home_for(sandbox)
    env = {k: v for k, v in os.environ.items() if not k.startswith("OPENCODE_")}
    env.update(OPENCODE_TEST_HOME=str(home), HOME=str(home), USERPROFILE=str(home),
               XDG_CONFIG_HOME=str(home / ".config"), XDG_DATA_HOME=str(home / ".local" / "share"),
               XDG_STATE_HOME=str(home / ".local" / "state"), XDG_CACHE_HOME=str(home / ".cache"),
               OPENCODE_DISABLE_FILEWATCHER="1", OPENCODE_DISABLE_AUTOUPDATE="1",
               OPENCODE_CONFIG_CONTENT=json.dumps({**extra_providers(), **permissions(allow_dirs)}),
               IMPROVE_DATA_DIR=str(improve_data_dir or Path(sandbox) / ".improve-data"))
    return env


LOCAL_HOSTS = ("127.0.0.1", "localhost", "::1")
PLAIN = re.compile(r"[\w@./:+ ()-]{1,120}\Z")  # a package, model id or display name: no URL can hide a query here


def extra_providers():
    """A `provider` block for a local model, built from the OpenCode config file IMPROVE_OPENCODE_PROVIDERS names
    (used as --model <provider>/<model>). The block travels in the session's environment, which every shell command
    the model runs inherits, so it is rebuilt from an allowlist and nothing else of the file is passed on: per
    provider `npm`, `name`, `options.baseURL` (http or https on this machine, no user, password, query or
    fragment) and per model `id`, `name`, `limit.context`, `limit.output`, `tool_call`, `reasoning`. A field
    outside the list, or a value of the wrong kind, refuses the file, so no credential and no other endpoint field
    can ride along; the driver's permissions are applied on top."""
    path = os.environ.get("IMPROVE_OPENCODE_PROVIDERS")
    if not path:
        return {}

    def refuse(why):
        raise RuntimeError(f"refusing {path}: {why}; only a credential-free provider on this machine can be used here")

    def take(node, allowed, where):
        if not isinstance(node, dict) or set(node) - set(allowed):
            refuse(f"{where} may hold only {sorted(allowed)}")
        return node

    def plain(value, where):
        if not isinstance(value, str) or not PLAIN.match(value) or "://" in value or "?" in value:
            refuse(f"{where} must be a plain name")
        return value

    source = json.loads(Path(path).read_text(encoding="utf-8")).get("provider")
    if not isinstance(source, dict) or not source:
        refuse("it has no provider block")
    out = {}
    for pname, provider in source.items():
        take(provider, ("npm", "name", "options", "models"), f"provider {pname!r}")
        options = take(provider.get("options"), ("baseURL",), f"{pname!r} options")
        url = urlsplit(str(options.get("baseURL", "")))
        if (url.scheme not in ("http", "https") or url.username or url.password or url.query or url.fragment
                or url.hostname not in LOCAL_HOSTS):
            refuse(f"{pname!r} needs a baseURL on this machine with no user, password, query or fragment")
        built = {"options": {"baseURL": options["baseURL"]}, "models": {}}
        for key in ("npm", "name"):
            if key in provider:
                built[key] = plain(provider[key], f"{pname!r} {key}")
        for mname, model in take(provider.get("models") or {}, provider.get("models") or {}, "models").items():
            take(model, ("id", "name", "limit", "tool_call", "reasoning"), f"model {mname!r}")
            m = {k: plain(model[k], f"model {mname!r} {k}") for k in ("id", "name") if k in model}
            if "limit" in model:
                limit = take(model["limit"], ("context", "output"), f"model {mname!r} limit")
                if not all(type(v) is int for v in limit.values()):
                    refuse(f"model {mname!r} limit must be whole numbers")
                m["limit"] = dict(limit)
            for k in ("tool_call", "reasoning"):
                if k in model:
                    if type(model[k]) is not bool:
                        refuse(f"model {mname!r} {k} must be true or false")
                    m[k] = model[k]
            built["models"][plain(mname, "a model name")] = m
        if not built["models"]:
            del built["models"]
        out[plain(pname, "a provider name")] = built
    return {"provider": out}


SLASH = re.compile(r"\s*/improve(?:\s+(.*))?\Z", re.DOTALL)


def expand_skill(message, sandbox):
    """`/improve <args>` as a synthetic message, not a test of native slash handling: the skill's body (frontmatter dropped) under its base
    folder, then `ARGUMENTS: <args>`. OpenCode passes `/improve ...` on as plain text and leaves it to the model to
    find the skill, which several free models never do (model pick, 2026-12-09). Returns (text to send, expanded?)."""
    m = SLASH.match(message)
    if not m:
        return message, False
    skill_dir = Path(sandbox) / SKILL_SUBDIR
    text = (skill_dir / "SKILL.md").read_text(encoding="utf-8").replace("\r\n", "\n")
    body = re.sub(r"\A---\n.*?\n---\n", "", text, count=1, flags=re.DOTALL).strip()
    args = m.group(1) or ""
    if "$ARGUMENTS" in body:
        body = body.replace("$ARGUMENTS", args)
    else:
        body += "\n\nARGUMENTS: " + args
    return f"Base directory for this skill: {skill_dir}\n\n{body}", True


def _save_transcript(options, text):
    if isinstance(text, bytes):
        text = text.decode("utf-8", "replace")
    if callable(options.transcript):  # a runner's writer (eval_quality writes through its output root)
        options.transcript(text)
    elif options.transcript:
        Path(options.transcript).write_text(text, encoding="utf-8")


def _run(message, sandbox, options, session=None):
    sandbox = Path(sandbox)
    refuse_home(sandbox, "a turn")  # every turn, before anything is read or run
    if skill_digest(sandbox / SKILL_SUBDIR) != skill_digest(REPO):
        raise RuntimeError(f"sandbox skill at {sandbox / SKILL_SUBDIR} no longer matches {REPO}")
    leaks = foreign_context(sandbox)
    if leaks:
        raise RuntimeError(f"refusing to run: OpenCode would also load {leaks}")
    sent, expanded = expand_skill(message, sandbox) if options.expand_skill else (message, False)
    began = time.monotonic()
    # Confined in its own session; when opencode exits, everything it started (a shell job the model left
    # running, however detached) is killed before the turn returns and the project is read.
    try:
        with Confinement() as confinement:
            proc = confinement.run([opencode_exe()] + command(sent, options, session), cwd=sandbox,
                                   env=environment(sandbox, options.improve_data_dir, options.allow_dirs),
                                   timeout=options.timeout_s)
    except subprocess.TimeoutExpired as e:  # what the turn printed before it ran out of time is still its transcript
        _save_transcript(options, e.output or "")
        raise
    wall = time.monotonic() - began
    _save_transcript(options, proc.stdout)
    try:
        parsed = parse_events(output_lines(proc.stdout))
    except (RuntimeError, json.JSONDecodeError) as e:
        if is_rate_limited([str(e)], proc.stderr):
            raise RateLimited(f"opencode exited {proc.returncode}: {e}\nstderr: {proc.stderr[-1000:]}") from e
        raise RuntimeError(f"opencode exited {proc.returncode}: {e}\nstderr: {proc.stderr[-2000:]}") from e
    if parsed["is_error"] and is_rate_limited(parsed["errors"], proc.stderr):
        raise RateLimited(f"rate limited: {parsed['errors']}")
    if (not session and not expanded and message.lstrip().startswith("/improve")
            and not loaded_improve(parsed["tool_calls"])):
        raise RuntimeError(f"the session never loaded the sandbox's improve skill; tool calls: "
                           f"{[(c['name'], c['input']) for c in parsed['tool_calls']][:10]}; errors: {parsed['errors']}")
    return Step(message=message, sandbox=sandbox, options=options, wall_s=wall, duration_ms=int(wall * 1000),
                **parsed)


def start(message, sandbox, options=None):
    """Run `message` in a fresh OpenCode session in `sandbox`; return the turn as a Step."""
    return _run(message, sandbox, options or Options())


def reply(previous, message):
    """Continue the session of the `previous` Step with `message`; return the turn as a Step."""
    return _run(message, previous.sandbox, previous.options, session=previous.session_id)


def remove_sandbox(sandbox):
    """Delete a sandbox made by new_sandbox, with the HOME folder beside it."""
    shutil.rmtree(Path(sandbox).parent, ignore_errors=True)
