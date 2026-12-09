"""The card-set runner: every labelled card case N times, checked and judged (costs money).

Usage: python tests/eval_cards.py [CASES_DIR] [--runs 3] [--only NAME ...] [--agent opencode|claude|codex]
       [--model M] [-j 6] [--out DIR]

CASES_DIR (default evals/cards) holds one folder per case: prompt.md (front matter, then the `/improve ...` message),
expect.json (the checker's expectations), graders/*.md (type llm items go to the judge) and an optional scaffold.sh.
For each case and run: a fresh sandbox with the practice project and this repo's skill, the case's
`/improve ...` message through the driver (OpenCode on a free model by default; a rate-limited session is
retried with backoff), the card through tests/check_card.py with the case's
expect.json, and the judge items (graders/*.md of type llm) put to Opus in one tool-free call per card.

Prints an accuracy table (case x run: expected shape against the card's, the checker's failed rules,
the judge items) with totals, the cost and the time, and writes it to --out. A set whose cases label their
asks (evals/parts) shows expected parts against the card's, and whether the merges and the order are right.
Exits 1 if any card fails.
"""

import argparse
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
import drivers
import eval_cases
import output_root

REPO = Path(__file__).resolve().parent.parent
JUDGE_MODEL = "claude-opus-5-5"

HEADER_SHAPE = re.compile(r"^/improve · [^·\n]*?\((\d{1,2})\)", re.MULTILINE)


def card_shape(text):
    """The shape number in the card header's first field, or None when no card came back."""
    m = HEADER_SHAPE.search(text or "")
    return int(m.group(1)) if m else None


HEADER_PARTS = re.compile(r"^/improve · (\d+) parts\s*$", re.MULTILINE)


def card_parts(text):
    """The card's number of parts: N for '/improve · N parts', 1 for a normal card, None when no card came back."""
    m = HEADER_PARTS.search(text or "")
    if m:
        return int(m.group(1))
    return 1 if re.search(r"^/improve · ", text or "", re.MULTILINE) else None


SPLIT_RULES = {"count": "part-count", "merges": "part-merges", "order": "part-order"}


def split_scores(expect, failed_rules):
    """{count, merges, order: right?} for a case that labels its asks (evals/parts); {} for any other case."""
    if "asks" not in expect:
        return {}
    if "session" in failed_rules:
        return {k: False for k in SPLIT_RULES}
    return {k: rule not in failed_rules for k, rule in SPLIT_RULES.items()}


def checker_args(expect, message=None):
    """expect.json as the namespace check_card's rules read (args.shape, args.runner_up, args.parts, ...),
    plus args.prompt: the message without `/improve` and its leading flags, for the language and paste rules."""
    args = Namespace(**expect)
    if message is not None:
        args.prompt = re.sub(r"^/improve\s*(?:!\w+\s*)*", "", message)
    return args


def parse_verdict(text):
    first = (text or "").strip().split(None, 1)
    return bool(first) and first[0].strip(".:*-").upper() == "PASS"


def parse_items(answer, names):
    """{item: passed} from lines `<item>: PASS|FAIL - why`; an item the judge left out fails."""
    verdicts = {name: False for name in names}
    for line in (answer or "").splitlines():
        name, _, rest = line.strip().strip("*-` ").partition(":")
        if name.strip() in verdicts:
            verdicts[name.strip()] = parse_verdict(rest)
    return verdicts


JUDGE_SYSTEM = "You grade review cards against checklist items. Reply only in the format asked for."

JUDGE_PROMPT = """Grade this review card, produced by a prompt-rewriting tool, against each checklist item.

{items}

The card:
<card>
{card}
</card>

Answer with one line per item, in this order and nothing else: `<item name>: PASS - <why, one sentence>` or
`<item name>: FAIL - <why, one sentence>`."""


def judge_command(system=JUDGE_SYSTEM):
    """A tool-free call with its own short system prompt: no Claude Code base context, tools, MCP or skills."""
    return [shutil.which("claude") or "claude", "-p", "--model", JUDGE_MODEL, "--system-prompt", system,
            "--tools", "", "--strict-mcp-config", "--setting-sources", "project", "--disable-slash-commands",
            "--no-session-persistence", "--output-format", "json", "--max-budget-usd", "0.5"]


def judge(items, card):
    """{item: passed} for every judge item of a card, from one call, its cost and the judge's answer (the
    quoted sentences behind a FAIL are the proof the issue asks for). The prompt goes on stdin
    (see claude_session.command: cmd.exe cuts a multi-line argument). No answer fails every item."""
    listed = "\n\n".join(f"Item `{name}`:\n{criteria}" for name, criteria in items.items())
    with tempfile.TemporaryDirectory(prefix="improve-judge-") as d:
        try:
            proc = subprocess.run(judge_command(), cwd=d, input=JUDGE_PROMPT.format(items=listed, card=card),
                                  capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300)
            out = json.loads(proc.stdout)
        except (subprocess.TimeoutExpired, json.JSONDecodeError):
            return {name: False for name in items}, 0.0, "no answer from the judge"
    answer = out.get("result", "")
    return parse_items(answer, list(items)), out.get("total_cost_usd", 0.0), answer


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
    judge_text: str = ""
    expected_parts: object = None
    actual_parts: object = None
    split: dict = field(default_factory=dict)

    @property
    def passed(self):
        return not self.error and not self.failed_rules and all(self.judge.values())


def run_one(driver, case, run, practice, options=None):
    sandbox = driver.new_sandbox(practice)
    try:
        step = drivers.with_backoff(driver, driver.start, case.message, sandbox, options or driver.Options())
    except Exception as e:  # a crashed session is a failed card; keep the others
        driver.remove_sandbox(sandbox)
        return CardResult(case.name, run, case.expect.get("shape"), None, ["session"], {}, 0.0, 0, 0.0, "", repr(e),
                          expected_parts=case.expect.get("parts"), split=split_scores(case.expect, ["session"]))
    driver.remove_sandbox(sandbox)
    card = step.text
    # A Skip is a rule that had nothing to judge, never a failure.
    failed = [name for name, detail in check_card.check(card, checker_args(case.expect, case.message))
              if detail is not None and not isinstance(detail, check_card.Skip)]
    verdicts, judge_cost, answer = judge(case.judge_items, card) if case.judge_items else ({}, 0.0, "")
    return CardResult(case.name, run, case.expect.get("shape"), card_shape(card), failed, verdicts, step.wall_s,
                      step.tokens, step.cost_usd, card, judge_cost_usd=judge_cost, judge_text=answer,
                      expected_parts=case.expect.get("parts"), actual_parts=card_parts(card),
                      split=split_scores(case.expect, failed))


def totals(results):
    n = len(results)
    items = [v for r in results for v in r.judge.values()]
    shaped = [r for r in results if r.expected_shape is not None]
    split = [r for r in results if r.split]
    return {
        "shape": (sum(r.actual_shape == r.expected_shape for r in shaped), len(shaped)),
        "split": (sum(all(r.split.values()) for r in split), len(split)),
        "checker": (sum(not r.failed_rules and not r.error for r in results), n),
        "judge": (sum(items), len(items)),
        "cards": (sum(r.passed for r in results), n),
    }


def _yes(ok):
    return "yes" if ok else "no"


def render(results):
    split = any(r.split for r in results)
    if split:
        lines = ["| case | run | expected parts | card's parts | merges | order | checker | judge | time s | tokens |",
                 "|---|---|---|---|---|---|---|---|---|---|"]
    else:
        lines = ["| case | run | expected shape | card's shape | checker | judge | time s | tokens |",
                 "|---|---|---|---|---|---|---|---|"]
    for r in sorted(results, key=lambda r: (r.case, r.run)):
        checker = "PASS" if not r.failed_rules else "FAIL " + ", ".join(r.failed_rules)
        judged = ", ".join(f"{k} {'pass' if v else 'fail'}" for k, v in r.judge.items()) or "-"
        if split:
            middle = (f"{r.expected_parts} | {r.actual_parts if r.actual_parts else 'no card'} | "
                      f"{_yes(r.split.get('merges'))} | {_yes(r.split.get('order'))}")
        else:
            middle = f"{r.expected_shape} | {r.actual_shape if r.actual_shape else 'no card'}"
        lines.append(f"| {r.case} | {r.run} | {middle} | {checker} | {judged} | {r.wall_s:.0f} | {r.tokens} |")
    t = totals(results)
    lines.append("")
    first = ("count, merges and order right", t["split"]) if split else ("shape", t["shape"])
    lines.append("Totals: " + " · ".join(f"{label} {a}/{b}" for label, (a, b) in
                                         (first, ("checker", t["checker"]),
                                          ("judge items", t["judge"]), ("cards passing", t["cards"]))))
    return "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("cases_dir", nargs="?", default=str(REPO / "evals" / "cards"))
    parser.add_argument("--runs", type=int, default=3)
    parser.add_argument("--only", nargs="*", help="case folder names")
    parser.add_argument("--agent", choices=sorted(drivers.DRIVERS), default=drivers.DEFAULT)
    parser.add_argument("--model", help="the driver's model (default: the driver's own default)")
    parser.add_argument("-j", "--concurrency", type=int, default=6)
    parser.add_argument("--out", help="report folder inside your home folder (default: evals/results/cards-<time>)")
    args = parser.parse_args(argv)
    sys.stdout.reconfigure(encoding="utf-8")
    out, refused = output_root.verified(args.out or REPO / "evals" / "results" / time.strftime("cards-%Y%m%d-%H%M%S"))
    if refused:  # checked before any session starts
        print(refused)
        return 2

    driver = drivers.load(args.agent)
    folders = sorted(p for p in Path(args.cases_dir).iterdir() if p.is_dir() and (p / "prompt.md").exists())
    if args.only:
        folders = [p for p in folders if p.name in args.only]
    problems = [m for p in folders for m in eval_cases.lint_card(p)]
    if problems:
        print("cases do not follow the format:\n- " + "\n- ".join(problems))
        return 2
    cases = [eval_cases.load_card(p) for p in folders]
    practice = eval_cases.practice_files()
    opts = driver.Options(model=args.model) if args.model else driver.Options()
    print(f"{args.agent} · model {opts.model} · effort {opts.effort or 'default'} · judge {JUDGE_MODEL} (one call per card) · "
          f"{len(cases)} cases x {args.runs} runs", flush=True)
    began = time.monotonic()
    jobs = [(c, run) for c in cases for run in range(1, args.runs + 1)]
    with ThreadPoolExecutor(max_workers=args.concurrency) as pool:
        results = list(pool.map(lambda job: run_one(driver, job[0], job[1], practice, opts), jobs))
    wall = time.monotonic() - began

    for r in results:
        out.write(f"{r.case}-run{r.run}.txt", r.card or r.error)
        if r.judge_text:
            out.write(f"{r.case}-run{r.run}.judge.txt", r.judge_text)
    cost = sum(r.cost_usd + r.judge_cost_usd for r in results)
    report = (render(results) + f"\n\nCost: ${cost:.2f} (cards ${sum(r.cost_usd for r in results):.2f}, judge "
              f"${sum(r.judge_cost_usd for r in results):.2f}). Wall time: {wall:.0f} s, {args.concurrency} at a time.")
    for r in results:
        if r.error:
            report += f"\n{r.case} run {r.run} error: {r.error[:300]}"
    out.write("report.md", report + "\n")
    print(report)
    print(f"\nCards and report: {out.path}")
    return 0 if all(r.passed for r in results) else 1


if __name__ == "__main__":
    sys.exit(main())
