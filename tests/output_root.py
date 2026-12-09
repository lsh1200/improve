"""Where a runner writes its reports, cards, transcripts and kept projects.

Every confined run (opencode_session's session and collection profiles) has the user's home closed to
writing, so a folder whose real path lies in the real home is one no run can write or plant a link in. The output
root must be such a folder: the default, evals/results in the checkout, is. Anything else (a --out under the temp
folder, beside the sandboxes) is refused before any session starts. Once verified, the root is held open and every
host write goes through that descriptor: each folder on the way is opened from its parent without following a link,
and files are created without following one.
"""

import errno
import os
import secrets
import stat
from pathlib import Path, PurePosixPath

import opencode_session

DIR_FLAGS = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_NOFOLLOW", 0)


class OutputRootRefused(ValueError):
    pass


class OutputRoot:
    def __init__(self, path):
        path = Path(path)
        if not opencode_session.under_home(path):
            raise OutputRootRefused(
                f"refusing output folder {path}: run output must go inside your home folder (such as the default "
                f"evals/results), the one place no confined run can write")
        path.mkdir(parents=True, exist_ok=True)
        self.path = opencode_session.real_path(path)
        self.fd = os.open(self.path, DIR_FLAGS)

    def close(self):
        if self.fd is not None:
            os.close(self.fd)
            self.fd = None

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def __truediv__(self, rel):
        """The path of `rel` under the root, for display and for reading back."""
        return self.path / rel

    @staticmethod
    def parts(rel):
        parts = PurePosixPath(str(rel).replace("\\", "/")).parts
        if not parts or parts[0] == "/" or ".." in parts or "." in parts:
            raise ValueError(f"not a relative path inside the output root: {rel}")
        return parts

    def open_dir(self, parts, create=True):
        """A descriptor of the folder `parts` under the root, each step opened without following a link; the
        caller closes it."""
        fd = os.dup(self.fd)
        try:
            for name in parts:
                if create:
                    try:
                        os.mkdir(name, 0o755, dir_fd=fd)
                    except FileExistsError:
                        pass
                child = os.open(name, DIR_FLAGS, dir_fd=fd)
                os.close(fd)
                fd = child
        except BaseException:
            os.close(fd)
            raise
        return fd

    def mkdir(self, rel):
        os.close(self.open_dir(self.parts(rel)))
        return self / rel

    def write(self, rel, data):
        """Create or replace the file `rel` (str is written as UTF-8): written to a temp file in the same folder, then swapped in."""
        parts = self.parts(rel)
        folder = self.open_dir(parts[:-1])
        tmp = ".write-" + secrets.token_hex(8)
        try:
            try:  # a link in the file's place is refused, never replaced or followed
                if stat.S_ISLNK(os.stat(parts[-1], dir_fd=folder, follow_symlinks=False).st_mode):
                    raise OSError(errno.ELOOP, "refusing to write over a link", parts[-1])
            except FileNotFoundError:
                pass
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o644, dir_fd=folder)
            try:
                with os.fdopen(fd, "wb") as f:
                    f.write(data.encode("utf-8") if isinstance(data, str) else data)
                # written whole beside the old file, then swapped in: an interruption leaves the old file readable
                os.replace(tmp, parts[-1], src_dir_fd=folder, dst_dir_fd=folder)
            except BaseException:
                try:
                    os.unlink(tmp, dir_fd=folder)
                except FileNotFoundError:
                    pass
                raise
        finally:
            os.close(folder)
        return self / rel

    def fresh_dir(self, parent_rel):
        """(descriptor of parent, name) of a new empty folder made inside `parent_rel`, for building something that
        is renamed into place when complete."""
        parent = self.open_dir(self.parts(parent_rel)) if parent_rel else os.dup(self.fd)
        name = ".new-" + secrets.token_hex(8)
        os.mkdir(name, 0o755, dir_fd=parent)
        return parent, name


def verified(path):
    """An OutputRoot for `path`, or exit-worthy refusal text: (root, None) or (None, message)."""
    try:
        return OutputRoot(path), None
    except OutputRootRefused as e:
        return None, str(e)
