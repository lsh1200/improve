"""Offline tests for the card-set runner's accounting: no model is called.

Tickets 17, 18 and 19 accept or reject their work on this table, so a wrong total or a shape
read off the wrong field would pass a bad skill or fail a good one.
"""

import unittest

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


MULTI = "/improve · 3 parts\n\nWhy: x"


def split_result(case, run, parts, count=True, merges=True, order=True):
    r = result(case, run, None, None)
    r.expected_parts, r.actual_parts = 3, parts
    r.split = {"count": count, "merges": merges, "order": order}
    return r


class SplitScores(unittest.TestCase):
    """Ticket 19's bold target: part count, merges and order right on every card of the labelled set."""

    def test_parts_on_the_card(self):
        self.assertEqual(ec.card_parts(MULTI), 3)
        self.assertEqual(ec.card_parts(CARD4), 1)
        self.assertIsNone(ec.card_parts("no card here"))

    def test_scores_come_from_the_part_rules(self):
        expect = {"parts": 3, "asks": {"a": "a"}, "groups": [["a"]]}
        self.assertEqual(ec.split_scores(expect, ["part-order", "no-caps"]),
                         {"count": True, "merges": True, "order": False})
        self.assertEqual(ec.split_scores({"shape": 4, "parts": 1}, ["part-order"]), {})

    def test_no_card_scores_nothing_right(self):
        expect = {"parts": 3, "asks": {"a": "a"}, "groups": [["a"]]}
        self.assertEqual(ec.split_scores(expect, ["session"]), {"count": False, "merges": False, "order": False})

    def test_totals_and_table(self):
        results = [split_result("card-m01", 1, 3), split_result("card-m01", 2, 2, count=False, merges=False),
                   split_result("card-m02", 1, 3, order=False)]
        t = ec.totals(results)
        self.assertEqual(t["split"], (1, 3))
        self.assertEqual(t["shape"], (0, 0))  # split cases label no single shape
        text = ec.render(results)
        self.assertIn("| card-m01 | 2 | 3 | 2 | no | yes |", text)
        self.assertIn("count, merges and order right 1/3", text)

    def test_shape_only_tables_stay_as_they_were(self):
        self.assertNotIn("merges", ec.render([result("card-a", 1, 4, 4)]))


class FakeDriver:
    """A driver whose session returns a fixed card: run_one end to end with no model."""

    class Options:
        pass

    def __init__(self, card):
        self.card = card

    def new_sandbox(self, practice):
        return "sandbox"

    def remove_sandbox(self, sandbox):
        pass

    def start(self, message, sandbox, options):
        from types import SimpleNamespace
        return SimpleNamespace(text=self.card, wall_s=1.0, tokens=10, cost_usd=0.0)


class RunOne(unittest.TestCase):
    def setUp(self):
        import sys
        from pathlib import Path
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import test_check_card
        self.tc = test_check_card
        import eval_cases
        self.cases = eval_cases

    def case(self, expect, message="/improve find out why the region lines miss Revenue, fix it, and update the README"):
        return self.cases.CardCase(dir=None, name="card-x", message=message, expect=expect, judge_items={})

    def test_split_case_is_scored_from_the_card(self):
        r = ec.run_one(FakeDriver(self.tc.MULTI_CARD), self.case(dict(self.tc.MULTI_EXPECT)), 1, {})
        self.assertEqual((r.expected_parts, r.actual_parts), (3, 3))
        self.assertEqual(r.split, {"count": True, "merges": True, "order": True})
        self.assertTrue(r.passed, r.failed_rules)

    def test_wrong_order_is_scored(self):
        expect = dict(self.tc.MULTI_EXPECT, after=[["readme", "cause"]])
        r = ec.run_one(FakeDriver(self.tc.MULTI_CARD), self.case(expect), 1, {})
        self.assertEqual(r.split, {"count": True, "merges": True, "order": False})

    def test_a_skipped_rule_does_not_fail_the_card(self):
        # A case that doesn't say whether the work changes code skips the fix-it rule; that is no failure.
        r = ec.run_one(FakeDriver(self.tc.GOOD_CARD), self.case({"shape": 4},
                       "/improve add a --verbose flag to cli.py that prints each row"), 1, {})
        self.assertNotIn("fix-it-lines", r.failed_rules)
        self.assertEqual(r.failed_rules, [])


if __name__ == "__main__":
    unittest.main()
