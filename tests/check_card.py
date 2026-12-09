"""Check an /improve review card against the spec's fixed rules.

Usage: python tests/check_card.py [--shape <number or name>] [--runner-up <shape or none>]
       [--skill <text>] [--already-strong] [--send-yourself] [CARD_FILE]
Reads the card from CARD_FILE, or from stdin when no file is given. Prints one
"PASS <rule>" or "FAIL <rule>: <detail>" line per rule and exits 1 if any rule fails.

To add a rule, write a function (card, args) -> detail-or-None and append it to RULES.
"""

import argparse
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
        else:
            failed += 1
            print(f"FAIL {name}: {detail}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
