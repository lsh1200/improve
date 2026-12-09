"""Offline tests for evals/manual-data.sh, the manual check's data-folder guard, in a throwaway HOME."""

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "evals" / "manual-data.sh"


class ManualData(unittest.TestCase):
    def setUp(self):
        self.home = Path(tempfile.mkdtemp(prefix="improve-home-"))
        self.live = self.home / ".claude" / "improve-data"

    def tearDown(self):
        subprocess.run(["chmod", "-R", "u+w", str(self.home)])
        subprocess.run(["rm", "-rf", str(self.home)])

    def run_script(self, *args):
        return subprocess.run(["bash", str(SCRIPT), *args], capture_output=True, text=True,
                              env=dict(os.environ, HOME=str(self.home)))

    def seed(self):
        (self.live / "sub").mkdir(parents=True)
        (self.live / "inventory.md").write_text("- mine\n")
        (self.live / "sub" / "log.jsonl").write_text('{"a": 1}\n')

    def snapshot(self, root):
        return {p.relative_to(root).as_posix(): p.read_text() for p in root.rglob("*") if p.is_file()}

    def test_start_sets_the_data_aside_and_finish_puts_it_back_exactly(self):
        self.seed()
        before = self.snapshot(self.live)
        out = self.run_script("start")
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("2 files, checked", out.stdout)
        self.assertEqual(list(self.live.iterdir()), [])  # the check starts from an empty folder
        (self.live / "defaults.md").write_text("- a test default\n")  # what the check writes
        out = self.run_script("finish")
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual(self.snapshot(self.live), before)
        kept = [p for p in (self.home / ".claude").iterdir() if p.name.startswith("improve-data.check-")]
        self.assertEqual([self.snapshot(k) for k in kept if k.is_dir()], [{"defaults.md": "- a test default\n"}])

    def test_a_second_start_is_refused_until_finish(self):
        self.seed()
        self.run_script("start")
        out = self.run_script("start")
        self.assertNotEqual(out.returncode, 0)
        self.assertIn("already in progress", out.stderr)

    def test_finish_refuses_and_moves_nothing_when_the_saved_copy_changed(self):
        self.seed()
        self.run_script("start")
        saved = next(p for p in (self.home / ".claude").iterdir() if p.is_dir() and ".saved-" in p.name)
        (saved / "inventory.md").write_text("tampered\n")
        (self.live / "defaults.md").write_text("check data\n")
        out = self.run_script("finish")
        self.assertNotEqual(out.returncode, 0)
        self.assertEqual(self.snapshot(self.live), {"defaults.md": "check data\n"})
        self.assertTrue(saved.is_dir())

    def test_no_data_folder_before_means_none_put_back_and_the_check_data_kept(self):
        self.assertEqual(self.run_script("start").returncode, 0)
        (self.live / "log.jsonl").write_text("x\n")
        out = self.run_script("finish")
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertFalse(self.live.exists())
        self.assertTrue(any(p.name.startswith("improve-data.check-") for p in (self.home / ".claude").iterdir()))

    def test_an_old_backup_name_is_never_reused(self):
        self.seed()
        stale = self.home / ".claude" / "improve-data.saved-stale"
        stale.mkdir()
        self.run_script("start")
        self.run_script("finish")
        self.assertTrue(stale.is_dir())
        self.assertIn("inventory.md", self.snapshot(self.live))


if __name__ == "__main__":
    unittest.main()
