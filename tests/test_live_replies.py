"""Offline tests for the live reply runner's session options: no model is called."""

import unittest

import claude_session
import live_replies as lr


class ClaudeSessionsHaveNoShell(unittest.TestCase):
    def test_a_claude_reply_session_can_edit_the_sandbox_but_has_no_shell(self):
        opts = lr.case_options(claude_session, "claude-haiku-5-5")(plugin_dirs=["p"])
        cmd = claude_session.command(opts)
        self.assertEqual(cmd[cmd.index("--tools") + 1], "Read,Edit,Write,Glob,Grep,Skill")
        self.assertFalse(any(t.startswith(("Bash", "PowerShell")) for t in opts.allowed_tools))
        self.assertEqual((opts.model, opts.plugin_dirs), ("claude-haiku-5-5", ["p"]))


if __name__ == "__main__":
    unittest.main()
