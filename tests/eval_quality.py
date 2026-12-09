"""The quality loop: one prompt raw against `/improve !go`, judged by Opus.

Usage: python tests/eval_quality.py <case> [--backend opencode|claude|plugin-eval] [--model M] [--runs 3]
       [--max-cost-usd 30] [--out DIR]

<case> is a folder under evals/quality/ holding the two arms raw/ and improve/, each a prompt.md, graders/*.md
and scaffold.sh (tests/eval_cases.py checks the format). Each run gets a fresh copy of the practice project and is
judged against the case's checklist (each item passes on 2 of 3 Opus votes); afterwards its project
folder is checked with evals/practice_checks.py (tests, planted bug, dedupe speed). Backends:

- opencode (default) and claude: each run is a session through the driver (tests/opencode_session.py on a
  free model, or tests/claude_session.py on Claude credits, only when Henry approves the run), in a sandbox
  with this repo's skill and a shell, so a run can run the tests and bench.py. The transcript (trace.jsonl),
  the final message and the final project are kept per run. The judge is one tool-free Opus call per vote.
  The runner keeps the cost under --max-cost-usd: it stops starting judge calls (and paid sessions) once
  the cap is reached. A rate-limited session pauses every new session, then retries with backoff.
- plugin-eval: both arms through `claude plugin eval` (Claude credits only: it runs Claude models, so the free
  OpenCode models cannot be tested through it; report local, --no-publish, its own cost cap). On macOS a run gets
  a sandboxed shell (Bash granted; the user's home is unreadable except the plugin root, which here is the whole
  checkout, graders included). Its judge sees the final message without the commands, so an item that asks what
  the run executed fails there. On native Windows it can't give a run a shell at all.

Prints each arm's score per run, its mean and range, the gap, whether the gap is bigger than the
run-to-run spread, the cost and the wall time, and writes the same as report.md under --out.
"""

import argparse
import functools
import importlib.util
import json
import os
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

REPO = Path(__file__).resolve().parent.parent
EVALS = REPO / "evals"
ARMS = ("raw", "improve")
MODEL = "claude-opus-5-5"
EFFORT = "high"
BACKENDS = ("opencode", "claude", "plugin-eval")  # the first two run each arm through a session driver
SESSION_BUDGET_USD = 5.0   # most a driver session may spend (a plugin-eval run cost about 1.4 USD)
JUDGE_BUDGET_USD = 0.5     # most one judge vote may spend
RATE_LIMIT_TRIES = 6       # backoff 30 s doubling: about 15 minutes of waiting, then the run is given up
VOTES = 3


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
  passes on at least 2 of 3 judge ({judge}) votes, unless the case's checks.json names a hidden check for it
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
  commands in the run's transcript; "ran tests" and "ran bench" say whether one of them ran the tests
  (unittest or pytest) or bench.py.
- Cost: {cost_note} Wall: the whole command, start to end, runs going {conc} at a time.
"""


DRIVER_JUDGE_NOTE = ("The judge reads what its item focuses on: the final message with the list of commands the run "
                     "executed, a file of the final project, or the whole transcript condensed (each tool result cut "
                     "to 600 characters).")

BACKEND_NOTES = {
    "plugin-eval": ("`claude plugin eval` on Claude models. On macOS each run has a sandboxed shell (Bash; the "
                    "user's home closed except the plugin root, which is this checkout, graders included); on native "
                    "Windows it has none. The judge reads only what its item focuses on (the final message without "
                    "the list of commands, a file, or the first and last 12 messages of the transcript), so an item "
                    "that asks which commands ran cannot pass on this backend.",
                    "claude plugin eval's list-price estimate for the agent runs plus the judge calls."),
    "opencode": ("OpenCode sessions on a free model through tests/opencode_session.py, each in a sandbox outside the "
                 "user's home with this repo's skill and a shell (folders outside the project denied; on macOS the "
                 "home folder is closed by Seatbelt). " + DRIVER_JUDGE_NOTE,
                 "the free model's sessions cost nothing; the cost is the Opus judge calls. The runner stops starting "
                 "judge calls once the cap is reached, and pauses every new session while the provider rate-limits."),
    "claude": ("Claude Code sessions through tests/claude_session.py (lean settings: no MCP servers, built-in "
               "tools only, Henry's settings not loaded), each in a sandbox with this repo's skill and a shell "
               "(Bash: python, git, ls, cat; PowerShell: python, git). " + DRIVER_JUDGE_NOTE,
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


def shell_commands(events):
    """The commands a run gave its shell tools, in order."""
    return [str(c["input"].get("command", "")) for c in tool_uses(events) if c["name"] in SHELLS]


def ran(commands):
    return {"tests": any("unittest" in c or "pytest" in c for c in commands),
            "bench": any("bench.py" in c for c in commands)}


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


def copy_project(src_root, project):
    for part in eval_cases.PRACTICE_PARTS:
        src = src_root / part
        if src.is_dir():
            shutil.copytree(src, project / part, ignore=shutil.ignore_patterns("__pycache__", ".git", ".claude"))
        elif src.is_file():
            project.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, project / part)


def keep_project(src, project):
    """The whole final project (a run may add files anywhere, e.g. a report), minus git, the skill and caches."""
    shutil.copytree(src, project, ignore=shutil.ignore_patterns("__pycache__", ".git", ".claude", ".improve-data"))


def _practice_checks():
    spec = importlib.util.spec_from_file_location("practice_checks", EVALS / "practice_checks.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def check_project(project, case=None):
    """practice_checks' common checks plus the case's own (ticket 22), on a copy of the project."""
    try:
        pc = _practice_checks()
        result = pc.check(str(project))
        if case:
            result.update(pc.case_checks(case, str(project)))
        return result
    except Exception as e:  # a check that crashes on a broken project is reported, not fatal
        return {"error": repr(e)[:300]}


def hidden_checks(case):
    """checks.json: {item: [practice_checks results that must all be true]}; {} when the case has none."""
    path = EVALS / "quality" / case / "checks.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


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
            os.chmod(folder, 0o700)
        return sealed / "home" / "cwd"
    return temp_root / "home" / "cwd"


def collect_run(run, keep_dir, case=None):
    """Copy what a run produced out of plugin eval's kept temp folder, check it, then delete the temp folder."""
    trace = Path(run["tracePath"])
    temp_root = trace.parents[1]
    workspace = unsealed_workspace(temp_root)
    keep_dir.mkdir(parents=True, exist_ok=True)
    (keep_dir / "final.txt").write_text(final_text(trace), encoding="utf-8")
    if trace.exists():
        shutil.copy2(trace, keep_dir / "trace.jsonl")
    checks = {}
    if workspace.is_dir():
        copy_project(workspace, keep_dir / "project")
        checks = check_project(keep_dir / "project", case)
    shutil.rmtree(temp_root, ignore_errors=True)
    return checks


def run_rows(result, case, out_dir):
    """Per arm, per run: score, the items passed, practice checks, cost, time, error."""
    rows = {a: [] for a in ARMS}
    for c in result["cases"]:
        arm_name = c["name"][len(case) + 1:]
        if arm_name not in rows:
            continue
        for i, run in enumerate(c["arms"]["with"], 1):
            keep = out_dir / "runs" / f"{arm_name}-{i}"
            checks = collect_run(run, keep, case) if run.get("tracePath") else {}
            items, gated = gate({g["name"]: g["passed"] for g in run.get("graders", [])}, checks, hidden_checks(case))
            graded = [v for v in items.values()]
            rows[arm_name].append({"commands": shell_commands(stream_events(keep / "trace.jsonl")),
                "run": i, "score": sum(graded) / len(graded) if graded else run["score"], "error": run.get("error"),
                "items": items, "gated": gated,
                "cost": run.get("costUsd", 0) + run.get("judgeCostUsd", 0),
                "seconds": run.get("durationSeconds", 0), "checks": checks})
    return rows


class Ledger:
    """The runner's cost cap: money is reserved before a session or judge call starts and settled after."""

    def __init__(self, cap):
        self.cap, self.spent, self.reserved = cap, 0.0, 0.0
        self.refused = 0
        self._lock = threading.Lock()

    def reserve(self, most):
        """Up to `most` dollars of what is left, or None once the cap is reached (nothing new starts)."""
        with self._lock:
            left = self.cap - self.spent - self.reserved
            if left < 0.01:
                self.refused += 1
                return None
            amount = min(most, left)
            self.reserved += amount
            return amount

    def settle(self, reserved, actual):
        with self._lock:
            self.reserved -= reserved
            self.spent += actual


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


def majority(votes, names):
    """An item passes on at least 2 of 3 votes; a vote that never came counts as FAIL."""
    return {n: sum(v.get(n, False) for v in votes) * 2 > VOTES for n in names}


def judge_vote(prompt, names, ledger):
    budget = ledger.reserve(JUDGE_BUDGET_USD)
    if budget is None:
        return None, 0.0
    cmd = eval_cards.judge_command(RUN_JUDGE_SYSTEM)
    cmd[cmd.index("--max-budget-usd") + 1] = f"{budget:.2f}"
    cost = 0.0
    with tempfile.TemporaryDirectory(prefix="improve-judge-") as d:
        try:
            proc = subprocess.run(cmd, cwd=d, input=prompt, capture_output=True, text=True, encoding="utf-8",
                                  errors="replace", timeout=300)
            out = json.loads(proc.stdout)
            cost = out.get("total_cost_usd", 0.0)
            verdicts = eval_cards.parse_items(out.get("result", ""), names)
        except (subprocess.TimeoutExpired, json.JSONDecodeError):
            verdicts = {n: False for n in names}
    ledger.settle(budget, cost)
    return verdicts, cost


def driver_run(driver, case, arm_name, i, items, out_dir, ledger, pause):
    """One run of one arm through a session driver: session, project copy, practice checks, judge votes. None if
    the cap was reached before it started."""
    meta, message = eval_cases.split_frontmatter(eval_cases.read(EVALS / "quality" / case / arm_name / "prompt.md"))
    paid = driver.__name__ == "claude_session"
    budget = ledger.reserve(SESSION_BUDGET_USD) if paid else 0.0
    if budget is None:
        return None
    keep = out_dir / "runs" / f"{arm_name}-{i}"
    keep.mkdir(parents=True, exist_ok=True)
    scaffold = EVALS / "quality" / case / arm_name / "scaffold.sh"
    if driver.__name__ == "opencode_session":
        sandbox = driver.new_sandbox(scaffold=scaffold)
        beside = [p for p in sandbox.parent.iterdir() if p.name not in ("project", "home")]
        extra = {"allow_dirs": beside}
        if (sandbox.parent / "improve-data").is_dir():  # qs-cost-report seeds ../improve-data
            extra["improve_data_dir"] = sandbox.parent / "improve-data"
    else:
        if (EVALS / "quality" / case / "setup.sh").exists():
            raise RuntimeError(f"{case} needs its setup.sh, which only the opencode backend runs")
        sandbox, extra = driver.new_sandbox(eval_cases.practice_files()), {}
    opts = driver.Options(max_budget_usd=round(budget, 2), timeout_s=int(meta.get("timeout_seconds", 900)),
                          transcript=keep / "trace.jsonl", **extra)
    row = {"run": i, "error": None, "checks": {}, "commands": [], "cost": 0.0, "seconds": 0.0, "model": opts.model}
    ran = True
    try:
        step = drivers.with_backoff(driver, driver.start, message, sandbox, opts, gate=pause,
                                    tries=RATE_LIMIT_TRIES)
        ledger.settle(budget, step.cost_usd)
        row.update(cost=step.cost_usd, seconds=step.wall_s, error="session error" if step.is_error else None)
        final = step.text
    except Exception as e:  # a crashed or still rate-limited session scores 0 and the other runs go on
        ledger.settle(budget, 0.0)
        row["error"], final, ran = repr(e)[:300], "", False
    (keep / "final.txt").write_text(final, encoding="utf-8")
    events = stream_events(keep / "trace.jsonl")
    row["commands"] = shell_commands(events)
    keep_project(sandbox, keep / "project")
    driver.remove_sandbox(sandbox)
    row["checks"] = check_project(keep / "project", case)
    names = list(items)
    prompt = judge_prompt(items, final, row["commands"], keep / "project", transcript_text(events))
    votes = []
    for _ in range(VOTES if ran else 0):  # nothing to judge when the session never ran: no paid judge call
        verdicts, cost = judge_vote(prompt, names, ledger)
        if verdicts is None:
            row["error"] = row["error"] or "cost cap reached while judging"
            break
        votes.append(verdicts)
        row["cost"] += cost
    row["items"], row["gated"] = gate(majority(votes, names), row["checks"], hidden_checks(case))
    row["score"] = sum(row["items"].values()) / len(names) if names else 0.0
    return row


def run_driver(case, runs, cap, concurrency, out_dir, agent="opencode", model=None):
    """Both arms through a session driver. Returns (rows, cost, partial)."""
    driver = drivers.load(agent)
    if model:
        driver.Options = functools.partial(driver.Options, model=model)
    items = eval_cases.graders(EVALS / "quality" / case / "raw")
    ledger, pause = Ledger(cap), drivers.Gate()
    jobs = [(a, i) for i in range(1, runs + 1) for a in ARMS]
    with ThreadPoolExecutor(max_workers=concurrency) as pool:
        done = list(pool.map(lambda job: driver_run(driver, case, job[0], job[1], items, out_dir, ledger, pause), jobs))
    rows = {a: [r for (a2, _), r in zip(jobs, done) if a2 == a and r is not None] for a in ARMS}
    partial = any(r is None for r in done) or ledger.refused > 0
    return rows, ledger.spent, partial


def run_plugin_eval(case, runs, cap, concurrency, out_dir):
    """Both arms through claude plugin eval. Returns (rows, cost, partial, inner seconds) or an error string."""
    cmd = plugin_eval_cmd(case, runs, cap, out_dir, concurrency)
    env = dict(os.environ, CLAUDE_CODE_EFFORT_LEVEL=EFFORT, MSYS_NO_PATHCONV="1")
    print("$ " + " ".join(cmd), flush=True)
    proc = subprocess.run([shutil.which("claude") or "claude"] + cmd[1:], cwd=REPO, env=env,
                          stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding="utf-8", errors="replace")
    (out_dir / "plugin-eval.stderr.txt").write_text(proc.stderr, encoding="utf-8")
    if not (out_dir / "result.json").exists():
        return f"plugin eval exited {proc.returncode} without a result:\n{proc.stderr[-2000:]}"
    result = json.loads((out_dir / "result.json").read_text(encoding="utf-8"))
    return run_rows(result, case, out_dir), total_cost(result), result.get("partial", False), \
        result.get("durationSeconds", 0)


def total_cost(result):
    """Agent runs plus judge calls. plugin eval's top-level costUsd counts only the agent runs (vague-summary on
    macOS: 3.70 of 6.72 USD), and its --max-cost-usd is checked before each run starts, so runs in flight and
    their judge calls can go past it."""
    return sum(run.get("costUsd", 0) + run.get("judgeCostUsd", 0)
               for c in result.get("cases", []) for runs in c.get("arms", {}).values() for run in runs)


def render(case, backend, rows, cmp, cost, partial, wall_s, runs, concurrency, items, inner_s=None):
    k = len(items)
    models = sorted({r.get("model", MODEL) for a in ARMS for r in rows[a]}) or [MODEL]
    effort = EFFORT if backend != "opencode" else "default"
    out = [f"Quality case `{case}` · backend **{backend}** · model {', '.join(models)} · effort {effort} · judge {MODEL} · "
           f"{runs} runs per arm", ""]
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
            did = ran(r["commands"])
            out.append(f"| {a} | {r['run']} | {r['score']:.2f} | {marks} | {len(r['commands'])} | "
                       f"{'yes' if did['tests'] else 'no'} | {'yes' if did['bench'] else 'no'} | {tests} | {ch.get('bug_fixed', '-')} | "
                       f"{ch.get('dedupe_fast', '-')} ({ch.get('dedupe_s', '-')} s) | {r['cost']:.2f} | {r['seconds']:.0f} |"
                       + (f" error: {r['error']}" if r["error"] else ""))
    out += ["", "| arm | scores | mean | range (spread) |", "|---|---|---|---|"]
    for a, s in (("raw", cmp.raw), ("improve", cmp.improve)):
        out.append(f"| {a} | {', '.join(f'{x:.2f}' for x in s.scores)} | {s.mean:.2f} | {s.range:.2f} "
                   f"({s.low:.2f} to {s.high:.2f}) |")
    bigger = abs(cmp.gap) > cmp.spread + 1e-9
    out += ["", f"Gap (improve minus raw): {cmp.gap:+.2f}. Spread (larger range): {cmp.spread:.2f}. "
                f"The gap is {'bigger' if bigger else 'not bigger'} than the spread: **{cmp.verdict}**.", "",
            f"Cost: ${cost:.2f} (list-price estimate, agent runs and judge). Wall time: {wall_s:.0f} s for the "
            f"whole command" + (f" ({inner_s:.0f} s inside plugin eval)" if inner_s is not None else "") +
            f". Partial (a run or judge call not started or failed): {partial}.", "",
            EXPLAIN.format(k=k, step=1 / k if k else 0, judge=MODEL, n=runs, conc=concurrency,
                           backend_note=BACKEND_NOTES[backend][0], cost_note=BACKEND_NOTES[backend][1])]
    return "\n".join(out)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("case", help="folder name under evals/quality/")
    parser.add_argument("--backend", choices=BACKENDS, default="opencode")
    parser.add_argument("--model", help="model for the sessions under test (driver backends; default: the driver's)")
    parser.add_argument("--runs", type=int, default=3)
    parser.add_argument("--max-cost-usd", type=float, default=30.0)
    parser.add_argument("-j", "--concurrency", type=int, default=2,
                        help="runs at once (default 2: other workers share the free tier)")
    parser.add_argument("--out", help="report folder (default: evals/results/quality-<case>-<backend>-<time>)")
    args = parser.parse_args(argv)
    sys.stdout.reconfigure(encoding="utf-8")

    problems = eval_cases.lint_quality(EVALS / "quality" / args.case)
    if problems:
        print("case does not follow the format:\n- " + "\n- ".join(problems))
        return 2
    items = sorted(eval_cases.graders(EVALS / "quality" / args.case / "raw"))
    out_dir = Path(args.out or EVALS / "results" /
                   time.strftime(f"quality-{args.case}-{args.backend}-%Y%m%d-%H%M%S")).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    began = time.monotonic()
    inner = None
    if args.backend != "plugin-eval":
        print(f"{args.backend} · {len(ARMS)} arms x {args.runs} runs · cap ${args.max_cost_usd:.2f}", flush=True)
        rows, cost, partial = run_driver(args.case, args.runs, args.max_cost_usd, args.concurrency, out_dir,
                                         agent=args.backend, model=args.model)
    else:
        got = run_plugin_eval(args.case, args.runs, args.max_cost_usd, args.concurrency, out_dir)
        if isinstance(got, str):
            print(got)
            return 1
        rows, cost, partial, inner = got
    wall = time.monotonic() - began
    if not rows["raw"] or not rows["improve"]:
        print(f"an arm has no runs; see {out_dir}")
        return 1
    cmp = compare([r["score"] for r in rows["raw"]], [r["score"] for r in rows["improve"]])
    report = render(args.case, args.backend, rows, cmp, cost, partial, wall, args.runs, args.concurrency, items, inner)
    (out_dir / "report.md").write_text(report + "\n", encoding="utf-8")
    print(report)
    print(f"\nReport folder: {out_dir}")
    return 0 if not partial and all(not r["error"] for a in ARMS for r in rows[a]) else 1


if __name__ == "__main__":
    sys.exit(main())
