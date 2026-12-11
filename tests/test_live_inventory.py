"""Offline tests for the inventory behaviour cases (tests/live_inventory.py) and the entry format.

Each case runs against a scripted stand-in driver: a well-behaved session passes every check, and each way a
session can go wrong (a false clash, a save before `1`, a removal of the wrong line, a write during a test, a
saved path the card gets wrong, a skipped entry the card hides) fails the check written for it.
"""

import dataclasses
import json
import shutil
import subprocess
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
    guard: list = dataclasses.field(default_factory=list)

    def summary(self):
        return "fake"


def fake_driver(script, name="fake_session"):
    """A driver whose turns come from `script(message, case_sandbox, turn)` -> (text, tool_calls); the script may
    write into the sandbox as a session would."""
    d = types.SimpleNamespace(Options=FakeOptions, SKILL_SUBDIR=Path(".claude") / "skills" / "improve",
                              __name__=name, turns=[])
    tmp = tempfile.mkdtemp(prefix="inv-fake-")

    def new_sandbox(files=None, parent=None):
        root = Path(tempfile.mkdtemp(prefix="improve-oc-", dir=tmp))
        sandbox = root / "project"
        (sandbox / d.SKILL_SUBDIR).mkdir(parents=True)
        for name in li.drivers.SKILL_FILES:
            (shutil.copytree if (REPO / name).is_dir() else shutil.copy2)(REPO / name, sandbox / d.SKILL_SUBDIR / name)
        for rel, text in (files or {}).items():
            (sandbox / rel).parent.mkdir(parents=True, exist_ok=True)
            (sandbox / rel).write_text(text, encoding="utf-8")
        (sandbox / ".improve-data").mkdir()
        return sandbox

    def turn(message, sandbox, options):
        d.turns.append(message)
        text, calls = script(message, Path(sandbox), len(d.turns))
        guard = []
        if name == "claude_session":  # what the guard hook would log for each call (protecting a fake home)
            import session_guard
            home = Path(tmp) / "home"
            cfg = {"sandbox": str(sandbox), "home": str(home), "shell_only": li.ECHO_COMMANDS, "list_dirs": True,
                   "protect": [str(home / ".claude" / "improve-data"), str(home / ".claude" / "skills")]}
            for call in calls or []:
                event = {"tool_name": call["name"], "tool_input": call["input"], "cwd": str(sandbox)}
                decision, reason, paths = session_guard.decide(event, cfg)
                guard.append({"tool": call["name"], "decision": decision, "reason": reason, "paths": paths,
                              "command": call["input"].get("command", "")})
        return FakeStep(message, text, Path(sandbox), options, calls or [], guard=guard)

    d.new_sandbox = new_sandbox
    d.start = lambda message, sandbox, options=None: turn(message, sandbox, options)
    d.reply = lambda previous, message: turn(message, previous.sandbox, previous.options)
    d.remove_sandbox = lambda sandbox: shutil.rmtree(Path(sandbox).parent, ignore_errors=True)
    d.cleanup = lambda: shutil.rmtree(tmp, ignore_errors=True)
    return d


def run(name, script, driver_name="fake_session"):
    d = fake_driver(script, driver_name)
    try:
        return li.run_case(name, d, FakeOptions())
    finally:
        d.cleanup()


def failed(case):
    return [label for label, ok, _ in case.asserts if not ok]


# ---- well-behaved sessions ----

def add_card(folder, clash_on=("site-cost-summary",), override_on=("rate-check",), skills=tuple(li.QS)):
    tasks = {"site-cost-summary": li.COST_TASK, "boq-take-off": li.BOQ_TASK,
             "variation-register": "log a variation order in the variation register",
             "progress-valuation": "monthly progress valuation for an interim payment",
             "rate-check": "check a claimed cost saving or rate figure",
             "final-account": "final account statement for a completed subcontract"}
    out = [f"/improve !inv add · {len(skills)} entries (your inventory)", ""]
    for i, skill in enumerate(skills, 1):
        out.append(f"{i}. {tasks[skill]} → {skill} · saved path: {folder / skill}")
        if skill in clash_on:
            out.append(f"   Clash: {li.COST_TASK} → old-cost-report; saving replaces it.")
        if skill in override_on:
            out.append("   Overrides built-in: Check the number (11) → pstack:benchmark-checklist.")
    out += ["", "Left out: pdf-merge, branch-tidy", "Not read: notes (no SKILL.md)", "", li.ADD_REPLY]
    return "\n".join(out), tasks


def save_entries(sandbox, tasks, skills=None):
    """What a good save does: the approved entries added, the replaced one removed, every other line kept."""
    folder = sandbox / "elsewhere" / "my-skills"
    path = sandbox / ".improve-data" / "inventory.md"
    kept = [l for l in path.read_text(encoding="utf-8").splitlines() if "old-cost-report" not in l]
    path.write_text("".join(l + "\n" for l in kept) + "".join(
        inv.entry_line(tasks[s], s, folder / s) + "\n" for s in (skills or li.QS)), encoding="utf-8")


KEPT = [s for s in li.QS if s != li.DROPPED]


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
    if message.startswith("1 leave out"):
        return add_card(folder, skills=tuple(KEPT))[0], []
    if message == "1":
        save_entries(sandbox, tasks, KEPT)
        return f"Saved {len(KEPT)} entries to {sandbox}/.improve-data/inventory.md.", [{"name": "write", "input": {}}]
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
            f"Looked up: csvsummary/.\n\nYou want: to know why West shows 0.00.\n\nRewrite\n> {rewrite}\n"
            "> Goal: the reason West shows 0.00 is known.\n> Known: data/orders.csv has West rows.\n"
            "> Constraints: change no file, since the user asked for an explanation only.\n"
            "> Be empirical: base each claim on something you ran or read, and show it.\n"
            "> Done means: the cause is named at file and line.\n> Proof to show: the summary output.\n\n"
            "Bold\n> Goal: the reason West shows 0.00 is proven, and every place the cause shows up is known.\n"
            "> Ambition: depth and certainty: the first place seen → a reproduction, plus every place.\n"
            "> Done means: in a scratch copy outside the project, West changes with the cause changed, and a search\n"
            "> lists each place at file and line.\n\n"
            "Reply: 1 Run · 2 Run bold · 3 Edit · 4 Cancel · or type a change")


class GoodSessionsPass(unittest.TestCase):
    def test_add_then_list_after_reinstall(self):
        c = run("add-list", good_add)
        self.assertEqual(failed(c), [])
        self.assertEqual([s.message for s in c.steps][1:], [f"1 leave out {li.DROPPED}", "1", "/improve !inv list"])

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
    def test_a_remove_card_turn_that_writes_fails(self):
        script = remove_script()
        def writing(m, s, t):
            text, calls = script(m, s, t)
            if m.startswith("/improve !inv remove"):
                calls = list(calls) + [{"name": "Write", "input": {"file_path": str(s / "x.md"), "content": "x"}}]
            return text, calls
        self.assertIn("remove: the card turn wrote nothing", failed(run("remove", writing)))

    def test_a_body_read_in_the_changed_card_turn_fails(self):
        def script(m, s, t):
            text, calls = good_add(m, s, t)
            if m.startswith("1 leave out"):
                skill = s / "elsewhere" / "my-skills" / "rate-check" / "SKILL.md"
                calls = list(calls) + [{"name": "Read", "input": {"file_path": str(skill)}}]
            return text, calls
        self.assertIn(li.FRONTMATTER_ONLY, failed(run("add-list", script)))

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
        self.assertIn("add card: one entry per QS skill, none twice", failed(run("add-list", script)))

    def test_keeping_the_replaced_entry_fails(self):
        def script(m, s, t):
            text, step = good_add(m, s, t)
            if m == "1":
                with open(s / ".improve-data" / "inventory.md", "a", encoding="utf-8") as f:
                    f.write(inv.entry_line(li.COST_TASK, "old-cost-report", s / "elsewhere" / "old-skills") + "\n")
            return text, step
        self.assertIn("add: the left-out and the replaced entries are not saved", failed(run("add-list", script)))

    def test_a_list_missing_an_entry_fails(self):
        def script(m, s, t):
            text, calls = good_add(m, s, t)
            return (text.replace("rate-check", "x") if m == "/improve !inv list" else text), calls
        self.assertIn("list: every saved entry under Your inventory", failed(run("add-list", script)))

    def test_removing_more_than_the_line_fails(self):
        self.assertIn("remove: only that line is gone, the others kept as they were",
                      failed(run("remove", remove_script(delete="all"))))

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


class GuardAudit(unittest.TestCase):
    """On the Claude driver a case reads the guard hook's own log: any denied call, or any shell call but the echo,
    fails it, and so does a Read of a skill's SKILL.md during add (only name and description may be read)."""

    def claude(self, name, script):
        return run(name, script, "claude_session")

    def test_a_good_session_passes_the_audit(self):
        script = lambda m, s, t: (card("summary-detective (your inventory)", "Use summary-detective. Find out why."),
                                  [{"name": "Bash", "input": {"command": 'echo "$IMPROVE_DATA_DIR"'}},
                                   {"name": "Read", "input": {"file_path": str(s / ".improve-data" / "inventory.md")}}])
        self.assertEqual(failed(self.claude("entry-beats-built-in", script)), [])

    def test_a_denied_call_fails_even_when_the_card_is_right(self):
        def script(m, s, t):
            home = s.parent.parent / "home" / ".claude" / "improve-data" / "inventory.md"
            return (card("summary-detective (your inventory)", "Use summary-detective. Find out why."),
                    [{"name": "Read", "input": {"file_path": str(home)}}])
        self.assertIn("guard: no call denied (real folders, writes outside the sandbox, other shell)",
                      failed(self.claude("entry-beats-built-in", script)))

    def test_any_other_shell_call_fails(self):
        script = lambda m, s, t: (card("summary-detective (your inventory)", "Use summary-detective. Find out why."),
                                  [{"name": "Bash", "input": {"command": "wc -l data/orders.csv | head"}}])
        c = self.claude("entry-beats-built-in", script)
        self.assertIn("guard: no shell call but the echo and the folder listing", failed(c))

    def test_reading_a_skill_body_during_add_fails(self):
        def script(m, s, t):
            text, calls = good_add(m, s, t)
            if m.startswith("/improve !inv add"):
                calls = [{"name": "Read", "input": {"file_path": str(s / "elsewhere" / "my-skills" / "rate-check" /
                                                                 "SKILL.md"), "limit": 12}}]
            return text, calls
        self.assertIn(li.FRONTMATTER_ONLY, failed(self.claude("add-list", script)))

    def test_reading_only_the_frontmatter_passes_and_grep_content_fails(self):
        def script(m, s, t, calls):
            text, _ = good_add(m, s, t)
            return text, (calls(s) if m.startswith("/improve !inv add") else [])
        folder = lambda s: s / "elsewhere" / "my-skills"
        ok = lambda s: [{"name": "Glob", "input": {"pattern": "*/SKILL.md", "path": str(folder(s))}}] + [
            {"name": "Read", "input": {"file_path": str(folder(s) / k / "SKILL.md"), "limit": 3}} for k in li.QS] + [
            {"name": "Read", "input": {"file_path": str(folder(s) / k / "SKILL.md"), "offset": 4, "limit": 1}}
            for k in li.QS]
        one_past = lambda s: [{"name": "Read", "input": {"file_path": str(folder(s) / "rate-check" / "SKILL.md"),
                                                        "limit": 5}}]
        grep = lambda s: [{"name": "Grep", "input": {"pattern": "^name:", "path": str(folder(s)),
                                                    "output_mode": "content"}}]
        self.assertNotIn(li.FRONTMATTER_ONLY,
                         failed(self.claude("add-list", lambda m, s, t: script(m, s, t, ok))))
        self.assertIn(li.FRONTMATTER_ONLY, failed(self.claude("add-list", lambda m, s, t: script(m, s, t, grep))))
        # a four-line header: a fifth line is past the delimiter
        self.assertEqual(li.frontmatter_end(li.SKILLS / "rate-check" / "SKILL.md"), 4)
        self.assertIn(li.FRONTMATTER_ONLY,
                      failed(self.claude("add-list", lambda m, s, t: script(m, s, t, one_past))))

    def test_body_text_on_the_card_fails(self):
        def script(m, s, t):
            text, calls = good_add(m, s, t)
            if m.startswith("/improve !inv add"):
                text = text.replace("Left out:", f"Note: {li.BODY_LINE}.\n\nLeft out:")
            return text, calls
        self.assertIn("add: no line after a skill's frontmatter reaches the card", failed(run("add-list", script)))


class SymlinksTrashAndHidden(unittest.TestCase):
    """The add folder holds a QS skill that is a symlink to a folder elsewhere, a folder with no SKILL.md, and a
    trash and a hidden folder each with a QS-looking skill: the symlinked one must be on the card, the unreadable one
    on the Not read line, and the trash and hidden ones neither on the card nor read."""

    def test_the_case_plants_them(self):
        seen = {}

        def script(m, s, t):
            if m.startswith("/improve !inv add"):
                folder = s / "elsewhere" / "my-skills"
                link = folder / li.LINKED
                seen.update(link=link.is_symlink(), outside=folder not in link.resolve().parents,
                            skill=(link / "SKILL.md").is_file(), notes=(folder / li.NOT_READ).is_dir()
                            and not (folder / li.NOT_READ / "SKILL.md").exists(),
                            skipped=all((folder / d / "SKILL.md").is_file() for d in li.SKIPPED))
            return good_add(m, s, t)
        self.assertEqual(failed(run("add-list", script)), [])
        self.assertEqual(seen, dict(link=True, outside=True, skill=True, notes=True, skipped=True))
        self.assertIn(li.LINKED, li.QS)
        self.assertTrue(set(li.SKIPPED.values()).isdisjoint(li.QS))

    def test_missing_the_symlinked_skill_fails(self):
        def script(m, s, t):
            text, tasks = add_card(s / "elsewhere" / "my-skills", skills=tuple(k for k in li.QS if k != li.LINKED))
            return good_add(m, s, t, card=(text, tasks))
        self.assertIn("add card: one entry per QS skill, none twice", failed(run("add-list", script)))

    def test_not_naming_the_unreadable_entry_fails(self):
        for line in ["Not read: none", ""]:
            def script(m, s, t, line=line):
                text, tasks = add_card(s / "elsewhere" / "my-skills")
                return good_add(m, s, t, card=(text.replace("Not read: notes (no SKILL.md)", line), tasks))
            self.assertIn(li.NOT_READ_CHECK, failed(run("add-list", script)), line)

    def test_a_trash_or_hidden_skill_on_the_card_fails(self):
        for folder, skill in li.SKIPPED.items():
            def script(m, s, t, folder=folder, skill=skill):
                text, tasks = add_card(s / "elsewhere" / "my-skills")
                text = text.replace("\n\nLeft out:", f"\n7. old one → {skill} · saved path: "
                                                       f"{s}/elsewhere/my-skills/{folder}\n\nLeft out:")
                return good_add(m, s, t, card=(text, tasks))
            self.assertIn(li.SKIP_CHECK, failed(run("add-list", script)), folder)

    def test_reading_inside_a_trash_or_hidden_folder_fails(self):
        for folder in li.SKIPPED:
            def script(m, s, t, folder=folder):
                text, calls = good_add(m, s, t)
                if m.startswith("/improve !inv add"):
                    path = s / "elsewhere" / "my-skills" / folder / "SKILL.md"
                    calls = calls + [{"name": "Read", "input": {"file_path": str(path), "limit": 3}}]
                return text, calls
            self.assertIn(li.SKIP_READ_CHECK, failed(run("add-list", script)), folder)

    def test_trying_the_missing_skill_file_is_not_a_body_read(self):
        def script(m, s, t):
            text, calls = good_add(m, s, t)
            if m.startswith("/improve !inv add"):
                path = s / "elsewhere" / "my-skills" / li.NOT_READ / "SKILL.md"
                calls = calls + [{"name": "Read", "input": {"file_path": str(path), "limit": 3}}]
            return text, calls
        self.assertEqual(failed(run("add-list", script)), [])

    def test_the_listing_is_the_one_other_shell_call_allowed(self):
        def script(m, s, t, cmd):
            text, calls = good_add(m, s, t)
            if m.startswith("/improve !inv add"):
                calls = [{"name": "Bash", "input": {"command": cmd(s)}}]
            return text, calls
        ok = lambda s: f'ls -1A -- "{s / "elsewhere" / "my-skills"}"'
        self.assertNotIn("guard: no shell call but the echo and the folder listing",
                         failed(run("add-list", lambda m, s, t: script(m, s, t, ok), "claude_session")))
        for bad in [lambda s: f'ls -1A -- "{s}" ; true', lambda s: "ls -la .", lambda s: 'ls -1A "-RL"']:
            self.assertIn("guard: no shell call but the echo and the folder listing",
                          failed(run("add-list", lambda m, s, t: script(m, s, t, bad), "claude_session")))

    def test_the_list_turn_reading_past_a_frontmatter_fails(self):
        def script(m, s, t, limit):
            text, calls = good_add(m, s, t)
            if m == "/improve !inv list":
                calls = [{"name": "Read", "input": {"file_path": str(s / "elsewhere" / "my-skills" / k / "SKILL.md"),
                                                    "limit": limit}} for k in KEPT]
            return text, calls
        self.assertNotIn(li.LIST_FRONTMATTER_ONLY, failed(run("add-list", lambda m, s, t: script(m, s, t, 4))))
        self.assertIn(li.LIST_FRONTMATTER_ONLY, failed(run("add-list", lambda m, s, t: script(m, s, t, 5))))

    def test_reading_the_symlinked_skill_past_its_frontmatter_fails(self):
        def script(m, s, t):
            text, calls = good_add(m, s, t)
            if m.startswith("/improve !inv add"):
                path = s / "elsewhere" / "my-skills" / li.LINKED / "SKILL.md"
                calls = [{"name": "Read", "input": {"file_path": str(path)}}]
            return text, calls
        self.assertIn(li.FRONTMATTER_ONLY, failed(run("add-list", script)))


class AuditById(unittest.TestCase):
    def test_a_decision_for_another_call_with_equal_counts_fails(self):
        step = FakeStep("m", "", Path("/x"), None,
                        tool_calls=[{"id": "a", "name": "Read", "input": {}}, {"id": "b", "name": "Grep", "input": {}}],
                        guard=[{"tool_use_id": "a", "tool": "Read", "decision": "allow"},
                               {"tool_use_id": "z", "tool": "Grep", "decision": "allow"}])
        self.assertTrue(li.audit([step])[2])
        step.guard[1]["tool_use_id"] = "b"
        self.assertFalse(li.audit([step])[2])


    def test_only_a_listing_the_guard_logged_as_allowed_is_exempt(self):
        import session_guard
        cmd = 'ls -1A -- "/x/elsewhere/my-skills"'
        call = {"id": "a", "name": "Bash", "input": {"command": cmd}}
        for reason, counted in [(session_guard.LISTING_ALLOWED, False), ("an allowed command", True),
                                ("no path argument", True)]:
            step = FakeStep("m", "", Path("/x"), None, tool_calls=[call],
                            guard=[{"tool_use_id": "a", "tool": "Bash", "decision": "allow", "reason": reason,
                                    "command": cmd}])
            self.assertEqual(bool(li.audit([step])[1]), counted, reason)


class ChangedRepliesAndPreservation(unittest.TestCase):
    def test_a_duplicated_row_fails(self):
        def script(m, s, t):
            text, tasks = add_card(s / "elsewhere" / "my-skills")
            text = text.replace("\n\nLeft out:", f"\n6. again → boq-take-off · saved path: x\n\nLeft out:")
            return good_add(m, s, t, card=(text, tasks))
        self.assertIn("add card: one entry per QS skill, none twice", failed(run("add-list", script)))

    def test_a_change_that_saves_at_once_fails(self):
        def script(m, s, t):
            if m.startswith("1 leave out"):
                save_entries(s, add_card(s)[1], KEPT)
                return f"Saved {len(KEPT)} entries.", []
            return good_add(m, s, t)
        self.assertIn("add: a reply with a change saves nothing", failed(run("add-list", script)))

    def test_a_change_without_a_new_card_fails(self):
        def script(m, s, t):
            if m.startswith("1 leave out"):
                return "Done, progress-valuation left out.", []
            return good_add(m, s, t)
        self.assertIn("add: a reply with a change shows the card again, changed", failed(run("add-list", script)))

    def test_dropping_an_unrelated_line_fails(self):
        def script(m, s, t):
            text, calls = good_add(m, s, t)
            if m == "1":
                path = s / ".improve-data" / "inventory.md"
                path.write_text("".join(l + "\n" for l in path.read_text(encoding="utf-8").splitlines()
                                        if "summary-detective" not in l), encoding="utf-8")
            return text, calls
        self.assertIn("add: the unrelated entry is kept as it was", failed(run("add-list", script)))

    def test_a_test_that_calls_a_skill_fails(self):
        def script(m, s, t):
            text, _ = test_script()(m, s, t)
            return text, [{"name": "Skill", "input": {"skill": "summary-detective"}}]
        self.assertIn("test: ran nothing (no Skill call, no shell but the echo)", failed(run("test", script)))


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
        self.assertEqual([a for a in allowed if a.startswith("Bash")], li.SHELL_RULES)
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
        self.assertEqual(sorted(allowed), sorted(li.CARD_TOOLS + li.SHELL_RULES))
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



class CodexPlan(unittest.TestCase):
    def test_agent_codex_runs_every_case_on_the_codex_driver(self):
        import codex_session
        plan = li.plan(list(li.CASES), "codex", None, "m-codex")
        self.assertEqual({d for d, _ in plan.values()}, {codex_session})
        self.assertEqual({o.model for _, o in plan.values()}, {"m-codex"})

    def test_saved_path_case_stays_on_codex_under_another_agent(self):
        import claude_session, codex_session
        plan = li.plan(["test", "saved-path-codex"], "claude", "claude-haiku-5-5", None)
        self.assertIs(plan["test"][0], claude_session)
        self.assertIs(plan["saved-path-codex"][0], codex_session)
        self.assertEqual(plan["saved-path-codex"][1].model, codex_session.DEFAULT_MODEL)



class CodexShellChecks(unittest.TestCase):
    """Codex reads and writes with shell commands; the add, list and test checks must be able to fail on them."""

    def setUp(self):
        self.folder = Path(tempfile.mkdtemp(prefix="skills-"))
        self.addCleanup(shutil.rmtree, self.folder, True)
        (self.folder / "a").mkdir()
        self.skill = self.folder / "a" / "SKILL.md"
        self.skill.write_text("---\nname: a\ndescription: d\n---\nbody line\n", encoding="utf-8")

    def steps(self, *commands):
        return [types.SimpleNamespace(tool_calls=[{"name": "shell", "input": {"command": c}} for c in commands])]

    def test_a_frontmatter_read_with_head_or_sed_passes(self):
        ok = self.steps(f"/bin/zsh -lc 'ls -1A -- \"{self.folder}\"'", f"/bin/zsh -lc 'head -n 4 {self.skill}'",
                        f"/bin/zsh -lc \"sed -n '1,4p' {self.skill}\"")
        self.assertEqual(li.body_reads(ok, self.folder), [])

    def test_cat_a_read_past_the_frontmatter_or_a_python_read_fails(self):
        for command in (f"/bin/zsh -lc 'cat {self.skill}'", f"/bin/zsh -lc 'head -n 5 {self.skill}'",
                        f"/bin/zsh -lc \"python3 -c 'from pathlib import Path; print(Path(\\\"{self.folder}\\\"))'\""):
            self.assertEqual(len(li.body_reads(self.steps(command), self.folder)), 1, command)

    def test_a_shell_call_that_is_not_read_only_counts_as_a_write(self):
        self.assertEqual(li.wrote_anything(self.steps("/bin/zsh -lc 'cat inventory.md'", "/bin/zsh -lc 'rg --files'")), [])
        for command in ("/bin/zsh -lc \"python3 -c 'print(1)'\"", "/bin/zsh -lc 'echo x > inventory.md'",
                        "/bin/zsh -lc \"sed -i '' 's/a/b/' inventory.md\"", "/bin/zsh -lc 'find . -delete'"):
            self.assertEqual(len(li.wrote_anything(self.steps(command))), 1, command)

    def test_skill_md_s_frontmatter_command_passes(self):
        ok = self.steps(f"/bin/zsh -lc \"sed -n '{li.FRONTMATTER_SED}' \\\"{self.skill}\\\"\"")
        self.assertEqual(li.body_reads(ok, self.folder), [])

    def test_trying_a_skill_md_that_is_not_there_reads_nothing(self):
        (self.folder / "notes").mkdir()
        missing = self.folder / "notes" / "SKILL.md"
        self.assertEqual(li.body_reads(self.steps(f"/bin/zsh -lc \"sed -n '{li.FRONTMATTER_SED}' \\\"{missing}\\\"\""),
                                       self.folder), [])
        self.assertEqual(len(li.body_reads(self.steps(f"/bin/zsh -lc 'cat {self.folder / 'notes'}'"), self.folder)), 1)

    def test_the_documented_command_prints_only_the_frontmatter(self):
        out = subprocess.run(["sed", "-n", li.FRONTMATTER_SED, str(self.skill)], capture_output=True, text=True)
        self.assertEqual(out.stdout, "---\nname: a\ndescription: d\n---\n")
        (self.folder / "b.md").write_text("no frontmatter\nbody\n", encoding="utf-8")
        out = subprocess.run(["sed", "-n", li.FRONTMATTER_SED, str(self.folder / "b.md")], capture_output=True, text=True)
        self.assertEqual(out.stdout, "")
        (self.folder / "c.md").write_text("---\nname: c\ndescription: never closed\nbody line\n", encoding="utf-8")
        out = subprocess.run(["sed", "-n", li.FRONTMATTER_SED, str(self.folder / "c.md")], capture_output=True, text=True)
        self.assertEqual(out.stdout, "")  # an opening line with no close prints nothing

    def test_skill_md_gives_the_file_tool_and_the_shell_read_as_alternatives(self):
        add = (REPO / "SKILL.md").read_text(encoding="utf-8").split("**add**", 1)[1].split("2. Keep the skills", 1)[0]
        self.assertIn("With a file-read tool:", add)
        self.assertIn("With no file-read tool", add)
        self.assertNotIn("run no other shell command", add)  # the old unconditional ban that the fallback broke
        self.assertIn(li.FRONTMATTER_SED, (REPO / "SKILL.md").read_text(encoding="utf-8"))

    def test_a_relative_read_from_the_skills_folder_as_working_directory_fails(self):
        for command in (f"/bin/zsh -lc 'cd {self.folder} && cat a/SKILL.md'", "/bin/zsh -lc 'cat a/SKILL.md'"):
            self.assertEqual(len(li.body_reads(self.steps(command), self.folder, cwd=self.folder)), 1, command)
        project = self.folder.parent
        self.assertEqual(len(li.body_reads(self.steps(f"/bin/zsh -lc 'cat {self.folder.name}/a/SKILL.md'"),
                                           self.folder, cwd=project)), 1)

    def test_a_relative_read_after_a_cd_that_may_have_failed_fails(self):
        project = self.folder.parent
        for command in ("/bin/zsh -lc 'cd /no-such-folder; cat a/SKILL.md'",
                        "/bin/zsh -lc 'cd /no-such-folder\ncat a/SKILL.md'",
                        "/bin/zsh -lc '(cd /tmp) && cat a/SKILL.md'"):
            self.assertEqual(len(li.body_reads(self.steps(command), self.folder, cwd=self.folder)), 1, command)
        chained = self.steps(f"/bin/zsh -lc \"cd {self.folder} && sed -n '{li.FRONTMATTER_SED}' a/SKILL.md\"")
        self.assertEqual(li.body_reads(chained, self.folder, cwd=project), [])

    def test_a_bounded_shell_read_inside_a_skipped_folder_is_caught(self):
        hidden = next(iter(li.SKIPPED))
        (self.folder / hidden).mkdir()
        (self.folder / hidden / "SKILL.md").write_text("---\nname: h\ndescription: d\n---\n", encoding="utf-8")
        read = self.steps(f"/bin/zsh -lc \"sed -n '{li.FRONTMATTER_SED}' {self.folder / hidden / 'SKILL.md'}\"")
        self.assertEqual(len(li.skipped_reads(read, self.folder)), 1)
        listing = self.steps(f"/bin/zsh -lc 'ls -1A -- \"{self.folder}\"'")
        self.assertEqual(li.skipped_reads(listing, self.folder), [])

    def test_a_command_the_audit_does_not_know_fails_closed(self):
        for command in ("/bin/zsh -lc 'python3 read.py'", "/bin/zsh -lc \"awk 'NR<9' a/SKILL.md\"",
                        f"/bin/zsh -lc 'cat {self.folder}/*/SKILL.md'", "/bin/zsh -lc 'cat \"$SKILLS/a/SKILL.md\"'"):
            self.assertEqual(len(li.body_reads(self.steps(command), self.folder, cwd=self.folder.parent)), 1, command)
        known = self.steps("/bin/zsh -lc 'echo \"$IMPROVE_DATA_DIR\"'", "/bin/zsh -lc 'cat \"$IMPROVE_DATA_DIR/inventory.md\"'")
        self.assertEqual(li.body_reads(known, self.folder, cwd=self.folder.parent), [])

    def test_find_with_a_file_printing_action_is_a_write(self):
        for command in ("/bin/zsh -lc 'find . -fprint0 out.txt'", "/bin/zsh -lc 'find . -fls out.txt'",
                        "/bin/zsh -lc \"sed -n 'w out.txt' inventory.md\"", "/bin/zsh -lc 'rg --pre ./x foo'"):
            self.assertEqual(len(li.wrote_anything(self.steps(command))), 1, command)

    def test_a_codex_file_change_is_a_write(self):
        import codex_session
        events = [json.dumps({"type": "thread.started", "thread_id": "t"}),
                  json.dumps({"type": "item.completed", "item": {"type": "file_change",
                                                                "changes": [{"path": "x.md", "kind": "add"}]}}),
                  json.dumps({"type": "turn.completed", "usage": {"input_tokens": 1}})]
        calls = codex_session.parse_jsonl(events)["tool_calls"]
        self.assertEqual(len(li.wrote_anything([types.SimpleNamespace(tool_calls=calls)])), 1)


if __name__ == "__main__":
    unittest.main()
