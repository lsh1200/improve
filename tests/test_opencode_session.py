"""Offline tests for the OpenCode driver: no model is called.

The behaviour cases written for Claude Code must run unchanged on OpenCode, the free model must never see
the user's installed skills or instruction files, and a rate-limited call must be told apart from a real failure
so runners back off instead of scoring it.
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import claude_session
import drivers
import opencode_session as oc

SESSION = "ses_abc"


def ev(kind, part, **extra):
    return json.dumps({"type": kind, "sessionID": SESSION, "part": part, **extra})


EVENTS = [
    ev("step_start", {"type": "step-start"}),
    ev("tool_use", {"type": "tool", "tool": "read", "state": {"status": "completed",
       "input": {"path": "C:\\sbx\\project\\.claude\\skills\\improve\\SKILL.md"}, "output": "---\nname: improve"}}),
    ev("step_finish", {"type": "step-finish", "reason": "tool-calls", "cost": 0,
       "tokens": {"input": 100, "output": 10, "reasoning": 5, "cache": {"read": 1000, "write": 0}}}),
    ev("text", {"type": "text", "text": "Reading the skill."}),
    ev("tool_use", {"type": "tool", "tool": "shell", "state": {"status": "completed",
       "input": {"command": "python -m unittest"}, "output": "OK"}}),
    ev("text", {"type": "text", "text": "/improve · Just do it (4)"}),
    ev("step_finish", {"type": "step-finish", "reason": "stop", "cost": 0,
       "tokens": {"input": 50, "output": 20, "reasoning": 0, "cache": {"read": 2000, "write": 7}}}),
]


class ParseEvents(unittest.TestCase):
    def test_text_session_tool_calls_and_summed_tokens(self):
        p = oc.parse_events(EVENTS)
        self.assertEqual(p["text"], "/improve · Just do it (4)")
        self.assertEqual(p["all_text"], "Reading the skill.\n\n/improve · Just do it (4)")
        self.assertEqual(p["session_id"], SESSION)
        self.assertEqual([c["name"] for c in p["tool_calls"]], ["read", "shell"])
        self.assertEqual(p["tool_calls"][1]["input"], {"command": "python -m unittest"})
        self.assertEqual(p["usage"]["input_tokens"], 150)
        self.assertEqual(p["usage"]["cache_read_input_tokens"], 3000)
        self.assertEqual(p["usage"]["cache_creation_input_tokens"], 7)
        self.assertEqual(p["num_turns"], 2)
        self.assertFalse(p["is_error"])

    def test_turn_that_never_stopped_is_an_error(self):
        # A session cut off after a tool call has no final answer; it must not pass as a finished card.
        self.assertTrue(oc.parse_events(EVENTS[:3])["is_error"])

    def test_error_event_is_kept_and_rate_limits_are_recognised(self):
        err = json.dumps({"type": "error", "sessionID": SESSION,
                          "error": {"name": "APIError", "data": {"message": "Rate limit exceeded: free usage, retry later"}}})
        p = oc.parse_events(EVENTS[:1] + [err])
        self.assertTrue(p["is_error"])
        self.assertTrue(oc.is_rate_limited(p["errors"]))
        self.assertFalse(oc.is_rate_limited(["File not found: stats.py"]))

    def test_no_session_is_an_error(self):
        with self.assertRaises(RuntimeError):
            oc.parse_events(["not json", ""])


class SkillLoaded(unittest.TestCase):
    def test_read_of_the_sandbox_skill_or_the_skill_tool_counts(self):
        self.assertTrue(oc.loaded_improve(oc.parse_events(EVENTS)["tool_calls"]))
        self.assertTrue(oc.loaded_improve([{"name": "skill", "input": {"name": "improve"}}]))

    def test_other_skills_and_files_do_not(self):
        self.assertFalse(oc.loaded_improve([{"name": "skill", "input": {"name": "improve-writing"}},
                                            {"name": "read", "input": {"path": "stats.py"}}]))


class Command(unittest.TestCase):
    def test_private_server_json_auto_and_message_last(self):
        cmd = oc.command("/improve a\nb", oc.Options(model="opencode/x-free"))
        self.assertEqual(cmd[:3], ["run", "--standalone", "--format"])
        self.assertIn("--auto", cmd)
        self.assertEqual(cmd[cmd.index("--model") + 1], "opencode/x-free")
        self.assertEqual(cmd[-1], "/improve a\nb")  # whole, newlines and all (opencode.exe, not the .cmd shim)

    def test_reply_continues_the_same_session(self):
        cmd = oc.command("1", oc.Options(), session=SESSION)
        self.assertEqual(cmd[cmd.index("--session") + 1], SESSION)

    def test_environment_keeps_opencode_away_from_henrys_files(self):
        sbx = Path(tempfile.gettempdir()) / "x" / "project"
        env = oc.environment(sbx)
        home = str(oc.home_for(sbx))
        for key in ("OPENCODE_TEST_HOME", "HOME", "USERPROFILE"):
            self.assertEqual(env[key], home)
        self.assertTrue(env["XDG_CONFIG_HOME"].startswith(home))
        perms = json.loads(env["OPENCODE_CONFIG_CONTENT"])["permission"]
        self.assertEqual(perms["external_directory"], "deny")
        # external_directory does not cover the shell: commands naming the profile are denied by pattern.
        fwd = str(Path.home()).replace("\\", "/")
        self.assertEqual(perms["shell"][f"*{fwd}*"], "deny")
        self.assertEqual(perms["shell"]["*"], "allow")
        if os.name != "nt":  # the Git Bash spelling is Windows-only; on macOS it came out as `//sers/henry`
            self.assertEqual(set(perms["shell"]) - {"*"}, {f"*{str(Path.home())}*", f"*{str(Path.home()).lower()}*"})
        self.assertNotIn("OPENCODE_SERVER_PASSWORD", env)


class ProviderFile(unittest.TestCase):
    def test_only_the_provider_block_of_the_named_file_is_used(self):
        import tempfile
        from unittest import mock
        with tempfile.TemporaryDirectory() as d:
            cfg = Path(d) / "opencode.json"
            cfg.write_text(json.dumps({"model": "x/y", "permission": {"bash": "allow", "external_directory": "allow"},
                                       "provider": {"local": {"options": {"baseURL": "http://127.0.0.1:1/v1"}}}}),
                           encoding="utf-8")
            with mock.patch.dict(os.environ, {"IMPROVE_OPENCODE_PROVIDERS": str(cfg)}):
                sent = json.loads(oc.environment(Path(d) / "project")["OPENCODE_CONFIG_CONTENT"])
        self.assertEqual(sent["provider"], {"local": {"options": {"baseURL": "http://127.0.0.1:1/v1"}}})
        self.assertEqual(sent["permission"], oc.permissions()["permission"])
        self.assertNotIn("model", sent)

    def test_a_provider_block_holding_a_credential_is_refused(self):
        import tempfile
        from unittest import mock
        for extra in ({"apiKey": "sk-x"}, {"headers": {"X": "y"}}, {"nested": [{"access_token": "t"}]}):
            with tempfile.TemporaryDirectory() as d:
                cfg = Path(d) / "opencode.json"
                cfg.write_text(json.dumps({"provider": {"p": {"options": {"baseURL": "http://127.0.0.1:1/v1", **extra}}}}),
                               encoding="utf-8")
                with mock.patch.dict(os.environ, {"IMPROVE_OPENCODE_PROVIDERS": str(cfg)}):
                    with self.assertRaises(RuntimeError):
                        oc.environment(Path(d) / "project")

    def test_only_a_plain_endpoint_on_this_machine_is_accepted(self):
        import tempfile
        from unittest import mock
        bad = ["http://127.0.0.1:1/v1?subscription-key=abc", "http://user:pw@127.0.0.1:1/v1", "https://example.com/v1",
               "http://127.0.0.1:1/v1#abc", "file:///etc/passwd", ""]
        for url in bad + ["http://localhost:8089/v1"]:
            with tempfile.TemporaryDirectory() as d:
                cfg = Path(d) / "opencode.json"
                cfg.write_text(json.dumps({"provider": {"p": {"options": {"baseURL": url}}}}), encoding="utf-8")
                with mock.patch.dict(os.environ, {"IMPROVE_OPENCODE_PROVIDERS": str(cfg)}):
                    if url in bad:
                        with self.assertRaises(RuntimeError, msg=url):
                            oc.environment(Path(d) / "project")
                    else:
                        self.assertIn("localhost:8089", oc.environment(Path(d) / "project")["OPENCODE_CONFIG_CONTENT"])
        with tempfile.TemporaryDirectory() as d:  # an option beside baseURL is refused too
            cfg = Path(d) / "opencode.json"
            cfg.write_text(json.dumps({"provider": {"p": {"options": {"baseURL": "http://127.0.0.1:1/v1", "extra": "abc"}}}}),
                           encoding="utf-8")
            with mock.patch.dict(os.environ, {"IMPROVE_OPENCODE_PROVIDERS": str(cfg)}):
                with self.assertRaises(RuntimeError):
                    oc.environment(Path(d) / "project")

    def test_no_field_outside_the_allowlist_reaches_the_session(self):
        import tempfile
        from unittest import mock
        good = {"npm": "@ai-sdk/openai-compatible", "name": "Local", "options": {"baseURL": "http://127.0.0.1:1/v1"},
                "models": {"m": {"id": "org/Model:Q4", "name": "M (local)", "limit": {"context": 8, "output": 4},
                                 "tool_call": True, "reasoning": True}}}
        bad = [{**good, "api": "https://gw.example/v1?subscription-key=SECRETVALUE"},
               {**good, "env": ["SECRETVALUE"]},
               {**good, "name": "https://x.example/?k=SECRETVALUE"},
               {**good, "models": {"m": {"id": "x", "api": {"url": "http://h/?k=SECRETVALUE"}}}},
               {**good, "models": {"m": {"id": "http://h/?k=SECRETVALUE"}}},
               {**good, "models": {"m": {"limit": {"context": "SECRETVALUE"}}}}]
        for provider in bad + [good]:
            with tempfile.TemporaryDirectory() as d:
                cfg = Path(d) / "opencode.json"
                cfg.write_text(json.dumps({"provider": {"p": provider}}), encoding="utf-8")
                with mock.patch.dict(os.environ, {"IMPROVE_OPENCODE_PROVIDERS": str(cfg)}):
                    if provider is good:
                        sent = json.loads(oc.environment(Path(d) / "project")["OPENCODE_CONFIG_CONTENT"])
                        self.assertEqual(sent["provider"], {"p": good})
                    else:
                        with self.assertRaises(RuntimeError, msg=str(provider)):
                            oc.environment(Path(d) / "project")

    def test_without_the_variable_no_provider_is_added(self):
        from unittest import mock
        with mock.patch.dict(os.environ):
            os.environ.pop("IMPROVE_OPENCODE_PROVIDERS", None)
            sent = json.loads(oc.environment(Path("/nonexistent/project"))["OPENCODE_CONFIG_CONTENT"])
        self.assertNotIn("provider", sent)


class Sandbox(unittest.TestCase):
    def test_reply_cases_can_start_with_an_empty_project(self):
        sbx = oc.new_sandbox()
        self.addCleanup(oc.remove_sandbox, sbx)
        self.assertEqual(subprocess.check_output(['git', 'ls-tree', '--name-only', 'HEAD'], cwd=sbx), b'')

    def test_skill_installed_and_no_foreign_context_above(self):
        root = Path(tempfile.mkdtemp(prefix="oc-test-", dir=oc.sandbox_root() if oc.sandbox_root().exists() else None))
        try:
            if oc.foreign_context(root / "p"):
                self.skipTest(f"{root} has skills above it; set IMPROVE_SANDBOX_ROOT")
            sbx = oc.new_sandbox({"stats.py": "x = 1\n"}, parent=root)
            self.assertEqual(claude_session.skill_digest(sbx / oc.SKILL_SUBDIR), claude_session.skill_digest(oc.REPO))
            self.assertEqual(oc.foreign_context(sbx), [])
            self.assertFalse(any(oc.home_for(sbx).iterdir()))
        finally:
            shutil.rmtree(root, ignore_errors=True)

    def test_refuses_a_root_with_skills_above_it(self):
        # OpenCode walks up from the project: a sandbox under a folder holding .claude/skills would load those.
        root = Path(tempfile.mkdtemp(prefix="oc-test-"))
        try:
            (root / ".claude" / "skills" / "improve").mkdir(parents=True)
            with self.assertRaises(RuntimeError):
                oc.new_sandbox({}, parent=root / "inner")
            self.assertFalse(list((root / "inner").glob("improve-oc-*")))
        finally:
            shutil.rmtree(root, ignore_errors=True)


class OutsideHome(unittest.TestCase):
    """OpenCode reads skills and instruction files from every folder above the project, so no sandbox may sit in
    the user's home, and on macOS nothing the session runs may read it."""

    def test_default_root_is_outside_home(self):
        with mock.patch.dict(os.environ, {"IMPROVE_SANDBOX_ROOT": ""}):
            self.assertFalse(oc.under_home(oc.sandbox_root()))

    def test_temp_folder_inside_home_falls_back_outside(self):
        with mock.patch.dict(os.environ, {"IMPROVE_SANDBOX_ROOT": ""}), \
                mock.patch.object(oc.tempfile, "gettempdir", return_value=str(Path.home() / "tmp")):
            self.assertFalse(oc.under_home(oc.sandbox_root()))

    def test_refuses_a_root_under_home_even_without_skills_there(self):
        fake_home = Path(tempfile.mkdtemp(prefix="oc-home-"))
        try:
            with mock.patch.object(oc.Path, "home", return_value=fake_home):
                self.assertEqual(oc.foreign_context(fake_home / "inner" / "p"), [])
                with self.assertRaises(RuntimeError):
                    oc.new_sandbox({}, parent=fake_home / "inner")
            self.assertFalse(list((fake_home / "inner").glob("improve-oc-*")))
        finally:
            shutil.rmtree(fake_home, ignore_errors=True)

    def fake_home(self):
        home = Path(tempfile.mkdtemp(prefix="oc-home-")).resolve()
        self.addCleanup(shutil.rmtree, home, True)
        return home

    def test_an_alias_of_home_is_refused_before_anything_is_created(self):
        # A symlink and a different letter case reach the same folder; the reviewer's probe got as far as creating
        # the project through one of them.
        home = self.fake_home()
        link = Path(tempfile.mkdtemp(prefix="oc-link-")) / "home-link"
        self.addCleanup(shutil.rmtree, link.parent, True)
        link.symlink_to(home)
        aliases = [link]
        upper = Path(str(home.parent) + "/" + home.name.upper())
        if upper.exists():  # case-insensitive disk, as on macOS
            aliases.append(upper)
        with mock.patch.object(oc.Path, "home", return_value=home):
            for alias in aliases:
                with self.assertRaises(RuntimeError, msg=str(alias)):
                    oc.new_sandbox({}, parent=alias / "inner")
        self.assertEqual(list(home.iterdir()), [])

    def test_a_symlink_followed_by_dotdot_reaches_home(self):
        # <outside>/link -> <home>/sub, so <outside>/link/../p is <home>/p; collapsing `..` in the text first
        # gives <outside>/p, outside the home.
        home = self.fake_home()
        (home / "sub").mkdir()
        outside = Path(tempfile.mkdtemp(prefix="oc-out-")).resolve()
        self.addCleanup(shutil.rmtree, outside, True)
        (outside / "link").symlink_to(home / "sub")
        sneaky = Path(str(outside / "link") + "/../p")
        with mock.patch.object(oc.Path, "home", return_value=home):
            self.assertTrue(oc.under_home(sneaky))
            self.assertTrue(oc.under_home(str(outside / "link") + "/../p/deeper/not-yet"))
            self.assertFalse(oc.under_home(outside / "p"))
            with self.assertRaises(RuntimeError):
                oc.new_sandbox({}, parent=sneaky)
        self.assertFalse((home / "p").exists())

    @unittest.skipUnless(sys.platform == "darwin", "firmlinks are macOS only")
    def test_the_data_volume_spelling_of_home_counts_as_home(self):
        self.assertTrue(oc.under_home("/System/Volumes/Data" + str(Path.home().resolve()) + "/sbx"))
        self.assertFalse(oc.under_home(oc.sandbox_root()))

    def test_every_turn_refuses_a_sandbox_inside_home(self):
        home = self.fake_home()
        project = home / "p"
        shutil.copytree(oc.REPO / "references", project / oc.SKILL_SUBDIR / "references")
        shutil.copy2(oc.REPO / "SKILL.md", project / oc.SKILL_SUBDIR / "SKILL.md")
        upper = Path(str(home.parent) + "/" + home.name.upper()) / "p"
        spelled = upper if upper.exists() else project
        with mock.patch.object(oc.Path, "home", return_value=home), \
                mock.patch.object(oc.subprocess, "run") as run:
            with self.assertRaisesRegex(RuntimeError, "a turn"):
                oc.start("/improve hi", spelled)
            previous = mock.Mock(sandbox=spelled, options=oc.Options(), session_id=SESSION)
            with self.assertRaisesRegex(RuntimeError, "a turn"):
                oc.reply(previous, "1")
        run.assert_not_called()

    @unittest.skipUnless(sys.platform == "darwin", "Seatbelt is macOS only")
    def test_start_and_reply_run_opencode_inside_seatbelt(self):
        sbx = oc.new_sandbox({"a.txt": "x\n"})
        self.addCleanup(oc.remove_sandbox, sbx)
        started = []

        def run(confinement, argv, **kwargs):
            started.append(confinement.argv(argv))
            return subprocess.CompletedProcess(argv, 0, stdout="\n".join(EVENTS), stderr="")
        with mock.patch.dict(os.environ, {"OPENCODE_BIN": "/usr/local/bin/opencode"}), \
                mock.patch.object(oc.Confinement, "run", run):
            first = oc.start("hello", sbx, oc.Options(expand_skill=False))
            oc.reply(first, "1")
        self.assertEqual(len(started), 2)
        for argv in started:
            self.assertEqual(argv[:2], ["/usr/bin/sandbox-exec", "-p"])
            self.assertIn(f'(deny file-read* file-write* (subpath "{Path.home().resolve()}"))', argv[2])
            self.assertEqual(argv[3], "/usr/local/bin/opencode")

    def test_a_timed_out_turn_still_saves_what_it_printed(self):
        # Seen 2026-12-10 on local Qwen4: both measure sessions hit the 900 s limit and their transcripts were lost,
        # so the runner had nothing to judge although one session had fixed the bug.
        sbx = oc.new_sandbox({"a.txt": "x\n"})
        self.addCleanup(oc.remove_sandbox, sbx)
        saved = []

        def run(confinement, argv, **kwargs):
            raise subprocess.TimeoutExpired(argv, 5, output="\n".join(EVENTS[:1]))
        with mock.patch.dict(os.environ, {"OPENCODE_BIN": "/usr/local/bin/opencode"}), \
                mock.patch.object(oc.Confinement, "run", run):
            with self.assertRaises(subprocess.TimeoutExpired):
                oc.start("hello", sbx, oc.Options(expand_skill=False, transcript=saved.append))
        self.assertEqual(saved, [EVENTS[0]])

    def test_bash_and_opencode_resolve(self):
        self.assertTrue(Path(oc.bash()).is_file() or shutil.which(oc.bash()))
        if shutil.which("opencode") or os.environ.get("OPENCODE_BIN"):
            self.assertTrue(Path(oc.opencode_exe()).is_file())

    def test_seatbelt_profile_closes_home_and_opens_only_the_binarys_folder(self):
        home = Path(tempfile.gettempdir()).resolve() / "fake-home"
        profile = oc.seatbelt_profile(home / ".opencode" / "bin" / "opencode", home=home)
        self.assertIn(f'(deny file-read* file-write* (subpath "{home}"))', profile)
        self.assertIn(f'(allow file-read* (subpath "{home / ".opencode" / "bin"}"))', profile)
        self.assertNotIn("allow file-read", oc.seatbelt_profile("/usr/local/bin/opencode", home=home))

    @unittest.skipUnless(sys.platform == "darwin", "Seatbelt is macOS only")
    def test_on_macos_a_command_under_the_launcher_cannot_read_home_by_any_spelling(self):
        self.assertEqual(oc.launcher("/bin/cat")[:2], ["/usr/bin/sandbox-exec", "-p"])
        readme = oc.REPO / "README.md"  # this checkout sits in the user's home
        self.assertTrue(oc.under_home(readme))
        outside = Path(tempfile.mkdtemp(prefix="oc-seatbelt-"))
        try:
            (outside / "f.txt").write_text("ok", encoding="utf-8")
            for path in (str(readme), str(readme).upper(), str(Path.home()) + "/./" + str(readme.relative_to(Path.home()))):
                proc = subprocess.run(oc.launcher("/bin/cat")[:-1] + ["/bin/sh", "-c", f'cat "{path}"'],
                                      capture_output=True, text=True)
                self.assertNotEqual(proc.returncode, 0, path)
                self.assertIn("Operation not permitted", proc.stderr)
            proc = subprocess.run(oc.launcher("/bin/cat") + [str(outside / "f.txt")], capture_output=True, text=True)
            self.assertEqual(proc.stdout, "ok")
        finally:
            shutil.rmtree(outside, ignore_errors=True)


class SlashExpansion(unittest.TestCase):
    # Synthetic expansion must preserve the argument text. Only native tests exercise host parsing.
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="oc-test-", dir=oc.sandbox_root() if oc.sandbox_root().exists() else None))
        self.sbx = self.root / "project"
        (self.sbx / oc.SKILL_SUBDIR).mkdir(parents=True)
        (self.sbx / oc.SKILL_SUBDIR / "SKILL.md").write_bytes(b"---\r\nname: improve\r\n---\r\nRewrite the prompt.\r\n")

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)

    def test_slash_message_becomes_skill_body_then_arguments(self):
        sent, expanded = oc.expand_skill("/improve fix this:\n\nline 2", self.sbx)
        self.assertTrue(expanded)
        self.assertNotIn("name: improve", sent)
        self.assertIn("Rewrite the prompt.", sent)
        self.assertTrue(sent.endswith("ARGUMENTS: fix this:\n\nline 2"))

    def test_preserve_control_spelling_and_position(self):
        for args in ('!go task', r'\!go task', '"!go" task', 'task !go', 'notes:\n!go task',
                     '!go !inv test task', '!inventory !go test task'):
            with self.subTest(args=args):
                sent, expanded = oc.expand_skill('/improve ' + args, self.sbx)
                self.assertTrue(expanded)
                self.assertEqual(sent.split('ARGUMENTS: ', 1)[1], args)

    def test_in_place_arguments_are_verbatim_and_never_expanded_twice(self):
        (self.sbx / oc.SKILL_SUBDIR / "SKILL.md").write_text(
            "Before\nARGUMENTS: $ARGUMENTS\nAfter", encoding="utf8")
        for args in ('--go draft', r'\!go task', '"--go" task', 'notes:\n!go $ARGUMENTS', ''):
            with self.subTest(args=args):
                sent, expanded = oc.expand_skill('/improve ' + args, self.sbx)
                self.assertTrue(expanded)
                self.assertEqual(sent.split('\n\n', 1)[1], 'Before\nARGUMENTS: ' + args + '\nAfter')

    def test_replies_and_other_text_go_as_they_are(self):
        self.assertEqual(oc.expand_skill("1", self.sbx), ("1", False))
        self.assertEqual(oc.expand_skill("/improvement ideas", self.sbx), ("/improvement ideas", False))


class CaseScaffold(unittest.TestCase):
    # still-slow's history must show only the user's first try, so the driver's skill copy must stay out of git.
    def test_scaffold_history_is_kept_and_the_skill_stays_out_of_git(self):
        root = Path(tempfile.mkdtemp(prefix="oc-test-", dir=oc.sandbox_root() if oc.sandbox_root().exists() else None))
        try:
            if oc.foreign_context(root / "p"):
                self.skipTest(f"{root} has skills above it; set IMPROVE_SANDBOX_ROOT")
            sbx = oc.new_sandbox(parent=root, scaffold=oc.REPO / "evals" / "quality" / "still-slow" / "raw" / "scaffold.sh")
            git = lambda *a: subprocess.run(["git", *a], cwd=sbx, capture_output=True, text=True).stdout
            self.assertEqual(git("status", "--short").strip(), "")
            self.assertEqual(len(git("log", "--oneline").splitlines()), 2)
            self.assertTrue((sbx / oc.SKILL_SUBDIR / "SKILL.md").exists())
        finally:
            shutil.rmtree(root, ignore_errors=True)

    def test_folders_a_case_planted_beside_the_project_can_be_opened(self):
        perms = oc.permissions([Path("C:/sbx/improve-oc-1/qs-skills")])["permission"]["external_directory"]
        self.assertEqual(perms["*"], "deny")
        self.assertEqual(perms["C:/sbx/improve-oc-1/qs-skills/*"], "allow")


class SameInterfaceAsClaude(unittest.TestCase):
    def test_step_has_every_field_a_behaviour_case_reads(self):
        claude_fields = set(claude_session.Step.__dataclass_fields__) - {"duration_api_ms", "permission_denials", "skills"}
        self.assertLessEqual(claude_fields, set(oc.Step.__dataclass_fields__))
        for name in ("new_sandbox", "start", "reply", "remove_sandbox", "Options"):
            self.assertTrue(callable(getattr(oc, name)), name)


class Backoff(unittest.TestCase):
    def test_rate_limited_calls_are_retried_with_growing_waits(self):
        calls, waits = [], []

        def flaky():
            calls.append(1)
            if len(calls) < 3:
                raise oc.RateLimited("429")
            return "card"
        self.assertEqual(drivers.with_backoff(oc, flaky, sleep=waits.append), "card")
        self.assertEqual(waits, [30, 60])

    def test_other_failures_are_not_retried(self):
        calls = []

        def broken():
            calls.append(1)
            raise RuntimeError("no session")
        with self.assertRaises(RuntimeError):
            drivers.with_backoff(oc, broken, sleep=lambda s: None)
        self.assertEqual(len(calls), 1)

    def test_a_rate_limit_holds_every_caller_sharing_the_gate(self):
        now = [0.0]
        gate = drivers.Gate(clock=lambda: now[0])
        gate.pause(30)
        slept = []
        gate.wait(slept.append)  # another thread about to start a session waits out the same pause
        self.assertEqual(slept, [30])

    def test_opencode_is_the_default(self):
        self.assertIs(drivers.load(), oc)



class OutputLines(unittest.TestCase):
    def test_an_event_with_a_unicode_line_separator_stays_one_line(self):
        line = json.dumps({"type": "text", "part": {"text": "a\u2028b"}}, ensure_ascii=False)
        self.assertEqual(oc.output_lines(line + "\n" + line), [line, line])


if __name__ == "__main__":
    unittest.main()
