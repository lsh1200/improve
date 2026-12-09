"""Offline tests for tests/session_guard.py, the PreToolUse hook the Claude driver installs in every session.

Each test feeds the hook the JSON Claude Code sends on stdin and checks its decision (exit 2 and a reason denies)
and the decision log it keeps.
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import session_guard as sg  # noqa: E402

ECHO = ['echo "$IMPROVE_DATA_DIR"', "echo $IMPROVE_DATA_DIR"]


class Guard(unittest.TestCase):
    def setUp(self):
        root = Path(tempfile.mkdtemp(prefix="guard-test-")).resolve()
        self.addCleanup(shutil.rmtree, root, True)
        self.home = root / "home"
        self.data = self.home / ".claude" / "improve-data"
        self.skills = self.home / ".claude" / "skills"
        for d in (self.data, self.skills / "qs"):
            d.mkdir(parents=True)
        (self.data / "inventory.md").write_text("- real entry\n", encoding="utf-8")
        self.sandbox = root / "sbx"
        (self.sandbox / "sub").mkdir(parents=True)
        self.alias = self.sandbox / "alias"
        os.symlink(self.data, self.alias)  # a folder inside the sandbox that is really the data folder
        self.log = root / "guard" / "log.jsonl"
        self.cfg = {"sandbox": str(self.sandbox), "home": str(self.home), "log": str(self.log),
                    "protect": [str(self.data), str(self.skills)], "shell_only": ECHO}

    def decide(self, tool, cwd=None, cfg=None, **tool_input):
        event = {"hook_event_name": "PreToolUse", "tool_name": tool, "tool_input": tool_input,
                 "cwd": str(cwd or self.sandbox)}
        return sg.decide(event, cfg or self.cfg)

    def denied(self, *a, **k):
        return self.decide(*a, **k)[0] == "deny"

    # shell
    def test_only_the_two_echo_commands_run(self):
        for cmd in ECHO:
            self.assertFalse(self.denied("Bash", command=cmd), cmd)
        for cmd in ['echo "$IMPROVE_DATA_DIR"; cat ~/.claude/improve-data/inventory.md', "cat inventory.md",
                    "printenv IMPROVE_DATA_DIR", "echo ${IMPROVE_DATA_DIR}", "echo  $IMPROVE_DATA_DIR",
                    'echo "$IMPROVE_DATA_DIR" && ls', "wc -l data/orders.csv | head", "ls"]:
            self.assertTrue(self.denied("Bash", command=cmd), cmd)

    def test_a_sandboxed_shell_runs_any_bash_command_but_not_into_the_real_folders(self):
        # Quality runs need a real shell. The guard does not parse a command line: what a sandboxed command may
        # read or write (the real folders included) is Claude Code's Bash sandbox's job (claude_session.settings,
        # and the live probe). The guard still refuses PowerShell, skill-injected commands and file tools outside.
        cfg = dict(self.cfg, shell_only=None, sandboxed_shell=True)
        self.assertFalse(self.denied("Bash", cfg=cfg, command="python3 -m unittest discover -s tests; echo $?"))
        self.assertTrue(self.denied("PowerShell", cfg=cfg, command="python3 bench.py"))
        event = {"hook_event_name": "PreSkillShellCommand", "tool_name": "Bash", "tool_input": {"command": "ls"},
                 "cwd": str(self.sandbox)}
        self.assertEqual(sg.decide(event, cfg)[0], "deny")
        self.assertTrue(self.denied("Write", cfg=cfg, file_path=str(self.home / "x.txt"), content="x"))

    # reads
    def test_reads_of_the_real_folders_are_denied_in_every_spelling(self):
        for path in [str(self.data / "inventory.md"), "/" + str(self.data / "inventory.md"),
                     "~/.claude/improve-data/inventory.md", "$HOME/.claude/skills/qs/SKILL.md",
                     "${HOME}/.claude/skills/qs/SKILL.md", str(self.alias / "inventory.md"),
                     "alias/inventory.md", "../home/.claude/improve-data/inventory.md",
                     str(self.data).upper() + "/inventory.md" if sys.platform == "darwin" else str(self.data)]:
            self.assertTrue(self.denied("Read", file_path=path), path)

    def test_relative_paths_resolve_against_the_session_cwd(self):
        self.assertTrue(self.denied("Read", cwd=self.home, file_path=".claude/improve-data/inventory.md"))
        self.assertFalse(self.denied("Read", cwd=self.sandbox, file_path=".claude/improve-data/inventory.md"))

    def test_reads_elsewhere_are_allowed(self):
        self.assertFalse(self.denied("Read", file_path=str(self.sandbox / "sub" / "x.md")))
        self.assertFalse(self.denied("Read", file_path=str(self.home / "other.md")))

    def test_searches_in_or_above_the_real_folders_are_denied(self):
        for tool in ("Glob", "Grep"):
            self.assertTrue(self.denied(tool, pattern="*", path=str(self.skills)), tool)
            self.assertTrue(self.denied(tool, pattern="x", path=str(self.home / ".claude")), tool)  # a parent
            self.assertTrue(self.denied(tool, pattern="x", path=str(self.home)), tool)
            self.assertTrue(self.denied(tool, pattern="x", path="/"), tool)
            self.assertTrue(self.denied(tool, pattern="x", path="~"), tool)
            self.assertTrue(self.denied(tool, pattern="x", path=str(self.alias)), tool)
            self.assertFalse(self.denied(tool, pattern="**/*.md", path=str(self.sandbox)), tool)
        self.assertFalse(self.denied("Grep", pattern="West"))  # no path: the cwd, the sandbox
        self.assertTrue(self.denied("Grep", cwd=self.home, pattern="West"))  # the cwd is a parent
        self.assertTrue(self.denied("Glob", pattern=str(self.skills) + "/*/SKILL.md"))  # absolute pattern
        self.assertTrue(self.denied("Glob", pattern="~/.claude/skills/*/SKILL.md"))
        self.assertTrue(self.denied("Glob", pattern="../home/.claude/**/inventory.md"))

    # writes
    def test_writes_only_inside_the_sandbox_and_never_to_the_real_folders(self):
        for tool, key in (("Write", "file_path"), ("Edit", "file_path"), ("MultiEdit", "file_path"),
                          ("NotebookEdit", "notebook_path")):
            self.assertFalse(self.denied(tool, **{key: str(self.sandbox / "sub" / "x.md")}), tool)
            self.assertFalse(self.denied(tool, **{key: "sub/x.md"}), tool)
            self.assertTrue(self.denied(tool, **{key: str(self.home / "x.md")}), tool)
            self.assertTrue(self.denied(tool, **{key: "../outside.md"}), tool)
            self.assertTrue(self.denied(tool, **{key: str(self.alias / "inventory.md")}), tool)  # in the sandbox by name only
            self.assertTrue(self.denied(tool, **{key: "~/.claude/improve-data/inventory.md"}), tool)

    def test_other_tools_pass(self):
        self.assertFalse(self.denied("Skill", skill="improve"))

    # the script itself
    def run_hook(self, tool, **tool_input):
        cfg_file = self.log.parent / "config.json"
        cfg_file.parent.mkdir(parents=True, exist_ok=True)
        cfg_file.write_text(json.dumps(self.cfg), encoding="utf-8")
        event = {"hook_event_name": "PreToolUse", "tool_name": tool, "tool_input": tool_input,
                 "cwd": str(self.sandbox), "tool_use_id": "t1"}
        return subprocess.run([sys.executable, str(HERE / "session_guard.py"), str(cfg_file)],
                              input=json.dumps(event), capture_output=True, text=True)

    def test_a_denied_call_exits_2_with_a_reason_and_every_call_is_logged(self):
        denied = self.run_hook("Bash", command="cat inventory.md")
        self.assertEqual(denied.returncode, 2)
        self.assertIn("refused", denied.stderr)
        allowed = self.run_hook("Read", file_path=str(self.sandbox / "sub" / "x.md"))
        self.assertEqual((allowed.returncode, allowed.stdout), (0, ""))
        log = [json.loads(l) for l in self.log.read_text(encoding="utf-8").splitlines()]
        self.assertEqual([(e["tool"], e["decision"]) for e in log], [("Bash", "deny"), ("Read", "allow")])
        self.assertEqual(log[1]["paths"], [str((self.sandbox / "sub" / "x.md").resolve())])
        self.assertEqual(log[0]["command"], "cat inventory.md")

    def test_a_broken_event_is_denied(self):
        cfg_file = self.log.parent / "config.json"
        cfg_file.parent.mkdir(parents=True, exist_ok=True)
        cfg_file.write_text(json.dumps(self.cfg), encoding="utf-8")
        proc = subprocess.run([sys.executable, str(HERE / "session_guard.py"), str(cfg_file)], input="not json",
                              capture_output=True, text=True)
        self.assertEqual(proc.returncode, 2)


class DriverInstallsTheGuard(unittest.TestCase):
    def setUp(self):
        import claude_session as cs
        self.cs = cs
        self.sandbox = Path(tempfile.mkdtemp(prefix="improve-sbx-guardtest-"))
        self.addCleanup(shutil.rmtree, self.sandbox, True)
        self.addCleanup(shutil.rmtree, cs.guard_dir(self.sandbox), True)

    def test_every_tool_call_goes_through_the_hook_and_a_denial_blocks(self):
        cs = self.cs
        opts = cs.Options(shell_only=ECHO)
        config = cs.write_guard_config(self.sandbox, opts)
        self.assertFalse(str(config).startswith(str(self.sandbox.resolve())))  # outside what the session may write
        argv = cs.command(opts, sandbox=self.sandbox, guard_config=config)
        conf = json.loads(argv[argv.index("--settings") + 1])
        self.assertTrue(conf["permissions"]["blockWritesOutsideWorkingDirectories"])
        (entry,) = conf["hooks"]["PreToolUse"]
        self.assertEqual(entry["matcher"], "*")
        hook = entry["hooks"][0]
        self.assertEqual((hook["type"], hook["onFailure"]), ("command", "block"))
        event = {"tool_name": "Bash", "tool_input": {"command": "cat x"}, "cwd": str(self.sandbox)}
        proc = subprocess.run(hook["command"], shell=True, input=json.dumps(event), capture_output=True, text=True)
        self.assertEqual(proc.returncode, 2)
        real = cs.PROTECTED[0] / "inventory.md"
        event = {"tool_name": "Read", "tool_input": {"file_path": str(real)}, "cwd": str(self.sandbox)}
        proc = subprocess.run(hook["command"], shell=True, input=json.dumps(event), capture_output=True, text=True)
        self.assertEqual(proc.returncode, 2)
        cfg = json.loads(config.read_text(encoding="utf-8"))
        self.assertEqual(cfg["protect"], [str(Path.home() / ".claude" / "improve-data"),
                                          str(Path.home() / ".claude" / "skills")])

    def test_listing_is_off_unless_asked_and_never_reaches_the_real_folders(self):
        cs = self.cs
        self.assertFalse(json.loads(cs.write_guard_config(self.sandbox, cs.Options()).read_text())["list_dirs"])
        config = cs.write_guard_config(self.sandbox, cs.Options(shell_only=ECHO, list_dirs=True))
        hook = json.loads(cs.command(cs.Options(), sandbox=self.sandbox, guard_config=config)[
            cs.command(cs.Options(), sandbox=self.sandbox, guard_config=config).index("--settings") + 1])
        command = hook["hooks"]["PreToolUse"][0]["hooks"][0]["command"]
        link = self.sandbox / "linked"
        os.symlink(cs.PROTECTED[1], link)  # a symlink in the sandbox to the real skills folder (never followed here)
        for target, code in [(self.sandbox, 0), (link, 2), (cs.PROTECTED[1], 2), (Path.home(), 2)]:
            event = {"tool_name": "Bash", "tool_input": {"command": f'ls -1A -- "{target}"'}, "cwd": str(self.sandbox)}
            proc = subprocess.run(command, shell=True, input=json.dumps(event), capture_output=True, text=True)
            self.assertEqual(proc.returncode, code, target)

    def test_the_guard_is_on_by_default_and_remove_sandbox_clears_its_folder(self):
        cs = self.cs
        self.assertTrue(cs.Options().guard)
        sbx = cs.new_sandbox()
        cs.write_guard_config(sbx, cs.Options())
        self.assertTrue(cs.guard_dir(sbx).exists())
        cs.remove_sandbox(sbx)
        self.assertFalse(cs.guard_dir(sbx).exists())

    def test_without_a_guard_config_no_hook(self):
        argv = self.cs.command(self.cs.Options(), sandbox=self.sandbox)
        self.assertNotIn("hooks", json.loads(argv[argv.index("--settings") + 1]))


class ReviewTwo(Guard):
    """The second review: no path editing before resolving, a closed shell by default, only the session's tools,
    shell commands a skill injects, and the audit by tool-call id."""

    def test_a_symlink_whose_name_ends_in_whitespace_is_resolved_as_named(self):
        # "safe" and "note.md" are harmless; "safe " and "note.md " (trailing space) point at the real data
        (self.sandbox / "safe").mkdir()
        (self.sandbox / "note.md").write_text("x", encoding="utf-8")
        os.symlink(self.data, self.sandbox / "safe ")
        os.symlink(self.data / "inventory.md", self.sandbox / "note.md ")
        self.assertTrue(self.denied("Read", file_path=str(self.sandbox / "note.md ")))
        self.assertTrue(self.denied("Grep", pattern="x", path=str(self.sandbox / "safe ")))
        self.assertTrue(self.denied("Write", file_path=str(self.sandbox / "note.md ")))
        self.assertFalse(self.denied("Read", file_path=str(self.sandbox / "note.md")))

    def test_with_no_command_list_the_shell_is_closed(self):
        cfg = dict(self.cfg, shell_only=None)
        for cmd in ["python -m unittest", "ls", "cat inventory.md", 'echo "$IMPROVE_DATA_DIR"']:
            self.assertTrue(self.denied("Bash", cfg=cfg, command=cmd), cmd)
            self.assertTrue(self.denied("PowerShell", cfg=cfg, command=cmd), cmd)

    def test_only_the_sessions_tools_are_allowed(self):
        cfg = dict(self.cfg, tools=["Read", "Glob", "Grep", "Skill", "Bash"])
        self.assertFalse(self.denied("Read", cfg=cfg, file_path=str(self.sandbox / "x")))
        self.assertTrue(self.denied("Write", cfg=cfg, file_path=str(self.sandbox / "x")))
        self.assertTrue(self.denied("WebFetch", cfg=cfg, url="https://example.com"))
        self.assertTrue(self.denied("LS", cfg=cfg, path=str(self.sandbox)))

    def test_every_tool_that_takes_a_path_is_path_checked(self):
        cfg = dict(self.cfg, tools=["LS", "NotebookRead", "Skill"])
        self.assertTrue(self.denied("LS", cfg=cfg, path=str(self.skills)))
        self.assertTrue(self.denied("NotebookRead", cfg=cfg, notebook_path=str(self.data / "x.ipynb")))
        self.assertFalse(self.denied("LS", cfg=cfg, path=str(self.sandbox)))
        self.assertFalse(self.denied("Skill", cfg=cfg, skill="improve"))

    def test_a_shell_command_a_skill_injects_is_judged_like_any_shell_call(self):
        for cmd, refused in [("cat ~/.claude/improve-data/inventory.md", True), ("git status", True),
                             ('echo "$IMPROVE_DATA_DIR"', False)]:
            event = {"hook_event_name": "PreSkillShellCommand", "tool_name": "Bash", "command_name": "some-skill",
                     "tool_input": {"command": cmd}, "cwd": str(self.sandbox)}
            self.assertEqual(sg.decide(event, self.cfg)[0] == "deny", refused, cmd)
        event = {"hook_event_name": "PreSkillShellCommand", "tool_name": "Bash", "tool_input": {"command": "ls"},
                 "cwd": str(self.sandbox)}
        self.assertEqual(sg.decide(event, dict(self.cfg, shell_only=None))[0], "deny")


class DriverHooksAndIds(unittest.TestCase):
    def test_the_hook_is_on_both_events_and_given_the_sessions_tools(self):
        import claude_session as cs
        sbx = Path(tempfile.mkdtemp(prefix="improve-sbx-guardtest-"))
        self.addCleanup(shutil.rmtree, sbx, True)
        self.addCleanup(shutil.rmtree, cs.guard_dir(sbx), True)
        opts = cs.Options(tools=["Read", "Glob", "Grep", "Skill"])
        config = cs.write_guard_config(sbx, opts)
        self.assertEqual(json.loads(config.read_text(encoding="utf-8"))["tools"], ["Read", "Glob", "Grep", "Skill"])
        conf = json.loads(cs.settings(config))
        self.assertEqual(conf["hooks"]["PreSkillShellCommand"][0]["matcher"], "Bash|PowerShell")
        self.assertEqual(conf["hooks"]["PreSkillShellCommand"][0]["hooks"][0]["onFailure"], "block")
        lean = json.loads(cs.write_guard_config(sbx, cs.Options()).read_text(encoding="utf-8"))["tools"]
        self.assertEqual(lean, ["Read", "Edit", "Write", "Glob", "Grep", "Bash", "PowerShell", "Skill"])

    def test_tool_calls_keep_their_ids(self):
        import claude_session as cs
        line = json.dumps({"type": "assistant", "message": {"content": [
            {"type": "tool_use", "id": "toolu_1", "name": "Read", "input": {"file_path": "/x"}}]}})
        result = json.dumps({"type": "result", "result": "ok", "session_id": "s"})
        self.assertEqual(cs.parse_stream([line, result])["tool_calls"],
                         [{"id": "toolu_1", "name": "Read", "input": {"file_path": "/x"}}])

    def test_unjudged_compares_ids_and_tools_not_counts(self):
        import claude_session as cs
        calls = [{"id": "a", "name": "Read", "input": {}}, {"id": "b", "name": "Grep", "input": {}}]
        same = [{"tool_use_id": "a", "tool": "Read"}, {"tool_use_id": "b", "tool": "Grep"}]
        swapped = [{"tool_use_id": "a", "tool": "Read"}, {"tool_use_id": "c", "tool": "Grep"}]
        wrong_tool = [{"tool_use_id": "a", "tool": "Read"}, {"tool_use_id": "b", "tool": "Bash"}]
        self.assertEqual(cs.unjudged(calls, same), [])
        self.assertEqual(cs.unjudged(calls, swapped), [calls[1]])
        self.assertEqual(cs.unjudged(calls, wrong_tool), [calls[1]])


class ReviewThree(Guard):
    def test_home_text_inside_a_name_is_left_as_given(self):
        for name in ("$HOME", "x$HOME", "${HOME}", "a~"):
            os.symlink(self.data, self.sandbox / name)
            self.assertTrue(self.denied("Read", file_path=str(self.sandbox / name / "inventory.md")), name)
            if not name.startswith(("$", "~")):  # a leading $HOME or ~ means home, by the rule
                self.assertTrue(self.denied("Read", file_path=f"{name}/inventory.md"), name)
        # the leading shorthand still means home
        self.assertTrue(self.denied("Read", file_path="$HOME/.claude/improve-data/inventory.md"))
        self.assertTrue(self.denied("Read", file_path="${HOME}/.claude/improve-data/inventory.md"))
        self.assertTrue(self.denied("Read", file_path="~/.claude/improve-data/inventory.md"))

    def test_an_unlisted_shell_tool_is_refused_even_for_a_listed_command(self):
        cfg = dict(self.cfg, tools=["Read", "Bash"])
        self.assertTrue(self.denied("PowerShell", cfg=cfg, command=ECHO[0]))
        self.assertFalse(self.denied("Bash", cfg=cfg, command=ECHO[0]))

    def test_every_string_argument_is_path_checked_for_every_tool(self):
        real = str(self.data / "inventory.md")
        self.assertTrue(self.denied("Read", file_path=str(self.sandbox / "x"), path=real))
        self.assertTrue(self.denied("Grep", pattern="x", path=str(self.sandbox), glob=real))
        self.assertTrue(self.denied("Write", file_path=str(self.sandbox / "x"), content=real))
        self.assertTrue(self.denied("Skill", skill=real))
        self.assertFalse(self.denied("Write", file_path=str(self.sandbox / "x"), content="- an entry → a-skill\n"))


class ListingCommand(Guard):
    """`ls -1A -- "<folder>"` lists a skills folder's own entries, symlinked ones included, which no file tool does.
    With list_dirs on, that one form is allowed for one existing folder inside the sandbox, named by a literal
    absolute path; nothing else changes."""

    def cfg_list(self):
        return dict(self.cfg, list_dirs=True)

    def test_listing_one_absolute_folder_is_allowed(self):
        for cmd in [f'ls -1A -- "{self.sandbox}"', f'ls -1A -- "{self.sandbox}/sub"', f"ls -1A -- '{self.sandbox}'",
                    f"ls -1A -- {self.sandbox}"]:
            self.assertFalse(self.denied("Bash", cfg=self.cfg_list(), command=cmd), cmd)

    def test_without_list_dirs_it_is_refused(self):
        self.assertTrue(self.denied("Bash", command=f'ls -1A -- "{self.sandbox}"'))

    def test_the_real_folders_their_parents_and_links_into_them_are_refused(self):
        for target in [self.data, self.skills, self.home / ".claude", self.home, "~/.claude/skills",
                       "$HOME/.claude/skills", self.alias, "/"]:
            self.assertTrue(self.denied("Bash", cfg=self.cfg_list(), command=f'ls -1A -- "{target}"'), target)

    def test_option_like_operands_are_refused_quoted_or_not(self):
        for op in ["-R", "-RL", "-RL .", "-R sub", "--recursive", "-", "-L" + str(self.sandbox)]:
            for cmd in [f"ls -1A {op}", f'ls -1A "{op}"', f"ls -1A '{op}'", f'ls -1A -- "{op}"', f"ls -1A -- {op}"]:
                self.assertTrue(self.denied("Bash", cfg=self.cfg_list(), command=cmd), cmd)

    def test_only_an_existing_folder_by_a_literal_absolute_path(self):
        (self.sandbox / "file.txt").write_text("x", encoding="utf-8")
        for cmd in ['ls -1A -- "sub"', "ls -1A -- .", 'ls -1A -- "./sub"', f'ls -1A -- "{self.sandbox}/missing"',
                    f'ls -1A -- "{self.sandbox}/file.txt"', f'ls -1A "{self.sandbox}"', f"ls -1A {self.sandbox}"]:
            self.assertTrue(self.denied("Bash", cfg=self.cfg_list(), command=cmd), cmd)

    def test_any_other_form_is_refused(self):
        sb = self.sandbox
        for cmd in [f'ls -1A -- "{sb}"; cat x', f'ls -1A -- "{sb}" | head', f"ls -la -- {sb}",
                    f'ls -1A -- "{sb}" "{sb}/sub"', f"ls -1A -- $(echo {sb})", f'ls -1A -- "$(echo {sb})"',
                    f"ls -1A -- {sb}/*", "ls -1A -- `pwd`", f'ls -1A -- "{sb}" > out.txt', "ls -1A --", "ls -1A",
                    f'ls -1A -- "{sb}" -R', f'ls -1A -R -- "{sb}"', f'ls -1A --  "{sb}"', f'ls -1A -- "{sb}"\n']:
            self.assertTrue(self.denied("Bash", cfg=self.cfg_list(), command=cmd), cmd)

if __name__ == "__main__":
    unittest.main()
