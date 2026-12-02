"""Shared platform detection and adapter dispatch."""

from __future__ import annotations

from typing import Any

from sdr_grader.core.exceptions import InvalidSnapshotError, UnknownPlatformError
from sdr_grader.core.models import Implementation


def adapt_snapshot(
    snapshot: dict[str, Any],
    *,
    source: str,
    platform_override: str | None,
) -> Implementation:
    """Normalize one parsed snapshot with explicit or detected platform."""
    from sdr_grader.adapters.aa import adapt as adapt_aa
    from sdr_grader.adapters.cja import adapt as adapt_cja
    from sdr_grader.input.detect import detect_platform, diff_snapshot_tool

    tool = diff_snapshot_tool(snapshot)
    if tool is not None:
        # Checked before the platform is resolved, so --platform gives the same
        # message. The file's own values are not echoed.
        raise InvalidSnapshotError(
            f"this file is an {tool} diff snapshot (written with --snapshot), which "
            "sdr-grader does not read; grade the SDR JSON file that "
            f"{tool} writes with --format json"
        )
    platform = platform_override or detect_platform(snapshot)
    if platform == "cja":
        return adapt_cja(snapshot, source=source)
    if platform == "aa":
        return adapt_aa(snapshot, source=source)
    raise UnknownPlatformError(
        f"unknown platform {platform!r}; expected 'cja' or 'aa'"
    )


def input_warnings(impl: Implementation) -> list[str]:
    """Warnings about gaps that the generator reported in the snapshot."""
    if impl.platform == "aa":
        from sdr_grader.adapters.aa import fetch_status_warnings

        return fetch_status_warnings(impl.raw)
    return []
