"""A derived field is a metric or a dimension; rules that compare names must know which."""

from __future__ import annotations

from typing import Any

import pytest

from _rule_test_helpers import ctx
from sdr_grader.adapters.cja import adapt
from sdr_grader.rules.checks.ai_readiness import check_cross_kind_name_collisions
from sdr_grader.rules.checks.schema_hygiene import check_duplicate_component_names

ALL = ["metrics", "dimensions", "derived_fields"]


def _field(component_id: str, name: str, kind: str | None = None) -> dict[str, Any]:
    record = {"component_id": component_id, "component_name": name, "component_type": kind}
    return {key: value for key, value in record.items() if value is not None}


def _impl(fields, *, metrics=(), dimensions=()):
    def rows(items):
        return [{"id": cid, "name": name} for cid, name in items]

    return adapt(
        {
            "metadata": {"Data View ID": "dv1"},
            "metrics": rows(metrics),
            "dimensions": rows(dimensions),
            "derived_fields": {"fields": list(fields)},
        }
    )


def _duplicates(impl, targets=ALL) -> list[str]:
    findings = check_duplicate_component_names(impl, ctx("SCH-001", targets=targets))
    return [item for one in findings for block in one.body for item in block.items or []]


@pytest.mark.parametrize(
    ("component_id", "kind", "expected"),
    [
        ("variables/x", "Dimension", "dimension"),
        ("variables/x", " METRIC ", "metric"),
        # Older exports have no type, so the ID decides.
        ("metrics/x", None, "metric"),
        ("variables/x", None, "dimension"),
        ("dimensions/x", "", "dimension"),
        ("x", None, None),
        ("x", 7, None),
    ],
)
def test_the_adapter_says_which_kind_a_derived_field_is(component_id, kind, expected):
    (field,) = _impl([_field(component_id, "X", kind)]).derived_fields
    assert (field.component_type, field.derived_kind) == ("derived_field", expected)


def test_other_components_have_no_derived_kind():
    impl = _impl([], metrics=[("metrics/a", "A")], dimensions=[("variables/b", "B")])
    assert {one.derived_kind for one in [*impl.metrics, *impl.dimensions]} == {None}


def test_one_field_as_a_metric_and_as_a_dimension_is_no_duplicate():
    pair = [
        _field("metrics/df", "Lead score", "Metric"),
        _field("variables/df", "Lead score", "Dimension"),
    ]
    assert _duplicates(_impl(pair)) == []


def test_a_derived_field_can_duplicate_a_plain_component_of_its_kind():
    impl = _impl(
        [_field("variables/df", "Page", "Dimension")],
        metrics=[("metrics/page", "Page")],
        dimensions=[("variables/page", "page ")],
    )
    assert _duplicates(impl) == [
        "dimensions: 'page' shared by 2 components (variables/df, variables/page)"
    ]


def test_two_derived_fields_of_one_kind_are_still_duplicates():
    fields = [_field("metrics/a", "Rate", "Metric"), _field("metrics/b", "Rate", "Metric")]
    expected = ["derived fields: 'rate' shared by 2 components (metrics/a, metrics/b)"]
    assert _duplicates(_impl(fields)) == expected
    assert _duplicates(_impl(fields), ["derived_fields"]) == expected


def test_only_the_targets_of_the_rule_are_compared():
    impl = _impl(
        [_field("variables/df", "Page", "Dimension")], dimensions=[("variables/page", "Page")]
    )
    assert _duplicates(impl, ["dimensions"]) == []
    assert _duplicates(impl, ["derived_fields"]) == []


def _collisions(impl) -> list[str]:
    findings = check_cross_kind_name_collisions(impl, ctx("AIR-009", threshold=0.0))
    return [item for one in findings for block in one.body for item in block.items or []]


def test_a_derived_metric_is_on_the_side_of_the_metrics():
    metric = _field("metrics/df", "Order value", "Metric")
    assert _collisions(_impl([metric], metrics=[("metrics/a", "Order value")])) == []
    assert _collisions(_impl([metric], dimensions=[("variables/a", "Order value")])) == [
        "'ordervalue' dimensions: variables/a (Order value); metrics: metrics/df (Order value)"
    ]
