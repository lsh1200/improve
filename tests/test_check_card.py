"""Tests for the card checker, driven through its command line.

Each rule gets one card that breaks only that rule, so a rule that stops catching its
fault (or starts flagging a good card) fails here before a real card slips past it.
"""

import os
import subprocess
import sys
import tempfile
import unittest

CHECKER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "check_card.py")

GOOD_CARD = """\
/improve · Just do it (4) · runner-up: none · Skill: none, improve writes the prompt (built-in)

Why: a clear, small task with one deliverable. Assumed: "the CLI" is cli.py. Looked up: cli.py, test_cli.py.

You want: cli.py to accept a --verbose flag that prints each row it reads.

Rewrite
> Add a --verbose flag to cli.py that prints each CSV row as it is read; without the flag the output
> stays exactly as it is now. Be empirical: run it on sample.csv with and without the flag.
> Done means: `python cli.py sample.csv --verbose` prints every row and then the summary, the run
> without the flag matches today's output byte for byte, and test_cli.py passes.
> Proof to show: both commands' output.

Reply: 1 Run · 3 Edit · 4 Cancel · or type a change
"""


def run_checker(card, *args, via_file=False):
    """Run the checker on a card; return (exit code, {rule: 'PASS'|'FAIL'}, stdout)."""
    cmd = [sys.executable, CHECKER, *args]
    if via_file:
        with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False, encoding="utf-8") as f:
            f.write(card)
        try:
            proc = subprocess.run(cmd + [f.name], capture_output=True, text=True, encoding="utf-8")
        finally:
            os.unlink(f.name)
    else:
        proc = subprocess.run(cmd, input=card, capture_output=True, text=True, encoding="utf-8")
    verdicts = {}
    for line in proc.stdout.splitlines():
        parts = line.split(None, 2)
        if len(parts) >= 2 and parts[0] in ("PASS", "FAIL"):
            verdicts[parts[1].rstrip(":")] = parts[0]
    return proc.returncode, verdicts, proc.stdout + proc.stderr


class GoodCardPasses(unittest.TestCase):
    def test_every_rule_passes_and_exit_is_zero(self):
        code, verdicts, out = run_checker(GOOD_CARD, "--shape", "4")
        self.assertEqual(code, 0, out)
        self.assertTrue(verdicts, out)
        self.assertEqual(set(verdicts.values()), {"PASS"}, out)

    def test_card_can_come_from_a_file(self):
        code, verdicts, out = run_checker(GOOD_CARD, "--shape", "4", via_file=True)
        self.assertEqual(code, 0, out)
        self.assertEqual(set(verdicts.values()), {"PASS"}, out)

    def test_shape_can_be_given_by_name(self):
        code, _, out = run_checker(GOOD_CARD, "--shape", "Just do it")
        self.assertEqual(code, 0, out)


class OneFailingCardPerRule(unittest.TestCase):
    def assert_only_rule_fails(self, card, rule, shape="4"):
        code, verdicts, out = run_checker(card, "--shape", shape)
        self.assertNotEqual(code, 0, out)
        self.assertEqual(verdicts.get(rule), "FAIL", out)
        failed = {name for name, v in verdicts.items() if v == "FAIL"}
        self.assertEqual(failed, {rule}, out)

    def test_section_order(self):
        # "You want" before "Why": Henry reads the restate before the reasoning it rests on.
        why = "Why: a clear, small task with one deliverable. Assumed: \"the CLI\" is cli.py. Looked up: cli.py, test_cli.py.\n\n"
        want = "You want: cli.py to accept a --verbose flag that prints each row it reads.\n\n"
        card = GOOD_CARD.replace(why + want, want + why)
        self.assertNotEqual(card, GOOD_CARD)
        self.assert_only_rule_fails(card, "section-order")

    def test_section_order_needs_every_section(self):
        card = GOOD_CARD.replace("You want: cli.py to accept a --verbose flag that prints each row it reads.\n\n", "")
        self.assert_only_rule_fails(card, "section-order")

    def test_reply_line(self):
        # Without "4 Cancel" Henry has no way to stop the run from the card.
        card = GOOD_CARD.replace("Reply: 1 Run · 3 Edit · 4 Cancel · or type a change", "Reply: 1 Run · 3 Edit · or type a change")
        self.assert_only_rule_fails(card, "reply-line")

    def test_reply_line_is_last(self):
        card = GOOD_CARD + "\nLet me know what you think!\n"
        self.assert_only_rule_fails(card, "reply-line")

    def test_done_means(self):
        card = GOOD_CARD.replace("> Done means: ", "> Then ")
        self.assert_only_rule_fails(card, "done-means")

    def test_no_placeholders_square(self):
        card = GOOD_CARD.replace("on sample.csv", "on [...]")
        self.assert_only_rule_fails(card, "no-placeholders")

    def test_no_placeholders_curly(self):
        card = GOOD_CARD.replace("on sample.csv", "on {input file}")
        self.assert_only_rule_fails(card, "no-placeholders")

    def test_no_placeholders_angle_quotes(self):
        card = GOOD_CARD.replace("on sample.csv", "on ‹your CSV›")
        self.assert_only_rule_fails(card, "no-placeholders")

    def test_no_thinking_lines(self):
        card = GOOD_CARD.replace("> Proof to show:", "> Think step by step before you start.\n> Proof to show:")
        self.assert_only_rule_fails(card, "no-thinking")

    def test_no_show_your_reasoning(self):
        card = GOOD_CARD.replace("> Proof to show: both commands' output.", "> Proof to show: both commands' output, and show your reasoning.")
        self.assert_only_rule_fails(card, "no-thinking")

    def test_no_caps_must(self):
        card = GOOD_CARD.replace("without the flag the output", "without the flag the output MUST")
        self.assert_only_rule_fails(card, "no-caps")

    def test_no_shouting(self):
        card = GOOD_CARD.replace("Be empirical:", "DO NOT GUESS. Be empirical:")
        self.assert_only_rule_fails(card, "no-caps")

    def test_expected_shape(self):
        card = GOOD_CARD.replace("/improve · Just do it (4) · runner-up: none", "/improve · Aim high (5) · runner-up: Just do it (4)")
        self.assert_only_rule_fails(card, "shape")


class LegitimateTextIsNotFlagged(unittest.TestCase):
    def assert_passes(self, card):
        code, verdicts, out = run_checker(card, "--shape", "4")
        self.assertEqual(code, 0, out)

    def test_acronyms_and_code_identifiers(self):
        # Field acronyms and constants in code spans are names, not shouting.
        self.assert_passes(GOOD_CARD.replace("Be empirical:", "Keep `MAX_ROWS` and the CSV/API names. Be empirical:"))

    def test_code_braces_and_links(self):
        self.assert_passes(GOOD_CARD.replace(
            "Be empirical:",
            "Keep the `{\"rows\": n}` JSON shape; see [the CLI docs](https://example.com/cli). Be empirical:"))

    def test_quoted_format_string(self):
        # Seen in a live card: quoting existing code is not a placeholder.
        self.assert_passes(GOOD_CARD.replace("Looked up: cli.py,", 'Looked up: greet.py (returns f"Hello, {name}"), cli.py,'))

    def test_fenced_card_fails(self):
        # Seen in a live card: a card wrapped in a code fence does not start with its header.
        code, verdicts, out = run_checker("```\n" + GOOD_CARD + "```\n", "--shape", "4")
        self.assertNotEqual(code, 0, out)
        self.assertEqual(verdicts.get("section-order"), "FAIL", out)

    def test_long_paste_line(self):
        self.assert_passes(GOOD_CARD.replace("> Add a --verbose", "> <chat: 40 lines, passed on unchanged>\n> Add a --verbose"))


if __name__ == "__main__":
    unittest.main()
