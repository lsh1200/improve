"""Pick a session driver by name, and retry a call that hit a rate limit.

Every driver module (opencode_session, claude_session, codex_session) has the same interface:
Options, new_sandbox, start, reply, remove_sandbox, and Step with text, tool_calls, wall_s, usage, cost_usd.
OpenCode on a free model is the default for every live test (maintainer's decision, 2026-12-09: no test sessions on Claude
credits); the others stay selectable.
"""

import importlib
import threading
import time

SKILL_FILES = ["SKILL.md", "references", "scripts"]  # what an install copies into skills/improve

DRIVERS = {"opencode": "opencode_session", "claude": "claude_session", "codex": "codex_session"}
DEFAULT = "opencode"


def output_lines(text):
    """A CLI's JSON-lines output, one line per event. Only "\n" ends a line: str.splitlines() also breaks at U+2028,
    U+0085 and other separators that JSON may carry unescaped inside a string, which cuts an event in two."""
    return text.split("\n")


def load(agent=DEFAULT):
    return importlib.import_module(DRIVERS[agent])


class Gate:
    """Shared by a runner's threads: after a rate limit no thread starts a new call until the pause is over."""

    def __init__(self, clock=time.monotonic):
        self.clock, self.resume_at = clock, 0.0
        self._lock = threading.Lock()

    def pause(self, seconds):
        with self._lock:
            self.resume_at = max(self.resume_at, self.clock() + seconds)

    def wait(self, sleep):
        delay = self.resume_at - self.clock()
        if delay > 0:
            sleep(delay)


def with_backoff(driver, call, *args, tries=5, first_wait_s=30, sleep=time.sleep, gate=None, **kwargs):
    """call(*args) again after 30, 60, 120, 240 s while the driver says it was rate limited; other errors pass.
    With a shared `gate`, the pause holds every caller, not just this one."""
    limited = getattr(driver, "RateLimited", None)
    wait = first_wait_s
    for attempt in range(1, tries + 1):
        if gate:
            gate.wait(sleep)
        try:
            return call(*args, **kwargs)
        except Exception as e:
            if limited is None or not isinstance(e, limited) or attempt == tries:
                raise
            if gate:
                gate.pause(wait)
            else:
                sleep(wait)
            wait *= 2
