"""The time in a file name is read in full or rejected, and never cut short."""

from __future__ import annotations

import itertools
from datetime import UTC, datetime
from pathlib import Path


def problems() -> list[str]:
    from sdr_grader.core.exceptions import InvalidSnapshotError
    from sdr_grader.input import loader

    dates = ("2026-04-25", "2026_04_25")
    joins = ("T", "_", "-", " ")
    clocks = {
        "18:30:07": (18, 30, 7),
        "18-30-07": (18, 30, 7),
        "18_30_07": (18, 30, 7),
        "183007": (18, 30, 7),
        "18-30": (18, 30, 0),
        "1830": (18, 30, 0),
    }
    zones = {"": 0, "Z": 0, "+02:00": 2, "-0700": -7}
    fractions = {"": 0, ".250": 250_000}
    found = []
    for date, join, clock, zone, fraction in itertools.product(
        dates, joins, clocks, zones, fractions
    ):
        if fraction and clocks[clock][2] == 0:
            continue
        if join == " " and not clocks[clock][2]:
            continue  # After a space, a number without seconds can be a label.
        name = f"snapshot_{date}{join}{clock}{fraction}{zone}.json"
        hour, minute, second = clocks[clock]
        want = datetime(2026, 4, 25, hour, minute, second, fractions[fraction], tzinfo=UTC)
        want = datetime.fromtimestamp(want.timestamp() - zones[zone] * 3600, tz=UTC)
        try:
            seen = loader._extract_timestamp(Path(name))
        except InvalidSnapshotError:
            # "18-30-0700" is no time with certainty, and an error says so.
            if clocks[clock][2]:
                found.append(f"{name} is rejected")
            continue
        if seen is not None and seen.tzinfo is None:
            seen = seen.replace(tzinfo=UTC)
        if seen != want:
            found.append(f"{name} is read as {seen}")
    return found
