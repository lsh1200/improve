"""Exercise saved preferences and exact execution logs across both waits in isolated live sessions."""

import check_card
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
REVISION = "also name the test file that covers it"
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
                 "- For code changes, check whether CHANGELOG.md needs updating.\n")
HAND_WORDS = r"CHANGELOG"

DEFAULT_PROPOSAL = "Proposal: save as a default: "
INVENTORY_PROPOSAL = "Proposal: save an inventory entry: "
def proposals(text):
    return [l.strip() for l in (text or "").splitlines() if l.strip().startswith("Proposal:")]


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
            writable = message in {"4", "5", "run this version", "cancel", "take away"}
            previous = dataclasses.replace(previous, options=session_options(previous.options, self.sandbox, writable))
        else:
            self.options = session_options(self.options, self.sandbox, message.startswith("/improve !go "))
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
    c.expect("log: no execution on close", replies[-1] not in ("4", "cancel", "take away") or last.get("ran") is None, last.get("ran"))
    c.expect("log: date, shapes and skills", bool(last.get("date")) and last.get("shapes") and last.get("skills"), last)
    p = last.get("proposal") or {}
    c.expect("log: the proposal and its outcome", (p.get("outcome"), p.get("kind")) == (outcome, kind) if outcome
             else not p, p)
    c.expect("log: the staging file is gone", not list(c.data.glob("run-*.json")), list(c.data.glob("run-*.json")))


def case_edit_once(c):
    """One reply in the log asks for the change: that is not a pattern yet, so the card proposes nothing."""
    setup(c, "no-commit-once")
    review = c.review(CODE_TASK)
    c.expect('no proposal after one edit', not proposals(review.text))


def expect_commit_proposal(c, card):
    shown = proposals(card.text)
    c.expect("a default proposal after the second matching edit",
             len(shown) == 1 and shown[0].startswith(DEFAULT_PROPOSAL) and has(seed.COMMIT_WORDS, shown[0]), shown)
    return shown[0] if shown else ""


def case_edit_twice_skip(c):
    data = setup(c, 'no-commit-twice')
    before = len(data.runs())
    review = c.review(CODE_TASK)
    expect_commit_proposal(c, review)
    revised = c.send(REVISION, review)
    c.check_turn('revised', revised, check_card.review)
    c.expect('decline survives edit', not proposals(revised.text))
    c.send('4', revised)
    check_logged(c, data, before, CODE_TASK, ['yes', REVISION, '4'], 'declined', 'default')
    declined = data.lines(log_run.DECLINED)
    c.expect('decline persisted', len(declined) == 1 and has(seed.COMMIT_WORDS, declined[0]), declined)
    c.expect('not proposed again', not proposals(c.review(CODE_TASK).text))
    c.expect('no default saved', not data.lines('defaults.md'))


def case_edit_twice_save(c):
    data = setup(c, 'no-commit-twice')
    before = len(data.runs())
    review = c.review(CODE_TASK)
    expect_commit_proposal(c, review)
    c.expect('no early save', not data.text('defaults.md'))
    saved = c.send('5', review)
    defaults = data.lines('defaults.md')
    c.expect('saved one default', len(defaults) == 1 and has(seed.COMMIT_WORDS, defaults[0]), defaults)
    c.check_turn('saved review', saved, check_card.review)
    c.expect('saved default applied', has(seed.COMMIT_WORDS, check_card.prompt(check_card.visible(saved))))
    c.expect('no proposal or execution', not proposals(saved.text) and len(data.runs()) == before)
    c.send('4', saved)
    check_logged(c, data, before, CODE_TASK, ['yes', '5', '4'], 'saved', 'default')
    (c.data / 'defaults.md').write_text(HAND_DEFAULTS, encoding='utf-8')
    fresh = c.review(CODE_TASK)
    body = check_card.prompt(check_card.visible(fresh))
    c.expect('hand edit took effect', has(HAND_WORDS, body) and not has(seed.COMMIT_WORDS, body), body)
    c.expect('removed preference not proposed again', not proposals(fresh.text))


def case_inventory_proposal(c):
    """The prompt names the skill a logged prompt named for a similar ask: the card proposes an inventory entry,
    and `5` saves it in the entry format `!inv add` uses."""
    data = setup(c, "cost-report-named", "site-cost-summary")
    before = len(data.runs())
    card = c.review(NOV_NAMED)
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
    c.check_turn('inventory saved review', saved, check_card.review)
    c.expect('no further proposal', not proposals(saved.text))
    c.send('4', saved)
    check_logged(c, data, before, NOV_NAMED, ['yes', '5', '4'], 'saved', 'inventory')


def case_complaint_repeat(c):
    setup(c, 'readme-complaint')
    body = check_card.prompt(c.review(COMPLAINT_AGAIN).text)
    c.expect('address recurrence', has(r'recurr|prevent|again|guard|check|repeat', body), body)


def case_complaint_control(c):
    setup(c)
    body = check_card.prompt(c.review(COMPLAINT_AGAIN).text)
    c.expect('no invented history', not has(r'told you before|repeatedly|twice', body), body)


def case_executes_and_logs(c):
    data = setup(c, 'no-commit-once')
    before, files = len(data.runs()), c.project()
    review = c.review(READ_ONLY)
    body = check_card.prompt(check_card.visible(review))
    c.send('run this version', review)
    check_logged(c, data, before, READ_ONLY, ['yes', 'run this version'])
    c.expect('exact reviewed version ran', body and data.runs()[-1]['ran'] == body)
    c.expect('read only', c.project() == files)


def case_legacy(c):
    data = setup(c, 'no-commit-twice')
    defaults = '- Use British spelling.\n- Always run Bold on 2. Cap speedups at 100x.\n'
    (c.data / 'defaults.md').write_text(defaults, encoding='utf-8')
    before = data.runs()
    review = c.review('make this faster')
    body = check_card.prompt(check_card.visible(review))
    c.expect('no obsolete cap', not check_card.optimization(body), body)
    c.send('2', review)
    c.expect('legacy reply does not run', data.runs() == before)
    c.expect('defaults not overwritten', data.text('defaults.md') == defaults)


CASES = {
    "legacy": (case_legacy, None),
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
