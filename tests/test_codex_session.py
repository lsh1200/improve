"""Offline tests for the Codex driver: no model is called.

A behaviour case written for the Claude Code driver must run unchanged on Codex, so the Codex
Step must carry the same fields from Codex's own JSONL, and a reply must go to the same thread.
"""

import json
import shutil
import os
import tempfile
import types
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


class LiveCodexRefusesWhileHenrysDataExists(unittest.TestCase):
    """Codex's sandbox does not confine reads, so no live session starts while ~/.claude/improve-data or
    ~/.claude/skills exists."""

    def setUp(self):
        self.home = Path(tempfile.mkdtemp(prefix="improve-home-"))
        self.addCleanup(shutil.rmtree, self.home, True)
        (self.home / ".claude").mkdir()

    def test_refuses_with_improve_data(self):
        (self.home / ".claude" / "improve-data").mkdir()
        with self.assertRaisesRegex(RuntimeError, "improve-data"):
            cx.refuse_private_data(self.home)

    def test_refuses_with_skills_even_as_a_symlink(self):
        (self.home / ".claude" / "skills").symlink_to(self.home / "nowhere")
        with self.assertRaisesRegex(RuntimeError, "skills"):
            cx.refuse_private_data(self.home)

    def test_starts_without_either(self):
        cx.refuse_private_data(self.home)

    def test_run_refuses_before_starting_codex(self):
        calls = []
        saved_run, saved_refuse = cx.subprocess.run, cx.refuse_private_data
        cx.subprocess.run = lambda *a, **k: calls.append(a)
        cx.refuse_private_data = lambda home=None: saved_refuse(self.home)
        self.addCleanup(setattr, cx.subprocess, "run", saved_run)
        self.addCleanup(setattr, cx, "refuse_private_data", saved_refuse)
        (self.home / ".claude" / "improve-data").mkdir()
        with self.assertRaises(RuntimeError):
            cx._run("hi", self.home, None)
        self.assertEqual(calls, [])

    def test_deny_read_profile_names_both_folders(self):
        args = " ".join(cx.deny_read_args(self.home))
        self.assertIn('default_permissions="improve_eval"', args)
        for name in ("improve-data", "skills"):
            self.assertIn(f'"{self.home / ".claude" / name}/**"="none"', args)

    def test_the_flag_runs_with_the_profile_instead_of_refusing(self):
        calls = []
        saved_run, saved_refuse = cx.subprocess.run, cx.refuse_private_data
        cx.subprocess.run = lambda argv, **k: calls.append(argv) or types.SimpleNamespace(stdout="", returncode=1, stderr="")
        cx.refuse_private_data = lambda home=None: saved_refuse(self.home)
        self.addCleanup(setattr, cx.subprocess, "run", saved_run)
        self.addCleanup(setattr, cx, "refuse_private_data", saved_refuse)
        self.addCleanup(os.environ.pop, cx.DENY_READ_FLAG, None)
        os.environ[cx.DENY_READ_FLAG] = "1"
        (self.home / ".claude" / "improve-data").mkdir()
        saved_digest = cx.skill_digest
        cx.skill_digest = lambda p: "same"
        self.addCleanup(setattr, cx, "skill_digest", saved_digest)
        with self.assertRaises(RuntimeError):  # the fake codex printed nothing
            cx._run("hi", self.home, types.SimpleNamespace(model="m", effort="low", timeout_s=5))
        self.assertEqual(len(calls), 1)
        self.assertIn('default_permissions="improve_eval"', calls[0])
        self.assertEqual(calls[0][-1], "-")


if __name__ == "__main__":
    unittest.main()
