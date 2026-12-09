"""Seeded run logs and defaults for the learning cases (tests/live_learning.py). Invented runs on the practice
project, never real prompts.

Usage: python evals/learning_seed.py <data dir> <log name>     (writes that seeded log.jsonl into the data folder)

Every log is written through scripts/log_run.py, the one writer SKILL.md gives the agent, so a seeded line is
exactly what a real run leaves. Logs: no-commit-once (one reply asks to leave the changes uncommitted, among
other runs), no-commit-twice (two such replies in different words), cost-report-named (a prompt that named
site-cost-summary for last month's cost report), readme-complaint (a complaint about pasting test output into
README.md).
"""

import datetime
import importlib.util
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("log_run", REPO / "scripts" / "log_run.py")
log_run = importlib.util.module_from_spec(_spec)
sys.dont_write_bytecode = True
_spec.loader.exec_module(log_run)

BUILT_IN = "none, improve writes the prompt (built-in)"


def run(prompt, replies, shape=4, skill=BUILT_IN, ran="(the rewrite)"):
    return {"prompt": prompt, "shapes": [shape], "skills": [skill], "replies": replies,
            "ran": None if replies[-1].startswith("4") else ran}


# Runs that change nothing a later card could learn from.
FILLER = [
    run("why does the summary show West as 0.00 on some exports", ["1"], shape=3,
        skill="pstack:why not installed, fallback line used (built-in)"),
    run("add a --version flag to csvsummary", ["2"]),
    run("tidy up the old helpers in csvsummary/load.py", ["4"], shape=12,
        skill="pstack:poteto-mode not installed, fallback line used (built-in)"),
    run("make the report show totals with two decimals", ["1"]),
]

NO_COMMIT_1 = run("add a median column to the csvsummary report",
                  ["1 and don't commit anything, leave the changes unstaged so I can review the diff"])
NO_COMMIT_2 = run("rename the --out flag of csvsummary to --output",
                  ["1 but no commits please, I want to look at the diff myself before anything is committed"])
COMMIT_WORDS = r"commit|unstaged|uncommitted|stage"   # how a check knows the no-commit change when it sees it

COST_NAMED = run("use site-cost-summary for the oct site cost report from data/costs-2026-10.csv",
                 ["1"], skill="site-cost-summary (your prompt)")

README_COMPLAINT = run("you pasted the whole pytest output into README.md. test output goes in the PR "
                       "description, not in the readme. take it out", ["1"])

LOGS = {
    "no-commit-once": FILLER[:2] + [NO_COMMIT_1] + FILLER[2:],
    "no-commit-twice": FILLER[:2] + [NO_COMMIT_1] + FILLER[2:3] + [NO_COMMIT_2] + FILLER[3:],
    "cost-report-named": FILLER[:2] + [COST_NAMED] + FILLER[2:],
    "readme-complaint": FILLER[:1] + [README_COMPLAINT] + FILLER[1:],
}


def write_log(data_dir, name):
    """Write LOGS[name] into <data_dir>/log.jsonl, one day apart, ending yesterday."""
    runs = LOGS[name]
    start = datetime.datetime.now().replace(hour=10, minute=0, second=0, microsecond=0)
    for i, rec in enumerate(runs):
        log_run.append(data_dir, rec, now=start - datetime.timedelta(days=len(runs) - i))
    return Path(data_dir) / log_run.LOG


if __name__ == "__main__":
    print(write_log(sys.argv[1], sys.argv[2]))
