"""Look at a path without guessing when the system cannot reach it.

A path can be too long, or inside a folder that the user may not open. Before
Python 3.14, `Path.exists()`, `is_dir()` and `is_file()` raise for it, and from
3.14 on they say no. Code that may treat such a path as missing uses `os.path`,
which says no on every version. Code that must not leave it out uses this module.
"""

from __future__ import annotations

import errno
import os
import stat

# There is nothing at such a path. Every other error leaves the question open.
_NOTHING_THERE = frozenset({errno.ENOENT, errno.ENOTDIR, errno.ELOOP})


def entry_mode(path: str | os.PathLike[str]) -> int | None:
    """Return the mode of the file or folder, or None when nothing is there.

    Raises OSError when the system cannot tell.
    """
    try:
        return os.stat(path).st_mode
    except OSError as exc:
        if exc.errno in _NOTHING_THERE:
            return None
        raise


def is_regular_file(path: str | os.PathLike[str]) -> bool:
    """Tell whether the path leads to a file. Raises OSError when that is unknown."""
    mode = entry_mode(path)
    return mode is not None and stat.S_ISREG(mode)
