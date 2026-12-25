"""Shared platform detection and adapter dispatch."""

from __future__ import annotations

from typing import Any, NamedTuple

from sdr_grader.core.exceptions import InvalidSnapshotError, UnknownPlatformError
from sdr_grader.core.missing import describe_gaps, joined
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


def belongs_to_another_instance(
    snapshot: Any, selected: Implementation, *, platform_override: str | None
) -> bool:
    """Return whether the snapshot's own ID already rules out the selected instance.

    Much cheaper than ``adapt_snapshot``. False means "adapt it to find out".
    """
    from sdr_grader.adapters import aa, cja
    from sdr_grader.input.detect import detect_platform

    if not isinstance(snapshot, dict):
        return False
    platform = platform_override or detect_platform(snapshot)
    adapter = {"cja": cja, "aa": aa}.get(platform)
    if adapter is None:
        return False
    instance_id = adapter.exported_instance_id(snapshot)
    if not instance_id or not isinstance(instance_id, str):
        return False
    return (platform, instance_id) != (selected.platform, selected.instance_id)


class InputWarning(NamedTuple):
    """One gap in the snapshot, with the code that the command line prints."""

    code: str
    text: str


def input_warnings(impl: Implementation) -> list[InputWarning]:
    """Warnings about gaps that the generator reported in the snapshot."""
    warnings = [InputWarning("export-incomplete", text) for text in _missing_family_texts(impl)]
    if impl.platform == "aa":
        from sdr_grader.adapters.aa import fetch_status_warnings

        warnings += [
            InputWarning("aa-fetch-status", text) for text in fetch_status_warnings(impl.raw)
        ]
    return warnings


def _missing_family_texts(impl: Implementation) -> list[str]:
    gaps = impl.missing_families
    others = {family: reason for family, reason in gaps.items() if family != "derived_fields"}
    texts = [f"{clause}, so no rule could check them" for clause in describe_gaps(others)]
    if "derived_fields" in gaps:
        (clause,) = describe_gaps({"derived_fields": gaps["derived_fields"]})
        texts.append(f"{clause}, so no rule could check what the derived fields refer to")
    inventories = [
        family.replace("_", " ")
        for family, reason in gaps.items()
        if reason == "left_out" and family not in ("metrics", "dimensions")
    ]
    if impl.platform == "cja" and inventories:
        names = joined(inventories, "and")
        texts[-1] += f"; cja_auto_sdr adds the {names} with --include-all-inventory"
    return texts
