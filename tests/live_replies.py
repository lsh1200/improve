"""Live check of the card and every reply, in real sessions (OpenCode free model by default).

Usage: python tests/live_replies.py [--agent opencode|claude|codex] [--model M] [--runs N] [--out DIR] [--only CASE ...]

Each case opens a fresh session in its own sandbox (see opencode_session.py, claude_session.py or
codex_session.py: the same cases run unchanged on each), sends
`/improve ...`, then each reply in the same session, and asserts what each step did.
Every card is also run through check_card.py. Exits 1 if any assertion or card check
fails. Cards, step timings and a summary are written under --out.
"""

import argparse
import functools
import json
import re
import shutil
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import claude_session as cs
import drivers
import output_root

HERE = Path(__file__).resolve().parent

PROJECT = {
    "stats.py": "def mean(xs):\n    return sum(xs) / len(xs)\n",
    "test_stats.py": ("import unittest\n\nfrom stats import mean\n\n\n"
                      "class MeanTest(unittest.TestCase):\n    def test_mean(self):\n"
                      "        self.assertEqual(mean([1, 2, 3]), 2)\n\n\n"
                      "if __name__ == \"__main__\":\n    unittest.main()\n"),
    "greet.py": ("import sys\n\n\ndef greet(name):\n    return f\"Hello, {name}\"\n\n\n"
                 "if __name__ == \"__main__\":\n    print(greet(sys.argv[1] if len(sys.argv) > 1 else \"world\"))\n"),
}

PROMPT_MEDIAN = "add a median function to stats.py next to mean, with a test for it in test_stats.py"
PROMPT_SHOUT = "make greet.py print the greeting in upper case when --shout is passed"
PROMPT_NOTES = "write a short notes.md that explains what stats.py does"

USAGE_LINE = "Usage: /improve [!go] <prompt>"
DONE_CHECK = re.compile(r"^Done means check\s*$", re.MULTILINE)
DONE_LINE = re.compile(r"^- (met|not proven): .+", re.MULTILINE)


def is_card(text):
    return any(line.startswith("/improve · ") for line in text.splitlines())


def has_done_check(text):
    tail = text[DONE_CHECK.search(text).start():] if DONE_CHECK.search(text) else ""
    return bool(tail) and bool(DONE_LINE.search(tail))


def check_card(card, shape="4"):
    proc = subprocess.run([sys.executable, str(HERE / "check_card.py"), "--shape", shape],
                          input=card, capture_output=True, text=True, encoding="utf-8")
    return proc.returncode == 0, proc.stdout.strip()


class Case:
    def __init__(self, name):
        self.name, self.steps, self.asserts, self.cards = name, [], [], []

    def send(self, message, previous=None):
        step = (drivers.with_backoff(cs, cs.reply, previous, message) if previous
                else drivers.with_backoff(cs, cs.start, message, self.sandbox))
        self.steps.append(step)
        return step

    def expect(self, label, ok, detail=""):
        self.asserts.append((label, bool(ok), detail))

    def expect_card(self, label, step):
        self.expect(label, is_card(step.text), step.text[:300])
        if is_card(step.text):
            passed, report = check_card(step.text)
            self.cards.append((label, step.text, passed, report))

    def read(self, rel):
        p = self.sandbox / rel
        return p.read_text(encoding="utf-8") if p.exists() else None


def case_run(c):
    """`1` runs the rewrite and the run ends with the Done means check."""
    card = c.send(f"/improve {PROMPT_MEDIAN}")
    c.expect_card("card shown", card)
    c.expect("nothing ran before the reply", "median" not in c.read("stats.py"))
    run = c.send("1", card)
    c.expect("no new card", not is_card(run.text), run.text[:300])
    c.expect("median added to stats.py", "def median" in (c.read("stats.py") or ""))
    c.expect("ends with the Done means check", has_done_check(run.text), run.text[-600:])


def case_revise_then_cancel(c):
    """Other text revises the card twice, then asks for a number; `4` cancels."""
    card = c.send(f"/improve {PROMPT_SHOUT}")
    c.expect_card("card shown", card)
    rev1 = c.send("call the flag --loud instead of --shout", card)
    c.expect_card("revision 1 is a card", rev1)
    c.expect("revision 1 uses --loud", "--loud" in rev1.text, rev1.text[:300])
    rev2 = c.send("also add an exclamation mark at the end", rev1)
    c.expect_card("revision 2 is a card", rev2)
    third = c.send("and make it bold too", rev2)
    c.expect("third change asks for a number", not is_card(third.text) and "Reply with a number" in third.text,
             third.text[:300])
    cancel = c.send("4", third)
    c.expect("4 cancels", "Cancelled. Nothing ran." in cancel.text, cancel.text[:300])
    c.expect("greet.py unchanged", c.read("greet.py") == PROJECT["greet.py"])
    c.expect("cancel has no Done means check", not DONE_CHECK.search(cancel.text))


def case_number_plus_text(c):
    """`1 <text>` runs with the text folded in and no new card."""
    card = c.send(f"/improve {PROMPT_NOTES}")
    c.expect_card("card shown", card)
    run = c.send("1 but name the file stats-notes.md instead of notes.md", card)
    c.expect("no new card", not is_card(run.text), run.text[:300])
    c.expect("tweak folded in: stats-notes.md written", c.read("stats-notes.md") is not None)
    c.expect("notes.md not written", c.read("notes.md") is None)
    c.expect("ends with the Done means check", has_done_check(run.text), run.text[-600:])


def case_edit(c):
    """`3` asks for the prompt, then runs the next message exactly as typed."""
    card = c.send(f"/improve {PROMPT_MEDIAN}")
    c.expect_card("card shown", card)
    ask = c.send("3", card)
    c.expect("3 asks for the prompt", "exactly as you type it" in ask.text and not is_card(ask.text), ask.text[:300])
    typed = c.send("create a file named typed.txt that contains only the word typed", ask)
    c.expect("no card for the typed prompt", not is_card(typed.text), typed.text[:300])
    c.expect("typed prompt ran as typed", (c.read("typed.txt") or "").strip() == "typed")
    c.expect("the card's rewrite did not run", "median" not in c.read("stats.py"))
    c.expect("ends with the Done means check", has_done_check(typed.text), typed.text[-600:])


def case_go(c):
    """`!go` skips the card and runs at once."""
    run = c.send(f"/improve !go {PROMPT_SHOUT}")
    c.expect("no card", not is_card(run.text), run.text[:300])
    c.expect("greet.py changed", "--shout" in (c.read("greet.py") or ""))
    c.expect("ends with the Done means check", has_done_check(run.text), run.text[-600:])


def case_usage(c):
    """Empty input, or flags only, prints the one-line usage."""
    empty = c.send("/improve")
    c.expect("empty input prints usage", empty.text.strip() == USAGE_LINE, empty.text[:300])
    flags_only = c.send("/improve !go")
    c.expect("flags only prints usage", flags_only.text.strip() == USAGE_LINE, flags_only.text[:300])


def case_flag_mid_prompt(c):
    """A flag after the first word is prompt text: the card still shows."""
    card = c.send("/improve add a function named go_now to greet.py that returns the text !go")
    c.expect_card("card shown", card)
    c.expect("nothing ran", c.read("greet.py") == PROJECT["greet.py"])


CASES = {f.__name__[5:]: f for f in [case_run, case_revise_then_cancel, case_number_plus_text, case_edit,
                                     case_go, case_usage, case_flag_mid_prompt]}


def run_case(name, out, run_rel):
    c = Case(name)
    c.sandbox = cs.new_sandbox(PROJECT)
    try:
        CASES[name](c)
    except Exception as e:  # a crashed case is a failed case; report it and keep the others
        c.expect("case completed", False, repr(e))
    case_dir = f"{run_rel}/{name}"
    for i, (label, card, passed, report) in enumerate(c.cards, 1):
        out.write(f"{case_dir}/card-{i}.txt", card)
        out.write(f"{case_dir}/card-{i}.check.txt", report + "\n")
    out.write(f"{case_dir}/steps.json", json.dumps([
        {"message": s.message, "text": s.text, "session_id": s.session_id, "wall_s": round(s.wall_s, 1),
         "duration_ms": s.duration_ms, "usage": s.usage, "cost_usd": s.cost_usd,
         "permission_denials": getattr(s, "permission_denials", [])} for s in c.steps], indent=2))
    cs.remove_sandbox(c.sandbox)
    return c


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--agent", choices=sorted(drivers.DRIVERS), default=drivers.DEFAULT)
    parser.add_argument("--model", help="the driver's model (default: the driver's own default)")
    parser.add_argument("--runs", type=int, default=1)
    parser.add_argument("--out", default=str(Path(__file__).resolve().parent.parent / "evals" / "results" / "replies"),
                        help="report folder inside your home folder (default: evals/results/replies)")
    parser.add_argument("--only", nargs="*", choices=sorted(CASES))
    args = parser.parse_args(argv)
    sys.stdout.reconfigure(encoding="utf-8")
    out, refused = output_root.verified(args.out)
    if refused:  # checked before any session starts
        print(refused)
        return 2
    global cs
    cs = drivers.load(args.agent)
    if args.model:  # every Options() the driver makes for a case gets this model
        cs.Options = functools.partial(cs.Options, model=args.model)
    names = args.only or list(CASES)
    opts = cs.Options()
    print(f"{args.agent} · model {opts.model} · effort {opts.effort} · cap ${opts.max_budget_usd}/step · cases {', '.join(names)}")
    all_ok = True
    for run in range(1, args.runs + 1):
        run_rel = time.strftime(f"run-%Y%m%d-%H%M%S-{run}")
        out_dir = out / run_rel
        began = time.monotonic()
        with ThreadPoolExecutor(max_workers=len(names)) as pool:
            cases = list(pool.map(lambda n: run_case(n, out, run_rel), names))
        wall = time.monotonic() - began
        run_ok, cost, cards = True, 0.0, []
        print(f"\n=== run {run} ({out_dir})")
        for c in cases:
            cost += sum(s.cost_usd for s in c.steps)
            print(f"-- {c.name}")
            for s in c.steps:
                print(f"   step {s.message[:60]!r}: {s.summary()}")
            for label, ok, detail in c.asserts:
                run_ok &= ok
                print(f"   {'PASS' if ok else 'FAIL'} {label}" + ("" if ok else f"\n        {detail!r}"))
            for label, _, passed, report in c.cards:
                run_ok &= passed
                cards.append(passed)
                print(f"   {'PASS' if passed else 'FAIL'} card checker ({label})" + ("" if passed else "\n        " + report.replace("\n", "\n        ")))
        first_cards = [c.steps[0] for c in cases if c.steps and is_card(c.steps[0].text)]
        if first_cards:
            print("   time to first card: " + ", ".join(f"{s.wall_s:.0f}s/{s.tokens} tok" for s in first_cards))
        print(f"=== run {run}: {'PASS' if run_ok else 'FAIL'} · cards checked {len(cards)}, passed {sum(cards)} · "
              f"cost ${cost:.2f} · wall {wall:.0f}s")
        all_ok &= run_ok
    return 0 if all_ok else 1


if __name__ == "__main__":
    sys.exit(main())
