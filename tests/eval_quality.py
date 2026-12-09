"""The quality loop: one prompt raw against `/improve !go`, judged by Opus (costs money).

Usage: python tests/eval_quality.py <case> [--runs 3] [--max-cost-usd 30] [--out DIR]

<case> is a folder under evals/quality/ holding the two arms raw/ and improve/ (see
C:/tmp/improve-v1/notes/eval-case-format.md). Both arms run through `claude plugin eval`, each run in a
fresh copy of the practice project, judged against the case's checklist; the report is local
(--no-publish) and the suite has a cost ceiling. Afterwards each run's project folder is copied out
and checked with evals/practice_checks.py (tests, planted bug, dedupe speed).

Prints each arm's score per run, its mean and range, the gap, whether the gap is bigger than the
run-to-run spread, the cost and the wall time, and writes the same as report.md under --out.
"""

import argparse
import json
import os
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

import eval_cases

REPO = Path(__file__).resolve().parent.parent
EVALS = REPO / "evals"
ARMS = ("raw", "improve")
MODEL = "claude-opus-5-5"
EFFORT = "high"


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
- Score of a run: the share of the case's {k} checklist items the judge ({judge}) passed. Each item is one
  `llm` grader; it passes on at least 2 of 3 judge votes. So a run's score moves in steps of 1/{k}, and one
  item flipping between runs moves it by {step:.2f}.
- Mean and range of an arm: over its {n} runs, each in a fresh session and a fresh copy of the practice project.
  The range (highest minus lowest run) is the run-to-run spread of that arm. With {n} runs it is a crude
  measure: it can't tell a 1-in-10 bad run from none, and it grows with more runs. It is used because it is
  the plainest number that shows the overlap.
- Gap: improve mean minus raw mean. Spread: the larger of the two ranges. The gap counts only if it is wider
  than the spread, that is, the arms' means differ by more than the largest swing seen between runs of
  either arm. Otherwise it is a tie (spec: "a gap inside the run-to-run spread is a tie"). A tie
  means the difference was not shown, not that the arms are equal.
- Limits: the runs have no shell on this machine (native Windows has no sandbox backend for plugin eval),
  so neither arm can run tests or the program; the checklist and the practice checks read the result.
  The judge reads only what its item focuses on (the final message, a file, or the first and last 12
  messages of the transcript). The score covers only the checklist; the practice-check columns (visible
  tests, planted bug really fixed, dedupe under 0.1 s on 20 000 orders) are reported, not scored.
- Cost: claude plugin eval's list-price estimate for the agent runs plus the judge calls. Wall: the whole
  command, start to end, runs going {conc} at a time.
"""


def plugin_eval_cmd(case, runs, max_cost, out_dir, concurrency, model=MODEL, judge=MODEL):
    return ["claude", "plugin", "eval", str(REPO), "--tag", "quality", "--case", f"{case}-*",
            "--runs", str(runs), "--ablation", "none", "--model", model, "--judge-model", judge,
            "--no-publish", "--max-cost-usd", str(max_cost), "--trust-plugin", "--scaffold", "--keep-temp",
            "--allow-tools", "Edit", "Write", "--disallow-tools", "Agent", "-j", str(concurrency), "--threshold", "0",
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


def collect_run(run, keep_dir):
    """Copy what a run produced out of plugin eval's kept temp folder, check it, then delete the temp folder."""
    trace = Path(run["tracePath"])
    temp_root, workspace = trace.parents[1], trace.parents[1] / "home" / "cwd"
    keep_dir.mkdir(parents=True, exist_ok=True)
    (keep_dir / "final.txt").write_text(final_text(trace), encoding="utf-8")
    if trace.exists():
        shutil.copy2(trace, keep_dir / "trace.jsonl")
    checks = {}
    if workspace.is_dir():
        project = keep_dir / "project"
        for part in eval_cases.PRACTICE_PARTS:
            src = workspace / part
            if src.is_dir():
                shutil.copytree(src, project / part, ignore=shutil.ignore_patterns("__pycache__", ".git", ".claude"))
            elif src.is_file():
                project.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src, project / part)
        proc = subprocess.run([sys.executable, str(EVALS / "practice_checks.py"), str(project)],
                              capture_output=True, text=True, timeout=600)
        checks = json.loads(proc.stdout) if proc.returncode == 0 else {"error": proc.stderr[-300:]}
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
            checks = collect_run(run, out_dir / "runs" / f"{arm_name}-{i}") if run.get("tracePath") else {}
            rows[arm_name].append({
                "run": i, "score": run["score"], "error": run.get("error"),
                "items": {g["name"]: g["passed"] for g in run.get("graders", [])},
                "cost": run.get("costUsd", 0) + run.get("judgeCostUsd", 0),
                "seconds": run.get("durationSeconds", 0), "checks": checks})
    return rows


def render(case, rows, cmp, result, wall_s, runs, concurrency, items):
    k = len(items)
    out = [f"Quality case `{case}` · model {MODEL} · effort {EFFORT} · judge {MODEL} · {runs} runs per arm", ""]
    head = "| arm | run | score | " + " | ".join(items) + " | tests | bug fixed | dedupe fast | cost $ | time s |"
    out += [head, "|" + "---|" * (head.count("|") - 1)]
    for a in ARMS:
        for r in rows[a]:
            ch = r["checks"]
            marks = " | ".join("pass" if r["items"].get(n) else "fail" for n in items)
            tests = ch.get("tests_summary", "-") if ch else "-"
            out.append(f"| {a} | {r['run']} | {r['score']:.2f} | {marks} | {tests} | {ch.get('bug_fixed', '-')} | "
                       f"{ch.get('dedupe_fast', '-')} ({ch.get('dedupe_s', '-')} s) | {r['cost']:.2f} | {r['seconds']:.0f} |"
                       + (f" error: {r['error']}" if r["error"] else ""))
    out += ["", "| arm | scores | mean | range (spread) |", "|---|---|---|---|"]
    for a, s in (("raw", cmp.raw), ("improve", cmp.improve)):
        out.append(f"| {a} | {', '.join(f'{x:.2f}' for x in s.scores)} | {s.mean:.2f} | {s.range:.2f} "
                   f"({s.low:.2f} to {s.high:.2f}) |")
    bigger = abs(cmp.gap) > cmp.spread + 1e-9
    out += ["", f"Gap (improve minus raw): {cmp.gap:+.2f}. Spread (larger range): {cmp.spread:.2f}. "
                f"The gap is {'bigger' if bigger else 'not bigger'} than the spread: **{cmp.verdict}**.", "",
            f"Cost: ${result.get('costUsd', 0):.2f} (list-price estimate, agent runs and judge). "
            f"Wall time: {wall_s:.0f} s for the whole command ({result.get('durationSeconds', 0):.0f} s inside "
            f"plugin eval). Partial: {result.get('partial', False)}.", "",
            EXPLAIN.format(k=k, step=1 / k if k else 0, judge=MODEL, n=runs, conc=concurrency)]
    return "\n".join(out)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("case", help="folder name under evals/quality/")
    parser.add_argument("--runs", type=int, default=3)
    parser.add_argument("--max-cost-usd", type=float, default=30.0)
    parser.add_argument("-j", "--concurrency", type=int, default=6)
    parser.add_argument("--out", help="report folder (default: evals/results/quality-<case>-<time>)")
    args = parser.parse_args(argv)
    sys.stdout.reconfigure(encoding="utf-8")

    problems = eval_cases.lint_quality(EVALS / "quality" / args.case)
    if problems:
        print("case does not follow the format:\n- " + "\n- ".join(problems))
        return 2
    items = sorted(eval_cases.graders(EVALS / "quality" / args.case / "raw"))
    out_dir = Path(args.out or EVALS / "results" / time.strftime(f"quality-{args.case}-%Y%m%d-%H%M%S")).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    cmd = plugin_eval_cmd(args.case, args.runs, args.max_cost_usd, out_dir, args.concurrency)
    env = dict(os.environ, CLAUDE_CODE_EFFORT_LEVEL=EFFORT, MSYS_NO_PATHCONV="1")
    print("$ " + " ".join(cmd), flush=True)
    began = time.monotonic()
    proc = subprocess.run([shutil.which("claude") or "claude"] + cmd[1:], cwd=REPO, env=env,
                          stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding="utf-8", errors="replace")
    wall = time.monotonic() - began
    (out_dir / "plugin-eval.stderr.txt").write_text(proc.stderr, encoding="utf-8")
    if not (out_dir / "result.json").exists():
        print(f"plugin eval exited {proc.returncode} without a result:\n{proc.stderr[-2000:]}")
        return 1
    result = json.loads((out_dir / "result.json").read_text(encoding="utf-8"))
    rows = run_rows(result, args.case, out_dir)
    if not rows["raw"] or not rows["improve"]:
        print(f"an arm has no runs (plugin eval exit {proc.returncode}); see {out_dir}")
        return 1
    cmp = compare([r["score"] for r in rows["raw"]], [r["score"] for r in rows["improve"]])
    report = render(args.case, rows, cmp, result, wall, args.runs, args.concurrency, items)
    (out_dir / "report.md").write_text(report + "\n", encoding="utf-8")
    print(report)
    print(f"\nReport folder: {out_dir}")
    return 0 if not result.get("partial") and all(not r["error"] for a in ARMS for r in rows[a]) else 1


if __name__ == "__main__":
    sys.exit(main())
