"""Log one improve run: append it to the data folder's log.jsonl and keep only the last 200 runs.

Usage: python3 log_run.py <data folder>/run-<8 letters or digits>.json

The staging file holds one JSON object (see SKILL.md, Learning):
  {"prompt": str, "shapes": [int], "skills": [str], "replies": [str], "ran": str or null,
   "proposal": {"kind": "default" | "inventory", "text": str, "outcome": "saved" | "declined"}}   (proposal optional)

The data folder is the staging file's folder. Under a lock on <data folder>/.log.lock the script adds the date and a
run id (the staging name and a hash of its content), writes the whole log again through a synced temp file and an
atomic rename, adds a declined proposal to declined.md, then deletes the staging file. A retry after an interruption
finds the run id already logged and only finishes what is missing, so it never duplicates a row. Rows are separated
by "\n" only, and line separators inside strings are escaped. A symlinked data folder, log, declined file or staging
file is refused; an undecodable or malformed log line is dropped and reported. A bad record is refused with the
reason (exit 2) and nothing is written. Python 3.8+, standard library only.
"""

import contextlib
import datetime
import hashlib
import json
import os
import re
import sys
import tempfile
import time
from pathlib import Path

LOG = "log.jsonl"
DECLINED = "declined.md"
LOCK = ".log.lock"
KEEP = 200
STAGING = re.compile(r"^run-[A-Za-z0-9]{8}\.json$")
NOFOLLOW = getattr(os, "O_NOFOLLOW", 0)
# Characters str.splitlines and some editors treat as line ends; json.dumps leaves them raw inside strings.
SEPARATORS = {" ": "\\u2028", " ": "\\u2029", "\u0085": "\\u0085"}


class Refused(Exception):
    """The data folder or one of its files is not safe to write."""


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


def _no_link(path, what):
    if os.path.islink(path):
        raise Refused(f"{what} {path} is a symlink")


def _read_bytes(path):
    """The file's bytes without following a symlink; b"" when it does not exist."""
    try:
        fd = os.open(str(path), os.O_RDONLY | NOFOLLOW)
    except FileNotFoundError:
        return b""
    except OSError as e:
        raise Refused(f"cannot read {path} without following a link: {e}")
    with os.fdopen(fd, "rb") as f:
        return f.read()


def _write_atomic(path, text):
    _no_link(path, "file")
    fd, tmp = tempfile.mkstemp(prefix=path.name + ".", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, str(path))
    except BaseException:
        if os.path.exists(tmp):
            os.remove(tmp)
        raise
    with contextlib.suppress(OSError, AttributeError):  # the rename itself, on systems that can sync a folder
        dfd = os.open(str(path.parent), os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
        try:
            os.fsync(dfd)
        finally:
            os.close(dfd)


@contextlib.contextmanager
def _locked(data_dir):
    """One writer at a time in this data folder: flock where it exists, msvcrt on Windows, else a lock file made
    with O_EXCL (a lock older than a minute is taken to be left by a killed run)."""
    lock = data_dir / LOCK
    _no_link(lock, "lock file")
    try:
        import fcntl
    except ImportError:
        fcntl = None
    if fcntl:
        fd = os.open(str(lock), os.O_RDWR | os.O_CREAT | NOFOLLOW, 0o644)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            yield
        finally:
            os.close(fd)  # closing releases the lock
        return
    try:
        import msvcrt
    except ImportError:
        msvcrt = None
    if msvcrt:
        fd = os.open(str(lock), os.O_RDWR | os.O_CREAT, 0o644)
        try:
            while True:
                try:
                    msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
                    break
                except OSError:
                    time.sleep(0.05)
            yield
        finally:
            with contextlib.suppress(OSError):
                os.lseek(fd, 0, 0)
                msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
            os.close(fd)
        return
    while True:
        try:
            os.close(os.open(str(lock), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644))
            break
        except FileExistsError:
            with contextlib.suppress(OSError):
                if time.time() - os.path.getmtime(lock) > 60:
                    os.remove(lock)
            time.sleep(0.05)
    try:
        yield
    finally:
        with contextlib.suppress(OSError):
            os.remove(lock)


def _rows(path):
    """The log's rows, split on "\n" only; a line that does not decode or is not a JSON object is dropped and
    reported, so one bad line never blocks an append."""
    out = []
    for n, raw in enumerate(_read_bytes(path).split(b"\n"), 1):
        if not raw.strip():
            continue
        try:
            line = raw.decode("utf-8")
            ok = isinstance(json.loads(line), dict)
        except ValueError:  # UnicodeDecodeError and JSONDecodeError both
            ok = False
        if ok:
            out.append(line)
        else:
            print(f"log_run: dropped line {n} of {path}: not a JSON object in UTF-8", file=sys.stderr)
    return out


def _row(record, date, run_id):
    fields = {"date": date, **({"id": run_id} if run_id else {}),
              **{k: v for k, v in record.items() if k not in ("date", "id")}}
    line = json.dumps(fields, ensure_ascii=False)
    for raw, escaped in SEPARATORS.items():
        line = line.replace(raw, escaped)
    return line


def _logged(rows, run_id):
    for line in rows:
        if json.loads(line).get("id") == run_id:
            return True
    return False


def _add_declined(data_dir, text):
    path = data_dir / DECLINED
    old = _read_bytes(path).decode("utf-8", errors="replace")
    entry = "- " + " ".join(text.split())
    if entry in old.split("\n"):
        return
    _write_atomic(path, old + ("" if not old or old.endswith("\n") else "\n") + entry + "\n")


def append(data_dir, record, now=None, keep=KEEP, run_id=None):
    """Add one run to <data_dir>/log.jsonl, keep the last `keep` runs; a declined proposal goes to declined.md.
    With a run_id already in the log, only the decline is finished. Returns the line written (or found).
    Raises ValueError for a bad record and Refused for a symlink, before anything is written."""
    reason = check(record)
    if reason:
        raise ValueError(reason)
    data_dir = Path(data_dir)
    _no_link(data_dir, "data folder")
    data_dir.mkdir(parents=True, exist_ok=True)
    log = data_dir / LOG
    _no_link(log, "log")
    _no_link(data_dir / DECLINED, "declined file")
    date = (now or datetime.datetime.now()).isoformat(timespec="minutes")
    line = _row(record, date, run_id)
    with _locked(data_dir):
        rows = _rows(log)
        if not (run_id and _logged(rows, run_id)):
            _write_atomic(log, "".join(r + "\n" for r in (rows + [line])[-keep:]))
        p = record.get("proposal")
        if p and p["outcome"] == "declined":
            _add_declined(data_dir, p["text"])
    return line


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) != 1:
        print(__doc__.split("\n\n")[1], file=sys.stderr)
        return 2
    path = Path(argv[0])
    try:
        if not STAGING.match(path.name):
            raise ValueError(f"the staging file must be named run-<8 letters or digits>.json, not {path.name}")
        _no_link(path.parent, "data folder")
        _no_link(path, "staging file")
        raw = _read_bytes(path)
        if not raw:
            raise ValueError("the staging file is missing or empty")
        record = json.loads(raw.decode("utf-8"))
        run_id = f"{path.stem[4:]}-{hashlib.sha256(raw).hexdigest()[:12]}"
        append(path.parent, record, run_id=run_id)
    except (OSError, ValueError, Refused) as e:
        print(f"log_run: not logged, {path} is kept: {e}", file=sys.stderr)
        return 2
    path.unlink()
    print(f"Logged to {path.parent / LOG}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
