"""Offline tests for the live reply runner: its session options, and the multi-part behaviour cases: a scripted driver stands in for
the session, so a case that would wave through a run with the wrong parts, or no report per part, fails here
before it costs a live session."""

import shutil
import tempfile
import types
import unittest
from pathlib import Path

import claude_session
import live_replies as lr


def part(n, shape, done, goal, code=True):
    fix = ("> Reproduce the problem first, then fix it where it first went wrong, not where it showed up. Don't hide it\n"
           "> with a guard, retry or catch unless that state is legitimately possible. Fix every place with the same fault,\n"
           "> restructure as much as a proper fix needs, and list anything beyond that as a follow-up. Add a test that\n"
           "> fails before and passes after.\n") if code else ""
    return (f"> Part {n} · {goal}\n> Goal: {goal}.\n> Known: the project is three small files.\n"
            f"> Constraints: other files stay as they are, because the tests import them.\n{fix}"
            f"> Done means: {done}.\n> Proof to show: the output.\n>\n")


def card(parts):
    """A well-formed multi-part card; parts is [(shape label, done means, goal)]."""
    lines = "\n".join(f"{i} · {shape} · Skill: none, improve writes the prompt (built-in) · Done means: {done}"
                      for i, (shape, done, _) in enumerate(parts, 1))
    blocks = "".join(part(i, shape, done, goal) for i, (shape, done, goal) in enumerate(parts, 1)).rstrip(">\n") + "\n"
    bold = "\n".join(f"> Part {i}: aim for the best version, not just one that passes." for i in range(1, len(parts) + 1))
    return (f"/improve · {len(parts)} parts\n\nWhy: separate deliverables. Assumed: nothing. Looked up: stats.py.\n\n"
            f"You want: each thing done.\n\n{lines}\n\nRewrite\n"
            "> Order: the parts are independent and may run in parallel.\n"
            "> Keep the parts as a checklist and finish every part unless it is blocked. End with a report per part: done,\n"
            "> with its proof, or blocked, with why.\n>\n"
            f"{blocks}\nBold\n{bold}\n\nReply: 1 Run · 2 Run bold · 3 Edit · 4 Cancel · or type a change\n")


THREE = card([("Just do it (4)", "median([1, 2, 3, 4]) is 2.5", "a median function in stats.py"),
              ("Just do it (4)", "python greet.py --shout prints HELLO, WORLD", "a --shout flag in greet.py"),
              ("Just do it (4)", "notes.md describes mean and median", "notes.md explains stats.py")])
TWO = card([("Just do it (4)", "notes.md describes mean", "notes.md explains stats.py"),
            ("Just do it (4)", "median([1, 3, 2]) is 2", "a median function in stats.py built on a sorted_copy helper")])


def report(*parts):
    return "Done.\n\nDone means check\n" + "\n".join(
        f"Part {n} · {status}" + ("" if status == "done" else ": the flag clashes with argparse") +
        f"\n- met: part {n} — shown above" for n, status in parts)


class Script:
    """A driver whose replies come from a {message prefix: (text, {file: content})} table."""

    def __init__(self, table):
        self.table, self.sent = table, []

    def _answer(self, message, sandbox):
        self.sent.append(message)
        for prefix, (text, files) in self.table.items():
            if message.startswith(prefix):
                for name, content in files.items():
                    (Path(sandbox) / name).write_text(content, encoding="utf-8")
                return types.SimpleNamespace(text=text, message=message, sandbox=sandbox, wall_s=1.0, tokens=1)
        raise AssertionError(f"unscripted message {message!r}")

    def start(self, message, sandbox, options=None):
        return self._answer(message, sandbox)

    def reply(self, previous, message):
        return self._answer(message, previous.sandbox)

    Options = staticmethod(lambda **kw: None)


DONE_FILES = {"stats.py": lr.PROJECT["stats.py"] + "\n\ndef median(xs):\n    return sorted(xs)[len(xs) // 2]\n",
              "greet.py": lr.PROJECT["greet.py"] + "# --shout\n", "notes.md": "notes",
              "test_stats.py": lr.PROJECT["test_stats.py"] + "# median\n"}
DONE_FILES["stats.py"] += "\n\ndef sorted_copy(xs):\n    return sorted(xs)\n"


class PartsCases(unittest.TestCase):
    def run_case(self, fn, table, files=None):
        script = Script(table)
        saved, lr.cs = lr.cs, script
        sandbox = Path(tempfile.mkdtemp(prefix="parts-case-"))
        try:
            for name, content in (files or lr.PROJECT).items():
                (sandbox / name).parent.mkdir(parents=True, exist_ok=True)
                (sandbox / name).write_text(content, encoding="utf-8")
            c = lr.Case(fn.__name__)
            c.sandbox = sandbox
            fn(c)
            return c, script
        finally:
            lr.cs = saved
            shutil.rmtree(sandbox, ignore_errors=True)

    def failures(self, c):
        return [(label, detail) for label, ok, detail in c.asserts if not ok] + \
               [(label, rep) for label, _, passed, rep in c.cards if not passed]

    def test_merge_sends_the_numbers_of_the_parts_it_found_and_wants_two_reports(self):
        c, script = self.run_case(lr.case_parts_merge, {
            "/improve": (THREE, {}), "1 merge 2 and 3": (report((1, "done"), (2, "done")), DONE_FILES)})
        self.assertEqual(self.failures(c), [])
        self.assertEqual(script.sent[1], "1 merge 2 and 3")

    def test_merge_that_still_reports_three_parts_fails(self):
        c, _ = self.run_case(lr.case_parts_merge, {
            "/improve": (THREE, {}), "1 merge": (report((1, "done"), (2, "done"), (3, "done")), DONE_FILES)})
        self.assertIn("a report for each of the 2 parts", [label for label, _ in self.failures(c)])

    def test_split_wants_three_reports(self):
        c, script = self.run_case(lr.case_parts_split, {
            "/improve": (TWO, {}), "1 split 2": (report((1, "done"), (2, "done"), (3, "done")), DONE_FILES)})
        self.assertEqual(self.failures(c), [])
        self.assertEqual(script.sent[1], "1 split 2")

    def test_a_blocked_part_must_say_why(self):
        text = report((1, "done"), (2, "blocked"), (3, "done")).replace(": the flag clashes with argparse", "")
        c, _ = self.run_case(lr.case_parts_split, {"/improve": (TWO, {}), "1 split": (text, DONE_FILES)})
        self.assertIn("every blocked part says why", [label for label, _ in self.failures(c)])

    def test_mega_prompt_card_is_checked_against_the_labelled_case(self):
        # A 3-part card for the 4-ask mega prompt fails the card check, whatever the run reports.
        c, script = self.run_case(lr.case_parts_mega, {
            "/improve": (THREE, {}), "1": (report((1, "done"), (2, "done"), (3, "done")), {})})
        self.assertTrue(script.sent[0].startswith("/improve few things for csvsummary"))
        [(_, _, passed, rep)] = c.cards
        self.assertFalse(passed)
        self.assertIn("FAIL part-count: expected 4 parts, the card has 3", rep)

    def test_a_part_is_found_by_its_rewrite_title(self):
        # Seen live: the part lines named only the checks; the asks were in the "Part n · title" lines.
        three = THREE.replace("prints HELLO, WORLD", "prints the greeting in capitals").replace(
            "notes.md describes mean and median", "the file describes mean and median")
        self.assertEqual((lr.part_with(three, "shout"), lr.part_with(three, "notes")), (2, 3))

    def test_report_seen_live_is_read(self):
        # Seen live: a bold check heading, and a merged part named in brackets before its status.
        text = ("Notes.\n\n**Done means check**\n\nPart 1 · done\n- met: x — y\n"
                "Part 2 (merged 2 and 3) · blocked: no shell in this session\n- not proven: z — not run\n"
                "Part 3 · sorted_copy helper · done\n- met: q — r")
        self.assertEqual(lr.parts_report(text), {1: ("done", ""), 2: ("blocked", "no shell in this session"),
                                                 3: ("done", "")})

    def test_report_parser(self):
        self.assertEqual(lr.parts_report(report((1, "done"), (2, "blocked"))),
                         {1: ("done", ""), 2: ("blocked", "the flag clashes with argparse")})
        self.assertEqual(lr.parts_report("Part 1 · done, but no check block"), {})


class ClaudeSessionsHaveNoShell(unittest.TestCase):
    def test_a_claude_reply_session_can_edit_the_sandbox_but_has_no_shell(self):
        opts = lr.case_options(claude_session, "claude-haiku-5-5")(plugin_dirs=["p"])
        cmd = claude_session.command(opts)
        self.assertEqual(cmd[cmd.index("--tools") + 1], "Read,Edit,Write,Glob,Grep,Skill")
        self.assertFalse(any(t.startswith(("Bash", "PowerShell")) for t in opts.allowed_tools))
        self.assertEqual((opts.model, opts.plugin_dirs), ("claude-haiku-5-5", ["p"]))



if __name__ == "__main__":
    unittest.main()
