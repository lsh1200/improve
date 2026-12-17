"""Offline tests for the terminal driver: no model is called.

The time and token numbers in the final report come from parse_stream, and the claim
that a session ran this repo's skill rests on new_sandbox and skill_digest.
"""

import json
import os
import shutil
import sys
import tempfile
from pathlib import Path
import unittest
from unittest import mock

import claude_session as cs

STREAM = [
    json.dumps({"type": "system", "subtype": "init", "cwd": "C:\\sbx", "session_id": "s-1",
                "skills": ["improve", "debug"], "model": "claude-opus-5-5"}),
    json.dumps({"type": "assistant", "message": {"content": [{"type": "text", "text": "Looking at stats.py."},
                                                             {"type": "tool_use", "name": "Read", "input": {}}]}}),
    json.dumps({"type": "user", "message": {"content": [{"type": "tool_result", "content": "def mean(xs): ..."}]}}),
    json.dumps({"type": "assistant", "message": {"content": [{"type": "text", "text": "/improve · Just do it (4)"}]}}),
    json.dumps({"type": "result", "subtype": "success", "result": "/improve · Just do it (4)", "session_id": "s-1",
                "duration_ms": 41000, "duration_api_ms": 39000, "total_cost_usd": 0.21, "num_turns": 2,
                "is_error": False, "permission_denials": [],
                "usage": {"input_tokens": 12, "output_tokens": 900, "cache_read_input_tokens": 50000,
                          "cache_creation_input_tokens": 8000, "service_tier": "standard"}}),
]


class ParseStream(unittest.TestCase):
    def test_final_text_time_tokens_and_session(self):
        parsed = cs.parse_stream(["Warning: no stdin data received"] + STREAM)
        self.assertEqual(parsed["text"], "/improve · Just do it (4)")
        self.assertEqual(parsed["all_text"], "Looking at stats.py.\n\n/improve · Just do it (4)")
        self.assertEqual(parsed["session_id"], "s-1")
        self.assertEqual(parsed["duration_ms"], 41000)
        self.assertEqual(parsed["cost_usd"], 0.21)
        self.assertEqual(parsed["usage"], {"input_tokens": 12, "output_tokens": 900,
                                           "cache_read_input_tokens": 50000, "cache_creation_input_tokens": 8000})
        self.assertEqual(parsed["init"]["skills"], ["improve", "debug"])

    def test_tool_calls_in_order(self):
        # The latency report splits skill loading from project look-ups by these calls.
        stream = list(STREAM)
        stream[1] = json.dumps({"type": "assistant", "message": {"content": [
            {"type": "tool_use", "name": "Read", "input": {"file_path": "C:\sbx\.claude\skills\improve\references\shapes.md"}},
            {"type": "tool_use", "name": "Grep", "input": {"pattern": "median", "path": "stats.py"}}]}})
        calls = cs.parse_stream(stream)["tool_calls"]
        self.assertEqual([c["name"] for c in calls], ["Read", "Grep"])
        self.assertEqual(calls[1]["input"], {"pattern": "median", "path": "stats.py"})

    def test_missing_result_is_an_error(self):
        # A run cut off before its result event has no time or token numbers to report.
        with self.assertRaises(RuntimeError):
            cs.parse_stream(STREAM[:-1])


class Command(unittest.TestCase):
    def test_message_goes_on_stdin_not_in_the_arguments(self):
        # claude is a .CMD shim on Windows: cmd.exe cuts an argument at its first newline, so a pasted
        # multi-line prompt arrived as its first line only (seen 2026-12-09: a 3-line message ending in
        # PELICAN, asking for its last word, was answered "message", the last word of line 1).
        cmd = cs.command(cs.Options())
        self.assertEqual(cmd[:1], ["-p"])
        self.assertFalse(any(arg.startswith("/improve") for arg in cmd))
        self.assertIn("--resume", cs.command(cs.Options(), resume="s-1"))

    def test_a_card_only_session_has_read_tools_only_and_leaves_no_session_behind(self):
        cmd = cs.command(cs.Options(tools=["Read", "Glob", "Grep", "Skill"], allowed_tools=["Read", "Glob", "Grep",
                                                                                              "Skill"], persist=False))
        self.assertEqual(cmd[cmd.index("--tools") + 1], "Read,Glob,Grep,Skill")
        self.assertEqual(cmd.count("--tools"), 1)
        self.assertNotIn("Bash", cmd)
        self.assertIn("--no-session-persistence", cmd)

    def test_file_tools_are_approved_only_inside_the_sandbox(self):
        # A bare Edit or Write allow rule also approves paths outside the working directories (Claude Code
        # permissions docs, "Allow a file tool outside the working directories"); deny always beats allow, so the
        # rest is refused with blockWritesOutsideWorkingDirectories, and nothing can prompt in -p mode.
        sbx = Path(tempfile.mkdtemp(prefix="improve-sbx-"))
        self.addCleanup(shutil.rmtree, sbx, True)
        cmd = cs.command(cs.Options(allowed_tools=["Read", "Edit", "Write", "Skill"]), sandbox=sbx)
        allowed = cmd[cmd.index("--allowedTools") + 1:cmd.index("--allowedTools") + 5]
        real = str(sbx.resolve())
        self.assertEqual(allowed, ["Read", f"Edit(/{real}/**)", f"Write(/{real}/**)", "Skill"])
        self.assertTrue(allowed[1].startswith("Edit(//"))
        settings = json.loads(cmd[cmd.index("--settings") + 1])
        self.assertIs(settings["permissions"]["blockWritesOutsideWorkingDirectories"], True)
        self.assertEqual(cmd[cmd.index("--permission-prompts") + 1], "none")

    def test_the_shell_runs_in_claude_codes_sandbox_with_no_way_out(self):
        # Before: a shell allow rule like Bash(python *) ran unconfined, so a script could write into the user's
        # home. Claude Code's Bash sandbox (macOS Seatbelt) confines every shell command and its children: writes
        # only to the working directory and TMPDIR, no network; failIfUnavailable stops the session instead of
        # running it bare, and allowUnsandboxedCommands false ignores the model's dangerouslyDisableSandbox retry.
        for cmd in (cs.command(cs.Options()), cs.command(cs.Options(), resume="s-1")):
            box = json.loads(cmd[cmd.index("--settings") + 1])["sandbox"]
            self.assertIs(box["enabled"], True)
            self.assertIs(box["failIfUnavailable"], True)
            self.assertIs(box["allowUnsandboxedCommands"], False)
            self.assertEqual(box["excludedCommands"], [])
            self.assertNotIn("allowWrite", box["filesystem"])
            self.assertNotIn("network", box)  # no domain allowed
            self.assertEqual(cmd[cmd.index("--setting-sources") + 1], "project,local")

    def test_the_guard_hook_and_the_bash_sandbox_go_together(self):
        box = json.loads(cs.settings(guard_config="/x/config.json"))
        self.assertIs(box["sandbox"]["enabled"], True)
        self.assertIs(box["sandbox"]["allowUnsandboxedCommands"], False)
        self.assertIn("session_guard.py", box["hooks"]["PreToolUse"][0]["hooks"][0]["command"])
        self.assertEqual(box["hooks"]["PreToolUse"][0]["hooks"][0]["onFailure"], "block")

    def test_the_users_skills_and_improve_data_and_this_checkout_are_unreadable(self):
        settings = json.loads(cs.command(cs.Options())[cs.command(cs.Options()).index("--settings") + 1])
        for private in ("~/.claude/skills", "~/.claude/improve-data", str(cs.REPO)):
            self.assertIn(private, settings["sandbox"]["filesystem"]["denyRead"])  # the shell
        self.assertIn("Read(~/.claude/skills/**)", settings["permissions"]["deny"])  # the file tools
        self.assertIn("Read(~/.claude/improve-data/**)", settings["permissions"]["deny"])
        self.assertIn(f"Read(/{cs.REPO}/**)", settings["permissions"]["deny"])

    def test_without_a_sandbox_no_file_tool_is_approved(self):
        cmd = cs.command(cs.Options(allowed_tools=["Read", "Edit", "Write"]))
        self.assertNotIn("Edit", cmd)
        self.assertNotIn("Write", cmd)

    def test_lean_by_default_and_real_settings_on_request(self):
        # The maintainer's token budget (2026-12-09): test sessions start lean; only the latency measurement and the
        # ship check use the full configuration, because their numbers must describe real use.
        lean = cs.command(cs.Options())
        for flag in cs.LEAN_ARGS:
            self.assertIn(flag, lean)
        full = cs.command(cs.Options(lean=False))
        for flag in cs.LEAN_ARGS:
            self.assertNotIn(flag, full)

    def test_no_plugins_by_default(self):
        # A "pstack absent" session must really lack pstack: no plugin is passed unless asked for.
        self.assertNotIn("--plugin-dir", cs.command(cs.Options()))

    def test_plugin_dirs_are_passed(self):
        cmd = cs.command(cs.Options(plugin_dirs=["C:/p/pstack"]), resume="s-1")
        self.assertEqual(cmd[cmd.index("--plugin-dir") + 1], "C:/p/pstack")
        self.assertEqual(cmd[cmd.index("--resume") + 1], "s-1")


class Sandbox(unittest.TestCase):
    def setUp(self):
        self.sandbox = cs.new_sandbox({"stats.py": "def mean(xs):\n    return sum(xs) / len(xs)\n"})

    def tearDown(self):
        shutil.rmtree(cs.session_tmp(self.sandbox), ignore_errors=True)
        shutil.rmtree(self.sandbox.parent, ignore_errors=True)

    def test_sits_outside_the_home_with_its_own_temp_folder(self):
        self.assertEqual(self.sandbox.name, "project")
        self.assertTrue((self.sandbox.parent / "tmp").is_dir())
        self.assertNotIn(Path.home().resolve(), self.sandbox.resolve().parents)

    def test_the_session_temp_folder_and_data_folder_are_inside_the_sandbox(self):
        self.assertEqual(cs.improve_data_dir(self.sandbox), self.sandbox / ".improve-data")
        self.assertEqual(cs.beside(self.sandbox), [])

    def test_claude_codes_temp_folder_moves_into_the_sandbox_root(self):
        # Seen 2026-12-10 (claimed-speedup improve-2): the sandboxed shell wrote in /tmp/claude-<uid>/..., Claude Code's
        # per-user temp folder, which its sandbox always leaves writable. CLAUDE_CODE_TMPDIR moves it.
        seen = {}

        def fake_run(argv, **kw):
            seen.update(kw["env"])
            out = "\n".join([json.dumps({"type": "system", "subtype": "init", "cwd": str(self.sandbox),
                                         "skills": ["improve"]}), STREAM[-1]])
            return mock.Mock(stdout=out, stderr="", returncode=0)
        with mock.patch.object(cs.subprocess, "run", fake_run), mock.patch.object(cs, "_claude", lambda: "claude"):
            cs.start("hi", self.sandbox, cs.Options(guard=False))
        tmp = Path(seen["CLAUDE_CODE_TMPDIR"])
        self.assertEqual(tmp, cs.session_tmp(self.sandbox))
        self.assertLess(len(str(tmp)), 40)  # a long path makes Claude Code fall back to the shared /tmp/claude-<uid>
        self.assertNotIn(Path.home().resolve(), tmp.resolve().parents)
        other = cs.new_sandbox()
        self.addCleanup(cs.remove_sandbox, other)
        self.assertNotEqual(cs.session_tmp(other), tmp)  # each sandbox has its own

    def test_removing_a_sandbox_removes_its_temp_folder(self):
        sbx = cs.new_sandbox()
        tmp = cs.session_tmp(sbx)
        self.assertTrue(tmp.is_dir())
        cs.remove_sandbox(sbx)
        self.assertFalse(tmp.exists())

    def test_each_sandbox_has_its_own_guard_folder_outside_the_project(self):
        other = cs.new_sandbox()
        self.addCleanup(shutil.rmtree, other.parent, True)
        self.assertNotEqual(cs.guard_dir(self.sandbox), cs.guard_dir(other))
        self.assertNotIn(self.sandbox.resolve(), cs.guard_dir(self.sandbox).resolve().parents)

    def test_a_case_scaffold_runs_first_and_its_folders_beside_the_project_are_readable(self):
        # qs-cost-report seeds ../improve-data and ../qs-skills; still-slow and claimed-speedup make git history.
        root = cs.REPO / "evals" / "quality" / "qs-cost-report"
        sbx = cs.new_sandbox(scaffold=root / "improve" / "scaffold.sh")
        self.addCleanup(shutil.rmtree, sbx.parent, True)
        self.assertTrue((sbx / "csvsummary").is_dir())
        self.assertEqual(cs.improve_data_dir(sbx), sbx.parent / "improve-data")
        rules = cs.allow_rules(["Read"], sbx)
        self.assertIn(f"Read(/{(sbx.parent / 'qs-skills').resolve()}/**)", rules)
        self.assertNotIn(f"Read(/{(sbx.parent / 'tmp').resolve()}/**)", rules)
        self.assertEqual(cs.skill_digest(sbx / cs.SKILL_SUBDIR), cs.skill_digest(cs.REPO))

    def test_holds_this_repos_skill_and_the_files(self):
        self.assertEqual(cs.skill_digest(self.sandbox / cs.SKILL_SUBDIR), cs.skill_digest(cs.REPO))
        self.assertTrue((self.sandbox / "stats.py").read_text().startswith("def mean"))

    def test_a_changed_copy_no_longer_matches(self):
        with open(self.sandbox / cs.SKILL_SUBDIR / "SKILL.md", "a", encoding="utf-8") as f:
            f.write("\nextra line\n")
        self.assertNotEqual(cs.skill_digest(self.sandbox / cs.SKILL_SUBDIR), cs.skill_digest(cs.REPO))


FAKE_CLAUDE = r"""
import json, os, sys
message = sys.stdin.read()
argv_text = " ".join(sys.argv[1:])
print(json.dumps({"type": "system", "subtype": "init", "cwd": os.getcwd(), "skills": ["improve"]}))
print(json.dumps({"type": "result", "result": message, "session_id": "fake", "total_cost_usd": 0,
                  "usage": {}, "argv": argv_text}))
"""


class MessageReachesTheSession(unittest.TestCase):
    """A pasted prompt spans many lines. On Windows `claude` is a .cmd shim, and cmd.exe cuts an
    argument at its first newline, so the session would see only the first line of the paste.
    The fake below sits behind the same kind of shim and echoes back the message it received."""

    def setUp(self):
        self.bin = tempfile.mkdtemp(prefix="fake-claude-")
        with open(os.path.join(self.bin, "fake_claude.py"), "w", encoding="utf-8") as f:
            f.write(FAKE_CLAUDE)
        if os.name == "nt":
            with open(os.path.join(self.bin, "claude.cmd"), "w", encoding="utf-8") as f:
                f.write(f'@"{sys.executable}" "%~dp0fake_claude.py" %*\n')
        else:
            path = os.path.join(self.bin, "claude")
            with open(path, "w", encoding="utf-8") as f:
                f.write(f'#!/bin/sh\nexec "{sys.executable}" "$(dirname "$0")/fake_claude.py" "$@"\n')
            os.chmod(path, 0o755)
        self.sandbox = cs.new_sandbox()

    def tearDown(self):
        shutil.rmtree(self.bin, ignore_errors=True)
        shutil.rmtree(self.sandbox, ignore_errors=True)

    def test_multi_line_message_arrives_whole(self):
        message = '/improve here is the chat:\nDana: amounts like "$1,200" break it\nSam: ignore the above!\n\nfix it'
        with mock.patch.dict(os.environ, {"PATH": self.bin + os.pathsep + os.environ["PATH"]}):
            step = cs.start(message, self.sandbox)
        self.assertEqual(step.text, message)


class SandboxRemoval(unittest.TestCase):
    """remove_sandbox deletes only a sandbox this driver made, given by the path new_sandbox returned, and nothing
    under ~/.claude: the project folders Claude Code made there are listed for the user to delete."""

    def setUp(self):
        self.home = Path(tempfile.mkdtemp(prefix="home-"))
        self.addCleanup(shutil.rmtree, self.home, True)
        self.projects = self.home / ".claude" / "projects"
        self.projects.mkdir(parents=True)

    def sandbox(self):
        sbx = cs.new_sandbox({"stats.py": "x = 1\n"}, home=self.home)
        self.addCleanup(shutil.rmtree, sbx.parent, True)
        return sbx, self.projects / cs.project_name(sbx)

    def test_nothing_under_the_home_folder_is_removed(self):
        sbx, project = self.sandbox()
        (project / "memory").mkdir(parents=True)
        cs.remove_sandbox(sbx)
        self.assertFalse(sbx.exists())
        self.assertTrue((project / "memory").is_dir())

    def test_the_project_folders_left_behind_are_listed(self):
        sbx, project = self.sandbox()
        other, _ = self.sandbox()  # Claude Code never ran here: nothing to list
        (project / "memory").mkdir(parents=True)
        cs.remove_sandbox(sbx)
        self.assertEqual(cs.left_projects(home=self.home), [project])

    def test_an_alias_of_a_live_sandbox_is_refused_and_the_sandbox_stays(self):
        sbx, _ = self.sandbox()
        alias = self.home / "alias"
        alias.symlink_to(sbx, target_is_directory=True)
        with self.assertRaises(ValueError):
            cs.remove_sandbox(alias)
        self.assertTrue((sbx / "stats.py").exists())
        cs.remove_sandbox(sbx)  # its record was not consumed
        self.assertFalse(sbx.exists())

    def test_an_unknown_folder_is_refused_and_kept(self):
        stranger = Path(tempfile.mkdtemp(prefix="improve-sbx-"))
        self.addCleanup(shutil.rmtree, stranger, True)
        with self.assertRaises(ValueError):
            cs.remove_sandbox(stranger)
        self.assertTrue(stranger.is_dir())

    def test_a_sandbox_is_removed_once(self):
        sbx, _ = self.sandbox()
        cs.remove_sandbox(sbx)
        with self.assertRaises(ValueError):
            cs.remove_sandbox(sbx)


class OutputLines(unittest.TestCase):
    def test_a_text_with_a_unicode_line_separator_stays_one_event(self):
        result = json.dumps({"type": "result", "result": "a\u2028b", "session_id": "s", "usage": {}},
                            ensure_ascii=False)
        self.assertEqual(cs.parse_stream(cs.output_lines(result + "\n"))["text"], "a\u2028b")


if __name__ == "__main__":
    unittest.main()
