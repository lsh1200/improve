"""Offline tests for the terminal driver: no model is called.

The time and token numbers in the final report come from parse_stream, and the claim
that a session ran this repo's skill rests on new_sandbox and skill_digest.
"""

import json
import os
import shutil
import sys
import tempfile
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

    def test_missing_result_is_an_error(self):
        # A run cut off before its result event has no time or token numbers to report.
        with self.assertRaises(RuntimeError):
            cs.parse_stream(STREAM[:-1])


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


if __name__ == "__main__":
    unittest.main()
