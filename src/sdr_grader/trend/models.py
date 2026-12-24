"""Trend data model, importable by presentation code.

TrendPoint and TrendReport live here, in a module whose imports stay
neutral (stdlib plus the Report dataclass from render), so the trend
renderer can depend on them without pulling in the grader, the rubric
loader, or the adapters (spec F28). runner.py re-exports both names for
backward compatibility.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

from sdr_grader.render import Report


@dataclass(frozen=True)
class TrendPoint:
    """One graded snapshot in a chronological series."""

    timestamp: datetime
    source: str           # filesystem path or label
    report: Report        # full single-snapshot Report
    # Generator-reported input gaps (e.g. a degraded AA fetch), for the CLI. Each
    # is an InputWarning, a plain (code, text) pair to keep this module neutral.
    input_warnings: tuple[tuple[str, str], ...] = ()


@dataclass(frozen=True)
class TrendReport:
    """A series of graded snapshots for a single instance."""

    instance_id: str
    instance_name: str
    platform: str
    pack: str
    pack_version: str
    points: list[TrendPoint] = field(default_factory=list)
    # Names of the files without a date, which are not in the trend.
    skipped_files: tuple[str, ...] = ()

    def _require_points(self) -> list[TrendPoint]:
        if not self.points:
            raise ValueError(
                "TrendReport has no points; a trend needs at least one graded snapshot"
            )
        return self.points

    @property
    def first(self) -> TrendPoint:
        return self._require_points()[0]

    @property
    def latest(self) -> TrendPoint:
        return self._require_points()[-1]
