"""Check an /improve review card against the spec's fixed rules.

Usage: python tests/check_card.py --shape <number or name> [--changes-code yes|no] [--lead yes|no]
                                  [--prompt-file FILE] [CARD_FILE]
Reads the card from CARD_FILE, or from stdin when no file is given. Prints one
"PASS <rule>", "FAIL <rule>: <detail>" or "SKIP <rule>: <why>" line per rule and exits 1
if any rule fails. A rule is skipped only when it needs an expectation that was not given
(the raw prompt, or whether the task changes code).

To add a rule, write a function (card, args) -> detail-or-None and append it to RULES.
Return Skip("why") when the rule cannot be judged from what was given.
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
    """Header -> Why -> You want -> Rewrite -> reply line, each present once in that order."""
    lines = card.strip().splitlines()
    sections = [
        ("header", re.escape(HEADER_PREFIX)),
        ("Why", r"Why:"),
        ("You want", r"You want:"),
        ("Rewrite", r"Rewrite\s*$"),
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
    return None


REPLY_OPTIONS = ("1 Run", "3 Edit", "4 Cancel")


def reply_line(card, args):
    """The card ends on the reply line, which offers every reply the card supports."""
    lines = [l for l in card.strip().splitlines() if l.strip()]
    if not lines or not lines[-1].startswith("Reply:"):
        return "the last line is not the reply line"
    missing = [o for o in REPLY_OPTIONS if o not in lines[-1]]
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
    hits = EMPHASIS_WORDS.findall(prose) + SHOUTING.findall(prose)
    return ("caps " + ", ".join(sorted(set(repr(h) for h in hits)))) if hits else None


def shape(card, args):
    """The header's first field names the expected shape, as 'Name (n)'."""
    first = card.strip().splitlines()[0] if card.strip() else ""
    if not first.startswith(HEADER_PREFIX):
        return "no header"
    picked = first[len(HEADER_PREFIX):].split(" · ")[0].strip()
    expected = f"{SHAPES[args.shape]} ({args.shape})"
    return None if picked.startswith(expected) else f"expected {expected!r}, header says {picked!r}"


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
    """The Rewrite has the five skeleton parts, each once, in order."""
    block = _block(card, "Rewrite")
    if block is None:
        return "no Rewrite section"
    at = []
    for label in SKELETON:
        idx = [i for i, line in enumerate(block) if line.startswith(label)]
        if not idx:
            return f"missing {label!r}"
        at.append(idx[0])
    if at != sorted(at):
        return "parts out of order: " + " -> ".join(l for _, l in sorted(zip(at, SKELETON)))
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


def cause_last(card, args):
    """A guessed cause appears only as the fixed unverified-lead line, after every skeleton part."""
    want = _yes_no(args, "lead")
    for header in ("Rewrite", "Bold"):
        block = _block(card, header)
        if not block:
            continue
        at = [i for i, line in enumerate(block) if any(line.startswith(m) for m in LEAD)]
        if not at:
            continue
        labels = [i for i, line in enumerate(block) if any(line.startswith(l) for l in SKELETON)]
        if labels and at[0] < max(labels):
            return f"the lead in {header} comes before a skeleton part"
        if want == "no":
            return f"{header} has a lead, but the prompt carried no guess at the cause"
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
    bold = _block(card, "Bold")
    if bold is None:
        return None
    bold = _flat(bold)
    has_owner = any(_has(bold, o) for o in OWNER)
    changes = _changes_code(args)
    if changes is None:
        return None if not has_owner or args.shape in OWNER_SHAPES else "owner sentence on the Bold of shape " + str(args.shape)
    expected = changes and args.shape in OWNER_SHAPES
    if expected and not has_owner:
        return "Bold of code work in shape %d lacks the owner sentence" % args.shape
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
        return "shape 1 always explains its field words" if args.shape == 1 else None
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


RULES = [
    ("section-order", section_order),
    ("reply-line", reply_line),
    ("done-means", done_means),
    ("no-placeholders", no_placeholders),
    ("no-thinking", no_thinking),
    ("no-caps", no_caps),
    ("shape", shape),
    ("skeleton", skeleton),
    ("no-how-steps", no_how_steps),
    ("cause-last", cause_last),
    ("fix-it-lines", fix_it_lines),
    ("owner-sentence", owner_sentence),
    ("words", words),
    ("long-paste", long_paste),
    ("language", language),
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


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--shape", required=True, type=parse_shape, help="expected shape, number or name")
    parser.add_argument("--changes-code", choices=["yes", "no"],
                        help="whether the task changes code; read-only shapes 3, 8, 9 and 11 default to no")
    parser.add_argument("--lead", choices=["yes", "no"], help="whether the prompt carries a guess at the cause")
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
