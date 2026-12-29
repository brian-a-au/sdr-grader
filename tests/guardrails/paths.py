"""A path that the system cannot reach is an error that a person can read.

Before Python 3.14, `Path.exists()`, `is_dir()` and `is_file()` raise for such a
path. From 3.14 on they say no, as for a file that is not there. So one careless
call is a traceback on some versions and a skipped file on the others.
"""

from __future__ import annotations

import contextlib
import os
import shutil
from collections.abc import Iterator
from pathlib import Path

from guardrails.cli import MODES, VALUES, _options, run, workspace

# Longer than any file system allows for one name.
LONG = "x" * 300


@contextlib.contextmanager
def _unreachable(root: Path) -> Iterator[dict[str, str]]:
    """Paths that nobody can reach, by the reason."""
    paths = {"a name that is too long": LONG, "a folder that is too long": f"{LONG}/x.json"}
    locked = root / "locked"
    locked.mkdir()
    shutil.copy(root / "one.json", locked / "x.json")
    locked.chmod(0)
    try:
        try:
            os.stat(locked / "x.json")
        except PermissionError:
            paths["a folder without permission"] = str(locked / "x.json")
        # Without the error this is root, who may open every folder.
        yield paths
    finally:
        locked.chmod(0o700)


def unreachable_paths() -> list[str]:
    """Each argument that takes a path stops the run with a message."""
    found = []
    with workspace() as root, _unreachable(root) as paths:
        one = str(root / "one.json")
        for reason, path in paths.items():
            runs = {"snapshot": [path], "snapshot --at": [path, "--at", "2026-04-25"]}
            runs["snapshot --trend"] = [path, "--trend"]
            for dest, flag, action in _options():
                if action.nargs != 0:
                    # `KEY=PATH` keeps its key.
                    key = "".join(VALUES.get(dest, [""])[0].partition("=")[:2])
                    runs[flag] = [one, flag, f"{key}{path}" if key.endswith("=") else path]
            for name, argv in runs.items():
                seen = run(argv, root / "work")
                if seen.crashed or seen.code in (0, 2):
                    found.append(f"{name} with {reason} ends with {seen.code}")
                elif not seen.out.strip():
                    found.append(f"{name} with {reason} says nothing")
    return found


def unreachable_links() -> list[str]:
    """A link to such a path is not left out in silence: the grade could change."""
    found = []
    for mode in ("folder", "trend"):
        with workspace() as root:
            (root / "history" / "dv_2026-04-27.json").symlink_to(LONG)
            seen = run([part.format(root=root) for part in MODES[mode]], root / "work")
            if seen.crashed or seen.code == 0:
                found.append(f"{mode} with a linked snapshot ends with {seen.code}")
    with workspace() as root:
        (root / "work" / ".sdr-grader.yaml").symlink_to(LONG)
        seen = run([str(root / "one.json")], root / "work")
        if seen.crashed or seen.code == 0:
            found.append(f"a linked .sdr-grader.yaml ends with {seen.code}")
    return found


def half_published() -> list[str]:
    """When one report has no place to go, the other one is not written either."""
    found = []
    for first, second in (("--output", "--json"), ("--json", "--output")):
        with workspace() as root:
            argv = [str(root / "one.json"), first, "report.x", second, LONG]
            seen = run(argv, root / "work")
            if seen.crashed or seen.code == 0:
                found.append(f"{second} with a long name ends with {seen.code}")
            if list((root / "work").iterdir()):
                found.append(f"{first} is written though {second} fails")
    return found
