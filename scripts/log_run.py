"""Log one improve run: append it to the data folder's log.jsonl and keep only the last 200 runs.

Usage: python3 log_run.py <data folder>/run.json

run.json holds one JSON object (see SKILL.md, Learning):
  {"prompt": str, "shapes": [int], "skills": [str], "replies": [str], "ran": str or null,
   "proposal": {"kind": "default" | "inventory", "text": str, "outcome": "saved" | "declined"}}   (proposal optional)

The data folder is run.json's folder. The script adds the date, writes the whole log again through a temp file and
an atomic rename (so the log is always a valid file, one JSON object per line), adds a declined proposal to
declined.md, and deletes run.json. A bad record is refused with the reason (exit 2) and nothing is written.
Python 3.8+, standard library only.
"""

import datetime
import json
import os
import sys
import tempfile
from pathlib import Path

LOG = "log.jsonl"
DECLINED = "declined.md"
KEEP = 200


def check(record):
    """The reason the record is not a run line, or None."""
    if not isinstance(record, dict):
        return "the record is not a JSON object"
    want = {"prompt": str, "shapes": list, "skills": list, "replies": list}
    for key, kind in want.items():
        if not isinstance(record.get(key), kind):
            return f"{key!r} is missing or not a {kind.__name__}"
    if not all(isinstance(s, int) and not isinstance(s, bool) and 1 <= s <= 12 for s in record["shapes"]):
        return "'shapes' must hold shape numbers 1 to 12"
    if not all(isinstance(s, str) for s in record["skills"] + record["replies"]):
        return "'skills' and 'replies' must hold strings"
    if "ran" not in record or not (record["ran"] is None or isinstance(record["ran"], str)):
        return "'ran' must be the text that ran, or null"
    p = record.get("proposal")
    if p is not None:
        if not isinstance(p, dict) or p.get("kind") not in ("default", "inventory") \
                or p.get("outcome") not in ("saved", "declined") or not isinstance(p.get("text"), str) \
                or not p["text"].strip():
            return "'proposal' needs kind (default or inventory), text, and outcome (saved or declined)"
    extra = set(record) - {"prompt", "shapes", "skills", "replies", "ran", "proposal", "date"}
    if extra:
        return "unknown fields: " + ", ".join(sorted(extra))
    return None


def _write_atomic(path, text):
    fd, tmp = tempfile.mkstemp(prefix=path.name + ".", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.remove(tmp)
        raise


def _log_lines(path):
    """The log's run lines; a line that is not a JSON object (a hand edit gone wrong) is dropped and reported."""
    if not path.exists():
        return []
    out = []
    for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            ok = isinstance(json.loads(line), dict)
        except ValueError:
            ok = False
        if ok:
            out.append(line)
        else:
            print(f"log_run: dropped line {n} of {path}: not a JSON object", file=sys.stderr)
    return out


def append(data_dir, record, now=None, keep=KEEP):
    """Add one run to <data_dir>/log.jsonl, keep the last `keep` runs; a declined proposal goes to declined.md.
    Returns the line written. Raises ValueError for a bad record, before anything is written."""
    reason = check(record)
    if reason:
        raise ValueError(reason)
    data_dir = Path(data_dir)
    data_dir.mkdir(parents=True, exist_ok=True)
    date = (now or datetime.datetime.now()).isoformat(timespec="minutes")
    line = json.dumps({"date": date, **{k: v for k, v in record.items() if k != "date"}}, ensure_ascii=False)
    log = data_dir / LOG
    lines = (_log_lines(log) + [line])[-keep:]
    _write_atomic(log, "".join(l + "\n" for l in lines))
    p = record.get("proposal")
    if p and p["outcome"] == "declined":
        declined = data_dir / DECLINED
        text = declined.read_text(encoding="utf-8") if declined.exists() else ""
        entry = "- " + " ".join(p["text"].split())
        if entry not in text.splitlines():
            _write_atomic(declined, text + ("" if not text or text.endswith("\n") else "\n") + entry + "\n")
    return line


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) != 1:
        print(__doc__.split("\n\n")[1], file=sys.stderr)
        return 2
    path = Path(argv[0])
    try:
        record = json.loads(path.read_text(encoding="utf-8"))
        append(path.parent, record)
    except (OSError, ValueError) as e:
        print(f"log_run: not logged, {path} is kept: {e}", file=sys.stderr)
        return 2
    path.unlink()
    print(f"Logged to {path.parent / LOG}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
