"""Offline tests for the Codex driver: no model is called.

A behaviour case written for the Claude Code driver must run unchanged on Codex, so the Codex
Step must carry the same fields from Codex's own JSONL, and a reply must go to the same thread.
"""

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import claude_session
import codex_session as cx

EVENTS = [
    "Reading additional input from stdin...",
    json.dumps({"type": "thread.started", "thread_id": "01a2-thread"}),
    json.dumps({"type": "turn.started"}),
    json.dumps({"type": "item.completed", "item": {"id": "item_0", "type": "error",
                                                   "message": "Ignoring malformed agent role definition"}}),
    json.dumps({"type": "item.completed", "item": {"id": "item_1", "type": "agent_message",
                                                   "text": "I'll use the project's improve skill."}}),
    json.dumps({"type": "item.completed", "item": {"id": "item_2", "type": "command_execution",
                                                   "command": "pwsh -Command 'Get-Content .agents/skills/improve/SKILL.md'",
                                                   "aggregated_output": "---\nname: improve", "exit_code": 0}}),
    json.dumps({"type": "item.completed", "item": {"id": "item_3", "type": "agent_message",
                                                   "text": "/improve · Just do it (4)"}}),
    json.dumps({"type": "turn.completed", "usage": {"input_tokens": 59653, "cached_input_tokens": 37120,
                                                    "output_tokens": 79, "reasoning_output_tokens": 12}}),
]


class ParseJsonl(unittest.TestCase):
    def test_a_file_change_beside_shell_calls_has_no_command_to_read(self):
        calls = cx.parse_jsonl(EVENTS + [json.dumps({"type": "item.completed", "item": {
            "type": "file_change", "changes": [{"path": "stats.py", "kind": "update"}]}})])["tool_calls"]
        self.assertEqual(cx.shell_commands(calls), ["pwsh -Command 'Get-Content .agents/skills/improve/SKILL.md'"])

    def test_final_text_thread_commands_and_tokens(self):
        p = cx.parse_jsonl(EVENTS)
        self.assertEqual(p["text"], "/improve · Just do it (4)")
        self.assertEqual(p["all_text"], "I'll use the project's improve skill.\n\n/improve · Just do it (4)")
        self.assertEqual(p["session_id"], "01a2-thread")
        self.assertEqual(p["tool_calls"], [{"name": "shell", "input": {
            "command": "pwsh -Command 'Get-Content .agents/skills/improve/SKILL.md'"}}])
        self.assertEqual(p["usage"]["input_tokens"], 59653)
        self.assertEqual(p["usage"]["cached_input_tokens"], 37120)
        self.assertFalse(p["is_error"])

    def test_failed_turn_is_an_error(self):
        p = cx.parse_jsonl(EVENTS[:3] + [json.dumps({"type": "turn.failed", "error": {"message": "boom"}})])
        self.assertTrue(p["is_error"])

    def test_no_thread_is_an_error(self):
        with self.assertRaises(RuntimeError):
            cx.parse_jsonl(EVENTS[2:])


class SameInterfaceAsClaude(unittest.TestCase):
    def test_step_has_every_field_a_behaviour_case_reads(self):
        claude_fields = set(claude_session.Step.__dataclass_fields__) - {"duration_api_ms", "num_turns",
                                                                         "permission_denials", "skills"}
        self.assertLessEqual(claude_fields, set(cx.Step.__dataclass_fields__))
        for name in ("new_sandbox", "start", "reply", "remove_sandbox", "Options"):
            self.assertTrue(callable(getattr(cx, name)), name)

    def test_reply_resumes_the_last_session_in_the_same_sandbox(self):
        cmd = cx.command("1", cx.Options(), resume=True)
        self.assertEqual(cmd[:4], ["exec", "resume", "--last", "--json"])
        self.assertEqual(cmd[-1], "-")  # the message goes on stdin, never through cmd.exe quoting


class Sandbox(unittest.TestCase):
    def test_skill_installed_where_codex_finds_project_skills(self):
        sbx = cx.new_sandbox({"stats.py": "x = 1\n"})
        try:
            self.assertTrue((sbx / ".agents" / "skills" / "improve" / "SKILL.md").exists())
            self.assertEqual(claude_session.skill_digest(sbx / cx.SKILL_SUBDIR), claude_session.skill_digest(cx.REPO))
            self.assertTrue((sbx / "stats.py").exists())
            home = cx.home_for(sbx)  # Henry's ~/.agents/skills/improve must be out of reach
            self.assertNotEqual(home.resolve(), Path.home().resolve())
            self.assertFalse((home / ".agents").exists())
        finally:
            shutil.rmtree(sbx.parent, ignore_errors=True)


class SandboxMode(unittest.TestCase):
    def test_commands_run_in_codex_workspace_write_sandbox(self):
        for resume in (False, True):
            cmd = cx.command("x", cx.Options(), resume=resume)
            self.assertIn('sandbox_mode="workspace-write"', cmd)
            self.assertNotIn("danger-full-access", " ".join(cmd))
            self.assertIn("sandbox_workspace_write.exclude_slash_tmp=true", cmd)
            self.assertIn("sandbox_workspace_write.exclude_tmpdir_env_var=true", cmd)
            self.assertIn("sandbox_workspace_write.network_access=false", cmd)



class OutputLines(unittest.TestCase):
    def test_a_message_with_a_unicode_line_separator_stays_one_event(self):
        # JSON may carry U+2028 unescaped inside a string; str.splitlines() would cut the event there.
        event = json.dumps({"type": "item.completed", "item": {"type": "agent_message", "text": "a\u2028b\x85c"}},
                           ensure_ascii=False)
        out = "\n".join([EVENTS[1], event, EVENTS[-1]]) + "\n"
        self.assertEqual(cx.parse_jsonl(cx.output_lines(out))["text"], "a\u2028b\x85c")


@unittest.skipUnless(sys.platform == "darwin", "Seatbelt is macOS only")
class LiveCodexCannotReadHenrysData(unittest.TestCase):
    """A live Codex session runs under a Seatbelt profile that denies reading ~/.claude/improve-data and
    ~/.claude/skills, the skills' symlinked folders included."""

    def setUp(self):
        self.home = Path(tempfile.mkdtemp(prefix="improve-home-")).resolve()
        self.addCleanup(shutil.rmtree, self.home, True)
        claude = self.home / ".claude"
        (claude / "improve-data").mkdir(parents=True)
        (claude / "improve-data" / "log.md").write_text("private", encoding="utf-8")
        (claude / "skills" / "mine").mkdir(parents=True)
        (claude / "skills" / "mine" / "SKILL.md").write_text("private", encoding="utf-8")
        elsewhere = self.home / "sources" / "linked"
        elsewhere.mkdir(parents=True)
        (elsewhere / "SKILL.md").write_text("private", encoding="utf-8")
        (claude / "skills" / "linked").symlink_to(elsewhere)
        (self.home / "open.txt").write_text("fine", encoding="utf-8")

    def cat(self, path):
        argv = cx.read_guard(["/bin/cat", str(path)], home=self.home)
        return subprocess.run(argv, capture_output=True, text=True)

    def test_data_and_skills_are_unreadable(self):
        for rel in (".claude/improve-data/log.md", ".claude/skills/mine/SKILL.md", ".claude/skills/linked/SKILL.md",
                    "sources/linked/SKILL.md"):
            with self.subTest(rel=rel):
                run = self.cat(self.home / rel)
                self.assertNotEqual(run.returncode, 0, run.stdout)
                self.assertNotIn("private", run.stdout)

    def test_other_files_stay_readable(self):
        self.assertEqual(self.cat(self.home / "open.txt").stdout, "fine")

    def test_the_driver_wraps_codex_in_the_guard(self):
        argv = cx.read_guard(["codex", "exec"], home=self.home)
        self.assertEqual(argv[0], "/usr/bin/sandbox-exec")
        self.assertEqual(argv[-2:], ["codex", "exec"])


if __name__ == "__main__":
    unittest.main()
