"""The card-set runner: every labelled card case N times, checked and judged (costs money).

Usage: python tests/eval_cards.py [CASES_DIR] [--runs 3] [--only NAME ...] [--agent claude|codex] [-j 6] [--out DIR]

CASES_DIR (default evals/cards) holds one folder per case (C:/tmp/improve-v1/notes/eval-case-format.md).
For each case and run: a fresh sandbox with the practice project and this repo's skill, the case's
`/improve ...` message through the driver, the card through tests/check_card.py with the case's
expect.json, and each judge item (graders/*.md of type llm) put to Opus, passing on 2 of 3 votes.

Prints an accuracy table (case x run: expected shape against the card's, the checker's failed rules,
the judge items) with totals, the cost and the time, and writes it to --out. Exits 1 if any card fails.
"""

import argparse
import importlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from argparse import Namespace
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

import check_card
import eval_cases

REPO = Path(__file__).resolve().parent.parent
JUDGE_MODEL = "claude-opus-5-5"
JUDGE_VOTES = 3

HEADER_SHAPE = re.compile(r"^/improve · [^·\n]*?\((\d{1,2})\)", re.MULTILINE)


def card_shape(text):
    """The shape number in the card header's first field, or None when no card came back."""
    m = HEADER_SHAPE.search(text or "")
    return int(m.group(1)) if m else None


def checker_args(expect):
    """expect.json as the namespace check_card's rules read (args.shape, args.runner_up, args.parts, ...)."""
    return Namespace(**expect)


def parse_verdict(text):
    first = (text or "").strip().split(None, 1)
    return bool(first) and first[0].strip(".:*-").upper() == "PASS"


def majority(votes):
    return sum(votes) * 2 > len(votes)


JUDGE_PROMPT = """You are grading one review card produced by a prompt-rewriting tool, against one checklist item.

Checklist item:
{criteria}

The card:
<card>
{card}
</card>

Answer with PASS or FAIL as the first word, then one sentence saying why."""


def judge_vote(criteria, card):
    """One Opus vote, in an empty folder with no tools, skills or user settings. Returns (passed, cost).
    The prompt goes on stdin (see claude_session.command: cmd.exe cuts a multi-line argument)."""
    with tempfile.TemporaryDirectory(prefix="improve-judge-") as d:
        try:
            proc = subprocess.run(
                [shutil.which("claude") or "claude", "-p",
                 "--model", JUDGE_MODEL, "--tools", "", "--setting-sources", "project", "--disable-slash-commands",
                 "--no-session-persistence", "--output-format", "json", "--max-budget-usd", "0.5"],
                cwd=d, input=JUDGE_PROMPT.format(criteria=criteria, card=card), capture_output=True, text=True,
                encoding="utf-8", errors="replace", timeout=300)
        except subprocess.TimeoutExpired:  # a vote that never came back counts as a FAIL, like an unclear one
            return False, 0.0
    try:
        out = json.loads(proc.stdout)
    except json.JSONDecodeError:
        return False, 0.0
    return parse_verdict(out.get("result", "")), out.get("total_cost_usd", 0.0)


def judge(items, card, votes=JUDGE_VOTES):
    """{item: passed} with each item decided by a majority of votes, and the judge cost."""
    verdicts, cost = {}, 0.0
    for name, criteria in items.items():
        results = [judge_vote(criteria, card) for _ in range(votes)]
        verdicts[name] = majority([ok for ok, _ in results])
        cost += sum(c for _, c in results)
    return verdicts, cost


@dataclass
class CardResult:
    case: str
    run: int
    expected_shape: int
    actual_shape: object
    failed_rules: list
    judge: dict
    wall_s: float
    tokens: int
    cost_usd: float
    card: str
    error: str = ""
    judge_cost_usd: float = 0.0

    @property
    def passed(self):
        return not self.error and not self.failed_rules and all(self.judge.values())


def run_one(driver, case, run, practice):
    sandbox = driver.new_sandbox(practice)
    try:
        step = driver.start(case.message, sandbox)
    except Exception as e:  # a crashed session is a failed card; keep the others
        driver.remove_sandbox(sandbox)
        return CardResult(case.name, run, case.expect["shape"], None, ["session"], {}, 0.0, 0, 0.0, "", repr(e))
    driver.remove_sandbox(sandbox)
    card = step.text
    failed = [name for name, detail in check_card.check(card, checker_args(case.expect)) if detail is not None]
    verdicts, judge_cost = judge(case.judge_items, card) if case.judge_items else ({}, 0.0)
    return CardResult(case.name, run, case.expect["shape"], card_shape(card), failed, verdicts, step.wall_s,
                      step.tokens, step.cost_usd, card, judge_cost_usd=judge_cost)


def totals(results):
    n = len(results)
    items = [v for r in results for v in r.judge.values()]
    return {
        "shape": (sum(r.actual_shape == r.expected_shape for r in results), n),
        "checker": (sum(not r.failed_rules and not r.error for r in results), n),
        "judge": (sum(items), len(items)),
        "cards": (sum(r.passed for r in results), n),
    }


def render(results):
    lines = ["| case | run | expected shape | card's shape | checker | judge | time s | tokens |",
             "|---|---|---|---|---|---|---|---|"]
    for r in sorted(results, key=lambda r: (r.case, r.run)):
        checker = "PASS" if not r.failed_rules else "FAIL " + ", ".join(r.failed_rules)
        judged = ", ".join(f"{k} {'pass' if v else 'fail'}" for k, v in r.judge.items()) or "-"
        lines.append(f"| {r.case} | {r.run} | {r.expected_shape} | {r.actual_shape if r.actual_shape else 'no card'}"
                     f" | {checker} | {judged} | {r.wall_s:.0f} | {r.tokens} |")
    t = totals(results)
    lines.append("")
    lines.append("Totals: " + " · ".join(f"{label} {a}/{b}" for label, (a, b) in
                                         (("shape", t["shape"]), ("checker", t["checker"]),
                                          ("judge items", t["judge"]), ("cards passing", t["cards"]))))
    return "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("cases_dir", nargs="?", default=str(REPO / "evals" / "cards"))
    parser.add_argument("--runs", type=int, default=3)
    parser.add_argument("--only", nargs="*", help="case folder names")
    parser.add_argument("--agent", choices=["claude", "codex"], default="claude")
    parser.add_argument("-j", "--concurrency", type=int, default=6)
    parser.add_argument("--out", help="report folder (default: evals/results/cards-<time>)")
    args = parser.parse_args(argv)
    sys.stdout.reconfigure(encoding="utf-8")

    driver = importlib.import_module("claude_session" if args.agent == "claude" else "codex_session")
    folders = sorted(p for p in Path(args.cases_dir).iterdir() if p.is_dir() and (p / "prompt.md").exists())
    if args.only:
        folders = [p for p in folders if p.name in args.only]
    problems = [m for p in folders for m in eval_cases.lint_card(p)]
    if problems:
        print("cases do not follow the format:\n- " + "\n- ".join(problems))
        return 2
    cases = [eval_cases.load_card(p) for p in folders]
    practice = eval_cases.practice_files()
    opts = driver.Options()
    print(f"{args.agent} · model {opts.model} · effort {opts.effort} · judge {JUDGE_MODEL} ({JUDGE_VOTES} votes) · "
          f"{len(cases)} cases x {args.runs} runs", flush=True)
    began = time.monotonic()
    jobs = [(c, run) for c in cases for run in range(1, args.runs + 1)]
    with ThreadPoolExecutor(max_workers=args.concurrency) as pool:
        results = list(pool.map(lambda job: run_one(driver, job[0], job[1], practice), jobs))
    wall = time.monotonic() - began

    out_dir = Path(args.out or REPO / "evals" / "results" / time.strftime("cards-%Y%m%d-%H%M%S")).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    for r in results:
        (out_dir / f"{r.case}-run{r.run}.txt").write_text(r.card or r.error, encoding="utf-8")
    cost = sum(r.cost_usd + r.judge_cost_usd for r in results)
    report = (render(results) + f"\n\nCost: ${cost:.2f} (cards ${sum(r.cost_usd for r in results):.2f}, judge "
              f"${sum(r.judge_cost_usd for r in results):.2f}). Wall time: {wall:.0f} s, {args.concurrency} at a time.")
    for r in results:
        if r.error:
            report += f"\n{r.case} run {r.run} error: {r.error[:300]}"
    (out_dir / "report.md").write_text(report + "\n", encoding="utf-8")
    print(report)
    print(f"\nCards and report: {out_dir}")
    return 0 if all(r.passed for r in results) else 1


if __name__ == "__main__":
    sys.exit(main())
