"""Log one improve run: append it to the data folder's log.jsonl and keep only the last 200 runs.

Usage: python3 log_run.py <data folder>/run-<8 letters or digits>.json

The staging file holds one JSON object (see references/context.md, Close once):
  {"prompt": str, "shapes": [int], "skills": [str], "replies": [str], "ran": str or null,
   "proposal": {"kind": "default" | "inventory", "text": str, "outcome": "saved" | "declined"}}   (proposal optional)

The data folder is $IMPROVE_DATA_DIR, else ~/.claude/improve-data, resolved once to its physical path, so a synced or
relocated ~/.claude or data folder that is a symlink works. The staging file must sit directly in that resolved
folder, and below it nothing is followed: every file is opened relative to the folder's descriptor with O_NOFOLLOW,
so a symlinked staging file, log, declined file or lock is refused. Under a lock on <data folder>/.log.lock the
script adds the date and a run id (the staging name and a hash of its content), writes the whole log again through a
synced temp file and an atomic rename, adds a declined proposal to declined.md, then deletes the staging file.

The staging file's removal is the commit point. Retrying a run whose staging file is gone succeeds and does nothing
when its run id is in the log or in .committed-ids; a staging name never logged fails with "no staging file". A
retry after an interruption finds the run id the same way and only finishes what is missing. The guarantee is
bounded: .committed-ids holds the ids of the last 1000 runs trimmed out of the log, so a run is never logged twice
as long as it is retried before 1200 newer runs are logged (200 in the log plus 1000 remembered). Rows are separated by "\n" only,
and line separators inside strings are escaped. An undecodable or malformed log line is dropped and reported. A bad
record is refused with the reason (exit 2) and nothing is written. Python 3.8+, standard library only.
"""

import contextlib
import datetime
import hashlib
import json
import os
import re
import sys
import time
from pathlib import Path

LOG = "log.jsonl"
DECLINED = "declined.md"
LOCK = ".log.lock"
COMMITTED = ".committed-ids"
KEEP = 200
COMMITTED_KEEP = 1000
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


class Folder:
    """The data folder, opened once without following a link; every file is opened relative to its descriptor with
    O_NOFOLLOW, so a folder swapped for a link after the check cannot send a write elsewhere. Where the system cannot
    open relative to a descriptor, plain paths are used after the same symlink checks."""

    def __init__(self, path):
        self.path = Path(path)
        _no_link(self.path, "data folder")
        self.fd = None
        if os.open in os.supports_dir_fd and hasattr(os, "O_DIRECTORY"):
            try:
                self.fd = os.open(str(self.path), os.O_RDONLY | os.O_DIRECTORY | NOFOLLOW)
            except OSError as e:
                raise Refused(f"cannot open the data folder {self.path} without following a link: {e}")

    def close(self):
        if self.fd is not None:
            os.close(self.fd)
            self.fd = None

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def _at(self, name):
        if self.fd is None:
            _no_link(self.path / name, "file")
            return str(self.path / name), {}
        return name, {"dir_fd": self.fd}

    def open(self, name, flags, mode=0o644):
        where, kw = self._at(name)
        return os.open(where, flags | NOFOLLOW, mode, **kw)

    def read_bytes(self, name):
        """The file's bytes; b"" when it does not exist. A link is refused."""
        try:
            fd = self.open(name, os.O_RDONLY)
        except FileNotFoundError:
            return b""
        except OSError as e:
            raise Refused(f"cannot read {self.path / name} without following a link: {e}")
        with os.fdopen(fd, "rb") as f:
            return f.read()

    def exists(self, name):
        where, kw = self._at(name)
        try:
            os.stat(where, follow_symlinks=False, **kw)
            return True
        except FileNotFoundError:
            return False

    def unlink(self, name):
        where, kw = self._at(name)
        os.unlink(where, **kw)

    def write_atomic(self, name, text):
        """Write through a synced temp file in the folder and an atomic rename, then sync the folder."""
        for _ in range(100):
            tmp = f"{name}.{os.urandom(4).hex()}.tmp"
            try:
                fd = self.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL)
                break
            except FileExistsError:
                continue
        else:
            raise Refused(f"cannot make a temp file in {self.path}")
        try:
            with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
                f.write(text)
                f.flush()
                os.fsync(f.fileno())
            if self.fd is None:
                _no_link(self.path / name, "file")
                os.replace(str(self.path / tmp), str(self.path / name))
            else:
                os.replace(tmp, name, src_dir_fd=self.fd, dst_dir_fd=self.fd)
        except BaseException:
            with contextlib.suppress(OSError):
                self.unlink(tmp)
            raise
        with contextlib.suppress(OSError, AttributeError):  # the rename itself, on systems that can sync a folder
            if self.fd is not None:
                os.fsync(self.fd)
            else:
                dfd = os.open(str(self.path), os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
                try:
                    os.fsync(dfd)
                finally:
                    os.close(dfd)


def _open_lock(folder):
    """The lock file, created if missing. Under many writers at once, macOS can fail an O_CREAT open relative to a
    folder descriptor with ENOENT while another process creates the same file; that is retried."""
    for attempt in range(50):
        try:
            return folder.open(LOCK, os.O_RDWR | os.O_CREAT)
        except FileNotFoundError:
            if attempt == 49:
                raise
            time.sleep(0.01)


@contextlib.contextmanager
def _locked(folder):
    """One writer at a time in this data folder: flock where it exists, msvcrt on Windows, else a lock file made
    with O_EXCL (a lock older than a minute is taken to be left by a killed run)."""
    try:
        import fcntl
    except ImportError:
        fcntl = None
    if fcntl:
        fd = _open_lock(folder)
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
        fd = folder.open(LOCK, os.O_RDWR | os.O_CREAT)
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
    lock = folder.path / LOCK
    while True:
        try:
            os.close(folder.open(LOCK, os.O_WRONLY | os.O_CREAT | os.O_EXCL))
            break
        except FileExistsError:
            with contextlib.suppress(OSError):
                if time.time() - os.path.getmtime(lock) > 60:
                    folder.unlink(LOCK)
            time.sleep(0.05)
    try:
        yield
    finally:
        with contextlib.suppress(OSError):
            folder.unlink(LOCK)


def _rows(folder):
    """The log's rows, split on "\n" only; a line that does not decode or is not a JSON object is dropped and
    reported, so one bad line never blocks an append."""
    out, path = [], folder.path / LOG
    for n, raw in enumerate(folder.read_bytes(LOG).split(b"\n"), 1):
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


def _ids(rows):
    return [json.loads(line).get("id") for line in rows]


def _committed(folder):
    return folder.read_bytes(COMMITTED).decode("utf-8", errors="replace").split()


def _add_declined(folder, text):
    old = folder.read_bytes(DECLINED).decode("utf-8", errors="replace")
    entry = "- " + " ".join(text.split())
    if entry in old.split("\n"):
        return
    folder.write_atomic(DECLINED, old + ("" if not old or old.endswith("\n") else "\n") + entry + "\n")


def append(data_dir, record, now=None, keep=KEEP, run_id=None):
    """Add one run to <data_dir>/log.jsonl, keep the last `keep` runs; a declined proposal goes to declined.md.
    With a run_id already in the log or among the ids of trimmed runs, only the decline is finished. Returns the
    line written (or found). Raises ValueError for a bad record and Refused for a symlink, before anything is
    written."""
    reason = check(record)
    if reason:
        raise ValueError(reason)
    data_dir = Path(data_dir)
    _no_link(data_dir, "data folder")
    data_dir.mkdir(parents=True, exist_ok=True)
    with Folder(data_dir) as folder:
        return _append(folder, record, now, keep, run_id)


def _append(folder, record, now, keep, run_id):
    date = (now or datetime.datetime.now()).isoformat(timespec="minutes")
    line = _row(record, date, run_id)
    with _locked(folder):
        rows = _rows(folder)
        if not (run_id and (run_id in _ids(rows) or run_id in _committed(folder))):
            rows = rows + [line]
            trimmed = [i for i in _ids(rows[:-keep] if len(rows) > keep else []) if i]
            if trimmed:  # before the log loses them, so a retry of a trimmed run still finds its id
                ids = (_committed(folder) + trimmed)[-COMMITTED_KEEP:]
                folder.write_atomic(COMMITTED, "".join(i + "\n" for i in ids))
            folder.write_atomic(LOG, "".join(r + "\n" for r in rows[-keep:]))
        p = record.get("proposal")
        if p and p["outcome"] == "declined":
            _add_declined(folder, p["text"])
    return line


def data_folder():
    """The data folder SKILL.md names, resolved to its physical path: IMPROVE_DATA_DIR (absolute), else
    ~/.claude/improve-data. Links on the way to it are the user's own setup and are followed once, here."""
    env = os.environ.get("IMPROVE_DATA_DIR")
    if env:
        path = Path(env).expanduser()
        if not path.is_absolute():
            raise Refused(f"IMPROVE_DATA_DIR must be an absolute path, not {env}")
    else:
        path = Path.home() / ".claude" / "improve-data"
    return Path(os.path.realpath(path))


def _known(folder, stem):
    """Whether a run from staging name `run-<stem>.json` is in the log or among the trimmed ids."""
    with _locked(folder):
        ids = [i for i in _ids(_rows(folder)) if i] + _committed(folder)
    return any(i.startswith(stem + "-") for i in ids)


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) != 1:
        print(__doc__.split("\n\n")[1], file=sys.stderr)
        return 2
    path = Path(argv[0])
    try:
        if not STAGING.match(path.name):
            raise ValueError(f"the staging file must be named run-<8 letters or digits>.json, not {path.name}")
        data = data_folder()
        if Path(os.path.realpath(path.parent)) != data:
            raise Refused(f"the staging file must sit directly in the data folder {data}")
        if not os.path.lexists(path):
            if data.is_dir():
                with Folder(data) as folder:
                    if _known(folder, path.stem[4:]):
                        print(f"log_run: {path.name} is already logged; nothing to do")
                        return 0
            raise ValueError("no staging file: write it first, then run this command")
        _no_link(path, "staging file")
        with Folder(data) as folder:
            raw = folder.read_bytes(path.name)
            if not raw:
                raise ValueError("the staging file is empty")
            record = json.loads(raw.decode("utf-8"))
            reason = check(record)
            if reason:
                raise ValueError(reason)
            run_id = f"{path.stem[4:]}-{hashlib.sha256(raw).hexdigest()[:12]}"
            _append(folder, record, None, KEEP, run_id)
            folder.unlink(path.name)  # the commit point
    except (OSError, ValueError, Refused) as e:
        print(f"log_run: not logged, {path} is kept: {e}", file=sys.stderr)
        return 2
    print(f"Logged to {data / LOG}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
