"""Mode 3: shell out to cja_auto_sdr / aa_auto_sdr.

The grader does not call Adobe APIs directly. To run against a live data
view or report suite, it asks the upstream snapshot tool for JSON and
parses the emitted snapshot as if it were a Mode 1 file.

The grader never reads an Adobe credential. The upstream tool looks up the
credential itself, so the child inherits the grader's environment and working
folder unchanged. ``--profile`` only passes a profile name to the child.

The child's stderr stays hidden, except its notice and error lines. A notice
says that the generator's credential lookup found something the person must
see. An error line says why the lookup stopped. See :func:`_pass_child_notices`.
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unicodedata
from pathlib import Path
from typing import Any, BinaryIO

from sdr_grader.core.exceptions import InvalidSnapshotError
from sdr_grader.core.interrupts import hold_interrupts
from sdr_grader.core.paths import is_regular_file
from sdr_grader.input.json_io import DuplicateJSONKeyError, unique_object

# Upstream tools make live Adobe API calls; a stalled connection should
# fail loudly, not hang a CI job forever.
SHELL_OUT_TIMEOUT_SECONDS = 600
MAX_STDOUT_BYTES = 32 * 1024 * 1024
MAX_STDERR_BYTES = 256 * 1024
_READ_CHUNK_BYTES = 64 * 1024
_READER_JOIN_SECONDS = 1.0
_POST_EXIT_PIPE_GRACE_SECONDS = 5.0

# The profile name rule of the Adobe credentials standard v1 (L1.4). A valid
# name starts with a letter or a digit, so the child cannot read it as an
# option, and it holds no path separator.
MAX_PROFILE_NAME_LENGTH = 64
_PROFILE_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")


# The notice and error lines of the generator child, the only part of its
# stderr that sdr-grader shows. The credentials standard (adobe-credentials-v1,
# "Lines on stderr") gives two forms: "Notice [code]: text" and, when the
# credential lookup stops, "Error [code]: text". cja_auto_sdr 3.15.0 and
# aa_auto_sdr 1.27.0 print both. aa_auto_sdr 1.26 printed "notice: text", which
# still passes. The child's stderr is untrusted text, so each line loses its
# control characters and terminal escape sequences, and the length and number
# of lines are limited. A real line is a few sentences with at most one file
# path, and a generator has fewer than ten codes, so no real line reaches these
# limits.
MAX_CHILD_NOTICE_CHARS = 2000
MAX_CHILD_NOTICE_LINES = 20
_CHILD_NOTICE_START = re.compile(r"(?:(?:Notice|Error) \[[a-z0-9_]+\]|notice): ")
_CHILD_NOTICE_LINE = re.compile(r"(?:(?:Notice|Error) \[[a-z0-9_]+\]|notice): \S.*")
_TERMINAL_ESCAPE = re.compile(
    r"\x1b(?:\[[0-?]*[ -/]*[@-~]?|\][^\x07\x1b]*(?:\x07|\x1b\\)?|[PX^_][^\x1b]*(?:\x1b\\)?|.?)",
    re.DOTALL,
)
_HIDDEN_CHARACTER_CATEGORIES = {"Cc", "Cf", "Zl", "Zp", "Cs", "Co", "Cn"}


def is_valid_profile_name(name: object) -> bool:
    """Return True when ``name`` meets the profile name rule (L1.4)."""
    return (
        isinstance(name, str)
        and len(name) <= MAX_PROFILE_NAME_LENGTH
        and _PROFILE_NAME.fullmatch(name) is not None
    )


def require_profile_name(name: str) -> None:
    """Raise ``InvalidSnapshotError`` when ``name`` breaks the profile name rule.

    The message does not repeat the name, because the name can hold control
    characters.
    """
    if not is_valid_profile_name(name):
        raise InvalidSnapshotError(
            "invalid profile name [invalid_profile_name]: a --profile name holds "
            "letters, digits, dots, underscores and hyphens only, starts with a "
            f"letter or a digit, and is {MAX_PROFILE_NAME_LENGTH} characters or fewer"
        )


def _profile_args(profile: str | None) -> list[str]:
    if profile is None:
        return []
    require_profile_name(profile)
    return ["--profile", profile]


def _profile_test_hint(tool: str, profile: str | None) -> str:
    # The child's own error output is hidden, so name the command that shows
    # whether the credential works.
    name = profile if profile is not None else "NAME"
    return (
        f"The error output of {tool} is hidden, except its notice and error lines. To test "
        f"the credential of a profile, run: {tool} --profile-test {name}"
    )


def _clean_child_line(line: str) -> str:
    """Remove terminal escape sequences and characters that a terminal acts on."""
    line = _TERMINAL_ESCAPE.sub("", line)
    return "".join(
        character
        for character in line
        if unicodedata.category(character) not in _HIDDEN_CHARACTER_CATEGORIES
    )


def _child_notice_lines(stderr: bytes) -> list[str]:
    """Return the distinct, cleaned notice and error lines of the child's stderr, in order."""
    found: list[str] = []
    seen: set[str] = set()
    # contract: allow SG06 the messages of a program, not a file
    for raw_line in stderr.decode("utf-8", errors="replace").split("\n"):
        raw_line = raw_line.removesuffix("\r")
        if _CHILD_NOTICE_START.match(raw_line) is None:
            continue
        line = _clean_child_line(raw_line).rstrip()
        if _CHILD_NOTICE_LINE.fullmatch(line) is None:
            continue
        if len(line) > MAX_CHILD_NOTICE_CHARS:
            line = line[:MAX_CHILD_NOTICE_CHARS] + "..."
        if line not in seen:
            seen.add(line)
            found.append(line)
    return found


def _pass_child_notices(tool: str, stderr: bytes) -> None:
    """Print the child's notice and error lines on stderr. Every other line stays hidden."""
    lines = _child_notice_lines(stderr)
    for line in lines[:MAX_CHILD_NOTICE_LINES]:
        print(line, file=sys.stderr)  # noqa: T201 cleaned above
    if len(lines) > MAX_CHILD_NOTICE_LINES:
        print(  # noqa: T201 fixed text
            f"warning [shell-child-notices]: {tool} printed more notice and error lines; "
            f"{len(lines) - MAX_CHILD_NOTICE_LINES} not shown",
            file=sys.stderr,
        )


def shell_cja(
    dataview_id: str,
    *,
    extra_args: list[str] | None = None,
    profile: str | None = None,
) -> tuple[dict[str, Any], str]:
    """Shell out to cja_auto_sdr against a CJA data view ID.

    Always passes ``--include-all-inventory --quiet`` so the snapshot ships
    calculated metrics and segments alongside dimensions/metrics —
    without it, those rule packs grade against empty inputs and stay
    silent. See cja_auto_sdr's Component Inventory Overview for the full
    set of ``--include-*`` switches.

    ``profile`` is a profile name for the child. It is checked against the
    profile name rule and added after ``extra_args`` as ``--profile <name>``.
    """
    _require_positional_id(dataview_id, flag="--dataview")
    extra = [*(extra_args or []), *_profile_args(profile)]
    try:
        # Hold a signal until the folder has an owner that removes it.
        with (
            hold_interrupts() as held,
            tempfile.TemporaryDirectory(prefix="sdr-grader-cja-") as output_dir,
        ):
            held.release()
            return _shell_out(
                "cja_auto_sdr",
                [
                    dataview_id,
                    "--format",
                    "json",
                    "--output-dir",
                    output_dir,
                    "--include-all-inventory",
                    "--quiet",
                    *extra,
                ],
                flag="--dataview",
                json_output_dir=Path(output_dir),
                profile=profile,
            )
    except OSError:
        raise InvalidSnapshotError(
            "shell error [temporary-output]: cja_auto_sdr temporary output handling failed"
        ) from None


def shell_aa(
    rsid: str,
    *,
    extra_args: list[str] | None = None,
    profile: str | None = None,
) -> tuple[dict[str, Any], str]:
    """Shell out to aa_auto_sdr against an AA report suite ID.

    ``profile`` is handled as in :func:`shell_cja`.
    """
    _require_positional_id(rsid, flag="--rsid")
    extra = [*(extra_args or []), *_profile_args(profile)]
    return _shell_out(
        "aa_auto_sdr",
        [rsid, "--format", "json", "--output", "-", *extra],
        flag="--rsid",
        profile=profile,
    )


def _require_positional_id(identifier: str, *, flag: str) -> None:
    # The ID is the upstream tool's first positional argument. An empty or
    # dash-leading value would be read there as a missing ID or an option.
    if not identifier or identifier.startswith("-"):
        raise InvalidSnapshotError(
            f"{flag} requires an ID that is not empty and does not start with '-'"
        )


def _shell_out(
    tool: str,
    argv: list[str],
    *,
    flag: str,
    json_output_dir: Path | None = None,
    profile: str | None = None,
) -> tuple[dict[str, Any], str]:
    binary = shutil.which(tool)
    if not binary:
        raise InvalidSnapshotError(
            f"{tool} not found on PATH; install it before using {flag}, or "
            "pass a snapshot file path / stdin instead."
        )
    cmd = [binary, *argv]

    # This bounds and cleans up a normal child-process boundary; it is not a
    # sandbox. The invoked snapshot tool retains the OS/network authority of
    # the user who launched sdr-grader. The child also inherits the
    # environment and the working folder, because it looks up the Adobe
    # credential there. Do not pass env= or cwd= to Popen.
    popen_options = _popen_options(os.name)

    process = None
    try:
        with hold_interrupts():
            process = subprocess.Popen(cmd, **popen_options)
        stdout, stderr = _communicate_bounded(process, tool=tool)
    except KeyboardInterrupt:
        # The child has its own session, so a Ctrl-C or a termination signal
        # sent to sdr-grader does not reach it.
        if process is not None:
            _terminate_process_tree(process)
            process.wait()
        raise
    except OSError:
        if process is not None:
            raise
        raise InvalidSnapshotError(
            f"shell error [invoke-failed]: {tool} could not be started"
        ) from None
    _pass_child_notices(tool, stderr)
    if process.returncode:
        raise InvalidSnapshotError(
            f"shell error [child-exit]: {tool} returned status {process.returncode}. "
            f"{_profile_test_hint(tool, profile)}"
        )

    if stderr:
        print(  # noqa: T201 fixed text
            f"warning [shell-child-diagnostics]: {tool} emitted diagnostics; content suppressed",
            file=sys.stderr,
        )

    encoded_snapshot = (
        stdout
        if json_output_dir is None
        else _read_generated_json(tool=tool, output_dir=json_output_dir)
    )
    try:
        decoded = encoded_snapshot.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise InvalidSnapshotError(
            f"shell error [invalid-encoding]: {tool} output was not UTF-8"
        ) from None
    try:
        snapshot = json.loads(decoded, object_pairs_hook=unique_object)
    except DuplicateJSONKeyError:
        raise InvalidSnapshotError(
            f"shell error [invalid-json]: {tool} output contains duplicate object keys"
        ) from None
    except ValueError:
        raise InvalidSnapshotError(
            f"shell error [invalid-json]: {tool} output was not valid JSON"
        ) from None
    except RecursionError:
        raise InvalidSnapshotError(
            f"shell error [invalid-json-depth]: {tool} output exceeded nesting limits"
        ) from None
    if not isinstance(snapshot, dict):
        raise InvalidSnapshotError(
            f"shell error [invalid-shape]: {tool} output must be a JSON object"
        )
    return snapshot, f"shell-out:{tool}"


def _read_generated_json(*, tool: str, output_dir: Path) -> bytes:
    try:
        json_outputs = [
            path for path in output_dir.iterdir() if path.match("*.json") and is_regular_file(path)
        ]
    except OSError:
        raise InvalidSnapshotError(
            f"shell error [output-discovery]: {tool} JSON output could not be inspected"
        ) from None
    if len(json_outputs) != 1:
        raise InvalidSnapshotError(
            f"shell error [output-count]: {tool} produced {len(json_outputs)} JSON outputs; "
            "expected exactly one"
        )
    try:
        with json_outputs[0].open("rb") as stream:
            encoded = stream.read(MAX_STDOUT_BYTES + 1)
    except (OSError, ValueError):
        raise InvalidSnapshotError(
            f"shell error [io-failed]: {tool} JSON output could not be read"
        ) from None
    if len(encoded) > MAX_STDOUT_BYTES:
        raise InvalidSnapshotError(
            f"shell error [output-limit]: {tool} JSON output exceeded the byte limit"
        )
    return encoded


def _communicate_bounded(
    process: subprocess.Popen[bytes],
    *,
    tool: str,
) -> tuple[bytes, bytes]:
    """Capture fixed-size child streams and stop the process at either limit."""
    if process.stdout is None or process.stderr is None:
        _terminate_process_tree(process)
        raise InvalidSnapshotError(f"shell error [io-failed]: {tool} output pipes were unavailable")

    buffers: dict[str, bytes] = {}
    over_limit: set[str] = set()
    read_failures: set[str] = set()
    stop_requested = threading.Event()
    state_lock = threading.Lock()

    def read_stream(name: str, stream: BinaryIO, limit: int) -> None:
        captured = bytearray()
        try:
            while True:
                remaining = limit - len(captured)
                read_size = min(_READ_CHUNK_BYTES, max(1, remaining + 1))
                chunk = stream.read(read_size)
                if not chunk:
                    break
                if len(chunk) > remaining:
                    # Keep the part within the limit, so the notice lines in
                    # it can still be shown.
                    captured.extend(chunk[:remaining])
                    with state_lock:
                        over_limit.add(name)
                    stop_requested.set()
                    _terminate_process_tree(process)
                    break
                captured.extend(chunk)
        except (OSError, ValueError):
            with state_lock:
                read_failures.add(name)
            stop_requested.set()
            _terminate_process_tree(process)
        finally:
            buffers[name] = bytes(captured)
            stream.close()

    streams = (
        ("stdout", process.stdout, MAX_STDOUT_BYTES),
        ("stderr", process.stderr, MAX_STDERR_BYTES),
    )
    readers = [
        threading.Thread(
            target=read_stream,
            args=(name, stream, limit),
            name=f"sdr-grader-{name}-reader",
            daemon=True,
        )
        for name, stream, limit in streams
    ]
    for reader in readers:
        reader.start()

    deadline = time.monotonic() + SHELL_OUT_TIMEOUT_SECONDS
    timed_out = False
    lingering = False
    exited_at: float | None = None
    while process.poll() is None or any(reader.is_alive() for reader in readers):
        now = time.monotonic()
        remaining = deadline - now
        if remaining <= 0:
            timed_out = True
            _terminate_process_tree(process)
            break
        if exited_at is None and process.poll() is not None:
            exited_at = now
        if exited_at is not None and now >= exited_at + _POST_EXIT_PIPE_GRACE_SECONDS:
            lingering = True
            _terminate_process_tree(process)
            break
        if stop_requested.wait(min(0.05, remaining)):
            _terminate_process_tree(process)
            break

    try:
        process.wait()
    except OSError:
        _terminate_process_tree(process)
        raise InvalidSnapshotError(
            f"shell error [io-failed]: {tool} process status was unavailable"
        ) from None

    for reader in readers:
        reader.join(timeout=_READER_JOIN_SECONDS)
    readers_still_alive = any(reader.is_alive() for reader in readers)
    if readers_still_alive:
        for reader in readers:
            reader.join(timeout=0.1)
    pipes_open = any(reader.is_alive() for reader in readers)
    if timed_out or lingering or pipes_open or over_limit or read_failures:
        # The child was stopped, so its last line can be cut. Show the notice
        # lines among the whole lines that arrived.
        partial = buffers.get("stderr", b"")
        _pass_child_notices(tool, partial[: partial.rfind(b"\n") + 1])
    if timed_out:
        raise InvalidSnapshotError(f"shell error [timeout]: {tool} exceeded the execution deadline")
    if lingering:
        raise InvalidSnapshotError(
            f"shell error [io-failed]: {tool} descendants kept output pipes open after exit"
        )
    if pipes_open:
        raise InvalidSnapshotError(f"shell error [io-failed]: {tool} output pipes did not close")
    if over_limit:
        stream_name = "stdout" if "stdout" in over_limit else "stderr"
        raise InvalidSnapshotError(
            f"shell error [output-limit]: {tool} {stream_name} exceeded the byte limit"
        )
    if read_failures:
        raise InvalidSnapshotError(f"shell error [io-failed]: {tool} output could not be captured")
    return buffers["stdout"], buffers["stderr"]


def _popen_options(platform_name: str) -> dict[str, Any]:
    options: dict[str, Any] = {
        "stdin": subprocess.DEVNULL,
        "stdout": subprocess.PIPE,
        "stderr": subprocess.PIPE,
    }
    if platform_name == "posix":
        options["start_new_session"] = True
    elif platform_name == "nt":
        options["creationflags"] = getattr(
            subprocess,
            "CREATE_NEW_PROCESS_GROUP",
            0x00000200,
        )
    return options


def _terminate_process_tree(process: subprocess.Popen[bytes]) -> None:
    """Best-effort termination of the child and its descendants."""
    if os.name != "posix" and process.poll() is not None:
        return
    try:
        if os.name == "posix":
            os.killpg(process.pid, signal.SIGKILL)
        else:
            process.kill()
    except OSError:
        with contextlib.suppress(OSError):
            process.kill()
