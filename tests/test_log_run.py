"""Offline tests for scripts/log_run.py, the one writer of improve's run log.

The 1,000-run case goes through the command line exactly as SKILL.md has the agent call it: write a staging file
run-<8 letters or digits>.json in the data folder, run the script on it. The robustness cases cover sessions appending
at once, a retry after an interrupted write, line separators inside strings, undecodable input and symlinks.
"""

import os
import random
import string

import datetime
import json
from unittest import mock
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
SCRIPT = REPO / "scripts" / "log_run.py"
sys.path.insert(0, str(SCRIPT.parent))
sys.dont_write_bytecode = True  # no __pycache__ inside the skill folder the drivers copy
import log_run  # noqa: E402


def record(n, **extra):
    return {"prompt": f"prompt {n}", "shapes": [4], "skills": ["none, improve writes the prompt (built-in)"],
            "replies": ["1"], "ran": f"rewrite {n}", **extra}


class Base(unittest.TestCase):
    def setUp(self):
        self.data = Path(tempfile.mkdtemp(prefix="improve-log-"))
        self.addCleanup(shutil.rmtree, self.data, True)
        # The script finds its data folder as SKILL.md says: IMPROVE_DATA_DIR, else ~/.claude/improve-data. Every
        # test sets it, so no test can reach the real folder.
        env = mock.patch.dict(os.environ, {"IMPROVE_DATA_DIR": str(self.data)})
        env.start()
        self.addCleanup(env.stop)

    def log_lines(self):
        """The log's rows, split on newline only: the separator the script writes."""
        return (self.data / log_run.LOG).read_text(encoding="utf-8").split("\n")[:-1]

    def staging(self, rec, name=None):
        name = name or "run-" + "".join(random.choice(string.ascii_lowercase + string.digits) for _ in range(8)) + ".json"
        path = self.data / name
        path.write_text(json.dumps(rec) if not isinstance(rec, str) else rec, encoding="utf-8")
        return path

    def cli(self, rec, name=None):
        path = self.staging(rec, name)
        self.last_staging = path
        return subprocess.run([sys.executable, str(SCRIPT), str(path)], capture_output=True, text=True)


class ThousandRuns(Base):
    def test_1000_runs_through_the_command_leave_exactly_the_last_200_and_a_valid_file(self):
        for n in range(1, 1001):
            done = self.cli(record(n))
            self.assertEqual(done.returncode, 0, done.stderr)
            self.assertFalse(self.last_staging.exists())
        lines = self.log_lines()
        self.assertEqual(len(lines), 200)
        runs = [json.loads(l) for l in lines]  # every line parses: the file is valid JSON Lines
        self.assertEqual([r["prompt"] for r in runs], [f"prompt {n}" for n in range(801, 1001)])
        self.assertTrue((self.data / log_run.LOG).read_text(encoding="utf-8").endswith("}\n"))
        self.assertEqual(sorted(p.name for p in self.data.iterdir() if p.name != log_run.LOCK), sorted([log_run.COMMITTED, log_run.LOG]))  # ids of the 800 trimmed runs

    def test_each_run_adds_exactly_one_line_until_the_cap(self):
        for n in range(1, 206):
            log_run.append(self.data, record(n))
            self.assertEqual(len(self.log_lines()), min(n, 200))


class TheLine(Base):
    def test_one_line_with_the_date_and_every_field(self):
        rec = record(1, replies=["make it shorter", "1 but keep the old output format"],
                     proposal={"kind": "default", "text": "Keep the old output format.", "outcome": "saved"})
        rec["prompt"] = "fix the\nmulti-line «prompt»"
        log_run.append(self.data, rec, now=datetime.datetime(2026, 12, 9, 14, 30))
        (line,) = self.log_lines()
        self.assertEqual(json.loads(line), {"date": "2026-12-09T14:30", **rec})
        self.assertNotIn("id", json.loads(line))  # a direct append has no staging file, so no run id

    def test_a_cancelled_run_logs_null_for_what_ran(self):
        log_run.append(self.data, record(1, replies=["4"], ran=None))
        self.assertIsNone(json.loads(self.log_lines()[0])["ran"])

    def test_a_bad_record_is_refused_and_nothing_is_written(self):
        log_run.append(self.data, record(1))
        before = (self.data / log_run.LOG).read_bytes()
        for bad in [{**record(2), "shapes": [13]}, {k: v for k, v in record(2).items() if k != "ran"},
                    {**record(2), "replies": "1"}, {**record(2), "proposal": {"kind": "rule", "text": "x",
                                                                                "outcome": "saved"}},
                    {**record(2), "reply": "1"}, ["not", "an", "object"]]:
            with self.assertRaises(ValueError):
                log_run.append(self.data, bad)
        self.assertEqual((self.data / log_run.LOG).read_bytes(), before)

    def test_the_command_keeps_a_bad_run_json_and_says_why(self):
        done = self.cli({**record(1), "shapes": "4"})
        self.assertEqual(done.returncode, 2)
        self.assertIn("'shapes'", done.stderr)
        self.assertTrue(self.last_staging.exists())
        self.assertFalse((self.data / log_run.LOG).exists())

    def test_a_broken_line_from_a_hand_edit_is_dropped_and_reported(self):
        log_run.append(self.data, record(1))
        with open(self.data / log_run.LOG, "a", encoding="utf-8") as f:
            f.write("{half a line\n")
        done = self.cli(record(2))
        self.assertEqual(done.returncode, 0)
        self.assertIn("dropped line 2", done.stderr)
        self.assertEqual([json.loads(l)["prompt"] for l in self.log_lines()], ["prompt 1", "prompt 2"])


class Declined(Base):
    def test_a_declined_proposal_goes_to_declined_md_once(self):
        p = {"kind": "default", "text": "Leave every change  uncommitted.", "outcome": "declined"}
        log_run.append(self.data, record(1, proposal=p))
        log_run.append(self.data, record(2, proposal=p))
        self.assertEqual((self.data / log_run.DECLINED).read_text(encoding="utf-8"),
                         "- Leave every change uncommitted.\n")

    def test_a_saved_proposal_does_not(self):
        log_run.append(self.data, record(1, proposal={"kind": "inventory", "text": "x → y · found in session list",
                                                      "outcome": "saved"}))
        self.assertFalse((self.data / log_run.DECLINED).exists())

    def test_a_hand_written_declined_file_is_kept(self):
        (self.data / log_run.DECLINED).write_text("# Never offer\n- one", encoding="utf-8")
        log_run.append(self.data, record(1, proposal={"kind": "default", "text": "two", "outcome": "declined"}))
        self.assertEqual((self.data / log_run.DECLINED).read_text(encoding="utf-8"), "# Never offer\n- one\n- two\n")


if __name__ == "__main__":
    unittest.main()


class Robust(Base):
    def test_sessions_appending_at_once_lose_no_row(self):
        procs = []
        for n in range(24):
            path = self.staging(record(n))
            procs.append(subprocess.Popen([sys.executable, str(SCRIPT), str(path)], stdout=subprocess.PIPE,
                                          stderr=subprocess.PIPE))
        for p in procs:
            _, err = p.communicate()
            self.assertEqual(p.returncode, 0, err)
        self.assertEqual(sorted(json.loads(l)["prompt"] for l in self.log_lines()),
                         sorted(f"prompt {n}" for n in range(24)))
        self.assertFalse(list(self.data.glob("run-*.json")))

    def test_a_staging_file_needs_its_own_name(self):
        done = self.cli(record(1), name="run.json")
        self.assertEqual(done.returncode, 2)
        self.assertIn("run-", done.stderr)
        self.assertFalse((self.data / log_run.LOG).exists())

    def test_a_retry_after_an_interrupted_write_neither_duplicates_nor_loses_the_decline(self):
        rec = record(1, proposal={"kind": "default", "text": "Leave changes uncommitted.", "outcome": "declined"})
        path = self.staging(rec)
        with mock.patch.object(log_run, "_add_declined", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                log_run.main([str(path)])
        self.assertTrue(path.exists())          # the staging file stays for the retry
        self.assertEqual(len(self.log_lines()), 1)
        self.assertEqual(log_run.main([str(path)]), 0)
        self.assertEqual(len(self.log_lines()), 1)
        self.assertEqual((self.data / log_run.DECLINED).read_text(encoding="utf-8"), "- Leave changes uncommitted.\n")
        self.assertFalse(path.exists())

    def test_the_reviewers_sequence_interrupted_then_200_rows_then_a_retry_adds_nothing(self):
        rec = record("old", proposal={"kind": "default", "text": "Leave changes uncommitted.", "outcome": "declined"})
        path = self.staging(rec)
        with mock.patch.object(log_run, "_add_declined", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                log_run.main([str(path)])
        for n in range(200):
            log_run.append(self.data, record(n), run_id=f"later-{n}")
        self.assertEqual(log_run.main([str(path)]), 0)
        prompts = [json.loads(l)["prompt"] for l in self.log_lines()]
        self.assertEqual(prompts, [f"prompt {n}" for n in range(200)])  # the old run did not come back
        self.assertEqual((self.data / log_run.DECLINED).read_text(encoding="utf-8"), "- Leave changes uncommitted.\n")
        self.assertFalse(path.exists())

    def test_once_the_staging_file_is_gone_a_retry_does_nothing(self):
        path = self.staging(record(1))
        self.assertEqual(log_run.main([str(path)]), 0)
        before = (self.data / log_run.LOG).read_bytes()
        self.assertEqual(log_run.main([str(path)]), 0)
        self.assertEqual((self.data / log_run.LOG).read_bytes(), before)

    def test_a_staging_file_that_was_never_written_fails_with_no_staging_file(self):
        path = self.data / "run-neverMd1.json"
        done = subprocess.run([sys.executable, str(SCRIPT), str(path)], capture_output=True, text=True)
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("no staging file", done.stderr)
        self.assertFalse((self.data / log_run.LOG).exists())

    def test_a_logged_run_whose_row_left_the_log_still_counts_as_logged(self):
        path = self.staging(record("old"))
        self.assertEqual(log_run.main([str(path)]), 0)
        for n in range(200):
            log_run.append(self.data, record(n), run_id=f"later-{n}")
        self.assertNotIn(path.stem[4:], (self.data / log_run.LOG).read_text(encoding="utf-8"))
        self.assertEqual(log_run.main([str(path)]), 0)

    def test_ids_of_trimmed_rows_are_kept_beside_the_log_up_to_a_cap(self):
        for n in range(10):
            log_run.append(self.data, record(n), run_id=f"id-{n}", keep=3)
        ids = (self.data / log_run.COMMITTED).read_text(encoding="utf-8").split()
        self.assertEqual(ids, [f"id-{n}" for n in range(7)])
        with mock.patch.object(log_run, "COMMITTED_KEEP", 4):
            log_run.append(self.data, record(10), run_id="id-10", keep=3)
        self.assertEqual((self.data / log_run.COMMITTED).read_text(encoding="utf-8").split(),
                         ["id-4", "id-5", "id-6", "id-7"])

    def test_a_staging_file_outside_the_data_folder_is_refused(self):
        other = Path(tempfile.mkdtemp(prefix="improve-other-"))
        self.addCleanup(shutil.rmtree, other, True)
        path = other / "run-abcd1234.json"
        path.write_text(json.dumps(record(1)), encoding="utf-8")
        self.assertEqual(log_run.main([str(path)]), 2)
        self.assertFalse((other / log_run.LOG).exists())
        self.assertFalse((self.data / log_run.LOG).exists())
        self.assertTrue(path.exists())

    def test_the_same_staging_file_run_twice_is_one_row(self):
        path = self.staging(record(1))
        copy = path.read_bytes()
        self.assertEqual(log_run.main([str(path)]), 0)
        path.write_bytes(copy)
        self.assertEqual(log_run.main([str(path)]), 0)
        self.assertEqual(len(self.log_lines()), 1)

    def test_line_separators_inside_a_string_never_split_a_row(self):
        log_run.append(self.data, record(1, prompt="a\u2028b\u2029c\u0085d\x0be\x1cf"))
        log_run.append(self.data, record(2))
        raw = (self.data / log_run.LOG).read_text(encoding="utf-8")
        self.assertEqual(raw.count("\n"), 2)
        self.assertEqual(len(raw.splitlines()), 2)  # even a reader that splits on every separator sees two rows
        self.assertEqual(json.loads(self.log_lines()[0])["prompt"], "a\u2028b\u2029c\u0085d\x0be\x1cf")

    def test_an_undecodable_line_is_dropped_and_appends_go_on(self):
        log_run.append(self.data, record(1))
        with open(self.data / log_run.LOG, "ab") as f:
            f.write(b'{"prompt": "\xff\xfe"}\n')
        done = self.cli(record(2))
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("dropped line 2", done.stderr)
        self.assertEqual([json.loads(l)["prompt"] for l in self.log_lines()], ["prompt 1", "prompt 2"])

    def test_an_undecodable_staging_file_is_refused_and_kept(self):
        path = self.data / "run-abcd1234.json"
        path.write_bytes(b'{"prompt": "\xff"}')
        self.assertEqual(log_run.main([str(path)]), 2)
        self.assertTrue(path.exists())

    def test_an_undecodable_declined_file_still_takes_a_decline(self):
        (self.data / log_run.DECLINED).write_bytes(b"- caf\xe9\n")
        log_run.append(self.data, record(1, proposal={"kind": "default", "text": "two", "outcome": "declined"}))
        self.assertTrue((self.data / log_run.DECLINED).read_bytes().endswith(b"- two\n"))


@unittest.skipIf(os.name == "nt", "symlinks need privileges on Windows")
class Symlinks(Base):
    def setUp(self):
        super().setUp()
        self.elsewhere = Path(tempfile.mkdtemp(prefix="improve-elsewhere-"))
        self.addCleanup(shutil.rmtree, self.elsewhere, True)

    def assert_refused(self, path):
        self.assertEqual(log_run.main([str(path)]), 2)
        self.assertEqual(sorted(p.name for p in self.elsewhere.iterdir()), sorted(self.before))

    def test_a_symlinked_data_folder_is_refused(self):
        link = self.data / "linked"
        link.symlink_to(self.elsewhere, target_is_directory=True)
        (self.elsewhere / "run-abcd1234.json").write_text(json.dumps(record(1)), encoding="utf-8")
        self.before = ["run-abcd1234.json"]
        self.assert_refused(link / "run-abcd1234.json")
        self.assertFalse((self.elsewhere / log_run.LOG).exists())

    def test_a_symlinked_log_is_refused(self):
        (self.elsewhere / "target.jsonl").write_text("", encoding="utf-8")
        (self.data / log_run.LOG).symlink_to(self.elsewhere / "target.jsonl")
        self.before = ["target.jsonl"]
        self.assert_refused(self.staging(record(1)))
        self.assertEqual((self.elsewhere / "target.jsonl").read_text(encoding="utf-8"), "")

    def test_a_symlinked_declined_file_is_refused(self):
        (self.elsewhere / "target.md").write_text("", encoding="utf-8")
        (self.data / log_run.DECLINED).symlink_to(self.elsewhere / "target.md")
        self.before = ["target.md"]
        rec = record(1, proposal={"kind": "default", "text": "x", "outcome": "declined"})
        self.assert_refused(self.staging(rec))
        self.assertEqual((self.elsewhere / "target.md").read_text(encoding="utf-8"), "")

    def test_a_symlinked_data_folder_setting_is_resolved_and_used(self):
        link = self.data.parent / (self.data.name + "-link")
        link.symlink_to(self.elsewhere, target_is_directory=True)
        self.addCleanup(link.unlink)
        (self.elsewhere / "run-abcd1234.json").write_text(json.dumps(record(1)), encoding="utf-8")
        with mock.patch.dict(os.environ, {"IMPROVE_DATA_DIR": str(link)}):
            self.assertEqual(log_run.main([str(link / "run-abcd1234.json")]), 0)
        self.assertEqual(sorted(p.name for p in self.elsewhere.iterdir() if p.name != log_run.LOCK), [log_run.LOG])

    def test_a_symlinked_claude_folder_below_home_is_resolved_and_used(self):
        """A synced or relocated ~/.claude works; the run is logged in the folder it points to."""
        home = Path(tempfile.mkdtemp(prefix="improve-home-"))
        self.addCleanup(shutil.rmtree, home, True)
        (self.elsewhere / "claude" / "improve-data").mkdir(parents=True)
        (home / ".claude").symlink_to(self.elsewhere / "claude", target_is_directory=True)
        staging = home / ".claude" / "improve-data" / "run-abcd1234.json"
        staging.write_text(json.dumps(record(1)), encoding="utf-8")
        env = {k: v for k, v in os.environ.items() if k != "IMPROVE_DATA_DIR"}
        env["HOME"] = str(home)
        done = subprocess.run([sys.executable, str(SCRIPT), str(staging)], capture_output=True, text=True, env=env)
        self.assertEqual(done.returncode, 0, done.stderr)
        real = self.elsewhere / "claude" / "improve-data"
        self.assertEqual(sorted(p.name for p in real.iterdir() if p.name != log_run.LOCK), [log_run.LOG])

    def test_a_symlink_inside_the_resolved_folder_is_still_refused(self):
        """Resolving the folder does not loosen what is below it: a linked log under a linked ~/.claude is refused."""
        home = Path(tempfile.mkdtemp(prefix="improve-home-"))
        self.addCleanup(shutil.rmtree, home, True)
        real = self.elsewhere / "claude" / "improve-data"
        real.mkdir(parents=True)
        (home / ".claude").symlink_to(self.elsewhere / "claude", target_is_directory=True)
        (self.elsewhere / "target.jsonl").write_text("", encoding="utf-8")
        (real / log_run.LOG).symlink_to(self.elsewhere / "target.jsonl")
        staging = real / "run-abcd1234.json"
        staging.write_text(json.dumps(record(1)), encoding="utf-8")
        env = {k: v for k, v in os.environ.items() if k != "IMPROVE_DATA_DIR"}
        env["HOME"] = str(home)
        done = subprocess.run([sys.executable, str(SCRIPT), str(staging)], capture_output=True, text=True, env=env)
        self.assertEqual(done.returncode, 2, done.stdout)
        self.assertEqual((self.elsewhere / "target.jsonl").read_text(encoding="utf-8"), "")
        self.assertTrue(staging.exists())

    def test_a_symlinked_staging_file_is_refused(self):
        (self.elsewhere / "rec.json").write_text(json.dumps(record(1)), encoding="utf-8")
        (self.data / "run-abcd1234.json").symlink_to(self.elsewhere / "rec.json")
        self.before = ["rec.json"]
        self.assert_refused(self.data / "run-abcd1234.json")
        self.assertFalse((self.data / log_run.LOG).exists())
