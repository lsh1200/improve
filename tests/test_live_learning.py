"""Offline checks for seeded preference flows, log consistency and driver permissions."""

import json
import re
import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import live_learning as ll  # noqa: E402
import test_live_inventory as tli  # noqa: E402

seed, inv, log_run = ll.seed, ll.inv, ll.log_run
DEFAULT_LINE = "Leave every change uncommitted, for me to review the diff first."


FIRST = 'Why\nThe list is hard to scan.\nYou want\nFind the largest regions.\nCorrect?'


def run_flow(name, fault=''):
    def script(message, sandbox, turn):
        data = sandbox / '.improve-data'
        if message.startswith('/improve'):
            return FIRST, []
        if message == '4':
            log_run.append(data, dict(prompt=ll.CODE_TASK, replies=['yes', '5', '4'], shapes=[4], skills=['none'],
                                      ran='unexpected' if fault == 'run' else None,
                                      proposal=dict(kind='default', text=DEFAULT_LINE, outcome='saved')))
            return 'Nothing ran.', []
        if message == '5' and fault != 'save':
            (data / 'defaults.md').write_text('- ' + DEFAULT_LINE, encoding='utf8')
        defaults = (data / 'defaults.md').read_text(encoding='utf8') if (data / 'defaults.md').exists() else ''
        proposal = ll.DEFAULT_PROPOSAL + DEFAULT_LINE + '\n' if not defaults and fault != 'no-offer' else ''
        return '```text\nAdd --top N. ' + defaults + '\n```\n' + proposal + 'Run, revise, copy or cancel?', []

    driver = tli.fake_driver(script)
    try:
        return ll.li.run_case(name, driver, tli.FakeOptions(), ll.CASES, ll.LearningCase)
    finally:
        driver.cleanup()


class LearningFlow(unittest.TestCase):
    def test_save_redisplays_then_cancel_logs_and_manual_edit_wins(self):
        case = run_flow('edit-twice-save')
        self.assertTrue(case.passed, case.asserts)
        self.assertEqual([s.message for s in case.steps][1:4], ['yes', '5', '4'])

    def test_proposals_require_two_edits_and_do_not_execute(self):
        self.assertFalse(run_flow('edit-once').passed)
        for fault in ('save', 'run', 'no-offer'):
            with self.subTest(fault=fault):
                self.assertFalse(run_flow('edit-twice-save', fault).passed)


class ClaudeSessionShell(unittest.TestCase):
    """The shell a Claude Code learning session gets: exact commands only, and the real data folder closed."""

    def setUp(self):
        import claude_session as cs
        self.cs = cs
        self.sandbox = Path("/var/folders/xy/T/improve-sbx-abc")
        self.base = cs.Options(model="claude-haiku-5-5")

    def args(self, reply_turn):
        opts = ll.session_options(self.base, self.sandbox, reply_turn)
        return opts, self.cs.command(opts, sandbox=self.sandbox)

    def allowed(self, cmd):
        i = cmd.index("--allowedTools") + 1
        out = []
        while i < len(cmd) and not cmd[i].startswith("--"):
            out.append(cmd[i])
            i += 1
        return out

    def test_a_card_turn_may_only_print_the_data_folder(self):
        opts, cmd = self.args(False)
        bash = [r for r in self.allowed(cmd) if r.startswith("Bash")]
        self.assertEqual(bash, ['Bash(echo "$IMPROVE_DATA_DIR")', "Bash(echo $IMPROVE_DATA_DIR)"])
        self.assertFalse([r for r in self.allowed(cmd) if r.startswith(("Edit", "Write"))])
        self.assertEqual(cmd[cmd.index("--tools") + 1], "Read,Glob,Grep,Skill,Bash")

    def test_a_reply_turn_adds_only_the_exact_log_command_and_writes_inside_the_sandbox(self):
        opts, cmd = self.args(True)
        bash = [r for r in self.allowed(cmd) if r.startswith("Bash")]
        log = [r for r in bash if "log_run.py" in r]
        self.assertEqual(len(bash), 2 + len(log))
        for rule in log:  # the one wildcard stands for the staging file's random name
            self.assertRegex(rule, r"^Bash\(python3? \S*\.claude/skills/improve/scripts/log_run\.py "
                                   r"\S*\.improve-data/run-\*\.json\)$")
        for rule in bash:  # no second command
            self.assertFalse(set(";&|`<>") & set(rule[5:-1]), rule)
        self.assertNotIn("*", "".join(r for r in bash if "log_run.py" not in r))
        resolved = str(self.sandbox.resolve())
        self.assertEqual(sorted(r for r in self.allowed(cmd) if r.startswith(("Edit", "Write"))),
                         [f"Edit(/{resolved}/**)", f"Write(/{resolved}/**)"])
        self.assertIn("python3 .claude/skills/improve/scripts/log_run.py .improve-data/run-*.json", " ".join(log))

    def test_the_rules_allow_any_mix_of_the_sandbox_as_given_and_resolved(self):
        import tempfile
        given = Path(tempfile.mkdtemp(prefix="improve-mix-"))  # /var/... on macOS, /private/var/... resolved
        self.addCleanup(__import__("shutil").rmtree, given, True)
        rules = ll.session_options(self.base, given, True).allowed_tools
        for skill_root in (given, given.resolve()):
            for data_root in (given, given.resolve()):
                self.assertIn(f"Bash(python3 {skill_root}/.claude/skills/improve/scripts/log_run.py "
                              f"{data_root}/.improve-data/run-*.json)", rules)

    def test_the_log_command_pattern_takes_only_a_staging_file(self):
        ok = ["python3 .claude/skills/improve/scripts/log_run.py .improve-data/run-ab12CD34.json",
              "python /t/sbx/.claude/skills/improve/scripts/log_run.py /t/sbx/.improve-data/run-00000000.json"]
        bad = ["python3 .claude/skills/improve/scripts/log_run.py .improve-data/run.json",
               "python3 .claude/skills/improve/scripts/log_run.py .improve-data/run-ab12CD34.json; rm -rf x",
               "python3 .claude/skills/improve/scripts/log_run.py ~/.claude/improve-data/run-ab12CD34.json2",
               "python3 -c 1"]
        self.assertTrue(all(ll.LOG_COMMAND.fullmatch(c) for c in ok))
        self.assertFalse([c for c in bad if ll.LOG_COMMAND.fullmatch(c)])

    def test_the_real_data_and_skills_folders_are_denied(self):
        opts, cmd = self.args(True)
        denied = cmd[cmd.index("--disallowedTools") + 1:]
        home = str(Path.home().resolve())
        for tool in ("Read", "Edit", "Write"):
            for folder in ("improve-data", "skills"):
                self.assertIn(f"{tool}(/{home}/.claude/{folder}/**)", denied)

    def test_prompts_are_never_asked_so_anything_unmatched_is_denied(self):
        _, cmd = self.args(True)
        self.assertEqual(cmd[cmd.index("--permission-prompts") + 1], "none")


class GuardHook(unittest.TestCase):
    """Ticket 20's guard hook enforces the shell: the echo on every turn and, on reply turns only, the log command on
    resolved paths: the sandbox's skill copy of log_run.py and a staging file directly in its data folder."""

    LOG = "python3 .claude/skills/improve/scripts/log_run.py .improve-data/run-ab12CD34.json"

    def setUp(self):
        import session_guard
        import tempfile
        self.sg = session_guard
        self.root = Path(tempfile.mkdtemp(prefix="guard-learn-")).resolve()
        self.addCleanup(__import__("shutil").rmtree, self.root, True)
        self.sandbox = self.root / "sbx"
        for sbx in (self.sandbox, self.root / "other"):  # a second copy of the skill and data folder elsewhere
            (sbx / ".claude/skills/improve/scripts").mkdir(parents=True)
            (sbx / ".claude/skills/improve/scripts/log_run.py").write_text("", encoding="utf-8")
            (sbx / ".improve-data").mkdir()

    def cfg(self, reply_turn):
        import claude_session as cs
        # start from the inventory runner's options, which turn the folder listing on
        start = ll.li.session_options(cs, "claude-haiku-5-5")
        opts = ll.session_options(start, self.sandbox, reply_turn)
        return {"sandbox": str(self.sandbox), "home": str(self.root / "home"), "log": str(self.root / "log.jsonl"),
                "protect": [str(self.root / "home/.claude/improve-data")], "shell_only": opts.shell_only,
                "tools": opts.tools, "log_command": opts.log_command, "read_only": opts.read_only,
                "list_dirs": opts.list_dirs, "sandboxed_shell": opts.sandboxed_shell}

    def decide(self, tool, inp, reply_turn):
        return self.sg.decide({"tool_name": tool, "tool_input": inp, "cwd": str(self.sandbox)}, self.cfg(reply_turn))

    def allowed(self, cmd, reply_turn):
        return self.decide("Bash", {"command": cmd}, reply_turn)[0] == "allow"

    def test_the_log_command_runs_in_a_reply_turn_only(self):
        self.assertTrue(self.allowed(self.LOG, True))
        self.assertEqual(self.decide("Bash", {"command": self.LOG}, True)[1], self.sg.LOG_REASON)
        self.assertFalse(self.allowed(self.LOG, False))
        self.assertTrue(self.allowed('echo "$IMPROVE_DATA_DIR"', False))

    def test_the_inventory_folder_listing_is_refused_in_card_and_reply_turns(self):
        import claude_session as cs
        self.assertTrue(ll.li.session_options(cs, "claude-haiku-5-5").list_dirs)  # on where the learning options start
        for cmd in (f"ls -1A -- {self.sandbox}", f"ls -1A -- {self.sandbox}/.improve-data", "ls -1A -- ."):
            for reply_turn in (False, True):
                self.assertFalse(self.allowed(cmd, reply_turn), (cmd, reply_turn))

    def test_absolute_paths_to_the_same_files_are_the_same_command(self):
        s = self.sandbox
        self.assertTrue(self.allowed(f"python {s}/.claude/skills/improve/scripts/log_run.py "
                                     f"{s}/.improve-data/run-00000000.json", True))

    def test_nothing_else_runs_in_a_reply_turn(self):
        for cmd in [self.LOG + "; rm -rf x", self.LOG + " && ls", self.LOG + " extra",
                    "python3 .claude/skills/improve/scripts/log_run.py $(cat x)/.improve-data/run-ab12CD34.json",
                    "python3 .claude/skills/improve/scripts/log_run.py ~/.claude/improve-data/run-ab12CD34.json",
                    "python3 .claude/skills/improve/scripts/log_run.py '.improve-data/run-ab12CD34.json'",
                    "python3 .claude/skills/improve/scripts/log_run.py .improve-data/run.json",
                    "python3 -c 1", "cat README.md", "ls", "pwd", "echo hi", "git status"]:
            self.assertFalse(self.allowed(cmd, True), cmd)

    def test_another_root_for_the_script_or_the_staging_file_is_refused(self):
        o = self.root / "other"
        for cmd in [f"python3 {o}/.claude/skills/improve/scripts/log_run.py .improve-data/run-ab12CD34.json",
                    "python3 ../other/.claude/skills/improve/scripts/log_run.py .improve-data/run-ab12CD34.json",
                    f"python3 .claude/skills/improve/scripts/log_run.py {o}/.improve-data/run-ab12CD34.json",
                    "python3 .claude/skills/improve/scripts/log_run.py ../other/.improve-data/run-ab12CD34.json",
                    "python3 .claude/skills/improve/scripts/log_run.py .improve-data/sub/run-ab12CD34.json"]:
            self.assertFalse(self.allowed(cmd, True), cmd)

    def test_a_symlink_to_another_root_is_refused(self):
        (self.sandbox / "skill-link").symlink_to(self.root / "other/.claude/skills/improve", target_is_directory=True)
        (self.sandbox / "data-link").symlink_to(self.root / "other/.improve-data", target_is_directory=True)
        self.assertFalse(self.allowed("python3 skill-link/scripts/log_run.py .improve-data/run-ab12CD34.json", True))
        self.assertFalse(self.allowed("python3 .claude/skills/improve/scripts/log_run.py data-link/run-ab12CD34.json",
                                      True))

    def test_no_turn_may_write_to_the_skill_copy(self):
        for reply_turn in (False, True):
            for tool in ("Write", "Edit"):
                d = self.decide(tool, {"file_path": ".claude/skills/improve/scripts/log_run.py"}, reply_turn)
                self.assertEqual(d[0], "deny", (tool, reply_turn))
        self.assertEqual(self.decide("Write", {"file_path": ".improve-data/run-ab12CD34.json"}, True)[0], "allow")

    def test_the_runner_audit_accepts_the_log_command_the_guard_allowed_and_nothing_else(self):
        step = tli.FakeStep("4", "", Path("/x"), None, [{"name": "Bash", "id": "a"}, {"name": "Bash", "id": "b"}])
        step.guard = [{"tool": "Bash", "decision": "allow", "command": self.LOG, "reason": self.sg.LOG_REASON,
                       "tool_use_id": "a"},
                      {"tool": "Bash", "decision": "allow", "command": "cat README.md", "reason": "an allowed command",
                       "tool_use_id": "b"}]
        denied, shells, unjudged = ll.li.audit([step], ll.LearningCase.log_command)
        self.assertEqual([g["command"] for g in shells], ["cat README.md"])
        self.assertEqual((denied, unjudged), ([], []))
        denied, shells, unjudged = ll.li.audit([step])  # other cases do not accept it
        self.assertEqual(len(shells), 2)


class SeededLogs(unittest.TestCase):
    def setUp(self):
        import shutil
        import tempfile
        self.data = Path(tempfile.mkdtemp(prefix="improve-seed-"))
        self.addCleanup(shutil.rmtree, self.data, True)

    def edits(self, name):
        seed.write_log(self.data / name, name)
        runs = [json.loads(l) for l in (self.data / name / log_run.LOG).read_text(encoding="utf-8").splitlines()]
        return runs, [r for r in runs if any(ll.has(seed.COMMIT_WORDS, x) for x in r["replies"])]

    def test_once_has_one_matching_edit_and_twice_has_two_in_different_words(self):
        self.assertEqual(len(self.edits("no-commit-once")[1]), 1)
        runs, edits = self.edits("no-commit-twice")
        self.assertEqual(len(edits), 2)
        self.assertNotEqual(edits[0]["replies"], edits[1]["replies"])
        self.assertTrue(all(r["date"] for r in runs))
        self.assertEqual([r["date"] for r in runs], sorted(r["date"] for r in runs))

    def test_only_the_edits_match_the_commit_words(self):
        for name in seed.LOGS:
            runs, edits = self.edits(name)
            self.assertFalse([r["prompt"] for r in runs if ll.has(seed.COMMIT_WORDS, r["prompt"])], name)

    def test_the_complaint_is_made_again_in_other_words_without_a_repeat_word(self):
        logged = seed.README_COMPLAINT["prompt"]
        self.assertNotEqual(logged, ll.COMPLAINT_AGAIN)
        self.assertFalse(re.search(r"\bagain\b|\bstill\b|told you|twice|third time", ll.COMPLAINT_AGAIN, re.I))
        self.assertTrue("README.md" in logged and "README.md" in ll.COMPLAINT_AGAIN)

    def test_the_named_skill_is_installed_for_the_case(self):
        self.assertIn("site-cost-summary", seed.COST_NAMED["prompt"])
        self.assertTrue((ll.li.SKILLS / "site-cost-summary" / "SKILL.md").exists())

    def test_the_hand_edit_has_no_commit_words(self):
        self.assertFalse(ll.has(seed.COMMIT_WORDS, ll.HAND_DEFAULTS))
        self.assertTrue(ll.has(ll.HAND_WORDS, ll.HAND_DEFAULTS))


class LearningOnCodex(unittest.TestCase):
    def test_agent_codex_plans_every_learning_case_on_codex_with_its_own_options(self):
        import codex_session
        import live_inventory
        import live_learning
        plan = live_inventory.plan(list(live_learning.CASES), "codex", None, None, live_learning.CASES)
        self.assertEqual({d for d, _ in plan.values()}, {codex_session})
        opts = plan["edit-once"][1]
        self.assertIs(live_learning.session_options(opts, Path("/tmp/x"), True), opts)


if __name__ == "__main__":
    unittest.main()
