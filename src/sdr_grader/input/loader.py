"""Input loading for all four CLI modes.

- Mode 1: file path -> read JSON.
- Mode 2: directory path -> pick the latest snapshot in it, or `--at` to
  pick the closest one not after a target timestamp.
- Mode 3: shell out to cja_auto_sdr / aa_auto_sdr (handled in shell_out.py).
- Mode 4: stdin -> read sys.stdin.

Returns (parsed_snapshot, source_label) so the adapter and downstream
methodology can record where the data came from.
"""

from __future__ import annotations

import json
import os
import re
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sdr_grader.core.exceptions import InvalidSnapshotError
from sdr_grader.core.paths import is_regular_file
from sdr_grader.core.timeparse import parse_timestamp
from sdr_grader.input.json_io import DuplicateJSONKeyError, unique_object

STDIN_TOKEN = "-"

# Extract only the filename token; normalize its separators after capture.
# Range checks here prevent fromisoformat from normalizing invalid offset minutes.
_TIMESTAMP_RE = re.compile(
    r"(?P<date>\d{4}[-_]\d{2}[-_]\d{2})"
    r"(?:[T_-](?:(?P<clock>\d{2}[-_:]\d{2}(?:[-_:]\d{2})?)"
    # A time without separators, such as T091400.
    r"|(?P<compact>(?:[01]\d|2[0-3])[0-5]\d(?:[0-5]\d)?)(?!\d))"
    r"(?P<fraction>\.\d+)?"
    r"(?P<zone>Z|[+-](?:[01]\d|2[0-3])(?:[-_:]?[0-5]\d)?)?)?"
)
# A continuation that looks like timestamp syntax must not be discarded as a
# filename label. Underscore/hyphen labels (e.g. _export) stay outside it.
_TIMESTAMP_CONTINUATION_RE = re.compile(r"[A-Za-z\d+:.]|[-_](?:[\d+:.\-_]|$)")
# After a space people write many things: " 2" for a copy, " 2026-04-26" for a
# range, " 1000 rows". Only a complete clock counts there, and only when the name
# ends after it or goes on with a word other than AM or PM.
_CLOCK_AFTER_SPACE_RE = re.compile(
    r" (?:[01]\d|2[0-3])"
    r"(?:[-_:][0-5]\d(?![-_:]\d)|(?:[-_:][0-5]\d[-_:]|[0-5]\d)[0-5]\d(?:\.\d+)?"
    r"(?:Z|[+-](?:[01]\d|2[0-3])[-_:]?[0-5]\d)?)"
    r"(?![ _-]?[ap]m\b)(?=$| |[_-][a-z])",
    re.IGNORECASE,
)


def load_snapshot(path_or_token: str, *, at: str | None = None) -> tuple[dict[str, Any], str]:
    """Read and parse a snapshot from a file path, directory, or stdin token.

    Returns (parsed_snapshot, source_label).
    """
    if path_or_token == STDIN_TOKEN:
        return _load_stdin()
    p = Path(path_or_token)
    if os.path.isdir(p):
        return _load_from_directory(p, at=at)
    if os.path.isfile(p):
        return _load_from_file(p)
    raise InvalidSnapshotError(f"snapshot path not found: {path_or_token}")


def _load_stdin() -> tuple[dict[str, Any], str]:
    # Decode stdin bytes as UTF-8 with an optional BOM, like file input,
    # instead of the locale encoding of sys.stdin. A text-only stream (no
    # .buffer) is already decoded; drop one BOM there for the same result.
    try:
        buffer = getattr(sys.stdin, "buffer", None)
        if buffer is not None:
            raw = buffer.read().decode("utf-8-sig")
        else:
            raw = sys.stdin.read().removeprefix("\ufeff")
    except UnicodeError:
        raise InvalidSnapshotError("stdin is not valid UTF-8") from None
    if not raw.strip():
        raise InvalidSnapshotError("stdin is empty; expected JSON snapshot")
    try:
        snapshot = json.loads(raw, object_pairs_hook=unique_object)
    except DuplicateJSONKeyError:
        raise InvalidSnapshotError("stdin JSON contains duplicate object keys") from None
    except json.JSONDecodeError as exc:
        raise InvalidSnapshotError(f"stdin is not valid JSON: {exc}") from exc
    except RecursionError as exc:
        raise InvalidSnapshotError("stdin JSON exceeds nesting limits") from exc
    except ValueError:
        raise InvalidSnapshotError("stdin JSON contains an invalid numeric value") from None
    return snapshot, "stdin"


def _load_from_file(path: Path) -> tuple[dict[str, Any], str]:
    try:
        text = path.read_text(encoding="utf-8-sig")
    except UnicodeError:
        raise InvalidSnapshotError(f"{path}: snapshot is not valid UTF-8") from None
    except (OSError, RuntimeError) as exc:
        raise InvalidSnapshotError(f"could not read {path}: {exc}") from exc
    try:
        snapshot = json.loads(text, object_pairs_hook=unique_object)
    except DuplicateJSONKeyError:
        raise InvalidSnapshotError(
            f"{path}: snapshot JSON contains duplicate object keys"
        ) from None
    except json.JSONDecodeError as exc:
        raise InvalidSnapshotError(f"{path}: not valid JSON: {exc}") from exc
    except RecursionError as exc:
        raise InvalidSnapshotError(f"{path}: JSON exceeds nesting limits") from exc
    except ValueError:
        raise InvalidSnapshotError(
            f"{path}: snapshot JSON contains an invalid numeric value"
        ) from None
    return snapshot, str(path)


def _load_from_directory(directory: Path, *, at: str | None) -> tuple[dict[str, Any], str]:
    candidates = list_snapshot_candidates(directory)
    if not candidates:
        raise InvalidSnapshotError(f"no .json snapshots found in {directory}")
    chosen = _pick_snapshot(candidates, at=at)
    return _load_from_file(chosen)


def list_snapshot_candidates(directory: Path) -> list[Path]:
    """Return every ``*.json`` directory candidate in stable path order."""
    # iterdir() raises when the directory cannot be read; glob() returns no
    # matches instead, which reported an unreadable directory as empty.
    try:
        return sorted(
            p for p in Path(directory).iterdir() if p.name.endswith(".json") and is_regular_file(p)
        )
    except OSError as exc:
        raise InvalidSnapshotError(
            f"could not inspect snapshot directory {directory}: {exc}"
        ) from exc


def _pick_snapshot(candidates: list[Path], *, at: str | None) -> Path:
    """Pick a single snapshot file from a directory.

    Without `at`: use the most recent by extracted timestamp, falling back
    to mtime when filenames don't carry one.
    With `at`: use the snapshot closest to (and not after) the target.
    """
    # Every candidate lands on the same aware UTC scale: filename timestamp
    # when the name carries one, else file mtime. A fresh file without a
    # timestamped name therefore beats a stale timestamped one.
    has_timestamp: list[tuple[Path, datetime]] = [(p, _candidate_timestamp(p)) for p in candidates]

    if at is None:
        return max(has_timestamp, key=lambda pair: pair[1])[0]

    target = _parse_iso_timestamp(at)
    if target is None:
        raise InvalidSnapshotError(
            f"--at value {at!r} is not a recognized timestamp; "
            "use ISO-8601 (e.g. 2026-04-25 or 2026-04-25T09:14)."
        )
    not_after = [(p, ts) for p, ts in has_timestamp if ts <= target]
    if not_after:
        return max(not_after, key=lambda pair: pair[1])[0]
    raise InvalidSnapshotError(f"no snapshot in directory is at or before {at!r}")


def _candidate_timestamp(path: Path) -> datetime:
    """Return a filename timestamp or filesystem mtime as aware UTC."""
    return _extract_timestamp(path) or datetime.fromtimestamp(
        path.stat().st_mtime,
        tz=UTC,
    )


def _extract_timestamp(path: Path) -> datetime | None:
    """Read a complete filename instant; reject malformed timestamp evidence.

    A `T`, an underscore or a hyphen separates the date and the clock, and so does
    a space before a complete clock; other text after a space is a label.
    Date-only and naive timestamps mean UTC. Colon, hyphen, and underscore
    clock separators are supported, and so is a clock without separators, as are
    fractional seconds and UTC offsets.
    No token returns None (directory mtime fallback; trend skips that file).
    """
    stem = path.stem
    match = _TIMESTAMP_RE.search(stem)
    if not match:
        return None
    if match.end() == match.end("date") and _CLOCK_AFTER_SPACE_RE.match(stem, match.end()):
        stem = f"{stem[: match.end()]}T{stem[match.end() + 1 :]}"
        # The date still matches where it did, now with its clock.
        match = _TIMESTAMP_RE.match(stem, match.start()) or match
    parts = match.groupdict()
    token = parts["date"].replace("_", "-")
    compact = parts["compact"]
    clock = parts["clock"]
    if compact is not None:
        clock = ":".join(compact[i : i + 2] for i in range(0, len(compact), 2))
    if clock is not None:
        clock = clock.replace("-", ":").replace("_", ":")
        zone = parts["zone"] or ""
        # Preserve the offset sign while normalizing filename-safe separators.
        zone = zone[:1] + zone[1:].replace("-", ":").replace("_", ":")
        token += "T" + clock + (parts["fraction"] or "") + zone
    timestamp = parse_timestamp(token)
    if timestamp is None or _TIMESTAMP_CONTINUATION_RE.match(stem[match.end() :]):
        raise InvalidSnapshotError(f"{path}: malformed filename timestamp")
    return timestamp


def _parse_iso_timestamp(value: str) -> datetime | None:
    # Candidate timestamps are aware UTC; slashes tolerate
    # 2026/04/25-style input.
    return parse_timestamp(value.replace("/", "-"))
