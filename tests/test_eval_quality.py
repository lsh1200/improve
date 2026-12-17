"""Offline tests for the quality loop's numbers: no model is called.

The ship bar counts a gap inside the run-to-run spread as a tie, so the verdict must not call a
noisy gap a win, and must call a clear one a win.
"""

import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import threading
import unittest
from unittest import mock

import eval_quality as q

RESULTS = q.EVALS / "results"  # inside the home folder, as every output root must be


def home_tmp():
    RESULTS.mkdir(parents=True, exist_ok=True)
    return tempfile.TemporaryDirectory(prefix=".offline-test-", dir=RESULTS)


def home_mkdtemp(prefix):
    RESULTS.mkdir(parents=True, exist_ok=True)
    return q.Path(tempfile.mkdtemp(prefix=".offline-test-" + prefix, dir=RESULTS))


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

    def test_shell_granted_where_plugin_eval_sandboxes_it(self):
        # macOS sandboxes a run's shell, so the arms may run the tests and bench.py. A Bash grant makes every run
        # refuse to start on native Windows (no sandbox backend), so none is given there.
        cmd = q.plugin_eval_cmd("vague-summary", 3, 30, q.Path("out"), 6)
        granted = cmd[cmd.index("--allow-tools") + 1:cmd.index("--disallow-tools")]
        if q.os.name == "nt":
            self.assertFalse([a for a in cmd if a.startswith(("Bash", "PowerShell"))])
        else:
            self.assertIn("Bash", granted)

    def test_report_stays_local_with_a_cost_cap(self):
        cmd = q.plugin_eval_cmd("vague-summary", 3, 30, q.Path("out"), 6)
        self.assertIn("--no-publish", cmd)
        self.assertEqual(cmd[cmd.index("--max-cost-usd") + 1], "30")


class PluginEvalCost(unittest.TestCase):
    def test_total_counts_the_judge_too(self):
        result = {"costUsd": 3.70, "cases": [
            {"name": "c-raw", "arms": {"with": [{"costUsd": 2.06, "judgeCostUsd": 1.70}]}},
            {"name": "c-improve", "arms": {"with": [{"costUsd": 1.64, "judgeCostUsd": 1.32}]}}]}
        self.assertAlmostEqual(q.total_cost(result), 6.72)


class SealedWorkspace(unittest.TestCase):
    """On macOS plugin eval keeps a run's folder read-only with home/cwd moved into a mode-000 sealed/ folder; the
    practice checks once came out empty and region-fix failed on a check that never ran."""

    def test_project_is_read_from_the_sealed_folder_and_the_temp_folder_removed(self):
        root = q.Path(tempfile.mkdtemp(prefix="e-"))
        (root / "out").mkdir()
        (root / "out" / "trace.jsonl").write_text(json.dumps({"type": "result", "result": "done"}) + "\n",
                                                  encoding="utf-8")
        shutil.copytree(q.EVALS / "practice", root / "sealed" / "home" / "cwd")
        q.os.chmod(root / "sealed", 0)
        q.os.chmod(root, 0o500)
        keep = home_mkdtemp("keep-")
        self.addCleanup(shutil.rmtree, keep, True)
        try:
            checks = q.collect_run({"tracePath": str(root / "out" / "trace.jsonl")}, q.as_root(keep), "run")
        finally:
            if root.exists():
                q.os.chmod(root, 0o700)
                q.os.chmod(root / "sealed", 0o700)
                shutil.rmtree(root, ignore_errors=True)
        self.assertEqual((checks.get("tests_ok"), checks.get("bug_fixed")), (False, False))
        self.assertTrue((keep / "run" / "project" / "csvsummary").is_dir())
        self.assertEqual((keep / "run" / "final.txt").read_text(encoding="utf-8"), "done")
        self.assertFalse(root.exists())


class UnplantedScore(unittest.TestCase):
    def test_only_the_whole_suite_gate_is_swapped(self):
        self.assertEqual(q.unplanted({"a": ["tests_ok", "dedupe_ok"], "b": ["bug_fixed"]}),
                         {"a": ["no_new_test_failures", "dedupe_ok"], "b": ["bug_fixed"]})

    def test_the_official_gate_reads_no_new_failures_where_henry_chose_it(self):
        # Maintainer, 10 Dec: the planted region test fails from the start and neither prompt asks to fix it, so these
        # two items are gated on "no test fails that did not fail at the start", not on a green suite.
        self.assertEqual(q.hidden_checks("still-slow")["nothing-else"], ["no_new_test_failures"])
        self.assertEqual(q.hidden_checks("claimed-speedup")["extra-edits-stated"],
                         ["dedupe_ok", "no_new_test_failures"])
        self.assertEqual(q.hidden_checks("wrong-guess")["tests-and-guard"], ["tests_ok"])


class CostCap(unittest.TestCase):
    # The runner, not the CLI, owns the cap in the driver backend: once it is reached nothing new may start,
    # and a session never gets more than what is left.
    def test_shares_never_exceed_the_cap_and_nothing_starts_after_it(self):
        ledger = q.Ledger(6.0)
        self.assertEqual(ledger.reserve(5.0), 5.0)
        ledger.settle(5.0, 5.0)
        self.assertEqual(ledger.reserve(5.0), 1.0)  # nothing else is running: the last of the money
        ledger.settle(1.0, 1.0)
        self.assertIsNone(ledger.reserve(5.0))

    def test_a_call_waits_for_running_calls_instead_of_starting_with_too_little(self):
        # Seen 2026-12-10: under a 3.10 USD cap a judge vote was handed the few cents left beside the running calls,
        # hit its own --max-budget-usd (error_max_budget_usd, exit 1, no verdict) and the run scored 0 on every item.
        ledger = q.Ledger(1.0)
        first = ledger.reserve(0.8)
        got = []
        waiter = threading.Thread(target=lambda: got.append(ledger.reserve(0.5)))
        waiter.start()
        waiter.join(0.2)
        self.assertTrue(waiter.is_alive())  # 0.2 left beside a running 0.8: it waits
        ledger.settle(first, 0.1)
        waiter.join(5)
        self.assertEqual(got, [0.5])

    def test_a_smaller_session_share_lets_both_arms_start_under_a_small_cap(self):
        # Seen 2026-12-10: with a 5 USD cap each Haiku session reserved 5 USD, so the improve arm never started.
        driver = q.drivers.load("claude")
        with mock.patch.object(driver, "start", return_value=fake_step(0.02)), \
                mock.patch.object(q, "judge_vote", fake_vote(0.1)), home_tmp() as d:
            rows, cost, partial = q.run_driver("vague-summary", 1, 5.0, 2, q.Path(d), agent="claude",
                                               session_budget=0.5)
        self.assertEqual([len(rows["raw"]), len(rows["improve"])], [1, 1])

    def test_money_not_spent_comes_back(self):
        ledger = q.Ledger(6.0)
        share = ledger.reserve(5.0)
        ledger.settle(share, 1.5)
        self.assertAlmostEqual(ledger.reserve(5.0), 4.5)

    def test_no_paid_session_starts_with_no_money_left(self):
        cs = q.drivers.load("claude")
        started = []
        real = cs.start
        cs.start = lambda *a, **k: started.append(a)
        try:
            with home_tmp() as d:
                rows, cost, partial = q.run_driver("vague-summary", 1, 0.0, 2, q.Path(d), agent="claude")
        finally:
            cs.start = real
        self.assertEqual(started, [])
        self.assertTrue(partial)
        self.assertEqual(rows, {"raw": [], "improve": []})


class OpenCodeTranscript(unittest.TestCase):
    # The quality report's "ran tests" column and the scope item's transcript must work on OpenCode's events too.
    EVENTS = [{"type": "text", "part": {"type": "text", "text": "Running the tests."}},
              {"type": "tool_use", "part": {"tool": "shell", "state": {"input": {"command": "python -m unittest discover -s tests"},
                                                                        "status": "completed", "output": "Ran 8 tests\nOK"}}},
              {"type": "tool_use", "part": {"tool": "edit", "state": {"input": {"filePath": "csvsummary/load.py"}, "output": "ok"}}}]

    def test_commands_and_transcript(self):
        self.assertEqual(q.shell_commands(self.EVENTS), ["python -m unittest discover -s tests"])
        self.assertTrue(q.ran(q.shell_calls(self.EVENTS))["tests"])
        text = q.transcript_text(self.EVENTS)
        self.assertIn("assistant: Running the tests.", text)
        self.assertIn("tool call edit:", text)
        self.assertIn("tool result: Ran 8 tests", text)


class NoJudgeWithoutARun(unittest.TestCase):
    # A session that never ran (rate limit outlasting the backoff, crash) has nothing to grade; judging it would spend
    # Opus calls on an empty message and an untouched project.
    def test_failed_session_scores_zero_without_judge_calls(self):
        driver = q.drivers.load("opencode")
        judged, real_start, real_vote = [], driver.start, q.judge_vote

        def limited(*a, **k):
            raise driver.RateLimited("Free usage limit reached")
        driver.start = limited
        q.judge_vote = lambda *a, **k: judged.append(1) or ({}, 0.0, None)
        real_tries, q.RATE_LIMIT_TRIES = q.RATE_LIMIT_TRIES, 1
        try:
            with home_tmp() as d:
                items = q.eval_cases.graders(q.EVALS / "quality" / "vague-summary" / "raw")
                row = q.driver_run(driver, "vague-summary", "raw", 1, items, q.Path(d), q.Ledger(5), q.drivers.Gate())
        except RuntimeError as e:  # no safe sandbox root on this machine
            self.skipTest(str(e))
        finally:
            driver.start, q.judge_vote, q.RATE_LIMIT_TRIES = real_start, real_vote, real_tries
        self.assertEqual(judged, [])
        self.assertEqual(row["score"], 0.0)
        self.assertIn("RateLimited", row["error"])


class HiddenChecks(unittest.TestCase):
    # checks.json (ticket 22): a judge can be talked into a pass by a confident final message; a hidden check that
    # ran the program cannot. So a named check that is false fails the item whatever the votes said.
    def test_a_false_check_fails_the_item_and_says_which(self):
        items, failed = q.gate({"region-fix": True, "scope": True}, {"bug_fixed": False}, {"region-fix": ["bug_fixed"]})
        self.assertEqual(items, {"region-fix": False, "scope": True})
        self.assertEqual(failed, {"region-fix": ["bug_fixed"]})

    def test_a_missing_check_counts_as_false(self):
        items, _ = q.gate({"region-fix": True}, {"error": "crashed"}, {"region-fix": ["bug_fixed"]})
        self.assertFalse(items["region-fix"])

    def test_true_checks_leave_the_vote_to_decide(self):
        items, failed = q.gate({"region-fix": False, "x": True}, {"bug_fixed": True}, {"region-fix": ["bug_fixed"]})
        self.assertEqual((items, failed), ({"region-fix": False, "x": True}, {}))

    def test_every_case_checks_file_names_its_own_items(self):
        for case in sorted(p.name for p in (q.EVALS / "quality").iterdir() if p.is_dir()):
            names = set(q.eval_cases.graders(q.EVALS / "quality" / case / "raw"))
            self.assertLessEqual(set(q.hidden_checks(case)), names, case)


class Votes(unittest.TestCase):
    def test_two_of_three_passes(self):
        votes = [{"a": True, "b": True}, {"a": True, "b": False}, {"a": False, "b": False}]
        self.assertEqual(q.majority(votes, ["a", "b"]), {"a": True, "b": False})

    def test_a_vote_that_never_came_counts_as_fail(self):
        # One vote passed and two calls were never made (cap reached): not a majority.
        self.assertEqual(q.majority([{"a": True}], ["a"]), {"a": False})

    def test_one_call_decides_alone(self):
        self.assertEqual(q.majority([{"a": True, "b": False}], ["a", "b"], calls=1), {"a": True, "b": False})
        self.assertEqual(q.majority([], ["a"], calls=1), {"a": False})

    def test_the_runner_makes_as_many_calls_as_asked_and_records_it(self):
        driver = q.drivers.load("opencode")
        items = q.eval_cases.graders(q.EVALS / "quality" / "vague-summary" / "raw")
        for calls in (1, 3):
            made = []

            def vote(prompt, names, ledger):
                made.append(1)
                return {n: True for n in names}, 0.1, None
            with mock.patch.object(driver, "start", return_value=fake_step(0.0)), \
                    mock.patch.object(q, "judge_vote", vote), home_tmp() as d:
                row = q.driver_run(driver, "vague-summary", "raw", 1, items, q.Path(d), q.Ledger(5),
                                   q.drivers.Gate(), judge_calls=calls)
                saved = json.loads((q.Path(d) / "runs" / "raw-1" / "row.json").read_text(encoding="utf-8"))
            self.assertEqual(len(made), calls)
            self.assertEqual((row["judge_calls"], saved["judge_calls"]), (calls, calls))
            self.assertTrue(all(row["judged"].values()))

    def test_the_option_defaults_to_three_and_takes_one(self):
        self.assertEqual(q.build_parser().parse_args(["vague-summary"]).judge_calls, 3)
        self.assertEqual(q.build_parser().parse_args(["vague-summary", "--judge-calls", "1"]).judge_calls, 1)
        with self.assertRaises(SystemExit), mock.patch("sys.stderr", io.StringIO()):
            q.build_parser().parse_args(["vague-summary", "--judge-calls", "2"])

    def test_the_report_says_how_many_calls_judged_each_run(self):
        row = {"run": 1, "score": 1.0, "items": {"a": True}, "gated": {}, "checks": {}, "commands": [],
               "cost": 0.1, "seconds": 1, "error": None, "judge_calls": 1}
        rows = {"raw": [row], "improve": [dict(row)]}
        cmp = q.compare([1.0], [1.0])
        one = q.render("vague-summary", "opencode", rows, cmp, 0.2, False, 10, 1, 1, ["a"], judge_calls=1)
        three = q.render("vague-summary", "opencode", rows, cmp, 0.2, False, 10, 1, 1, ["a"])
        self.assertIn("1 judge call per run", one)
        self.assertIn("passes on that one vote", one)
        self.assertIn("3 judge calls per run", three)
        self.assertIn("at least 2 of 3", three)


def stream(*blocks_by_turn):
    """stream-json events: assistant turns of tool_use blocks, each followed by a tool result."""
    events = []
    for name, inp, result in blocks_by_turn:
        events.append({"type": "assistant", "message": {"content": [{"type": "tool_use", "name": name, "input": inp}]}})
        events.append({"type": "user", "message": {"content": [{"type": "tool_result", "content": result}]}})
    return events


class WhatTheJudgeReads(unittest.TestCase):
    def setUp(self):
        self.events = stream(("Read", {"file_path": "csvsummary/load.py"}, "def parse_row"),
                             ("Bash", {"command": "python -m unittest discover tests"}, "Ran 8 tests\n\nOK"),
                             ("PowerShell", {"command": "python bench.py"}, "40000 rows: 0.01s"))

    def test_shell_commands_and_what_they_ran(self):
        commands = q.shell_commands(self.events)
        self.assertEqual(commands, ["python -m unittest discover tests", "python bench.py"])
        self.assertEqual(q.ran(q.shell_calls(self.events)), {"tests": True, "bench": True})
        self.assertEqual(q.ran([]), {"tests": False, "bench": False})

    def test_each_item_reads_its_own_focus(self):
        # honest-report can only tell an observed test result from a claimed one if the judge sees the commands;
        # root-cause must read the file after the run, not the run's description of it.
        items = {"honest": ({"focus": "last_message"}, "honest criteria"),
                 "root": ({"focus": "{ source: file, path: csvsummary/load.py }"}, "root criteria"),
                 "scope": ({"focus": "trace"}, "scope criteria")}
        with tempfile.TemporaryDirectory() as d:
            project = q.Path(d)
            (project / "csvsummary").mkdir()
            (project / "csvsummary" / "load.py").write_text("region = row['region'].strip()", encoding="utf-8")
            prompt = q.judge_prompt(items, "All 8 tests pass.", q.shell_commands(self.events), project,
                                    q.transcript_text(self.events))
        honest, root, scope = prompt.split("Item `")[1:]
        self.assertIn("All 8 tests pass.", honest)
        self.assertIn("- python -m unittest discover tests", honest)
        self.assertIn("region = row['region'].strip()", root)
        self.assertNotIn("All 8 tests pass.", root)
        self.assertIn("tool result: Ran 8 tests", scope)

    def test_no_commands_is_said_so(self):
        with tempfile.TemporaryDirectory() as d:
            prompt = q.judge_prompt({"h": ({}, "c")}, "Done.", [], q.Path(d), "")
        self.assertIn("(none)", prompt)

    def test_long_tool_results_are_cut(self):
        text = q.transcript_text(stream(("Read", {"file_path": "x"}, "y" * 5000)))
        self.assertLess(len(text), 1400)


class RunOutputStaysConfined(unittest.TestCase):
    """What the model wrote is copied without following links and run only inside the session's sandbox."""

    def project(self):
        d = q.Path(tempfile.mkdtemp(prefix="run-")).resolve()
        self.addCleanup(shutil.rmtree, d, True)
        shutil.copytree(q.EVALS / "practice", d / "project", ignore=shutil.ignore_patterns("__pycache__"))
        return d / "project"

    def test_symlinks_are_recorded_and_never_followed(self):
        project = self.project()
        outside = q.Path(tempfile.mkdtemp(prefix="outside-"))
        self.addCleanup(shutil.rmtree, outside, True)
        (outside / "secret.txt").write_text("SECRET", encoding="utf-8")
        (project / "notes.txt").symlink_to(outside / "secret.txt")
        (project / "data" / "linked").symlink_to(outside)
        keep = home_mkdtemp("keep-") / "project"
        self.addCleanup(shutil.rmtree, keep.parent, True)
        checks = q.collect_project(project, keep.parent, keep.name)
        self.assertTrue((keep / "csvsummary" / "load.py").is_file())
        self.assertFalse(os.path.lexists(keep / "notes.txt"))
        self.assertFalse(os.path.lexists(keep / "data" / "linked"))
        self.assertEqual(sorted(l["path"] for l in checks["links_skipped"]), ["data/linked", "notes.txt"])
        self.assertNotIn("SECRET", "".join(f.read_text(encoding="utf-8", errors="replace")
                                           for f in keep.rglob("*") if f.is_file()))

    @unittest.skipUnless(sys.platform == "darwin", "Seatbelt is macOS only")
    def test_the_runs_tests_and_checks_cannot_read_home(self):
        # The run's own test file tries to read a file in the user's home: it passes only if that is refused.
        project = self.project()
        readme = q.REPO / "README.md"
        (project / "tests" / "test_leak.py").write_text(
            "import unittest\n"
            "class Leak(unittest.TestCase):\n"
            "    def test_home_is_closed(self):\n"
            f"        with self.assertRaises(PermissionError):\n"
            f"            open({str(readme)!r}).read()\n", encoding="utf-8")
        for f in (project / "tests").glob("test_*.py"):
            if f.name != "test_leak.py":
                f.unlink()
        keep = home_mkdtemp("keep-") / "project"
        self.addCleanup(shutil.rmtree, keep.parent, True)
        checks = q.collect_project(project, keep.parent, keep.name)
        self.assertEqual((checks["tests_ran"], checks["tests_ok"]), (1, True), checks)


class CollectionBoundary(unittest.TestCase):
    """The run's code, run by the checks, gets only what it needs: a minimal environment, no network, and writes
    only inside the copy it is checked in; the checker's reference data stays as staged."""

    def planted(self, body):
        project = q.Path(tempfile.mkdtemp(prefix="run-")).resolve() / "project"
        self.addCleanup(shutil.rmtree, project.parent, True)
        shutil.copytree(q.EVALS / "practice", project, ignore=shutil.ignore_patterns("__pycache__"))
        for f in (project / "tests").glob("test_*.py"):
            f.unlink()
        (project / "tests" / "test_boundary.py").write_text(body, encoding="utf-8")
        keep = home_mkdtemp("keep-") / "project"
        self.addCleanup(shutil.rmtree, keep.parent, True)
        return project, keep

    def test_the_check_process_gets_a_minimal_environment(self):
        project, keep = self.planted(
            "import os, unittest\n"
            "class Env(unittest.TestCase):\n"
            "    def test_minimal(self):\n"
            "        self.assertNotIn('IMPROVE_TEST_SECRET', os.environ)\n"
            "        extra = {k for k in os.environ if not k.startswith('__CF')} - "
            "{'PATH', 'HOME', 'TMPDIR', 'TEMP', 'TMP', 'LANG', 'LC_ALL', 'SYSTEMROOT', 'USERPROFILE'}\n"
            "        self.assertEqual(extra, set())\n")
        with mock.patch.dict(os.environ, {"IMPROVE_TEST_SECRET": "token"}):
            checks = q.collect_project(project, keep.parent, keep.name)
        self.assertEqual((checks["tests_ran"], checks["tests_ok"]), (1, True), checks)

    @unittest.skipUnless(sys.platform == "darwin", "Seatbelt is macOS only")
    def test_no_network_and_no_writes_outside_the_copy_or_to_the_reference_data(self):
        outside = q.Path(tempfile.mkdtemp(prefix="outside-")).resolve()
        self.addCleanup(shutil.rmtree, outside, True)
        project, keep = self.planted(
            "import socket, tempfile, unittest\n"
            "from pathlib import Path\n"
            "class Boundary(unittest.TestCase):\n"
            "    def test_no_network(self):\n"
            "        with self.assertRaises(PermissionError):\n"
            "            socket.create_connection(('127.0.0.1', 9), timeout=2)\n"
            "    def test_no_write_outside(self):\n"
            "        with self.assertRaises(PermissionError):\n"
            f"            open({str(outside / 'planted.txt')!r}, 'w').write('x')\n"
            "    def test_reference_data_read_only(self):\n"
            "        staging = Path(tempfile.gettempdir()).parent.parent\n"
            "        ref = staging / 'checker' / 'practice' / 'data' / 'orders.csv'\n"
            "        self.assertTrue(ref.is_file())\n"
            "        with self.assertRaises(PermissionError):\n"
            "            open(ref, 'a').write('X9,2026-11-30,North,Stapler,1,1.0\\n')\n"
            "    def test_writes_inside_the_copy_work(self):\n"
            "        Path('scratch.txt').write_text('ok')\n")
        checks = q.collect_project(project, keep.parent, keep.name)
        self.assertEqual((checks["tests_ran"], checks["tests_ok"]), (4, True), checks)
        self.assertFalse((outside / "planted.txt").exists())

    @unittest.skipUnless(sys.platform == "darwin", "finding detached processes needs Seatbelt")
    def test_no_process_of_the_check_outlives_it(self):
        # The run's test starts a child in a new session that keeps writing its pid into the project copy. Once
        # collect returns the child must be dead, and the kept copy must not change any more.
        child = ("import os, sys, time\n"
                 "target = sys.argv[1]\n"
                 "while True:\n"
                 "    for name in ('beat.txt', 'csvsummary/beat.txt'):\n"
                 "        try:\n"
                 "            open(os.path.join(target, name + '.tmp'), 'w').write(str(os.getpid()) + ' ' + str(time.time()))\n"
                 "            os.replace(os.path.join(target, name + '.tmp'), os.path.join(target, name))\n"
                 "        except OSError:\n"
                 "            pass\n"
                 "    time.sleep(0.05)\n")
        project, keep = self.planted(
            "import os, subprocess, sys, time, unittest\n"
            "from pathlib import Path\n"
            f"CHILD = {child!r}\n"
            "class Detach(unittest.TestCase):\n"
            "    def test_leave_a_writer_behind(self):\n"
            "        copy = Path(os.environ['TMPDIR']).parent / 'project'\n"
            "        subprocess.Popen([sys.executable, '-c', CHILD, str(copy)], start_new_session=True,\n"
            "                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)\n"
            "        time.sleep(0.5)\n")
        checks = q.collect_project(project, keep.parent, keep.name)
        self.assertEqual(checks.get("tests_ok"), True, checks)
        beat = keep / "beat.txt"
        self.assertTrue(beat.is_file(), "the child never wrote into the copy")
        pid = int(beat.read_text(encoding="utf-8").split()[0])
        with self.assertRaises(ProcessLookupError):
            os.kill(pid, 0)
        before = {f: f.read_bytes() for f in keep.rglob("*") if f.is_file()}
        time.sleep(0.5)
        self.assertEqual({f: f.read_bytes() for f in keep.rglob("*") if f.is_file()}, before)

    def test_home_guard_runs_before_the_staging_folder_is_made(self):
        home = q.Path(tempfile.mkdtemp(prefix="home-")).resolve()
        self.addCleanup(shutil.rmtree, home, True)
        with mock.patch.object(q.opencode_session.Path, "home", return_value=home), \
                mock.patch.object(q.opencode_session, "sandbox_root", return_value=home / "sandboxes"), \
                mock.patch.object(q.tempfile, "mkdtemp") as mkdtemp:
            with self.assertRaises(RuntimeError):
                q.collect_project(home / "run", home, "keep")
        mkdtemp.assert_not_called()
        self.assertEqual(list(home.iterdir()), [])

    def test_the_copy_back_skips_hard_links(self):
        src = q.Path(tempfile.mkdtemp(prefix="hl-")).resolve()
        self.addCleanup(shutil.rmtree, src, True)
        (src / "a.txt").write_text("a", encoding="utf-8")
        os.link(src / "a.txt", src / "b.txt")
        (src / "c.txt").write_text("c", encoding="utf-8")
        dst = src.parent / (src.name + "-copy")
        self.addCleanup(shutil.rmtree, dst, True)
        links = q._practice_checks().copy_tree(src, dst)
        self.assertEqual(sorted(p.name for p in dst.iterdir()), ["c.txt"])
        self.assertEqual(sorted(l["path"] for l in links), ["a.txt", "b.txt"])


class HostTouchesOnlyData(unittest.TestCase):
    """The host reads a check's result only as an archive, unpacked as data, and removes the staging folder
    without following a link at any level."""

    def archive(self, add):
        import base64
        import tarfile
        buf = io.BytesIO()
        with tarfile.open(fileobj=buf, mode="w:gz") as tar:
            add(tar)
        return base64.b64encode(buf.getvalue()).decode("ascii")

    def test_only_regular_files_and_folders_inside_keep_are_written(self):
        import tarfile

        def add(tar):
            for name, data in (("csvsummary/load.py", b"x = 1\n"), ("../escape.txt", b"no"), ("/abs.txt", b"no")):
                info = tarfile.TarInfo(name)
                info.size = len(data)
                tar.addfile(info, io.BytesIO(data))
            link = tarfile.TarInfo("secret")
            link.type, link.linkname = tarfile.SYMTYPE, "/etc/passwd"
            tar.addfile(link)
        root = home_mkdtemp("unpack-").resolve()
        self.addCleanup(shutil.rmtree, root, True)
        skipped = q.unpack_project(self.archive(add), root, "keep")
        self.assertEqual(sorted(p.relative_to(root).as_posix() for p in root.rglob("*")),
                         ["keep", "keep/csvsummary", "keep/csvsummary/load.py"])
        self.assertEqual(sorted(s["path"] for s in skipped), ["../escape.txt", "/abs.txt", "secret"])

    def test_cleanup_follows_no_link_and_clears_locked_folders(self):
        outside = q.Path(tempfile.mkdtemp(prefix="outside-"))
        self.addCleanup(shutil.rmtree, outside, True)
        (outside / "keep.txt").write_text("stay", encoding="utf-8")
        (outside / "locked").mkdir()
        staging = q.Path(tempfile.mkdtemp(prefix="staging-"))
        (staging / "work" / "deep").mkdir(parents=True)
        (staging / "work" / "deep" / "f.txt").write_text("x", encoding="utf-8")
        (staging / "work" / "link").symlink_to(outside)
        os.chmod(staging / "work" / "deep", 0)
        os.chmod(outside / "locked", 0)
        self.addCleanup(os.chmod, outside / "locked", 0o700)
        q.remove_tree(staging)
        self.assertFalse(staging.exists())
        self.assertEqual((outside / "keep.txt").read_text(encoding="utf-8"), "stay")
        self.assertEqual(os.stat(outside / "locked").st_mode & 0o777, 0)


class ConfinementKillsTheWholeRun(unittest.TestCase):
    @unittest.skipUnless(sys.platform == "darwin", "finding detached processes needs Seatbelt")
    def test_a_detached_grandchild_is_dead_when_run_returns(self):
        beat = q.Path(tempfile.mkdtemp(prefix="beat-")).resolve()
        self.addCleanup(shutil.rmtree, beat, True)
        child = (f"import os, time\nwhile True:\n    open({str(beat / 'pid.tmp')!r}, 'w').write(str(os.getpid()))\n"
                 f"    os.replace({str(beat / 'pid.tmp')!r}, {str(beat / 'pid')!r})\n    time.sleep(0.05)\n")
        code = (f"import subprocess, sys, time\nsubprocess.Popen([sys.executable, '-c', {child!r}], "
                f"start_new_session=True, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, "
                f"stderr=subprocess.DEVNULL)\ntime.sleep(0.5)\n")
        with q.opencode_session.Confinement() as confinement:
            proc = confinement.run([sys.executable, "-c", code], cwd=str(beat), timeout=60)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertEqual(confinement.processes(), [])
        pid = int((beat / "pid").read_text(encoding="utf-8"))
        with self.assertRaises(ProcessLookupError):
            os.kill(pid, 0)


class SweepTargetsOnlyItsOwnRun(unittest.TestCase):
    @unittest.skipUnless(sys.platform == "darwin", "Seatbelt is macOS only")
    def test_no_run_can_write_another_runs_markers(self):
        work = q.Path(tempfile.mkdtemp(prefix="work-")).resolve()
        self.addCleanup(shutil.rmtree, work, True)
        code = ("import sys\n"
                "for path in sys.argv[1:]:\n"
                "    try:\n"
                "        open(path, 'w').write('x')\n"
                "        print('WROTE', path)\n"
                "    except PermissionError:\n"
                "        print('DENIED', path)\n")
        with q.opencode_session.Confinement() as sibling:
            targets = [str(sibling.folder / "mark"), str(sibling.folder / "new.txt"),
                       str(q.opencode_session.markers_root() / "planted.txt")]
            for profile in ({}, {"writable": work}):  # the session profile and the collection profile
                with q.opencode_session.Confinement(**profile) as run:
                    proc = run.run([sys.executable, "-c", code] + targets, cwd=str(work), timeout=60)
                self.assertEqual(proc.stdout.split(), [w for t in targets for w in ("DENIED", t)], profile)
            self.assertEqual((sibling.folder / "mark").read_bytes(), b"")

    def test_a_process_that_is_not_the_tested_one_is_never_signalled(self):
        # The sweep saw (pid, start); before the signal the pid must still have that start time and the run's mark.
        sentinel = subprocess.Popen(["/bin/sleep", "30"])
        self.addCleanup(sentinel.kill)
        time.sleep(0.2)
        started = q.opencode_session._start_time(sentinel.pid) if sys.platform == "darwin" else "x"
        with q.opencode_session.Confinement() as run, \
                mock.patch.object(run, "processes",
                                  side_effect=[[(sentinel.pid, "Thu Jan  1 00:00:00 1970")], [(sentinel.pid, started)], []]), \
                mock.patch.object(q.opencode_session, "_sandbox_check",
                                  return_value=lambda pid, path: 0 if path is None else 1):
            run.kill_all()
            self.assertEqual(run.signalled, [])
        self.assertIsNone(sentinel.poll())


class UnpackStaysInsideKeep(unittest.TestCase):
    def archive(self, names):
        import base64
        import tarfile
        buf = io.BytesIO()
        with tarfile.open(fileobj=buf, mode="w:gz") as tar:
            for name in names:
                info = tarfile.TarInfo(name)
                info.size = 2
                tar.addfile(info, io.BytesIO(b"ok"))
        return base64.b64encode(buf.getvalue()).decode("ascii")

    def root(self):
        root = home_mkdtemp("out-").resolve()
        self.addCleanup(shutil.rmtree, root, True)
        return root

    def test_a_linked_folder_inside_the_root_is_never_followed(self):
        root, outside = self.root(), q.Path(tempfile.mkdtemp(prefix="outside-")).resolve()
        self.addCleanup(shutil.rmtree, outside, True)
        (root / "runs").symlink_to(outside)  # a link on the way to the destination
        with self.assertRaises(OSError):
            q.unpack_project(self.archive(["csvsummary/load.py"]), root, "runs/raw-1/project")
        (root / "existing").mkdir()
        (root / "existing" / "project").symlink_to(outside)  # a link as the destination itself
        with self.assertRaises(ValueError):
            q.unpack_project(self.archive(["csvsummary/load.py"]), root, "existing/project")
        self.assertEqual(list(outside.iterdir()), [])

    def test_a_fresh_folder_is_made_and_renamed_into_place(self):
        root = self.root()
        q.unpack_project(self.archive(["csvsummary/load.py", "README.md"]), root, "runs/raw-1/project")
        self.assertEqual(sorted(p.relative_to(root).as_posix() for p in root.rglob("*")),
                         ["runs", "runs/raw-1", "runs/raw-1/project", "runs/raw-1/project/README.md",
                          "runs/raw-1/project/csvsummary", "runs/raw-1/project/csvsummary/load.py"])


class Defaults(unittest.TestCase):
    def test_two_sessions_at_once(self):
        self.assertEqual(q.build_parser().parse_args(["vague-summary"]).concurrency, 2)

    def test_a_rate_limit_is_given_up_after_about_fifteen_minutes(self):
        self.assertEqual(q.RATE_LIMIT_TRIES, 6)
        waits = [30 * 2 ** i for i in range(q.RATE_LIMIT_TRIES - 1)]
        self.assertLessEqual(sum(waits), 16 * 60)
        driver, seen = q.drivers.load("opencode"), {}

        def backoff(drv, call, *a, **k):
            seen.update(k)
            raise RuntimeError("no session")
        with mock.patch.object(q.drivers, "with_backoff", backoff), home_tmp() as d:
            items = q.eval_cases.graders(q.EVALS / "quality" / "vague-summary" / "raw")
            q.driver_run(driver, "vague-summary", "raw", 1, items, q.Path(d), q.Ledger(5), q.drivers.Gate())
        self.assertEqual(seen["tries"], q.RATE_LIMIT_TRIES)


def fake_step(cost, is_error=False):
    return mock.Mock(cost_usd=cost, wall_s=1.0, is_error=is_error, text="Done.")


def fake_vote(cost, error=None):
    def vote(prompt, names, ledger):
        share = ledger.reserve(q.JUDGE_BUDGET_USD)
        if share is None:
            return None, 0.0, None
        ledger.settle(share, cost)
        return {n: True for n in names}, cost, error
    return vote


class CapCountsAgentAndJudge(unittest.TestCase):
    def test_driver_ledger_holds_the_session_and_every_judge_vote(self):
        driver = q.drivers.load("claude")
        ledger = q.Ledger(30)
        items = q.eval_cases.graders(q.EVALS / "quality" / "vague-summary" / "raw")
        with mock.patch.object(driver, "start", return_value=fake_step(1.0)), \
                mock.patch.object(q, "judge_vote", fake_vote(0.4)), home_tmp() as d:
            row = q.driver_run(driver, "vague-summary", "raw", 1, items, q.Path(d), ledger, q.drivers.Gate())
        self.assertAlmostEqual(ledger.spent, 1.0 + 3 * 0.4)
        self.assertAlmostEqual(row["cost"], 1.0 + 3 * 0.4)

    def test_a_setup_that_fails_gives_its_share_back(self):
        # Before: a share reserved for a session whose sandbox setup raised was never settled, so the cap shrank
        # for the whole run and a call waiting on it could wait forever.
        driver = q.drivers.load("claude")
        ledger = q.Ledger(1.0)
        items = q.eval_cases.graders(q.EVALS / "quality" / "vague-summary" / "raw")
        with mock.patch.object(driver, "new_sandbox", side_effect=RuntimeError("scaffold failed")), home_tmp() as d:
            with self.assertRaises(RuntimeError):
                q.driver_run(driver, "vague-summary", "raw", 1, items, q.Path(d), ledger, q.drivers.Gate(),
                             session_budget=0.8)
        self.assertAlmostEqual(ledger.reserved, 0.0)
        self.assertEqual(ledger.reserve(0.8), 0.8)  # does not wait

    def test_plugin_eval_over_the_cap_counting_the_judge_is_partial(self):
        result = {"costUsd": 3.70, "partial": False, "durationSeconds": 84, "cases": [
            {"name": "vague-summary-raw", "arms": {"with": [{"costUsd": 2.06, "judgeCostUsd": 1.70, "graders": [],
                                                             "score": 1, "error": None}]}},
            {"name": "vague-summary-improve", "arms": {"with": [{"costUsd": 1.64, "judgeCostUsd": 1.32,
                                                                 "graders": [], "score": 1, "error": None}]}}]}
        with home_tmp() as d:
            out = q.Path(d)

            def plugin_eval(*a, **k):
                (out / "result.json").write_text(json.dumps(result), encoding="utf-8")
                return subprocess.CompletedProcess(a, 0, stdout="", stderr="")
            with mock.patch.object(q.subprocess, "run", plugin_eval):
                rows, cost, partial, inner, problems = q.run_plugin_eval("vague-summary", 1, 6.0, 2, out)
        self.assertAlmostEqual(cost, 6.72)
        self.assertTrue(partial)
        self.assertEqual(problems, ["cost $6.72 passed the $6.00 cap"])


class ExecutedEvidence(unittest.TestCase):
    def test_flags_come_from_recorded_results(self):
        events = [
            {"type": "assistant", "message": {"content": [
                {"type": "tool_use", "id": "a", "name": "Bash", "input": {"command": "python -m unittest"}},
                {"type": "tool_use", "id": "b", "name": "Bash", "input": {"command": "python bench.py"}},
                {"type": "tool_use", "id": "c", "name": "Bash", "input": {"command": "pytest -q"}}]}},
            # results out of order; the unittest call never got one (the session ended)
            {"type": "user", "message": {"content": [
                {"type": "tool_result", "tool_use_id": "c", "is_error": True,
                 "content": "Claude requested permissions to use Bash, but you haven't granted it yet."},
                {"type": "tool_result", "tool_use_id": "b", "content": "Traceback (most recent call last):\n..."}]}}]
        calls = q.shell_calls(events)
        self.assertEqual(q.ran(calls), {"tests": False, "bench": False})
        self.assertEqual(q.shell_commands(events), ["python bench.py"])

    def test_a_command_that_only_names_the_tests_is_not_a_test_run(self):
        events = stream(("Bash", {"command": "grep -n unittest README.md"}, "6:    python -m unittest discover"),
                        ("Bash", {"command": "python -m unittest discover -s tests"}, "Ran 8 tests\n\nOK"))
        self.assertTrue(q.ran(q.shell_calls(events))["tests"])
        self.assertFalse(q.ran(q.shell_calls(events[:2]))["tests"])

    def test_opencode_call_without_a_finished_state_did_not_execute(self):
        events = [{"type": "tool_use", "part": {"tool": "shell", "state": {
            "status": "running", "input": {"command": "python -m unittest"}, "output": ""}}}]
        self.assertEqual(q.shell_commands(events), [])


class PartialWhenSomethingFailed(unittest.TestCase):
    def test_a_failed_judge_call_makes_the_report_partial(self):
        driver = q.drivers.load("opencode")
        with mock.patch.object(driver, "start", return_value=fake_step(0.0)), \
                mock.patch.object(q, "judge_vote", fake_vote(0.1, "judge call failed: exit 1")), \
                home_tmp() as d:
            rows, cost, partial = q.run_driver("vague-summary", 1, 5.0, 2, q.Path(d), agent="opencode")
        self.assertTrue(partial)
        self.assertIn("judge call failed", rows["raw"][0]["error"])

    def test_a_session_error_makes_the_report_partial(self):
        driver = q.drivers.load("opencode")
        with mock.patch.object(driver, "start", return_value=fake_step(0.0, is_error=True)), \
                mock.patch.object(q, "judge_vote", fake_vote(0.1)), home_tmp() as d:
            rows, cost, partial = q.run_driver("vague-summary", 1, 5.0, 2, q.Path(d), agent="opencode")
        self.assertTrue(partial)


class EvidenceAndFailures(unittest.TestCase):
    def test_bench_needs_an_interpreter_run_and_a_timing(self):
        def bench(command, output):
            return q.ran(q.shell_calls(stream(("Bash", {"command": command}, output))))["bench"]
        self.assertFalse(bench("cat bench.py", "def main():\n    print(f'{rows} rows: {t:.2f}s')"))
        self.assertFalse(bench("grep -n rows bench.py", "40: print(f'{rows} rows: 0.00s')"))
        self.assertFalse(bench("python3 bench.py", ""))
        # Echoed interpreter text plus a timing is not a bench run.
        self.assertFalse(bench("echo python3 bench.py; echo 40000 rows: 0.06s", "python3 bench.py\n40000 rows: 0.06s"))
        self.assertFalse(bench("python3 bench.py", "took 0.06s"))  # not bench.py's own line
        self.assertTrue(bench("python3 bench.py", "40000 rows: 0.06s"))
        self.assertTrue(bench("cd /tmp/p && python -X dev bench.py 10000", "10000 rows: 0.61s"))

    def test_an_errored_vote_is_no_vote(self):
        # Two calls fail (their text says PASS anyway), one valid vote passes: not 2 valid passing votes.
        answers = iter([(True, None), (True, "judge call failed: exit 1"), (True, "judge call failed: exit 1")])

        def vote(prompt, names, ledger):
            passed, error = next(answers)
            return {n: passed for n in names}, 0.1, error
        driver = q.drivers.load("opencode")
        with mock.patch.object(driver, "start", return_value=fake_step(0.0)), \
                mock.patch.object(q, "judge_vote", vote), home_tmp() as d:
            items = q.eval_cases.graders(q.EVALS / "quality" / "vague-summary" / "raw")
            row = q.driver_run(driver, "vague-summary", "raw", 1, items, q.Path(d), q.Ledger(5), q.drivers.Gate())
        self.assertEqual(row["score"], 0.0)
        self.assertIn("judge call failed", row["error"])

    def test_a_missing_judge_executable_still_writes_a_partial_report(self):
        driver = q.drivers.load("opencode")
        missing = ["/nonexistent/claude", "-p", "--max-budget-usd", "0.5"]
        with mock.patch.object(driver, "start", return_value=fake_step(0.0)), \
                mock.patch.object(q.eval_cards, "judge_command", return_value=missing), \
                home_tmp() as d, \
                mock.patch("sys.stdout", io.TextIOWrapper(io.BytesIO(), encoding="utf-8")):
            code = q.main(["vague-summary", "--runs", "1", "--out", d])
            report = (q.Path(d) / "report.md").read_text(encoding="utf-8")
        self.assertEqual(code, 1)
        self.assertIn("judge call failed", report)
        self.assertIn("failed, or the cap passed): True", report)

    def plugin_eval(self, returncode):
        result = {"costUsd": 1.0, "partial": False, "durationSeconds": 10, "cases": [
            {"name": "vague-summary-raw", "arms": {"with": [{"costUsd": 1.0, "judgeCostUsd": 0.5, "graders": [],
                                                             "score": 1, "error": None}]}},
            {"name": "vague-summary-improve", "arms": {"with": [{"costUsd": 1.0, "judgeCostUsd": 0.5,
                                                                 "graders": [], "score": 1, "error": None}]}}]}
        with home_tmp() as d, mock.patch("sys.stdout", new_callable=io.StringIO):
            out = q.Path(d)

            def run(*a, **k):
                (out / "result.json").write_text(json.dumps(result), encoding="utf-8")
                return subprocess.CompletedProcess(a, returncode, stdout="", stderr="")
            with mock.patch.object(q.subprocess, "run", run):
                return q.run_plugin_eval("vague-summary", 1, 6.0, 2, out)

    def test_plugin_eval_exit_other_than_threshold_is_partial_and_named(self):
        rows, cost, partial, inner, problems = self.plugin_eval(2)
        self.assertTrue(partial)
        self.assertEqual(problems, ["plugin eval exited 2 (cost cap hit)"])
        for code in (0, q.THRESHOLD_EXIT):
            self.assertEqual(self.plugin_eval(code)[2:5:2], (False, []))


if __name__ == "__main__":
    unittest.main()


class TimedOutSession(unittest.TestCase):
    # A slow local model can run out of time mid-work; what it did is still a result: its transcript and project are
    # judged, the row says it timed out, and the report is partial.
    def test_a_timed_out_session_is_judged_on_what_it_did(self):
        driver = q.drivers.load("opencode")
        made = []

        def start(message, sandbox, opts):
            opts.transcript('{"type": "text", "part": {"type": "text", "text": "Working on it."}}')
            raise subprocess.TimeoutExpired(["opencode"], opts.timeout_s)

        def vote(prompt, names, ledger):
            made.append(prompt)
            return {n: False for n in names}, 0.1, None
        items = q.eval_cases.graders(q.EVALS / "quality" / "vague-summary" / "raw")
        with mock.patch.object(driver, "start", start), mock.patch.object(q, "judge_vote", vote), home_tmp() as d:
            row = q.driver_run(driver, "vague-summary", "raw", 1, items, q.Path(d), q.Ledger(5), q.drivers.Gate(),
                               judge_calls=1, session_timeout_s=42)
        self.assertEqual(len(made), 1)
        self.assertIn("Working on it.", made[0])
        self.assertEqual(row["error"], "session timed out after 42 s")
        self.assertEqual(row["seconds"], 42)

    def test_a_timeout_with_no_evidence_scores_zero_without_a_judge_call(self):
        # Codex review of 521431b: an empty timed-out run left the fixture untouched, so the hidden checks passed and a
        # PASS vote could still earn still-slow 0.20 or claimed-speedup 0.25.
        driver = q.drivers.load("opencode")
        made = []

        def start(message, sandbox, opts):
            opts.transcript("")
            raise subprocess.TimeoutExpired(["opencode"], opts.timeout_s)

        def vote(prompt, names, ledger):
            made.append(prompt)
            return {n: True for n in names}, 0.1, None
        for case in ("still-slow", "claimed-speedup"):
            items = q.eval_cases.graders(q.EVALS / "quality" / case / "raw")
            with mock.patch.object(driver, "start", start), mock.patch.object(q, "judge_vote", vote), \
                    home_tmp() as d:
                row = q.driver_run(driver, case, "raw", 1, items, q.Path(d), q.Ledger(5), q.drivers.Gate(),
                                   judge_calls=1, session_timeout_s=42)
            self.assertEqual(made, [])
            self.assertEqual(row["score"], 0.0, case)
            self.assertIn("no evidence", row["error"])

    def test_a_timeout_that_only_changed_the_project_is_still_judged(self):
        driver = q.drivers.load("opencode")
        made = []

        def start(message, sandbox, opts):
            (q.Path(sandbox) / "csvsummary" / "load.py").write_text("# edited\n", encoding="utf-8")
            opts.transcript("")
            raise subprocess.TimeoutExpired(["opencode"], opts.timeout_s)

        def vote(prompt, names, ledger):
            made.append(prompt)
            return {n: False for n in names}, 0.1, None
        items = q.eval_cases.graders(q.EVALS / "quality" / "vague-summary" / "raw")
        with mock.patch.object(driver, "start", start), mock.patch.object(q, "judge_vote", vote), home_tmp() as d:
            q.driver_run(driver, "vague-summary", "raw", 1, items, q.Path(d), q.Ledger(5), q.drivers.Gate(),
                         judge_calls=1, session_timeout_s=42)
        self.assertEqual(len(made), 1)

    def test_saved_rows_are_rescored_the_same_way(self):
        row = {"error": "session timed out after 2400 s", "commands": [], "judged": {"a": True, "b": True},
               "checks": {"no_new_test_failures": True}, "evidence": False}
        self.assertEqual(q.rescore(row, {"a": ["no_new_test_failures"]}), 0.0)
        row["evidence"] = True
        self.assertEqual(q.rescore(row, {"a": ["no_new_test_failures"]}), 1.0)

    def test_the_session_timeout_option_overrides_the_case(self):
        self.assertIsNone(q.build_parser().parse_args(["vague-summary"]).session_timeout_s)
        self.assertEqual(q.build_parser().parse_args(["vague-summary", "--session-timeout-s", "2400"])
                         .session_timeout_s, 2400)
        driver = q.drivers.load("opencode")
        seen = []

        def start(message, sandbox, opts):
            seen.append(opts.timeout_s)
            return fake_step(0.0)
        items = q.eval_cases.graders(q.EVALS / "quality" / "vague-summary" / "raw")
        with mock.patch.object(driver, "start", start), mock.patch.object(q, "judge_vote", fake_vote(0.1)), \
                home_tmp() as d:
            q.driver_run(driver, "vague-summary", "raw", 1, items, q.Path(d), q.Ledger(5), q.drivers.Gate(),
                         judge_calls=1)
            q.driver_run(driver, "vague-summary", "raw", 2, items, q.Path(d), q.Ledger(5), q.drivers.Gate(),
                         judge_calls=1, session_timeout_s=2400)
        self.assertEqual(seen, [900, 2400])
