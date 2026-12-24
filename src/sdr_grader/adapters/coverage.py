"""Read which component families an export does not hold, and why.

An empty list can mean that a family has no components, that the run left it
out, or that Adobe did not return it. Both exporters say which one it is.
"""

from __future__ import annotations

from collections.abc import Collection, Mapping
from typing import Any

FAILED = "failed"
LEFT_OUT = "left_out"

# States of `coverage.families` in cja_auto_sdr and aa_auto_sdr. The others,
# e.g., "collected_empty" and "unknown_scope", are no gap.
_REASONS = {
    "failed": FAILED,
    "degraded": FAILED,
    "excluded": LEFT_OUT,
    "not_requested": LEFT_OUT,
}


def missing_families(
    snapshot: Mapping[str, Any],
    counts: Mapping[str, int],
    *,
    absent: Collection[str] = (),
    failed: Collection[str] = (),
) -> dict[str, str]:
    """Map each family that the export does not hold to FAILED or LEFT_OUT.

    `counts` has every family of the platform with its number of records. A
    family with records is never missing, whatever the export says about it.
    `absent` and `failed` are what the adapter saw in the sections themselves.
    """
    gaps = dict.fromkeys(absent, LEFT_OUT)
    collected = snapshot.get("collected_components")
    if isinstance(collected, list):
        gaps.update({family: LEFT_OUT for family in counts if family not in collected})
    gaps.update(_reported(snapshot.get("coverage")))
    gaps.update(dict.fromkeys(failed, FAILED))
    return {family: gaps[family] for family in counts if family in gaps and not counts[family]}


def _reported(coverage: Any) -> dict[str, str]:
    rows = coverage.get("families") if isinstance(coverage, dict) else None
    reported: dict[str, str] = {}
    for row in rows if isinstance(rows, list) else []:
        family, state = (
            (row.get("family"), row.get("state")) if isinstance(row, dict) else (None, None)
        )
        if isinstance(family, str) and isinstance(state, str) and state in _REASONS:
            reported[family] = _REASONS[state]
    return reported
