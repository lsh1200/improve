"""Check an /improve review card against the spec's fixed rules.

Usage: python tests/check_card.py [--shape <number or name>] [--runner-up <shape or none>]
       [--skill <text>] [--already-strong] [--send-yourself] [--changes-code yes|no] [--lead yes|no]
       [--lead-term TERM ...] [--checks-change yes|no] [--prompt-file FILE] [--parts N] [--expect EXPECT_JSON]
       [CARD_FILE]
Reads the card from CARD_FILE, or from stdin when no file is given. Prints one
"PASS <rule>", "FAIL <rule>: <detail>" or "SKIP <rule>: <why>" line per rule and exits 1
if any rule fails. A rule is skipped only when it needs an expectation that was not given
(the raw prompt, or whether the task changes code).

To add a rule, write a function (card, args) -> detail-or-None and append it to RULES.
Return Skip("why") when the rule cannot be judged from what was given.
"""

import argparse
import itertools
import json
from argparse import Namespace
import re
import sys

SHAPES = {
    1: "Find the words",
    2: "Align first",
    3: "Look, don't touch",
    4: "Just do it",
    5: "Aim high",
    6: "Run while I'm away",
    7: "Make the mistake impossible",
    8: "Catch me up",
    9: "Map the states",
    10: "Save it as a skill",
    11: "Check the number",
    12: "Clean up the old",
}

HEADER_PREFIX = "/improve · "


def _find_line(lines, pattern, start=0):
    for i in range(start, len(lines)):
        if re.match(pattern, lines[i]):
            return i
    return None


def section_order(card, args):
    """Header -> Why -> You want -> Rewrite -> Bold -> reply line, each present once in that order.

    Other sections (Words, a learning proposal, "Send this yourself") may sit between them."""
    lines = card.strip().splitlines()
    sections = [
        ("header", re.escape(HEADER_PREFIX)),
        ("Why", r"Why:"),
        ("You want", r"You want:"),
        ("Rewrite", r"Rewrite\s*$"),
        ("Bold", r"Bold\s*$"),
        ("reply line", r"Reply:"),
    ]
    found = []
    for name, pattern in sections:
        idx = _find_line(lines, pattern)
        if idx is None:
            return f"missing {name}"
        found.append((idx, name))
    if lines and not lines[0].startswith(HEADER_PREFIX):
        return "the card does not start with the header"
    if [n for _, n in sorted(found)] != [n for n, _ in sections]:
        return "order is " + " -> ".join(n for _, n in sorted(found))
    for idx, name in found:
        if name in ("Rewrite", "Bold"):
            body = next((l for l in lines[idx + 1:] if l.strip()), "")
            if not body.startswith(">"):
                return f"{name} has no quoted text under it"
    return None


REPLY_OPTIONS = ("1 Run", "2 Run bold", "3 Edit", "4 Cancel")
SEND_YOURSELF = "Send this yourself:"
# A multi-part card names the part the user-only skill belongs to: "Send this yourself (part 2):".
SEND_YOURSELF_LINE = re.compile(r"^Send this yourself(?: \(part \d+\))?:")
SEND_YOURSELF_REPLY = "Reply: 1 Run the written-out version · 2 Run it bold · 4 Cancel"


def _is_send_yourself(card):
    return any(SEND_YOURSELF_LINE.match(l) for l in card.splitlines())


def reply_line(card, args):
    """The card ends on the reply line, which offers every reply the card supports: `2` exactly when it has a Bold
    version (a card whose Bold is a None: line, or every part's is, offers no `2`)."""
    lines = [l for l in card.strip().splitlines() if l.strip()]
    if not lines or not lines[-1].startswith("Reply:"):
        return "the last line is not the reply line"
    options = ("1 Run", "2 Run", "4 Cancel") if _is_send_yourself(card) else REPLY_OPTIONS
    offered = _bold_offered(card)
    if not offered:
        options = tuple(o for o in options if not o.startswith("2 "))
        if re.search(r"(?:^|· )2 Run", lines[-1]):
            return "the reply line offers 2, but the card's Bold is a None: line"
    missing = [o for o in options if o not in lines[-1]]
    if missing:
        return "reply line lacks " + ", ".join(missing)
    return None


def done_means(card, args):
    """The Rewrite has a Done means (Bold's own Done means only adds to it)."""
    return None if "Done means:" in "\n".join(_block(card, "Rewrite") or []) else 'no "Done means:" in the Rewrite'


def _prose(card):
    """The card without inline code spans, so names in code are not judged as wording."""
    return re.sub(r"`[^`\n]*`", "", card)


PLACEHOLDER = re.compile(
    r"‹[^›\n]*›"                                   # ‹anything›
    r"|\[(?:\.\.\.|…)\]|\{(?:\.\.\.|…)\}"          # [...] {...}
    r"|\[[^\]\n]*(?:\.\.\.|…)[^\]\n]*\](?!\()"     # [your file ...]
    r"|\{[^}\n]*(?:\.\.\.|…)[^}\n]*\}"
    # Descriptive words in brackets: [input file], {input file}, [FILE_NAME], {PATH}.
    # A single lower-case identifier such as {name} is left alone: in a card it is quoted code.
    r"|\[[A-Za-z][A-Za-z_-]* [A-Za-z _-]*\](?!\()|\[[A-Z][A-Z_]+\](?!\()"
    r"|\{[A-Za-z][A-Za-z_-]* [A-Za-z _-]*\}|\{[A-Z][A-Z_]+\}"
)


def no_placeholders(card, args):
    hits = PLACEHOLDER.findall(_prose(card))
    return ("placeholder " + ", ".join(repr(h) for h in hits)) if hits else None


THINKING = re.compile(
    r"show (?:me )?your (?:reasoning|work|thinking)|explain your reasoning|think (?:step[- ]by[- ]step|carefully|hard|deeply|through)"
    r"|step[- ]by[- ]step reasoning|reason step[- ]by[- ]step|ultrathink|<thinking>|let'?s think",
    re.IGNORECASE,
)


def no_thinking(card, args):
    hits = THINKING.findall(card)
    return ("thinking instruction " + ", ".join(repr(h) for h in hits)) if hits else None


EMPHASIS_WORDS = re.compile(r"\b(?:MUST|NEVER|ALWAYS|IMPORTANT|CRITICAL|REQUIRED|SHOULD|DO NOT|DON'T|NOTE|WARNING)\b")
SHOUTING = re.compile(r"\b[A-Z]{2,}[A-Z']*(?:\s+[A-Z]{2,}[A-Z']*)+\b")


def no_caps(card, args):
    prose = _prose(card)
    # Two short acronyms side by side ("HTTP API") are names; a run of caps with a long word or 3+ words shouts.
    shouts = [h for h in SHOUTING.findall(prose) if len(h.split()) >= 3 or any(len(w) >= 5 for w in h.split())]
    hits = EMPHASIS_WORDS.findall(prose) + shouts
    return ("caps " + ", ".join(sorted(set(repr(h) for h in hits)))) if hits else None


def _header_fields(card):
    """The header split on ' · ' after the '/improve · ' prefix, or None without a header."""
    first = card.strip().splitlines()[0] if card.strip() else ""
    if not first.startswith(HEADER_PREFIX):
        return None
    return [f.strip() for f in first[len(HEADER_PREFIX):].split(" · ")]


def _shape_label(number):
    return f"{SHAPES[number]} ({number})"


def _shape_of(card, args):
    """The expected shape, or the header's when none is expected (the 12-shape rules are checked against it)."""
    if getattr(args, "shape", None) is not None:
        return args.shape
    m = re.search(r"\((\d{1,2})\)$", (_header_fields(card) or [""])[0])
    return int(m.group(1)) if m and int(m.group(1)) in SHAPES else None


def shape(card, args):
    """The header's first field names the expected shape, as 'Name (n)'; a multi-part card's parts name theirs."""
    fields = _header_fields(card)
    if fields is None:
        return "no header"
    if _part_count(card) is not None:
        if getattr(args, "shape", None) is not None:
            return f"expected one part of shape {_shape_label(args.shape)!r}, the card has {_part_count(card)} parts"
        return None  # each part line's shape is judged by the parts rule
    if getattr(args, "shape", None) is None:
        labels = [_shape_label(n) for n in SHAPES]
        return None if fields[0] in labels else f"header shape {fields[0]!r} is not a shape"
    expected = _shape_label(args.shape)
    return None if fields[0] == expected else f"expected {expected!r}, header says {fields[0]!r}"


def already_strong(card, args):
    """'already strong' sits in the header exactly when the prompt is labelled already strong."""
    fields = _header_fields(card) or []
    marked = "already strong" in fields
    if marked == bool(getattr(args, "already_strong", False)):
        return None
    return "header lacks 'already strong'" if getattr(args, "already_strong", False) else "header says 'already strong'"


def runner_up(card, args):
    """The header names a runner-up shape as 'Name (n)', or 'none'; it matches --runner-up when given."""
    if _part_count(card) is not None:
        return None  # a multi-part card names a shape per part and no runner-up
    fields = _header_fields(card) or []
    value = next((f[len("runner-up:"):].strip() for f in fields if f.startswith("runner-up:")), None)
    if value is None:
        return "no 'runner-up:' in the header"
    labels = {_shape_label(n): n for n in SHAPES}
    if value != "none" and value not in labels:
        return f"runner-up {value!r} is not a shape"
    if getattr(args, "runner_up", None) is not None:
        expected = "none" if args.runner_up == 0 else _shape_label(args.runner_up)
        if value != expected:
            return f"expected runner-up {expected!r}, header says {value!r}"
    return None


SKILL_SOURCES = ("built-in", "your inventory", "your prompt")


def skill(card, args):
    """The header ends with 'Skill: <skill> (<source>)'; the skill matches --skill when given.
    On a multi-part card the part lines carry the skills (the parts rule checks their sources)."""
    if _part_count(card) is not None:
        values = [line[2] for line in _part_lines(card).values()]
        if getattr(args, "skill", None) and not any(args.skill in v for v in values):
            return f"expected a part's skill to name {args.skill!r}, the parts say {values!r}"
        return None
    fields = _header_fields(card) or []
    starts = [i for i, f in enumerate(fields) if f.startswith("Skill:")]
    if not starts:
        return "no 'Skill:' in the header"
    value = " · ".join(fields[starts[0]:])[len("Skill:"):].strip()
    m = re.search(r"\(([^()]*)\)$", value)
    if not m or m.group(1) not in SKILL_SOURCES:
        return f"skill {value!r} does not end with its source, one of " + ", ".join(f"({s})" for s in SKILL_SOURCES)
    if getattr(args, "skill", None) and args.skill not in value:
        return f"expected the skill to name {args.skill!r}, header says {value!r}"
    return None


def send_yourself(card, args):
    """A slash-only skill shows 'Send this yourself: `/skill ...`' and replies 1, 2 or 4 only."""
    lines = [l for l in card.strip().splitlines() if l.strip()]
    line = next((l for l in lines if SEND_YOURSELF_LINE.match(l)), None)
    if line is None:
        return "no 'Send this yourself:' line" if getattr(args, "send_yourself", False) else None
    if not re.search(r"`/[^`\s]+[^`]*`", line):
        return "the 'Send this yourself:' line has no `/skill ...` command in code"
    expected = SEND_YOURSELF_REPLY if _bold_offered(card) else SEND_YOURSELF_REPLY.replace(" · 2 Run it bold", "")
    if lines[-1].strip() not in (expected, expected + " · " + PROPOSAL_REPLY):
        return f"reply line should be {expected!r} (with ' · {PROPOSAL_REPLY}' after a proposal)"
    return None


PROPOSAL = "Proposal:"
PROPOSAL_REPLY = "5 Save the proposal"


def proposal(card, args):
    """At most one learning proposal, just above the reply line, and `5` offered only with one."""
    lines = [l for l in card.strip().splitlines() if l.strip()]
    shown = [i for i, l in enumerate(lines) if l.startswith(PROPOSAL)]
    offers_5 = bool(lines) and PROPOSAL_REPLY in lines[-1]
    if len(shown) > 1:
        return f"{len(shown)} proposals; a card shows at most one"
    if shown and shown[0] != len(lines) - 2:
        return "the proposal is not the line just above the reply line"
    if shown and not offers_5:
        return f"a proposal is shown but the reply line lacks {PROPOSAL_REPLY!r}"
    if not shown and offers_5:
        return "the reply line offers 5 with no proposal on the card"
    return None


class Skip(str):
    """A rule that could not be judged: printed as SKIP, never counted as a pass or a fail."""


def _block(card, header):
    """The quoted lines under a section header ("Rewrite", "Bold"), without their "> " marks, or None."""
    lines = card.strip().splitlines()
    start = _find_line(lines, rf"{header}\s*$")
    if start is None:
        return None
    out = []
    for line in lines[start + 1:]:
        if line.startswith(">"):
            out.append(line[1:].lstrip())
        elif line.strip():
            break
    return out


def _flat(lines):
    """Block lines joined into one string, so a sentence wrapped across lines still matches."""
    return re.sub(r"\s+", " ", " ".join(lines or [])).strip()


def _has(text, phrase):
    return phrase in text or phrase in text.replace(" ", "")


# The rewrite's five skeleton parts, each opening a line, in this order. The labels are fixed
# markers and stay in English whatever the prompt's language, like the card's section names.
SKELETON = ["Goal:", "Known:", "Constraints:", "Done means:", "Proof to show:"]
# writing.md: Known or Constraints is left out when it would hold no sentence the executor needs.
OPTIONAL_SKELETON = {"Known:", "Constraints:"}


# The fixed lines, which sit between the parts and are not a part's own text.
FIXED_START = re.compile(r"(?:Be empirical|Explain the number|Reproduce the problem first|要以实证为据|解释这个数字|先复现问题)")


def skeleton(card, args):
    """Each rewrite (the card's, or each part's) has the skeleton parts (Known and Constraints may be left out), each once, with text after its label,
    in order."""
    if _block(card, "Rewrite") is None:
        return "no Rewrite section"
    for unit in _units(card, args):
        problem = _skeleton_problem(unit.rewrite)
        if problem:
            return unit.detail(problem)
    return None


def _skeleton_problem(block):
    at = []
    for label in SKELETON:
        idx = [i for i, line in enumerate(block) if line.startswith(label)]
        if not idx and label in OPTIONAL_SKELETON:
            continue
        if not idx:
            return f"missing {label!r}"
        if len(idx) > 1:
            return f"{label!r} appears {len(idx)} times"
        i = idx[0]
        rest = [block[i][len(label):]] + list(itertools.takewhile(
            lambda l: not any(l.startswith(x) for x in SKELETON) and not LEAD_START.match(l)
            and not FIXED_START.match(l), block[i + 1:]))
        if not "".join(rest).strip():
            return f"{label!r} has no text after it"
        at.append((idx[0], label))
    if at != sorted(at):
        return "parts out of order: " + " -> ".join(l for _, l in sorted(at))
    return None


HOW_STEP = re.compile(r"^(?:\d+[.)]\s|Step \d+\b|第[一二三四五六七八九十\d]+步)", re.IGNORECASE)
# "1. open x, 2. add y" or "(1) ... (2) ..." inside a sentence
INLINE_STEPS = re.compile(r"(?:^|[\s:：])(?:1[.)、]|\(1\))\s*\S.*?[\s,;，；](?:2[.)、]|\(2\))\s*\S")


def no_how_steps(card, args):
    """Rewrites say what must be true, never numbered steps for how, at a line's start or inside a sentence."""
    hits = [line for h in ("Rewrite", "Bold") for line in (_block(card, h) or [])
            if HOW_STEP.match(line) or INLINE_STEPS.search(_prose(line))]
    return ("numbered steps " + ", ".join(repr(h[:40]) for h in hits)) if hits else None


LEAD = ["Possible lead, check after you've traced it yourself:", "可能的线索，请先自己追查后再核对："]


def _yes_no(args, key):
    """An expectation as "yes", "no" or None: the CLI gives strings, expect.json gives booleans."""
    value = getattr(args, key, None)
    if isinstance(value, bool):
        return "yes" if value else "no"
    return value or None


PARTS_HEADER = re.compile(r"^/improve · (\d+) parts\s*$")
PART_LINE = re.compile(r"^(\d+) · (.+?) \((\d{1,2})\) · Skill: (.+?) · Done means: (\S.*)$")
PART_START = re.compile(r"^Part (\d+)\b")


def _part_count(card):
    """N for a multi-part card (header '/improve · N parts'), or None for a one-part card."""
    first = card.strip().splitlines()[0] if card.strip() else ""
    m = PARTS_HEADER.match(first)
    return int(m.group(1)) if m else None


def _part_lines(card):
    """{n: (shape name, shape number, skill, done means)} from the card's one line per part."""
    out = {}
    for line in card.strip().splitlines():
        m = PART_LINE.match(line.strip())
        if m:
            out[int(m.group(1))] = (m.group(2), int(m.group(3)), m.group(4).strip(), m.group(5).strip())
    return out


def _split_by_part(lines, start=PART_START):
    """(lines before the first part, {n: the part's lines}); a part runs until the next one starts."""
    before, parts, current = [], {}, None
    for line in lines or []:
        m = start.match(line)
        if m:
            current = int(m.group(1))
            parts.setdefault(current, [])
            rest = line[m.end():].lstrip(" :·")
            if start is BOLD_PART_START and rest:
                parts[current].append(rest)
            continue
        (parts[current] if current is not None else before).append(line)
    return before, parts


BOLD_PART_START = re.compile(r"^Part (\d+):")


class Unit:
    """One self-contained rewrite: the whole card's, or one part's. `label` prefixes a rule's detail."""

    def __init__(self, label, shape, rewrite, bold, changes_code, done=""):
        self.label, self.shape, self.rewrite, self.bold = label, shape, rewrite or [], bold
        self.changes_code, self.done = changes_code, done

    def detail(self, text):
        return f"{self.label}: {text}" if self.label else text


def _units(card, args):
    """The card's rewrites to judge one by one: one for a one-part card, one per part otherwise."""
    rewrite, bold = _block(card, "Rewrite"), _block(card, "Bold")
    if _part_count(card) is None:
        return [Unit("", _shape_of(card, args), rewrite, bold, _changes_code(card, args))]
    per_ask = getattr(args, "changes_code", None)
    given = None if isinstance(per_ask, dict) else _yes_no(args, "changes_code")
    if isinstance(per_ask, dict):  # {ask: bool}: a part changes code when an ask placed in it does
        placed = (_placements(card, args) or [{}])[0]
        by_part = {}
        for ask, part in placed.items():
            if ask in per_ask:
                by_part[part] = by_part.get(part, False) or bool(per_ask[ask])
    lines = _part_lines(card)
    _, rewrites = _split_by_part(rewrite)
    _, bolds = _split_by_part(bold, BOLD_PART_START)
    units = []
    for n in sorted(set(lines) | set(rewrites)):
        shape_ = lines[n][1] if n in lines else None
        if isinstance(per_ask, dict):
            changes = by_part.get(n)
        else:
            changes = False if shape_ in READ_ONLY_SHAPES else (given == "yes" if given else None)
        units.append(Unit(f"part {n}", shape_, rewrites.get(n, []), bolds.get(n),
                          changes, lines[n][3] if n in lines else ""))
    return units


LEAD_START = re.compile(r"^(?:Possible lead|可能的线索)")


def cause_last(card, args):
    """A guessed cause appears once, as the fixed lead line, on the last line of its rewrite (the card's, or one
    part's), and nowhere else: no filler lead line, no lead in Bold, nothing after it, and (given the guess's key
    terms) no other Rewrite line that confirms, rules out or points at the guess."""
    want = _yes_no(args, "lead")
    if any(LEAD_START.match(line) for line in (_block(card, "Bold") or [])):
        return "Bold has a lead line; the lead sits only on the Rewrite's last line"
    leads, others = 0, []
    if _part_count(card) is not None:
        others += _split_by_part(_block(card, "Rewrite"))[0]
    for unit in _units(card, args):
        block = [line for line in unit.rewrite if line.strip()]
        starts = [i for i, line in enumerate(block) if LEAD_START.match(line)]
        fixed = [i for i in starts if any(block[i].startswith(m) for m in LEAD)]
        if len(fixed) < len(starts):
            return unit.detail("a lead line that is not the fixed one: " +
                               repr(block[[i for i in starts if i not in fixed][0]][:60]))
        if not fixed:
            others += block
            continue
        if want == "no":
            return unit.detail("the Rewrite has a lead, but the prompt carried no guess at the cause")
        if len(fixed) > 1:
            return unit.detail("more than one lead line")
        if not any(block[fixed[0]][len(m):].strip() for m in LEAD if block[fixed[0]].startswith(m)):
            return unit.detail("the lead line has no text after its opening")
        if fixed[0] != len(block) - 1:
            return unit.detail("the lead is not the Rewrite's last line")
        leads += 1
        others += block[:-1]
    if not leads:
        return "the prompt's guess at the cause is not passed on as a lead" if want == "yes" else None
    text = _without_name_lists(" ".join(others).lower())
    named = [t for t in (getattr(args, "lead_terms", None) or []) if _starts_word(text, t)]
    if named:
        return "the guess also appears outside the lead line: " + ", ".join(named)
    return None
    return None


CODE_NAME = re.compile(r"[A-Za-z]\w*_\w+")


def _without_name_lists(text):
    """The text with the code names taken out of every sentence that names three or more of them: such a sentence is
    about the code's interface (keep these names and parameters), not about the guess, even when one name holds a
    lead term ("dedupe" in dedupe_orders). A code name in any other sentence still counts."""
    out = []
    for sentence in re.split(r"(?<=[.;!?])\s+|(?<=[。；！？])\s*", text):
        if len(set(CODE_NAME.findall(sentence))) >= 3:
            sentence = CODE_NAME.sub(" ", sentence)
        out.append(sentence)
    return " ".join(out)


FIX_IT = [  # one phrase per fix-it sentence: English, Chinese
    ("Reproduce the problem first", "先复现问题"),
    ("guard, retry or catch", "守卫、重试或"),
    ("Fix every place with the same fault", "修复所有存在同一错误的地方"),
    ("fails before and passes after", "修复前失败、修复后通过"),
]
READ_ONLY_SHAPES = {3, 8, 9, 11}


def _changes_code(card, args):
    given = _yes_no(args, "changes_code")
    if given:
        return given == "yes"
    return False if _shape_of(card, args) in READ_ONLY_SHAPES else None


def _fix_it_missing(lines):
    text = _flat(lines)
    return [en for en, zh in FIX_IT if not (_has(text, en) or _has(text, zh))]


def fix_it_lines(card, args):
    """Code-changing rewrites carry all four fix-it sentences; read-only ones carry none. Judged per part."""
    skipped = None
    for unit in _units(card, args):
        if unit.changes_code is None:
            skipped = Skip("say --changes-code yes|no for this shape")
            continue
        if unit.changes_code:
            missing = _fix_it_missing(unit.rewrite)
            if missing:
                return unit.detail("code change without: " + "; ".join(missing))
            continue
        present = [en for en, _ in FIX_IT if en not in _fix_it_missing(unit.rewrite + (unit.bold or []))]
        if present:
            return unit.detail("read-only work carries: " + "; ".join(present))
    return skipped


# The project's own suite, by any entry point; the changed version; and a sentence that says not to run it.
SUITE = re.compile(r"\btests?\b|test suite|unittest|pytest|\bmake (?:check|test)\b|\b(?:npm|yarn|pnpm) (?:run )?test\b|"
                   r"\b(?:cargo|go|mvn|gradle) test\b|\btox\b|\bnox\b|测试", re.IGNORECASE)
CHANGED = re.compile(r"\bchang(?:ed|e in place)\b|after the change|with the (?:uncommitted )?change|modified|new version|"
                     r"改动后|修改后", re.IGNORECASE)
NOT_RUN = re.compile(r"\b(?:skip|skipping|without|no need|don't|do not|never|not run)\b|不用|不要|跳过", re.IGNORECASE)


def _label_text(block, label):
    """The text after `label` in a rewrite, up to the next skeleton label, fixed line or lead."""
    idx = [i for i, line in enumerate(block) if line.startswith(label)]
    if not idx:
        return ""
    rest = itertools.takewhile(lambda l: not any(l.startswith(x) for x in SKELETON) and not LEAD_START.match(l)
                               and not FIXED_START.match(l), block[idx[0] + 1:])
    return _flat([block[idx[0]][len(label):], *rest])


def project_tests(card, args):
    """A check of someone's change (expect.json `checks_change`) has a Done means sentence that runs the project's own
    suite, by whatever entry point, on the changed version; without the expectation the rule passes."""
    if _yes_no(args, "checks_change") != "yes":  # not given means not expected, as for --parts
        return None
    for unit in _units(card, args):
        for sentence in re.split(r"(?<=[.;。；])\s+|(?<=[。；])", _label_text(unit.rewrite, "Done means:")):
            if SUITE.search(sentence) and CHANGED.search(sentence) and not NOT_RUN.search(sentence):
                return None
    return "a check of a change whose Done means never runs the project's own tests on the changed version"


OWNER = ("owner and long-term maintainer", "所有者和长期维护者")
FULL_DIFF = ("full diff", "完整 diff", "完整的 diff")
OWNER_SHAPES = {4, 5, 12}


def owner_sentence(card, args):
    """Only the Bold of code work in shapes 4, 5 and 12 carries the owner sentence and asks for the full diff."""
    rewrite = _flat(_block(card, "Rewrite"))
    if any(_has(rewrite, o) for o in OWNER):
        return "the owner sentence is in the Rewrite; it belongs only in Bold"
    if any(_has(rewrite.lower(), d) for d in FULL_DIFF):
        return "the Rewrite asks for the full diff; that ask belongs only in Bold, with the owner sentence"
    if _part_count(card) is None and getattr(args, "shape", None) is None:
        return None  # no expected shape: the shape rule judges the header alone
    for unit in _units(card, args):
        problem = _owner_problem(unit)
        if problem:
            return unit.detail(problem)
    return None


def _owner_problem(unit):
    if unit.bold is None:
        return None
    bold = _flat(unit.bold)
    has_owner = any(_has(bold, o) for o in OWNER)
    has_diff = any(_has(bold.lower(), d) for d in FULL_DIFF)
    if unit.changes_code is None:
        if (unit.shape in OWNER_SHAPES and not _is_bold_none(unit.bold)) or not (has_owner or has_diff):
            return None
        return "owner sentence or full-diff ask on the Bold of shape " + str(unit.shape)
    expected = unit.changes_code and unit.shape in OWNER_SHAPES and not _is_bold_none(unit.bold)
    if has_diff and not expected:
        return "the Bold asks for the full diff, but this is not code work in shapes 4, 5 or 12"
    if expected and not has_owner:
        return "Bold of code work in shape %d lacks the owner sentence" % unit.shape
    if expected and not has_diff:
        return "Bold has the owner sentence but does not ask for the full diff"
    if has_owner and not expected:
        return "owner sentence on a Bold that is not code work in shapes 4, 5 or 12"
    return None


# ---- The Bold version (writing.md, The Bold version) ----

BOLD_LABELS = ("Goal:", "Target:", "Done means:")
BOLD_NONE = re.compile(r"^(?:Part \d+:\s*)?None\s*:")
# The owner line's sentences (writing.md, Fixed lines), each judged on its own by the owner-sentence rule.
OWNER_LINES = ("You are the owner and long-term maintainer of this codebase, and its design is up to you.",
               "Report the full diff.", "你是这个代码库的所有者和长期维护者，它的设计由你决定。", "报告完整的 diff。")
# shapes.md: these shapes' work has no measure that is honest to raise 10x, so their Bold is a None: line.
NO_BOLD_SHAPES = {1, 2, 3, 8, 9, 11}
# Words that put something on top of the ask instead of raising it.
ADDS = re.compile(r"\b(?:also|as well|in addition|additionally|on top of|plus a|and add)\b|另外|此外|还要|并新增",
                  re.IGNORECASE)
# A Target line's factor in brackets: "(20x)", "(over 100x)", "(10 倍)"; the last one counts.
FACTOR = re.compile(r"\((?:[^()]*?\s)?(\d+(?:[.,]\d+)?)\s*(?:x|×|倍)\)", re.IGNORECASE)
# A thing to build, by name: a flag, a file with its extension, a snake_case name.
NAMED = re.compile(r"(?<![\w-])--?[A-Za-z][\w-]*|[\w/-]*[A-Za-z][\w/-]*\.[A-Za-z]\w*|\b[A-Za-z]\w*_\w+\b")


def _is_bold_none(lines):
    lines = [l for l in lines or [] if l.strip()]
    return bool(lines) and bool(BOLD_NONE.match(lines[0]))


def _bold_offered(card):
    """Whether the card has a Bold version for `2` to run: some Bold block (or part's) is not a None: line."""
    bold = _block(card, "Bold")
    if bold is None:
        return True  # section-order reports the missing Bold
    if _part_count(card) is None:
        return not _is_bold_none(bold)
    _, bolds = _split_by_part(bold, BOLD_PART_START)
    return not bolds or any(not _is_bold_none(b) for b in bolds.values())


def _bold_sections(lines):
    """[(label, text)] for a Bold block: each Goal/Target/Done means line or owner line starts one; a line that starts
    none continues the one before it, and a line before any label is ("", text)."""
    out = []
    for line in lines:
        label = next((l for l in BOLD_LABELS if line.startswith(l)), None)
        if label is None and any(line.startswith(o[:12]) for o in OWNER_LINES):
            label = "owner"
        if label is not None:
            out.append([label, line[len(label):] if label != "owner" else line])
        elif out:
            out[-1][1] += " " + line
        else:
            out.append(["", line])
    return [(label, _flat([text])) for label, text in out]


def bold(card, args):
    """Bold is the Rewrite's own deliverable at 10x or more: a Goal naming nothing the Rewrite's Goal doesn't build,
    a Target line closing with a factor of 10x or more, and a Done means check, plus the owner line where it belongs;
    nothing that adds on top. A task with no honest 10x target has the single line None: <why>. Judged per part."""
    for unit in _units(card, args):
        if unit.bold is None:
            continue  # section-order or parts reports it
        problem = _bold_problem(unit)
        if problem:
            return unit.detail(problem)
    return None


def _bold_problem(unit):
    lines = [l for l in unit.bold if l.strip()]
    if not lines:
        return None
    if unit.shape in NO_BOLD_SHAPES and not _is_bold_none(lines):
        return f"shape {unit.shape} has no honest 10x target, so its Bold is one None: line"
    if _is_bold_none(lines):
        if len(lines) > 1:
            return "a None: Bold has other lines; with no honest 10x target, Bold is that one line"
        if not re.sub(r"^None\s*:", "", lines[0]).strip():
            return "the None: line does not say why the task has no honest 10x target"
        return None
    sections = _bold_sections(lines)
    loose = [t for label, t in sections if not label]
    if loose:
        return f"a Bold line outside its Goal, Target and Done means: {loose[0][:70]!r}"
    labels = [label for label, _ in sections if label != "owner"]
    for label in BOLD_LABELS:
        if labels.count(label) != 1:
            return f"Bold has {labels.count(label)} {label!r} lines; it needs exactly one"
    if labels != list(BOLD_LABELS):
        return "Bold's lines are out of order: " + " -> ".join(labels)
    text = dict((label, t) for label, t in sections)
    for label in BOLD_LABELS:
        if not text[label].strip():
            return f"Bold's {label!r} has no text after it"
    for label, t in sections:
        if label == "owner":
            rest = t
            for o in OWNER_LINES:
                rest = rest.replace(o, "")
            if rest.strip():
                return f"the owner line carries more than the owner sentence: {rest.strip()[:70]!r}"
    added = ADDS.search(" ".join(text[l] for l in BOLD_LABELS))
    if added:
        return f"Bold adds a deliverable ({added.group(0)!r}) instead of raising the Rewrite's own target"
    rewrite = _flat(unit.rewrite)
    new = sorted({n.rstrip(".") for n in NAMED.findall(text["Goal:"]) if n.rstrip(".") not in rewrite})
    if new:
        return "Bold's Goal names " + ", ".join(new) + ", which the Rewrite does not build: a new deliverable"
    found = FACTOR.findall(text["Target:"])
    if not found:
        return "Bold's Target does not give its factor in brackets, such as (10x)"
    if float(found[-1].replace(",", "")) < 10:
        return f"Bold's Target is {found[-1]}x; a Bold target is 10x or more"
    return None


def words(card, args):
    """Words: after the rewrite, at most 6 terms, each used in the rewrite; always present for shape 1."""
    lines = card.strip().splitlines()
    at = _find_line(lines, r"Words:")
    if at is None:
        return "shape 1 always explains its field words" if any(u.shape == 1 for u in _units(card, args)) else None
    rewrite_at = _find_line(lines, r"Rewrite\s*$")
    reply_at = _find_line(lines, r"Reply:")
    if rewrite_at is None or at < rewrite_at or (reply_at is not None and at > reply_at):
        return "Words is not between the rewrite and the reply line"
    terms = [t.strip() for t in lines[at][len("Words:"):].split("·") if t.strip()]
    if len(terms) > 6:
        return f"{len(terms)} words; at most 6"
    names = [n for n in (re.split(r"\s*[(（]", t)[0].strip() for t in terms) if n]
    rewrite = _flat(_block(card, "Rewrite")).lower()
    unused = [n for n in names if not _uses(rewrite, n)]
    if unused:
        return "not used in the Rewrite: " + ", ".join(unused)
    prompt = _prompt(args)
    known = [n for n in names if prompt is not None and _uses(prompt.lower(), n)]
    return ("the prompt already uses: " + ", ".join(known)) if known else None


def _starts_word(text, term):
    """The term at the start of a word ("dedupe" in "dedupe_orders", not "rounding" in "surrounding"); a CJK term as
    written."""
    term = term.lower()
    if re.search(r"[一-鿿]", term):
        return term in text
    return re.search(r"(?<![A-Za-z])" + re.escape(term), text) is not None


def _uses(text, term):
    """The term as a whole word (any CJK term as written), case-insensitive."""
    term = term.lower()
    if re.search(r"[一-鿿]", term):
        return term in text
    return re.search(r"(?<![\w-])" + re.escape(term) + r"(?![\w-])", text) is not None


def _prompt(args):
    if getattr(args, "prompt", None) is not None:
        return args.prompt
    path = getattr(args, "prompt_file", None)
    if not path:
        return None
    with open(path, encoding="utf-8") as f:
        return f.read()


LONG_PASTE_LINES = 10
SEPARATOR = re.compile(r"^\s*(?:-{3,}|`{3,}\w*|={3,})\s*$")


def paste_lines(prompt):
    """The pasted lines of a prompt. Between a pair of separator lines (---, ```, ===) every non-empty line is the
    paste, blank lines and all, so a bounded paste is counted whole; elsewhere the longest run of non-empty lines.
    The intro, the separators and the ask around a fenced paste are not counted."""
    candidates, run, fenced = [], [], None
    for line in prompt.splitlines() + [""]:
        if SEPARATOR.match(line):
            if fenced is not None:
                candidates.append(fenced)
                fenced = None
            else:
                fenced = []
            candidates.append(run)
            run = []
            continue
        if fenced is not None and line.strip():
            fenced.append(line)
        if line.strip():
            run.append(line)
        else:
            candidates.append(run)
            run = []
    candidates.append(run)
    return max(candidates, key=len)


def long_paste(card, args):
    """A long paste shows on the card as one marker line in the Rewrite, and no more than 2 of its lines are
    copied onto the card; the run puts the paste back in full in its place."""
    prompt = _prompt(args)
    if prompt is None:
        return Skip("needs --prompt-file")
    plines = [l.strip() for l in prompt.splitlines() if l.strip()]
    if len(paste_lines(prompt)) < LONG_PASTE_LINES:
        return None
    card_text = "\n".join(l.lstrip("> ").strip() for l in card.splitlines())
    copied = {l for l in plines if len(l) >= 20 and l in card_text}
    if len(copied) > 2:
        return f"{len(copied)} lines of the paste are copied onto the card"
    if not any(PASTE_MARKER.match(l) for l in (_block(card, "Rewrite") or [])):
        return "no `<pasted: what it is, N lines, passed on in full>` line in the Rewrite"
    return None


PASTE_MARKER = re.compile(r"<pasted: .+, \d+ lines, passed on in full>")
PASTE_MARKER_PARTS = re.compile(r"<pasted: (.+), \d+ lines, passed on in full>")  # the fixed English around the description


CARD_LABELS = re.compile(r"\b(?:Why|Assumed|Looked up|You want|Words|Goal|Target|None|Known|Constraints|Done means|Proof to show|"
                         r"Be empirical|Possible lead)\b:?|^(?:Rewrite|Bold)\s*$", re.MULTILINE)
NOT_LANGUAGE = re.compile(r"`[^`\n]*`|https?://\S+|\S*[./\\_]\S*|--?[\w-]+|!\w+")


def main_language(text):
    """'zh' or 'en' by weight: Han characters count 1/1.5 word each against Latin words."""
    text = NOT_LANGUAGE.sub(" ", text)
    han = len(re.findall(r"[一-鿿]", text))
    latin = len(re.findall(r"[A-Za-z]{2,}", text))
    return "zh" if han and han / 1.5 >= latin else "en"


def language(card, args):
    """The card's own words are in the prompt's main language; labels, code and paths don't count."""
    prompt = _prompt(args)
    if prompt is None:
        return Skip("needs --prompt-file")
    lines = [PASTE_MARKER_PARTS.sub(r"\1", l) for l in card.strip().splitlines()
             if not l.startswith(HEADER_PREFIX) and not l.startswith("Reply:") and not l.startswith("Words:")]
    # A part line is a header in small: its shape and skill are fixed names; only its Done means is the card's words.
    lines = [re.sub(r"^\d+ · .*?(?=Done means\s*[:：])", "", l) if re.match(r"\d+ · ", l) else l for l in lines]
    body = CARD_LABELS.sub(" ", "\n".join(l.lstrip("> ") for l in lines))
    want, got = main_language(prompt), main_language(body)
    if want != got:
        return f"prompt is {want}, card is {got}"
    off = [name for name, text in _sections(lines) if _weighty(text) and main_language(text) != want]
    return (f"prompt is {want}; these parts are not: " + ", ".join(off)) if off else None


SECTION_START = re.compile(r"(Why|Assumed|Looked up|You want|Goal|Target|None|Known|Constraints|Done means|Proof to show|"
                           r"Be empirical|Possible lead)[^:：]*[:：]")


def _sections(lines):
    """(name, text) for each labelled part of the card and each other line of Rewrite and Bold, labels removed."""
    out = []
    for i, line in enumerate(lines):
        text = line.lstrip("> ").strip()
        if not text or re.match(r"(?:Rewrite|Bold)\s*$", text):
            continue
        cuts = [m for m in SECTION_START.finditer(text) if m.start() == 0 or text[m.start() - 1] in " .。"]
        if not cuts:
            out.append((f"line {i + 1}", text))
            continue
        if cuts[0].start() > 0:
            out.append((f"line {i + 1}", text[:cuts[0].start()]))
        for m, nxt in zip(cuts, cuts[1:] + [None]):
            out.append((m.group(1), text[m.end():nxt.start() if nxt else len(text)]))
    return out


def _weighty(text):
    """Enough words to judge a part's language: 4 or more Latin words or Han characters outside code and paths."""
    text = NOT_LANGUAGE.sub(" ", text)
    return len(re.findall(r"[A-Za-z]{2,}", text)) + len(re.findall(r"[一-鿿]", text)) >= 4


# ---- Multi-part cards (spec, "Multi-part prompts") ----

CHECKLIST = ("report per part", "逐部分报告")
SUBAGENTS = re.compile(r"sub-?agents?|子代理|子智能体", re.IGNORECASE)
SPLIT_AT = 7


def parts(card, args):
    """A multi-part card shows one line per part (#, shape, skill with its source, Done means) above the rewrite;
    the rewrite opens with the Order line and the checklist line, orders no subagents, and holds every part as
    'Part n' with a Bold line per part. A one-part card is a normal rewrite with no 'Part n' blocks."""
    n = _part_count(card)
    rewrite, bold = _block(card, "Rewrite") or [], _block(card, "Bold") or []
    before, rewrites = _split_by_part(rewrite)
    if n is None:
        return "a one-part card has 'Part n' blocks; one part is a normal rewrite" if rewrites else None
    if n < 2:
        return f"the header says {n} parts; one part is a normal card"
    lines = _part_lines(card)
    numbers = [int(PART_LINE.match(l.strip()).group(1)) for l in card.splitlines() if PART_LINE.match(l.strip())]
    if len(numbers) != len(set(numbers)):
        return "a part has more than one line: " + ", ".join(str(k) for k in sorted(set(numbers)) if numbers.count(k) > 1)
    if sorted(lines) != list(range(1, n + 1)):
        loose = [l for l in card.splitlines() if re.match(r"^\d+ · ", l) and not PART_LINE.match(l.strip())]
        return (f"the header says {n} parts, the part lines are numbered {sorted(lines)}"
                + (f"; malformed: {loose[0][:80]!r}" if loose else ""))
    lines_at = [i for i, l in enumerate(card.splitlines()) if PART_LINE.match(l.strip())]
    rewrite_at = _find_line(card.splitlines(), r"Rewrite\s*$")
    if rewrite_at is None or max(lines_at) > rewrite_at:
        return "the part lines are not above the rewrite"
    for k, (name, number, skill_, _) in sorted(lines.items()):
        if SHAPES.get(number) != name:
            return f"part {k}: {name} ({number}) is not a shape"
        m = re.search(r"\(([^()]*)\)$", skill_)
        if not m or m.group(1) not in SKILL_SOURCES:
            return f"part {k}: skill {skill_!r} does not end with its source"
    if sorted(rewrites) != list(range(1, n + 1)):
        return f"the rewrite's parts are {sorted(rewrites)}, the card lists {n}"
    written = [int(m.group(1)) for m in map(PART_START.match, rewrite or []) if m]
    if written != list(range(1, n + 1)):
        return f"the rewrite's parts are written in the order {written}, not 1 to {n}"
    head = [l for l in before if l.strip()]
    if not head or not head[0].startswith("Order:"):
        return "the rewrite does not open with the 'Order:' line"
    if not any(_has(_flat(before), c) for c in CHECKLIST):
        return "the rewrite does not ask for a report per part"
    if SUBAGENTS.search(_flat(rewrite)):
        return "the rewrite orders subagents"
    _, bolds = _split_by_part(bold, BOLD_PART_START)
    missing = [k for k in range(1, n + 1) if not bolds.get(k)]
    if missing:
        return "no Bold line for part " + ", ".join(map(str, missing))
    mismatch = _line_block_mismatch(lines, rewrites)
    if mismatch:
        return mismatch
    return None


def _content_words(text):
    words = {w for w in re.findall(r"[a-z][a-z_-]{3,}|\d+(?:\.\d+)?", text.lower()) if w not in STOP_WORDS}
    han = re.sub(r"[^一-鿿]", "", text)
    return words | {han[i:i + 2] for i in range(len(han) - 1)}


STOP_WORDS = {"with", "that", "this", "from", "have", "each", "only", "when", "than", "then", "into", "same", "they",
              "their", "after", "before", "part", "parts", "done", "means", "every", "still", "does", "shows", "show"}


def _line_block_mismatch(lines, rewrites):
    """Each part line names its own block. Word overlap is noisy, so this flags only a clear swap: some other pairing
    of lines and blocks shares at least half as many words again as the numbered one, and at least 4 more."""
    keys = sorted(k for k in lines if k in rewrites)
    if len(keys) < 2 or len(keys) > 7:
        return None
    words = {k: _content_words(lines[k][3]) for k in keys}
    blocks = {k: _content_words(_done_text(rewrites[k])) for k in keys}
    score = {(i, j): len(words[i] & blocks[j]) for i in keys for j in keys}
    numbered = sum(score[k, k] for k in keys)
    best, pairing = max((sum(score[i, j] for i, j in zip(keys, perm)), perm) for perm in itertools.permutations(keys))
    if best >= 1.5 * numbered and best - numbered >= 4:
        i, j = next((i, j) for i, j in zip(keys, pairing) if i != j)
        return f"part line {i} describes the rewrite's part {j}, not part {i}"
    return None


def part_count(card, args):
    """The card has the expected number of parts (a normal card counts as one)."""
    want = getattr(args, "parts", None)
    if want is None:
        return None
    if _header_fields(card) is None:
        return "no valid '/improve · ' header, so no card to count"
    got = _part_count(card) or 1
    return None if got == want else f"expected {want} part{'s' * (want != 1)}, the card has {got}"


def split_suggestion(card, args):
    """At 7 or more parts the card suggests splitting across runs or shape 6, on a 'Suggestion:' line; below, it doesn't."""
    n = _part_count(card) or 1
    lines = [l for l in card.splitlines() if l.startswith("Suggestion:")]
    if n >= SPLIT_AT and not lines:
        return f"{n} parts and no 'Suggestion:' line"
    if n >= SPLIT_AT and "(6)" not in lines[0]:
        return "the suggestion does not offer Run while I'm away (6)"
    if n < SPLIT_AT and lines:
        return f"a split suggestion on {n} part{'s' * (n != 1)}"
    return None


def _part_texts(card):
    """{n: text an ask is looked for in}: the part line, the part's title line and its Goal and Done means,
    lower-cased."""
    def labelled(lines, labels):
        out, keep = [], False
        for line in lines:
            if any(line.startswith(l) for l in SKELETON) or any(line.startswith(m) for m in LEAD):
                keep = any(line.startswith(l) for l in labels)
            if keep:
                out.append(line)
        return _flat(out)
    if _part_count(card) is None:
        return {1: labelled(_block(card, "Rewrite") or [], ("Goal:", "Done means:")).lower()}
    lines = _part_lines(card)
    _, rewrites = _split_by_part(_block(card, "Rewrite"))
    titles = {int(m.group(1)): line for line in _block(card, "Rewrite") or [] for m in [PART_START.match(line)] if m}
    return {n: (" ".join(lines.get(n, ("", 0, "", ""))[i] for i in (0, 3)) + " " + titles.get(n, "") + " " +
                labelled(rewrites.get(n, []), ("Goal:", "Done means:"))).lower()
            for n in sorted(set(lines) | set(rewrites))}


def _placements(card, args):
    """Every way to give each expected group its own part such that each ask's pattern matches its group's part:
    a list of {ask: part}. Empty when the card's parts can't carry the expected merges."""
    asks, groups = getattr(args, "asks", None) or {}, getattr(args, "groups", None)
    if not asks:
        return None
    groups = groups or [[a] for a in asks]
    texts = _part_texts(card)
    fits = {a: {n for n, t in texts.items() if re.search(asks[a], t, re.IGNORECASE)} for a in asks}
    options = [set.intersection(*(fits[a] for a in g)) for g in groups]
    found = []

    def place(i, used, chosen):
        if i == len(groups):
            found.append({a: chosen[k] for k, g in enumerate(groups) for a in g})
            return
        for n in sorted(options[i] - used):
            place(i + 1, used | {n}, chosen + [n])
    place(0, set(), [])
    return found


def part_merges(card, args):
    """The asks land in parts as labelled: merged asks share one part, separate asks get their own, and an
    ask only a paste carries (args.excluded) is in no part."""
    texts = _part_texts(card)
    for name, pattern in (getattr(args, "excluded", None) or {}).items():
        hit = [n for n, t in texts.items() if re.search(pattern, t, re.IGNORECASE)]
        if hit:
            return f"{name!r} is not the user's ask, but part {hit[0]} carries it"
    found = _placements(card, args)
    if found is None or found:
        return None
    asks = args.asks
    missing = [a for a in asks if not any(re.search(asks[a], t, re.IGNORECASE) for t in texts.values())]
    if missing:
        return "no part carries " + ", ".join(repr(a) for a in missing)
    groups = args.groups or [[a] for a in asks]
    return "the parts don't group the asks as " + " | ".join("+".join(g) for g in groups)


PART_REF = re.compile(r"(?:\bparts?\s+|第\s*)(\d+)(?:\s*部分)?((?:\s*(?:,|、|，|\band\b|和|与|to|-|–)\s*(?:parts?\s+|第\s*)?\d+(?:\s*部分)?)*)",
                      re.IGNORECASE)
NEEDS = re.compile(r"\b(?:needs?|needing|relies on|rely on|reads?|reuses?|depends? on|uses?|waits? for|builds? on|tests?|"
                   r"(?:runs?|comes?|goes?|starts?) after|after)\b|需要|依赖|用到|之后|依据|根据|基于|对照|按照|沿用|复用", re.IGNORECASE)
BEFORE = re.compile(r"\bbefore\b|之前", re.IGNORECASE)
NOT_NEEDS = re.compile(r"\b(?:needs? nothing|doesn'?t need|does not need|don'?t need|do not need|doesn'?t depend|"
                       r"does not depend|don'?t depend|do not depend)\b|不需要|不依赖", re.IGNORECASE)
INDEPENDENT = re.compile(r"\bindependent\b|\bin parallel\b|\balongside\b|\b(?:either|any) order\b|独立|并行", re.IGNORECASE)
ALL_OTHERS = re.compile(r"\b(?:of|from) (?:the others|the rest|both|all|the other parts)\b|前两者|其他|其余|其它",
                        re.IGNORECASE)
FIRST = re.compile(r"\bfirst\b|先做|先", re.IGNORECASE)
LAST = re.compile(r"\blast\b|最后", re.IGNORECASE)
HEDGE = re.compile(r"\botherwise\b|\bbut\b", re.IGNORECASE)


def _part_refs(clause):
    """[(position, [part numbers])] for each mention of one or more parts ("parts 1, 2 and 4", "parts 1 to 5",
    "第 2 部分")."""
    out = []
    for m in PART_REF.finditer(clause):
        nums = [int(m.group(1))] + [int(x) for x in re.findall(r"\d+", m.group(2) or "")]
        if re.search(r"\bto\b|-|–", m.group(2) or "") and len(nums) == 2:
            nums = list(range(nums[0], nums[1] + 1))
        out.append((m.start(), m.end(), nums))
    return out


def order_claims(card):
    """What the rewrite's Order line says, as (needs, not_needs, independent, firsts, lasts): needs and not_needs
    are {(needed, needing)}, independent is {frozenset({a, b})}, firsts and lasts are sets of part numbers.
    A clause with "otherwise" or "but" is a hedge and claims no independence."""
    rewrite = _block(card, "Rewrite") or []
    at = next((i for i, l in enumerate(rewrite) if l.startswith("Order:")), None)
    if at is None:
        return set(), set(), set(), set(), set()
    text = rewrite[at][len("Order:"):]
    for line in rewrite[at + 1:]:
        if not line.strip() or PART_START.match(line) or any(_has(line, c) for c in CHECKLIST) or line.startswith("Keep"):
            break
        text += " " + line
    n = _part_count(card) or 0
    needs, not_needs, independent, firsts, lasts = set(), set(), set(), set(), set()
    clauses = re.split(r"\.(?=\s|$)|[;。；]|,?\s+(?:so|because|since|while)\s+|，(?:所以|因为)?|,\s*(?:and\s+)?(?=parts?\s+\d)",
                       text, flags=re.IGNORECASE)
    subject = []
    for clause in clauses:
        refs = _part_refs(clause)
        if not refs:
            continue
        pronoun = re.match(r"\s*(?:it|they|this part)\b", clause, re.IGNORECASE)
        if pronoun and subject:  # "Part 4 comes last, because it tests part 3's export": "it" is part 4
            refs = [(0, pronoun.end(), subject)] + refs
        subject = refs[0][2]
        rest = clause[refs[0][1]:]
        objects = [num for _, _, nums in refs[1:] for num in nums]
        between = clause[refs[0][1]:refs[1][0]] if len(refs) > 1 else rest
        if NOT_NEEDS.search(between):
            others = objects or ([k for k in range(1, n + 1) if k not in subject] if ALL_OTHERS.search(rest) else [])
            not_needs |= {(o, s) for s in subject for o in others}
            continue
        if INDEPENDENT.search(clause):
            if HEDGE.search(clause):
                continue
            if len(subject) == 1 and not objects and not ALL_OTHERS.search(rest):
                # "Part 1 is independent and comes first": it needs nothing; others may still need it.
                not_needs |= {(o, subject[0]) for o in range(1, n + 1) if o != subject[0]}
                continue
            if ALL_OTHERS.search(rest):
                others = [k for k in range(1, n + 1) if k not in subject]
            else:
                others = objects
            independent |= {frozenset((a, b)) for a in subject for b in subject + others if a != b}
            continue
        if objects and BEFORE.search(between):
            needs |= {(s, o) for s in subject for o in objects if s != o}
        elif objects and NEEDS.search(between):
            needs |= {(o, s) for s in subject for o in objects if s != o}
        elif not objects and FIRST.search(rest):
            firsts |= set(subject)
        elif not objects and LAST.search(rest):
            lasts |= set(subject)
    return needs, not_needs, independent, firsts, lasts


def part_order(card, args):
    """Parts are numbered by what each needs: every dependency the Order line states points back to an earlier part,
    a part it calls first is part 1 and one it calls last is the last part. Each labelled prerequisite (args.after:
    [needed ask, needing ask]) comes first, is stated in the Order line, and is never called independent there."""
    n = _part_count(card)
    if n is None:
        return None
    needs, not_needs, independent, firsts, lasts = order_claims(card)
    backward = sorted((a, b) for a, b in needs if not a < b)
    if backward:
        return "; ".join(f"the Order line says part {b} needs part {a}, but part {a} comes after it" for a, b in backward)
    if firsts - {1}:
        return f"the Order line puts part {min(firsts - {1})} first, but it is not part 1"
    if lasts - {n}:
        return f"the Order line puts part {min(lasts - {n})} last, but it is not part {n}"
    contradicts = sorted((a, b) for a, b in needs if frozenset((a, b)) in independent or (a, b) in not_needs)
    if contradicts:
        a, b = contradicts[0]
        return f"the Order line says part {b} needs part {a} and also that it does not"
    after = getattr(args, "after", None)
    found = _placements(card, args)
    if not after or not found:
        return None
    problems = []
    for p in found:
        bad = [(a, b) for a, b in after if not p[a] < p[b]]
        unstated = [(a, b) for a, b in after if p[a] < p[b] and (p[a], p[b]) not in needs]
        denied = [(a, b) for a, b in after if frozenset((p[a], p[b])) in independent or (p[a], p[b]) in not_needs]
        if not (bad or unstated or denied):
            return None
        problems.append((p, bad, unstated, denied))
    p, bad, unstated, denied = problems[0]
    if bad:
        return "; ".join(f"{b!r} (part {p[b]}) needs {a!r} (part {p[a]}) but does not come after it" for a, b in bad)
    if denied:
        a, b = denied[0]
        return f"the Order line calls part {p[a]} ({a!r}) independent of part {p[b]} ({b!r}), which needs it"
    a, b = unstated[0]
    return f"the Order line does not say that part {p[b]} ({b!r}) needs part {p[a]} ({a!r})"


def part_shapes(card, args):
    """The part holding an ask has the labelled shape (args.shapes: {ask: shape number})."""
    want, found = getattr(args, "shapes", None), _placements(card, args)
    if not want or not found:
        return None
    lines = _part_lines(card)
    shape_at = (lambda n: lines[n][1] if n in lines else None) if lines else (lambda n: _shape_of(card, args))
    if any(all(shape_at(p[a]) == s for a, s in want.items()) for p in found):
        return None
    p = found[0]
    return "; ".join(f"{a!r} is in part {p[a]} of shape {shape_at(p[a])}, expected {s}"
                     for a, s in want.items() if shape_at(p[a]) != s)


FILE_LINE = re.compile(r"file:line|file and line|\w\.\w+:\d+|\bline \d+|文件.{0,4}行|第\s*\d+\s*行", re.IGNORECASE)
EVIDENCE = re.compile(r"\b\d+\.\d+\b|\b(?:output|run|ran|shown?|shows|traceback|equals?|matches|prints?|numbers?|values?|trace|amounts?|cent|reconcil\w*)\b|"
                      r"输出|运行|显示|等于|证据|数字|金额", re.IGNORECASE)


def _done_text(lines):
    """The text of a rewrite's Done means, up to the next label."""
    out, keep = [], False
    for line in lines:
        if any(line.startswith(l) for l in SKELETON) or LEAD_START.match(line) or FIXED_START.match(line):
            keep = line.startswith("Done means:")
        if keep:
            out.append(line)
    return _flat(out)


def why_then_fix(card, args):
    """'Find out why X and fix it' is two parts in order: the cause at file:line with proof, then the fix with a
    test that fails before and passes after (args.why_fix: [cause ask, fix ask])."""
    pair = getattr(args, "why_fix", None)
    if not pair:
        return None
    cause, fix = pair
    asks = getattr(args, "asks", None) or {}
    # Placed on their own, so a wrong merge elsewhere is part-merges' finding, not this rule's.
    found = _placements(card, Namespace(asks={a: asks[a] for a in pair}, groups=[[cause], [fix]])) or []
    if not found:
        return f"{cause!r} and {fix!r} are not two parts"
    p = next((q for q in found if q[cause] < q[fix]), found[0])
    if not p[cause] < p[fix]:
        return f"the fix (part {p[fix]}) comes before the cause (part {p[cause]})"
    units = {int(u.label.split()[-1]): u for u in _units(card, args)}
    c, f = units[p[cause]], units[p[fix]]
    if not FILE_LINE.search(_flat(c.rewrite)):
        return f"the cause part (part {p[cause]}) does not ask for the cause at file:line"
    proof = [l for l in c.rewrite if re.match(r"Proof to show\s*[:：]", l)]
    if not proof or not re.sub(r"^Proof to show\s*[:：]", "", proof[0]).strip():
        return f"the cause part (part {p[cause]}) has no 'Proof to show:' text"
    if not EVIDENCE.search(_done_text(c.rewrite)):
        return f"the cause part's Done means (part {p[cause]}) asks for no proof of the cause"
    if not any(_has(_flat(f.rewrite), en) or _has(_flat(f.rewrite), zh) for en, zh in FIX_IT[-1:]):
        return f"the fix part (part {p[fix]}) does not ask for a test that fails before and passes after"
    return None


RULES = [
    ("section-order", section_order),
    ("reply-line", reply_line),
    ("done-means", done_means),
    ("no-placeholders", no_placeholders),
    ("no-thinking", no_thinking),
    ("no-caps", no_caps),
    ("shape", shape),
    ("already-strong", already_strong),
    ("runner-up", runner_up),
    ("skill", skill),
    ("send-yourself", send_yourself),
    ("skeleton", skeleton),
    ("no-how-steps", no_how_steps),
    ("cause-last", cause_last),
    ("fix-it-lines", fix_it_lines),
    ("owner-sentence", owner_sentence),
    ("bold", bold),
    ("project-tests", project_tests),
    ("words", words),
    ("long-paste", long_paste),
    ("language", language),
    ("proposal", proposal),
    ("parts", parts),
    ("part-count", part_count),
    ("split-suggestion", split_suggestion),
    ("part-merges", part_merges),
    ("part-order", part_order),
    ("part-shapes", part_shapes),
    ("why-then-fix", why_then_fix),
]


def check(card, args):
    """Return [(rule, detail-or-None)] for every rule."""
    return [(name, fn(card, args)) for name, fn in RULES]


def parse_shape(value):
    if value.strip().isdigit() and int(value) in SHAPES:
        return int(value)
    for number, name in SHAPES.items():
        if name.lower() == value.strip().lower():
            return number
    raise argparse.ArgumentTypeError(f"unknown shape {value!r}")


def parse_runner_up(value):
    return 0 if value.strip().lower() == "none" else parse_shape(value)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--shape", type=parse_shape, help="expected shape, number or name; any real shape when omitted")
    parser.add_argument("--runner-up", type=parse_runner_up, help="expected runner-up, number, name or 'none'")
    parser.add_argument("--skill", help="text the header's skill must contain")
    parser.add_argument("--already-strong", action="store_true", help="the prompt is labelled already strong")
    parser.add_argument("--send-yourself", action="store_true", help="the card must show a 'Send this yourself' line")
    parser.add_argument("--changes-code", choices=["yes", "no"],
                        help="whether the task changes code; read-only shapes 3, 8, 9 and 11 default to no")
    parser.add_argument("--lead", choices=["yes", "no"], help="whether the prompt carries a guess at the cause")
    parser.add_argument("--lead-term", action="append", dest="lead_terms",
                        help="a key term of the prompt's guess; it may appear in the Rewrite only on the lead line")
    parser.add_argument("--checks-change", choices=["yes", "no"],
                        help="whether the task checks a change someone made (its Done means must run the project's tests)")
    parser.add_argument("--prompt-file", help="the raw prompt, for the language and long-paste rules")
    parser.add_argument("--parts", type=int, help="expected number of parts; a normal card is 1")
    parser.add_argument("--expect", help="a case's expect.json: its keys fill in what the options above leave out")
    parser.add_argument("card_file", nargs="?", help="card text file; stdin when omitted")
    args = parser.parse_args(argv)
    if args.expect:
        with open(args.expect, encoding="utf-8") as f:
            for key, value in json.load(f).items():
                if getattr(args, key, None) in (None, False):
                    setattr(args, key, value)
    if args.card_file:
        with open(args.card_file, encoding="utf-8") as f:
            card = f.read()
    else:
        sys.stdin.reconfigure(encoding="utf-8")
        card = sys.stdin.read()
    sys.stdout.reconfigure(encoding="utf-8")
    failed = 0
    for name, detail in check(card, args):
        if detail is None:
            print(f"PASS {name}")
        elif isinstance(detail, Skip):
            print(f"SKIP {name}: {detail}")
        else:
            failed += 1
            print(f"FAIL {name}: {detail}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
