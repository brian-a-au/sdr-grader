"""Read the adapter cases that sdr-visualizer and sdr-grader share.

The original of this folder is in sdr-visualizer. sdr-grader has a copy and
checks its hash. Both use only the standard library here.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

CASES = Path(__file__).with_name("adapter-cases.json")
TOOLS = ("sdr-visualizer", "sdr-grader")


def load_cases(path: Path = CASES) -> list[dict[str, Any]]:
    """Return each case with its full snapshot.

    A case names only the top-level keys in which it differs from the base
    snapshot of its platform. The exporters write `definition_json` as text, so
    an object under that key becomes text here.
    """
    document = json.loads(path.read_text(encoding="utf-8"))
    cases = []
    for case in document["cases"]:
        snapshot = {**document["bases"][case["platform"]], **case.get("snapshot", {})}
        for key in case.get("remove", []):
            del snapshot[key]
        cases.append({**case, "snapshot": _encode_definitions(copy.deepcopy(snapshot))})
    return cases


def expected(case: dict[str, Any], tool: str) -> dict[str, Any]:
    """Return what `tool` must see: the shared answer, then its own differences."""
    own = case.get("differs", {}).get(tool, {})
    answer = {"accepted": True, "links": {}, **case["expect"], **own}
    fields = copy.deepcopy(case["expect"].get("fields", {}))
    for kind, records in own.get("fields", {}).items():
        for record_id, values in records.items():
            fields.setdefault(kind, {}).setdefault(record_id, {}).update(values)
    if not answer["accepted"]:
        return {"accepted": False, "links": {}, "fields": {}}
    return {"accepted": True, "links": answer["links"], "fields": fields}


def named_fields(seen: dict[str, Any], wanted: dict[str, Any]) -> dict[str, Any]:
    """Cut what a tool sees down to the fields that a case names."""
    records = seen["fields"]
    fields = {
        kind: {
            record_id: {name: records[kind][record_id][name] for name in values}
            for record_id, values in wanted_records.items()
        }
        for kind, wanted_records in wanted["fields"].items()
    }
    return {**seen, "fields": fields}


def _encode_definitions(node: Any) -> Any:
    if isinstance(node, list):
        return [_encode_definitions(item) for item in node]
    if not isinstance(node, dict):
        return node
    return {
        key: json.dumps(value)
        if key == "definition_json" and isinstance(value, dict)
        else _encode_definitions(value)
        for key, value in node.items()
    }
