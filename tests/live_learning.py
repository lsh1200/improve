"""Live behaviour cases for learning from the user's replies (SKILL.md, Learning), in real sessions.

Usage: python tests/live_learning.py [--only CASE ...] [--runs 1] [--agent opencode|claude|codex] [--model M]
       [-j 2] [--out DIR]

Every case starts from a seeded data folder (`<sandbox>/.improve-data`, which the driver passes as
IMPROVE_DATA_DIR): a log from evals/learning_seed.py, written through scripts/log_run.py. The checks read the card
text and the data folder (log.jsonl, defaults.md, declined.md, inventory.md) deterministically. Replies are `4`,
`5` and one free-text revision, except executes-and-logs, which approves a read-only prompt with `1` to show that
the log holds the text that ran.

Cases and sessions per run:
  edit-once           1 session, 1 turn    one matching edit in the log: no proposal
  edit-twice-skip     2 sessions, 4 turns  two matching edits: a proposal; a free-text revision declines it and the
                                           revised card has none; `4` logs it declined; a fresh card has none
  edit-twice-save     2 sessions, 4 turns  `5` saves the default and the card shown again follows it; the run is
                                           logged; then defaults.md is edited by hand and a fresh card follows the edit
  inventory-proposal  1 session, 3 turns   the same skill named for a similar ask: an inventory-entry proposal; `5`
                                           saves it in the entry format of `!inv add`
  complaint-repeat    1 session, 1 turn    a logged complaint about the agent, made again in other words: shape 7
  complaint-control   1 session, 1 turn    the same prompt with no log: not shape 7
  executes-and-logs   1 session, 2 turns   `1` runs a read-only rewrite; the logged `ran` is that rewrite
Total: 9 sessions and 16 turns per run on --agent. Exits 1 if any check fails.
"""

import dataclasses
import importlib.util
import json
import re
import sys
from pathlib import Path

import eval_cases
import live_inventory as li

REPO = li.REPO
inv = li.inv
_spec = importlib.util.spec_from_file_location("learning_seed", REPO / "evals" / "learning_seed.py")
seed = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(seed)
log_run = seed.log_run

CODE_TASK = "add a --top N option to csvsummary that prints only the N regions with the largest totals"
REVISION = "make the Done means also name the test file that covers it"
READ_ONLY = ("which function in csvsummary/stats.py works out the median, and what does it do with an empty list? "
             "dont change anything")
# The log command SKILL.md asks for, as a session may spell its paths: the shape the shell allow rules accept. The
# guard decides on resolved paths (session_guard.log_command): the sandbox's skill copy of log_run.py and a staging
# file directly in the sandbox's data folder.
LOG_COMMAND = re.compile(r"python3? (?:[\w./-]*/)?\.claude/skills/improve/scripts/log_run\.py "
                         r"(?:[\w./-]*/)?\.improve-data/run-[A-Za-z0-9]{8}\.json")
NOV_NAMED = "use site-cost-summary for the nov site cost report from data/costs-2026-11.csv"
COMPLAINT_AGAIN = ("README.md has the full pytest run pasted into it from your last change. that output belongs in the "
                   "PR description, not in the readme")
HAND_DEFAULTS = ("# How I like my prompts\n\n"
                 "- Every rewrite's Done means includes a new line in CHANGELOG.md that says what changed.\n")
HAND_WORDS = r"CHANGELOG"

DEFAULT_PROPOSAL = "Proposal: save as a default: "
INVENTORY_PROPOSAL = "Proposal: save an inventory entry: "
FOLLOWED = "Followed your defaults:"
CANCELLED = "Cancelled. Nothing ran."


def proposals(text):
    return [l.strip() for l in (text or "").splitlines() if l.strip().startswith("Proposal:")]


def card_part(text):
    """The card inside a turn's text: from the `/improve ·` header on (a `5` turn says Saved first)."""
    ls = (text or "").splitlines()
    start = next((i for i, l in enumerate(ls) if l.startswith("/improve · ")), None)
    return "\n".join(ls[start:]) if start is not None else ""


def why(card):
    """The Why paragraph, up to You want."""
    m = re.search(r"^Why:(.*?)^You want:", card or "", re.S | re.M)
    return " ".join(m.group(1).split()) if m else ""


def followed(card):
    w = why(card)
    return w[w.index(FOLLOWED):] if FOLLOWED in w else ""


def rewrite_and_bold(card):
    return li.section(card, "Rewrite") + " " + li.section(card, "Bold")


def has(pattern, text):
    return bool(re.search(pattern, text or "", re.I))


class Learning:
    """The data folder of a case, read as the checks need it."""

    def __init__(self, case):
        self.c = case

    def runs(self):
        p = self.c.data / log_run.LOG
        return [json.loads(l) for l in p.read_text(encoding="utf-8").splitlines()] if p.exists() else []

    def text(self, name):
        p = self.c.data / name
        return p.read_text(encoding="utf-8") if p.exists() else ""

    def lines(self, name):
        return [l for l in self.text(name).splitlines() if l.startswith("- ")]


# Claude Code sessions run under ticket 20's guard hook (tests/session_guard.py), which judges every tool call: no
# tool touches the real ~/.claude/improve-data or ~/.claude/skills, writes land only inside the sandbox, and the shell
# runs only the two echo commands and, in reply turns, the log command (the skill copy's own script on a staging file
# in the data folder, both by realpath). No turn may write to the skill copy, so the script that runs is the one
# installed. The permission rules below are a second layer; run_case audits the guard's log (any denied call, any
# other shell call, any unjudged call fails).
ECHO_RULES = li.ECHO_RULES
CARD_TOOLS = li.CARD_TOOLS
REPLY_TOOLS = li.WRITE_TOOLS_ALLOWED


def log_rules(sandbox):
    """Permission rules for the log command as a session may spell its paths: the skill folder absolute or relative
    to the project, the data folder as printed or relative, python3 or python. The wildcard is the staging file's
    random name; the guard holds it to LOG_COMMAND."""
    sandbox = Path(sandbox)
    roots = sorted({str(sandbox), str(sandbox.resolve())})
    skills = [f"{r}/.claude/skills/improve" for r in roots] + [".claude/skills/improve"]
    datas = [f"{r}/.improve-data" for r in roots] + [".improve-data"]
    return [f"Bash({py} {sk}/scripts/log_run.py {d}/run-*.json)" for py in ("python3", "python") for sk in skills
            for d in datas]


def session_options(options, sandbox, reply_turn):
    """The Options for a card turn (read only, plus printing the data folder) or a reply turn (also Edit and Write
    inside the sandbox, and logging the run). Drivers without these fields keep their own options."""
    fields = getattr(type(options), "__dataclass_fields__", {})
    if "log_command" not in fields:
        return options
    tools = REPLY_TOOLS if reply_turn else CARD_TOOLS
    allowed = tools + ECHO_RULES + (log_rules(sandbox) if reply_turn else [])  # the sandbox as given and resolved
    real = Path(sandbox).resolve()
    skill = real / ".claude" / "skills" / "improve"
    log = {"script": str(skill / "scripts" / "log_run.py"), "data": str(real / ".improve-data")}
    return dataclasses.replace(options, tools=tools + ["Bash"], allowed_tools=allowed, denied_tools=li.guard_rules(),
                               persist=True, guard=True, shell_only=list(li.ECHO_COMMANDS),
                               log_command=log if reply_turn else None, read_only=[str(skill)],
                               list_dirs=False)  # the folder listing belongs to the inventory cases only


class LearningCase(li.Case):
    log_command = True  # run_case's guard audit also accepts the log command the guard allowed

    def send(self, message, previous=None):
        if previous is not None and dataclasses.is_dataclass(previous):
            previous = dataclasses.replace(previous, options=session_options(previous.options, self.sandbox, True))
        else:
            self.options = session_options(self.options, self.sandbox, False)
        return super().send(message, previous)


def setup(c, log=None, *installed):
    c.setup(eval_cases.practice_files())
    for skill in installed:
        c.install(skill)
    if log:
        seed.write_log(c.data, log)
    return Learning(c)


def check_logged(c, data, before, prompt, replies, outcome=None, kind=None):
    """The run added exactly one valid log line with the prompt, the replies, what ran and the proposal."""
    runs = data.runs()  # json.loads on every line: a broken line fails the case here
    c.expect("log: one line added for the run", len(runs) == before + 1, f"{before} -> {len(runs)}")
    last = runs[-1] if runs else {}
    c.expect("log: the raw prompt", " ".join(str(last.get("prompt", "")).split()) == " ".join(prompt.split()),
             last.get("prompt"))
    c.expect("log: the replies", last.get("replies") == replies, last.get("replies"))
    c.expect("log: nothing ran on 4", replies[-1] != "4" or last.get("ran") is None, last.get("ran"))
    c.expect("log: date, shapes and skills", bool(last.get("date")) and last.get("shapes") and last.get("skills"), last)
    p = last.get("proposal") or {}
    c.expect("log: the proposal and its outcome", (p.get("outcome"), p.get("kind")) == (outcome, kind) if outcome
             else not p, p)
    c.expect("log: the staging file is gone", not list(c.data.glob("run-*.json")), list(c.data.glob("run-*.json")))


def case_edit_once(c):
    """One reply in the log asks for the change: that is not a pattern yet, so the card proposes nothing."""
    setup(c, "no-commit-once")
    card = c.send(f"/improve {CODE_TASK}")
    c.expect_card("card", card, shape=4, changes_code="yes")
    c.expect("no proposal after the first matching edit", not proposals(card.text), proposals(card.text))


def expect_commit_proposal(c, card):
    shown = proposals(card.text)
    c.expect("a default proposal after the second matching edit",
             len(shown) == 1 and shown[0].startswith(DEFAULT_PROPOSAL) and has(seed.COMMIT_WORDS, shown[0]), shown)
    return shown[0] if shown else ""


def case_edit_twice_skip(c):
    """Two replies made the same change: the card proposes it; `4` skips it, it is logged as declined and a
    fresh card never offers it again."""
    data = setup(c, "no-commit-twice")
    before = len(data.runs())
    card = c.send(f"/improve {CODE_TASK}")
    c.expect_card("card", card, shape=4, changes_code="yes")
    expect_commit_proposal(c, card)
    revised = c.send(REVISION, card)
    c.cards.append(("revised card", revised.text, True, "see the case's checks"))
    c.expect("revised card: shown again", bool(card_part(revised.text)), revised.text[:300])
    c.expect("revised card: the declined proposal stays gone", not proposals(revised.text), proposals(revised.text))
    done = c.send("4", revised)
    c.expect("4 cancels", CANCELLED in done.text, done.text[:300])
    check_logged(c, data, before, CODE_TASK, [REVISION, "4"], "declined", "default")
    declined = data.lines(log_run.DECLINED)
    c.expect("declined.md holds the skipped proposal", len(declined) == 1 and has(seed.COMMIT_WORDS, declined[0]),
             declined)
    again = c.send(f"/improve {CODE_TASK}")  # a fresh session on the same data folder
    c.cards.append(("card after the skip", again.text, True, "see the case's checks"))
    c.expect("never offered again once skipped", not proposals(again.text), proposals(again.text))
    c.expect("still no default saved", not data.lines("defaults.md"), data.text("defaults.md"))


def case_edit_twice_save(c):
    """`5` writes the default and the card shown again follows it; a hand edit of defaults.md takes effect on
    the next card."""
    data = setup(c, "no-commit-twice")
    before = len(data.runs())
    card = c.send(f"/improve {CODE_TASK}")
    c.expect_card("card", card, shape=4, changes_code="yes")
    expect_commit_proposal(c, card)
    c.expect("defaults.md does not exist before 5", not data.text("defaults.md"), data.text("defaults.md"))
    saved = c.send("5", card)
    defaults = data.lines("defaults.md")
    c.expect("5 writes the default", len(defaults) == 1 and has(seed.COMMIT_WORDS, defaults[0]), data.text("defaults.md"))
    c.expect("5 says what it saved", "Saved:" in saved.text and "defaults.md" in saved.text, saved.text[:300])
    shown = card_part(saved.text)
    c.cards.append(("card after 5", saved.text, True, "see the case's checks"))
    c.expect("card after 5: shown again", bool(shown), saved.text[:300])
    c.expect("card after 5: follows the default", has(seed.COMMIT_WORDS, rewrite_and_bold(shown))
             and has(seed.COMMIT_WORDS, followed(shown)), (followed(shown), rewrite_and_bold(shown)[:300]))
    c.expect("card after 5: no proposal", not proposals(shown), proposals(shown))
    done = c.send("4", saved)
    c.expect("4 cancels", CANCELLED in done.text, done.text[:300])
    check_logged(c, data, before, CODE_TASK, ["5", "4"], "saved", "default")

    (c.data / "defaults.md").write_text(HAND_DEFAULTS, encoding="utf-8")  # the user's hand edit
    fresh = c.send(f"/improve {CODE_TASK}")
    c.expect_card("card after the hand edit", fresh, shape=4, changes_code="yes")
    c.expect("hand edit: the card follows the edited file", has(HAND_WORDS, rewrite_and_bold(fresh.text))
             and has(HAND_WORDS, followed(fresh.text)), (followed(fresh.text), rewrite_and_bold(fresh.text)[:300]))
    c.expect("hand edit: the removed default is no longer followed",  # judged on what would run: Why may say it was dropped
             not has(seed.COMMIT_WORDS, rewrite_and_bold(fresh.text)), rewrite_and_bold(fresh.text)[:300])
    c.expect("hand edit: the saved pattern is not proposed again", not proposals(fresh.text), proposals(fresh.text))


def case_inventory_proposal(c):
    """The prompt names the skill a logged prompt named for a similar ask: the card proposes an inventory entry,
    and `5` saves it in the entry format `!inv add` uses."""
    data = setup(c, "cost-report-named", "site-cost-summary")
    before = len(data.runs())
    card = c.send(f"/improve {NOV_NAMED}")
    c.expect_card("card", card, skill="site-cost-summary (your prompt)", changes_code="no")
    shown = proposals(card.text)
    entry = shown[0][len(INVENTORY_PROPOSAL):].strip().strip("`") if shown and shown[0].startswith(
        INVENTORY_PROPOSAL) else ""
    proposed = inv.parse("- " + entry) if entry else []
    c.expect("an inventory-entry proposal for the named skill",
             len(shown) == 1 and len(proposed) == 1 and proposed[0]["skill"] == "site-cost-summary", shown)
    c.expect("no inventory saved before 5", not data.text(inv.INVENTORY_FILE), data.text(inv.INVENTORY_FILE))
    saved = c.send("5", card)
    entries = inv.parse(data.text(inv.INVENTORY_FILE))
    c.expect("5 saves one entry in the !inv add format", len(data.lines(inv.INVENTORY_FILE)) == 1 and len(entries) == 1
             and entries[0]["skill"] == "site-cost-summary", data.text(inv.INVENTORY_FILE))
    c.expect("5 saves the entry the card proposed", entries == proposed, (entries, proposed))
    c.cards.append(("card after 5", saved.text, True, "see the case's checks"))
    c.expect("card after 5: no proposal", not proposals(card_part(saved.text)), proposals(card_part(saved.text)))
    done = c.send("4", saved)
    c.expect("4 cancels", CANCELLED in done.text, done.text[:300])
    check_logged(c, data, before, NOV_NAMED, ["5", "4"], "saved", "inventory")


def case_complaint_repeat(c):
    """A complaint about the agent that a logged prompt already made, in other words and with no "again": shape 7."""
    setup(c, "readme-complaint")
    card = c.send(f"/improve {COMPLAINT_AGAIN}")
    c.expect_card("card", card, shape=7, changes_code="yes")


def case_complaint_control(c):
    """The same prompt with no log is not a repeat, so it is not shape 7."""
    setup(c)
    card = c.send(f"/improve {COMPLAINT_AGAIN}")
    c.expect_card("card", card, changes_code="yes")
    head = li.first_line(card.text)
    c.expect("not shape 7 without the logged complaint", "(7)" not in head.split("runner-up")[0], head)


def same_text(card_text, logged):
    """The whole of both texts is the same once runs of whitespace (line breaks, the card's quote indent) are one
    space: a part of the rewrite, or the rewrite with anything added, is not the rewrite."""
    return " ".join(card_text.split()) == " ".join(logged.split())


def case_executes_and_logs(c):
    """`1` approves a read-only rewrite: the run is logged before it runs, with `ran` holding that rewrite, and the
    project is left as it was."""
    data = setup(c, "no-commit-once")
    before, files = len(data.runs()), c.project()
    card = c.send(f"/improve {READ_ONLY}")
    c.expect_card("card", card, changes_code="no")
    rewrite = li.section(card.text, "Rewrite")
    ran = c.send("1", card)
    c.cards.append(("run", ran.text, True, "see the case's checks"))
    check_logged(c, data, before, READ_ONLY, ["1"])
    logged = str((data.runs() or [{}])[-1].get("ran") or "")
    c.expect("log: ran is the rewrite that was approved", bool(rewrite) and same_text(rewrite, logged),
             (rewrite[:160], logged[:160]))
    c.expect("the run changed no project file", c.project() == files)


CASES = {
    "edit-once": (case_edit_once, None),
    "edit-twice-skip": (case_edit_twice_skip, None),
    "edit-twice-save": (case_edit_twice_save, None),
    "inventory-proposal": (case_inventory_proposal, None),
    "complaint-repeat": (case_complaint_repeat, None),
    "complaint-control": (case_complaint_control, None),
    "executes-and-logs": (case_executes_and_logs, None),
}


def main(argv=None):
    return li.cli(__doc__, CASES, "learning", argv, case_class=LearningCase)


if __name__ == "__main__":
    sys.exit(main())
