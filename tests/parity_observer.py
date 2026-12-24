"""What sdr-grader sees in a snapshot, in the shape that sdr-visualizer also reports.

`scripts/check_adapter_parity.py` of sdr-visualizer loads this file from a
commit, so keep the result comparable with its tests/parity_observer.py.
"""

from __future__ import annotations

import copy
from typing import Any

from sdr_grader.adapters import aa, cja
from sdr_grader.core.exceptions import InvalidSnapshotError
from sdr_grader.core.reference_policy import assess_references

TOOL = "sdr-grader"
_ADAPTERS = {"aa": aa, "cja": cja}
_SHARED = ("name", "description", "owner", "created_at", "modified_at")
_COMPONENT = (*_SHARED, "component_type", "data_type", "polarity", "tags")
FIELDS = {
    "metrics": _COMPONENT,
    "dimensions": _COMPONENT,
    "derived_fields": _COMPONENT,
    "segments": (*_SHARED, "container_types", "nesting_depth"),
    "calculated_metrics": (*_SHARED, "attribution_model", "allocation", "complexity_score"),
}


def observe(snapshot: dict[str, Any], platform: str) -> dict[str, Any]:
    """Return whether the snapshot is accepted, its links and its main fields.

    A link goes from a segment or calculated metric to a component that is in
    the snapshot. Any error other than InvalidSnapshotError is a defect and is
    left to fail.
    """
    try:
        impl = _ADAPTERS[platform].adapt(copy.deepcopy(snapshot), source="parity")
    except InvalidSnapshotError:
        return {"accepted": False, "links": {}, "fields": {}}
    fields: dict[str, Any] = {
        kind: {
            record.id: {name: getattr(record, name) for name in names}
            for record in getattr(impl, kind)
        }
        for kind, names in FIELDS.items()
    }
    fields["snapshot"] = {
        "snapshot": {
            "id": impl.instance_id,
            "name": impl.instance_name,
            "taken_at": impl.snapshot_taken_at,
            "exporter_version": impl.adapter_version,
            "records": {
                kind: len(getattr(impl, kind))
                for kind in ("derived_fields", "segments", "calculated_metrics")
            },
        }
    }
    return {"accepted": True, "links": _links(impl), "fields": fields}


def _links(impl: Any) -> dict[str, list[str]]:
    """Read the links as SCH-002 does: a reference that it finds in the inventory."""
    inventory = {record.id for kind in FIELDS for record in getattr(impl, kind)}
    assessment = assess_references(impl, check_name="broken_references", params={})
    links: dict[str, set[str]] = {}
    for candidate in assessment.resolved:
        target = impl.reference_aliases.get(candidate.target_id, candidate.target_id)
        if target in inventory:
            links.setdefault(candidate.consumer_id, set()).add(target)
    return {source: sorted(targets) for source, targets in sorted(links.items())}
