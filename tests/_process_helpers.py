"""Helpers for tests that stop a child process at a deadline."""

from __future__ import annotations

import os
import subprocess
import time
from pathlib import Path

import pytest

_REAL_POPEN = subprocess.Popen


def popen_after(ready_file: str | Path, seconds: float = 30):
    """Return a Popen that comes back only when the child has written ``ready_file``.

    A short deadline that starts after it then measures the deadline, and not
    how fast this machine starts Python.
    """

    def popen(*args, **kwargs):
        process = _REAL_POPEN(*args, **kwargs)
        limit = time.monotonic() + seconds
        path = Path(ready_file)
        while not (path.exists() and path.read_text()):
            if time.monotonic() > limit:
                process.kill()
                raise AssertionError(f"the child did not write {path.name} in {seconds} s")
            time.sleep(0.01)
        return process

    return popen


def assert_process_gone(pid: int) -> None:
    deadline = time.monotonic() + 2
    while time.monotonic() < deadline:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return
        status = subprocess.run(
            ["ps", "-o", "stat=", "-p", str(pid)],
            capture_output=True,
            text=True,
            check=False,
            timeout=1,
        ).stdout.strip()
        if status.startswith("Z"):
            return
        time.sleep(0.05)
    pytest.fail("descendant survived cleanup")
