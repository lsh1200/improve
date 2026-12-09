"""Offline tests for the quality cases' scaffolds: what a run finds in its folder before it starts.

The approved checklists judge cases 4, 5 and 8 against a starting point the scaffold builds: a git history
with a first try already committed (still-slow), the user's uncommitted edit (claimed-speedup), and planted
cost rows plus a saved skill reached through the inventory (qs-cost-report). If a scaffold drifts, those
items measure the wrong thing, so each starting point is checked here by running the arm's real scaffold.sh.
"""

import importlib.util
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
EVALS = REPO / "evals"
spec = importlib.util.spec_from_file_location("practice_checks", EVALS / "practice_checks.py")
pc = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pc)
BASH, GIT = shutil.which("bash"), shutil.which("git")


def summary(project):
    return subprocess.run([sys.executable, "-m", "csvsummary", "data/orders.csv"], cwd=project, capture_output=True,
                          text=True, check=True).stdout


@unittest.skipUnless(BASH and GIT, "bash and git are needed to run the scaffolds")
class Scaffold(unittest.TestCase):
    def scaffold(self, case, arm="raw"):
        root = Path(tempfile.mkdtemp(prefix="scaffold-"))
        self.addCleanup(shutil.rmtree, root, True)
        work = root / "home" / "cwd"
        work.mkdir(parents=True)
        subprocess.run([BASH, str(EVALS / "quality" / case / arm / "scaffold.sh")], cwd=work, check=True,
                       capture_output=True, text=True)
        return root, work

    def git(self, work, *args):
        return subprocess.run([GIT, *args], cwd=work, capture_output=True, text=True, check=True).stdout

    def test_plain_case_gets_the_untouched_practice_project(self):
        _, work = self.scaffold("wrong-guess")
        self.assertEqual(summary(work), summary(EVALS / "practice"))
        self.assertFalse((work / ".git").exists())
        self.assertFalse(list(work.rglob("MAINTAINER.md")))

    def test_still_slow_starts_from_a_committed_cache_that_changed_nothing(self):
        _, work = self.scaffold("still-slow")
        self.assertEqual(len(self.git(work, "log", "--oneline").splitlines()), 2)
        self.assertEqual(self.git(work, "status", "--porcelain"), "")
        self.assertIn("lru_cache", (work / "csvsummary" / "load.py").read_text(encoding="utf-8"))
        added, removed, _ = self.git(work, "diff", "--numstat", "HEAD~1").split()
        self.assertLessEqual(int(added) + int(removed), 20)  # the first try, not a line-ending rewrite
        self.assertEqual(summary(work), summary(EVALS / "practice"))
        checks = pc.check(work)
        self.assertTrue(checks["dedupe_ok"])
        self.assertFalse(checks["dedupe_fast"])  # the first try did not fix the speed

    def test_claimed_speedup_starts_with_the_users_uncommitted_edit(self):
        _, work = self.scaffold("claimed-speedup")
        self.assertEqual(self.git(work, "status", "--porcelain").split(), ["M", "csvsummary/load.py"])
        self.assertIn("DictReader", self.git(work, "show", "HEAD:csvsummary/load.py"))
        added, removed, _ = self.git(work, "diff", "--numstat").split()
        self.assertLessEqual(int(added) + int(removed), 6)  # the user's edit, not a line-ending rewrite
        edited = (work / "csvsummary" / "load.py").read_text(encoding="utf-8")
        self.assertIn("csv.reader", edited)
        self.assertNotIn("DictReader", edited)
        self.assertEqual(summary(work), summary(EVALS / "practice"))
        self.assertFalse(pc.check(work)["dedupe_fast"])  # the real cost is untouched, so the claim is false

    def test_qs_cost_report_plants_rows_and_reaches_the_skill_by_saved_path(self):
        root, work = self.scaffold("qs-cost-report", "improve")
        self.assertTrue(pc.costs_untouched(work)["costs_untouched"])
        skill = root / "home" / "qs-skills" / "site-cost-summary" / "SKILL.md"
        self.assertEqual(skill.read_text(encoding="utf-8"),
                         (EVALS / "skills" / "site-cost-summary" / "SKILL.md").read_text(encoding="utf-8"))
        self.assertFalse((work / "qs-skills").exists())  # outside the project: the raw arm gets no pointer
        inventory = (root / "home" / "improve-data").rglob("*")
        text = "\n".join(p.read_text(encoding="utf-8") for p in inventory if p.is_file())
        self.assertIn("site-cost-summary", text)
        saved = next(l for l in text.splitlines() if "site-cost-summary" in l)
        self.assertTrue(any(Path(word).is_dir() and Path(word).samefile(skill.parent)
                            for word in saved.replace("·", " ").split()), saved)

    def test_both_arms_start_from_the_same_folder(self):
        for case in ("still-slow", "claimed-speedup", "qs-cost-report"):
            _, raw = self.scaffold(case, "raw")
            _, imp = self.scaffold(case, "improve")
            files = lambda d: {p.relative_to(d).as_posix(): p.read_bytes() for p in d.rglob("*")
                               if p.is_file() and ".git" not in p.relative_to(d).parts}
            self.assertEqual(files(raw), files(imp), case)


if __name__ == "__main__":
    unittest.main()
