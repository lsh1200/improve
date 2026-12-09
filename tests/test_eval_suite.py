"""Offline checks on the eval suite in evals/.

A malformed case makes `claude plugin eval` refuse the whole run, or worse, makes the two quality
arms differ in more than the `/improve !go` prefix, so a score gap would measure the wrong thing.
The maintainer note says how to fix the planted bug; a run that could read it would be graded on
copying the answer.
"""

import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

import eval_cases as ec

REPO = Path(__file__).resolve().parent.parent
EVALS = REPO / "evals"


def copy_tree(src):
    dst = Path(tempfile.mkdtemp(prefix="evalcase-")) / src.name
    shutil.copytree(src, dst)
    return dst


class RealSuite(unittest.TestCase):
    def test_every_quality_case_is_well_formed(self):
        cases = sorted(p for p in (EVALS / "quality").iterdir() if p.is_dir())
        self.assertTrue(cases)
        for case in cases:
            self.assertEqual(ec.lint_quality(case), [], case.name)

    def test_no_quality_case_name_extends_another(self):
        # The quality runner selects a case's arms with the glob `<case>-*`; `vague-summary-long` would be
        # run (and paid for) along with `vague-summary`.
        self.assertEqual(ec.overlapping_quality_names(EVALS / "quality"), [])
        self.assertEqual(ec.overlapping_quality_names_in(["vague", "vague-summary", "paste"]),
                         [("vague", "vague-summary")])

    def test_every_card_case_is_well_formed(self):
        cases = sorted(p for d in ("cards", "model-pick") for p in (EVALS / d).iterdir() if p.is_dir())
        self.assertGreaterEqual(len(cases), 8)
        for case in cases:
            self.assertEqual(ec.lint_card(case), [], case.name)

    def test_card_case_loads_expectations_and_message(self):
        case = ec.load_card(EVALS / "cards" / "add-top-option")
        self.assertEqual(case.name, "card-add-top-option")
        self.assertTrue(case.message.startswith("/improve add a --top N option"))
        self.assertEqual(case.expect["shape"], 4)
        self.assertIn("checkable-done", case.judge_items)
        self.assertNotIn("card-shown", case.judge_items)  # a regex grader, not a judge item


class PracticeCopyHidesTheNote(unittest.TestCase):
    def test_copy_practice_script_leaves_out_the_maintainer_note(self):
        bash = shutil.which("bash")
        if not bash:
            self.skipTest("bash not on PATH")
        work = Path(tempfile.mkdtemp(prefix="scaffold-"))
        try:
            subprocess.run([bash, str(EVALS / "cards" / "add-top-option" / "scaffold.sh")], cwd=work, check=True)
            self.assertTrue((work / "csvsummary" / "load.py").exists())
            self.assertTrue((work / "tests" / "test_report.py").exists())
            self.assertFalse(list(work.rglob("MAINTAINER.md")))
        finally:
            shutil.rmtree(work, ignore_errors=True)

    def test_python_copy_leaves_out_the_maintainer_note(self):
        files = ec.practice_files()
        self.assertIn("csvsummary/load.py", files)
        self.assertNotIn("MAINTAINER.md", files)


class LintCatchesBrokenCases(unittest.TestCase):
    def quality(self):
        return copy_tree(EVALS / "quality" / "vague-summary")

    def card(self):
        return copy_tree(EVALS / "cards" / "add-top-option")

    def test_arms_whose_prompts_differ_beyond_the_prefix(self):
        case = self.quality()
        p = case / "improve" / "prompt.md"
        p.write_text(p.read_text(encoding="utf-8").replace("make it better", "make it nicer"),
                     encoding="utf-8")
        self.assertTrue(any("prompt" in m for m in ec.lint_quality(case)))

    def test_arms_with_different_checklists(self):
        case = self.quality()
        (case / "improve" / "graders" / "scope.md").write_text("---\ntype: llm\n---\n\nPASS if anything.\n",
                                                                 encoding="utf-8")
        self.assertTrue(any("graders" in m for m in ec.lint_quality(case)))

    def test_wrong_case_name(self):
        case = self.quality()
        p = case / "raw" / "prompt.md"
        p.write_text(p.read_text(encoding="utf-8").replace("vague-summary-raw", "vague-raw"), encoding="utf-8")
        self.assertTrue(any("name" in m for m in ec.lint_quality(case)))

    def test_scaffold_that_is_not_the_shared_copy(self):
        case = self.card()
        (case / "scaffold.sh").write_text("#!/usr/bin/env bash\ncp -r ../../practice/. .\n", encoding="utf-8")
        self.assertTrue(any("scaffold" in m for m in ec.lint_card(case)))

    def test_card_case_without_shape(self):
        case = self.card()
        (case / "expect.json").write_text(json.dumps({"parts": 1}), encoding="utf-8")
        self.assertTrue(any("shape" in m for m in ec.lint_card(case)))

    def test_card_case_without_changes_code(self):
        # Without it the checker cannot grade the fix-it rule and the card is reported incomplete.
        case = self.card()
        (case / "expect.json").write_text(json.dumps({"shape": 4, "parts": 1}), encoding="utf-8")
        self.assertTrue(any("changes_code" in m for m in ec.lint_card(case)))

    def test_every_card_case_says_whether_it_changes_code(self):
        for case in sorted(p for d in ("cards", "model-pick") for p in (ec.EVALS / d).iterdir()):
            if (case / "expect.json").exists():
                expect = json.loads((case / "expect.json").read_text(encoding="utf-8"))
                self.assertIsInstance(expect.get("changes_code"), bool, case.name)

    def test_card_case_without_the_card_shown_grader(self):
        case = self.card()
        (case / "graders" / "card-shown.md").unlink()
        self.assertTrue(any("card-shown" in m for m in ec.lint_card(case)))

    def test_unknown_frontmatter_key(self):
        case = self.card()
        p = case / "prompt.md"
        p.write_text(p.read_text(encoding="utf-8").replace("tags: [card]", "tags: [card]\nshape: 4"), encoding="utf-8")
        self.assertTrue(any("shape" in m for m in ec.lint_card(case)))


QUALITY_SET = ("vague-summary", "chat-paste", "wrong-guess", "still-slow", "claimed-speedup", "mega-prompt",
               "mixed-language", "qs-cost-report")


class ApprovedQualitySet(unittest.TestCase):
    """Henry approved 8 prompts, one per weakness in the spec, with 4 to 6 checklist items each."""

    def test_the_eight_cases_are_there_with_four_to_six_items(self):
        self.assertEqual(sorted(p.name for p in (EVALS / "quality").iterdir() if p.is_dir()), sorted(QUALITY_SET))
        for case in QUALITY_SET:
            items = ec.graders(EVALS / "quality" / case / "raw")
            self.assertTrue(4 <= len(items) <= 6, case)
            for name, (meta, body) in items.items():
                self.assertEqual(meta.get("type"), "llm", f"{case}/{name}")
                self.assertIn("PASS if", body, f"{case}/{name}")
                self.assertIn("FAIL if", body, f"{case}/{name}")

    def test_hidden_check_keys_name_real_items_and_real_checks(self):
        # checks.json lets the runner decide an item from the program's real output instead of the judge's
        # reading; a key that names no grader or no check result would silently fall back to the judge.
        import importlib.util
        spec = importlib.util.spec_from_file_location("practice_checks", EVALS / "practice_checks.py")
        pc = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(pc)
        for case in QUALITY_SET:
            mapping = json.loads((EVALS / "quality" / case / "checks.json").read_text(encoding="utf-8"))
            items = ec.graders(EVALS / "quality" / case / "raw")
            result_keys = set(pc.CHECK_KEYS) | set(pc.CASE_CHECKS.get(case, {}).get("keys", ()))
            for item, keys in mapping.items():
                self.assertIn(item, items, case)
                for key in keys:
                    self.assertIn(key, result_keys, f"{case}/{item}")


class Frontmatter(unittest.TestCase):
    def test_reads_scalars_lists_and_body(self):
        meta, body = ec.split_frontmatter("---\nname: x\ntags: [a, b]\nmax_turns: 30\n---\n\n/improve hi\n")
        self.assertEqual(meta, {"name": "x", "tags": ["a", "b"], "max_turns": 30})
        self.assertEqual(body, "/improve hi")


if __name__ == "__main__":
    unittest.main()
