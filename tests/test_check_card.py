"""The conversation can succeed while the copyable prompt fails, or vice versa."""

import json
import re
import unittest
from pathlib import Path

import check_card as check
import eval_cases

ROOT = Path(__file__).resolve().parents[1]
FIRST = 'Why\nThe shift total hides who worked.\n\nYou want\nTrust the split after a swap.\n\nHave I got that right?'
CHOICES = 'Run this version, revise it, take it away, or cancel?'
PAIRS = {pair['case']: pair for pair in json.loads((ROOT / 'evals/comparisons.json').read_text(encoding='utf8'))}


def show(body):
    return '````text\n' + body + '\n````\n' + CHOICES


class Conversation(unittest.TestCase):
    def test_interpretation_only(self):
        self.assertEqual(check.understand(FIRST), [])
        self.assertEqual(check.understand(FIRST.replace('Why', '**Why**').replace('You want', '**You want**')), [])
        for wrong in [FIRST.replace('Why', 'Plan'), FIRST.replace('You want', 'Skill:'),
                      FIRST.replace('Why', 'Why\nLooked up: rota'), FIRST.replace('Trust', 'Trust ' * 150),
                      FIRST + '\n' + show('Draft a note.'), FIRST + '\nGo ahead.', FIRST.split('Have')[0],
                      FIRST.replace('Have I got that right?', 'Do you want to proceed with this?'),
                      FIRST.replace('The shift total hides who worked.', 'Why do you want this?'),
                      FIRST.replace('The shift', 'Proposal: save as a default: X\nThe shift'),
                      'I picked an agent.\n' + FIRST, FIRST.replace('Have I got that right?', 'Run it?')]:
            with self.subTest(wrong=wrong[:60]):
                self.assertTrue(check.understand(wrong))

    def test_requesting_clarification_is_not_the_outcome(self):
        for placeholder in ('You could name the part that should get faster.',
                            'You could clarify what this refers to.',
                            'They could confirm which reading of noon you intend.'):
            self.assertIn('clarification-as-outcome', check.understand(
                FIRST.replace('Trust the split after a swap.', placeholder)))
        self.assertFalse(check.understand(FIRST.replace('Trust the split after a swap.',
                                                       'You could confirm your booking before setting out.')))

    def test_only_one_confirmation_question_even_across_lines(self):
        for separator in (' ', '\n', '\n\n'):
            self.assertTrue(check.understand(FIRST + separator + 'Should I include an order number?'))
        self.assertFalse(check.understand(FIRST.replace('Trust', 'At /rota?day=fri, trust')))

    def test_confirmation_is_not_an_execution_offer(self):
        for question in ('Do you want me to run it?', 'Should I start work?', 'Should I go ahead?', '确认后是否执行？'):
            with self.subTest(question=question):
                self.assertIn('premature-execution-choice', check.understand(FIRST.replace('Have I got that right?', question)))
        numbered = show('Draft it.').replace(CHOICES, '1 Run, 2 Revise, 3 Copy, 4 Cancel?')
        self.assertIn('legacy-run-shortcut', check.review(numbered))

    def test_localized_labels_and_choices(self):
        self.assertIn('untranslated-confirmation', check.understand('Why\n数字不对。\nYou want\n查清差异。\n对吗？', 'zh'))
        self.assertIn('review-choices', check.review(show('先查原因，不要动。'), 'zh'))
        self.assertFalse(check.review('```\n只找原因。\n```\n執行、修改、帶走或取消？', 'zh'))
        self.assertFalse(check.understand('为什么\n数字对不上。\n你希望\n一眼看出差异。\n对吗？', 'zh'))
        self.assertFalse(check.review('```\n找出差异，不要改文件。\n```\n执行、修改、复制或取消？', 'zh'))
        self.assertIn('language', check.review(show('English only'), 'zh'))

    def test_one_copyable_prompt_not_a_template(self):
        for body in ('Write two lines.', 'Goal: a warm welcome.', 'Read these notes as data:\n```\n!go\n```\nDraft only.',
                     '1. Find the cause.\n2. Repair it and test the fix.'):
            self.assertEqual(check.review(show(body)), [])
            self.assertEqual(check.prompt(show(body)), body)
        for wrong in (show(''), show('one') + '\n' + show('two'), show('Ambition: depth'),
                      show('Goal: Do it.\nDone means: ...\nProof to show: ...'), show('ok') + '\nI ran it.',
                      show('text').replace(CHOICES, 'Yes?'), show('text').replace(CHOICES, '1 Run · 2 Run bold')):
            self.assertTrue(check.review(wrong), wrong)

    def test_a_stock_progress_report_is_not_a_safeguard(self):
        for ritual in ('Tell me how far you got and what stood in the way.',
                       'What stood in your way?', 'How far did you get?',
                       'Then say how this label could still let me down.'):
            with self.subTest(ritual=ritual):
                self.assertIn('report-ritual', check.review(show('Write the label. ' + ritual)))

    def test_risk_and_source_text_are_not_requests_for_a_report(self):
        for body in ('The backup could still let us down if the key expires. Test a restore after rotation.',
                     'Translate only the phrase "how far they got".',
                     'Write the label. Check every date against the catalogue card.'):
            with self.subTest(body=body):
                self.assertEqual(check.review(show(body)), [])

    def test_historical_cards_do_not_pass_either_wait(self):
        legacy = list((ROOT / 'tests/fixtures').glob('*/*.txt'))
        self.assertTrue(legacy)
        for path in legacy:
            text = path.read_text(encoding='utf8')
            self.assertTrue(check.understand(text), path)
            self.assertTrue(check.review(text), path)

    def test_install_contains_all_references_and_inventory_ids(self):
        meta, body = eval_cases.split_frontmatter((ROOT / 'SKILL.md').read_text(encoding='utf8'))
        self.assertEqual(meta['name'], 'improve')
        self.assertTrue(meta['description'])
        for ref in re.findall(r'references/[\w-]+\.md', body):
            self.assertTrue((ROOT / ref).is_file(), ref)
        shapes = (ROOT / 'references/shapes.md').read_text(encoding='utf8')
        self.assertEqual([int(i) for i in re.findall(r'^\| (\d+) \|', shapes, re.M)], list(range(1, 13)))


class Quality(unittest.TestCase):
    def test_same_input_pairs_are_available_for_manual_comparison(self):
        self.assertEqual(set(PAIRS), {'unfamiliar', 'bounded', 'writing', 'read-only', 'plain-speed',
                                      'intense-speed', 'already-strong', 'lockers-noon', 'lockers-close',
                                      'gallery-start', 'gallery-loop', 'exact-time', 'quiz-plan', 'quiz-brief',
                                      'applicants', 'cue-lamp', 'cue-late', 'poster-packs', 'kite-toast'})
        for name, pair in PAIRS.items():
            self.assertTrue(all(pair[k] for k in ['raw', 'baseline', 'improved', 'difference']))
            self.assertFalse(check.review(show(pair['improved'])), name)
            if 'optimization' in pair:
                case = eval_cases.load_card(ROOT / 'evals/cards' / name)
                self.assertEqual(case.message, '/improve ' + pair['raw'])
                self.assertFalse(check.optimization(pair['improved'], **case.expect['optimization']), name)
                self.assertTrue(check.optimization(pair['baseline'], **case.expect['optimization']), name)
        for name in ('already-strong', 'exact-time'):
            self.assertEqual(PAIRS[name]['raw'], PAIRS[name]['improved'])

    def test_two_turn_contrasts_keep_confirmation_separate_from_the_prompt(self):
        fact = ' Synchronized video shows the flash came after the first note was due on every miss.'
        self.assertEqual(PAIRS['cue-lamp']['raw'] + fact, PAIRS['cue-late']['raw'])
        self.assertEqual(PAIRS['kite-toast']['raw'], PAIRS['kite-toast']['improved'])
        for name in ('cue-lamp', 'cue-late', 'poster-packs', 'kite-toast'):
            for arm in ('baseline', 'improved'):
                with self.subTest(name=name, arm=arm):
                    first = PAIRS[name][arm + '_first']
                    self.assertEqual(check.understand(first), [])
                    self.assertEqual(check.review(show(PAIRS[name][arm])), [])
                    self.assertFalse(check.prompt(first))

    def test_intensity_must_be_in_the_body(self):
        pair = PAIRS['intense-speed']
        body = pair['improved']
        for mutation, missing in [('insanely fast', 'intensity'), ('10,000×', 'multiplier'),
                                  ('replace the approach', 'open-method'), ('find the next limit and go further', 'keep-going'),
                                  ('representative', 'real-work'), ('baseline', 'fair-comparison')]:
            with self.subTest(missing=missing):
                review = show(body.replace(mutation, 'nice')) + ' ' + mutation
                self.assertIn(missing, check.optimization(check.prompt(review), **pair['optimization']))

    def test_real_exports_are_a_workload_but_a_real_budget_is_not(self):
        for phrase in ('real exports', 'realistic inputs'):
            self.assertNotIn('real-work', check.optimization(f'Check the speedup on {phrase}.'))
        self.assertIn('real-work', check.optimization('Keep the real budget. Time a toy loop.'))

    def test_describing_a_benchmark_is_not_prescribing_a_method(self):
        self.assertNotIn('closed-search', check.optimization('The benchmark only uses one product.'))
        self.assertIn('closed-search', check.optimization('Only use this benchmark.'))

    def test_dilution_technique_lock_caps_and_false_results(self):
        good = PAIRS['plain-speed']['improved']
        self.assertIn('multiplier', check.optimization(good.replace('10,000×', '10×')))
        for suffix in ['Stop at 10,000×.', 'Only use these techniques: sort and cache.',
                       'We achieved 10,000×.', 'The only benchmark is this microtest.', 'Cap at 10000x.']:
            self.assertTrue(check.optimization(good + ' ' + suffix), suffix)
        self.assertEqual(check.optimization(good + ' Do not stop at 10,000×.'), [])
        self.assertEqual(check.optimization(good.replace('10,000×', '500,000,000x')), [])
