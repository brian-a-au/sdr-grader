"""Turn termination signals into an interruption, and never lose a child to one."""

from __future__ import annotations

import contextlib
import signal
import threading
import time
from collections.abc import Callable, Iterator
from types import FrameType

_Handler = Callable[[int, FrameType | None], object]

# After an interruption, the child is killed and its folder is removed. That
# takes far less than this. People press Ctrl-C twice, and a terminal or a CI
# job can send more than one signal, so repeats in this time are ignored.
CLEANUP_SECONDS = 5.0


@contextlib.contextmanager
def interrupt_on_termination() -> Iterator[None]:
    """Route SIGINT/SIGTERM/SIGHUP to KeyboardInterrupt so child and file cleanup always runs.

    A repeated signal does not interrupt the cleanup. It counts again after
    ``CLEANUP_SECONDS``, so a run can still be stopped if Python lost the first
    interruption, e.g., in a destructor.
    """
    if threading.current_thread() is not threading.main_thread():
        yield
        return
    interrupted_at: float | None = None

    def interrupt(signum: int, frame: FrameType | None) -> None:
        nonlocal interrupted_at
        now = time.monotonic()
        if interrupted_at is not None and now - interrupted_at < CLEANUP_SECONDS:
            return
        interrupted_at = now
        raise KeyboardInterrupt

    previous = {}
    try:
        for name in ("SIGINT", "SIGTERM", "SIGHUP"):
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


class HeldInterrupts:
    """Interruptions that wait until :meth:`release`."""

    def __init__(self) -> None:
        self._handlers: dict[int, _Handler] = {}
        self._pending: list[tuple[_Handler, int, FrameType | None]] = []

    def _record(self, signum: int, frame: FrameType | None) -> None:
        self._pending.append((self._handlers[signum], signum, frame))

    def _hold(self) -> None:
        for name in ("SIGINT", "SIGTERM", "SIGHUP"):
            number = getattr(signal, name, None)
            if number is None:
                continue
            handler = signal.getsignal(number)
            if callable(handler):
                self._handlers[number] = handler
                signal.signal(number, self._record)

    def release(self) -> None:
        """Restore the handlers, then run the first one that had to wait."""
        for number, handler in list(self._handlers.items()):
            signal.signal(number, handler)
        self._handlers.clear()
        if self._pending:
            handler, signum, frame = self._pending[0]
            self._pending.clear()
            handler(signum, frame)


@contextlib.contextmanager
def hold_interrupts() -> Iterator[HeldInterrupts]:
    """Delay interruptions while a child process starts.

    A start call returns only after the child has started. An interruption in
    that time leaves a running child that no caller knows. Call ``release`` where
    the cleanup code for the child is in place; the end of the block also does it.
    """
    held = HeldInterrupts()
    if threading.current_thread() is not threading.main_thread():
        yield held
        return
    try:
        held._hold()
        yield held
    finally:
        held.release()
