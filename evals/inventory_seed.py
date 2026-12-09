"""Write and read improve inventory entries in a data folder, for the cases that seed one (qs-cost-report,
tests/live_inventory.py) and the checks that read what a session saved.

Usage: python evals/inventory_seed.py <data dir> <kind of task> <skill> <saved path> [<fallback>]

The format is the one SKILL.md's "Picking the skill" gives the agent: one line per entry in
<data dir>/inventory.md, `- <kind of task> → <skill> · saved path: <folder>` (or `· found in session list`),
then an optional ` · fallback: <line>`.
"""

import re
import sys
from pathlib import Path

INVENTORY_FILE = "inventory.md"
SESSION_LIST = "found in session list"

ENTRY = re.compile(r"^- (?P<task>.+?) → (?P<skill>[^·]+?) · (?:saved path: (?P<path>[^·]+?)|" + SESSION_LIST + r")"
                   r"(?: · fallback: (?P<fallback>.+?))?\s*$")


def entry_line(task, skill, saved_path=None, fallback=None):
    """One entry: a kind of task -> the skill, where it was found (a folder, or the session list), a fallback line."""
    where = f"saved path: {saved_path}" if saved_path else SESSION_LIST
    return f"- {task} → {skill} · {where}" + (f" · fallback: {fallback}" if fallback else "")


def parse(text):
    """[{task, skill, path, fallback}] for every line of an inventory file in the entry format; other lines are left
    out (a blank line, or a heading the agent kept)."""
    out = []
    for line in (text or "").splitlines():
        m = ENTRY.match(line.strip())
        if m:
            out.append({k: (v.strip() if v else None) for k, v in m.groupdict().items()})
    return out


def seed(data_dir, task, skill, saved_path=None, fallback=None):
    path = Path(data_dir) / INVENTORY_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a", encoding="utf-8", newline="\n") as f:
        f.write(entry_line(task, skill, saved_path, fallback) + "\n")
    return path


if __name__ == "__main__":
    seed(*sys.argv[1:6])
