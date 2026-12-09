"""Offline tests for the card-set runner's accounting: no model is called.

Tickets 17, 18 and 19 accept or reject their work on this table, so a wrong total or a shape
read off the wrong field would pass a bad skill or fail a good one.
"""

import io
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import eval_cards as ec

CARD4 = "/improve · Just do it (4) · runner-up: none · Skill: none, improve writes the prompt (built-in)\n\nWhy: x"
CARD3 = "/improve · Look, don't touch (3) · runner-up: Catch me up (8) · Skill: none\n\nWhy: x"


class ShapeOnTheCard(unittest.TestCase):
    def test_reads_the_number_in_the_header(self):
        self.assertEqual(ec.card_shape(CARD4), 4)
        self.assertEqual(ec.card_shape(CARD3), 3)

    def test_runner_up_number_is_not_the_shape(self):
        self.assertEqual(ec.card_shape("/improve · Align first (2) · runner-up: Just do it (4)"), 2)

    def test_no_card_has_no_shape(self):
        self.assertIsNone(ec.card_shape("I need more information before I can help."))


class JudgeVerdict(unittest.TestCase):
    def test_first_word_decides(self):
        self.assertTrue(ec.parse_verdict("PASS\nThe Done means names a test."))
        self.assertFalse(ec.parse_verdict("FAIL - nothing to run"))

    def test_unclear_answer_fails(self):
        self.assertFalse(ec.parse_verdict("It mostly passes, I think."))

    def test_one_call_grades_every_item(self):
        # Token budget: one judge call per card, not one per item and vote.
        answer = "checkable-done: PASS - names a test\nnames-files: FAIL - no paths\n"
        self.assertEqual(ec.parse_items(answer, ["checkable-done", "names-files"]),
                         {"checkable-done": True, "names-files": False})

    def test_an_item_the_judge_skipped_fails(self):
        self.assertEqual(ec.parse_items("checkable-done: PASS", ["checkable-done", "names-files"]),
                         {"checkable-done": True, "names-files": False})

    def test_judge_call_is_tool_free_with_its_own_short_system_prompt(self):
        cmd = ec.judge_command()
        self.assertEqual(cmd[cmd.index("--tools") + 1], "")
        self.assertIn("--system-prompt", cmd)
        self.assertIn("--strict-mcp-config", cmd)


def result(case, run, expected, actual, failed_rules=(), judge=None):
    return ec.CardResult(case=case, run=run, expected_shape=expected, actual_shape=actual,
                         failed_rules=list(failed_rules), judge=judge or {}, wall_s=20.0, tokens=100000,
                         cost_usd=0.5, card="")


class AccuracyTable(unittest.TestCase):
    def setUp(self):
        self.results = [
            result("card-a", 1, 4, 4, judge={"done": True}),
            result("card-a", 2, 4, 4, failed_rules=["no-caps"], judge={"done": True}),
            result("card-b", 1, 3, 4, failed_rules=["shape"], judge={}),
            result("card-b", 2, 3, 3),
        ]

    def test_totals(self):
        t = ec.totals(self.results)
        self.assertEqual(t["shape"], (3, 4))
        self.assertEqual(t["checker"], (2, 4))
        self.assertEqual(t["judge"], (2, 2))
        self.assertEqual(t["cards"], (2, 4))  # a card passes when every rule and every judge item passes

    def test_table_has_one_line_per_case_and_run_and_a_totals_line(self):
        text = ec.render(self.results)
        self.assertEqual(sum(1 for l in text.splitlines() if l.startswith("| card-")), 4)
        self.assertIn("| card-b | 1 | 3 | 4 | FAIL shape |", text)
        self.assertIn("shape 3/4", text)
        self.assertIn("cards passing 2/4", text)

    def test_a_judge_failure_fails_the_card(self):
        r = result("card-c", 1, 4, 4, judge={"done": False})
        self.assertFalse(r.passed)


class Expectations(unittest.TestCase):
    def test_expect_json_becomes_checker_args(self):
        args = ec.checker_args({"shape": 4, "runner_up": None, "parts": 2})
        self.assertEqual((args.shape, args.runner_up, args.parts), (4, None, 2))

    def test_the_raw_prompt_reaches_the_checker(self):
        # The language and long-paste rules judge the card against the prompt Henry typed,
        # without `/improve` and its flags; without it they silently check nothing.
        args = ec.checker_args({"shape": 4}, "/improve !go 帮我修好\nsecond line")
        self.assertEqual(args.prompt, "帮我修好\nsecond line")


class FakeDriver:
    """A driver whose sessions return a fixed card at once; `fail` names cases whose session crashes."""

    class Options:
        model, effort = "fake", None

    class RateLimited(Exception):
        pass

    def __init__(self, out=None, fail=()):
        self.out, self.fail, self.started, self.seen_on_disk = out, set(fail), [], []

    def new_sandbox(self, files):
        return None

    def remove_sandbox(self, sandbox):
        pass

    def start(self, message, sandbox, options):
        if self.out is not None:  # what was already saved when this session began
            self.seen_on_disk.append(sorted(p.name for p in self.out.glob("*.json")))
        self.started.append(message)
        case = next(c for c in CASES if c in message.replace(" ", "-") or CASE_WORDS[c] in message)
        if case in self.fail:
            raise RuntimeError("Free usage limit reached")
        shape = ec.eval_cases.load_card(ec.REPO / "evals" / "cards" / case).expect["shape"]
        text = f"/improve · Shape ({shape}) · runner-up: none · Skill: none\n\nWhy: x"
        return mock.Mock(text=text, wall_s=1.0, tokens=10, cost_usd=0.0)


CASES = ["w-cleanup", "w-strong"]
CASE_WORDS = {"w-cleanup": "old and clunky", "w-strong": "--top N"}


class SavedAsItGoes(unittest.TestCase):
    """A stop or a rate limit mid-set must not lose the cards that already came back, and a rerun with the same
    --out runs only what is missing."""

    def setUp(self):
        results = ec.REPO / "evals" / "results"
        results.mkdir(parents=True, exist_ok=True)
        self.out = Path(tempfile.mkdtemp(prefix="test-eval-cards-", dir=results))
        self.addCleanup(shutil.rmtree, self.out, True)

    def run_main(self, driver, runs=1):
        with mock.patch.object(ec.drivers, "load", return_value=driver), \
             mock.patch.object(ec.drivers, "with_backoff", side_effect=lambda d, call, *a, **k: call(*a, **k)), \
             mock.patch.object(ec, "judge", return_value=({}, 0.0, "")), \
             mock.patch("sys.stdout", new_callable=lambda: io.TextIOWrapper(io.BytesIO())):
            return ec.main(["--only", *CASES, "--runs", str(runs), "-j", "1", "--out", str(self.out)])

    def test_each_card_is_saved_when_its_session_returns(self):
        driver = FakeDriver(out=self.out)
        self.run_main(driver)
        self.assertEqual(driver.seen_on_disk, [[], ["card-w-cleanup-run1.json"]])

    def test_a_rerun_skips_saved_cards_and_reports_them_all(self):
        self.run_main(FakeDriver())
        again = FakeDriver()
        self.run_main(again)
        self.assertEqual(again.started, [])
        report = (self.out / "report.md").read_text(encoding="utf-8")
        self.assertIn("| card-w-cleanup | 1 |", report)
        self.assertIn("| card-w-strong | 1 |", report)

    def test_a_crashed_session_is_reported_and_run_again(self):
        self.run_main(FakeDriver(fail={"w-strong"}))
        self.assertIn("card-w-strong run 1 error", (self.out / "report.md").read_text(encoding="utf-8"))
        again = FakeDriver()
        self.run_main(again)
        self.assertEqual(len(again.started), 1)
        self.assertIn("--top N", again.started[0])

    def test_a_stop_file_starts_no_new_session_and_a_rerun_finishes_the_set(self):
        (self.out / "STOP").write_text("", encoding="utf-8")
        stopped = FakeDriver()
        self.assertEqual(self.run_main(stopped), 1)
        self.assertEqual(stopped.started, [])
        self.assertIn("2 cards not run", (self.out / "report.md").read_text(encoding="utf-8"))
        (self.out / "STOP").unlink()
        again = FakeDriver()
        self.run_main(again)
        self.assertEqual(len(again.started), 2)

    def test_the_runner_records_its_own_process_id(self):
        self.run_main(FakeDriver())
        self.assertEqual((self.out / "runner.pid").read_text(encoding="utf-8").strip(), str(os.getpid()))

    def test_more_runs_later_adds_only_the_new_runs(self):
        self.run_main(FakeDriver())
        again = FakeDriver()
        self.run_main(again, runs=2)
        self.assertEqual(len(again.started), 2)
        self.assertIn("| card-w-cleanup | 2 |", (self.out / "report.md").read_text(encoding="utf-8"))


class FakeDriver:
    """A driver whose sessions return a fixed card at once; `fail` names cases whose session crashes."""

    class Options:
        model, effort = "fake", None

    class RateLimited(Exception):
        pass

    def __init__(self, out=None, fail=()):
        self.out, self.fail, self.started, self.seen_on_disk = out, set(fail), [], []

    def new_sandbox(self, files):
        return None

    def remove_sandbox(self, sandbox):
        pass

    def start(self, message, sandbox, options):
        if self.out is not None:  # what was already saved when this session began
            self.seen_on_disk.append(sorted(p.name for p in self.out.glob("*.json")))
        self.started.append(message)
        case = next(c for c in CASES if c in message.replace(" ", "-") or CASE_WORDS[c] in message)
        if case in self.fail:
            raise RuntimeError("Free usage limit reached")
        shape = ec.eval_cases.load_card(ec.REPO / "evals" / "cards" / case).expect["shape"]
        text = f"/improve · Shape ({shape}) · runner-up: none · Skill: none\n\nWhy: x"
        return mock.Mock(text=text, wall_s=1.0, tokens=10, cost_usd=0.0)


CASES = ["s06-bed", "s12-dead-code"]
CASE_WORDS = {"s06-bed": "going to bed", "s12-dead-code": "dead code"}


class CardOnly(unittest.TestCase):
    def test_a_claude_card_session_can_read_but_not_write_or_run(self):
        import claude_session
        opts = ec.card_options(claude_session, "claude-haiku-5-5")
        self.assertEqual(opts.model, "claude-haiku-5-5")
        self.assertEqual(opts.tools, list(ec.CARD_TOOLS))
        self.assertEqual(opts.allowed_tools, list(ec.CARD_TOOLS))
        self.assertFalse(opts.persist)

    def test_a_driver_without_those_options_keeps_its_own(self):
        self.assertEqual(ec.card_options(FakeDriver(), None).model, "fake")


class SavedAsItGoes(unittest.TestCase):
    """A stop or a rate limit mid-set must not lose the cards that already came back, and a rerun with the same
    --out runs only what is missing."""

    def setUp(self):
        results = ec.REPO / "evals" / "results"
        results.mkdir(parents=True, exist_ok=True)
        self.out = Path(tempfile.mkdtemp(prefix="test-eval-cards-", dir=results))
        self.addCleanup(shutil.rmtree, self.out, True)

    def run_main(self, driver, runs=1):
        with mock.patch.object(ec.drivers, "load", return_value=driver), \
             mock.patch.object(ec.drivers, "with_backoff", side_effect=lambda d, call, *a, **k: call(*a, **k)), \
             mock.patch.object(ec, "judge", return_value=({}, 0.0)), \
             mock.patch("sys.stdout", new_callable=lambda: io.TextIOWrapper(io.BytesIO())):
            return ec.main(["--only", *CASES, "--runs", str(runs), "-j", "1", "--out", str(self.out)])

    def test_each_card_is_saved_when_its_session_returns(self):
        driver = FakeDriver(out=self.out)
        self.run_main(driver)
        self.assertEqual(driver.seen_on_disk, [[], ["card-s06-bed-run1.json"]])

    def test_a_rerun_skips_saved_cards_and_reports_them_all(self):
        self.run_main(FakeDriver())
        again = FakeDriver()
        self.run_main(again)
        self.assertEqual(again.started, [])
        report = (self.out / "report.md").read_text(encoding="utf-8")
        self.assertIn("| card-s06-bed | 1 |", report)
        self.assertIn("| card-s12-dead-code | 1 |", report)

    def test_a_crashed_session_is_reported_and_run_again(self):
        self.run_main(FakeDriver(fail={"s12-dead-code"}))
        self.assertIn("card-s12-dead-code run 1 error", (self.out / "report.md").read_text(encoding="utf-8"))
        again = FakeDriver()
        self.run_main(again)
        self.assertEqual(len(again.started), 1)
        self.assertIn("dead code", again.started[0])

    def test_a_stop_file_starts_no_new_session_and_a_rerun_finishes_the_set(self):
        (self.out / "STOP").write_text("", encoding="utf-8")
        stopped = FakeDriver()
        self.assertEqual(self.run_main(stopped), 1)
        self.assertEqual(stopped.started, [])
        self.assertIn("2 cards not run", (self.out / "report.md").read_text(encoding="utf-8"))
        (self.out / "STOP").unlink()
        again = FakeDriver()
        self.run_main(again)
        self.assertEqual(len(again.started), 2)

    def test_the_runner_records_its_own_process_id(self):
        self.run_main(FakeDriver())
        self.assertEqual((self.out / "runner.pid").read_text(encoding="utf-8").strip(), str(os.getpid()))

    def test_more_runs_later_adds_only_the_new_runs(self):
        self.run_main(FakeDriver())
        again = FakeDriver()
        self.run_main(again, runs=2)
        self.assertEqual(len(again.started), 2)
        self.assertIn("| card-s06-bed | 2 |", (self.out / "report.md").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
