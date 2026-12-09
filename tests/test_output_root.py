"""Offline tests for the output root: run output goes only where no confined run can write (inside the home folder,
which every confined profile closes), checked before any session starts, and written without following links."""

import io
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import drivers
import eval_cards
import eval_latency
import eval_quality
import live_replies
import output_root

RESULTS = eval_quality.EVALS / "results"


class RootMustBeInsideHome(unittest.TestCase):
    def test_a_folder_under_the_temp_folder_is_refused(self):
        with self.assertRaisesRegex(output_root.OutputRootRefused, "inside your home folder"):
            output_root.OutputRoot(Path(tempfile.gettempdir()) / "improve-out")
        self.assertFalse((Path(tempfile.gettempdir()) / "improve-out").exists())

    def test_the_default_results_folder_is_accepted(self):
        RESULTS.mkdir(parents=True, exist_ok=True)
        path = RESULTS / ".offline-test-default"
        self.addCleanup(shutil.rmtree, path, True)
        with output_root.OutputRoot(path) as root:
            root.write("runs/raw-1/final.txt", "done")
        self.assertEqual((path / "runs" / "raw-1" / "final.txt").read_text(encoding="utf-8"), "done")

    def test_writes_follow_no_link_inside_the_root(self):
        RESULTS.mkdir(parents=True, exist_ok=True)
        path = Path(tempfile.mkdtemp(prefix=".offline-test-", dir=RESULTS))
        self.addCleanup(shutil.rmtree, path, True)
        outside = Path(tempfile.mkdtemp(prefix="outside-"))
        self.addCleanup(shutil.rmtree, outside, True)
        (path / "runs").symlink_to(outside)
        (path / "report.md").symlink_to(outside / "report.md")
        with output_root.OutputRoot(path) as root:
            with self.assertRaises(OSError):
                root.write("runs/raw-1/final.txt", "x")
            with self.assertRaises(OSError):
                root.write("report.md", "x")
        self.assertEqual(list(outside.iterdir()), [])


class EveryRunnerChecksBeforeAnySession(unittest.TestCase):
    """--out under the temp folder: refused with exit 2, and no driver is loaded or session started."""

    def run_main(self, main, argv):
        parent = Path(tempfile.mkdtemp(prefix="improve-out-"))
        self.addCleanup(shutil.rmtree, parent, True)
        out = parent / "out"
        with mock.patch.object(drivers, "load", side_effect=AssertionError("a session would start")), \
                mock.patch("sys.stdout", io.TextIOWrapper(io.BytesIO(), encoding="utf-8")) as stdout:
            code = main(argv + ["--out", str(out)])
            stdout.seek(0)
            printed = stdout.buffer.getvalue().decode("utf-8")
        self.assertEqual(code, 2)
        self.assertIn("inside your home folder", printed)
        self.assertFalse(out.exists())

    def test_eval_quality(self):
        with mock.patch.object(eval_quality, "run_driver", side_effect=AssertionError("a session would start")), \
                mock.patch.object(eval_quality, "run_plugin_eval", side_effect=AssertionError("plugin eval")):
            self.run_main(eval_quality.main, ["vague-summary"])

    def test_eval_cards(self):
        self.run_main(eval_cards.main, [])

    def test_eval_latency(self):
        self.run_main(eval_latency.main, [])

    def test_live_replies(self):
        self.run_main(live_replies.main, [])

    def test_eval_quality_default_root_is_accepted(self):
        made = []

        def no_runs(case, runs, cap, concurrency, out, agent="opencode", model=None, **_):
            made.append(out.path)
            return {"raw": [], "improve": []}, 0.0, False
        with mock.patch.object(eval_quality, "run_driver", no_runs), \
                mock.patch("sys.stdout", io.TextIOWrapper(io.BytesIO(), encoding="utf-8")):
            code = eval_quality.main(["vague-summary", "--runs", "1"])
        for path in made:
            self.addCleanup(shutil.rmtree, path, True)
        self.assertEqual(code, 1)  # "an arm has no runs": the runner got past the root check
        self.assertEqual(len(made), 1)
        self.assertEqual(made[0].parent, RESULTS.resolve())


if __name__ == "__main__":
    unittest.main()
