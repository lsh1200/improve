"""Read and check eval cases in evals/ (a case is a folder: prompt.md (front matter, then the message), expect.json, graders/*.md, optional scaffold.sh).

load_card(dir) gives a card case's message, expectations and judge items; lint_card(dir) and
lint_quality(dir) list what breaks the format; practice_files() is the practice project as a run sees it.
"""

import json
import re
from dataclasses import dataclass
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
EVALS = REPO / "evals"
PRACTICE = EVALS / "practice"
PRACTICE_PARTS = ("csvsummary", "tests", "data", "bench.py", "README.md")
HIDDEN = {"MAINTAINER.md"}
IMPROVE_PREFIX = "/improve !go "

PROMPT_KEYS = {"schema_version", "name", "description", "tags", "plugins", "runs", "expected_outcome", "model",
               "max_turns", "timeout_seconds", "allowed_tools", "disallowed_tools", "append_system_prompt", "env"}


def _scalar(text):
    text = text.strip()
    if text.startswith("[") and text.endswith("]"):
        return [_scalar(x) for x in text[1:-1].split(",") if x.strip()]
    if re.fullmatch(r"-?\d+", text):
        return int(text)
    if len(text) >= 2 and text[0] == text[-1] and text[0] in "\"'":
        return text[1:-1]
    return text


def split_frontmatter(text):
    """(meta, body) for a `---` frontmatter file; only the flat `key: value` lines the cases use."""
    text = text.replace("\r\n", "\n")
    m = re.match(r"---\n(.*?)\n---\n?(.*)", text, re.DOTALL)
    if not m:
        return {}, text.strip()
    meta = {}
    for line in m.group(1).splitlines():
        if line.strip() and not line.startswith((" ", "#")) and ":" in line:
            key, value = line.split(":", 1)
            meta[key.strip()] = _scalar(value)
    return meta, m.group(2).strip()


def read(path):
    return Path(path).read_text(encoding="utf-8")


def graders(case_dir):
    """{name: (meta, body)} for every graders/*.md of a case."""
    return {p.stem: split_frontmatter(read(p)) for p in sorted((Path(case_dir) / "graders").glob("*.md"))}


@dataclass
class CardCase:
    dir: Path
    name: str
    message: str        # the whole message sent, `/improve ...`
    expect: dict        # expect.json
    judge_items: dict   # {grader name: criteria} for the llm graders


def load_card(case_dir):
    case_dir = Path(case_dir)
    meta, body = split_frontmatter(read(case_dir / "prompt.md"))
    items = {n: b for n, (m, b) in graders(case_dir).items() if m.get("type") == "llm"}
    return CardCase(case_dir, meta.get("name", case_dir.name), body,
                    json.loads(read(case_dir / "expect.json")), items)


def practice_files():
    """{relative path: text} of the practice project as a run sees it: no maintainer note, no caches."""
    files = {}
    for part in PRACTICE_PARTS:
        p = PRACTICE / part
        for f in (sorted(p.rglob("*")) if p.is_dir() else [p]):
            if f.is_file() and f.name not in HIDDEN and "__pycache__" not in f.parts:
                files[f.relative_to(PRACTICE).as_posix()] = f.read_text(encoding="utf-8")
    return files


def _lint_common(case_dir, name, tag):
    problems = []
    case_dir = Path(case_dir)
    if not (case_dir / "prompt.md").exists():
        return [f"{case_dir}: no prompt.md"]
    meta, body = split_frontmatter(read(case_dir / "prompt.md"))
    unknown = set(meta) - PROMPT_KEYS
    if unknown:
        problems.append(f"{case_dir.name}: prompt.md has keys plugin eval refuses: {sorted(unknown)}")
    if meta.get("name") != name:
        problems.append(f"{case_dir.name}: name should be {name!r}, is {meta.get('name')!r}")
    if tag not in (meta.get("tags") or []):
        problems.append(f"{case_dir.name}: tags should include {tag!r}")
    if not body:
        problems.append(f"{case_dir.name}: prompt.md has no prompt")
    case_yaml = read(case_dir / "case.yaml") if (case_dir / "case.yaml").exists() else ""
    if f"name: {name}" not in case_yaml or "scaffold_script: scaffold.sh" not in case_yaml:
        problems.append(f"{case_dir.name}: case.yaml must set name: {name} and scaffold_script: scaffold.sh")
    scaffold = case_dir / "scaffold.sh"
    if not scaffold.exists() or read(scaffold) != read(EVALS / "case-scaffold.sh"):
        problems.append(f"{case_dir.name}: scaffold.sh must be a copy of evals/case-scaffold.sh")
    found = graders(case_dir)
    if not found:
        problems.append(f"{case_dir.name}: no graders/*.md (plugin eval refuses a case without one)")
    for gname, (gmeta, _) in found.items():
        if "type" not in gmeta:
            problems.append(f"{case_dir.name}: grader {gname} has no type")
    return problems


def lint_card(case_dir):
    case_dir = Path(case_dir)
    problems = _lint_common(case_dir, f"card-{case_dir.name}", "card")
    _, body = split_frontmatter(read(case_dir / "prompt.md")) if (case_dir / "prompt.md").exists() else ({}, "")
    if not body.startswith("/improve"):
        problems.append(f"{case_dir.name}: the message must start with /improve")
    try:
        expect = json.loads(read(case_dir / "expect.json"))
        if "asks" in expect:
            problems += [f"{case_dir.name}: {m}" for m in lint_split(expect)]
        elif not isinstance(expect.get("shape"), int) or not 1 <= expect["shape"] <= 12:
            problems.append(f"{case_dir.name}: expect.json needs a shape from 1 to 12")
        per_ask = "asks" in expect and isinstance(expect.get("changes_code"), dict) and \
            set(expect["changes_code"]) == set(expect["asks"]) and all(isinstance(v, bool) for v in expect["changes_code"].values())
        if not isinstance(expect.get("changes_code"), bool) and not per_ask:
            problems.append(f"{case_dir.name}: expect.json needs changes_code true or false, or for a split case {{ask: true or false}} (the fix-it rule reads it)")
    except (OSError, ValueError) as e:
        problems.append(f"{case_dir.name}: expect.json unreadable: {e}")
    shown = graders(case_dir).get("card-shown")
    if not shown or shown[0].get("type") != "regex":
        problems.append(f"{case_dir.name}: needs graders/card-shown.md (regex on the card header)")
    return problems


def lint_split(expect):
    """A split case's labels (the checker's part rules read them): `asks` {name: pattern found in the part
    carrying it}, `groups` (the asks of each expected part, every ask once), `parts`, and optional `after`
    [[needed, needing]], `shapes` {ask: shape}, `why_fix` [cause, fix] and `excluded` {name: pattern}."""
    problems = []
    asks = expect.get("asks")
    if not isinstance(asks, dict) or not asks:
        return ["expect.json asks must map each ask's name to a pattern"]
    for name, pattern in list(asks.items()) + list((expect.get("excluded") or {}).items()):
        try:
            re.compile(pattern)
        except (re.error, TypeError) as e:
            problems.append(f"pattern for {name!r} does not compile: {e}")
    groups = expect.get("groups") or []
    placed = [a for g in groups for a in g]
    if sorted(placed) != sorted(asks):
        problems.append("groups must hold every ask exactly once")
    if expect.get("parts") != len(groups):
        problems.append(f"parts is {expect.get('parts')!r} but groups make {len(groups)}")
    named = [a for pair in expect.get("after", []) for a in pair] + list(expect.get("shapes", {})) + \
        list(expect.get("why_fix", []))
    unknown = sorted(set(named) - set(asks))
    if unknown:
        problems.append(f"after, shapes or why_fix name unknown asks: {unknown}")
    return problems


def lint_quality(case_dir):
    """Both arms well formed, and differing only in their names and the improve arm's `/improve !go ` prefix."""
    case_dir = Path(case_dir)
    problems = []
    for arm in ("raw", "improve"):
        problems += _lint_common(case_dir / arm, f"{case_dir.name}-{arm}", "quality")
    if problems:
        return problems
    raw_meta, raw_body = split_frontmatter(read(case_dir / "raw" / "prompt.md"))
    imp_meta, imp_body = split_frontmatter(read(case_dir / "improve" / "prompt.md"))
    if raw_body.startswith("/improve"):
        problems.append("raw arm: the prompt must be the raw prompt, without /improve")
    if imp_body != IMPROVE_PREFIX + raw_body:
        problems.append("improve arm: the prompt must be '/improve !go ' followed by the raw arm's prompt")
    if {k: v for k, v in raw_meta.items() if k != "name"} != {k: v for k, v in imp_meta.items() if k != "name"}:
        problems.append("the arms' prompt.md settings differ beyond the name")
    if graders(case_dir / "raw") != graders(case_dir / "improve"):
        problems.append("the arms' graders differ; the checklist must be identical")
    if not any(m.get("type") == "llm" for m, _ in graders(case_dir / "raw").values()):
        problems.append("no llm grader: the quality checklist is judged")
    return problems


def overlapping_quality_names_in(names):
    """Pairs (a, b) where b starts with a + "-": the glob `a-*` that selects a's arms would also select b's."""
    return [(a, b) for a in sorted(names) for b in sorted(names) if a != b and b.startswith(a + "-")]


def overlapping_quality_names(quality_dir):
    return overlapping_quality_names_in([p.name for p in Path(quality_dir).iterdir() if p.is_dir()])
