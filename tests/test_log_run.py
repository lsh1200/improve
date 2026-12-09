"""Offline tests for scripts/log_run.py, the one writer of improve's run log.

The 1,000-run case goes through the command line exactly as SKILL.md has the agent call it: write run.json in the
data folder, run the script on it.
"""

import datetime
import json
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

    def log_lines(self):
        return (self.data / log_run.LOG).read_text(encoding="utf-8").splitlines()

    def cli(self, rec):
        (self.data / "run.json").write_text(json.dumps(rec), encoding="utf-8")
        return subprocess.run([sys.executable, str(SCRIPT), str(self.data / "run.json")],
                              capture_output=True, text=True)


class ThousandRuns(Base):
    def test_1000_runs_through_the_command_leave_exactly_the_last_200_and_a_valid_file(self):
        for n in range(1, 1001):
            done = self.cli(record(n))
            self.assertEqual(done.returncode, 0, done.stderr)
            self.assertFalse((self.data / "run.json").exists())
        lines = self.log_lines()
        self.assertEqual(len(lines), 200)
        runs = [json.loads(l) for l in lines]  # every line parses: the file is valid JSON Lines
        self.assertEqual([r["prompt"] for r in runs], [f"prompt {n}" for n in range(801, 1001)])
        self.assertTrue((self.data / log_run.LOG).read_text(encoding="utf-8").endswith("}\n"))
        self.assertEqual(sorted(p.name for p in self.data.iterdir()), [log_run.LOG])  # no temp file left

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
        self.assertTrue((self.data / "run.json").exists())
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
