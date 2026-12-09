"""Seed one improve inventory entry into a data folder, for a quality case's setup (qs-cost-report).

Usage: python evals/inventory_seed.py <data dir> <kind of task> <skill> <saved path> <fallback>

Ticket 20 defines where improve keeps the user's entries and how one is written. INVENTORY_FILE and
entry_line() are the only places to change when it lands; the case's setup.sh and tests stay as they are.
"""

import sys
from pathlib import Path

INVENTORY_FILE = "inventory.md"


def entry_line(task, skill, saved_path, fallback):
    """One entry, as the spec describes it: a kind of task -> the skill, where it was found, a fallback line."""
    return f"- {task} → {skill} · saved path: {saved_path} · fallback: {fallback}"


def seed(data_dir, task, skill, saved_path, fallback):
    path = Path(data_dir) / INVENTORY_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a", encoding="utf-8", newline="\n") as f:
        f.write(entry_line(task, skill, saved_path, fallback) + "\n")
    return path


if __name__ == "__main__":
    seed(*sys.argv[1:6])
