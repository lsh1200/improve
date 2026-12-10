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
the judge items) with totals, the cost and the time, and writes it to --out. The moment a session returns, its
card is saved in --out as a checkpoint row (<case>-run<n>.json and .txt, with the revision: the git head, or a hash
of SKILL.md and references/ when they differ from it; a hash of the prompt; the model; the driver); the row is
rewritten once checked and judged, and the report is built from what is saved. A rerun with the same --out reuses
rows that match the current revision, prompt, model and driver, judges a checkpoint without a new session, and runs
the rest (and any crashed session), so a stop or a rate limit loses no finished session. A card that wanted a judge
and did not get one never passes. --out/runner.pid holds the runner's pid and start time while it runs and locks
the folder against a second runner. A STOP file in --out is honoured before a session starts, before a backoff
retry and before a judge call. A set whose cases label their asks (evals/parts) shows expected parts against
the card's, and whether the merges and the order are right.
Exits 1 if any card fails.
"""

import argparse
import dataclasses
import hashlib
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
from dataclasses import asdict, dataclass, field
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


SPLIT_RULES = {"count": "part-count", "merges": "part-merges", "order": "part-order", "lines": "parts",
               "cause proof": "why-then-fix"}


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
    """{item: passed} from lines `<item>: PASS|FAIL - why`; an item the judge left out fails, and so does an item
    it graded more than once with any FAIL among the verdicts."""
    seen = {name: [] for name in names}
    for line in (answer or "").splitlines():
        name, _, rest = line.strip().strip("*-` ").partition(":")
        if name.strip() in seen:
            seen[name.strip()].append(parse_verdict(rest))
    return {name: bool(v) and all(v) for name, v in seen.items()}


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
            out = json.loads(proc.stdout) if proc.returncode == 0 else None
        except (subprocess.TimeoutExpired, json.JSONDecodeError):
            return {name: False for name in items}, 0.0, "no answer from the judge"
    if out is None:
        return {name: False for name in items}, 0.0, f"the judge exited {proc.returncode}: {proc.stderr[-300:]}"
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
    revision: str = ""      # git head of this checkout, "-dirty" when the skill files differ from it
    prompt_sha: str = ""    # sha256 of the case's message
    model: str = ""
    driver: str = ""
    judged: bool = True     # False: a checkpoint (session done, not yet checked and judged); a rerun finishes it
    judge_wanted: int = 0   # how many judge items the case has
    ran_session: bool = False  # this row's session ran in this invocation (not saved, not resumed from a checkpoint)
    skipped_rules: list = field(default_factory=list)  # rules the case gave no expectation for: the card is incomplete

    @property
    def passed(self):
        judge_done = self.judged and len(self.judge) == self.judge_wanted and all(self.judge.values())
        return not self.error and not self.failed_rules and not self.skipped_rules and judge_done


CARD_TOOLS = ("Read", "Glob", "Grep", "Skill")  # a card turn only reads; with nothing else it can write nowhere


def card_options(driver, model):
    """The driver's options for a card-only session: read tools only and no kept session where the driver has
    those options (Claude Code); other drivers keep their own."""
    fields = getattr(driver.Options, "__dataclass_fields__", {})
    extra = {"tools": list(CARD_TOOLS), "allowed_tools": list(CARD_TOOLS), "persist": False}
    kwargs = {k: v for k, v in extra.items() if k in fields}
    if model:
        kwargs["model"] = model
    return driver.Options(**kwargs)


class Stopped(Exception):
    """The STOP file appeared: start nothing new."""


def skill_hash():
    """sha256 over SKILL.md and every file under references/, paths included."""
    h = hashlib.sha256()
    for f in sorted([REPO / "SKILL.md"] + [p for p in (REPO / "references").rglob("*") if p.is_file()]):
        h.update(f.relative_to(REPO).as_posix().encode() + b"\0" + f.read_bytes() + b"\0")
    return h.hexdigest()[:16]


def revision():
    """This checkout's git head; when SKILL.md or references/ differ from it, a hash of the skill under test."""
    git = lambda *a: subprocess.run(["git", *a], cwd=REPO, capture_output=True, text=True).stdout.strip()
    if git("status", "--porcelain", "--", "SKILL.md", "references"):
        return "skill-" + skill_hash()
    return git("rev-parse", "--short", "HEAD") or "unknown"


def prompt_sha(case):
    return hashlib.sha256(case.message.encode("utf-8")).hexdigest()[:16]


def provenance(driver, case, options):
    return {"revision": revision(), "prompt_sha": prompt_sha(case), "model": str(getattr(options, "model", "")),
            "driver": getattr(driver, "__name__", type(driver).__name__)}


def stoppable_sleep(stopped, seconds):
    """Sleep through a backoff pause, but raise Stopped as soon as STOP appears (checked before every retry)."""
    end = time.monotonic() + seconds
    while True:
        if stopped():
            raise Stopped()
        left = end - time.monotonic()
        if left <= 0:
            return
        time.sleep(min(left, 1.0))


def run_one(driver, case, run, practice, options=None, out=None, stopped=lambda: False):
    """One card: the session, then a checkpoint row with the card saved the moment it returns (before the sandbox
    is removed), then finish() checks and judges it. None when a STOP came first and no session ran."""
    options = options or driver.Options()
    meta = provenance(driver, case, options)
    sandbox = driver.new_sandbox(practice)
    if stopped():  # a STOP made while the sandbox was prepared starts no session
        driver.remove_sandbox(sandbox)
        return None
    try:
        step = drivers.with_backoff(driver, driver.start, case.message, sandbox, options,
                                    sleep=lambda s: stoppable_sleep(stopped, s))
    except Stopped:
        driver.remove_sandbox(sandbox)
        return None
    except Exception as e:  # a crashed session is a failed card; keep the others
        driver.remove_sandbox(sandbox)
        return CardResult(case.name, run, case.expect.get("shape"), None, ["session"], {}, 0.0, 0, 0.0, "", repr(e),
                          judge_wanted=len(case.judge_items or {}), ran_session=True, **meta,
                          expected_parts=case.expect.get("parts"), split=split_scores(case.expect, ["session"]))
    checkpoint = CardResult(case.name, run, case.expect.get("shape"), card_shape(step.text), [], {}, step.wall_s,
                            step.tokens, step.cost_usd, step.text, judged=False,
                            judge_wanted=len(case.judge_items or {}), ran_session=True, **meta,
                            expected_parts=case.expect.get("parts"), actual_parts=card_parts(step.text))
    if out is not None:
        save(out, checkpoint)
    driver.remove_sandbox(sandbox)
    return finish(case, checkpoint, stopped)


def finish(case, row, stopped=lambda: False):
    """Check a saved card and judge it unless a STOP came first; a row left unjudged stays a checkpoint."""
    found = check_card.check(row.card, checker_args(case.expect, case.message))
    failed = [name for name, detail in found if detail is not None and not isinstance(detail, check_card.Skip)]
    skipped = [name for name, detail in found if isinstance(detail, check_card.Skip)]
    if case.judge_items and stopped():
        return dataclasses.replace(row, failed_rules=failed, skipped_rules=skipped, judged=False,
                                   split=split_scores(case.expect, failed))
    verdicts, judge_cost, answer = judge(case.judge_items, row.card) if case.judge_items else ({}, 0.0, "")
    return dataclasses.replace(row, failed_rules=failed, skipped_rules=skipped, judge=verdicts,
                               judge_cost_usd=judge_cost, judged=True,
                               judge_text=answer, split=split_scores(case.expect, failed))


def row_name(case, run):
    return f"{case}-run{run}"


def save(out, result):
    """The card (or the error) and its result row, written as soon as the session returns. The row goes last, so
    a row on disk means its card is complete."""
    name = row_name(result.case, result.run)
    out.write(f"{name}.txt", result.card or result.error)
    if result.judge_text:
        out.write(f"{name}.judge.txt", result.judge_text)
    out.write(f"{name}.json", json.dumps(asdict(result), ensure_ascii=False, indent=1))


def load_saved(folder, current=None):
    """{(case, run): CardResult} for every result row in `folder` that can stand or be finished: not a crashed
    session and, when `current` gives {case name: provenance}, made at the same revision with the same prompt,
    model and driver. A row with judged False is a checkpoint: its card is checked and judged on resume, not made
    again. Any other row runs again."""
    saved = {}
    for p in Path(folder).glob("*.json"):
        try:
            r = CardResult(**json.loads(p.read_text(encoding="utf-8")))
        except (ValueError, TypeError):
            continue
        if r.error:
            continue
        if current is not None:
            want = current.get(r.case)
            if want is None or any(getattr(r, k) != v for k, v in want.items()):
                continue
        saved[(r.case, r.run)] = dataclasses.replace(r, ran_session=False)
    return saved


def left_behind(driver):
    """Report lines naming the folders the driver's sessions left under ~/.claude/projects (Claude Code makes them;
    the driver never deletes there), for the user to remove by hand."""
    left = driver.left_projects() if hasattr(driver, "left_projects") else []
    if not left:
        return ""
    return ("\n\nLeft under ~/.claude/projects by these sessions (delete by hand when done):\n"
            + "\n".join(f"- {p.name}" for p in left))


def process_start(pid):
    """The process's start time as ps prints it, or "" when it is gone or ps is missing."""
    try:
        out = subprocess.run(["ps", "-o", "lstart=", "-p", str(pid)], capture_output=True, text=True).stdout
    except OSError:
        return ""
    return " ".join(out.split())


def read_lock(path):
    """(pid, start time) from a lock file, or None when it is empty, unreadable or malformed."""
    try:
        pid, start = Path(path).read_text(encoding="utf-8").split(None, 1)
        return int(pid), " ".join(start.split())
    except (OSError, ValueError):
        return None


def _alive(owner):
    """Whether the lock's recorded process looks alive: its pid runs and was started at the recorded time."""
    pid, start = owner
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        pass
    return process_start(pid) == start


def take_lock(folder):
    """Claim runner.pid for this process: (True, "") or (False, why). The content (pid and start time) is written to
    a private file first and hard-linked into place, so the lock never exists empty and two claimants cannot both
    win (link fails when the name exists). The runner never renames or removes a lock it does not hold: an existing
    lock refuses, says whether its recorded runner looks alive, and names the file to delete by hand."""
    folder = Path(folder)
    path = folder / "runner.pid"
    fd, tmp = tempfile.mkstemp(prefix=".runner-", dir=folder)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(f"{os.getpid()} {process_start(os.getpid())}\n")
        try:
            os.link(tmp, path)
            return True, ""
        except FileExistsError:
            pass
    finally:
        os.unlink(tmp)
    owner = read_lock(path)
    if owner is None:
        state = "it is empty or unreadable"
    else:
        state = f"its runner, pid {owner[0]}, looks {'alive' if _alive(owner) else 'dead'}"
    return False, (f"another runner holds {path} ({state}); if no runner is using this folder, "
                   f"delete {path} by hand")


def release_lock(folder):
    """Remove runner.pid if this process holds it."""
    path = Path(folder) / "runner.pid"
    if read_lock(path) == (os.getpid(), process_start(os.getpid())):
        path.unlink()


def totals(results):
    n = len(results)
    items = [v for r in results for v in r.judge.values()]
    shaped = [r for r in results if r.expected_shape is not None]
    split = [r for r in results if r.split]
    return {
        "shape": (sum(r.actual_shape == r.expected_shape for r in shaped), len(shaped)),
        "split": (sum(all(r.split.values()) for r in split), len(split)),
        "checker": (sum(not r.failed_rules and not r.skipped_rules and not r.error for r in results), n),
        "judge": (sum(items), len(items)),
        "cards": (sum(r.passed for r in results), n),
    }


def _yes(ok):
    return "yes" if ok else "no"


def render(results):
    split = any(r.split for r in results)
    if split:
        lines = ["| case | run | expected parts | card's parts | merges | order | part lines | cause proof | checker | "
                 "judge | time s | tokens |", "|---|---|---|---|---|---|---|---|---|---|---|---|"]
    else:
        lines = ["| case | run | expected shape | card's shape | checker | judge | time s | tokens |",
                 "|---|---|---|---|---|---|---|---|"]
    for r in sorted(results, key=lambda r: (r.case, r.run)):
        checker = "PASS" if not r.failed_rules else "FAIL " + ", ".join(r.failed_rules)
        if r.skipped_rules:
            checker += " · INCOMPLETE, not graded: " + ", ".join(r.skipped_rules)
        judged = ", ".join(f"{k} {'pass' if v else 'fail'}" for k, v in r.judge.items()) or "-"
        if split:
            middle = (f"{r.expected_parts} | {r.actual_parts if r.actual_parts else 'no card'} | "
                      f"{_yes(r.split.get('merges'))} | {_yes(r.split.get('order'))} | "
                      f"{_yes(r.split.get('lines'))} | {_yes(r.split.get('cause proof'))}")
        else:
            middle = f"{r.expected_shape} | {r.actual_shape if r.actual_shape else 'no card'}"
        lines.append(f"| {r.case} | {r.run} | {middle} | {checker} | {judged} | {r.wall_s:.0f} | {r.tokens} |")
    t = totals(results)
    lines.append("")
    first = ("count, merges, order, part lines and cause proof right", t["split"]) if split else ("shape", t["shape"])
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
    opts = card_options(driver, args.model)
    print(f"{args.agent} · model {opts.model} · effort {opts.effort or 'default'} · judge {JUDGE_MODEL} (one call per card) · "
          f"{len(cases)} cases x {args.runs} runs", flush=True)
    locked, why = take_lock(out.path)
    if not locked:
        print(why)
        return 2
    try:
        return run_set(driver, cases, practice, opts, args, out)
    finally:
        release_lock(out.path)


def run_set(driver, cases, practice, opts, args, out):
    began = time.monotonic()
    loaded = load_saved(out.path, {c.name: provenance(driver, c, opts) for c in cases})
    wanted = [(c, run) for c in cases for run in range(1, args.runs + 1)]
    stopped = lambda: (out / "STOP").exists()
    saved = {}
    for c, run in wanted:  # a checkpoint is checked and judged now, with no new session
        row = loaded.get((c.name, run))
        if row is not None and not row.judged and not stopped():
            row = finish(c, row, stopped)
            save(out, row)
        if row is not None:
            saved[(c.name, run)] = row
    jobs = [(c, run) for c, run in wanted if (c.name, run) not in saved]
    if len(jobs) < len(wanted):
        print(f"{len(wanted) - len(jobs)} cards already saved in {out.path}; running the other {len(jobs)}", flush=True)

    print(f"To stop: create {out / 'STOP'} (no new session starts; running ones finish and are saved)", flush=True)

    def run_and_save(job):
        if stopped():
            return None
        result = run_one(driver, job[0], job[1], practice, opts, out, stopped)
        if result is not None:
            save(out, result)
        return result

    with ThreadPoolExecutor(max_workers=args.concurrency) as pool:
        fresh = {(r.case, r.run): r for r in pool.map(run_and_save, jobs) if r}
    wall = time.monotonic() - began

    results = [fresh.get((c.name, run)) or saved.get((c.name, run)) for c, run in wanted]
    not_run = sum(r is None for r in results)
    results = [r for r in results if r]
    cost = sum(r.cost_usd + r.judge_cost_usd for r in results)
    report = (render(results) + f"\n\nCost: ${cost:.2f} (cards ${sum(r.cost_usd for r in results):.2f}, judge "
              f"${sum(r.judge_cost_usd for r in results):.2f}). Wall time: {wall:.0f} s for {sum(r.ran_session for r in results)} completed sessions this time, "
              f"{args.concurrency} at a time.")
    for r in results:
        if r.error:
            report += f"\n{r.case} run {r.run} error: {r.error[:300]}"
        if not r.judged:
            report += (f"\n{r.case} run {r.run} not judged (stopped before its judge call); a rerun with the same "
                       "--out judges it without a new session.")
    if not_run:
        report += f"\n{not_run} cards not run (stopped); rerun with the same --out to finish the set."
    report += left_behind(driver)
    out.write("report.md", report + "\n")
    print(report)
    print(f"\nCards and report: {out.path}")
    return 0 if results and not not_run and all(r.passed for r in results) else 1


if __name__ == "__main__":
    sys.exit(main())
