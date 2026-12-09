"""Offline tests for the card-set runner's accounting: no model is called.

Tickets 17, 18 and 19 accept or reject their work on this table, so a wrong total or a shape
read off the wrong field would pass a bad skill or fail a good one.
"""

import dataclasses
import io
import json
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
                         cost_usd=0.5, card="", judge_wanted=len(judge or {}))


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

    def test_finish_checks_the_card_against_the_prompt_and_keeps_the_judges_answer(self):
        case = ec.eval_cases.load_card(ec.REPO / "evals" / "cards" / "w-chinese")
        row = ec.CardResult(case.name, 1, 4, 4, [], {}, 1.0, 10, 0.0, "/improve · Just do it (4)\n\nWhy: an English card.")
        with mock.patch.object(ec, "judge", return_value=({"keep-a-sentence": True}, 0.01, "keep-a-sentence: PASS - ok")):
            done = ec.finish(case, row)
        self.assertIn("language", done.failed_rules)  # a Chinese prompt with an English card
        self.assertEqual(done.judge_text, "keep-a-sentence: PASS - ok")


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

    def __init__(self, out=None, fail=(), on_start=None, limited=False):
        self.out, self.fail, self.started, self.seen_on_disk = out, set(fail), [], []
        self.on_start, self.limited, self.cards_at_cleanup = on_start, limited, []

    def new_sandbox(self, files):
        return None

    def remove_sandbox(self, sandbox):
        if self.out is not None:  # what was already saved when the sandbox was removed
            self.cards_at_cleanup.append(sorted(p.name for p in self.out.glob("*.txt")))

    def start(self, message, sandbox, options):
        if self.out is not None:  # what was already saved when this session began
            self.seen_on_disk.append(sorted(p.name for p in self.out.glob("*.json")))
        self.started.append(message)
        if self.on_start:
            self.on_start()
        if self.limited:
            raise self.RateLimited("Free usage limit reached")
        case = next(c for c in CASES if c in message.replace(" ", "-") or CASE_WORDS[c] in message)
        if case in self.fail:
            raise RuntimeError("Free usage limit reached")
        shape = ec.eval_cases.load_card(ec.REPO / "evals" / "cards" / case).expect["shape"]
        text = f"/improve · Shape ({shape}) · runner-up: none · Skill: none\n\nWhy: x"
        return mock.Mock(text=text, wall_s=1.0, tokens=10, cost_usd=0.0)


CASES = ["s06-bed", "s12-dead-code"]
CASE_WORDS = {"s06-bed": "going to bed", "s12-dead-code": "dead code"}


class Revision(unittest.TestCase):
    def git(self, head, dirty):
        def run(cmd, **k):
            out = head if "rev-parse" in cmd else (" M SKILL.md" if dirty else "")
            return mock.Mock(stdout=out + "\n")
        return mock.patch.object(ec.subprocess, "run", side_effect=run)

    def test_a_clean_tree_is_its_head(self):
        with self.git("abc1234", dirty=False):
            self.assertEqual(ec.revision(), "abc1234")

    def test_a_dirty_tree_is_the_hash_of_the_skill_under_test(self):
        with self.git("abc1234", dirty=True):
            rev = ec.revision()
        self.assertEqual(rev, "skill-" + ec.skill_hash())
        self.assertNotIn("abc1234", rev)


class Unjudged(unittest.TestCase):
    def row(self, **k):
        base = dict(case="c", run=1, expected_shape=4, actual_shape=4, failed_rules=[], judge={}, wall_s=1.0,
                    tokens=1, cost_usd=0.0, card="x")
        base.update(k)
        return ec.CardResult(**base)

    def test_a_card_that_wanted_a_judge_and_got_none_does_not_pass(self):
        self.assertFalse(self.row(judge_wanted=1, judged=False).passed)
        self.assertFalse(self.row(judge_wanted=1, judged=True, judge={}).passed)
        self.assertTrue(self.row(judge_wanted=1, judged=True, judge={"item": True}).passed)
        self.assertTrue(self.row(judge_wanted=0).passed)


class RunnerLock(unittest.TestCase):
    """runner.pid is claimed atomically with its content (pid and process start time), never read as stale while
    empty or unreadable, and never renamed or removed by a runner that does not hold it."""

    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="lock-"))
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.lock = self.dir / "runner.pid"

    def test_a_free_folder_is_claimed_with_pid_and_start_time(self):
        ok, why = ec.take_lock(self.dir)
        self.assertTrue(ok, why)
        self.assertEqual(self.lock.read_text(encoding="utf-8").split()[0], str(os.getpid()))
        self.assertEqual(self.lock.read_text(encoding="utf-8").split(None, 1)[1].strip(), ec.process_start(os.getpid()))

    def test_the_lock_never_exists_empty(self):
        real_link = os.link
        seen = []

        def link(src, dst, *a, **k):
            seen.append(Path(src).read_text(encoding="utf-8"))
            return real_link(src, dst, *a, **k)
        with mock.patch.object(ec.os, "link", side_effect=link):
            self.assertTrue(ec.take_lock(self.dir)[0])
        self.assertTrue(seen and seen[0].strip())

    def test_an_empty_lock_is_refused(self):
        # the interleaving the reviewer used: a second claimant meets the first one's lock before it has content
        self.lock.write_text("", encoding="utf-8")
        ok, why = ec.take_lock(self.dir)
        self.assertFalse(ok)
        self.assertIn(str(self.lock), why)
        self.assertEqual(self.lock.read_text(encoding="utf-8"), "")

    def test_an_unreadable_lock_is_refused(self):
        self.lock.write_text("not a pid", encoding="utf-8")
        self.assertFalse(ec.take_lock(self.dir)[0])
        self.assertEqual(self.lock.read_text(encoding="utf-8"), "not a pid")

    def test_a_live_runner_keeps_its_lock(self):
        self.assertTrue(ec.take_lock(self.dir)[0])
        ok, why = ec.take_lock(self.dir)
        self.assertFalse(ok)
        self.assertIn(str(self.lock), why)

    def test_a_lock_left_by_a_dead_runner_is_refused_and_left_in_place(self):
        dead = "999999 Thu Jan  1 00:00:00 1970\n"
        self.lock.write_text(dead, encoding="utf-8")
        ok, why = ec.take_lock(self.dir)
        self.assertFalse(ok)
        self.assertIn("looks dead", why)
        self.assertIn(f"delete {self.lock} by hand", why)
        self.assertEqual(self.lock.read_text(encoding="utf-8"), dead)
        self.assertEqual(sorted(p.name for p in self.dir.iterdir()), ["runner.pid"])

    def test_a_refusal_says_when_the_recorded_runner_looks_alive(self):
        self.assertTrue(ec.take_lock(self.dir)[0])
        ok, why = ec.take_lock(self.dir)
        self.assertFalse(ok)
        self.assertIn("looks alive", why)

    def test_the_runner_never_renames_or_removes_an_existing_lock(self):
        self.lock.write_text("999999 Thu Jan  1 00:00:00 1970\n", encoding="utf-8")
        with mock.patch.object(ec.os, "rename", side_effect=AssertionError("renamed")), \
             mock.patch.object(ec.os, "replace", side_effect=AssertionError("replaced")):
            self.assertFalse(ec.take_lock(self.dir)[0])
        self.assertTrue(self.lock.exists())

    def test_release_removes_only_its_own_lock(self):
        self.lock.write_text("999999 x\n", encoding="utf-8")
        ec.release_lock(self.dir)
        self.assertTrue(self.lock.exists())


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

    def run_main(self, driver, runs=1, judge_patch=True):
        judged = mock.patch.object(ec, "judge", return_value=({}, 0.0)) if judge_patch else mock.MagicMock()
        with mock.patch.object(ec.drivers, "load", return_value=driver), \
             mock.patch.object(ec.drivers, "with_backoff",
                               side_effect=lambda d, call, *a, sleep=None, **k: call(*a, **k)), \
             judged, mock.patch("sys.stdout", new_callable=lambda: io.TextIOWrapper(io.BytesIO())):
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

    def test_the_runner_records_its_own_process_id_while_it_runs(self):
        seen = []
        self.run_main(FakeDriver(on_start=lambda: seen.append((self.out / "runner.pid").read_text(encoding="utf-8"))))
        self.assertEqual(seen[0].split()[0], str(os.getpid()))

    def test_a_saved_row_is_reused_only_for_the_same_revision_prompt_model_and_driver(self):
        self.run_main(FakeDriver())
        for field, value in (("revision", "0000000"), ("prompt_sha", "x"), ("model", "other"), ("driver", "other")):
            row = self.out / "card-s06-bed-run1.json"
            data = json.loads(row.read_text(encoding="utf-8"))
            kept = data[field]
            data[field] = value
            row.write_text(json.dumps(data), encoding="utf-8")
            again = FakeDriver()
            self.run_main(again)
            self.assertEqual(len(again.started), 1, field)
            self.assertIn("going to bed", again.started[0])
            self.assertEqual(json.loads(row.read_text(encoding="utf-8"))[field], kept)

    def test_a_second_runner_on_the_same_folder_is_refused(self):
        (self.out / "runner.pid").write_text(f"{os.getpid()} {ec.process_start(os.getpid())}\n", encoding="utf-8")
        blocked = FakeDriver()
        self.assertEqual(self.run_main(blocked), 2)
        self.assertEqual(blocked.started, [])

    def test_a_lock_left_by_a_dead_runner_is_refused_and_kept(self):
        (self.out / "runner.pid").write_text("999999 Thu Jan  1 00:00:00 1970\n", encoding="utf-8")
        driver = FakeDriver()
        self.assertEqual(self.run_main(driver), 2)
        self.assertEqual(driver.started, [])
        self.assertTrue((self.out / "runner.pid").exists())

    def test_the_lock_is_removed_on_a_normal_exit(self):
        self.run_main(FakeDriver())
        self.assertFalse((self.out / "runner.pid").exists())

    def test_a_stop_made_while_the_sandbox_is_prepared_starts_no_session(self):
        driver = FakeDriver()
        driver.new_sandbox = lambda files: (self.out / "STOP").write_text("", encoding="utf-8")
        removed = []
        driver.remove_sandbox = removed.append
        self.run_main(driver)
        self.assertEqual(driver.started, [])
        self.assertEqual(len(removed), 1)

    def test_finishing_a_checkpoint_replaces_it_whole(self):
        # an interruption while the finished row is written leaves the checkpoint readable
        self.run_main(FakeDriver())
        row = self.out / "card-s06-bed-run1.json"
        before = row.read_text(encoding="utf-8")
        result = ec.CardResult(**json.loads(before))
        with ec.output_root.OutputRoot(self.out) as out, \
             mock.patch.object(ec.output_root.os, "replace", side_effect=OSError("interrupted")):
            with self.assertRaises(OSError):
                ec.save(out, dataclasses.replace(result, judged=True, judge={"item": True}))
        self.assertEqual(row.read_text(encoding="utf-8"), before)
        self.assertEqual([p.name for p in self.out.iterdir() if p.name.startswith(".")], [])

    def test_the_card_is_saved_before_its_sandbox_is_removed(self):
        driver = FakeDriver(out=self.out)
        self.run_main(driver)
        self.assertIn("card-s06-bed-run1.txt", driver.cards_at_cleanup[0])

    def test_a_stop_during_backoff_starts_no_retry_and_counts_nothing(self):
        stop = lambda: (self.out / "STOP").write_text("", encoding="utf-8")
        driver = FakeDriver(on_start=stop, limited=True)
        with mock.patch.object(ec.drivers, "load", return_value=driver), \
             mock.patch.object(ec, "judge", return_value=({}, 0.0)), \
             mock.patch("sys.stdout", new_callable=lambda: io.TextIOWrapper(io.BytesIO())):
            code = ec.main(["--only", *CASES, "--runs", "1", "-j", "1", "--out", str(self.out)])
        self.assertEqual((code, len(driver.started)), (1, 1))
        self.assertEqual(list(self.out.glob("*.json")), [])
        self.assertIn("2 cards not run", (self.out / "report.md").read_text(encoding="utf-8"))

    def test_a_stop_before_judging_skips_the_judge_and_the_card_runs_again_later(self):
        stop = lambda: (self.out / "STOP").write_text("", encoding="utf-8")
        load = ec.eval_cases.load_card
        with_items = lambda d: dataclasses.replace(load(d), judge_items={"item": "criteria"})
        judge = mock.Mock(return_value=({"item": True}, 0.01, "item: PASS - ok"))
        with mock.patch.object(ec.eval_cases, "load_card", side_effect=with_items), \
             mock.patch.object(ec, "judge", judge):
            self.run_main(FakeDriver(on_start=stop), judge_patch=False)
            judge.assert_not_called()
            self.assertTrue((self.out / "card-s06-bed-run1.txt").exists())
            report = (self.out / "report.md").read_text(encoding="utf-8")
            self.assertIn("| card-s06-bed | 1 |", report)
            self.assertIn("not judged", report)
            (self.out / "STOP").unlink()
            again = FakeDriver()
            self.run_main(again, judge_patch=False)
            self.assertEqual(len(again.started), 1)  # only the card never started; the saved one is judged
            self.assertIn("dead code", again.started[0])
            self.assertEqual(judge.call_count, 2)
            report = (self.out / "report.md").read_text(encoding="utf-8")
            self.assertIn("for 1 completed sessions this time", report)
            self.assertNotIn("not judged", report)

    def test_the_report_names_what_the_driver_left_under_the_home_folder(self):
        driver = FakeDriver()
        driver.left_projects = lambda: [Path("/h/.claude/projects/-tmp-improve-sbx-1")]
        self.run_main(driver)
        report = (self.out / "report.md").read_text(encoding="utf-8")
        self.assertIn("Left under ~/.claude/projects", report)
        self.assertIn("- -tmp-improve-sbx-1", report)

    def test_more_runs_later_adds_only_the_new_runs(self):
        self.run_main(FakeDriver())
        again = FakeDriver()
        self.run_main(again, runs=2)
        self.assertEqual(len(again.started), 2)
        self.assertIn("| card-s06-bed | 2 |", (self.out / "report.md").read_text(encoding="utf-8"))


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


class CardDriver:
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
        r = ec.run_one(CardDriver(self.tc.MULTI_CARD), self.case(dict(self.tc.MULTI_EXPECT)), 1, {})
        self.assertEqual((r.expected_parts, r.actual_parts), (3, 3))
        self.assertEqual(r.split, {"count": True, "merges": True, "order": True})
        self.assertTrue(r.passed, r.failed_rules)

    def test_wrong_order_is_scored(self):
        expect = dict(self.tc.MULTI_EXPECT, after=[["readme", "cause"]])
        r = ec.run_one(CardDriver(self.tc.MULTI_CARD), self.case(expect), 1, {})
        self.assertEqual(r.split, {"count": True, "merges": True, "order": False})

    def test_a_skipped_rule_does_not_fail_the_card(self):
        # A case that doesn't say whether the work changes code skips the fix-it rule; that is no failure.
        r = ec.run_one(CardDriver(self.tc.GOOD_CARD), self.case({"shape": 4},
                       "/improve add a --verbose flag to cli.py that prints each row"), 1, {})
        self.assertNotIn("fix-it-lines", r.failed_rules)
        self.assertEqual(r.failed_rules, [])


if __name__ == "__main__":
    unittest.main()
