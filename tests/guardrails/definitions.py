"""The same definition means the same on both platforms."""

from __future__ import annotations

import itertools
import json
from typing import Any

from guardrails.exports import aa_export, cja_export, with_plain_tags

_PAGE = {"func": "attr", "name": "variables/page"}
_ORDERS = {"func": "metric", "name": "metrics/orders"}


def _hits(pred: Any, context: str = "hits") -> dict[str, Any]:
    return {"func": "container", "context": context, "pred": pred}


def _segment_nodes() -> dict[str, Any]:
    leaf = {"func": "streq", "str": "metrics/not_a_reference", "val": _PAGE}
    return {
        "leaf": leaf,
        "metric": {"func": "gt", "num": 1, "val": _ORDERS},
        "segment_id": {"func": "segment", "segment_id": "s_app"},
        "and": {"func": "and", "preds": [leaf, {"func": "exists", "val": _PAGE}]},
        "nested": _hits(leaf),
        "nested-in-and": {"func": "and", "preds": [_hits(leaf, "visits"), _hits(leaf)]},
        "nested-twice": _hits(_hits(leaf), "visits"),
        "without": {"func": "without", "pred": _hits(leaf)},
    }


def _formulas() -> dict[str, Any]:
    linear = {"func": "allocation-linear"}
    operands = {
        "metric": _ORDERS,
        "attributed": {**_ORDERS, "allocation-model": linear},
        "segment_id": {"func": "segment", "segment_id": "s_app", "metric": _ORDERS},
        "calculated": {"func": "metric", "name": "metrics/visits"},
        "nested": {"func": "add", "col1": _ORDERS, "col2": _ORDERS},
    }
    pairs = itertools.product(operands.items(), repeat=2)
    return {
        f"{a}/{b}": {"func": "divide", "col1": left, "col2": right}
        for (a, left), (b, right) in pairs
    }


def _adapted(definition: Any, family: str) -> tuple[Any, Any]:
    from sdr_grader.adapters import aa, cja

    left, right = with_plain_tags(cja_export()), with_plain_tags(aa_export())
    bare = ("id", "name", "definition")
    if family == "segments":
        # Only the definition may speak, so the summaries of the exporter go.
        left["segments"]["segments"] = [
            {
                "segment_id": "s_new",
                "segment_name": "New",
                "definition_json": json.dumps(definition),
            }
        ]
        right["segments"] = [dict(zip(bare, ("s_new", "New", definition), strict=True))]
        return cja.adapt(left).segments[0], aa.adapt(right).segments[0]
    left["calculated_metrics"]["metrics"] = [
        {"metric_id": "cm_new", "metric_name": "New", "definition_json": json.dumps(definition)}
    ]
    formula = {"func": "calc-metric", "formula": definition}
    right["calculated_metrics"] = [dict(zip(bare, ("cm_new", "New", formula), strict=True))]
    return cja.adapt(left).calculated_metrics[0], aa.adapt(right).calculated_metrics[0]


def references_in_arguments() -> list[str]:
    """Old Analytics exports name components directly in `args`, in any namespace."""
    names = ["metrics/orders", "variables/page", "segments/s_app"]
    found = []
    for family, definition in {
        "segments": {"func": "segment", "container": _hits({"func": "and", "args": names})},
        "calculated_metrics": {"func": "add", "args": names},
    }.items():
        lost = set(names) - set(_adapted(definition, family)[1].references)
        found += [f"{family}: {name} in args is no reference on AA" for name in sorted(lost)]
    return found


def problems(family: str) -> list[str]:
    if family == "segments":
        cases = {
            f"{context}>{name}": {"func": "segment", "container": _hits(node, context)}
            for context in ("hits", "visitors")
            for name, node in _segment_nodes().items()
        }
        fields = ("nesting_depth", "container_types", "references")
    else:
        cases, fields = _formulas(), ("references", "attribution_model")
    found = []
    for name, definition in cases.items():
        cja, aa = _adapted(definition, family)
        for field in fields:
            left, right = getattr(cja, field), getattr(aa, field)
            if isinstance(left, list):
                left, right = sorted(set(left)), sorted(set(right))
            if left != right:
                found.append(f"{family} {name}: {field} is {left} on CJA and {right} on AA")
    if family == "calculated_metrics":
        plain, attributed = (
            _adapted(cases[n], family) for n in ("metric/metric", "attributed/metric")
        )
        for tool, one, other in zip(("CJA", "AA"), plain, attributed, strict=True):
            if one.attribution_model == other.attribution_model:
                found.append(f"{tool}: the allocation model of an operand makes no difference")
    return found
