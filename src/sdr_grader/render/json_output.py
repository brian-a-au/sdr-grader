"""Machine-readable JSON serialization of a Report.

Used by `sdr-grader --json PATH` so CI gates and dashboards can consume the
same data the HTML report displays. The shape is deliberately close to
what dataclasses.asdict would produce, with two adjustments:

- Datetimes are normalized to ISO-8601 in UTC.
- Findings include their full body blocks so consumers can re-render or
  extract item lists.
"""

from __future__ import annotations

from dataclasses import asdict
from datetime import datetime
from typing import Any

from sdr_grader.render.dates import to_iso_z
from sdr_grader.render.renderer import Report

REPORT_SCHEMA_VERSION = 1


def report_to_dict(report: Report) -> dict[str, Any]:
    """Convert a Report to a JSON-serializable dictionary."""
    data = asdict(report)
    del data["nothing_graded"], data["rule_gaps"]
    data["generated_at"] = _normalize_datetime(report.generated_at)
    for remediation in data["remediations"]:
        remediation["impact_pts"] = remediation["priority_weight"]
    return {"schema_version": REPORT_SCHEMA_VERSION, **data}


def _normalize_datetime(value: datetime) -> str:
    return to_iso_z(value)
