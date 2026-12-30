"""CJA adapter tests.

Round-trip every field, segment depth and calc metric
complexity computed correctly, references extracted. The messy fixture
encodes specific known counts (487 components, 240 missing descriptions,
4 deep segments, 7 near-duplicate revenue calc metrics) — those numbers
are part of the test contract and downstream rule tests rely on them.
Counts were retuned after a historical compatibility-cohort distribution run
so the messy fixture exercises the maintainer-selected SCH-003 strict
threshold (0.56); see docs/RUBRIC_AUDIT.md.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from sdr_grader.adapters import cja as cja_adapter
from sdr_grader.adapters.cja import _segment_from_record, adapt
from sdr_grader.core.exceptions import InvalidSnapshotError
from sdr_grader.core.models import CalculatedMetric, Component, Implementation, Segment
from sdr_grader.core.structure_limits import MAX_DEFINITION_NODES, MAX_STRUCTURE_DEPTH

FIXTURES = Path(__file__).parent / "fixtures"
MESSY_PATH = FIXTURES / "cja_snapshot_messy.json"
CLEAN_PATH = FIXTURES / "cja_snapshot_clean.json"


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture(scope="module")
def messy_snapshot() -> dict:
    return json.loads(MESSY_PATH.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def clean_snapshot() -> dict:
    return json.loads(CLEAN_PATH.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def messy_impl(messy_snapshot) -> Implementation:
    return adapt(messy_snapshot, source=str(MESSY_PATH))


@pytest.fixture(scope="module")
def clean_impl(clean_snapshot) -> Implementation:
    return adapt(clean_snapshot, source=str(CLEAN_PATH))


# ---------------------------------------------------------------------------
# Top-level Implementation shape
# ---------------------------------------------------------------------------


def test_messy_implementation_metadata(messy_impl: Implementation) -> None:
    assert messy_impl.platform == "cja"
    assert messy_impl.instance_id == "dv_messy_prod_web"
    assert messy_impl.instance_name == "Production Web Analytics"
    assert messy_impl.adapter_version == "3.5.17"
    assert messy_impl.snapshot_source.endswith("cja_snapshot_messy.json")
    assert messy_impl.snapshot_taken_at == "2026-04-25 09:14:00"
    assert isinstance(messy_impl.raw, dict) and "metadata" in messy_impl.raw


def test_cja_adapter_treats_non_string_snapshot_timestamp_as_missing() -> None:
    snapshot = {
        "metadata": {"Data View ID": "dv_test", "Generation Timestamp": 7},
        "metrics": [],
        "dimensions": [],
    }

    assert adapt(snapshot).snapshot_taken_at is None


def test_cja_adapter_rejects_snapshot_beyond_structure_depth_budget():
    nested = 0
    for _ in range(MAX_STRUCTURE_DEPTH):
        nested = {"child": nested}
    snapshot = {
        "metadata": {"Data View ID": "dv_test"},
        "metrics": [],
        "dimensions": [],
        "hostile": nested,
    }

    with pytest.raises(InvalidSnapshotError, match=r"CJA snapshot.*depth"):
        adapt(snapshot)


def test_cja_decoded_definition_node_budget_boundary():
    def snapshot_with_args(count):
        return {
            "metadata": {"Data View ID": "dv_test"},
            "metrics": [],
            "dimensions": [],
            "calculated_metrics": {
                "metrics": [
                    {
                        "metric_id": "cm/budget",
                        "definition_json": json.dumps({"func": "sum", "args": [0] * count}),
                    }
                ]
            },
        }

    adapt(snapshot_with_args(MAX_DEFINITION_NODES - 3))

    with pytest.raises(InvalidSnapshotError, match=r"calculated metric definition.*10,000 nodes"):
        adapt(snapshot_with_args(MAX_DEFINITION_NODES - 2))


def test_messy_total_components_is_487(messy_impl: Implementation) -> None:
    assert len(messy_impl.metrics) == 142
    assert len(messy_impl.dimensions) == 203
    assert len(messy_impl.derived_fields) == 142
    total = len(messy_impl.metrics) + len(messy_impl.dimensions) + len(messy_impl.derived_fields)
    assert total == 487


def test_messy_missing_descriptions_total_240(messy_impl: Implementation) -> None:
    """Adapter must surface missing descriptions; cja_auto_sdr writes '-' for them."""
    components = [*messy_impl.metrics, *messy_impl.dimensions, *messy_impl.derived_fields]
    missing = [c for c in components if c.description is None]
    assert len(missing) == 240
    metrics_missing = sum(1 for c in messy_impl.metrics if c.description is None)
    dims_missing = sum(1 for c in messy_impl.dimensions if c.description is None)
    derived_missing = sum(1 for c in messy_impl.derived_fields if c.description is None)
    assert metrics_missing == 70
    assert dims_missing == 120
    assert derived_missing == 50


# ---------------------------------------------------------------------------
# Component round-trip
# ---------------------------------------------------------------------------


def test_metric_record_round_trips(messy_impl: Implementation) -> None:
    """Spot-check both the integer and currency code paths.

    Builder rule: idx %% 3 == 0 -> currency/decimal, else int/integer.
    """
    int_metric = next(m for m in messy_impl.metrics if m.id == "metrics/cm_metric_001")
    assert isinstance(int_metric, Component)
    assert int_metric.component_type == "metric"
    assert int_metric.name == "Metric 001"
    assert int_metric.description is None
    assert int_metric.data_type == "integer"
    assert int_metric.created_at == "2025-09-01T00:00:00Z"
    assert int_metric.modified_at == "2025-09-01T00:00:00Z"
    assert int_metric.owner.endswith("@example.com")
    assert int_metric.platform_specific.get("precision") == 0

    currency_metric = next(m for m in messy_impl.metrics if m.id == "metrics/cm_metric_003")
    assert currency_metric.data_type == "decimal"
    assert currency_metric.platform_specific.get("precision") == 2


def test_dimension_record_round_trips(messy_impl: Implementation) -> None:
    dim = next(d for d in messy_impl.dimensions if d.id == "variables/evar1")
    assert dim.component_type == "dimension"
    assert dim.name == "Dimension 001"
    assert dim.description is None
    assert dim.data_type == "string"


def test_derived_field_round_trips(messy_impl: Implementation) -> None:
    # First 50 derived fields are missing descriptions; df_field_051 is the
    # first that should carry one. Use it for the round-trip check.
    derived = next(d for d in messy_impl.derived_fields if d.id == "derived/df_field_051")
    assert derived.component_type == "derived_field"
    assert derived.name == "Derived Field 051"
    assert derived.description == "Auto-generated derived field 051."
    assert derived.platform_specific.get("schema_field_count") == 2


def test_components_with_descriptions_keep_them(messy_impl: Implementation) -> None:
    documented = next(m for m in messy_impl.metrics if m.id == "metrics/cm_metric_071")
    assert documented.description == "Auto-generated metric 071."


def test_dash_descriptions_normalize_to_none(messy_impl: Implementation) -> None:
    """cja_auto_sdr emits '-' for missing descriptions; adapter must coerce to None."""
    no_desc_metric = next(m for m in messy_impl.metrics if m.description is None)
    raw = next(m for m in messy_impl.raw["metrics"] if m["id"] == no_desc_metric.id)
    assert raw["description"] == "-"


# ---------------------------------------------------------------------------
# Segments
# ---------------------------------------------------------------------------


def test_messy_has_25_segments_with_4_deep(messy_impl: Implementation) -> None:
    assert len(messy_impl.segments) == 25
    deep = [s for s in messy_impl.segments if s.nesting_depth >= 5]
    depths = sorted([s.nesting_depth for s in deep], reverse=True)
    assert depths == [8, 6, 6, 5]


def test_segment_container_types_extracted_from_definition(messy_impl: Implementation) -> None:
    """Adapter walks definition_json for distinct container contexts."""
    seg = next(s for s in messy_impl.segments if s.id == "segments/seg_qualified_lead_v3")
    assert isinstance(seg, Segment)
    # Three distinct contexts present in the nested definition.
    assert set(seg.container_types) == {"event", "session", "person"}
    assert seg.nesting_depth == 8


def test_segment_references_combined_from_three_lists(messy_impl: Implementation) -> None:
    seg = next(s for s in messy_impl.segments if s.id == "segments/seg_qualified_lead_v3")
    # Adapter merges dimension_references + metric_references + other_segment_references.
    assert "variables/evar1" in seg.references
    assert "metrics/cm_metric_001" in seg.references


def test_shallow_segment_falls_back_to_declared_container_when_no_nested(
    messy_impl: Implementation,
) -> None:
    # The shallow segments do contain a container in their definition; this also
    # exercises that the walk finds it correctly.
    seg = next(s for s in messy_impl.segments if s.id == "segments/seg_simple_001")
    assert seg.container_types == ["event"]
    # One container. The exported nesting_depth of 2 also counts the predicate.
    assert seg.nesting_depth == 1


# ---------------------------------------------------------------------------
# Calculated metrics
# ---------------------------------------------------------------------------


def test_messy_has_30_calc_metrics(messy_impl: Implementation) -> None:
    assert len(messy_impl.calculated_metrics) == 30


def test_seven_near_duplicate_revenue_calc_metrics(messy_impl: Implementation) -> None:
    near_dups = [
        cm for cm in messy_impl.calculated_metrics if cm.formula_text == "Revenue / Visits"
    ]
    assert len(near_dups) == 7
    assert all(set(cm.references) == {"metrics/revenue", "metrics/visits"} for cm in near_dups)


def test_calc_metric_round_trip(messy_impl: Implementation) -> None:
    cm = next(
        c for c in messy_impl.calculated_metrics if c.id == "calculatedMetrics/cm_revenue_per_visit"
    )
    assert isinstance(cm, CalculatedMetric)
    assert cm.complexity_score == 42.0
    assert cm.formula_text == "Revenue / Visits"
    assert cm.references == ["metrics/revenue", "metrics/visits"]
    assert cm.formula["func"] == "divide"  # parsed from definition_json string
    assert cm.owner == "r.kim@example.com"


def test_calc_metric_distinct_complexity_preserved(messy_impl: Implementation) -> None:
    distinct = next(
        c for c in messy_impl.calculated_metrics if c.id == "calculatedMetrics/cm_orders_per_visit"
    )
    assert distinct.complexity_score == 25.0
    assert distinct.formula_text == "Orders / Visits"


# ---------------------------------------------------------------------------
# Clean snapshot
# ---------------------------------------------------------------------------


def test_clean_implementation_basic_shape(clean_impl: Implementation) -> None:
    assert clean_impl.platform == "cja"
    assert clean_impl.instance_id == "dv_clean_prod_web"
    assert len(clean_impl.metrics) == 12
    assert len(clean_impl.dimensions) == 18
    assert len(clean_impl.derived_fields) == 10
    assert len(clean_impl.segments) == 8
    assert len(clean_impl.calculated_metrics) == 5


def test_clean_snapshot_has_no_missing_descriptions(clean_impl: Implementation) -> None:
    components = [*clean_impl.metrics, *clean_impl.dimensions, *clean_impl.derived_fields]
    assert all(c.description is not None for c in components)
    assert all(s.description is not None for s in clean_impl.segments)
    assert all(cm.description is not None for cm in clean_impl.calculated_metrics)


def test_clean_segments_are_shallow(clean_impl: Implementation) -> None:
    assert all(s.nesting_depth <= 2 for s in clean_impl.segments)


def test_clean_calc_metrics_are_distinct(clean_impl: Implementation) -> None:
    formula_summaries = [cm.formula_text for cm in clean_impl.calculated_metrics]
    assert len(set(formula_summaries)) == len(formula_summaries)


# ---------------------------------------------------------------------------
# Validation failures
# ---------------------------------------------------------------------------


def test_adapt_rejects_non_dict() -> None:
    with pytest.raises(InvalidSnapshotError, match="top-level JSON object"):
        adapt(["not a dict"])  # type: ignore[arg-type]


def test_adapt_rejects_snapshot_missing_metadata() -> None:
    with pytest.raises(InvalidSnapshotError, match="metadata"):
        adapt({"metrics": [], "dimensions": []})


def test_adapt_rejects_snapshot_without_data_view_id() -> None:
    with pytest.raises(InvalidSnapshotError, match="Data View ID"):
        adapt({"metadata": {"Tool Version": "1"}, "metrics": [], "dimensions": []})


def test_adapt_rejects_non_list_metrics() -> None:
    with pytest.raises(InvalidSnapshotError, match="metrics"):
        adapt(
            {
                "metadata": {"Data View ID": "dv_x"},
                "metrics": {"not": "a list"},
                "dimensions": [],
            }
        )


@pytest.mark.parametrize(
    ("collection", "record", "expected"),
    [
        ("metrics", {"name": "PRIVATE-CJA-VALUE", "secret": "\x1bPRIVATE"}, "missing"),
        ("dimensions", "PRIVATE-CJA-VALUE", "got str"),
        ("derived_fields", {"name": "PRIVATE-CJA-VALUE"}, "missing"),
        ("calculated_metrics", {"name": "PRIVATE-CJA-VALUE"}, "missing"),
        ("segments", {"name": "PRIVATE-CJA-VALUE"}, "missing"),
    ],
)
def test_cja_adapter_record_errors_are_structural(collection: str, record, expected: str) -> None:
    snapshot = {
        "metadata": {"Data View ID": "dv_x"},
        "metrics": [],
        "dimensions": [],
        collection: [record],
    }

    with pytest.raises(InvalidSnapshotError) as raised:
        adapt(snapshot)

    message = str(raised.value)
    assert f"CJA {collection}[0]" in message
    assert expected in message
    assert "PRIVATE-CJA-VALUE" not in message
    assert "\x1b" not in message


# ---------------------------------------------------------------------------
# Field-shape tolerance — cja_auto_sdr ships some list/dict fields as
# JSON-encoded strings. The adapter must round-trip those into real lists.
# ---------------------------------------------------------------------------


def _minimal_snapshot(*, dim_tags, metric_tags=None):
    return {
        "metadata": {"Data View ID": "dv_x"},
        "metrics": [{"id": "metrics/m1", "name": "M1", "tags": metric_tags or []}],
        "dimensions": [{"id": "variables/d1", "name": "D1", "tags": dim_tags}],
    }


@pytest.mark.parametrize("encoded", [False, True], ids=["native", "json-encoded"])
@pytest.mark.parametrize(
    ("values", "expected"),
    [
        (["custom", "ga4"], ["custom", "ga4"]),
        ([{"name": "Governed", "id": "tag-ignored"}], ["Governed"]),
        ([{"name": "", "id": "tag-id"}], ["tag-id"]),
        ([{}, {"name": ""}, {"id": ""}], []),
        (
            ["first", 7, None, False, "", {"name": "Named"}, {"id": "last"}],
            ["first", "Named", "last"],
        ),
    ],
    ids=["strings", "named-object", "id-fallback", "empty-objects", "mixed-order"],
)
def test_tag_lists_normalize_api_objects_and_scalars(values, expected, encoded) -> None:
    raw = json.dumps(values) if encoded else values
    impl = adapt(_minimal_snapshot(dim_tags=raw))
    assert impl.dimensions[0].tags == expected


def test_empty_string_tags_parsed_as_empty_list() -> None:
    impl = adapt(_minimal_snapshot(dim_tags="[]"))
    dim = impl.dimensions[0]
    assert dim.tags == []


def test_native_list_tags_still_accepted() -> None:
    impl = adapt(_minimal_snapshot(dim_tags=["custom"]))
    dim = impl.dimensions[0]
    assert dim.tags == ["custom"]


def test_malformed_tag_string_falls_back_to_empty() -> None:
    """A non-parsable JSON string should not crash — fall back to empty list."""
    impl = adapt(_minimal_snapshot(dim_tags="not-json-{["))
    dim = impl.dimensions[0]
    assert dim.tags == []


def test_stringified_reference_lists_parse():
    from sdr_grader.adapters.cja import _calc_metric_from_record

    calc = _calc_metric_from_record({"metric_id": "cm1", "metric_references": '["metrics/a"]'})
    assert calc.references == ["metrics/a"]


def test_wrong_typed_references_and_numerics_degrade():
    from sdr_grader.adapters.cja import _calc_metric_from_record, _segment_from_record

    calc = _calc_metric_from_record(
        {"metric_id": "cm1", "metric_references": 7, "complexity_score": "N/A"}
    )
    assert calc.references == []
    assert calc.complexity_score == 0.0

    seg = _segment_from_record({"segment_id": "s1", "nesting_depth": "deep"})
    assert seg.nesting_depth == 0


# ---------------------------------------------------------------------------
# Wrong-typed optional scalars (visualizer parity): a non-string
# created/modified is missing, not a value worth fabricating; a falsy
# derived-field output_type is likewise missing after the cast; a truthy one
# is stringified. Mirrored from sdr-visualizer.
# ---------------------------------------------------------------------------


def test_component_non_string_timestamps_become_none():
    from sdr_grader.adapters.cja import _component_from_record

    comp = _component_from_record(
        {"id": "metrics/m1", "created": 1735689600, "modified": 1735776000}, "metric"
    )
    assert comp.created_at is None
    assert comp.modified_at is None


def test_derived_field_falsy_output_type_becomes_none():
    from sdr_grader.adapters.cja import _derived_field_from_record

    field = _derived_field_from_record({"component_id": "derived/df1", "inferred_output_type": 0})
    assert field.data_type is None


def test_derived_field_truthy_output_type_is_stringified():
    from sdr_grader.adapters.cja import _derived_field_from_record

    field = _derived_field_from_record({"component_id": "derived/df1", "inferred_output_type": 7})
    assert field.data_type == "7"


def test_derived_field_non_string_timestamps_become_none():
    from sdr_grader.adapters.cja import _derived_field_from_record

    field = _derived_field_from_record(
        {"component_id": "derived/df1", "created": 1735689600, "modified": 1735776000}
    )
    assert field.created_at is None
    assert field.modified_at is None


def test_calc_metric_non_string_timestamps_become_none():
    from sdr_grader.adapters.cja import _calc_metric_from_record

    calc = _calc_metric_from_record(
        {"metric_id": "cm1", "created": 1735689600, "modified": 1735776000}
    )
    assert calc.created_at is None
    assert calc.modified_at is None


def test_segment_non_string_timestamps_become_none():
    from sdr_grader.adapters.cja import _segment_from_record

    seg = _segment_from_record({"segment_id": "s1", "created": 1735689600, "modified": 1735776000})
    assert seg.created_at is None
    assert seg.modified_at is None


def test_numeric_inline_echo_of_derived_field_is_deduped():
    snap = {
        "metadata": {"Data View ID": "dv1"},
        "metrics": [],
        "dimensions": [{"id": 123, "name": "My DF"}],
        "derived_fields": {"fields": [{"component_id": 123, "component_name": "My DF"}]},
    }
    impl = adapt(snap)
    assert [d.id for d in impl.dimensions] == []
    assert [df.id for df in impl.derived_fields] == ["123"]


def _derived_field_snapshot(**inline):
    return {
        "metadata": {"Data View ID": "dv1"},
        "metrics": [],
        "dimensions": [{"id": "variables/df1", "name": "Inline name", **inline}],
        "derived_fields": {
            "fields": [{"component_id": "variables/df1", "component_name": "Field name"}]
        },
    }


def test_derived_field_keeps_evidence_that_only_the_inline_row_carries():
    setting = '{"enabled": true, "lookback": {"granularity": "day", "numPeriods": 120}}'
    impl = adapt(
        _derived_field_snapshot(
            tags='["team"]',
            owner="Ann",
            created="2026-01-01T00:00:00Z",
            modified="2026-02-01T00:00:00Z",
            persistenceSetting=setting,
            schemaPath="_x.y",
        )
    )
    (field,) = impl.derived_fields
    assert impl.dimensions == []
    assert field.name == "Field name"
    assert field.tags == ["team"]
    assert field.owner == "Ann"
    assert field.created_at == "2026-01-01T00:00:00Z"
    assert field.modified_at == "2026-02-01T00:00:00Z"
    assert field.platform_specific == {"persistenceSetting": setting}


def test_derived_field_record_wins_over_the_inline_row():
    snapshot = _derived_field_snapshot(tags='["inline"]', owner="Inline")
    snapshot["derived_fields"]["fields"][0].update(tags=["own"], owner="Own")
    (field,) = adapt(snapshot).derived_fields
    assert (field.tags, field.owner) == (["own"], "Own")


# ---------------------------------------------------------------------------
# Q5 (1.0.0): generator-version compatibility warning helper. Warn-only,
# never refuse. Mirrors the sdr-visualizer originals.
# ---------------------------------------------------------------------------


def test_newer_generator_version_warns():
    from sdr_grader.adapters.cja import (
        TESTED_THROUGH_GENERATOR_VERSION,
        generator_version_warning,
    )

    msg = generator_version_warning("99.0.0")
    assert msg is not None
    assert TESTED_THROUGH_GENERATOR_VERSION in msg
    assert "99.0.0" in msg


def test_equal_older_or_unparseable_versions_do_not_warn():
    from sdr_grader.adapters.cja import (
        TESTED_THROUGH_GENERATOR_VERSION,
        generator_version_warning,
    )

    assert generator_version_warning(TESTED_THROUGH_GENERATOR_VERSION) is None
    assert generator_version_warning("0.0.1") is None
    assert generator_version_warning("unknown") is None
    assert generator_version_warning("") is None
    assert generator_version_warning("3.5.x") is None


def test_tuple_length_mismatch_versions_compare_correctly():
    # (3, 20) > (3, 19, 1), while the shorter (3, 19) sorts below the
    # longer tested tuple. This pins Python tuple ordering as the contract.
    from sdr_grader.adapters.cja import generator_version_warning

    assert generator_version_warning("3.20") is not None
    assert generator_version_warning("3.19") is None
    assert generator_version_warning("3.18") is None
    assert generator_version_warning("3.17") is None
    assert generator_version_warning("3.16") is None
    assert generator_version_warning("3.15") is None


# ---------------------------------------------------------------------------
# Real cja_auto_sdr snapshots carry the generation timestamp only under
# "Generated Date & timestamp and timezone" (corpus, 2026-07-17). Mirrors
# the sdr-visualizer originals.
# ---------------------------------------------------------------------------


def test_real_generator_timestamp_key_is_read():
    snap = json.loads((FIXTURES / "cja_snapshot_clean.json").read_text(encoding="utf-8"))
    md = snap["metadata"]
    for key in ("Generation Timestamp", "generation_timestamp", "generated_at"):
        md.pop(key, None)
    md["Generated Date & timestamp and timezone"] = "2026-05-20 10:56:29 PDT"
    impl = adapt(snap)
    assert impl.snapshot_taken_at == "2026-05-20 10:56:29 PDT"


def test_synthetic_timestamp_keys_keep_precedence():
    snap = json.loads((FIXTURES / "cja_snapshot_clean.json").read_text(encoding="utf-8"))
    md = snap["metadata"]
    md["Generation Timestamp"] = "2026-01-01 00:00:00"
    md["Generated Date & timestamp and timezone"] = "2026-05-20 10:56:29 PDT"
    impl = adapt(snap)
    assert impl.snapshot_taken_at == "2026-01-01 00:00:00"


# ---------------------------------------------------------------------------
# Deterministic normalization and validation characterization
# ---------------------------------------------------------------------------


def test_metadata_aliases_and_absent_optional_sections_normalize():
    impl = adapt(
        {
            "metadata": {
                "data_view_id": "dv-alias",
                "dataViewName": "Alias view",
                "generated_at": " 2026-07-18T12:00:00Z ",
                "tool_version": 7,
            },
            "metrics": [],
            "dimensions": [],
        },
        source="alias.json",
    )

    assert impl.instance_id == "dv-alias"
    assert impl.instance_name == "Alias view"
    assert impl.snapshot_taken_at == "2026-07-18T12:00:00Z"
    assert impl.adapter_version == "7"
    assert impl.snapshot_source == "alias.json"
    assert impl.derived_fields == []
    assert impl.calculated_metrics == []
    assert impl.segments == []


@pytest.mark.parametrize("key", ["metrics", "dimensions"])
def test_required_collections_reject_wrong_types(key):
    snapshot = {
        "metadata": {"Data View ID": "dv1"},
        "metrics": [],
        "dimensions": [],
        key: {},
    }

    with pytest.raises(InvalidSnapshotError, match=rf"required array '{key}'.*dict"):
        adapt(snapshot)


@pytest.mark.parametrize(
    ("record", "message"),
    [
        (7, "expected metric record to be an object, got int"),
        ({"name": "No ID"}, "metric record is missing 'id'"),
    ],
)
def test_metric_records_reject_invalid_shapes(record, message):
    snapshot = {
        "metadata": {"Data View ID": "dv1"},
        "metrics": [record],
        "dimensions": [],
    }

    with pytest.raises(InvalidSnapshotError, match=message):
        adapt(snapshot)


@pytest.mark.parametrize(
    ("section", "records_key", "record", "message"),
    [
        ("derived_fields", "fields", 7, "expected derived field record to be an object"),
        (
            "derived_fields",
            "fields",
            {"component_name": "No ID"},
            "derived field record is missing 'component_id'",
        ),
        (
            "calculated_metrics",
            "metrics",
            7,
            "expected calculated metric record to be an object",
        ),
        (
            "calculated_metrics",
            "metrics",
            {"metric_name": "No ID"},
            "calculated metric record is missing 'metric_id'",
        ),
        ("segments", "segments", 7, "expected segment record to be an object"),
        (
            "segments",
            "segments",
            {"segment_name": "No ID"},
            "segment record is missing 'segment_id'",
        ),
    ],
)
def test_optional_component_records_reject_invalid_shapes(section, records_key, record, message):
    snapshot = {
        "metadata": {"Data View ID": "dv1"},
        "metrics": [],
        "dimensions": [],
        section: {records_key: [record]},
    }

    with pytest.raises(InvalidSnapshotError, match=message):
        adapt(snapshot)


def test_nested_attribution_and_allocation_normalize_from_definition():
    from sdr_grader.adapters.cja import _calc_metric_from_record, _extract_attribution

    assert _extract_attribution([]) == (None, None)  # type: ignore[arg-type]

    calc = _calc_metric_from_record(
        {
            "metric_id": "cm1",
            "definition_json": {"func": {"model": "first-touch", "allocation": "most-recent"}},
        }
    )
    assert calc.attribution_model == "first-touch"
    assert calc.allocation == "most-recent"


def test_container_helpers_recurse_lists_and_fall_back_to_declared_type():
    from sdr_grader.adapters.cja import _extract_container_types

    definition = [
        {"func": "container", "context": "event"},
        {"func": "wrapper", "args": [{"func": "container", "context": "person"}]},
        {"func": "container", "context": "event"},
    ]
    assert _extract_container_types("session", definition) == [  # type: ignore[arg-type]
        "event",
        "person",
    ]
    assert _extract_container_types("session", {}) == ["session"]


def test_section_record_shapes_keep_tolerant_and_malformed_contracts():
    from sdr_grader.adapters.cja import _section_records

    record = {"id": "one"}
    assert _section_records([record], "items") == [record]
    assert _section_records({"summary": {"count": 0}}, "items") == []

    with pytest.raises(InvalidSnapshotError, match="section 'items'.*list.*str"):
        _section_records({"items": "bad"}, "items")
    with pytest.raises(InvalidSnapshotError, match="section must be object or list.*int"):
        _section_records(7, "items")


def test_definition_parser_accepts_objects_and_degrades_malformed_shapes():
    from sdr_grader.adapters.cja import _parse_definition_json

    definition = {"func": "divide"}
    assert _parse_definition_json(definition) is definition
    assert _parse_definition_json("not-json") == {}
    assert _parse_definition_json('["not", "an", "object"]') == {}
    assert _parse_definition_json(7) == {}


def test_definition_parser_wraps_json_recursion_error(monkeypatch):
    from sdr_grader.adapters import cja

    monkeypatch.setattr(
        cja.json,
        "loads",
        lambda _value, **_kwargs: (_ for _ in ()).throw(RecursionError("decoder recursion")),
    )

    with pytest.raises(InvalidSnapshotError, match="definition JSON exceeds decoder limits"):
        cja._parse_definition_json('{"nested": true}')


@pytest.mark.parametrize(
    "error", [ValueError("integer limit"), RecursionError("decoder recursion")]
)
def test_embedded_json_resource_errors_are_invalid_snapshot(monkeypatch, error):
    from sdr_grader.adapters import cja

    monkeypatch.setattr(cja.json, "loads", lambda _value, **_kwargs: (_ for _ in ()).throw(error))

    for parser in (cja._parse_definition_json, cja._parse_tag_list, cja._parse_ref_list):
        with pytest.raises(InvalidSnapshotError, match="JSON exceeds decoder limits"):
            parser('["value"]')


@pytest.mark.parametrize("parser_name", ["_parse_tag_list", "_parse_ref_list"])
def test_cja_decoded_list_node_budget_accepts_10000_and_rejects_10001(parser_name):
    from sdr_grader.adapters import cja

    parser = getattr(cja, parser_name)
    parser(json.dumps([0] * (MAX_DEFINITION_NODES - 1)))

    with pytest.raises(InvalidSnapshotError, match=r"(tag|reference) list.*10,000 nodes"):
        parser(json.dumps([0] * MAX_DEFINITION_NODES))


@pytest.mark.parametrize("parser_name", ["_parse_tag_list", "_parse_ref_list"])
def test_cja_decoded_list_depth_budget_accepts_100_and_rejects_101(parser_name):
    from sdr_grader.adapters import cja

    parser = getattr(cja, parser_name)
    nested = "leaf"
    for _ in range(MAX_STRUCTURE_DEPTH):
        nested = [nested]
    parser(json.dumps(nested))

    nested = [nested]
    with pytest.raises(InvalidSnapshotError, match=r"(tag|reference) list.*depth.*100"):
        parser(json.dumps(nested))


@pytest.mark.parametrize("parser_name", ["_parse_tag_list", "_parse_ref_list"])
def test_cja_oversized_wrong_shaped_decoded_lists_are_rejected(parser_name):
    from sdr_grader.adapters import cja

    parser = getattr(cja, parser_name)
    oversized_object = json.dumps({"values": [0] * (MAX_DEFINITION_NODES - 1)})

    with pytest.raises(InvalidSnapshotError, match=r"(tag|reference) list.*10,000 nodes"):
        parser(oversized_object)


def test_embedded_json_rejects_surrogates_materialized_after_decode():
    from sdr_grader.adapters.cja import (
        _parse_definition_json,
        _parse_ref_list,
        _parse_tag_list,
    )

    with pytest.raises(InvalidSnapshotError, match="surrogate"):
        _parse_definition_json('{"\\ud800":"value"}')
    with pytest.raises(InvalidSnapshotError, match="surrogate"):
        _parse_tag_list('["\\ud800"]')
    with pytest.raises(InvalidSnapshotError, match="surrogate"):
        _parse_ref_list('["\\udfff"]')
    with pytest.raises(InvalidSnapshotError, match="surrogate"):
        _parse_definition_json('"\\ud800"')
    with pytest.raises(InvalidSnapshotError, match="surrogate"):
        _parse_tag_list('{"bad":"\\ud800"}')
    with pytest.raises(InvalidSnapshotError, match="surrogate"):
        _parse_ref_list('{"bad":"\\udfff"}')


@pytest.mark.parametrize(
    "record",
    [
        {"id": "metrics/orders", "description": "\ud800"},
        {"id": "metrics/orders", "\udfff": "value"},
    ],
)
def test_cja_adapter_rejects_surrogate_values_and_mapping_keys(record):
    snapshot = {
        "metadata": {"Data View ID": "dv-test"},
        "metrics": [record],
        "dimensions": [],
    }

    with pytest.raises(InvalidSnapshotError, match=r"CJA snapshot.*surrogate"):
        adapt(snapshot)


def test_tag_and_reference_parsers_degrade_json_scalars_and_malformed_json():
    from sdr_grader.adapters.cja import _parse_ref_list, _parse_tag_list

    assert _parse_tag_list('"custom"') == []
    assert _parse_tag_list(7) == []
    assert _parse_ref_list("not-json") == []


@pytest.mark.parametrize(
    ("owner", "expected"),
    [
        ({"id": 7, "name": "A. Person"}, "A. Person"),
        ({"id": 7, "name": ""}, "7"),
        ({"name": None, "login": " person "}, "person"),
        ({"imsUserId": "ims", "email": "owner@example.com"}, "owner@example.com"),
        ({"id": 7, "name": "Unknown User"}, None),
        ({"name": "N/A", "email": "owner@example.com"}, "owner@example.com"),
        ({"name": " null ", "id": 7}, "7"),
        ({"id": float("nan")}, None),
        ({"id": 0}, None),
        ({"id": 10**400}, str(10**400)),
        ({"id": True}, None),
        ({"name": {"id": "nested"}}, None),
        ({}, None),
        (["A. Person"], None),
        # An export without --json-typed holds the object as JSON text.
        (json.dumps({"id": 7, "name": "A. Person"}, indent=2), "A. Person"),
        ('{"name": "N/A", "email": "owner@example.com"}', "owner@example.com"),
        ('{"name": "Unknown User", "id": 7}', None),
        ("{}", None),
        # Text that is not one readable object is taken as a name.
        ("{A. Person}", "{A. Person}"),
        ('{"name": "A", "name": "B"}', '{"name": "A", "name": "B"}'),
        ('{"name": "\\udfff"}', '{"name": "\\udfff"}'),
        ('{"id": ' * 200 + "1" + "}" * 200, '{"id": ' * 200 + "1" + "}" * 200),
        ('{"id": ' + "1" * 5000 + "}", '{"id": ' + "1" * 5000 + "}"),
    ],
)
def test_owner_object_names_its_owner_as_the_exporter_does(owner, expected):
    from sdr_grader.adapters.cja import _normalize_owner

    assert _normalize_owner(owner) == expected


def test_components_with_an_owner_object_are_not_reported_as_unowned():
    from _rule_test_helpers import ctx
    from sdr_grader.rules.checks.governance import check_missing_owners

    snapshot = {
        "metadata": {"Data View ID": "dv"},
        "metrics": [{"id": "metrics/a", "name": "A", "owner": {"id": 7, "name": "A. Person"}}],
        "dimensions": [],
    }
    assert (
        check_missing_owners(adapt(snapshot), ctx("GOV-004", category="governance_posture")) == []
    )


def test_component_normalizers_preserve_owner_description_polarity_and_governance():
    from sdr_grader.adapters.cja import (
        _calc_metric_from_record,
        _component_from_record,
        _normalize_owner,
        _segment_from_record,
    )

    component = _component_from_record(
        {
            "component_id": "variables/d1",
            "title": "Dimension",
            "description": 7,
            "polarity": " Negative ",
            "owner": " owner@example.com ",
            "tags": ["governed", 7],
            "schema": "web",
        },
        "dimension",
    )
    assert component.description is None
    assert component.polarity == "negative"
    assert component.owner == "owner@example.com"
    assert component.tags == ["governed"]
    assert component.platform_specific == {"component_id": "variables/d1", "schema": "web"}

    assert _normalize_owner(7) is None
    assert _normalize_owner(" Unknown User ") is None
    assert _component_from_record({"id": "m1", "polarity": "upward"}, "metric").polarity is None

    calc = _calc_metric_from_record({"metric_id": "cm1", "approved": False, "shared_to_count": 2.9})
    segment = _segment_from_record({"segment_id": "s1", "approved": True, "shared_to_count": 0})
    assert (calc.approved, calc.shared_to_count) == (False, 2)
    assert (segment.approved, segment.shared_to_count) == (True, 0)


@pytest.mark.parametrize(
    ("value", "expected"),
    [(True, 0.0), (3, 3.0), (float("inf"), 0.0), (" 2.5 ", 2.5)],
)
def test_numeric_coercion_accepts_only_finite_non_boolean_values(value, expected):
    from sdr_grader.adapters.cja import _safe_float

    assert _safe_float(value) == expected


def test_aa_snapshot_forced_through_cja_keeps_platform_validation_failure():
    aa = json.loads((FIXTURES / "aa_snapshot_clean.json").read_text(encoding="utf-8"))

    with pytest.raises(InvalidSnapshotError, match="metadata"):
        adapt(aa)


def _snapshot_with_shared_to_count(messy_snapshot: dict, value: float) -> dict:
    snap = json.loads(json.dumps(messy_snapshot))
    snap["segments"]["segments"][0]["shared_to_count"] = value
    return json.loads(json.dumps(snap, allow_nan=True))


def test_nan_numeric_fields_keep_default_values(messy_snapshot) -> None:
    snap = _snapshot_with_shared_to_count(messy_snapshot, float("nan"))
    impl = adapt(snap)
    assert impl.segments[0].shared_to_count is None


def test_infinite_shared_to_count_is_absent(messy_snapshot) -> None:
    snap = _snapshot_with_shared_to_count(messy_snapshot, float("inf"))
    impl = adapt(snap)
    assert impl.segments[0].shared_to_count is None


def test_boolean_shared_to_count_is_absent(messy_snapshot) -> None:
    snap = _snapshot_with_shared_to_count(messy_snapshot, True)
    impl = adapt(snap)
    assert impl.segments[0].shared_to_count is None


def test_cli_nan_snapshot_grades_without_traceback(messy_snapshot, tmp_path) -> None:
    from sdr_grader.cli.main import main

    snap = json.loads(json.dumps(messy_snapshot))
    snap["segments"]["segments"][0]["shared_to_count"] = float("nan")
    path = tmp_path / "nan.json"
    path.write_text(json.dumps(snap, allow_nan=True), encoding="utf-8")
    out = tmp_path / "out.html"
    assert main([str(path), "--output", str(out), "--quiet"]) == 0


def test_oversized_integer_numeric_field_uses_default_cja(messy_snapshot) -> None:
    snap = json.loads(json.dumps(messy_snapshot))
    record = snap["calculated_metrics"]["metrics"][0]
    record["complexity_score"] = "N/A"
    expected = adapt(snap).calculated_metrics[0].complexity_score
    record["complexity_score"] = 10**400
    assert adapt(snap).calculated_metrics[0].complexity_score == expected


@pytest.mark.parametrize(
    ("parser", "value", "message"),
    [
        ("cja._parse_definition_json", '{"context": "hits", "context": "visitors"}', "definition"),
        ("cja._parse_tag_list", '[{"name": "a", "name": "b"}]', "tag list"),
        ("cja._parse_ref_list", '[{"id": "a", "id": "b"}]', "reference list"),
        ("cja._inventory_ref_list", '[{"id": "a", "id": "b"}]', "reference list"),
        ("aa._parse_tag_list", '[{"name": "a", "name": "b"}]', "tag list"),
    ],
)
def test_embedded_json_rejects_duplicate_keys_like_the_outer_document(parser, value, message):
    from sdr_grader.adapters import aa, cja

    module_name, function_name = parser.split(".")
    function = getattr({"aa": aa, "cja": cja}[module_name], function_name)

    with pytest.raises(
        InvalidSnapshotError, match=f"^{message} JSON contains duplicate object keys$"
    ):
        function(value)


_NAN = float("nan")


@pytest.mark.parametrize("missing", [_NAN, float("inf"), float("-inf")])
def test_non_finite_names_and_types_count_as_missing(missing):
    from sdr_grader.adapters import cja

    component = cja._component_from_record(
        {"id": "metrics/m1", "name": missing, "title": "Title", "type": missing}, "metric"
    )
    derived = cja._derived_field_from_record(
        {
            "component_id": "variables/df1",
            "component_name": missing,
            "output_type": missing,
            "inferred_output_type": "string",
        }
    )
    untyped = cja._derived_field_from_record({"component_id": "df2", "output_type": missing})
    calc = cja._calc_metric_from_record({"metric_id": "cm1", "metric_name": missing})
    segment = cja._segment_from_record({"segment_id": "s1", "segment_name": missing})

    assert (component.name, component.data_type) == ("Title", None)
    assert (derived.name, derived.data_type) == ("variables/df1", "string")
    assert untyped.data_type is None
    impl = cja.adapt(
        {
            "metadata": {"Data View ID": "dv1", "Data View Name": missing},
            "metrics": [],
            "dimensions": [],
        }
    )
    assert impl.instance_name == "dv1"
    assert calc.name == "cm1"
    assert segment.name == "s1"


def test_components_with_only_scalar_tags_count_as_untagged_for_gov_005():
    from sdr_grader.rules.checks.governance import check_missing_tags
    from sdr_grader.rules.engine import RuleContext

    impl = adapt(
        {
            "metadata": {"Data View ID": "dv_x"},
            "metrics": [
                {"id": f"metrics/m{i}", "name": f"M{i}", "tags": "[null, 7, false]"}
                for i in range(3)
            ],
            "dimensions": [{"id": "variables/d1", "name": "D1", "tags": ["governed"]}],
        }
    )
    ctx = RuleContext(
        rule_id="GOV-005",
        rule_name="Missing tags",
        severity="medium",
        category="governance",
        platforms=["cja"],
        params={"threshold": 0.5},
    )

    findings = check_missing_tags(impl, ctx)

    assert [finding.id for finding in findings] == ["GOV-005"]
    assert "3 of 4 components" in str(findings[0].body)


def test_segment_nesting_depth_counts_containers_like_the_aa_adapter(
    messy_impl: Implementation,
) -> None:
    from sdr_grader.adapters.aa import _analyze_segment_definition

    for segment in messy_impl.segments:
        assert segment.nesting_depth == _analyze_segment_definition(segment.definition)[0], (
            segment.id
        )


@pytest.mark.parametrize(
    ("definition", "expected"),
    [
        (
            {
                "func": "segment",
                "container": {"func": "container", "context": "hits", "pred": {"func": "streq"}},
            },
            1,
        ),
        (
            {
                "func": "container",
                "context": "visitors",
                "pred": {
                    "func": "sequence",
                    "stream": [
                        {"func": "container", "context": "visits", "pred": {"func": "streq"}},
                        {"func": "container", "context": "visits", "pred": {"func": "streq"}},
                    ],
                },
            },
            2,
        ),
        (
            {
                "func": "segment",
                "pred": {"func": "and", "preds": [{"func": "streq"}, {"func": "streq"}]},
            },
            0,
        ),
        ({"func": "container", "pred": {"func": "streq"}}, 0),
    ],
    ids=["one-container", "sequence-steps", "no-container", "container-without-context"],
)
def test_segment_nesting_depth_ignores_predicate_and_step_levels(definition, expected) -> None:
    segment = _segment_from_record(
        {"segment_id": "s1", "nesting_depth": 7, "definition_json": json.dumps(definition)}
    )

    assert segment.nesting_depth == expected


def test_segment_without_definition_keeps_the_exported_nesting_depth() -> None:
    assert _segment_from_record({"segment_id": "s1", "nesting_depth": 4}).nesting_depth == 4
    assert (
        _segment_from_record(
            {"segment_id": "s1", "nesting_depth": 4, "definition_json": "{}"}
        ).nesting_depth
        == 4
    )


def test_cja_schema_path_reaches_platform_specific() -> None:
    # default_labels_unrenamed reads this documented platform_specific key.
    record = {"id": "variables/a", "name": "A", "schemaPath": "web.webPageDetails.name"}
    impl = adapt({"metadata": {"data_view_id": "dv"}, "dimensions": [record], "metrics": []})
    assert impl.dimensions[0].platform_specific["schemaPath"] == "web.webPageDetails.name"


def _with_model(name, model):
    return {"func": "metric", "name": name, "allocation-model": model}


_LAST_TOUCH = {
    "func": "allocation-lastTouch",
    "expiration": {"func": "allocation-container", "context": "visitors"},
    "lookbackExpiration": {
        "func": "allocation-lookbackPeriod",
        "granularity": "day",
        "numPeriods": 30,
    },
}


@pytest.mark.parametrize(
    ("models", "expected"),
    [
        ([_LAST_TOUCH], ("lastTouch", "visitors, 30 day lookback")),
        ([{"func": "allocation-instance"}], ("instance", None)),
        (
            [{"func": "allocation-participation", "context": "sessions"}],
            ("participation", "sessions"),
        ),
        (
            [_LAST_TOUCH, {"func": "allocation-instance"}, _LAST_TOUCH],
            ("lastTouch; instance", "visitors, 30 day lookback"),
        ),
        ([{"func": ["x"]}, "lastTouch", None, {}], (None, None)),
        (
            [{"func": "linear", "expiration": 7, "lookbackExpiration": {"numPeriods": True}}],
            ("linear", None),
        ),
    ],
)
def test_attribution_is_read_from_each_metric_of_the_formula(models, expected):
    metrics = [_with_model(f"metrics/m{i}", model) for i, model in enumerate(models)]
    formula = {"func": "calc-metric", "formula": {"func": "row-sum", "cols": metrics}}
    assert cja_adapter._extract_attribution(formula) == expected


def test_attribution_keys_of_the_formula_come_first():
    formula = {"attribution": "linear", "col1": _with_model("metrics/a", _LAST_TOUCH)}
    assert cja_adapter._extract_attribution(formula) == ("linear", None)


def test_attribution_rules_read_the_model_of_a_real_export():
    """ATTR-001 and ATTR-002 saw every CJA metric as one without a model."""
    from sdr_grader.rules.checks.attribution import _looks_silent_last_touch

    def metric(model):
        record = {
            "metric_id": "cm_revenue",
            "definition_json": {
                "func": "calc-metric",
                "formula": _with_model("metrics/revenue", model),
            },
        }
        return cja_adapter._calc_metric_from_record(record)

    participation = metric({"func": "allocation-participation", "context": "sessions"})
    assert participation.attribution_model == "participation"
    assert not _looks_silent_last_touch(participation)
    assert _looks_silent_last_touch(metric(_LAST_TOUCH))
