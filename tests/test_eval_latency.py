"""Offline tests for the card-latency summary: no model is called.

The spec's final report quotes the time and tokens from typing `/improve` to the card; the median
and the worst must come from the runs, and look-ups must not be counted as skill loading.
"""

import unittest

import eval_latency as lat


class Summary(unittest.TestCase):
    def test_median_and_worst(self):
        s = lat.median_and_worst([30.0, 20.0, 50.0, 25.0])
        self.assertEqual(s, (27.5, 50.0))

    def test_odd_count(self):
        self.assertEqual(lat.median_and_worst([3, 1, 2]), (2, 3))


class ToolCalls(unittest.TestCase):
    def test_skill_reads_and_lookups_are_counted_apart(self):
        calls = [
            {"name": "Read", "input": {"file_path": "C:\\sbx\\.claude\\skills\\improve\\references\\shapes.md"}},
            {"name": "Read", "input": {"file_path": "C:/sbx/.claude/skills/improve/references/writing.md"}},
            {"name": "Grep", "input": {"pattern": "By product"}},
            {"name": "Read", "input": {"file_path": "C:\\sbx\\csvsummary\\cli.py"}},
        ]
        self.assertEqual(lat.classify(calls), {"skill_reads": 2, "lookups": 2, "shell_calls": 0})

    def test_skill_read_through_the_shell_counts_as_skill_loading(self):
        # Seen 2026-12-09: half the cards read the references with `cat` in one Bash call, and each Bash call
        # took 15-35 s to start on this machine, against about 1 s for Read calls.
        calls = [
            {"name": "Bash", "input": {"command": 'cd "C:/sbx" && cat .claude/skills/improve/references/shapes.md'}},
            {"name": "Bash", "input": {"command": 'cd "C:/sbx" && cat csvsummary/cli.py'}},
        ]
        self.assertEqual(lat.classify(calls), {"skill_reads": 1, "lookups": 1, "shell_calls": 2})


if __name__ == "__main__":
    unittest.main()
