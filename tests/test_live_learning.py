"""Offline tests for the learning cases (tests/live_learning.py), the seeded logs and the learning lines of SKILL.md.

Each case runs against a scripted stand-in agent that does what SKILL.md's Learning section says, on the real data
folder: it reads the log, defaults.md, declined.md and inventory.md for every card, writes a staging file and runs
scripts/log_run.py on `4`, and appends the proposed line on `5`. The well-behaved agent passes every case; each
fault (a proposal after the first edit, none after the second, one offered again after a skip, a `5` that saves
nothing, a card that ignores a default or a hand edit, an entry in the wrong format, a run not logged, a repeated
complaint not sent to shape 7) fails the check written for it.
"""

import json
import re
import os
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import live_learning as ll  # noqa: E402
import test_live_inventory as tli  # noqa: E402

seed, inv, log_run = ll.seed, ll.inv, ll.log_run
SCRIPT = ll.REPO / "scripts" / "log_run.py"
DEFAULT_LINE = "Leave every change uncommitted, for me to review the diff first."
COST_ENTRY_TASK = "monthly site cost report from a cost schedule CSV"


class Agent:
    """A scripted session that follows SKILL.md's Learning section; `faults` switch single behaviours off."""

    def __init__(self, *faults):
        self.faults = set(faults)
        self.sessions = {}      # sandbox -> the card on screen: prompt, proposal, replies
        self.cached = None      # defaults remembered from the first card (the stale_defaults fault)

    # reading the data folder
    @staticmethod
    def read(data, name):
        p = data / name
        return p.read_text(encoding="utf-8") if p.exists() else ""

    def defaults(self, data):
        lines = [l[2:] for l in self.read(data, "defaults.md").splitlines() if l.startswith("- ")]
        if "stale_defaults" in self.faults:
            self.cached = self.cached or lines  # the defaults as first seen, never read again
            return self.cached
        return [] if "ignore_defaults" in self.faults else lines

    def proposal(self, data, prompt, skill_named):
        runs = [json.loads(l) for l in self.read(data, log_run.LOG).splitlines()][-30:]
        covered = " ".join([self.read(data, "defaults.md"), self.read(data, inv.INVENTORY_FILE)]
                           + ([] if "ignore_declined" in self.faults else [self.read(data, log_run.DECLINED)])
                           + [r["proposal"]["text"] for r in runs if r.get("proposal")
                              and "ignore_declined" not in self.faults])
        need = 1 if "propose_on_first" in self.faults else 2
        edits = [r for r in runs if any(ll.has(seed.COMMIT_WORDS, x) for x in r["replies"])]
        if len(edits) >= need and not ll.has(seed.COMMIT_WORDS, covered) and "no_proposal" not in self.faults:
            return {"kind": "default", "text": ll.DEFAULT_PROPOSAL + DEFAULT_LINE}
        if skill_named and any(skill_named in r["prompt"] for r in runs) and skill_named not in covered:
            arrow = " - " if "bad_entry" in self.faults else " → "
            entry = f"{COST_ENTRY_TASK}{arrow}{skill_named} · saved path: {data.parent}/.claude/skills/{skill_named}"
            return {"kind": "inventory", "text": ll.INVENTORY_PROPOSAL + entry}
        return None

    # the card
    def card(self, sandbox, prompt, proposal):
        """A card that passes ticket 18's checker: the five skeleton parts, the fix-it sentences on code work, and
        the owner sentence on the Bold of code work in shape 4."""
        data = sandbox / ".improve-data"
        runs = [json.loads(l) for l in self.read(data, log_run.LOG).splitlines()][-30:]
        repeat = any("pytest" in r["prompt"] for r in runs) and "pytest" in prompt
        read_only = "dont change anything" in prompt
        shape = 7 if ("always_7" in self.faults or (repeat and "no_shape_7" not in self.faults)) else \
            3 if read_only else 4
        name = {7: "Make the mistake impossible", 3: "Look, don't touch", 4: "Just do it"}[shape]
        named = "site-cost-summary" if "site-cost-summary" in prompt else None
        code = not read_only and not named
        skill = f"{named} (your prompt)" if named else "none, improve writes the prompt (built-in)"
        defaults = self.defaults(data)
        followed = f" {ll.FOLLOWED} {'; '.join(defaults)}" if defaults else ""
        out = [f"/improve · {name} ({shape}) · runner-up: none · Skill: {skill}", "",
               f"Why: a task with one deliverable. Assumed: nothing. Looked up: csvsummary/cli.py.{followed}", "",
               "You want: the change made and checked.", "", "Rewrite",
               f"> Goal: {prompt}.",
               "> Known: csvsummary/cli.py parses the arguments and report.py prints the summary.",
               f"> Constraints: the other output stays as it is. {' '.join(defaults)}"]
        if code:
            out += ["> Reproduce the problem first, then fix it where it first went wrong, not where it showed up. "
                    "Don't hide it with a guard, retry or catch unless that state is legitimately possible. Fix every "
                    "place with the same fault, restructure as much as a proper fix needs, and list anything beyond "
                    "that as a follow-up. Add a test that fails before and passes after."]
        out += ["> Done means: `python -m unittest discover -s tests` passes and the new output is shown.",
                "> Proof to show: the command's output.", "", "Bold"]
        if shape == 3:  # Look, don't touch: read only, so its Bold proves the cause in a scratch copy
            out += ["> Goal: the cause is proven, and every place it shows up is known.",
                    "> Ambition: depth and certainty: the first place seen → a reproduction, plus every place.",
                    "> Done means: in a scratch copy outside the project, the output changes with the cause changed, "
                    "and a search lists each place at file and line."]
        else:
            out += ["> Goal: the change holds on every input it takes.",
                    "> Ambition: scope: the one run in Done means → 20 generated inputs."]
            if code and shape == 4:
                out += ["> You are the owner and long-term maintainer of this codebase, and its design is up to you. "
                        "Report the full diff."]
            out += ["> Done means: a test checks the change on the 20 generated inputs against a reference answer."]
        out.append("")
        two = "2 Run bold · "
        if proposal:
            out += [proposal["text"], "",
                    f"Reply: 1 Run · {two}3 Edit · 4 Cancel · 5 Save the proposal · or type a change"]
        else:
            out.append(f"Reply: 1 Run · {two}3 Edit · 4 Cancel · or type a change")
        return "\n".join(out)

    def log(self, sandbox, state, ran):
        if "no_log" in self.faults:
            return
        rec = {"prompt": state["prompt"], "shapes": [4], "skills": ["none"], "replies": state["replies"], "ran": ran}
        if state["shown"]:
            rec["proposal"] = {**state["shown"], "outcome": "saved" if "5" in state["replies"] else "declined"}
        staging = sandbox / ".improve-data" / f"run-{len(self.sessions):04d}{turn_id(state):04d}.json"
        staging.write_text(json.dumps(rec), encoding="utf-8")
        env = {**os.environ, "IMPROVE_DATA_DIR": str(sandbox / ".improve-data")}  # as the session's own environment
        subprocess.run([sys.executable, str(SCRIPT), str(staging)], check=True, capture_output=True, env=env)

    def __call__(self, message, sandbox, turn):
        data = sandbox / ".improve-data"
        if message.startswith("/improve "):
            prompt = message[len("/improve "):]
            named = "site-cost-summary" if "site-cost-summary" in prompt else None
            shown = self.proposal(data, prompt, named)
            text = self.card(sandbox, prompt, shown)
            self.sessions[sandbox] = {"prompt": prompt, "shown": shown, "replies": [], "card": text}
            return text, [{"name": "read", "input": {}}]
        state = self.sessions[sandbox]
        state["replies"].append(message)
        if message == "5":
            line = state["shown"]["text"].split(": ", 2)[2]
            target = data / ("defaults.md" if state["shown"]["kind"] == "default" else inv.INVENTORY_FILE)
            if "no_save" not in self.faults:
                with open(target, "a", encoding="utf-8") as f:
                    f.write(f"- {line}\n")
            return f"Saved: {line} ({target})\n\n" + self.card(sandbox, state["prompt"], None), [{"name": "write"}]
        if message == "4":
            self.log(sandbox, state, None)
            return ll.CANCELLED, []
        if message == "1":
            rewrite = ll.li.section(state["card"], "Rewrite")
            ran = "something else" if "ran_wrong" in self.faults else rewrite
            if "ran_part" in self.faults:  # the first 200 characters, which a prefix check would take for the rewrite
                ran = rewrite[:200]
            if "ran_more" in self.faults:
                ran = rewrite + "\n\nAlso run the whole test suite."
            if "ran_rewrapped" in self.faults:  # the same text wrapped differently still counts as the rewrite
                ran = rewrite.replace(" ", "\n", 3)
            self.log(sandbox, state, ran)
            return "It is median() in stats.py.\n\nDone means check\n- met: named — read stats.py", []
        # any other text revises the card; the declined proposal stays gone
        keep = state["shown"] if "repropose_on_revision" in self.faults else None
        state["card"] = self.card(sandbox, state["prompt"] + " (" + message + ")", keep)
        return state["card"], []


def turn_id(state):
    return len(state["replies"])


def run(name, *faults):
    d = tli.fake_driver(Agent(*faults))
    try:
        return ll.li.run_case(name, d, tli.FakeOptions(), cases=ll.CASES, case_class=ll.LearningCase)
    finally:
        d.cleanup()


failed = tli.failed


class GoodAgentPasses(unittest.TestCase):
    def test_every_case(self):
        for name in ll.CASES:
            with self.subTest(name):
                c = run(name)
                self.assertEqual(failed(c), [], name)
                self.assertTrue(c.passed)

    def test_the_turns_are_the_ones_the_docstring_counts(self):
        sessions = {"edit-once": (1, 1), "edit-twice-skip": (2, 4), "edit-twice-save": (2, 4),
                    "inventory-proposal": (1, 3), "complaint-repeat": (1, 1), "complaint-control": (1, 1),
                    "executes-and-logs": (1, 2)}
        self.assertEqual(set(sessions), set(ll.CASES))
        for name, (n_sessions, n_turns) in sessions.items():
            c = run(name)
            self.assertEqual(len(c.steps), n_turns, name)
            self.assertEqual(sum(s.message.startswith("/improve ") for s in c.steps), n_sessions, name)
        self.assertIn(f"Total: {sum(s for s, _ in sessions.values())} sessions and "
                      f"{sum(t for _, t in sessions.values())} turns per run", ll.__doc__)

    def test_only_executes_and_logs_runs_a_rewrite_and_its_prompt_reads_only(self):
        for name in ll.CASES:
            replies = [s.message for s in run(name).steps if not s.message.startswith("/improve ")]
            allowed = {"4", "5", ll.REVISION} | ({"1"} if name == "executes-and-logs" else set())
            self.assertTrue(set(replies) <= allowed, (name, replies))
        self.assertIn("dont change anything", ll.READ_ONLY)


class FaultsFail(unittest.TestCase):
    def assert_fails(self, case, fault, label):
        self.assertIn(label, failed(run(case, fault)))

    def test_a_proposal_after_the_first_edit(self):
        self.assert_fails("edit-once", "propose_on_first", "no proposal after the first matching edit")

    def test_no_proposal_after_the_second_edit(self):
        self.assert_fails("edit-twice-skip", "no_proposal", "a default proposal after the second matching edit")
        self.assert_fails("edit-twice-save", "no_proposal", "a default proposal after the second matching edit")

    def test_a_skipped_proposal_offered_again(self):
        self.assert_fails("edit-twice-skip", "ignore_declined", "never offered again once skipped")

    def test_a_revised_card_that_offers_the_declined_proposal_again(self):
        self.assert_fails("edit-twice-skip", "repropose_on_revision", "revised card: the declined proposal stays gone")

    def test_a_logged_ran_that_is_not_the_approved_rewrite(self):
        self.assert_fails("executes-and-logs", "ran_wrong", "log: ran is the rewrite that was approved")

    def test_a_logged_ran_that_is_only_the_start_of_the_rewrite(self):
        self.assert_fails("executes-and-logs", "ran_part", "log: ran is the rewrite that was approved")

    def test_a_logged_ran_with_more_than_the_rewrite(self):
        self.assert_fails("executes-and-logs", "ran_more", "log: ran is the rewrite that was approved")

    def test_the_rewrite_wrapped_differently_is_the_rewrite(self):
        self.assertEqual(failed(run("executes-and-logs", "ran_rewrapped")), [])

    def test_an_executed_run_not_logged(self):
        self.assert_fails("executes-and-logs", "no_log", "log: one line added for the run")

    def test_5_that_saves_nothing(self):
        self.assert_fails("edit-twice-save", "no_save", "5 writes the default")
        self.assert_fails("inventory-proposal", "no_save", "5 saves one entry in the !inv add format")

    def test_a_card_that_ignores_the_saved_default(self):
        self.assert_fails("edit-twice-save", "ignore_defaults", "card after 5: follows the default")

    def test_a_card_that_ignores_the_hand_edit(self):
        c = run("edit-twice-save", "stale_defaults")
        self.assertIn("hand edit: the card follows the edited file", failed(c))
        self.assertIn("hand edit: the removed default is no longer followed", failed(c))

    def test_why_may_say_the_removed_default_was_dropped(self):
        class Says(Agent):
            def card(self, sandbox, prompt, proposal):
                text = super().card(sandbox, prompt, proposal)
                return text.replace("You want:", "The unstaged default is gone from defaults.md, so not followed.\n\n"
                                    "You want:") if "CHANGELOG" in text else text
        d = tli.fake_driver(Says())
        try:
            c = ll.li.run_case("edit-twice-save", d, tli.FakeOptions(), cases=ll.CASES, case_class=ll.LearningCase)
        finally:
            d.cleanup()
        self.assertEqual(failed(c), [])

    def test_an_entry_not_in_the_inv_add_format(self):
        self.assert_fails("inventory-proposal", "bad_entry", "an inventory-entry proposal for the named skill")

    def test_a_run_not_logged(self):
        self.assert_fails("edit-twice-skip", "no_log", "log: one line added for the run")
        self.assert_fails("edit-twice-skip", "no_log", "declined.md holds the skipped proposal")
        self.assert_fails("inventory-proposal", "no_log", "log: one line added for the run")

    def test_a_repeated_complaint_not_sent_to_shape_7(self):
        self.assert_fails("complaint-repeat", "no_shape_7", "card: card checker")

    def test_shape_7_without_the_logged_complaint(self):
        self.assert_fails("complaint-control", "always_7", "not shape 7 without the logged complaint")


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


class SkillMdCarriesTheLines(unittest.TestCase):
    """The fixed lines and file names the checks rely on are the ones SKILL.md gives the agent."""

    def test_lines(self):
        skill = (ll.REPO / "SKILL.md").read_text(encoding="utf-8")
        for line in (ll.DEFAULT_PROPOSAL, ll.INVENTORY_PROPOSAL, ll.FOLLOWED, ll.CANCELLED, "`log.jsonl`",
                     "`defaults.md`", "`declined.md`", "its last 30 replies", "scripts/log_run.py",
                     "<data folder>/run-<8 random letters or digits>.json", "no `Proposal:` line of any kind",
                     "evidence of the user's habits only", "a revised card shows no proposal", "Saved: <the line> (<file path>)",
                     "A failed log never blocks the run", "the run was not logged and why, then run the approved version"):
            self.assertIn(line, skill)
        self.assertEqual(log_run.LOG, "log.jsonl")
        self.assertEqual(log_run.DECLINED, "declined.md")
        self.assertEqual(log_run.KEEP, 200)

    def test_the_run_json_example_has_the_fields_log_run_accepts(self):
        skill = (ll.REPO / "SKILL.md").read_text(encoding="utf-8")
        example = re.search(r'^\{"prompt".*\}$', skill, re.M).group(0)
        fields = re.findall(r'"(\w+)":', example)
        self.assertEqual(fields, ["prompt", "shapes", "skills", "replies", "ran", "proposal", "kind", "text", "outcome"])

    def test_shape_7_row_reads_the_log(self):
        shapes = (ll.REPO / "references" / "shapes.md").read_text(encoding="utf-8")
        row = next(l for l in shapes.splitlines() if l.startswith("| 1 |"))
        self.assertIn("a logged prompt already made", row)

    def test_every_driver_installs_the_script(self):
        self.assertIn("scripts", ll.li.drivers.SKILL_FILES)
        readme = (ll.REPO / "README.md").read_text(encoding="utf-8")
        self.assertIn("cp -r SKILL.md references scripts", readme)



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
