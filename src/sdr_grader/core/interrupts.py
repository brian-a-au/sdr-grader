"""Turn termination signals into an interruption, so cleanup code runs."""

from __future__ import annotations

import contextlib
import signal
import threading


def interrupt(signum, frame):
    raise KeyboardInterrupt


@contextlib.contextmanager
def interrupt_on_termination():
    """Route SIGTERM/SIGHUP to KeyboardInterrupt so child and file cleanup always runs."""
    if threading.current_thread() is not threading.main_thread():
        yield
        return
    previous = {}
    try:
        for name in ("SIGTERM", "SIGHUP"):
            number = getattr(signal, name, None)
            if number is None:
                continue
            handler = signal.getsignal(number)
            if handler is signal.SIG_IGN:
                # Respect an inherited ignore, such as SIGHUP under nohup.
                continue
            previous[number] = signal.SIG_DFL if handler is None else handler
            signal.signal(number, interrupt)
        yield
    finally:
        for number, handler in previous.items():
            signal.signal(number, handler)
