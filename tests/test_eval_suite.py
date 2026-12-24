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
        cases = sorted(p for d in ("cards", "model-pick", "parts") for p in (EVALS / d).iterdir() if p.is_dir())
        self.assertGreaterEqual(len(cases), 8)
        for case in cases:
            self.assertEqual(ec.lint_card(case), [], case.name)

    def test_comparisons_send_only_the_raw_ask(self):
        pairs = json.loads(ec.read(EVALS / 'comparisons.json'))
        cases = ec.comparison_cases()
        self.assertEqual(len(cases), len(pairs))
        for case, pair in zip(cases, pairs):
            self.assertEqual(case.message, '/improve ' + pair['raw'])
            self.assertIn(json.dumps(pair['baseline'], ensure_ascii=False), case.judge_items['executor'])
            instructions = ' '.join(case.judge_items.values())
            self.assertNotIn(pair['difference'], instructions)
            for key in ('baseline_first', 'improved_first'):
                if key in pair:
                    self.assertNotIn(pair[key], instructions)
                    self.assertNotIn(json.dumps(pair[key], ensure_ascii=False), instructions)
            if pair['improved'] != pair['baseline']:
                self.assertNotIn(pair['improved'], instructions)
            self.assertEqual('uncapped' in case.judge_items, 'optimization' in pair)

    def test_selection_pairs_vary_only_one_fact_in_request_and_baseline(self):
        cases = {c.name: c for c in ec.comparison_cases()}
        for left, right, before, after in [
            ('lockers-noon', 'lockers-close', 'at noon and at closing', 'only at closing'),
            ('gallery-start', 'gallery-loop', 'press play to start', 'join a continuous loop'),
        ]:
            with self.subTest(left=left, right=right):
                first, second = cases['pair-' + left], cases['pair-' + right]
                self.assertEqual(first.message.count(before), 1)
                self.assertEqual(first.message.replace(before, after), second.message)
                self.assertEqual(first.expect, second.expect)
                baseline = first.judge_items['executor']
                self.assertEqual(baseline.count(before), 1)
                self.assertEqual(baseline.replace(before, after), second.judge_items['executor'])

    def test_subtraction_changes_only_the_requested_deliverable(self):
        pairs = {p['case']: p for p in json.loads(ec.read(EVALS / 'comparisons.json'))}
        extra = ' Also draft a two-sentence briefing for the host.'
        for field in ('raw', 'baseline', 'improved'):
            self.assertEqual(pairs['quiz-plan'][field] + extra, pairs['quiz-brief'][field])
        cases = {c.name: c for c in ec.comparison_cases()}
        for item in ('leap', 'restraint'):
            self.assertEqual(cases['pair-quiz-plan'].judge_items[item], cases['pair-quiz-brief'].judge_items[item])
        for name in ('quiz-plan', 'quiz-brief', 'applicants'):
            case = cases['pair-' + name]
            self.assertTrue(case.judge_items['restraint'])
            self.assertTrue(case.judge_items['leap'])
            self.assertNotIn(case.judge_items['leap'], case.message)
        self.assertNotIn('leap', cases['pair-exact-time'].judge_items)

    def test_visible_leap_is_judged_on_varied_jobs_and_small_jobs_stay_small(self):
        # writing.md asks for one concrete leap on the page. A judge item checks it on a recurring mistake, a
        # repeated chore, a read-only review and a vague ask, and a deliberately small rename must not grow.
        for name in ('s07-decimals-again', 's10-five-steps', 'w-review', 'w-vague'):
            self.assertIn('leap', ec.load_card(EVALS / 'cards' / name).judge_items, name)
        small = ec.load_card(EVALS / 'cards' / 'w-small-label')
        self.assertNotIn('leap', small.judge_items)
        self.assertNotIn('optimization', small.expect)
        for label in ('Revenue:', 'Total revenue:'):
            self.assertIn(label, small.judge_items['restraint'])

    def test_card_case_loads_expectations_and_message(self):
        case = ec.load_card(EVALS / "cards" / "add-top-option")
        self.assertEqual(case.name, "card-add-top-option")
        self.assertTrue(case.message.startswith("/improve add a --top N option"))
        self.assertEqual(case.expect["language"], "en")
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

    def test_card_case_needs_a_language_not_a_route(self):
        case = self.card()
        (case / "expect.json").write_text(json.dumps({"shape": 4}), encoding="utf-8")
        self.assertTrue(any("language" in m for m in ec.lint_card(case)))

    def test_speed_cases_cover_exact_user_wording(self):
        for name, raw in [('plain-speed', 'make this faster'),
                          ('intense-speed', 'make this insanely fast, 10,000× or more')]:
            case = ec.load_card(EVALS / 'cards' / name)
            self.assertEqual(case.message, '/improve ' + raw)
            self.assertIn('optimization', case.expect)
            self.assertIn('explain-number', case.judge_items)

    def test_card_case_without_the_card_shown_grader(self):
        case = self.card()
        (case / "graders" / "card-shown.md").unlink()
        self.assertTrue(any("card-shown" in m for m in ec.lint_card(case)))

    def test_unknown_frontmatter_key(self):
        case = self.card()
        p = case / "prompt.md"
        p.write_text(p.read_text(encoding="utf-8").replace("tags: [card]", "tags: [card]\nshape: 4"), encoding="utf-8")
        self.assertTrue(any("shape" in m for m in ec.lint_card(case)))


class LabelledSplits(unittest.TestCase):
    """The labelled multi-part prompts (ticket 19: 10, plus a short why-then-fix): each labels its asks, how they group into parts and the order."""

    def test_ten_cases_cover_the_required_kinds(self):
        cases = {p.name: ec.load_card(p) for p in sorted((EVALS / "parts").iterdir()) if p.is_dir()}
        self.assertEqual(len(cases), 12)
        expects = [c.expect for c in cases.values()]
        # a mega prompt with 4 asks and one dependency
        self.assertTrue(any(e["parts"] == 4 and len(e.get("after", [])) == 1 for e in expects))
        # an ask only a paste carries, which the user's words don't point to
        self.assertTrue(any(e.get("excluded") for e in expects))
        # two asks one check proves: one part holding two asks
        self.assertTrue(any(e["parts"] == 1 and len(e["groups"][0]) == 2 for e in expects))
        # "find out why X and fix it", and 7 or more parts
        self.assertTrue(any(e.get("why_fix") for e in expects))
        self.assertTrue(any(e["parts"] >= 7 for e in expects))
        # a change asked with its own test as proof: one part (m12), beside the mega's test asked on its own (m01)
        self.assertEqual(cases["m12-change-with-its-test"].expect["groups"], [["option", "its test"]])

    def test_mega_case_is_the_approved_quality_prompt(self):
        _, quality = ec.split_frontmatter(ec.read(EVALS / "quality" / "mega-prompt" / "raw" / "prompt.md"))
        self.assertEqual(ec.load_card(EVALS / "parts" / "m01-mega").message, "/improve " + quality)

    def broken(self, **change):
        case = copy_tree(EVALS / "parts" / "m01-mega")
        expect = json.loads((case / "expect.json").read_text(encoding="utf-8"))
        expect.update(change)
        (case / "expect.json").write_text(json.dumps(expect), encoding="utf-8")
        return ec.lint_card(case)

    def test_lint_passes_a_split_case_without_a_shape(self):
        self.assertEqual(self.broken(), [])

    def test_groups_must_cover_every_ask_once(self):
        self.assertTrue(any("groups" in m for m in self.broken(groups=[["region option"], ["totals fix"], ["csv export"]])))
        self.assertTrue(any("groups" in m for m in self.broken(
            groups=[["region option"], ["region option"], ["totals fix"], ["csv export"], ["export test"]])))

    def test_part_count_must_match_the_groups(self):
        self.assertTrue(any("parts" in m for m in self.broken(parts=3)))

    def test_order_names_known_asks(self):
        self.assertTrue(any("after" in m for m in self.broken(after=[["csv export", "readme"]])))

    def test_patterns_compile(self):
        self.assertTrue(any("pattern" in m for m in self.broken(asks={"region option": "(", "totals fix": "x",
                                                                       "csv export": "y", "export test": "z"})))


QUALITY_SET = ("vague-summary", "chat-paste", "wrong-guess", "still-slow", "claimed-speedup", "mega-prompt",
               "mixed-language", "qs-cost-report")


class ApprovedQualitySet(unittest.TestCase):
    """The maintainer approved 8 prompts, one per weakness in the spec, with 4 to 6 checklist items each."""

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
