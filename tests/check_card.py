"""Check an /improve review card against the spec's fixed rules.

Usage: python tests/check_card.py [--shape <number or name>] [--runner-up <shape or none>]
       [--skill <text>] [--already-strong] [--send-yourself] [--changes-code yes|no]
       [--lead yes|no] [--prompt-file FILE] [--parts N] [--expect EXPECT_JSON] [CARD_FILE]
Reads the card from CARD_FILE, or from stdin when no file is given. Prints one
"PASS <rule>", "FAIL <rule>: <detail>" or "SKIP <rule>: <why>" line per rule and exits 1
if any rule fails. A rule is skipped only when it needs an expectation that was not given
(the raw prompt, or whether the task changes code).

To add a rule, write a function (card, args) -> detail-or-None and append it to RULES.
Return Skip("why") when the rule cannot be judged from what was given.
"""

import argparse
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
SEND_YOURSELF_REPLY = "Reply: 1 Run the written-out version · 2 Run it bold · 4 Cancel"


def _is_send_yourself(card):
    return any(l.startswith(SEND_YOURSELF) for l in card.splitlines())


def reply_line(card, args):
    """The card ends on the reply line, which offers every reply the card supports."""
    lines = [l for l in card.strip().splitlines() if l.strip()]
    if not lines or not lines[-1].startswith("Reply:"):
        return "the last line is not the reply line"
    options = ("1 Run", "2 Run", "4 Cancel") if _is_send_yourself(card) else REPLY_OPTIONS
    missing = [o for o in options if o not in lines[-1]]
    if missing:
        return "reply line lacks " + ", ".join(missing)
    return None


def done_means(card, args):
    return None if "Done means:" in card else 'no "Done means:" in the card'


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
    line = next((l for l in lines if l.startswith(SEND_YOURSELF)), None)
    if line is None:
        return "no 'Send this yourself:' line" if getattr(args, "send_yourself", False) else None
    if not re.search(r"`/[^`\s]+[^`]*`", line):
        return "the 'Send this yourself:' line has no `/skill ...` command in code"
    if lines[-1].strip() != SEND_YOURSELF_REPLY:
        return f"reply line should be {SEND_YOURSELF_REPLY!r}"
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


def skeleton(card, args):
    """Each rewrite (the card's, or each part's) has the five skeleton parts, each once, in order."""
    if _block(card, "Rewrite") is None:
        return "no Rewrite section"
    for unit in _units(card, args):
        at = []
        for label in SKELETON:
            idx = [i for i, line in enumerate(unit.rewrite) if line.startswith(label)]
            if not idx:
                return unit.detail(f"missing {label!r}")
            at.append(idx[0])
        if at != sorted(at):
            return unit.detail("parts out of order: " + " -> ".join(l for _, l in sorted(zip(at, SKELETON))))
    return None


HOW_STEP = re.compile(r"^(?:\d+[.)]\s|Step \d+\b|第[一二三四五六七八九十\d]+步)", re.IGNORECASE)


def no_how_steps(card, args):
    """Rewrites say what must be true, never numbered steps for how."""
    hits = [line for h in ("Rewrite", "Bold") for line in (_block(card, h) or []) if HOW_STEP.match(line)]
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
        self.label, self.shape, self.rewrite, self.bold = label, shape, rewrite, bold
        self.changes_code, self.done = changes_code, done

    def detail(self, text):
        return f"{self.label}: {text}" if self.label else text


def _units(card, args):
    """The card's rewrites to judge one by one: one for a one-part card, one per part otherwise."""
    rewrite, bold = _block(card, "Rewrite"), _block(card, "Bold")
    if _part_count(card) is None:
        return [Unit("", _shape_of(card, args), rewrite, bold, _changes_code(card, args))]
    given = _yes_no(args, "changes_code")
    lines = _part_lines(card)
    _, rewrites = _split_by_part(rewrite)
    _, bolds = _split_by_part(bold, BOLD_PART_START)
    units = []
    for n in sorted(set(lines) | set(rewrites)):
        shape_ = lines[n][1] if n in lines else None
        changes = False if shape_ in READ_ONLY_SHAPES else (given == "yes" if given else None)
        units.append(Unit(f"part {n}", shape_, rewrites.get(n, []), bolds.get(n),
                          changes, lines[n][3] if n in lines else ""))
    return units


def cause_last(card, args):
    """A guessed cause appears only as the fixed unverified-lead line, after every skeleton part of its rewrite."""
    want = _yes_no(args, "lead")
    for unit in _units(card, args):
        for name, block in (("Rewrite", unit.rewrite), ("Bold", unit.bold)):
            if not block:
                continue
            at = [i for i, line in enumerate(block) if any(line.startswith(m) for m in LEAD)]
            if not at:
                continue
            labels = [i for i, line in enumerate(block) if any(line.startswith(l) for l in SKELETON)]
            if labels and at[0] < max(labels):
                return unit.detail(f"the lead in {name} comes before a skeleton part")
            if want == "no":
                return unit.detail(f"{name} has a lead, but the prompt carried no guess at the cause")
    rewrite = _flat(_block(card, "Rewrite"))
    if want == "yes" and not any(_has(rewrite, m) for m in LEAD):
        return "the prompt's guess at the cause is not passed on as a lead"
    return None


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


OWNER = ("owner and long-term maintainer", "所有者和长期维护者")
FULL_DIFF = ("full diff", "完整 diff", "完整的 diff")
OWNER_SHAPES = {4, 5, 12}


def owner_sentence(card, args):
    """Only the Bold of code work in shapes 4, 5 and 12 carries the owner sentence and asks for the full diff."""
    rewrite = _flat(_block(card, "Rewrite"))
    if any(_has(rewrite, o) for o in OWNER):
        return "the owner sentence is in the Rewrite; it belongs only in Bold"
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
    if unit.changes_code is None:
        return None if not has_owner or unit.shape in OWNER_SHAPES else "owner sentence on the Bold of shape " + str(unit.shape)
    expected = unit.changes_code and unit.shape in OWNER_SHAPES
    if expected and not has_owner:
        return "Bold of code work in shape %d lacks the owner sentence" % unit.shape
    if expected and not any(_has(bold.lower(), d) for d in FULL_DIFF):
        return "Bold has the owner sentence but does not ask for the full diff"
    if has_owner and not expected:
        return "owner sentence on a Bold that is not code work in shapes 4, 5 or 12"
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
    used = _flat((_block(card, "Rewrite") or []) + (_block(card, "Bold") or [])).lower()
    unused = [t for t in (re.split(r"\s*[(（]", t)[0].strip() for t in terms) if t and not _has(used, t.lower())]
    return ("not used in the rewrite: " + ", ".join(unused)) if unused else None


def _prompt(args):
    if getattr(args, "prompt", None) is not None:
        return args.prompt
    path = getattr(args, "prompt_file", None)
    if not path:
        return None
    with open(path, encoding="utf-8") as f:
        return f.read()


LONG_PASTE_LINES = 10


def long_paste(card, args):
    """A long paste shows as one line on the card: no more than 2 of its lines are copied onto it."""
    prompt = _prompt(args)
    if prompt is None:
        return Skip("needs --prompt-file")
    plines = [l.strip() for l in prompt.splitlines() if l.strip()]
    if len(plines) < LONG_PASTE_LINES:
        return None
    card_text = "\n".join(l.lstrip("> ").strip() for l in card.splitlines())
    copied = {l for l in plines if len(l) >= 20 and l in card_text}
    return f"{len(copied)} lines of the paste are copied onto the card" if len(copied) > 2 else None


CARD_LABELS = re.compile(r"\b(?:Why|Assumed|Looked up|You want|Words|Goal|Known|Constraints|Done means|Proof to show|"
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
    lines = [l for l in card.strip().splitlines()
             if not l.startswith(HEADER_PREFIX) and not l.startswith("Reply:") and not l.startswith("Words:")]
    body = CARD_LABELS.sub(" ", "\n".join(l.lstrip("> ") for l in lines))
    want, got = main_language(prompt), main_language(body)
    return None if want == got else f"prompt is {want}, card is {got}"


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
    return None


def part_count(card, args):
    """The card has the expected number of parts (a normal card counts as one)."""
    want = getattr(args, "parts", None)
    if want is None:
        return None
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


def part_order(card, args):
    """Each part comes after the parts it needs (args.after: [needed ask, needing ask] pairs)."""
    after = getattr(args, "after", None)
    found = _placements(card, args)
    if not after or not found:
        return None
    if any(all(p[a] < p[b] for a, b in after) for p in found):
        return None
    p = found[0]
    bad = [(a, b) for a, b in after if not p[a] < p[b]]
    return "; ".join(f"{b!r} (part {p[b]}) needs {a!r} (part {p[a]}) but does not come after it" for a, b in bad)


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


FILE_LINE = re.compile(r"file:line|file and line|\w\.\w+:\d+|文件.{0,4}行", re.IGNORECASE)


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
    if not FILE_LINE.search(_flat(c.rewrite) + " " + c.done):
        return f"the cause part (part {p[cause]}) does not ask for the cause at file:line"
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
    ("words", words),
    ("long-paste", long_paste),
    ("language", language),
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
