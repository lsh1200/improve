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


if __name__ == "__main__":
    unittest.main()
