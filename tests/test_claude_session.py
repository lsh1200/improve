"""Offline tests for the terminal driver: no model is called.

The time and token numbers in the final report come from parse_stream, and the claim
that a session ran this repo's skill rests on new_sandbox and skill_digest.
"""

import json
import shutil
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
        self.assertNotIn("/improve", " ".join(cmd))
        self.assertIn("--resume", cs.command(cs.Options(), resume="s-1"))

    def test_a_card_only_session_has_read_tools_only_and_leaves_no_session_behind(self):
        cmd = cs.command(cs.Options(tools=["Read", "Glob", "Grep", "Skill"], allowed_tools=["Read", "Glob", "Grep",
                                                                                              "Skill"], persist=False))
        self.assertEqual(cmd[cmd.index("--tools") + 1], "Read,Glob,Grep,Skill")
        self.assertEqual(cmd.count("--tools"), 1)
        self.assertNotIn("Bash(python *)", cmd)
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

    def test_without_a_sandbox_no_file_tool_is_approved(self):
        cmd = cs.command(cs.Options(allowed_tools=["Read", "Edit", "Write"]))
        self.assertNotIn("Edit", cmd)
        self.assertNotIn("Write", cmd)

    def test_lean_by_default_and_real_settings_on_request(self):
        # Henry's token budget (2026-12-09): test sessions start lean; only the latency measurement and the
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
        shutil.rmtree(self.sandbox, ignore_errors=True)

    def test_holds_this_repos_skill_and_the_files(self):
        self.assertEqual(cs.skill_digest(self.sandbox / cs.SKILL_SUBDIR), cs.skill_digest(cs.REPO))
        self.assertTrue((self.sandbox / "stats.py").read_text().startswith("def mean"))

    def test_a_changed_copy_no_longer_matches(self):
        with open(self.sandbox / cs.SKILL_SUBDIR / "SKILL.md", "a", encoding="utf-8") as f:
            f.write("\nextra line\n")
        self.assertNotEqual(cs.skill_digest(self.sandbox / cs.SKILL_SUBDIR), cs.skill_digest(cs.REPO))



class ProjectFolderCleanup(unittest.TestCase):
    """remove_sandbox removes only what this driver's sandbox caused under ~/.claude/projects: the empty memory/
    Claude Code makes, then the project folder if that leaves it empty, never through a link."""

    def setUp(self):
        self.home = Path(tempfile.mkdtemp(prefix="home-"))
        self.addCleanup(shutil.rmtree, self.home, True)
        self.projects = self.home / ".claude" / "projects"
        self.projects.mkdir(parents=True)

    def sandbox(self):
        sbx = cs.new_sandbox({"stats.py": "x = 1\n"}, home=self.home)
        self.addCleanup(shutil.rmtree, sbx, True)
        return sbx, self.projects / cs.project_name(sbx)

    def test_the_empty_memory_folder_and_then_the_project_folder_go(self):
        sbx, project = self.sandbox()
        (project / "memory").mkdir(parents=True)
        cs.remove_sandbox(sbx)
        self.assertFalse(sbx.exists())
        self.assertFalse(project.exists())

    def test_a_session_file_survives(self):
        sbx, project = self.sandbox()
        (project / "memory").mkdir(parents=True)
        (project / "s-1.jsonl").write_text("{}", encoding="utf-8")
        cs.remove_sandbox(sbx)
        self.assertTrue((project / "s-1.jsonl").exists())
        self.assertFalse((project / "memory").exists())

    def test_a_sibling_empty_subtree_survives(self):
        sbx, project = self.sandbox()
        (project / "memory").mkdir(parents=True)
        (project / "other" / "empty").mkdir(parents=True)
        cs.remove_sandbox(sbx)
        self.assertTrue((project / "other" / "empty").is_dir())

    def test_a_symlinked_project_folder_is_left_alone(self):
        sbx, project = self.sandbox()
        target = self.home / "elsewhere"
        (target / "memory").mkdir(parents=True)
        project.symlink_to(target, target_is_directory=True)
        cs.remove_sandbox(sbx)
        self.assertTrue(project.is_symlink())
        self.assertTrue((target / "memory").is_dir())

    def test_a_symlinked_ancestor_is_left_alone(self):
        real = self.home / "real-projects"
        real.mkdir()
        self.projects.rmdir()
        self.projects.symlink_to(real, target_is_directory=True)
        sbx, project = self.sandbox()
        (real / project.name / "memory").mkdir(parents=True)
        cs.remove_sandbox(sbx)
        self.assertTrue((real / project.name / "memory").is_dir())

    def test_two_sandboxes_with_the_same_project_name_share_it_until_both_are_gone(self):
        with mock.patch.object(cs, "project_name", return_value="-same"):
            a, project = self.sandbox()
            b, _ = self.sandbox()
            (project / "memory").mkdir(parents=True)
            cs.remove_sandbox(a)
            self.assertTrue((project / "memory").is_dir())
            cs.remove_sandbox(b)
            self.assertFalse(project.exists())

    def test_a_project_folder_that_was_there_before_the_sandbox_is_left_alone(self):
        with mock.patch.object(cs, "project_name", return_value="-before"):
            (self.projects / "-before" / "memory").mkdir(parents=True)
            sbx, project = self.sandbox()
            cs.remove_sandbox(sbx)
            self.assertTrue((project / "memory").is_dir())

    def test_an_unknown_sandbox_is_refused_and_nothing_is_removed(self):
        stranger = Path(tempfile.mkdtemp(prefix="improve-sbx-"))
        self.addCleanup(shutil.rmtree, stranger, True)
        project = self.projects / cs.project_name(stranger)
        (project / "memory").mkdir(parents=True)
        with self.assertRaises(ValueError):
            cs.remove_sandbox(stranger)
        self.assertTrue(stranger.is_dir())
        self.assertTrue((project / "memory").is_dir())

if __name__ == "__main__":
    unittest.main()
