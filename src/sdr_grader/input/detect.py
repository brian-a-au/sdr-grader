"""Auto-detect platform from a parsed JSON snapshot's top-level shape.

CJA snapshots have a `metadata` object with "Data View ID" and
top-level `metrics` / `dimensions` arrays. AA snapshots have `report_suite`
with rsid plus top-level `metrics` / `dimensions` / (often) classifications.

Both generators also write a diff snapshot, which the grader does not read.
`diff_snapshot_tool` recognizes one so the error can name the right file.
"""

from __future__ import annotations

from typing import Any

from sdr_grader.core.exceptions import UnknownPlatformError


def detect_platform(snapshot: Any) -> str:
    """Return 'cja' or 'aa'. Raise UnknownPlatformError on ambiguous shape."""
    if not isinstance(snapshot, dict):
        raise UnknownPlatformError(
            "snapshot is not a JSON object; cannot auto-detect platform"
        )
    metadata = snapshot.get("metadata")
    looks_cja = isinstance(metadata, dict) and any(
        k in metadata for k in ("Data View ID", "data_view_id", "dataViewId")
    )
    # Same key choice as the AA adapter: `report_suite` whenever present.
    rs = snapshot["report_suite"] if "report_suite" in snapshot else snapshot.get("reportSuite")
    looks_aa = isinstance(rs, dict) and bool(rs.get("rsid") or rs.get("RSID"))
    if looks_cja and looks_aa:
        raise UnknownPlatformError(
            "snapshot matches both CJA and AA shapes; "
            "pass --platform cja|aa to disambiguate"
        )
    if looks_cja:
        return "cja"
    if looks_aa:
        return "aa"
    raise UnknownPlatformError(
        "could not auto-detect platform from snapshot shape; "
        "pass --platform cja|aa to override"
    )


def diff_snapshot_tool(snapshot: Any) -> str | None:
    """Name the generator when `snapshot` is one of its diff snapshots.

    Both generators also write a diff snapshot (`--snapshot`), which is a
    different file from the SDR JSON (`--format json`) that the grader reads.
    Only top-level keys are read. A file that carries the keys of a gradeable
    SDR JSON is never called a diff snapshot.
    """
    if not isinstance(snapshot, dict):
        return None
    schema = snapshot.get("schema")
    if (
        isinstance(schema, str)
        and schema.startswith("aa-sdr-snapshot/")
        and "report_suite" not in snapshot
        and "reportSuite" not in snapshot
    ):
        return "aa_auto_sdr"
    metadata = snapshot.get("metadata")
    graded_cja = isinstance(metadata, dict) and any(
        k in metadata for k in ("Data View ID", "data_view_id", "dataViewId")
    )
    if "snapshot_version" in snapshot and "data_view_id" in snapshot and not graded_cja:
        return "cja_auto_sdr"
    return None
