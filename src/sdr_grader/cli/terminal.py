"""Messages on stderr, in which no text can control the terminal."""

from __future__ import annotations

import sys
import unicodedata


def visible_text(text: str) -> str:
    """Write each character that a terminal acts on as its escape, e.g. ``\\x1b``.

    Python also calls every space but the plain one unprintable. Those stay,
    because names have them and they do nothing.
    """
    return "".join(
        c if c.isprintable() or unicodedata.category(c) == "Zs" else repr(c)[1:-1] for c in text
    )


def say(message: str) -> None:
    """Print one message, which is always one line.

    The whole message is escaped, and not each value in it, so a message
    cannot leave one out.
    """
    print(visible_text(message), file=sys.stderr)
