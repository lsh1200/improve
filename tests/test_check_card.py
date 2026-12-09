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

Bold
> Also make --verbose print the row number and flag rows that fail to parse, with a test for each.

Reply: 1 Run · 2 Run bold · 3 Edit · 4 Cancel · or type a change
"""

SEND_YOURSELF_CARD = """/improve · Align first (2) · runner-up: Just do it (4) · Skill: /to-spec, only you can start it (your prompt)

Why: you named /to-spec, which only you can start. Assumed: nothing. Looked up: .claude/skills/to-spec/SKILL.md.

You want: the CSV summary plan turned into a spec you can file.

Send this yourself: `/to-spec the CSV summary tool: add a --verbose flag and a per-column report`

Rewrite
> Write a spec for the CSV summary tool covering a --verbose flag and a per-column report.
> Done means: the spec names each change, its acceptance check and what is out of scope.

Bold
> Also propose a better way first if one exists, and list the open questions all at once.

Reply: 1 Run the written-out version · 2 Run it bold · 4 Cancel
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

    def test_send_yourself_card_passes(self):
        code, verdicts, out = run_checker(SEND_YOURSELF_CARD, "--shape", "2", "--runner-up", "4",
                                          "--skill", "/to-spec", "--send-yourself")
        self.assertEqual(code, 0, out)

    def test_expected_runner_up_skill_and_already_strong(self):
        card = GOOD_CARD.replace("Just do it (4) · runner-up: none · Skill: none, improve writes the prompt (built-in)",
                                 "Just do it (4) · already strong · runner-up: Look, don't touch (3) · Skill: pstack:poteto-mode (built-in)")
        code, verdicts, out = run_checker(card, "--shape", "4", "--runner-up", "3", "--skill", "poteto-mode", "--already-strong")
        self.assertEqual(code, 0, out)

    def test_shape_can_be_left_out(self):
        # A live case may not know the shape (a slash-only skill card); the header must still name a real one.
        code, _, out = run_checker(GOOD_CARD)
        self.assertEqual(code, 0, out)

    def test_unknown_shape_fails_without_expected_shape(self):
        card = GOOD_CARD.replace("Just do it (4) ·", "Do it fast (13) ·")
        code, verdicts, out = run_checker(card)
        self.assertEqual(verdicts.get("shape"), "FAIL", out)

    def test_shape_can_be_given_by_name(self):
        code, _, out = run_checker(GOOD_CARD, "--shape", "Just do it")
        self.assertEqual(code, 0, out)


PROPOSAL_CARD = GOOD_CARD.replace(
    "Reply: 1 Run · 2 Run bold · 3 Edit · 4 Cancel · or type a change",
    "Proposal: save as a default: leave every change uncommitted for me to review.\n\n"
    "Reply: 1 Run · 2 Run bold · 3 Edit · 4 Cancel · 5 Save the proposal · or type a change")


class Proposal(unittest.TestCase):
    def assert_proposal_fails(self, card):
        code, verdicts, out = run_checker(card, "--shape", "4")
        self.assertEqual({n for n, v in verdicts.items() if v == "FAIL"}, {"proposal"}, out)

    def test_a_card_with_one_proposal_passes(self):
        code, _, out = run_checker(PROPOSAL_CARD, "--shape", "4")
        self.assertEqual(code, 0, out)

    def test_two_proposals_fail(self):
        self.assert_proposal_fails(PROPOSAL_CARD.replace(
            "Proposal:", "Proposal: save an inventory entry: x → y · found in session list\nProposal:"))

    def test_a_proposal_away_from_the_reply_line_fails(self):
        line = "Proposal: save as a default: leave every change uncommitted for me to review.\n\n"
        self.assert_proposal_fails(PROPOSAL_CARD.replace(line, "").replace("Bold\n", line + "Bold\n"))

    def test_a_proposal_without_5_fails(self):
        self.assert_proposal_fails(PROPOSAL_CARD.replace(" · 5 Save the proposal", ""))

    def test_5_without_a_proposal_fails(self):
        self.assert_proposal_fails(GOOD_CARD.replace("4 Cancel ·", "4 Cancel · 5 Save the proposal ·"))

    def test_a_slash_only_card_with_a_proposal_passes(self):
        card = SEND_YOURSELF_CARD.replace(
            "Reply: 1 Run the written-out version · 2 Run it bold · 4 Cancel",
            "Proposal: save as a default: leave every change uncommitted for me to review.\n\n"
            "Reply: 1 Run the written-out version · 2 Run it bold · 4 Cancel · 5 Save the proposal")
        code, _, out = run_checker(card, "--shape", "2", "--runner-up", "4", "--skill", "/to-spec", "--send-yourself")
        self.assertEqual(code, 0, out)

    def test_skill_md_gives_the_same_lines(self):
        skill = open(os.path.join(os.path.dirname(CHECKER), "..", "SKILL.md"), encoding="utf-8").read()
        self.assertIn("Reply: 1 Run · 2 Run bold · 3 Edit · 4 Cancel · 5 Save the proposal · or type a change", skill)
        self.assertIn("`Proposal: save as a default: ", skill)
        self.assertIn("`Proposal: save an inventory entry: ", skill)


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
        card = GOOD_CARD.replace("Reply: 1 Run · 2 Run bold · 3 Edit · 4 Cancel · or type a change", "Reply: 1 Run · 2 Run bold · 3 Edit · or type a change")
        self.assert_only_rule_fails(card, "reply-line")

    def test_reply_line_offers_bold(self):
        # Bold is offered on every card, so `2` must be on every reply line.
        card = GOOD_CARD.replace("1 Run · 2 Run bold · 3 Edit", "1 Run · 3 Edit")
        self.assert_only_rule_fails(card, "reply-line")

    def test_bold_section(self):
        # Every card carries a Bold section between the rewrite and the reply line.
        card = GOOD_CARD.replace("Bold\n> Also make --verbose print the row number and flag rows that fail to parse, with a test for each.\n\n", "")
        self.assertNotEqual(card, GOOD_CARD)
        self.assert_only_rule_fails(card, "section-order")

    def test_bold_section_has_text(self):
        card = GOOD_CARD.replace("> Also make --verbose print the row number and flag rows that fail to parse, with a test for each.\n", "")
        self.assert_only_rule_fails(card, "section-order")

    def test_runner_up_in_header(self):
        # Henry reads the runner-up to see which other situation was close.
        card = GOOD_CARD.replace(" · runner-up: none", "")
        self.assert_only_rule_fails(card, "runner-up")

    def test_runner_up_is_a_named_shape(self):
        card = GOOD_CARD.replace("runner-up: none", "runner-up: Do it fast (13)")
        self.assert_only_rule_fails(card, "runner-up")

    def test_expected_runner_up(self):
        # On a labelled tie the runner-up is part of the answer.
        code, verdicts, out = run_checker(GOOD_CARD, "--shape", "4", "--runner-up", "3")
        self.assertNotEqual(code, 0, out)
        self.assertEqual({n for n, v in verdicts.items() if v == "FAIL"}, {"runner-up"}, out)

    def test_skill_names_its_source(self):
        # Henry needs to know whether a skill came from his inventory or the built-in one.
        card = GOOD_CARD.replace("Skill: none, improve writes the prompt (built-in)", "Skill: none, improve writes the prompt")
        self.assert_only_rule_fails(card, "skill")

    def test_skill_in_header(self):
        card = GOOD_CARD.replace(" · Skill: none, improve writes the prompt (built-in)", "")
        self.assert_only_rule_fails(card, "skill")

    def test_expected_skill(self):
        code, verdicts, out = run_checker(GOOD_CARD, "--shape", "4", "--skill", "pstack:correct")
        self.assertNotEqual(code, 0, out)
        self.assertEqual({n for n, v in verdicts.items() if v == "FAIL"}, {"skill"}, out)

    def test_already_strong_expected(self):
        code, verdicts, out = run_checker(GOOD_CARD, "--shape", "4", "--already-strong")
        self.assertNotEqual(code, 0, out)
        self.assertEqual({n for n, v in verdicts.items() if v == "FAIL"}, {"already-strong"}, out)

    def test_already_strong_not_expected(self):
        # Marking a weak prompt "already strong" would skip the rewrite it needs.
        card = GOOD_CARD.replace("Just do it (4) · runner-up", "Just do it (4) · already strong · runner-up")
        self.assert_only_rule_fails(card, "already-strong")

    def test_send_yourself_reply_line(self):
        # A slash-only skill cannot be edited into a typed run: the reply line offers 1, 2 and 4 only.
        card = SEND_YOURSELF_CARD.replace("Reply: 1 Run the written-out version · 2 Run it bold · 4 Cancel",
                                          "Reply: 1 Run · 2 Run bold · 3 Edit · 4 Cancel · or type a change")
        self.assert_only_rule_fails(card, "send-yourself", shape="2")

    def test_send_yourself_expected(self):
        code, verdicts, out = run_checker(GOOD_CARD, "--shape", "4", "--send-yourself")
        self.assertNotEqual(code, 0, out)
        self.assertEqual({n for n, v in verdicts.items() if v == "FAIL"}, {"send-yourself"}, out)

    def test_send_yourself_line_shows_the_command(self):
        card = SEND_YOURSELF_CARD.replace("Send this yourself: `/to-spec the CSV", "Send this yourself: to-spec the CSV").replace("column report`", "column report")
        self.assert_only_rule_fails(card, "send-yourself", shape="2")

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

    def test_adjacent_acronyms(self):
        # Seen in a live card (s09, ticket 17): "an HTTP API" is two names side by side, not shouting.
        self.assert_passes(GOOD_CARD.replace("Be empirical:", "Upload through the finance share's HTTP API. Be empirical:"))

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


class RunnerSeam(unittest.TestCase):
    # Ticket 16's card-set runner calls check() with only the keys a case's expect.json has;
    # a missing key means "not expected", never a crash.
    def test_check_with_only_a_shape(self):
        import argparse
        sys.path.insert(0, os.path.dirname(CHECKER))
        import check_card
        results = dict(check_card.check(GOOD_CARD, argparse.Namespace(shape=4)))
        self.assertEqual({k for k, v in results.items() if v is not None}, set(), results)


if __name__ == "__main__":
    unittest.main()
