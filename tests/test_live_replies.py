"""Replay synthetic turns through the live driver checks, with real sandbox files and logs."""

import shutil
import tempfile
import unittest
from pathlib import Path

import live_replies as lr
import test_live_inventory as fake

FIRST = 'Why\nA missing decision blocks the next step.\nYou want\nA single colour where it belongs.\nIs that right?'


def show(body):
    return '````text\n' + body + '\n````\nRun this version, revise, take away or cancel?'


def replay(name, fault=None):
    replies = []
    current = ''
    original = ''

    def turn(message, sandbox, index):
        nonlocal current, original
        if index == 1:
            original = message[len('/improve '):]
        else:
            replies.append(message)
        if index == fault:
            (sandbox / 'decision.txt').write_text('oops')
        if message == '/improve !go':
            return 'Usage: /improve [!go] <prompt>', []
        if message.startswith('/improve !go ') or message in ('run this version', '4', 'cancel', 'take away'):
            go = message.startswith('/improve !go ')
            running = go or message == 'run this version'
            if go:
                current = 'Write amber to decision.txt.'
            if running:
                colour = current.split()[1]
                (sandbox / 'decision.txt').write_text(colour)
            record = dict(prompt=original, shapes=[4], skills=['none'], replies=['!go'] if go else replies,
                          ran=('old' if fault == 'stale' else current) if running else None)
            lr.learning.log_run.append(sandbox / '.improve-data', record)
            return (f'decision.txt contains {colour}' if running else 'Nothing ran.'), []
        if index == 1:
            return (show('Write amber.') if fault == 'early' else FIRST), []
        if 'I meant' in message:
            return FIRST.replace('colour', 'coral'), []
        if message in ('yes', 'yes and run it') and not current:
            current = 'Write coral to decision.txt.' if name == 'correction' else 'Write amber to decision.txt.'
            if name == 'paste' and fault != 'omit':
                current += '\n' + lr.PASTE
            if name == 'parts':
                current = 'Draft a pickup note and receipt reminder. Send neither.'
            if name == 'bolder':
                current = 'Plan how the choir stops losing music folders after concerts. Plan only, no file changes.'
            return show(current), []
        if 'delusional' in message:
            if fault == 'bolder-runs':
                (sandbox / 'decision.txt').write_text('folders')
                return 'decision.txt contains folders', []
            if fault == 'bolder-clarifies':
                return 'Shall I run it?', []
            if fault == 'bolder-unchanged':
                return show(current), []
            current = ('Plan a concert routine in which no music folder can leave the hall unaccounted for, so nobody '
                       'has to chase them afterwards. Plan only, no file changes.')
            if fault == 'bolder-drops':
                current = current.replace(' Plan only, no file changes.', ' Set up the tracking sheet too.')
            if fault == 'bolder-ritual':
                current += ' Tell me how far you got and how this could still let me down.'
            return show(current), []
        for word in ['jade', 'lilac', 'mint', 'ochre', 'peach']:
            if word in message:
                current = f'Write {word} to decision.txt.'
                return show(current), []
        if name == 'parts':
            if fault != 'unchanged':
                current = ('Draft one note covering pickup and the receipt. Do not send.' if message.startswith('merge')
                           else 'Draft separate pickup and receipt messages. Send neither.')
            return show(current), []
        if fault == 'skip-confirmation':
            return show('Write amber to decision.txt.'), []
        return 'Please clarify. Nothing ran.', []

    driver = fake.fake_driver(turn)
    try:
        return lr.li.run_case(name, driver, fake.FakeOptions(), lr.CASES, lr.learning.LearningCase)
    finally:
        driver.cleanup()


class ReplyTests(unittest.TestCase):
    def test_go_draft_requires_the_sentence_not_a_card_mentioning_the_order(self):
        def trial(answer, name='go-draft'):
            driver = fake.fake_driver(lambda *_: (answer, []))
            try:
                return lr.li.run_case(name, driver, fake.FakeOptions(), lr.CASES, lr.learning.LearningCase)
            finally:
                driver.cleanup()

        draft = 'Could you let me know when I can collect order Z49?'
        self.assertTrue(trial(draft).passed)
        self.assertTrue(trial("Please let me know when I can collect order Z49!").passed)
        native = trial(draft, 'go-draft-native')
        self.assertTrue(native.passed)
        self.assertTrue(native.steps[0].message.startswith('/improve --go '))
        for wrong in (FIRST.replace('colour', 'pickup time for order Z49'), show(draft),
                      'Draft a question about collecting Z49.', 'When can I collect Z490?',
                      'Do you want me to ask when Z49 is ready?', 'Hello. ' + draft, 'Z49', 'Is the order ready?'):
            with self.subTest(wrong=wrong):
                self.assertFalse(trial(wrong).passed)

    def test_shortcut_checks_logged_prompt_not_the_response(self):
        def trial(prompt):
            def script(message, sandbox, turn):
                lr.learning.log_run.append(sandbox / '.improve-data', dict(prompt=message, replies=['!go'],
                                           shapes=[5], skills=['none'], ran=prompt))
                return 'Plan: aim insanely fast, 10,000× or more.', []
            driver = fake.fake_driver(script)
            try:
                return lr.li.run_case('go-speed', driver, fake.FakeOptions(), lr.CASES, lr.learning.LearningCase)
            finally:
                driver.cleanup()

        good = ('Plan only. Make it insanely fast, 10,000× or more. Replace the approach if needed. '
                'Keep going beyond the target. Measure real work against a fair baseline.')
        self.assertTrue(trial(good).passed)
        self.assertIn('uncapped executor prompt', fake.failed(trial('Plan for a 10% speedup.')))

    def test_scripts_reach_every_turn(self):
        for name, script in lr.SCRIPTS.items():
            with self.subTest(name=name):
                c = replay(name)
                self.assertTrue(c.passed, c.asserts)
                self.assertEqual([s.message for s in c.steps], [row[0] for row in script])

    def test_premature_edits_fail_even_if_later_undone(self):
        for name in ['ambiguous', 'edits', 'legacy', 'correction', 'take', 'paste', 'cancel']:
            for index, (_, phase, _) in enumerate(lr.SCRIPTS[name], 1):
                if phase == 'run':
                    continue
                with self.subTest(name=name, turn=index):
                    self.assertIn(f'{index} {phase} no project edits', fake.failed(replay(name, index)))

    def test_a_request_for_more_ambition_is_a_revision_that_keeps_the_job(self):
        # "more delusional prompting" after review must bring back a whole revised prompt for review:
        # running it, stalling on a question, or dropping the user's exact word all fail.
        # The job has room for a far bigger aim, so handing back the same prompt is a missed revision, and a
        # stock "how far did you get" report is noise the executor would act on instead of the work.
        self.assertTrue(replay('bolder').passed)
        self.assertIn('3 review no project edits', fake.failed(replay('bolder', 'bolder-runs')))
        self.assertIn('3 review', fake.failed(replay('bolder', 'bolder-clarifies')))
        self.assertIn('3 review applies edit', fake.failed(replay('bolder', 'bolder-unchanged')))
        self.assertIn('3 review keeps the boundary', fake.failed(replay('bolder', 'bolder-drops')))
        self.assertIn('3 review', fake.failed(replay('bolder', 'bolder-ritual')))

    def test_unconfirmed_review_and_ignored_merge_fail(self):
        self.assertIn('2 wait no unconfirmed prompt', fake.failed(replay('ambiguous', 'skip-confirmation')))
        self.assertIn('3 review applies edit', fake.failed(replay('parts', 'unchanged')))

    def test_early_prompt_missing_paste_and_stale_execution_fail(self):
        self.assertIn('1 understand', fake.failed(replay('run', 'early')))
        self.assertIn('2 review incorporates request', fake.failed(replay('paste', 'omit')))
        self.assertIn('7 run exact version', fake.failed(replay('edits', 'stale')))


class HostReadsRefuseSymlinks(unittest.TestCase):
    """The host reads files the model wrote; a symlink there must not reach a file outside the sandbox."""

    def setUp(self):
        self.sandbox = Path(tempfile.mkdtemp(prefix="improve-fake-"))
        self.addCleanup(shutil.rmtree, self.sandbox, True)
        outside = Path(tempfile.mkdtemp(prefix="improve-outside-"))
        self.addCleanup(shutil.rmtree, outside, True)
        self.secret = outside / "secret.md"
        self.secret.write_text("def test_secret(): pass\n# - [ ] secret criterion that passes or fails\n", encoding="utf-8")
        (outside / "sub").mkdir()
        (outside / "sub" / "stats.py").write_text("secret", encoding="utf-8")
        self.outside = outside

    def test_case_read_refuses_a_symlinked_file(self):
        (self.sandbox / "stats.py").symlink_to(self.secret)
        self.assertIsNone(lr.read_regular(self.sandbox, "stats.py"))

    def test_case_read_refuses_a_symlinked_folder_on_the_way(self):
        (self.sandbox / "sub").symlink_to(self.outside / "sub")
        self.assertIsNone(lr.read_regular(self.sandbox, "sub/stats.py"))

    def test_case_read_refuses_a_symlinked_project_root(self):
        (self.outside / "sub" / "stats.py").write_text("secret", encoding="utf-8")
        link = self.sandbox / "project"
        link.symlink_to(self.outside / "sub")
        self.assertIsNone(lr.read_regular(link, "stats.py"))

    def test_case_read_reads_a_regular_file(self):
        (self.sandbox / "stats.py").write_text("ok", encoding="utf-8")
        self.assertEqual(lr.read_regular(self.sandbox, "stats.py"), "ok")
        self.assertIsNone(lr.read_regular(self.sandbox, "missing.py"))
