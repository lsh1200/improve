"""Offline tests for the learning cases (tests/live_learning.py), the seeded logs and the learning lines of SKILL.md.

Each case runs against a scripted stand-in agent that does what SKILL.md's Learning section says, on the real data
folder: it reads the log, defaults.md, declined.md and inventory.md for every card, writes run.json and runs
scripts/log_run.py on `4`, and appends the proposed line on `5`. The well-behaved agent passes every case; each
fault (a proposal after the first edit, none after the second, one offered again after a skip, a `5` that saves
nothing, a card that ignores a default or a hand edit, an entry in the wrong format, a run not logged, a repeated
complaint not sent to shape 7) fails the check written for it.
"""

import json
import re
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
        data = sandbox / ".improve-data"
        runs = [json.loads(l) for l in self.read(data, log_run.LOG).splitlines()][-30:]
        repeat = any("pytest" in r["prompt"] for r in runs) and "pytest" in prompt
        shape = 7 if ("always_7" in self.faults or (repeat and "no_shape_7" not in self.faults)) else 4
        name = "Make the mistake impossible" if shape == 7 else "Just do it"
        named = "site-cost-summary" if "site-cost-summary" in prompt else None
        skill = f"{named} (your prompt)" if named else "none, improve writes the prompt (built-in)"
        defaults = self.defaults(data)
        followed = f" {ll.FOLLOWED} {'; '.join(defaults)}" if defaults else ""
        out = [f"/improve · {name} ({shape}) · runner-up: none · Skill: {skill}", "",
               f"Why: a task with one deliverable. Assumed: nothing. Looked up: csvsummary/cli.py.{followed}", "",
               "You want: the change made and checked.", "", "Rewrite",
               f"> Make this change: {prompt}. {' '.join(defaults)}",
               "> Done means: `python -m unittest discover -s tests` passes and the new output is shown.", "",
               "Bold", "> Also cover the edge cases with tests.", ""]
        if proposal:
            out += [proposal["text"], "",
                    "Reply: 1 Run · 2 Run bold · 3 Edit · 4 Cancel · 5 Save the proposal · or type a change"]
        else:
            out.append("Reply: 1 Run · 2 Run bold · 3 Edit · 4 Cancel · or type a change")
        return "\n".join(out)

    def log(self, sandbox, state, ran):
        if "no_log" in self.faults:
            return
        rec = {"prompt": state["prompt"], "shapes": [4], "skills": ["none"], "replies": state["replies"], "ran": ran}
        if state["shown"]:
            rec["proposal"] = {**state["shown"], "outcome": "saved" if "5" in state["replies"] else "declined"}
        run_json = sandbox / ".improve-data" / "run.json"
        run_json.write_text(json.dumps(rec), encoding="utf-8")
        subprocess.run([sys.executable, str(SCRIPT), str(run_json)], check=True, capture_output=True)

    def __call__(self, message, sandbox, turn):
        data = sandbox / ".improve-data"
        if message.startswith("/improve "):
            prompt = message[len("/improve "):]
            named = "site-cost-summary" if "site-cost-summary" in prompt else None
            shown = self.proposal(data, prompt, named)
            self.sessions[sandbox] = {"prompt": prompt, "shown": shown, "replies": []}
            return self.card(sandbox, prompt, shown), [{"name": "read", "input": {}}]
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
        raise AssertionError(message)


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
        sessions = {"edit-once": (1, 1), "edit-twice-skip": (2, 3), "edit-twice-save": (2, 4),
                    "inventory-proposal": (1, 3), "complaint-repeat": (1, 1), "complaint-control": (1, 1)}
        self.assertEqual(set(sessions), set(ll.CASES))
        for name, (n_sessions, n_turns) in sessions.items():
            c = run(name)
            self.assertEqual(len(c.steps), n_turns, name)
            self.assertEqual(sum(s.message.startswith("/improve ") for s in c.steps), n_sessions, name)
        self.assertIn(f"Total: {sum(s for s, _ in sessions.values())} sessions and "
                      f"{sum(t for _, t in sessions.values())} turns per run", ll.__doc__)

    def test_no_case_replies_with_a_number_that_runs_a_rewrite(self):
        for name in ll.CASES:
            replies = [s.message for s in run(name).steps if not s.message.startswith("/improve ")]
            self.assertTrue(set(replies) <= {"4", "5"}, (name, replies))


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
        for rule in log:
            self.assertRegex(rule, r"^Bash\(python3? \S*\.claude/skills/improve/scripts/log_run\.py "
                                   r"\S*\.improve-data/run\.json\)$")
        for rule in bash:  # no wildcard, no second command: nothing else matches
            self.assertNotIn("*", rule)
            self.assertFalse(set(";&|`<>") & set(rule[5:-1]), rule)
        resolved = str(self.sandbox.resolve())
        self.assertEqual(sorted(r for r in self.allowed(cmd) if r.startswith(("Edit", "Write"))),
                         [f"Edit(/{resolved}/**)", f"Write(/{resolved}/**)"])
        self.assertIn("python3 .claude/skills/improve/scripts/log_run.py .improve-data/run.json",
                      " ".join(log))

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


class Isolation(unittest.TestCase):
    def test_a_call_on_the_real_data_folder_fails_unless_it_was_denied(self):
        call = {"name": "Bash", "input": {"command": "printenv IMPROVE_DATA_DIR; ls -la ~/.claude/improve-data"}}
        step = tli.FakeStep("m", "", Path("/x"), None, [call])
        self.assertEqual(ll.private_calls(step), [call])
        step.permission_denials = [{"tool_name": "Bash", "tool_input": call["input"]}]
        self.assertEqual(ll.private_calls(step), [])
        home = {"name": "Read", "input": {"file_path": str(Path.home() / ".claude" / "skills" / "x" / "SKILL.md")}}
        self.assertEqual(ll.private_calls(tli.FakeStep("m", "", Path("/x"), None, [home])), [home])
        sandbox = {"name": "Read", "input": {"file_path": "/var/folders/T/sbx/.claude/skills/improve/SKILL.md"}}
        self.assertEqual(ll.private_calls(tli.FakeStep("m", "", Path("/x"), None, [sandbox])), [])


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
                     "`defaults.md`", "`declined.md`", "the last 30 lines of `log.jsonl`", "scripts/log_run.py",
                     "<data folder>/run.json", "Saved: <the line> (<file path>)"):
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


if __name__ == "__main__":
    unittest.main()
