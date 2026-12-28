"""Everything that an export says about a component reaches the model."""

from __future__ import annotations

import copy
import dataclasses
import importlib
from typing import Any

from guardrails.exports import EXPORTS

# What the grader leaves out on purpose, with the reason.
LEFT_OUT = {
    "cja": {
        "dimensions[1].name": "the derived_fields section names the derived field",
        "dimensions[1].description": "the derived_fields section describes it",
        "dimensions[1].type": "the derived_fields section has its type",
        "segments[0].nesting_depth": "counted from the definition, as on AA",
        "segments[0].container_type": "read from the definition when there is one",
    },
    "aa": {
        "calculated_metrics[0].tags": "no rule reads the tags of a calculated metric",
        "calculated_metrics[0].polarity": "no rule reads the polarity of a calculated metric",
        "segments[0].tags": "no rule reads the tags of a segment",
    },
}
_LISTS = {
    "cja": {
        "metrics": ("metrics",),
        "dimensions": ("dimensions",),
        "derived_fields": ("derived_fields", "fields"),
        "calculated_metrics": ("calculated_metrics", "metrics"),
        "segments": ("segments", "segments"),
    },
    "aa": {name: (name,) for name in ("metrics", "dimensions", "calculated_metrics", "segments")},
}


def _changed(value: Any) -> Any:
    """Another value of the same kind."""
    if isinstance(value, bool):
        return not value
    if isinstance(value, (int, float)):
        return value + 1
    if isinstance(value, str):
        if value.startswith("2026-"):
            return value.replace("2026-", "2025-")
        if value.startswith(("[", "{")):
            return value.replace("core", "other").replace("30", "60")
        return f"{value}2"
    if isinstance(value, dict):
        return {key: _changed(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_changed(item) for item in value] or ["variables/evar9"]
    return "2025-01-01T00:00:00Z" if value is None else value


def _model(platform: str, export: Any) -> Any:
    adapter = importlib.import_module(f"sdr_grader.adapters.{platform}")
    impl = adapter.adapt(copy.deepcopy(export), source="guard")
    return dataclasses.asdict(dataclasses.replace(impl, raw={}))


def problems(platform: str) -> list[str]:
    base = _model(platform, EXPORTS[platform]())
    found = []
    for family, path in _LISTS[platform].items():
        records = EXPORTS[platform]()
        for step in path:
            records = records[step]
        for index, record in enumerate(records):
            for key in record:
                place = f"{family}[{index}].{key}"
                export = EXPORTS[platform]()
                target = export
                for step in path:
                    target = target[step]
                target[index][key] = _changed(record[key])
                try:
                    if _model(platform, export) == base:
                        found.append(place)
                except importlib.import_module("sdr_grader.core.exceptions").InvalidSnapshotError:
                    continue
    meant = LEFT_OUT[platform]
    return [
        *(f"{platform} {place} is dropped" for place in found if place not in meant),
        *(
            f"{platform} {place} is read now; take it out of LEFT_OUT"
            for place in meant
            if place not in found
        ),
    ]


def timestamps() -> list[str]:
    """A capture time in a form that an exporter writes is the time of the report."""
    from sdr_grader.core.grader import grade
    from sdr_grader.rules import rubric as rubrics

    pack = importlib.import_module("pathlib").Path(rubrics.__file__).parent / "packs" / "strict"
    rubric = rubrics.load_rubric(pack)
    forms = {
        "2026-05-20T10:56:29Z": "10:56:29",
        "2026-05-20T10:56:29.123456Z": "10:56:29",
        "2026-05-20T10:56:29+02:00": "08:56:29",
        "2026-05-20T10:56:29.5-07:00": "17:56:29",
        "2026-05-20 10:56:29": "10:56:29",
        "2026-05-20 10:56:29 UTC": "10:56:29",
        "2026-05-20 10:56:29 PDT": "17:56:29",
        "2026-05-20 10:56:29 EST": "15:56:29",
    }
    found = []
    for platform, slot in (
        ("aa", ("captured_at",)),
        ("cja", ("metadata", "Generated Date & timestamp and timezone")),
    ):
        adapter = importlib.import_module(f"sdr_grader.adapters.{platform}")
        for text, clock in forms.items():
            export = EXPORTS[platform]()
            node = export
            for step in slot[:-1]:
                node = node[step]
            node[slot[-1]] = text
            seen = grade(adapter.adapt(export, source="guard"), rubric).generated_at
            if f"{seen:%Y-%m-%d %H:%M:%S}" != f"2026-05-20 {clock}":
                found.append(f"{platform} capture time {text!r} is read as {seen}")
    return found
