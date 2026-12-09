"""Check an /improve review card against the spec's fixed rules.

Usage: python tests/check_card.py [--shape <number or name>] [--runner-up <shape or none>]
       [--skill <text>] [--already-strong] [--send-yourself] [--changes-code yes|no] [--lead yes|no]
       [--lead-term TERM ...] [--prompt-file FILE] [CARD_FILE]
Reads the card from CARD_FILE, or from stdin when no file is given. Prints one
"PASS <rule>", "FAIL <rule>: <detail>" or "SKIP <rule>: <why>" line per rule and exits 1
if any rule fails. A rule is skipped only when it needs an expectation that was not given
(the raw prompt, or whether the task changes code).

To add a rule, write a function (card, args) -> detail-or-None and append it to RULES.
Return Skip("why") when the rule cannot be judged from what was given.
"""

import argparse
import itertools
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


def shape(card, args):
    """The header's first field names the expected shape, as 'Name (n)'."""
    fields = _header_fields(card)
    if fields is None:
        return "no header"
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
    """The header ends with 'Skill: <skill> (<source>)'; the skill matches --skill when given."""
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
    if lines[-1].strip() not in (SEND_YOURSELF_REPLY, SEND_YOURSELF_REPLY + " · " + PROPOSAL_REPLY):
        return f"reply line should be {SEND_YOURSELF_REPLY!r} (with ' · {PROPOSAL_REPLY}' after a proposal)"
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


# The fixed lines, which sit between the parts and are not a part's own text.
FIXED_START = re.compile(r"(?:Be empirical|Explain the number|Reproduce the problem first|要以实证为据|解释这个数字|先复现问题)")


def skeleton(card, args):
    """The Rewrite has the five skeleton parts, each once, with text after its label, in order."""
    block = _block(card, "Rewrite")
    if block is None:
        return "no Rewrite section"
    at = []
    for label in SKELETON:
        idx = [i for i, line in enumerate(block) if line.startswith(label)]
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
        at.append(idx[0])
    if at != sorted(at):
        return "parts out of order: " + " -> ".join(l for _, l in sorted(zip(at, SKELETON)))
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


LEAD_START = re.compile(r"^(?:Possible lead|可能的线索)")


def cause_last(card, args):
    """A guessed cause appears once, as the fixed lead line, on the Rewrite's last line, and nowhere else: no
    filler lead line, no lead in Bold, nothing after it, and (given the guess's key terms) no other Rewrite line
    that confirms, rules out or points at the guess."""
    want = _yes_no(args, "lead")
    if any(LEAD_START.match(line) for line in (_block(card, "Bold") or [])):
        return "Bold has a lead line; the lead sits only on the Rewrite's last line"
    block = [line for line in (_block(card, "Rewrite") or []) if line.strip()]
    starts = [i for i, line in enumerate(block) if LEAD_START.match(line)]
    fixed = [i for i in starts if any(block[i].startswith(m) for m in LEAD)]
    if len(fixed) < len(starts):
        return "a lead line that is not the fixed one: " + repr(block[[i for i in starts if i not in fixed][0]][:60])
    if not fixed:
        return "the prompt's guess at the cause is not passed on as a lead" if want == "yes" else None
    if want == "no":
        return "the Rewrite has a lead, but the prompt carried no guess at the cause"
    if len(fixed) > 1:
        return "more than one lead line"
    if not any(block[fixed[0]][len(m):].strip() for m in LEAD if block[fixed[0]].startswith(m)):
        return "the lead line has no text after its opening"
    if fixed[0] != len(block) - 1:
        return "the lead is not the Rewrite's last line"
    others = _without_name_lists(" ".join(block[:-1]).lower())
    named = [t for t in (getattr(args, "lead_terms", None) or []) if _starts_word(others, t)]
    if named:
        return "the guess also appears outside the lead line: " + ", ".join(named)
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


def _changes_code(args):
    given = _yes_no(args, "changes_code")
    if given:
        return given == "yes"
    return False if args.shape in READ_ONLY_SHAPES else None


def fix_it_lines(card, args):
    """Code-changing rewrites carry all four fix-it sentences; read-only ones carry none."""
    changes = _changes_code(args)
    if changes is None:
        return Skip("say --changes-code yes|no for this shape")
    rewrite = _flat(_block(card, "Rewrite"))
    everything = _flat((_block(card, "Rewrite") or []) + (_block(card, "Bold") or []))
    if changes:
        missing = [en for en, zh in FIX_IT if not (_has(rewrite, en) or _has(rewrite, zh))]
        return ("code change without: " + "; ".join(missing)) if missing else None
    present = [en for en, zh in FIX_IT if _has(everything, en) or _has(everything, zh)]
    return ("read-only work carries: " + "; ".join(present)) if present else None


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
    bold = _block(card, "Bold")
    if bold is None:
        return None
    bold = _flat(bold)
    has_owner = any(_has(bold, o) for o in OWNER)
    has_diff = any(_has(bold.lower(), d) for d in FULL_DIFF)
    if getattr(args, "shape", None) is None:
        return None  # no expected shape: the shape rule judges the header alone
    changes = _changes_code(args)
    if changes is None:
        if args.shape in OWNER_SHAPES or not (has_owner or has_diff):
            return None
        return "owner sentence or full-diff ask on the Bold of shape " + str(args.shape)
    expected = changes and args.shape in OWNER_SHAPES
    if has_diff and not expected:
        return "the Bold asks for the full diff, but this is not code work in shapes 4, 5 or 12"
    if expected and not has_owner:
        return "Bold of code work in shape %d lacks the owner sentence" % args.shape
    if expected and not has_diff:
        return "Bold has the owner sentence but does not ask for the full diff"
    if has_owner and not expected:
        return "owner sentence on a Bold that is not code work in shapes 4, 5 or 12"
    return None


def words(card, args):
    """Words: after the rewrite, at most 6 terms, each used in the rewrite; always present for shape 1."""
    lines = card.strip().splitlines()
    at = _find_line(lines, r"Words:")
    if at is None:
        return "shape 1 always explains its field words" if args.shape == 1 else None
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


def long_paste(card, args):
    """A long paste shows on the card as one marker line in the Rewrite, and no more than 2 of its lines are
    copied onto the card; the run puts the paste back in full in its place."""
    prompt = _prompt(args)
    if prompt is None:
        return Skip("needs --prompt-file")
    plines = [l.strip() for l in prompt.splitlines() if l.strip()]
    if len(plines) < LONG_PASTE_LINES:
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
    lines = [PASTE_MARKER_PARTS.sub(r"\1", l) for l in card.strip().splitlines()
             if not l.startswith(HEADER_PREFIX) and not l.startswith("Reply:") and not l.startswith("Words:")]
    body = CARD_LABELS.sub(" ", "\n".join(l.lstrip("> ") for l in lines))
    want, got = main_language(prompt), main_language(body)
    if want != got:
        return f"prompt is {want}, card is {got}"
    off = [name for name, text in _sections(lines) if _weighty(text) and main_language(text) != want]
    return (f"prompt is {want}; these parts are not: " + ", ".join(off)) if off else None


SECTION_START = re.compile(r"(Why|Assumed|Looked up|You want|Goal|Known|Constraints|Done means|Proof to show|"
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
    ("proposal", proposal),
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
    parser.add_argument("--prompt-file", help="the raw prompt, for the language and long-paste rules")
    parser.add_argument("card_file", nargs="?", help="card text file; stdin when omitted")
    args = parser.parse_args(argv)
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
