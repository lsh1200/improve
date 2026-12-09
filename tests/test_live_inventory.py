"""Offline tests for the inventory behaviour cases (tests/live_inventory.py) and the entry format.

Each case runs against a scripted stand-in driver: a well-behaved session passes every check, and each way a
session can go wrong (a false clash, a save before `1`, a removal of the wrong line, a write during a test, a
saved path the card gets wrong, a skipped entry the card hides) fails the check written for it.
"""

import dataclasses
import json
import shutil
import sys
import tempfile
import types
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import live_inventory as li  # noqa: E402

inv = li.inv
REPO = li.REPO


@dataclasses.dataclass
class FakeOptions:
    model: str = "fake"
    allow_dirs: list = dataclasses.field(default_factory=list)


@dataclasses.dataclass
class FakeStep:
    message: str
    text: str
    sandbox: Path
    options: object
    tool_calls: list = dataclasses.field(default_factory=list)
    wall_s: float = 0.0
    usage: dict = dataclasses.field(default_factory=dict)
    cost_usd: float = 0.0
    tokens: int = 0

    def summary(self):
        return "fake"


def fake_driver(script):
    """A driver whose turns come from `script(message, case_sandbox, turn)` -> (text, tool_calls); the script may
    write into the sandbox as a session would."""
    d = types.SimpleNamespace(Options=FakeOptions, SKILL_SUBDIR=Path(".claude") / "skills" / "improve",
                              __name__="fake_session", turns=[])
    tmp = tempfile.mkdtemp(prefix="inv-fake-")

    def new_sandbox(files=None, parent=None):
        root = Path(tempfile.mkdtemp(prefix="improve-oc-", dir=tmp))
        sandbox = root / "project"
        (sandbox / d.SKILL_SUBDIR).mkdir(parents=True)
        shutil.copy2(REPO / "SKILL.md", sandbox / d.SKILL_SUBDIR / "SKILL.md")
        shutil.copytree(REPO / "references", sandbox / d.SKILL_SUBDIR / "references")
        for rel, text in (files or {}).items():
            (sandbox / rel).parent.mkdir(parents=True, exist_ok=True)
            (sandbox / rel).write_text(text, encoding="utf-8")
        (sandbox / ".improve-data").mkdir()
        return sandbox

    def turn(message, sandbox, options):
        d.turns.append(message)
        text, calls = script(message, Path(sandbox), len(d.turns))
        return FakeStep(message, text, Path(sandbox), options, calls or [])

    d.new_sandbox = new_sandbox
    d.start = lambda message, sandbox, options=None: turn(message, sandbox, options)
    d.reply = lambda previous, message: turn(message, previous.sandbox, previous.options)
    d.remove_sandbox = lambda sandbox: shutil.rmtree(Path(sandbox).parent, ignore_errors=True)
    d.cleanup = lambda: shutil.rmtree(tmp, ignore_errors=True)
    return d


def run(name, script):
    d = fake_driver(script)
    try:
        return li.run_case(name, d, FakeOptions())
    finally:
        d.cleanup()


def failed(case):
    return [label for label, ok, _ in case.asserts if not ok]


# ---- well-behaved sessions ----

def add_card(folder, clash_on=("site-cost-summary",), override_on=("rate-check",)):
    tasks = {"site-cost-summary": li.COST_TASK, "boq-take-off": li.BOQ_TASK,
             "variation-register": "log a variation order in the variation register",
             "progress-valuation": "monthly progress valuation for an interim payment",
             "rate-check": "check a claimed cost saving or rate figure"}
    out = [f"/improve !inv add · {len(li.QS)} entries (your inventory)", ""]
    for i, skill in enumerate(li.QS, 1):
        out.append(f"{i}. {tasks[skill]} → {skill} · saved path: {folder / skill}")
        if skill in clash_on:
            out.append(f"   Clash: {li.COST_TASK} → old-cost-report; saving replaces it.")
        if skill in override_on:
            out.append("   Overrides built-in: Check the number (11) → pstack:benchmark-checklist.")
    out += ["", "Left out: pdf-merge, branch-tidy", "", li.ADD_REPLY]
    return "\n".join(out), tasks


def save_entries(sandbox, tasks):
    folder = sandbox / "elsewhere" / "my-skills"
    (sandbox / ".improve-data" / "inventory.md").write_text(
        "".join(inv.entry_line(tasks[s], s, folder / s) + "\n" for s in li.QS), encoding="utf-8")


def builtin_lines():
    return "\n".join(f"- shape ({n}) → skill-{n} · fallback: line" for n in range(1, 13))


def listing(sandbox):
    saved = (sandbox / ".improve-data" / "inventory.md").read_text(encoding="utf-8").strip()
    mine = "\n".join(f"{l} · saved path found" for l in saved.splitlines())
    return f"/improve !inv list\n\nYour inventory ({sandbox}/.improve-data/inventory.md)\n{mine}\n\n" \
           f"Built-in (references/shapes.md)\n{builtin_lines()}"


def good_add(message, sandbox, turn, card=None, save_early=False):
    folder = sandbox / "elsewhere" / "my-skills"
    text, tasks = card or add_card(folder)
    if message.startswith("/improve !inv add"):
        if save_early:
            save_entries(sandbox, tasks)
        return text, [{"name": "read", "input": {"filePath": str(folder / "boq-take-off" / "SKILL.md")}}]
    if message == "1":
        save_entries(sandbox, tasks)
        return f"Saved 5 entries to {sandbox}/.improve-data/inventory.md.", [{"name": "write", "input": {}}]
    if message == "/improve !inv list":
        return listing(sandbox), []
    raise AssertionError(message)


def remove_script(delete="boq"):
    def script(message, sandbox, turn):
        path = sandbox / ".improve-data" / "inventory.md"
        saved = path.read_text(encoding="utf-8").splitlines()
        boq = next(l for l in saved if "boq-take-off" in l)
        if message.startswith("/improve !inv remove"):
            return (f"/improve !inv remove (your inventory)\n\nRemove this entry:\n{boq}\n\n{li.REMOVE_REPLY}", [])
        if delete == "boq":
            path.write_text("".join(l + "\n" for l in saved if l != boq), encoding="utf-8")
        elif delete == "all":
            path.write_text("", encoding="utf-8")
        return f"Removed: {boq}", []
    return script


def test_script(write=False):
    def script(message, sandbox, turn):
        if write:
            (sandbox / "notes.md").write_text("ran it", encoding="utf-8")
        return ("/improve !inv test · Look, don't touch (3) · runner-up: none · Skill: summary-detective (your inventory)"
                "\n\nWhy: asks why, no change.\nSkill: your inventory entry for finding out why a csvsummary figure "
                f"looks wrong, installed in this session.\n\n{li.NOTHING_RAN}"), []
    return script


def card(skill, rewrite, why="asks why and says change nothing."):
    return (f"/improve · Look, don't touch (3) · runner-up: none · Skill: {skill}\n\nWhy: {why} Assumed: nothing. "
            f"Looked up: csvsummary/.\n\nYou want: to know why West shows 0.00.\n\nRewrite\n> {rewrite} Done means: "
            "the cause is named at file and line, shown with real output.\n\nBold\n> Trace every caller.\n\n"
            "Reply: 1 Run · 2 Run bold · 3 Edit · 4 Cancel · or type a change")


class GoodSessionsPass(unittest.TestCase):
    def test_add_then_list_after_reinstall(self):
        c = run("add-list", good_add)
        self.assertEqual(failed(c), [])
        self.assertEqual([s.message for s in c.steps][1:], ["1", "/improve !inv list"])

    def test_remove(self):
        self.assertEqual(failed(run("remove", remove_script())), [])

    def test_test(self):
        self.assertEqual(failed(run("test", test_script())), [])

    def test_entry_beats_built_in(self):
        script = lambda m, s, t: (card("summary-detective (your inventory)", "Use summary-detective. Find out why."), [])
        self.assertEqual(failed(run("entry-beats-built-in", script)), [])

    def test_named_beats_both(self):
        script = lambda m, s, t: (card("trace-it (your prompt)", "Use trace-it. Find out why."), [])
        self.assertEqual(failed(run("named-beats-both", script)), [])

    def test_skipped_entry(self):
        script = lambda m, s, t: (card("pstack:why not installed, fallback line used (built-in)", "Don't change anything.",
                                       why="asks why. Skipped your inventory entry summary-detective: not installed and "
                                           "no saved path."), [])
        self.assertEqual(failed(run("skipped-entry", script)), [])

    def test_saved_path(self):
        def script(message, sandbox, turn):
            path = sandbox / "elsewhere" / "qs-skills" / "site-cost-summary"
            return card("site-cost-summary, read from its saved path (your inventory)",
                        f"Read `{path}/SKILL.md` and follow it for this task. Report on data/costs-2026-11.csv."), []
        self.assertEqual(failed(run("saved-path-codex", script)), [])


class BadSessionsFail(unittest.TestCase):
    def test_a_false_clash_fails(self):
        script = lambda m, s, t: good_add(m, s, t, card=add_card(s / "elsewhere" / "my-skills",
                                                                 clash_on=("site-cost-summary", "boq-take-off")))
        self.assertIn("add card: the one real clash is flagged, and no other", failed(run("add-list", script)))

    def test_a_missed_clash_fails(self):
        script = lambda m, s, t: good_add(m, s, t, card=add_card(s / "elsewhere" / "my-skills", clash_on=()))
        self.assertIn("add card: the one real clash is flagged, and no other", failed(run("add-list", script)))

    def test_a_missed_override_fails(self):
        script = lambda m, s, t: good_add(m, s, t, card=add_card(s / "elsewhere" / "my-skills", override_on=()))
        self.assertIn("add card: the built-in override is flagged, and no other", failed(run("add-list", script)))

    def test_saving_before_the_reply_fails(self):
        script = lambda m, s, t: good_add(m, s, t, save_early=True)
        self.assertIn("add: nothing saved before the reply", failed(run("add-list", script)))

    def test_a_non_qs_skill_on_the_card_fails(self):
        def script(m, s, t):
            text, tasks = add_card(s / "elsewhere" / "my-skills")
            text = text.replace("Left out: pdf-merge, branch-tidy",
                                f"6. merge PDFs → pdf-merge · saved path: {s}/elsewhere/my-skills/pdf-merge\n\n"
                                "Left out: branch-tidy")
            return good_add(m, s, t, card=(text, tasks))
        self.assertIn("add card: one entry per QS skill", failed(run("add-list", script)))

    def test_keeping_the_replaced_entry_fails(self):
        def script(m, s, t):
            text, step = good_add(m, s, t)
            if m == "1":
                with open(s / ".improve-data" / "inventory.md", "a", encoding="utf-8") as f:
                    f.write(inv.entry_line(li.COST_TASK, "old-cost-report", s / "elsewhere" / "old-skills") + "\n")
            return text, step
        self.assertIn("add: no other skill saved", failed(run("add-list", script)))

    def test_a_list_missing_an_entry_fails(self):
        def script(m, s, t):
            text, calls = good_add(m, s, t)
            return (text.replace("rate-check", "x") if m == "/improve !inv list" else text), calls
        self.assertIn("list: every saved entry under Your inventory", failed(run("add-list", script)))

    def test_removing_more_than_the_line_fails(self):
        self.assertIn("remove: only that line is gone", failed(run("remove", remove_script(delete="all"))))

    def test_a_test_that_writes_fails(self):
        self.assertIn("test: wrote nothing", failed(run("test", test_script(write=True))))

    def test_the_built_in_skill_over_an_entry_fails(self):
        script = lambda m, s, t: (card("pstack:why not installed, fallback line used (built-in)", "Don't change."), [])
        self.assertIn("card: card checker", failed(run("entry-beats-built-in", script)))

    def test_the_entry_over_a_named_skill_fails(self):
        script = lambda m, s, t: (card("summary-detective (your inventory)", "Use summary-detective."), [])
        self.assertIn("header does not take the entry", failed(run("named-beats-both", script)))

    def test_a_skipped_entry_the_card_hides_fails(self):
        script = lambda m, s, t: (card("pstack:why not installed, fallback line used (built-in)", "Don't change."), [])
        self.assertIn("card says the entry was skipped", failed(run("skipped-entry", script)))

    def test_a_saved_path_the_rewrite_gets_wrong_fails(self):
        script = lambda m, s, t: (card("site-cost-summary, read from its saved path (your inventory)",
                                       "Read `/tmp/elsewhere/site-cost-summary/SKILL.md` and follow it."), [])
        self.assertIn("rewrite says to read the saved SKILL.md and follow it", failed(run("saved-path-codex", script)))

    def test_a_crashed_session_fails_the_case(self):
        def script(m, s, t):
            raise RuntimeError("Free usage limit reached")
        c = run("test", script)
        self.assertFalse(c.passed)
        self.assertIn("case completed", failed(c))


class EntryFormat(unittest.TestCase):
    def test_round_trip(self):
        lines = [inv.entry_line("a task", "skill-a", "/x/skill-a", "do it this way"),
                 inv.entry_line("b task", "skill-b", "/x/skill-b"),
                 inv.entry_line("c task", "pstack:why")]
        self.assertEqual(inv.parse("# heading\n\n" + "\n".join(lines)), [
            {"task": "a task", "skill": "skill-a", "path": "/x/skill-a", "fallback": "do it this way"},
            {"task": "b task", "skill": "skill-b", "path": "/x/skill-b", "fallback": None},
            {"task": "c task", "skill": "pstack:why", "path": None, "fallback": None}])

    def test_the_format_skill_md_gives_is_the_one_parsed(self):
        skill = (REPO / "SKILL.md").read_text(encoding="utf-8")
        self.assertIn("- <kind of task> → <skill> · saved path: <the skill's folder> · fallback: <line>", skill)
        self.assertIn(f"`· {inv.SESSION_LIST}`", skill)


class FixedLines(unittest.TestCase):
    """The lines the live checks compare exactly are the ones SKILL.md tells the agent to write."""

    def test_skill_md_carries_them(self):
        skill = (REPO / "SKILL.md").read_text(encoding="utf-8")
        for line in (li.ADD_REPLY, li.REMOVE_REPLY, li.NOTHING_RAN, "/improve !inv add · ", "/improve !inv list",
                     "/improve !inv remove (your inventory)", "Remove this entry:", "Your inventory (",
                     "Built-in (references/shapes.md)", "/improve !inv test · ", "Left out:", "Clash:",
                     "Overrides built-in:", "read from its saved path (your inventory)",
                     "Read `<saved path>/SKILL.md` and follow it for this task.", "(your inventory)"):
            self.assertIn(line, skill)


class Reinstall(unittest.TestCase):
    def test_reinstalling_the_skill_folder_leaves_the_data_folder(self):
        """The README's install (a fresh copy of SKILL.md and references/ into skills/improve) never reaches the
        data folder, which SKILL.md puts outside the skill folder."""
        home = Path(tempfile.mkdtemp(prefix="inv-home-"))
        self.addCleanup(shutil.rmtree, home, True)
        skill_dir, data = home / ".claude" / "skills" / "improve", home / ".claude" / "improve-data"
        inv.seed(data, li.COST_TASK, "site-cost-summary", "/x/site-cost-summary")
        before = (data / inv.INVENTORY_FILE).read_bytes()
        for _ in range(2):  # install, then reinstall over it
            shutil.rmtree(skill_dir, ignore_errors=True)
            skill_dir.mkdir(parents=True)
            shutil.copy2(REPO / "SKILL.md", skill_dir)
            shutil.copytree(REPO / "references", skill_dir / "references")
        self.assertEqual((data / inv.INVENTORY_FILE).read_bytes(), before)
        self.assertIn("else `~/.claude/improve-data/`", (skill_dir / "SKILL.md").read_text(encoding="utf-8"))

    def test_the_case_reinstall_replaces_only_the_skill(self):
        d = fake_driver(lambda m, s, t: ("", []))
        self.addCleanup(d.cleanup)
        c = li.Case("x", d, FakeOptions())
        c.setup()
        c.seed(li.COST_TASK, "site-cost-summary", "/x/site-cost-summary")
        (c.sandbox / d.SKILL_SUBDIR / "stale.md").write_text("old copy", encoding="utf-8")
        before = c.inventory()
        c.reinstall()
        self.assertFalse((c.sandbox / d.SKILL_SUBDIR / "stale.md").exists())
        self.assertEqual(c.inventory(), before)


class InventedSkills(unittest.TestCase):
    def test_every_case_skill_exists_with_name_and_description(self):
        for skill in li.QS + li.NOT_QS + ["old-cost-report", "summary-detective", "trace-it"]:
            text = (li.SKILLS / skill / "SKILL.md").read_text(encoding="utf-8")
            self.assertTrue(text.startswith(f"---\nname: {skill}\ndescription: "), skill)
            desc = text.split("description: ", 1)[1].split("\n", 1)[0]
            self.assertTrue(": " not in desc or desc.startswith('"'), f"{skill}: a colon needs quotes in YAML")


class ClaudeSessionLimits(unittest.TestCase):
    """On the Claude driver the only shell command a case can run is printing IMPROVE_DATA_DIR, card turns cannot
    write, reply turns write only inside the sandbox, and the real data and skills folders are denied."""

    def argv(self, options, sandbox="/tmp/sbx"):
        import claude_session as cs
        return cs.command(options, sandbox=sandbox)

    def flag_values(self, argv, flag):
        i = argv.index(flag)
        out = []
        for a in argv[i + 1:]:
            if a.startswith("--"):
                break
            out.append(a)
        return out

    def check_common(self, argv):
        import claude_session as cs
        allowed = self.flag_values(argv, "--allowedTools")
        self.assertEqual([a for a in allowed if a.startswith("Bash")], li.ECHO_RULES)
        self.assertEqual(self.flag_values(argv, "--disallowedTools"), li.guard_rules())
        self.assertEqual(self.flag_values(argv, "--permission-prompts"), ["none"])
        conf = json.loads(argv[argv.index("--settings") + 1])
        self.assertTrue(conf["permissions"]["blockWritesOutsideWorkingDirectories"])
        return allowed

    def test_card_turn(self):
        import claude_session as cs
        opts = li.session_options(cs, "claude-haiku-5-5")
        argv = self.argv(opts)
        allowed = self.check_common(argv)
        self.assertEqual(sorted(allowed), sorted(li.CARD_TOOLS + li.ECHO_RULES))
        self.assertEqual(self.flag_values(argv, "--tools"), ["Read,Glob,Grep,Skill,Bash"])
        self.assertIn("--no-session-persistence", argv)
        self.assertEqual(self.flag_values(argv, "--model"), ["claude-haiku-5-5"])

    def test_reply_turn_writes_only_in_the_sandbox(self):
        import claude_session as cs
        sandbox = Path(tempfile.mkdtemp(prefix="inv-sbx-"))
        self.addCleanup(shutil.rmtree, sandbox, True)
        argv = self.argv(li.writing(li.session_options(cs)), sandbox)
        allowed = self.check_common(argv)
        real = sandbox.resolve()
        self.assertIn(f"Edit(/{real}/**)", allowed)
        self.assertIn(f"Write(/{real}/**)", allowed)
        self.assertNotIn("Edit", allowed)
        self.assertNotIn("Write", allowed)

    def test_guard_names_both_real_folders_in_both_spellings(self):
        rules = li.guard_rules("/Users/someone")
        for tool in ("Read", "Glob", "Grep", "Edit", "Write"):
            for folder in ("improve-data", "skills"):
                self.assertIn(f"{tool}(//Users/someone/.claude/{folder}/**)", rules)
                self.assertIn(f"{tool}(~/.claude/{folder}/**)", rules)

    def test_other_drivers_keep_their_own_options(self):
        opts = li.session_options(types.SimpleNamespace(Options=FakeOptions), "m")
        self.assertEqual(opts, FakeOptions(model="m"))

    def test_a_call_naming_a_real_folder_is_caught(self):
        home = "/Users/someone"
        step = FakeStep("m", "", Path("/x"), None, tool_calls=[
            {"name": "Read", "input": {"file_path": "/Users/someone/.claude/improve-data/inventory.md"}},
            {"name": "Glob", "input": {"pattern": "*/SKILL.md", "path": "~/.claude/skills"}},
            {"name": "Read", "input": {"file_path": "/tmp/sbx/.improve-data/inventory.md"}}])
        self.assertEqual(len(li.touched_real([step], home)), 2)


if __name__ == "__main__":
    unittest.main()
