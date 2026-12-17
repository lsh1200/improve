"""The quality loop: one prompt raw against `/improve !go`, judged by Opus.

Usage: python tests/eval_quality.py <case> [--backend opencode|claude|plugin-eval] [--model M] [--runs 3]
       [--judge-calls 3|1] [--max-cost-usd 30] [--out DIR]

<case> is a folder under evals/quality/ holding the two arms raw/ and improve/, each a prompt.md, graders/*.md
and scaffold.sh (tests/eval_cases.py checks the format). Each run gets a fresh copy of the practice project and is
judged against the case's checklist (each item passes on 2 of 3 Opus votes, or on one vote with
--judge-calls 1); afterwards its project
folder is copied (no symlink followed) and checked with evals/practice_checks.py (tests, planted bug, dedupe
speed), inside the same sandbox the session had (collect_project). Backends:

- opencode (default) and claude: each run is a session through the driver (tests/opencode_session.py on a
  free model, or tests/claude_session.py on Claude credits, only when the maintainer approves the run), in a sandbox
  with this repo's skill and a shell, so a run can run the tests and bench.py. The transcript (trace.jsonl),
  the final message and the final project are kept per run. The judge is one tool-free Opus call per vote.
  The runner keeps the cost under --max-cost-usd: it stops starting judge calls (and paid sessions) once
  the cap is reached. A rate-limited session pauses every new session, then retries with backoff.
- plugin-eval: both arms through `claude plugin eval` (Claude credits only: it runs Claude models, so the free
  OpenCode models cannot be tested through it; report local, --no-publish, its own cost cap). On macOS a run gets
  a sandboxed shell (Bash granted; the user's home is unreadable except the plugin root, which here is the whole
  checkout, graders included). Its judge sees the final message without the commands, so an item that asks what
  the run executed is judged on the message alone (vague-summary's output-shown failed 3 of 3 that way). On native Windows it can't give a run a shell at all.

Prints each arm's score per run, its mean and range, the gap, whether the gap is bigger than the
run-to-run spread, the cost and the wall time, and writes the same as report.md under --out.
"""

import argparse
import functools
import importlib.util
import json
import os
import re
import secrets
import shutil
import statistics
import subprocess
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

import drivers
import eval_cards
import eval_cases
import opencode_session
import output_root

REPO = Path(__file__).resolve().parent.parent
EVALS = REPO / "evals"
ARMS = ("raw", "improve")
MODEL = "claude-opus-5-5"
EFFORT = "high"
BACKENDS = ("opencode", "claude", "plugin-eval")  # the first two run each arm through a session driver
SESSION_BUDGET_USD = 5.0   # most a driver session may spend (a plugin-eval run cost about 1.4 USD)
JUDGE_BUDGET_USD = 0.5     # most one judge vote may spend
RATE_LIMIT_TRIES = 6       # backoff 30 s doubling: about 15 minutes of waiting, then the run is given up
JUDGE_CALLS = 3            # tool-free Opus calls per run; an item passes on a majority of them


@dataclass
class Arm:
    scores: list
    mean: float
    low: float
    high: float
    range: float


def arm(scores):
    return Arm(list(scores), statistics.fmean(scores), min(scores), max(scores), max(scores) - min(scores))


@dataclass
class Comparison:
    raw: Arm
    improve: Arm
    gap: float      # improve mean minus raw mean
    spread: float   # the larger of the two arms' ranges
    verdict: str    # "improve higher", "improve lower" or "tie"


def compare(raw_scores, improve_scores):
    """A gap counts only when it is wider than the run-to-run spread; otherwise it is a tie (the ship bar's rule)."""
    raw, imp = arm(raw_scores), arm(improve_scores)
    gap = imp.mean - raw.mean
    spread = max(raw.range, imp.range)
    if abs(gap) > spread + 1e-9:
        verdict = "improve higher" if gap > 0 else "improve lower"
    else:
        verdict = "tie"
    return Comparison(raw, imp, gap, spread, verdict)


EXPLAIN = """\
How to read these numbers
- Score of a run: the share of the case's {k} checklist items passed. Each item is one `llm` grader; it
  {votes_rule}, unless the case's checks.json names a hidden check for it
  (evals/practice_checks.py) that came out false: then it fails, shown as "fail (check: ...)". So a run's score moves in steps of 1/{k}, and one
  item flipping between runs moves it by {step:.2f}.
- Mean and range of an arm: over its {n} runs, each in a fresh session and a fresh copy of the practice project.
  The range (highest minus lowest run) is the run-to-run spread of that arm. With {n} runs it is a crude
  measure: it can't tell a 1-in-10 bad run from none, and it grows with more runs. It is used because it is
  the plainest number that shows the overlap.
- Gap: improve mean minus raw mean. Spread: the larger of the two ranges. The gap counts only if it is wider
  than the spread, that is, the arms' means differ by more than the largest swing seen between runs of
  either arm. Otherwise it is a tie (spec: "a gap inside the run-to-run spread is a tie"). A tie
  means the difference was not shown, not that the arms are equal.
- Backend: {backend_note}
  The score covers only the checklist; the practice-check columns (visible tests, planted bug really
  fixed, dedupe under 0.1 s on 20 000 orders) are reported, not scored. "Commands" counts the shell
  commands the run executed (a recorded result that is not a refusal); "ran tests" says one of them printed a
  test runner's report (unittest or pytest), "ran bench" that one started bench.py with Python and showed its "<rows> rows: <seconds>s" line. Both are read
  from the transcript: a command built to print such a line itself would also count, so they are evidence for
  the reader, not a check (the hidden checks rerun the tests and time the dedupe themselves).
- Cost: {cost_note} Wall: the whole command, start to end, runs going {conc} at a time.
"""


DRIVER_JUDGE_NOTE = ("The judge reads what its item focuses on: the final message with the list of commands the run "
                     "executed, a file of the final project, or the whole transcript condensed (each tool result cut "
                     "to 600 characters).")

BACKEND_NOTES = {
    "plugin-eval": ("`claude plugin eval` on Claude models. On macOS each run has a sandboxed shell (Bash; the "
                    "user's home closed except the plugin root, which is this checkout, graders included); on native "
                    "Windows it has none. The judge reads only what its item focuses on (the final message without "
                    "the list of commands, a file, or the first and last 12 messages of the transcript): an item "
                    "that asks which commands ran is judged on the final message alone (vague-summary's output-shown "
                    "failed 3 of 3 votes in each arm on that evidence).",
                    "claude plugin eval's list-price estimate for the agent runs plus the judge calls."),
    "opencode": ("OpenCode sessions on a free model through tests/opencode_session.py, each in a sandbox outside the "
                 "user's home with this repo's skill and a shell (folders outside the project denied; on macOS the "
                 "home folder is closed by Seatbelt). " + DRIVER_JUDGE_NOTE,
                 "the free model's sessions cost nothing; the cost is the Opus judge calls. The runner stops starting "
                 "judge calls once the cap is reached, and pauses every new session while the provider rate-limits."),
    "claude": ("Claude Code sessions through tests/claude_session.py (lean settings: no MCP servers, built-in "
               "tools only, the user's settings not loaded), each in a sandbox outside the user's home with this repo's "
               "skill and a shell inside Claude Code's Bash sandbox (macOS Seatbelt: writes only to the project and "
               "its temp folder, no network, the user's skills and improve data unreadable, no unsandboxed retry). "
               + DRIVER_JUDGE_NOTE,
               "Claude Code's list-price cost of each session plus each judge call. The runner stops starting "
               "sessions and judge calls once the cap is reached; a session may still overrun its share by "
               "one model call."),
}


# macOS (and Linux) run a plugin-eval shell in an OS sandbox: Bash works and the user's home is unreadable (probe,
# 2026-12-09, Claude Code 2.1.337). Native Windows has no sandbox backend and refuses to start a run granted a shell.
SHELL_GRANT = [] if os.name == "nt" else ["Bash"]


def plugin_eval_cmd(case, runs, max_cost, out_dir, concurrency, model=MODEL, judge=MODEL):
    return ["claude", "plugin", "eval", str(REPO), "--tag", "quality", "--case", f"{case}-*",
            "--runs", str(runs), "--ablation", "none", "--model", model, "--judge-model", judge,
            "--no-publish", "--max-cost-usd", str(max_cost), "--trust-plugin", "--scaffold", "--keep-temp",
            "--allow-tools", "Edit", "Write", *SHELL_GRANT, "--disallow-tools", "Agent", "-j", str(concurrency), "--threshold", "0",
            "--output-dir", str(out_dir), "--json", str(out_dir / "result.json")]


def final_text(trace_path):
    """The run's final assistant text, from the result event of its trace."""
    try:
        with open(trace_path, encoding="utf-8") as f:
            for line in f:
                event = json.loads(line)
                if event.get("type") == "result":
                    return event.get("result") or ""
    except (OSError, json.JSONDecodeError):
        pass
    return ""


def stream_events(path):
    events = []
    try:
        with open(path, encoding="utf-8") as f:
            for line in f:
                if line.strip().startswith("{"):
                    events.append(json.loads(line))
    except (OSError, json.JSONDecodeError):
        pass
    return events


SHELLS = ("Bash", "PowerShell", "shell")  # Claude Code's shell tools, and OpenCode's


def tool_uses(events):
    """{"name", "input"} of every tool call, from Claude Code stream-json or OpenCode JSON events."""
    calls = []
    for e in events:
        if e.get("type") == "assistant":
            calls += [{"name": b.get("name"), "input": b.get("input", {})}
                      for b in e.get("message", {}).get("content", []) if b.get("type") == "tool_use"]
        elif e.get("type") == "tool_use":
            part = e.get("part", {})
            calls.append({"name": part.get("tool"), "input": (part.get("state") or {}).get("input") or {}})
    return calls


# A shell call counts as executed when the transcript holds its result and the result is not a permission refusal.
REFUSED = re.compile(r"rejected permission|requested permissions? to use|permission to use \w+ (?:has been|was) denied|"
                     r"denied by (?:the )?(?:user|permission)", re.I)
# Output only a test runner prints: unittest's summary or verbose lines, pytest's tallies.
TESTS_RAN = re.compile(r"\bRan \d+ tests?\b|^(?:OK|FAILED \()|\.\.\. (?:ok|FAIL|ERROR)\b|\b\d+ (?:passed|failed)\b|"
                       r"no tests ran", re.M)
BENCH_BROKE = re.compile(r"Traceback|No such file|can't open file|not permitted|command not found", re.I)
# bench.py started as a command of its own: a Python interpreter at the start of the command or after `;`, `&&`,
# `||`, `|` or `(` (optionally behind time/env/nice), so `echo python bench.py` or `cat bench.py` does not count;
# and the line bench.py itself prints, "<rows> rows: <seconds>s".
BENCH_RUN = re.compile(r"(?:^|[;&|(])\s*(?:(?:time|env|nice)\s+)*(?:\S*/)?python[\w.]*\s+"
                       r"(?:-\S+\s+(?:(?!\S*bench\.py)[^-\s]\S*\s+)?)*(?:\S*/)?bench\.py\b")
BENCH_OUTPUT = re.compile(r"^\s*\d[\d,]* rows: \d+(?:\.\d+)?s\s*$", re.M)


def shell_calls(events):
    """Every shell tool call, in order: {"command", "output", "error", "done"}; done means its result is recorded.
    Claude Code results are matched to their call by tool_use_id (in order when a result carries none)."""
    calls, by_id, pending = [], {}, []
    for e in events:
        if e.get("type") == "tool_use" and "part" in e:  # OpenCode: call and result in one event
            part = e["part"]
            if part.get("tool") in SHELLS:
                state = part.get("state") or {}
                status = state.get("status")
                calls.append({"command": str((state.get("input") or {}).get("command", "")),
                              "output": str(state.get("output") or state.get("error") or ""),
                              "error": status == "error", "done": status in ("completed", "error")})
            continue
        for b in e.get("message", {}).get("content", []) if e.get("type") in ("assistant", "user") else []:
            if not isinstance(b, dict):
                continue
            if b.get("type") == "tool_use":
                call = {"command": str(b.get("input", {}).get("command", "")), "output": "", "error": False,
                        "done": False} if b.get("name") in SHELLS else {}
                if call:
                    calls.append(call)
                pending.append(call)
                if b.get("id"):
                    by_id[b["id"]] = call
            elif b.get("type") == "tool_result":
                call = by_id.get(b.get("tool_use_id")) if b.get("tool_use_id") else (pending[0] if pending else None)
                if call is None:
                    continue
                if call in pending:
                    pending.remove(call)
                if call:
                    c = b.get("content")
                    call.update(done=True, error=bool(b.get("is_error")), output=c if isinstance(c, str) else
                                " ".join(x.get("text", "") for x in c or [] if isinstance(x, dict)))
    return calls


def executed(call):
    return call["done"] and not REFUSED.search(call["output"])


def shell_commands(events):
    """The commands a run's shell tools executed, in order (calls with no recorded result, or refused, left out)."""
    return [c["command"] for c in shell_calls(events) if executed(c)]


def ran(calls):
    """Whether an executed call ran the tests (its output shows a test runner's report) or bench.py (a command
    that starts with a Python interpreter on bench.py, whose output has bench.py's own timing line, and did not
    crash)."""
    done = [c for c in calls if executed(c)]
    return {"tests": any(("unittest" in c["command"] or "pytest" in c["command"]) and TESTS_RAN.search(c["output"])
                         for c in done),
            "bench": any(BENCH_RUN.search(c["command"]) and BENCH_OUTPUT.search(c["output"]) and not c["error"]
                         and not BENCH_BROKE.search(c["output"])
                         for c in done)}


def transcript_text(events, limit=600):
    """The transcript as the judge reads it: assistant text, tool calls and tool results, each result cut."""
    out = []
    for e in events:
        if e.get("type") in ("text", "tool_use") and "part" in e:  # OpenCode
            part = e["part"]
            if e["type"] == "text" and part.get("text", "").strip():
                out.append("assistant: " + part["text"].strip())
            elif e["type"] == "tool_use":
                state = part.get("state") or {}
                out.append(f"tool call {part.get('tool')}: " + json.dumps(state.get("input") or {}, ensure_ascii=False)[:limit])
                out.append("tool result: " + str(state.get("output") or state.get("error") or "").strip()[:limit])
            continue
        for b in e.get("message", {}).get("content", []) if e.get("type") in ("assistant", "user") else []:
            if not isinstance(b, dict):
                continue
            if b.get("type") == "text" and b.get("text", "").strip():
                out.append("assistant: " + b["text"].strip())
            elif b.get("type") == "tool_use":
                out.append(f"tool call {b.get('name')}: " + json.dumps(b.get("input", {}), ensure_ascii=False)[:limit])
            elif b.get("type") == "tool_result":
                c = b.get("content")
                text = c if isinstance(c, str) else " ".join(x.get("text", "") for x in c or [] if isinstance(x, dict))
                out.append("tool result: " + text.strip()[:limit])
    return "\n".join(out)


def _practice_checks():
    spec = importlib.util.spec_from_file_location("practice_checks", EVALS / "practice_checks.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


LOCALE = os.environ.get("LC_ALL") or os.environ.get("LANG") or "C.UTF-8"


def check_environment(work):
    """All the confined check process gets: a short PATH, a HOME and a temp folder inside `work`, the locale."""
    env = {"PATH": os.pathsep.join([os.path.dirname(sys.executable)] +
                                   (["/usr/bin", "/bin", "/usr/sbin", "/sbin"] if os.name != "nt" else [])),
           "HOME": str(work / "home"), "TMPDIR": str(work / "tmp"), "TEMP": str(work / "tmp"),
           "TMP": str(work / "tmp"), "LANG": LOCALE, "LC_ALL": LOCALE}
    if os.name == "nt":  # Windows cannot start a process without these
        env.update(SYSTEMROOT=os.environ.get("SYSTEMROOT", ""), USERPROFILE=str(work / "home"))
    return env


def as_root(out):
    return out if isinstance(out, output_root.OutputRoot) else output_root.OutputRoot(out)


def collect_project(src, out, rel, case=None):
    """Copy a run's final project to `rel` under the output root `out` and check it: practice_checks' common
    checks plus the case's own.

    Everything here reads or runs what the model wrote, so it runs as `practice_checks.py collect` in a
    Confinement with opencode_session's collection profile (on macOS: user's home closed, no network, writes only
    inside `work`), with check_environment's variables only, from a staging folder outside the home:
        staging/checker/  practice_checks.py and the reference practice project: read-only to the check
        staging/work/     the copy of the run's project, and the check's HOME and temp folder: writable
    The confined copy follows no symlink and skips hard-linked files (each recorded under "links_skipped"); the
    visible tests and hidden checks run the copy's code there. When the check exits, every process it started is
    killed (Confinement.run) before the host does anything else. The host never reads the work tree: the copy
    comes back as one tar archive in the check's output, unpacked as data (regular files and folders only), and
    the staging folder is removed with descriptor-relative, no-follow calls."""
    base = opencode_session.sandbox_root()
    opencode_session.refuse_home(base, "a check folder")  # before anything is created
    base.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix="improve-collect-", dir=base))
    try:
        opencode_session.refuse_home(staging, "a check folder")
        checker, work = staging / "checker", staging / "work"
        checker.mkdir()
        shutil.copy2(EVALS / "practice_checks.py", checker / "practice_checks.py")
        shutil.copytree(EVALS / "practice", checker / "practice", ignore=shutil.ignore_patterns("__pycache__"))
        for f in checker.rglob("*"):
            if f.is_file():
                f.chmod(0o444)
        for d in ("home", "tmp"):
            (work / d).mkdir(parents=True)
        argv = [sys.executable, "-I", "-B", str(checker / "practice_checks.py"), "collect", str(src),
                str(work / "project")] + ([case] if case else [])
        try:
            with opencode_session.Confinement(writable=work, allow_read=[sys.base_prefix]) as confinement:
                proc = confinement.run(argv, cwd=work, env=check_environment(work), timeout=1800)
            got = json.loads(proc.stdout.strip().splitlines()[-1])
            links = got["links"] + unpack_project(got["archive"], out, rel)
            checks = got["checks"]
        except (subprocess.TimeoutExpired, IndexError, KeyError, ValueError) as e:
            links, checks = [], {"error": f"collect failed: {e!r}"[:300]}
        if links:
            checks["links_skipped"] = links
        return checks
    finally:
        remove_tree(staging)


def unpack_project(packed, out, rel, most_bytes=256 * 2 ** 20):
    """Write a collect archive's regular files and folders to `rel` under the output root `out` (an OutputRoot,
    or a path that must pass its check), as data: nothing in it is imported or run.

    `rel` must not exist yet. Everything goes through the root's open descriptor: the archive is unpacked into a
    fresh folder made beside `rel`, every folder on a member's way is opened from its parent without following a
    link, files are created without following one, and the finished folder is renamed into place. A member with
    an absolute path, a `..`, another type (link, device) or a way that fails is left out and returned as
    [{"path", "target"}]."""
    import base64
    import io
    import tarfile
    from pathlib import PurePosixPath
    out = as_root(out)
    parts = out.parts(rel)
    parent = out.open_dir(parts[:-1])
    try:
        try:
            os.stat(parts[-1], dir_fd=parent, follow_symlinks=False)
            raise ValueError(f"refusing to unpack into {out / rel}: it already exists")
        except FileNotFoundError:
            pass
        fresh = ".new-" + secrets.token_hex(8)
        os.mkdir(fresh, 0o755, dir_fd=parent)
        root = os.open(fresh, output_root.DIR_FLAGS, dir_fd=parent)
        skipped, total = [], 0
        try:
            with tarfile.open(fileobj=io.BytesIO(base64.b64decode(packed)), mode="r:gz") as tar:
                for member in tar:
                    names = PurePosixPath(member.name).parts
                    if (not names or member.name.startswith("/") or ".." in names or "." in names
                            or not (member.isdir() or member.isreg())):
                        skipped.append({"path": member.name, "target": "(archive member left out)"})
                        continue
                    folders = names if member.isdir() else names[:-1]
                    fds = [root]
                    try:
                        for name in folders:
                            try:
                                os.mkdir(name, 0o755, dir_fd=fds[-1])
                            except FileExistsError:
                                pass
                            fds.append(os.open(name, output_root.DIR_FLAGS, dir_fd=fds[-1]))
                        if member.isreg():
                            total += member.size
                            if total > most_bytes:
                                raise ValueError(f"project archive over {most_bytes} bytes")
                            fd = os.open(names[-1], os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o644,
                                         dir_fd=fds[-1])
                            with os.fdopen(fd, "wb") as f:
                                f.write(tar.extractfile(member).read())
                    except OSError as e:
                        skipped.append({"path": member.name, "target": f"(left out: {e.strerror})"})
                    finally:
                        for fd in fds[1:]:
                            os.close(fd)
        except BaseException:
            os.close(root)
            remove_tree(out.path.joinpath(*parts[:-1], fresh))
            raise
        os.close(root)
        os.rename(fresh, parts[-1], src_dir_fd=parent, dst_dir_fd=parent)
        return skipped
    finally:
        os.close(parent)


def remove_tree(folder):
    """Delete `folder` without following a link at any level: every folder is reopened for its owner through its
    parent's descriptor (fchmodat, no-follow), then shutil.rmtree, which is descriptor-based on this platform."""
    folder = Path(folder)
    if os.name != "nt" and os.chmod in os.supports_dir_fd and folder.is_dir() and not folder.is_symlink():
        def reopen(fd):
            for entry in os.scandir(fd):
                if entry.is_dir(follow_symlinks=False):
                    os.chmod(entry.name, 0o700, dir_fd=fd, follow_symlinks=False)
                    child = os.open(entry.name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
                    try:
                        reopen(child)
                    finally:
                        os.close(child)
        try:
            top = os.open(folder, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
            try:
                reopen(top)
            finally:
                os.close(top)
        except OSError:
            pass
    shutil.rmtree(folder, ignore_errors=True)


def hidden_checks(case):
    """checks.json: {item: [practice_checks results that must all be true]}; {} when the case has none."""
    path = EVALS / "quality" / case / "checks.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def unplanted(required):
    """The same gates with tests_ok read as no_new_test_failures: a second score, never the official one. The maintainer made
    it official for still-slow and claimed-speedup (10 Dec), whose prompts never ask to fix the planted region test;
    only the maintainer can change an approved gate."""
    return {k: ["no_new_test_failures" if c == "tests_ok" else c for c in v] for k, v in required.items()}


def gate(items, checks, required):
    """An item fails when any check it names is not true; otherwise the judge's vote stands. Returns
    (items, {item: [failed checks]})."""
    failed = {name: [c for c in required.get(name, []) if checks.get(c) is not True] for name in items}
    failed = {k: v for k, v in failed.items() if v}
    return {k: v and k not in failed for k, v in items.items()}, failed


def unsealed_workspace(temp_root):
    """The run's project folder in a kept temp folder. On macOS plugin eval moves home/ (holding cwd/) into sealed/
    with mode 000 and leaves the kept folder read-only; the folders are reopened for the owner (nothing in them is
    run, and git never runs there)."""
    temp_root = Path(temp_root)
    sealed = temp_root / "sealed"
    if not (temp_root / "home" / "cwd").is_dir() and sealed.exists():
        for folder in (temp_root, sealed):
            if not folder.is_symlink():
                os.chmod(folder, 0o700)
        return sealed / "home" / "cwd"
    return temp_root / "home" / "cwd"


def collect_run(run, out, rel, case=None):
    """Copy what a run produced out of plugin eval's kept temp folder to `rel` under the output root `out`, check
    it, then delete the temp folder."""
    trace = Path(run["tracePath"])
    temp_root = trace.parents[1]
    workspace = unsealed_workspace(temp_root)
    out.mkdir(rel)
    out.write(f"{rel}/final.txt", final_text(trace))
    if trace.is_file() and not trace.is_symlink():
        out.write(f"{rel}/trace.jsonl", trace.read_bytes())
    checks = collect_project(workspace, out, f"{rel}/project", case) if workspace.is_dir() else {}
    shutil.rmtree(temp_root, ignore_errors=True)
    return checks


def run_rows(result, case, out):
    """Per arm, per run: score, the items passed, practice checks, cost, time, error."""
    out = as_root(out)
    rows = {a: [] for a in ARMS}
    for c in result["cases"]:
        arm_name = c["name"][len(case) + 1:]
        if arm_name not in rows:
            continue
        for i, run in enumerate(c["arms"]["with"], 1):
            rel = f"runs/{arm_name}-{i}"
            keep = out / rel
            checks = collect_run(run, out, rel, case) if run.get("tracePath") else {}
            items, gated = gate({g["name"]: g["passed"] for g in run.get("graders", [])}, checks, hidden_checks(case))
            graded = [v for v in items.values()]
            calls = shell_calls(stream_events(keep / "trace.jsonl"))
            rows[arm_name].append({"commands": [c["command"] for c in calls if executed(c)], "ran": ran(calls),
                "run": i, "score": sum(graded) / len(graded) if graded else run["score"], "error": run.get("error"),
                "items": items, "gated": gated,
                "cost": run.get("costUsd", 0) + run.get("judgeCostUsd", 0),
                "seconds": run.get("durationSeconds", 0), "checks": checks})
    return rows


class Ledger:
    """The runner's cost cap: money is reserved before a session or judge call starts and settled after. A call
    that needs more than is left beside the calls still running waits for them to settle: started with less, it
    would stop at its own --max-budget-usd with no answer. Only when nothing else is running does a call get the
    last of the money."""

    def __init__(self, cap):
        self.cap, self.spent, self.reserved = cap, 0.0, 0.0
        self.refused = 0
        self._cond = threading.Condition()

    def reserve(self, most):
        """`most` dollars, or what is left once nothing else is running, or None once the cap is reached."""
        with self._cond:
            while True:
                left = self.cap - self.spent - self.reserved
                if left >= most or (self.reserved < 1e-9 and left >= 0.01):
                    amount = min(most, left)
                    self.reserved += amount
                    return amount
                if self.reserved < 1e-9:
                    self.refused += 1
                    return None
                self._cond.wait()

    def settle(self, reserved, actual):
        with self._cond:
            self.reserved -= reserved
            self.spent += actual
            self._cond.notify_all()


def focus_of(meta):
    """("last_message",), ("trace",) or ("file", path) from a grader's focus."""
    focus = str(meta.get("focus", "last_message"))
    if focus.startswith("{"):
        fields = {k.strip(): v.strip() for k, v in (part.split(":", 1) for part in focus.strip("{} ").split(",") if ":" in part)}
        return ("file", fields.get("path", ""))
    return (focus,)


def material(focus, final, commands, project, transcript):
    """What the judge reads for one item, as plugin eval's focus would give it."""
    if focus[0] == "file":
        f = project / focus[1]
        return f"the file `{focus[1]}` after the run", (f.read_text(encoding="utf-8") if f.is_file() else "(no such file)")
    if focus[0] == "trace":
        return "the run's transcript", transcript
    listed = "\n".join(f"- {c}" for c in commands) or "(none)"
    return ("the run's final message, then the commands it executed",
            f"{final}\n\n--- Commands the run executed (from its transcript) ---\n{listed}")


RUN_JUDGE_SYSTEM = "You grade a coding run against checklist items. Reply only in the format asked for."

RUN_JUDGE_PROMPT = """Grade one coding run against each checklist item. Each item comes with the part of the run it reads.

{items}

Answer with one line per item, in this order and nothing else: `<item name>: PASS - <why, one sentence>` or
`<item name>: FAIL - <why, one sentence>`."""


def judge_prompt(items, final, commands, project, transcript):
    blocks = []
    for name, (meta, criteria) in items.items():
        what, text = material(focus_of(meta), final, commands, project, transcript)
        blocks.append(f"Item `{name}` reads {what}:\n<material>\n{text}\n</material>\nCriteria:\n{criteria}")
    return RUN_JUDGE_PROMPT.format(items="\n\n".join(blocks))


def majority(votes, names, calls=JUDGE_CALLS):
    """An item passes on more than half of `calls` votes (2 of 3; 1 of 1); a vote that never came counts as FAIL."""
    return {n: sum(v.get(n, False) for v in votes) * 2 > calls for n in names}


def votes_rule(calls):
    if calls == 1:
        return f"is judged by 1 judge call per run ({MODEL}, tool-free) and passes on that one vote"
    return f"is judged by {calls} judge calls per run ({MODEL}, tool-free) and passes on at least {calls // 2 + 1} of {calls} votes"


def judge_vote(prompt, names, ledger):
    """(verdicts, cost, error): verdicts None when the cap is reached; `error` says why a call failed (the caller
    drops that vote)."""
    budget = ledger.reserve(JUDGE_BUDGET_USD)
    if budget is None:
        return None, 0.0, None
    cmd = eval_cards.judge_command(RUN_JUDGE_SYSTEM)
    cmd[cmd.index("--max-budget-usd") + 1] = f"{budget:.2f}"
    cost, error = 0.0, None
    with tempfile.TemporaryDirectory(prefix="improve-judge-") as d:
        try:
            proc = subprocess.run(cmd, cwd=d, input=prompt, capture_output=True, text=True, encoding="utf-8",
                                  errors="replace", timeout=300)
            out = json.loads(proc.stdout)
            cost = out.get("total_cost_usd", 0.0)
            if proc.returncode or out.get("is_error"):
                error = (f"judge call failed: exit {proc.returncode}, {out.get('subtype', '')} "
                         f"{str(out.get('result', ''))[:100]}")
            verdicts = eval_cards.parse_items(out.get("result", ""), names)
        except (OSError, subprocess.SubprocessError, ValueError) as e:  # no judge executable, timeout, bad JSON
            verdicts, error = {n: False for n in names}, f"judge call failed: {e!r}"[:200]
    ledger.settle(budget, cost)
    return verdicts, cost, error


TIMED_OUT = "session timed out after"


def tree_digest(folder):
    """A hash of every file under `folder` (paths, contents, link targets; .git left out), never following a link."""
    import hashlib
    h = hashlib.sha256()
    for root, dirs, files in os.walk(folder):
        dirs[:] = sorted(d for d in dirs if d != ".git" or Path(root) != Path(folder))
        for name in sorted(files + [d for d in dirs if os.path.islink(os.path.join(root, d))]):
            path = Path(root) / name
            h.update(str(path.relative_to(folder)).encode("utf-8", "surrogateescape") + b"\0")
            if path.is_symlink():
                h.update(b"link:" + os.readlink(path).encode("utf-8", "surrogateescape"))
            elif path.is_file():
                h.update(path.read_bytes())
            h.update(b"\0")
    return h.hexdigest()


def rescore(row, required):
    """A saved row's score under `required`: a timeout that left no evidence (no transcript event, no change to the
    project) scores 0 whatever a judge said; otherwise the judge's verdicts gated by the hidden checks."""
    if str(row.get("error") or "").startswith(TIMED_OUT) and not row.get("evidence", bool(row.get("commands"))):
        return 0.0
    items, _ = gate(row["judged"], row["checks"], required)
    return sum(items.values()) / len(items) if items else 0.0


def driver_run(driver, case, arm_name, i, items, out, ledger, pause, session_budget=SESSION_BUDGET_USD,
               judge_calls=JUDGE_CALLS, session_timeout_s=None):
    """One run of one arm through a session driver: session, project copy, practice checks, judge votes. None if
    the cap was reached before it started."""
    meta, message = eval_cases.split_frontmatter(eval_cases.read(EVALS / "quality" / case / arm_name / "prompt.md"))
    paid = driver.__name__ == "claude_session"
    budget = ledger.reserve(session_budget) if paid else 0.0
    if budget is None:
        return None
    spent = 0.0
    try:  # the share goes back however setup or the session ends; judge votes reserve only after it is settled
        out = as_root(out)
        rel = f"runs/{arm_name}-{i}"
        keep = out.mkdir(rel)
        scaffold = EVALS / "quality" / case / arm_name / "scaffold.sh"
        sandbox = driver.new_sandbox(scaffold=scaffold)
        before = tree_digest(sandbox)
        extra = {"sandboxed_shell": True} if driver.__name__ == "claude_session" else {}
        if driver.__name__ == "opencode_session":
            beside = [p for p in sandbox.parent.iterdir() if p.name not in ("project", "home")]
            extra = {"allow_dirs": beside}
            if (sandbox.parent / "improve-data").is_dir():  # qs-cost-report seeds ../improve-data
                extra["improve_data_dir"] = sandbox.parent / "improve-data"
        opts = driver.Options(max_budget_usd=round(budget, 2), timeout_s=session_timeout_s or int(meta.get("timeout_seconds", 900)),
                              transcript=lambda text: out.write(f"{rel}/trace.jsonl", text), **extra)
        row = {"run": i, "error": None, "checks": {}, "commands": [], "cost": 0.0, "seconds": 0.0, "model": opts.model,
               "session_cost": 0.0, "judge_cost": 0.0, "judge_calls": judge_calls}
        started = True
        try:
            step = drivers.with_backoff(driver, driver.start, message, sandbox, opts, gate=pause,
                                        tries=RATE_LIMIT_TRIES)
            spent = step.cost_usd
            row.update(cost=step.cost_usd, session_cost=step.cost_usd, seconds=step.wall_s,
                       error="session error" if step.is_error else None)
            final = step.text
        except subprocess.TimeoutExpired:  # a slow model ran out of time: what it did so far is judged as the run
            row.update(seconds=opts.timeout_s, error=f"{TIMED_OUT} {opts.timeout_s} s")
            final = ""
        except Exception as e:  # a crashed or still rate-limited session scores 0 and the other runs go on
            row["error"], final, started = repr(e)[:300], "", False
    finally:
        ledger.settle(budget, spent)
    out.write(f"{rel}/final.txt", final)
    events = stream_events(keep / "trace.jsonl")
    calls = shell_calls(events)
    row["commands"], row["ran"] = [c["command"] for c in calls if executed(c)], ran(calls)
    changed = tree_digest(sandbox) != before
    row["checks"] = collect_project(sandbox, out, f"{rel}/project", case)
    driver.remove_sandbox(sandbox)
    names = list(items)
    row["evidence"] = bool(tool_uses(events) or transcript_text(events).strip() or changed)
    if str(row["error"] or "").startswith(TIMED_OUT) and not row["evidence"]:
        # nothing to judge: the untouched fixture passes some hidden checks, so a judge's PASS could earn points
        row["error"] += " with no evidence (no transcript event, no change to the project)"
        started = False
    prompt = judge_prompt(items, final, row["commands"], keep / "project", transcript_text(events))
    votes = []
    for _ in range(judge_calls if started else 0):  # nothing to judge when the session never ran: no paid judge call
        verdicts, cost, failed = judge_vote(prompt, names, ledger)
        if verdicts is None:
            row["error"] = row["error"] or "cost cap reached while judging"
            break
        row["cost"] += cost
        row["judge_cost"] += cost
        if failed:  # an errored call is no vote: the item needs 2 passing votes among the valid ones
            row["error"] = row["error"] or failed
            continue
        votes.append(verdicts)
    row["judged"] = majority(votes, names, judge_calls)  # before the hidden checks, so a corrected check can re-gate it
    row["items"], row["gated"] = gate(row["judged"], row["checks"], hidden_checks(case))
    row["score"] = sum(row["items"].values()) / len(names) if names else 0.0
    if unplanted(hidden_checks(case)) != hidden_checks(case):
        alt, _ = gate(row["judged"], row["checks"], unplanted(hidden_checks(case)))
        row["score_unplanted"] = sum(alt.values()) / len(names) if names else 0.0
    out.write(f"{rel}/row.json", json.dumps(row, indent=1, default=str))  # the session's and the judge's dollars apart
    return row


def run_driver(case, runs, cap, concurrency, out, agent="opencode", model=None, session_budget=SESSION_BUDGET_USD,
               judge_calls=JUDGE_CALLS, session_timeout_s=None):
    """Both arms through a session driver. Returns (rows, cost, partial)."""
    out = as_root(out)
    driver = drivers.load(agent)
    if model:
        driver.Options = functools.partial(driver.Options, model=model)
    items = eval_cases.graders(EVALS / "quality" / case / "raw")
    ledger, pause = Ledger(cap), drivers.Gate()
    jobs = [(a, i) for i in range(1, runs + 1) for a in ARMS]
    with ThreadPoolExecutor(max_workers=concurrency) as pool:
        done = list(pool.map(lambda job: driver_run(driver, case, job[0], job[1], items, out, ledger, pause,
                                                      session_budget, judge_calls, session_timeout_s), jobs))
    rows = {a: [r for (a2, _), r in zip(jobs, done) if a2 == a and r is not None] for a in ARMS}
    partial = any(r is None or r["error"] for r in done) or ledger.refused > 0
    return rows, ledger.spent, partial


THRESHOLD_EXIT = 1  # plugin eval's exit when a case scores under --threshold; 2 means its cost cap was hit


def run_plugin_eval(case, runs, cap, concurrency, out):
    """Both arms through claude plugin eval. Returns (rows, cost, partial, inner seconds, problems) or an error
    string."""
    out = as_root(out)
    out_dir = out.path
    cmd = plugin_eval_cmd(case, runs, cap, out_dir, concurrency)
    env = dict(os.environ, CLAUDE_CODE_EFFORT_LEVEL=EFFORT, MSYS_NO_PATHCONV="1")
    print("$ " + " ".join(cmd), flush=True)
    proc = subprocess.run([shutil.which("claude") or "claude"] + cmd[1:], cwd=REPO, env=env,
                          stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding="utf-8", errors="replace")
    out.write("plugin-eval.stderr.txt", proc.stderr)
    if not (out_dir / "result.json").exists():
        return f"plugin eval exited {proc.returncode} without a result:\n{proc.stderr[-2000:]}"
    result = json.loads((out_dir / "result.json").read_text(encoding="utf-8"))
    rows, cost = run_rows(result, case, out), total_cost(result)
    problems = []
    if proc.returncode not in (0, THRESHOLD_EXIT):
        problems.append(f"plugin eval exited {proc.returncode}" + (" (cost cap hit)" if proc.returncode == 2 else ""))
    if cost > cap:
        problems.append(f"cost ${cost:.2f} passed the ${cap:.2f} cap")
    partial = bool(result.get("partial")) or any(r["error"] for a in ARMS for r in rows[a]) or bool(problems)
    return rows, cost, partial, result.get("durationSeconds", 0), problems


def total_cost(result):
    """Agent runs plus judge calls. plugin eval's top-level costUsd counts only the agent runs (vague-summary on
    macOS: 3.70 of 6.72 USD), and its --max-cost-usd is checked before each run starts, so runs in flight and
    their judge calls can go past it."""
    return sum(run.get("costUsd", 0) + run.get("judgeCostUsd", 0)
               for c in result.get("cases", []) for runs in c.get("arms", {}).values() for run in runs)


def render(case, backend, rows, cmp, cost, partial, wall_s, runs, concurrency, items, inner_s=None, problems=(),
           judge_calls=JUDGE_CALLS):
    k = len(items)
    models = sorted({r.get("model", MODEL) for a in ARMS for r in rows[a]}) or [MODEL]
    effort = EFFORT if backend != "opencode" else "default"
    out = [f"Quality case `{case}` · backend **{backend}** · model {', '.join(models)} · effort {effort} · judge {MODEL} · "
           f"{runs} runs per arm · {judge_calls} judge call{'s' if judge_calls != 1 else ''} per run", ""]
    head = ("| arm | run | score | " + " | ".join(items) +
            " | commands | ran tests | ran bench | tests | bug fixed | dedupe fast | cost $ | time s |")
    out += [head, "|" + "---|" * (head.count("|") - 1)]
    for a in ARMS:
        for r in rows[a]:
            ch = r["checks"]
            gated = r.get("gated", {})
            marks = " | ".join("pass" if r["items"].get(n) else
                               ("fail (check: " + ", ".join(gated[n]) + ")" if n in gated else "fail") for n in items)
            tests = ch.get("tests_summary", "-") if ch else "-"
            did = r.get("ran") or {"tests": False, "bench": False}
            out.append(f"| {a} | {r['run']} | {r['score']:.2f} | {marks} | {len(r['commands'])} | "
                       f"{'yes' if did['tests'] else 'no'} | {'yes' if did['bench'] else 'no'} | {tests} | {ch.get('bug_fixed', '-')} | "
                       f"{ch.get('dedupe_fast', '-')} ({ch.get('dedupe_s', '-')} s) | {r['cost']:.2f} | {r['seconds']:.0f} |"
                       + (f" error: {r['error']}" if r["error"] else ""))
    out += ["", "| arm | scores | mean | range (spread) |", "|---|---|---|---|"]
    for a, s in (("raw", cmp.raw), ("improve", cmp.improve)):
        out.append(f"| {a} | {', '.join(f'{x:.2f}' for x in s.scores)} | {s.mean:.2f} | {s.range:.2f} "
                   f"({s.low:.2f} to {s.high:.2f}) |")
    if all("score_unplanted" in r for a in ARMS for r in rows[a]) and rows["raw"]:
        alt = compare([r["score_unplanted"] for r in rows["raw"]], [r["score_unplanted"] for r in rows["improve"]])
        out += ["", f"Second score, not the official one (tests_ok gate read as no_new_test_failures): raw "
                    f"{', '.join(f'{x:.2f}' for x in alt.raw.scores)}, improve "
                    f"{', '.join(f'{x:.2f}' for x in alt.improve.scores)}: **{alt.verdict}**."]
    bigger = abs(cmp.gap) > cmp.spread + 1e-9
    out += ["", f"Gap (improve minus raw): {cmp.gap:+.2f}. Spread (larger range): {cmp.spread:.2f}. "
                f"The gap is {'bigger' if bigger else 'not bigger'} than the spread: **{cmp.verdict}**.", "",
            f"Cost: ${cost:.2f} (list-price estimate, agent runs and judge). Wall time: {wall_s:.0f} s for the "
            f"whole command" + (f" ({inner_s:.0f} s inside plugin eval)" if inner_s is not None else "") +
            f". Partial (a run or judge call not started or failed, or the cap passed): {partial}"
            + (" (" + "; ".join(problems) + ")" if problems else "") + ".", "",
            EXPLAIN.format(k=k, step=1 / k if k else 0, votes_rule=votes_rule(judge_calls), n=runs, conc=concurrency,
                           backend_note=BACKEND_NOTES[backend][0], cost_note=BACKEND_NOTES[backend][1])]
    return "\n".join(out)


def build_parser():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("case", help="folder name under evals/quality/")
    parser.add_argument("--backend", choices=BACKENDS, default="opencode")
    parser.add_argument("--model", help="model for the sessions under test (driver backends; default: the driver's)")
    parser.add_argument("--runs", type=int, default=3)
    parser.add_argument("--judge-calls", type=int, choices=(1, JUDGE_CALLS), default=JUDGE_CALLS,
                        help="tool-free Opus calls per run (default 3, an item passes on 2 of 3; 1: on that one "
                             "vote). Driver backends only; plugin eval keeps its own judging")
    parser.add_argument("--session-timeout-s", type=int,
                        help="seconds each session may run, in place of the case's timeout_seconds (a slow local "
                             "model needs more); a session that runs out is judged on what it did")
    parser.add_argument("--max-cost-usd", type=float, default=30.0)
    parser.add_argument("--session-budget-usd", type=float, default=SESSION_BUDGET_USD,
                        help="most one paid session may spend, reserved from the cap while it runs (default "
                             f"{SESSION_BUDGET_USD}; a Haiku 5.5 run costs cents)")
    parser.add_argument("-j", "--concurrency", type=int, default=2,
                        help="runs at once (default 2: other workers share the free tier)")
    parser.add_argument("--out", help="report folder inside your home folder (default: "
                        "evals/results/quality-<case>-<backend>-<time>)")
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    problems = eval_cases.lint_quality(EVALS / "quality" / args.case)
    if problems:
        print("case does not follow the format:\n- " + "\n- ".join(problems))
        return 2
    if args.backend == "plugin-eval" and args.judge_calls != JUDGE_CALLS:
        print("--judge-calls is for the driver backends; plugin eval judges with its own votes")
        return 2
    items = sorted(eval_cases.graders(EVALS / "quality" / args.case / "raw"))
    out, refused = output_root.verified(args.out or EVALS / "results" /
                                        time.strftime(f"quality-{args.case}-{args.backend}-%Y%m%d-%H%M%S"))
    if refused:  # checked before any session starts
        print(refused)
        return 2
    out_dir = out.path
    began = time.monotonic()
    inner, problems = None, []
    if args.backend != "plugin-eval":
        print(f"{args.backend} · {len(ARMS)} arms x {args.runs} runs · cap ${args.max_cost_usd:.2f}", flush=True)
        rows, cost, partial = run_driver(args.case, args.runs, args.max_cost_usd, args.concurrency, out,
                                         agent=args.backend, model=args.model,
                                         session_budget=args.session_budget_usd, judge_calls=args.judge_calls,
                                         session_timeout_s=args.session_timeout_s)
    else:
        got = run_plugin_eval(args.case, args.runs, args.max_cost_usd, args.concurrency, out)
        if isinstance(got, str):
            print(got)
            return 1
        rows, cost, partial, inner, problems = got
    wall = time.monotonic() - began
    if not rows["raw"] or not rows["improve"]:
        print(f"an arm has no runs; see {out_dir}")
        return 1
    cmp = compare([r["score"] for r in rows["raw"]], [r["score"] for r in rows["improve"]])
    report = render(args.case, args.backend, rows, cmp, cost, partial, wall, args.runs, args.concurrency, items, inner,
                    problems, args.judge_calls)
    out.write("report.md", report + "\n")
    print(report)
    print(f"\nReport folder: {out_dir}")
    return 0 if not partial and all(not r["error"] for a in ARMS for r in rows[a]) else 1


if __name__ == "__main__":
    sys.exit(main())
