#!/usr/bin/env python3
"""Run a GitHub CLI command with a bounded retry for transient service errors.

A release step that reads the GitHub API can fail because of a short outage,
e.g., HTTP 503. Before the draft release exists, such a failure leaves a state
from which no rerun can publish, so these calls are retried. Only a transient
answer is retried: HTTP 429 or 5xx, or a network error. Any other failure,
e.g., HTTP 404 for a missing tag, fails at once with the command's own exit
code and message.

The command gets at most MAX_ATTEMPTS tries. Each try has its own limit of
ATTEMPT_TIMEOUT_SECONDS (15 seconds), or the time that is left when that is
less. A try that runs past its limit is stopped and counts as a transient
failure, so a call that hangs once is tried again. The waits between tries are
2, 4, 8 and 16 seconds, and all tries and waits end within
TOTAL_TIMEOUT_SECONDS (60 seconds), so that every job that makes such calls
ends within its timeout.
"""

from __future__ import annotations

import re
import subprocess
import sys
import time
from collections.abc import Callable, Sequence

MAX_ATTEMPTS = 5
RETRY_BASE_DELAY_SECONDS = 2.0
MAX_RETRY_DELAY_SECONDS = 16.0
TOTAL_TIMEOUT_SECONDS = 60.0
ATTEMPT_TIMEOUT_SECONDS = 15.0
TIMEOUT_EXIT_CODE = 124
TRANSIENT_PATTERN = re.compile(
    r"HTTP (?:429|5\d\d)\b"
    r"|status(?: code)?:? (?:429|5\d\d)\b"
    r"|\b(?:502|503|504) (?:Bad Gateway|Service Unavailable|Gateway Timeout)\b"
    r"|i/o timeout|connection reset|connection refused|TLS handshake timeout"
    r"|timeout awaiting response headers|unexpected EOF",
    re.IGNORECASE,
)


def is_transient(stderr: str) -> bool:
    """Return True when a failed command's message names a transient condition."""
    return TRANSIENT_PATTERN.search(stderr) is not None


def run_with_retry(
    command: Sequence[str],
    *,
    runner: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
) -> subprocess.CompletedProcess[str]:
    """Run ``command``, retrying only transient failures, within the bounds above."""
    if not command:
        raise ValueError("no command given")
    deadline = clock() + TOTAL_TIMEOUT_SECONDS
    result: subprocess.CompletedProcess[str] | None = None
    for attempt in range(MAX_ATTEMPTS):
        remaining = deadline - clock()
        if remaining <= 0:
            break
        try:
            result = runner(
                list(command),
                capture_output=True,
                text=True,
                timeout=min(ATTEMPT_TIMEOUT_SECONDS, remaining),
                check=False,
            )
        except subprocess.TimeoutExpired:
            result = subprocess.CompletedProcess(
                list(command), TIMEOUT_EXIT_CODE, "", "retry-gh: command timed out\n"
            )
        else:
            if result.returncode == 0 or not is_transient(result.stderr):
                return result
        if attempt + 1 == MAX_ATTEMPTS:
            break
        delay = min(
            RETRY_BASE_DELAY_SECONDS * 2**attempt,
            MAX_RETRY_DELAY_SECONDS,
            max(0.0, deadline - clock()),
        )
        if delay <= 0:
            break
        print(
            f"retry-gh: transient failure or timeout on attempt {attempt + 1}; waiting {delay:g} s",
            file=sys.stderr,
        )
        sleep(delay)
    assert result is not None
    return result


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if args[:1] == ["--"]:
        args = args[1:]
    if not args or args[0] != "gh":
        print("usage: retry_gh.py [--] gh <arguments>", file=sys.stderr)
        return 2
    result = run_with_retry(args)
    sys.stdout.write(result.stdout)
    sys.stderr.write(result.stderr)
    return result.returncode


if __name__ == "__main__":
    raise SystemExit(main())
