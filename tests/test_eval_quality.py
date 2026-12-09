"""Offline tests for the quality loop's numbers: no model is called.

The ship bar counts a gap inside the run-to-run spread as a tie, so the verdict must not call a
noisy gap a win, and must call a clear one a win.
"""

import unittest

import eval_quality as q


class Verdict(unittest.TestCase):
    def test_gap_wider_than_both_spreads_is_a_win(self):
        v = q.compare([0.25, 0.5, 0.25], [1.0, 0.75, 1.0])
        self.assertAlmostEqual(v.gap, 0.5833, places=3)
        self.assertAlmostEqual(v.spread, 0.25)
        self.assertEqual(v.verdict, "improve higher")

    def test_gap_inside_the_spread_is_a_tie(self):
        # One raw run scored 1.0: the arms overlap, so +0.17 is noise.
        v = q.compare([0.5, 1.0, 0.5], [0.75, 0.75, 1.0])
        self.assertEqual(v.verdict, "tie")

    def test_gap_equal_to_the_spread_is_a_tie(self):
        v = q.compare([0.0, 0.5, 0.5], [0.75, 1.0, 0.75])
        self.assertAlmostEqual(v.gap, v.spread)
        self.assertEqual(v.verdict, "tie")

    def test_raw_clearly_higher_is_reported_as_lower(self):
        v = q.compare([1.0, 1.0, 1.0], [0.25, 0.25, 0.5])
        self.assertEqual(v.verdict, "improve lower")

    def test_identical_runs_and_no_gap_is_a_tie(self):
        self.assertEqual(q.compare([1.0] * 3, [1.0] * 3).verdict, "tie")

    def test_arm_summary(self):
        a = q.arm([0.25, 0.75, 0.5])
        self.assertEqual((a.mean, a.low, a.high, a.range), (0.5, 0.25, 0.75, 0.5))


class PluginEvalCommand(unittest.TestCase):
    def test_runs_may_edit_the_project(self):
        # prompt.md's allowed_tools does not grant Edit or Write; without --allow-tools the run can only read,
        # and both arms end with "I couldn't make any changes" (first trial run, 2026-12-09).
        cmd = q.plugin_eval_cmd("vague-summary", 3, 30, q.Path("out"), 6)
        granted = cmd[cmd.index("--allow-tools") + 1:]
        self.assertIn("Edit", granted)
        self.assertIn("Write", granted)

    def test_no_shell_grant(self):
        # A Bash or PowerShell grant makes every run refuse to start on native Windows (no sandbox backend).
        cmd = q.plugin_eval_cmd("vague-summary", 3, 30, q.Path("out"), 6)
        self.assertFalse([a for a in cmd if a.startswith(("Bash", "PowerShell"))])

    def test_report_stays_local_with_a_cost_cap(self):
        cmd = q.plugin_eval_cmd("vague-summary", 3, 30, q.Path("out"), 6)
        self.assertIn("--no-publish", cmd)
        self.assertEqual(cmd[cmd.index("--max-cost-usd") + 1], "30")


if __name__ == "__main__":
    unittest.main()
