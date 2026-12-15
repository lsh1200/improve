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

    def run_script(self, *args, path_first=None):
        env = dict(os.environ, HOME=str(self.home))
        if path_first:
            env["PATH"] = f"{path_first}:{env['PATH']}"
        return subprocess.run(["bash", str(SCRIPT), *args], capture_output=True, text=True, env=env)

    def backups(self):
        claude = self.home / ".claude"
        return [p for p in claude.iterdir() if p.is_dir() and ".saved-" in p.name] if claude.exists() else []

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
        kept = [p for p in (self.home / ".claude").iterdir()
                if p.name.startswith("improve-data.check-") and not p.name.startswith("improve-data.check-state")]
        self.assertEqual([self.snapshot(k) for k in kept], [{"data/defaults.md": "- a test default\n"}])

    def test_a_second_start_is_refused_until_finish(self):
        self.seed()
        self.run_script("start")
        out = self.run_script("start")
        self.assertNotEqual(out.returncode, 0)
        self.assertIn("already in progress", out.stderr)

    def test_finish_refuses_and_moves_nothing_when_the_saved_copy_changed(self):
        self.seed()
        self.run_script("start")
        saved = self.backups()[0]
        (saved / "original" / "inventory.md").write_text("tampered\n")
        (saved / "copy" / "inventory.md").write_text("tampered\n")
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

    def test_start_keeps_a_checked_copy_beside_the_moved_original(self):
        self.seed()
        before = self.snapshot(self.live)
        self.assertEqual(self.run_script("start").returncode, 0)
        [saved] = self.backups()
        self.assertEqual(self.snapshot(saved / "copy"), before)
        self.assertEqual(self.snapshot(saved / "original"), before)

    def test_finish_puts_back_the_checked_copy_when_the_original_changed(self):
        self.seed()
        before = self.snapshot(self.live)
        self.run_script("start")
        [saved] = self.backups()
        (saved / "original" / "inventory.md").write_text("tampered\n")
        out = self.run_script("finish")
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual(self.snapshot(self.live), before)
        self.assertEqual((saved / "original" / "inventory.md").read_text(), "tampered\n")  # kept, not deleted

    def test_an_unreadable_file_stops_start_and_leaves_the_data_in_place(self):
        self.seed()
        secret = self.live / "sub" / "log.jsonl"
        secret.chmod(0)
        out = self.run_script("start")
        secret.chmod(0o644)
        self.assertNotEqual(out.returncode, 0)
        self.assertIn("Stopped", out.stderr)
        self.assertEqual(self.snapshot(self.live), {"inventory.md": "- mine\n", "sub/log.jsonl": '{"a": 1}\n'})
        again = self.run_script("start")  # the stopped start left no state behind that blocks a new one
        self.assertEqual(again.returncode, 0, again.stderr)

    def test_the_backup_is_recorded_before_the_live_folder_moves(self):
        self.seed()
        before = self.snapshot(self.live)
        shim = self.home / "bin"
        shim.mkdir()
        (shim / "mv").write_text("#!/bin/sh\nexit 1\n")
        (shim / "mv").chmod(0o755)
        out = self.run_script("start", path_first=shim)
        self.assertNotEqual(out.returncode, 0)
        self.assertEqual(self.snapshot(self.live), before)  # the switch failed; the data is where it was
        state = (self.home / ".claude" / "improve-data.check-state").read_text()
        [saved] = self.backups()
        self.assertIn(f"saved={saved}", state)
        self.assertEqual(self.snapshot(saved / "copy"), before)

    def test_a_run_holding_the_lock_makes_start_and_finish_refuse_and_move_nothing(self):
        self.seed()
        before = self.snapshot(self.live)
        lock = self.home / ".claude" / "improve-data.check-lock"
        lock.mkdir()
        (lock / "pid").write_text(f"{os.getpid()}\n")  # a live process holds it
        for command in ("start", "finish"):
            out = self.run_script(command)
            self.assertNotEqual(out.returncode, 0, command)
            self.assertIn("Another start or finish is running", out.stderr)
        self.assertEqual(self.snapshot(self.live), before)
        self.assertEqual(self.backups(), [])

    def test_start_and_finish_at_once_never_lose_the_data(self):
        for i in range(8):
            with self.subTest(i=i):
                self.tearDown()
                self.setUp()
                self.seed()
                before = self.snapshot(self.live)
                env = dict(os.environ, HOME=str(self.home))
                procs = [subprocess.Popen(["bash", str(SCRIPT), c], env=env, stdout=subprocess.PIPE,
                                          stderr=subprocess.PIPE) for c in ("start", "finish")]
                for p in procs:
                    p.communicate()
                state = self.home / ".claude" / "improve-data.check-state"
                if state.exists():  # a check is in progress: its backup holds the data
                    saved = state.read_text().split("saved=", 1)[1].strip()
                    self.assertEqual(self.snapshot(Path(saved) / "copy"), before)
                else:
                    self.assertEqual(self.snapshot(self.live), before)
                self.assertFalse((self.home / ".claude" / "improve-data.check-lock").exists())

    def test_an_empty_data_folder_is_set_aside_and_put_back(self):
        self.live.mkdir(parents=True)
        out = self.run_script("start")
        self.assertEqual(out.returncode, 0, out.stderr)
        (self.live / "log.jsonl").write_text("check\n")
        out = self.run_script("finish")
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual(list(self.live.iterdir()), [])

    def test_a_symlinked_data_folder_gets_a_real_independent_copy(self):
        real = self.home / "elsewhere" / "data"
        (real / "sub").mkdir(parents=True)
        (real / "inventory.md").write_text("- mine\n")
        (real / "sub" / "log.jsonl").write_text("x\n")
        (self.home / ".claude").mkdir()
        self.live.symlink_to(real, target_is_directory=True)
        before = self.snapshot(real)
        out = self.run_script("start")
        self.assertEqual(out.returncode, 0, out.stderr)
        [saved] = self.backups()
        copy = saved / "copy"
        self.assertFalse(copy.is_symlink())
        self.assertEqual(self.snapshot(copy), before)
        self.assertNotEqual(os.stat(copy / "inventory.md").st_ino, os.stat(real / "inventory.md").st_ino)
        (real / "inventory.md").write_text("changed later\n")
        self.assertEqual((copy / "inventory.md").read_text(), "- mine\n")

    def test_a_symlinked_claude_folder_round_trips(self):
        target = self.home / "dotclaude"
        (target / "improve-data").mkdir(parents=True)
        (target / "improve-data" / "inventory.md").write_text("- mine\n")
        (self.home / ".claude").symlink_to(target, target_is_directory=True)
        self.assertEqual(self.run_script("start").returncode, 0)
        (self.live / "defaults.md").write_text("check\n")
        out = self.run_script("finish")
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual(self.snapshot(self.live), {"inventory.md": "- mine\n"})


class ChecklistScripts(unittest.TestCase):
    def test_every_app_starts_on_a_scratch_data_folder_and_the_move_is_a_warned_fallback(self):
        text = (SCRIPT.parent / "manual-checklist.md").read_text(encoding="utf-8")
        s2 = next(l for l in text.splitlines() if l.startswith("| S2 |"))
        self.assertIn("Claude desktop", s2)
        self.assertEqual(s2.count("IMPROVE_DATA_DIR"), 3)  # Orca's export and echo, and desktop's --env
        s2b = next(l for l in text.splitlines() if l.startswith("| S2b |"))
        self.assertIn("one at a time, never together", s2b)
        self.assertIn("symbolic link", s2b)

    def test_every_script_the_checklist_runs_directly_is_executable_in_git(self):
        """A script tracked without the executable bit must be run through bash, or the row fails on a fresh clone."""
        import re
        repo = SCRIPT.parent.parent
        text = (repo / "evals" / "manual-checklist.md").read_text(encoding="utf-8")
        modes = {}
        for line in subprocess.run(["git", "ls-files", "-s", "evals"], cwd=repo, capture_output=True,
                                   text=True, check=True).stdout.splitlines():
            meta, path = line.split("\t", 1)
            modes[path] = meta.split()[0]
        direct = set(re.findall(r"(?<!bash )<repo>/(evals/[\w.-]+\.sh)", text))
        self.assertTrue(direct or "<repo>/evals/" in text)
        for path in direct:
            self.assertEqual(modes.get(path), "100755", f"{path} is run directly but is not executable in git")



class Independent(unittest.TestCase):
    """The backup-independence check, called on its own: it must fail closed whenever it cannot see every file."""

    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="improve-indep-"))

    def tearDown(self):
        subprocess.run(["chmod", "-R", "u+rwx", str(self.root)])
        subprocess.run(["rm", "-rf", str(self.root)])

    def independent(self, a, b):
        functions = subprocess.run(["sed", "-n", "/^real_dir()/p;/^dev_inodes()/,/^}/p;/^independent()/,/^}/p",
                                    str(SCRIPT)], capture_output=True, text=True, check=True).stdout
        return subprocess.run(["bash", "-c", "set -euo pipefail\n" + functions + '\nindependent "$1" "$2"', "x",
                               str(a), str(b)], capture_output=True, text=True).returncode

    def test_a_hard_linked_copy_is_refused_when_the_original_cannot_be_read_in_full(self):
        if os.geteuid() == 0:
            self.skipTest("root reads a folder whatever its mode")
        a, b = self.root / "a", self.root / "b"
        (a / "locked").mkdir(parents=True)
        b.mkdir()
        (a / "locked" / "f").write_text("x")
        os.link(a / "locked" / "f", b / "f")  # the shared file sits where the scan of the original cannot look
        os.chmod(a / "locked", 0)
        self.assertNotEqual(self.independent(a, b), 0)

    def test_a_deep_tree_is_scanned_in_full(self):
        a, b = self.root / "a", self.root / "b"
        a.mkdir()
        b.mkdir()
        fd = os.open(str(a), os.O_RDONLY)
        for _ in range(45):  # 45 levels of 100 bytes: past PATH_MAX on macOS (1024) and on Linux (4096)
            os.mkdir("d" * 100, dir_fd=fd)
            inner = os.open("d" * 100, os.O_RDONLY, dir_fd=fd)
            os.close(fd)
            fd = inner
        os.close(fd)
        self.assertEqual(self.independent(a, b), 0)

if __name__ == "__main__":
    unittest.main()
