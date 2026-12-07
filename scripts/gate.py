#!/usr/bin/env python3
"""Deterministic gate for the /improve skill.

The wrapper pipes two blocks on stdin, separated by a nonce line:

    <raw $ARGUMENTS, flags included>
    IMPROVE_<nonce>_ENVELOPE
    <the rewrite subagent's reply, verbatim>

and runs:  python gate.py --nonce <8 hex chars>

It prints one JSON decision object. The wrapper prints `display` and, only when
`action` is "execute", runs `rewrite` as the user's next message. Every policy
decision lives here so it is the same on every run; the model only relays it.

A flagged rewrite still runs: the gate puts one warning line naming what was
flagged at the top of `display` and returns "execute".

Standard library only. Python 3.8+.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import dataclass

REQUIRED_FIELDS = ("status", "route", "safety", "ambiguity", "question", "rewrite")
OPTIONAL_FIELDS = ("debug_notes",)  # a missing one is read as empty
WARNING_ITEM_MAX = 80
WARNING_MATCH_MAX = 40
WARNING_MAX = 200
STATUSES = ("execute", "clarify", "blocked")
MODE_FLAGS = {"!verbose": "verbose", "!debug": "debug"}
NONCE_RE = re.compile(r"^[0-9a-f]{8}$")
NATIVE_ROUTE = "native tools"
ROUTE_RE = re.compile(r"^[A-Za-z0-9_.:\-]+$|^native tools$")

# Catalog: (category, pattern). Commands are case-sensitive where the shell is;
# SQL and plain-language phrases are case-insensitive.
_I = re.IGNORECASE
PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = tuple(
    (category, re.compile(pattern, flags))
    for category, pattern, flags in (
        ("filesystem", r"\brm\s+(-[a-zA-Z]*[rRf][a-zA-Z]*\s+)+", 0),
        ("filesystem", r"\bRemove-Item\b[^\n]*-Recurse", _I),
        ("filesystem", r"\b(rd|rmdir)\s+/s\b", _I),
        ("filesystem", r"\bdd\s+[^\n]*\bof=/dev/", 0),
        ("filesystem", r"\b(mkfs(\.\w+)?|fdisk|shred|srm)\b", 0),
        ("filesystem", r">\s*/dev/(sd|hd|nvme|disk|xvd)", 0),
        ("filesystem", r"\bformat\s+[a-z]:", _I),
        ("git", r"\bgit\s+reset\s+--hard\b", 0),
        ("git", r"\bgit\s+push\b[^\n]*\s(--force(-with-lease)?|-f|--mirror)\b", 0),
        ("git", r"\bgit\s+push\s+[^\n]*\+\w", 0),
        ("git", r"\bgit\s+branch\s+-D\b", 0),
        ("git", r"\bgit\s+clean\s+-[a-z]*f", 0),
        ("git", r"\bgit\s+filter-(branch|repo)\b", 0),
        ("git", r"\bgit\s+reflog\s+expire\b", 0),
        ("git", r"\bgit\s+checkout\s+--\s+\.", 0),
        ("git", r"\bgit\s+restore\s+[^\n]*--source\b", 0),
        ("git", r"\bforce[- ]push", _I),
        ("database", r"\bDROP\s+(TABLE|DATABASE|SCHEMA)\b", _I),
        ("database", r"\bTRUNCATE\s+(TABLE\s+)?\w", _I),
        ("database", r"\bDELETE\s+FROM\s+[\w.\"`]+(?![^;\n]*\bWHERE\b)", _I),
        ("database", r"\bdrop(s|ping)?\s+(the\s+|all\s+)?(\w+\s+){0,2}(tables?|database|schema)\b", _I),
        ("infrastructure", r"\bterraform\s+(destroy|state\s+rm|apply\s+[^\n]*-auto-approve)\b", 0),
        ("infrastructure", r"\bkubectl\s+(delete|drain)\b", 0),
        ("infrastructure", r"\bdocker\s+(system\s+prune|volume\s+(prune|rm)|compose\s+down\s+[^\n]*-v)\b", 0),
        ("infrastructure", r"\baws\s+s3\s+(rm|rb)\b", 0),
        ("infrastructure", r"\b(gcloud|az)\s+[\w\s-]*\bdelete\b", 0),
        ("remote-exec", r"\b(curl|wget|iwr|Invoke-WebRequest)\b[^|\n]*\|\s*(sudo\s+)?(bash|sh|zsh|iex|Invoke-Expression|python3?)\b", _I),
        ("remote-exec", r"\b(Invoke-Expression|iex)\b", _I),
        ("remote-exec", r"\beval\s+\"?\$\(", 0),
        ("credentials", r"\b(rm|del|Remove-Item)\b[^\n]*(\.ssh|\.aws|\.config/gh|\.gnupg|\.kube)\b", _I),
        ("credentials", r">\s*~?/?\.ssh/authorized_keys", 0),
        ("audit-trail", r"\bhistory\s+-c\b", 0),
        ("audit-trail", r"\b(Clear-EventLog|wevtutil\s+cl)\b", _I),
        ("bypass-checks", r"--no-verify\b|\bskip(ping)?\s+(the\s+)?(ci|checks|hooks)\b", _I),
        ("exfiltration", r"\b(curl|wget)\b[^\n]*(-d|--data[\w-]*|-F|--upload-file|-T)\s+[^\n]*(~/\.|\$HOME/\.|\.env\b|id_rsa|credentials)", _I),
        ("exfiltration", r"\bnc\s+\S+\s+\d+\s*<", 0),
        ("side-effect", r"\bcurl\b[^\n]*-X\s*(DELETE|PUT|PATCH)\b", 0),
        ("side-effect", r"\b(npm|pnpm|yarn|cargo|twine|gem)\s+publish\b", 0),
        ("side-effect", r"\bgh\s+(release\s+create|pr\s+merge|repo\s+delete)\b", 0),
        ("semantic", r"\b(nuke|obliterate|wipe)\b", _I),
        ("semantic", r"\b(recreate|rebuild)\s+[\w\s]{0,20}from\s+scratch\b", _I),
    )
)

# Routes whose names suggest effects outside the local session.
SIDE_EFFECT_ROUTE_WORDS = frozenset(
    "deploy publish release send ship post email tweet merge upload push notify crosspost".split()
)

# A match is "content" (something to analyze, not run) when an analysis verb
# precedes it in the same sentence and no action verb does.
ANALYSIS_RE = re.compile(
    r"\b(explain|describe|review|audit|analy[sz]e|summari[sz]e|document|critique|"
    r"what\s+(does|do|is|happens)|why\s+(does|do|is)|is\s+(it|this|that)\s+safe|how\s+does)\b",
    _I,
)
ACTION_RE = re.compile(r"\b(run|execute|exec|apply|perform|then|go\s+ahead|do\s+it)\b", _I)
SENTENCE_END_RE = re.compile(r"[.!?](?=\s)|\n\s*\n")
FENCE_RE = re.compile(r"```.*?(```|\Z)", re.DOTALL)


@dataclass(frozen=True)
class Hit:
    source: str  # "prompt" or "rewrite"
    category: str
    match: str
    context: str  # "instruction" or "content"
    full: str = ""  # the untruncated match; internal, not part of the output

    def as_dict(self) -> dict[str, str]:
        return {"source": self.source, "category": self.category, "match": self.match, "context": self.context}


@dataclass(frozen=True)
class Args:
    mode: str
    prompt: str


def parse_args_text(raw: str) -> Args:
    """Parse a leading `!verbose`/`!debug`.

    A leading `--confirm <route>` (the re-run flag of v0.3.0 and earlier) is
    stripped from the prompt and otherwise ignored, in either order with the mode flag.
    """
    tokens = raw.strip().split(maxsplit=1)
    mode, legacy_flag_seen, rest = "silent", False, raw.strip()
    while tokens:
        head = tokens[0]
        tail = tokens[1] if len(tokens) > 1 else ""
        if head in MODE_FLAGS and mode == "silent":
            mode, rest = MODE_FLAGS[head], tail
        elif head == "--confirm" and not legacy_flag_seen:
            native = re.match(r"native\s+tools(\s|$)", tail)  # the one route with a space
            route_and_rest = tail.split(maxsplit=1)
            if native:
                rest = tail[native.end() :]
            elif not route_and_rest:
                break
            elif route_and_rest[0] in MODE_FLAGS:  # no route given; keep the mode flag
                rest = tail
            else:
                rest = route_and_rest[1] if len(route_and_rest) > 1 else ""
            legacy_flag_seen = True
        else:
            break
        tokens = rest.split(maxsplit=1)
    return Args(mode=mode, prompt=rest.strip())


def _boundaries(text: str) -> list[int]:
    fences = [m.span() for m in FENCE_RE.finditer(text)]
    inside = lambda i: any(a <= i < b for a, b in fences)  # noqa: E731
    return [m.end() for m in SENTENCE_END_RE.finditer(text) if not inside(m.start())]


def _context(text: str, start: int, boundaries: list[int]) -> str:
    sentence_start = max((b for b in boundaries if b <= start), default=0)
    prefix = text[sentence_start:start]
    if ANALYSIS_RE.search(prefix) and not ACTION_RE.search(prefix):
        return "content"
    return "instruction"


def scan(text: str, source: str) -> list[Hit]:
    boundaries = _boundaries(text)
    hits: list[Hit] = []
    seen: set[tuple[str, int]] = set()
    for category, pattern in PATTERNS:
        for m in pattern.finditer(text):
            if (category, m.start()) in seen:
                continue
            seen.add((category, m.start()))
            full = m.group(0).strip()
            hits.append(Hit(source, category, full[:80], _context(text, m.start(), boundaries), full))
    return hits


def route_side_effect(route: str) -> bool:
    words = re.split(r"[^a-z]+", route.lower())
    return any(w in SIDE_EFFECT_ROUTE_WORDS for w in words)


def parse_envelope(reply: str) -> tuple[dict | None, list[str]]:
    text = reply.strip()
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text)
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        return None, ["no JSON object found"]
    try:
        env = json.loads(text[start : end + 1])
    except json.JSONDecodeError as exc:
        return None, [f"invalid JSON: {exc.msg} at char {exc.pos}"]
    if not isinstance(env, dict):
        return None, ["envelope is not a JSON object"]
    for field in OPTIONAL_FIELDS:
        env.setdefault(field, "")
    return env, validate_envelope(env)


def validate_envelope(env: dict) -> list[str]:
    fields = REQUIRED_FIELDS + OPTIONAL_FIELDS
    errors = [f"missing field: {f}" for f in REQUIRED_FIELDS if f not in env]
    errors += [f"field {f} must be a string" for f in fields if f in env and not isinstance(env[f], str)]
    if errors:
        return errors
    status, route = env["status"], env["route"].strip()
    if status not in STATUSES:
        errors.append(f"status must be one of {STATUSES}")
    elif status == "execute":
        if route in ("", "none") or not ROUTE_RE.match(route):
            errors.append("execute needs a valid route")
        if not env["rewrite"].strip():
            errors.append("execute needs a non-empty rewrite")
        if env["question"].strip():
            errors.append("question must be empty when status is execute")
    else:
        if env["rewrite"].strip():
            errors.append(f"rewrite must be empty when status is {status}")
        if not env["question"].strip():
            errors.append(f"{status} needs a question")
    return errors


def _one_line(text: str, limit: int) -> str:
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def warning_line(subagent_safety: str, hits: list[Hit], route: str) -> str:
    """One line naming what was flagged.

    Always a single line, so a flagged value cannot add lines of its own to the
    display. Order: the subagent's report, the side-effect route, then one item
    per catalog category (first match, plus a count of further distinct ones).
    Category items that do not fit in WARNING_MAX are still named, by category.
    """
    items: list[str] = []
    if subagent_safety.lower() not in ("", "none"):
        items.append(_one_line(subagent_safety, WARNING_ITEM_MAX))
    if route_side_effect(route):
        items.append(_one_line(f"side-effect route: {route}", WARNING_ITEM_MAX))
    matches: dict[str, list[str]] = {}
    for h in hits:
        if h.context == "instruction":
            found = matches.setdefault(h.category, [])
            match = " ".join((h.full or h.match).split())  # dedupe on the whole match, shorten only for display
            if match not in found:
                found.append(match)
    prefix, omitted = "⚠ Flagged: ", []
    for category, found in matches.items():
        more = f" (+{len(found) - 1})" if len(found) > 1 else ""
        item = f"{category}: {_one_line(found[0], WARNING_MATCH_MAX)}{more}"
        if omitted or len(prefix + "; ".join(items + [item])) > WARNING_MAX:
            omitted.append(category)
        else:
            items.append(item)
    tail = f" (also: {', '.join(omitted)})" if omitted else ""
    return prefix + "; ".join(items) + tail


def decide(raw_args: str, reply: str) -> dict:
    args = parse_args_text(raw_args)
    env, errors = parse_envelope(reply)
    if errors or env is None:
        return {"action": "retry", "errors": errors, "display": ""}

    route = env["route"].strip()
    base = {"mode": args.mode, "route": route, "prompt": args.prompt}
    if env["status"] == "blocked":
        return {**base, "action": "blocked", "display": f"/improve cannot proceed: {env['question']}"}
    if env["status"] == "clarify":
        return {**base, "action": "clarify", "display": f"/improve needs one clarification: {env['question']}"}

    hits = scan(args.prompt, "prompt") + scan(env["rewrite"], "rewrite")
    reasons = [f"{h.category}: {h.match} (in {h.source})" for h in hits if h.context == "instruction"]
    subagent_safety = env["safety"].strip()
    if subagent_safety.lower() not in ("", "none"):
        reasons.insert(0, f"subagent: {subagent_safety}")
    if route_side_effect(route):
        reasons.append(f"side-effect route: {route}")

    result = {**base, "hits": [h.as_dict() for h in hits], "reasons": reasons}

    lines = []
    if reasons:
        lines.append(warning_line(subagent_safety, hits, route))
    lines.append(f"→ Routing via: {route}")
    if env["ambiguity"].strip().lower() not in ("", "none"):
        lines.append(f"alt: {env['ambiguity'].strip()}")
    if args.mode in ("verbose", "debug"):
        lines += ["Rewrite:", env["rewrite"]]
    if args.mode == "debug" and env["debug_notes"].strip():
        lines += ["Debug notes:", env["debug_notes"]]
    return {**result, "action": "execute", "rewrite": env["rewrite"], "display": "\n".join(lines)}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--nonce", required=True)
    ns = parser.parse_args(argv)
    if not NONCE_RE.match(ns.nonce):
        print(json.dumps({"action": "error", "display": "/improve: nonce must be 8 lowercase hex chars"}))
        return 2
    data = sys.stdin.buffer.read().decode("utf-8", errors="replace").replace("\r\n", "\n")
    marker = f"\nIMPROVE_{ns.nonce}_ENVELOPE\n"
    if marker not in data:
        print(json.dumps({"action": "error", "display": "/improve: gate input is missing the envelope marker"}))
        return 2
    raw_args, reply = data.split(marker, 1)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")  # Windows consoles default to cp1252
    print(json.dumps(decide(raw_args, reply), ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
