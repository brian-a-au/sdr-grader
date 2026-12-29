"""One fact can be written in several ways, and all of them mean the same."""

from __future__ import annotations

import copy
import importlib
import itertools
import json
from collections.abc import Callable
from typing import Any

from guardrails.cli import run, workspace
from guardrails.exports import EXPORTS, aa_export, as_text, cja_export
from guardrails.rules import _findings, packs


def _adapt(platform: str, export: Any) -> Any:
    adapter = importlib.import_module(f"sdr_grader.adapters.{platform}")
    return adapter.adapt(copy.deepcopy(export), source="guard")


def _outcome(platform: str, export: Any) -> str:
    errors = importlib.import_module("sdr_grader.core.exceptions")
    try:
        _adapt(platform, export)
    except errors.InvalidSnapshotError:
        return "rejected"
    except Exception as exc:
        return type(exc).__name__
    return "accepted"


def representations() -> list[str]:
    """A cell can hold a value, its JSON text or a comma-separated list."""
    found = []

    def compare(
        label: str,
        forms: dict[str, Any],
        put: Callable[[Any, Any], None],
        read: Callable[[Any], Any],
    ) -> None:
        seen = {}
        for name, form in forms.items():
            export = cja_export()
            put(export, form)
            try:
                seen[name] = read(_adapt("cja", export))
            except Exception as exc:
                seen[name] = type(exc).__name__
        first = next(iter(seen.values()))
        found.extend(
            f"{label} as {name} is {value!r}, not {first!r}"
            for name, value in seen.items()
            if value != first
        )

    def segment(export: Any) -> Any:
        return export["segments"]["segments"][0]

    def calc(export: Any) -> Any:
        return export["calculated_metrics"]["metrics"][0]

    names = ["metrics/orders", "metrics/margin"]
    lists = {"a list": names, "JSON text": as_text(names), "comma-separated text": ", ".join(names)}
    compare(
        "metric_references of a segment",
        lists,
        lambda e, v: segment(e).update(metric_references=v),
        lambda i: i.segments[0].references,
    )
    compare(
        "metric_references of a calculated metric",
        lists,
        lambda e, v: calc(e).update(metric_references=v, definition_json=""),
        lambda i: i.calculated_metrics[0].references,
    )
    compare(
        "the definition of a segment",
        {
            "an object": segment(cja_export())["definition_json"],
            "JSON text": as_text(segment(cja_export())["definition_json"]),
        },
        lambda e, v: segment(e).update(definition_json=v),
        lambda i: i.segments[0].definition,
    )
    compare(
        "the segment of a calculated metric",
        {
            "text": "segments/s_app",
            "an object": {"id": "segments/s_app"},
            "a list": ["segments/s_app"],
        },
        lambda e, v: calc(e)["definition_json"]["col2"].update(segment_id=v),
        lambda i: i.calculated_metrics[0].references,
    )
    pages = ["variables/page"]
    compare(
        "the dimension of a calculated metric",
        {
            "a definition": {"func": "attr", "name": pages[0]},
            "a list": pages,
            "JSON text": as_text(pages),
        },
        lambda e, v: calc(e).update(
            metric_references=[],
            segment_references=[],
            dimension_references=v if v is not None and not isinstance(v, dict) else [],
            definition_json=v if isinstance(v, dict) else "",
        ),
        lambda i: i.calculated_metrics[0].references,
    )
    tags = [{"id": 7, "name": "core"}]
    compare(
        "tags",
        {"a list": tags, "JSON text": as_text(tags), "names": ["core"]},
        lambda e, v: e["metrics"][0].update(tags=v),
        lambda i: i.metrics[0].tags,
    )
    owner = {"id": 1, "name": "A. Person"}
    compare(
        "the owner",
        {"a name": "A. Person", "an object": owner, "JSON text": as_text(owner)},
        lambda e, v: e["metrics"][0].update(owner=v),
        lambda i: i.metrics[0].owner,
    )
    return found


def numeric_ids() -> list[str]:
    """An ID that is a number is the same ID as its text."""
    seen = {}
    for name, id_ in (("text", "7001"), ("number", 7001)):
        export = cja_export()
        export["derived_fields"]["fields"][0]["component_id"] = id_
        export["dimensions"][1]["id"] = id_
        impl = _adapt("cja", export)
        seen[name] = sorted(c.name for c in (*impl.dimensions, *impl.derived_fields))
    return [] if seen["text"] == seen["number"] else [f"a numeric ID gives {seen['number']}"]


def detection() -> list[str]:
    """The platform is certain or an error, and its adapter then reads the file."""
    detect = importlib.import_module("sdr_grader.input.detect").detect_platform
    both = {**aa_export(), **cja_export()}
    suite = aa_export()["report_suite"]
    view = cja_export()
    cases: dict[str, Any] = {
        "an export of both platforms": both,
        "only a data_view": {"data_view": {"data_view_id": "dv_1"}, "metrics": []},
        "reportSuite": {**_without(aa_export(), "report_suite"), "reportSuite": suite},
        "RSID": {**aa_export(), "report_suite": {"RSID": "suite1"}},
        "data_view_id": {**view, "metadata": {"data_view_id": "dv_1"}},
        "dataViewId": {**view, "metadata": {"dataViewId": "dv_1"}},
    }
    for empty in (None, {}, "", []):
        cases[f"report_suite = {empty!r} beside reportSuite"] = {
            **aa_export(),
            "report_suite": empty,
            "reportSuite": suite,
        }
        cases[f"reportSuite = {empty!r} beside report_suite"] = {
            **aa_export(),
            "reportSuite": empty,
        }
    found = []
    for name, export in cases.items():
        try:
            platform = detect(copy.deepcopy(export))
        except Exception:
            continue
        if name == "an export of both platforms":
            found.append(f"{name} is taken for {platform}")
        elif _outcome(platform, export) != "accepted":
            found.append(f"{name} is taken for {platform}, whose adapter rejects it")
    return found


def other_files() -> list[str]:
    """An exporter also writes files for its own use; the error says which one to give."""
    files = {
        "aa": {
            "schema": "aa-sdr-snapshot/v4",
            "captured_at": "2026-01-01T00:00:00Z",
            "components": {"dimensions": [], "metrics": []},
            "rsid": "suite1",
        },
        "cja": {
            "snapshot_version": "2.0",
            "created_at": "2026-01-01T00:00:00Z",
            "data_view_id": "dv_1",
            "metrics": [],
            "dimensions": [],
        },
    }
    found = []
    with workspace() as root:
        for platform, export in files.items():
            (root / "work" / "other.json").write_text(as_text(export), encoding="utf-8")
            seen = run(["other.json"], root / "work")
            if seen.code == 0 or "--format json" not in seen.out:
                found.append(f"the error for a snapshot of {platform}_auto_sdr names no other file")
    return found


def reported_gaps() -> list[str]:
    """When the exporter says that a fetch was not complete, the user hears it."""
    found = []
    with workspace() as root:
        for family in ("classifications", "virtual_report_suites"):
            for status in ("degraded", "partial"):
                gap = {"status": status, "expansion_level": None}
                export = {**aa_export(), "fetch_status": {family: gap}}
                (root / "work" / "gap.json").write_text(as_text(export), encoding="utf-8")
                if family not in run(["gap.json"], root / "work").out:
                    found.append(f"{family} is {status}, and no message says so")
    return found


def large_exports() -> list[str]:
    """The limits are far above what a large customer has."""
    limits = importlib.import_module("sdr_grader.core.structure_limits")
    row = {f"field{number}": number for number in range(50)}
    export = {"metrics": [row] * 5_000, "dimensions": [row] * 5_000}
    try:
        limits.validate_snapshot_structure(export, label="snapshot")
    except Exception as exc:
        return [f"10,000 components are rejected | {exc}"]
    return []


def _without(export: dict[str, Any], key: str) -> dict[str, Any]:
    return {k: v for k, v in export.items() if k != key}


def sections() -> list[str]:
    """A list that is missing or no list means the same on both platforms."""
    found = []
    for family in ("metrics", "dimensions", "calculated_metrics", "segments"):
        for label, value in (("missing", ...), ("null", None), ("a number", 7), ("text", "x")):
            seen = {}
            for platform, build in EXPORTS.items():
                export = build()
                if value is ...:
                    del export[family]
                else:
                    export[family] = value
                seen[platform] = _outcome(platform, export)
            if len(set(seen.values())) != 1 or not set(seen.values()) <= {"accepted", "rejected"}:
                found.append(f"{family} is {label}: {seen}")
    return found


def budgets() -> list[str]:
    """Each definition has a limit, on both platforms and in both forms."""
    limit = importlib.import_module("sdr_grader.core.structure_limits").MAX_DEFINITION_NODES
    found = []
    for family in ("segments", "calculated_metrics"):
        wide = {"func": "add", "args": [0] * (limit + 1)}
        cja, aa = cja_export(), aa_export()
        inner = cja[family]["segments" if family == "segments" else "metrics"]
        typed = copy.deepcopy(cja)
        typed[family][next(k for k, v in cja[family].items() if v is inner)][0][
            "definition_json"
        ] = wide
        inner[0]["definition_json"] = as_text(wide)
        aa[family][0]["definition"] = wide if family == "segments" else {"formula": wide}
        for name, platform, export in (
            ("CJA", "cja", cja),
            ("typed CJA", "cja", typed),
            ("AA", "aa", aa),
        ):
            if _outcome(platform, export) != "rejected":
                found.append(f"{name} {family}: a definition of any size is accepted")
    return found


# Rules that are about something missing. No other rule may fire because of it.
ABOUT_ABSENCE = {
    "description": {"SCH-003", "CALC-001", "SEG-005", "ATTR-004"},
    "owner": {"GOV-004"},
    "tags": {"GOV-005"},
    "component_references": {"SCH-009"},
}


def absent_fields() -> list[str]:
    """A field that no record has is no evidence against the implementation."""
    lists = {
        "cja": {
            "metrics": None,
            "dimensions": None,
            "derived_fields": "fields",
            "calculated_metrics": "metrics",
            "segments": "segments",
        },
        "aa": dict.fromkeys(("metrics", "dimensions", "calculated_metrics", "segments")),
    }
    found = []
    for platform, families in lists.items():
        for family, inner in families.items():
            export = EXPORTS[platform]()
            rows = export[family][inner] if inner else export[family]
            # Two records that differ in every field, so no rule compares equals.
            other = json.loads(as_text(rows[0]).replace("orders", "margin").replace("page", "df_1"))
            for key, value in other.items():
                if isinstance(value, str) and ("id" in key or "name" in key):
                    other[key] = f"{value} Second" if "name" in key else f"{value}_2"
            other.pop("formula_summary", None)
            rows.append(other)
            if family == "segments":
                other["definition_json" if platform == "cja" else "definition"] = {
                    "func": "container",
                    "context": "visits",
                    "pred": {"func": "exists"},
                }
            before = set(_findings(platform, export, "strict"))
            for key in sorted({k for row in rows for k in row}):
                if key.endswith("id"):
                    continue
                changed = copy.deepcopy(export)
                for row in changed[family][inner] if inner else changed[family]:
                    row.pop(key, None)
                extra = set(_findings(platform, changed, "strict")) - before
                extra -= ABOUT_ABSENCE.get(key, set())
                if extra:
                    found.append(f"{platform} {family} without {key}: {sorted(extra)} fire")
    return found


# The lists of cja_auto_sdr that name components by the last part of the ID, with an
# ID of each kind. Segment IDs have no slash, so the exporter cannot shorten them.
SHORT_LISTS = {
    "metric_references": "metrics/{}/orders",
    "dimension_references": "variables/{}/page",
}


def short_names() -> list[str]:
    """A name that the exporter shortened is no missing component, but a full ID is."""
    found = []
    for (family, inner), (key, id_) in itertools.product(
        (("segments", "segments"), ("calculated_metrics", "metrics")), SHORT_LISTS.items()
    ):
        kind = key.removesuffix("_references")
        func = "metric" if kind == "metric" else "attr"
        both = [{"func": func, "name": id_.format(part)} for part in ("web", "app")]
        definitions = {
            "no definition": None,
            "an empty definition": "",
            "broken JSON": "{broken",
            "an unknown function": {"func": "future", "id": "x"},
            "two IDs with one short name": {"func": "divide", "col1": both[0], "col2": both[1]},
        }
        short, missing = id_.rsplit("/", 1)[-1], id_.format("gone")
        for (label, definition), pack in itertools.product(definitions.items(), packs()):
            fired = {}
            for name in (short, missing):
                export = cja_export()
                export[f"{kind}s"] += [
                    {**export[f"{kind}s"][0], "id": node["name"], "name": f"Name {number}"}
                    for number, node in enumerate(both)
                ]
                # Other records must not hide the result, so each list has just one.
                export["calculated_metrics"]["metrics"][0].update(metric_references=[])
                export["segments"]["segments"][0].update(dimension_references=[])
                export[family][inner][0].update({"definition_json": definition, key: [name]})
                fired[name] = set(_findings("cja", export, pack)) & {"SCH-002", "CALC-002"}
            place = f"{pack} {family} {key} with {label}"
            if fired[short]:
                found.append(f"{place}: the short name counts as broken in {sorted(fired[short])}")
            if pack in {"strict", "pragmatic"} and not fired[missing]:
                found.append(f"{place}: a missing full ID is not reported")
    return found


def bare_records() -> list[str]:
    """A record that has only its ID adds no blank text."""
    found = []
    for platform, build in EXPORTS.items():
        lists = [
            ("metrics",),
            ("dimensions",),
            ("segments",),
            ("calculated_metrics",),
            ("classifications",),
        ]
        if platform == "cja":
            lists = [
                ("metrics",),
                ("dimensions",),
                ("derived_fields", "fields"),
                ("segments", "segments"),
                ("calculated_metrics", "metrics"),
            ]
        for path in lists:
            export = build()
            rows = export
            for step in path:
                rows = rows[step]
            keep = {"id", "component_id", "segment_id", "metric_id"}
            if path == ("classifications",):
                keep = {"parent"}
            rows[0] = {k: v for k, v in rows[0].items() if k in keep}
            try:
                impl = _adapt(platform, export)
            except Exception as exc:
                found.append(f"{platform} {path[0]}: {type(exc).__name__}")
                continue
            for family in (
                "metrics",
                "dimensions",
                "derived_fields",
                "segments",
                "calculated_metrics",
            ):
                for item in getattr(impl, family):
                    texts = [
                        item.name,
                        *getattr(item, "tags", []),
                        *getattr(item, "references", []),
                    ]
                    if any(not str(text).strip() or str(text) == "None" for text in texts):
                        found.append(f"{platform} a bare record in {path[0]} gives blank text")
    return sorted(set(found))
