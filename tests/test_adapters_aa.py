"""AA adapter tests."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from sdr_grader.adapters.aa import adapt
from sdr_grader.core.exceptions import InvalidSnapshotError
from sdr_grader.core.grader import grade
from sdr_grader.core.structure_limits import MAX_DEFINITION_NODES, MAX_STRUCTURE_DEPTH
from sdr_grader.input.detect import detect_platform
from sdr_grader.rules.rubric import load_rubric

FIXTURES = Path(__file__).parent / "fixtures"
STRICT_PACK = (
    Path(__file__).resolve().parent.parent / "src" / "sdr_grader" / "rules" / "packs" / "strict"
)


@pytest.fixture(scope="module")
def messy_aa():
    return json.loads((FIXTURES / "aa_snapshot_messy.json").read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def clean_aa():
    return json.loads((FIXTURES / "aa_snapshot_clean.json").read_text(encoding="utf-8"))


def test_detect_recognizes_aa_snapshot(messy_aa):
    assert detect_platform(messy_aa) == "aa"


def test_detect_recognizes_cja_snapshot():
    cja = json.loads((FIXTURES / "cja_snapshot_messy.json").read_text(encoding="utf-8"))
    assert detect_platform(cja) == "cja"


def test_aa_adapter_basic_shape(messy_aa):
    impl = adapt(messy_aa)
    assert impl.platform == "aa"
    assert impl.instance_id == "messy.prod"
    assert impl.instance_name == "Messy Production"
    assert impl.adapter_version == "1.0.0"
    assert impl.derived_fields == []  # CJA-only concept


def test_aa_adapter_treats_non_string_snapshot_timestamp_as_missing():
    snapshot = {
        "report_suite": {"rsid": "test"},
        "dimensions": [],
        "metrics": [],
        "captured_at": 7,
    }

    assert adapt(snapshot).snapshot_taken_at is None


def test_aa_adapter_rejects_snapshot_beyond_structure_depth_budget():
    nested = 0
    for _ in range(MAX_STRUCTURE_DEPTH):
        nested = {"child": nested}
    snapshot = {
        "report_suite": {"rsid": "test"},
        "dimensions": [],
        "metrics": [],
        "hostile": nested,
    }

    with pytest.raises(InvalidSnapshotError, match=r"AA snapshot.*depth"):
        adapt(snapshot)


def test_aa_adapter_combines_evars_and_props_into_dimensions(messy_aa):
    impl = adapt(messy_aa)
    evars = [d for d in impl.dimensions if d.id.startswith("variables/evar")]
    props = [d for d in impl.dimensions if d.id.startswith("variables/prop")]
    assert len(evars) == 40
    assert len(props) == 20
    # eVars carry their AA-specific allocation in platform_specific.extra.
    sample = next(d for d in evars if d.id == "variables/evar2")
    assert sample.platform_specific.get("extra", {}).get("allocation") == "most-recent"


def test_aa_adapter_lifts_classifications_to_tags(messy_aa):
    impl = adapt(messy_aa)
    evar1 = next(d for d in impl.dimensions if d.id == "variables/evar1")
    assert "Campaign Metadata" in evar1.tags


def test_aa_adapter_calc_metric_references(messy_aa):
    impl = adapt(messy_aa)
    cm = next(c for c in impl.calculated_metrics if c.id == "cm_conversion_rate")
    assert cm.references == ["metrics/orders", "metrics/visits"]
    assert cm.formula_text.startswith("divide(")


def test_aa_adapter_segment_nesting_depth_and_contexts(messy_aa):
    impl = adapt(messy_aa)
    nested = next(s for s in impl.segments if s.id == "s_returning")
    # Definition has a "visitors" container wrapping an `and` predicate whose
    # two args are sibling "visits" and "hits" containers (not stacked inside
    # each other) — 3 distinct contexts, but only 2 levels of container
    # nesting: visitors -> {visits, hits}.
    assert set(nested.container_types) == {"visitors", "visits", "hits"}
    assert nested.nesting_depth >= 2


def test_aa_adapter_dash_descriptions_normalize_to_none():
    snapshot = {
        "report_suite": {"rsid": "test"},
        "dimensions": [{"id": "variables/evar1", "name": "X", "description": "-"}],
        "metrics": [],
    }
    impl = adapt(snapshot)
    assert impl.dimensions[0].description is None


def test_aa_adapter_rejects_snapshot_without_report_suite():
    with pytest.raises(InvalidSnapshotError, match="report_suite"):
        adapt({"dimensions": [], "metrics": []})


def test_aa_adapter_rejects_snapshot_without_rsid():
    with pytest.raises(InvalidSnapshotError, match="rsid"):
        adapt({"report_suite": {}, "dimensions": [], "metrics": []})


@pytest.mark.parametrize(
    ("collection", "record", "expected"),
    [
        ("dimensions", {"name": "PRIVATE-AA-VALUE", "secret": "\x1bPRIVATE"}, "missing"),
        ("metrics", "PRIVATE-AA-VALUE", "got str"),
        ("calculated_metrics", {"name": "PRIVATE-AA-VALUE"}, "missing"),
        ("segments", {"name": "PRIVATE-AA-VALUE"}, "missing"),
    ],
)
def test_aa_adapter_record_errors_are_structural(collection: str, record, expected: str) -> None:
    snapshot = {
        "report_suite": {"rsid": "rs1"},
        "dimensions": [],
        "metrics": [],
        collection: [record],
    }

    with pytest.raises(InvalidSnapshotError) as raised:
        adapt(snapshot)

    message = str(raised.value)
    assert f"AA {collection}[0]" in message
    assert expected in message
    assert "PRIVATE-AA-VALUE" not in message
    assert "\x1b" not in message


def test_aa_clean_grades_better_than_aa_messy(messy_aa, clean_aa):
    rubric = load_rubric(STRICT_PACK)
    messy_pct = grade(adapt(messy_aa), rubric).overall_pct
    clean_pct = grade(adapt(clean_aa), rubric).overall_pct
    assert clean_pct > messy_pct


def test_aa_messy_grade_uses_only_platform_applicable_rules(messy_aa):
    report = grade(adapt(messy_aa), load_rubric(STRICT_PACK))

    assert (report.overall_pct, report.grade) == (55, "F")
    assert "scores 21 rules across 6 active categories" in report.methodology.paragraphs[0]
    assert {"ATTR-004", "SCH-007", "SCH-008", "SCH-009"}.isdisjoint(
        finding.id for finding in report.findings
    )


def test_missing_dimensions_key_raises():
    snap = {"report_suite": {"rsid": "rs1"}, "metrics": []}
    with pytest.raises(InvalidSnapshotError, match="dimensions"):
        adapt(snap)


@pytest.mark.parametrize("encoded", [False, True], ids=["native", "json-encoded"])
@pytest.mark.parametrize(
    ("values", "expected"),
    [
        (["marketing", "web"], ["marketing", "web"]),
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
def test_tag_lists_normalize_api_objects_and_scalars(values, expected, encoded):
    from sdr_grader.adapters.aa import _component_from_record

    raw = json.dumps(values) if encoded else values
    component = _component_from_record({"id": "evar1", "tags": raw}, "dimension", {})
    assert component.tags == expected


def test_malformed_tag_string_falls_back_to_empty():
    from sdr_grader.adapters.aa import _component_from_record

    component = _component_from_record({"id": "evar1", "tags": "not-json-{["}, "dimension", {})
    assert component.tags == []


def test_non_iterable_tags_become_empty():
    from sdr_grader.adapters.aa import _component_from_record

    comp = _component_from_record({"id": "evar1", "tags": 7}, "dimension", {})
    assert comp.tags == []


def test_non_numeric_complexity_defaults_to_zero():
    from sdr_grader.adapters.aa import _calc_from_record

    calc = _calc_from_record({"id": "cm1", "complexity_score": "N/A"})
    assert calc.complexity_score == 0.0


def test_single_container_segment_depth_is_one():
    from sdr_grader.adapters.aa import _walk_segment_definition

    definition = {
        "func": "segment",
        "version": [1, 0, 0],
        "container": {
            "func": "container",
            "context": "visits",
            "pred": {
                "func": "streq",
                "str": "Home",
                "val": {"func": "attr", "name": "variables/page"},
            },
        },
    }
    depth, contexts = _walk_segment_definition(definition)
    assert depth == 1
    assert contexts == ["visits"]


def test_nested_containers_count_only_containers():
    from sdr_grader.adapters.aa import _walk_segment_definition

    inner = {
        "func": "container",
        "context": "hits",
        "pred": {"func": "exists", "val": {"func": "attr", "name": "variables/evar1"}},
    }
    outer = {"func": "container", "context": "visits", "pred": {"func": "without", "arg": inner}}
    depth, contexts = _walk_segment_definition({"func": "segment", "container": outer})
    assert depth == 2
    assert contexts == ["visits", "hits"]


@pytest.mark.parametrize("key", ["calculated_metrics", "segments"])
@pytest.mark.parametrize("bad_value", [7, "not-a-list", {"id": "x"}, True])
def test_non_list_optional_sections_raise(key, bad_value):
    """A present-but-non-list calculated_metrics/segments value is a malformed
    export, not an empty one — reject it instead of crashing (fuzz regression:
    replace_truthy_int on the top-level key hit a bare TypeError)."""
    snap = {"report_suite": {"rsid": "rs1"}, "dimensions": [], "metrics": [], key: bad_value}
    with pytest.raises(InvalidSnapshotError, match=key):
        adapt(snap)


@pytest.mark.parametrize("key", ["calculated_metrics", "segments"])
def test_null_or_missing_optional_sections_stay_empty(key):
    missing = {"report_suite": {"rsid": "rs1"}, "dimensions": [], "metrics": []}
    null = {**missing, key: None}
    for snap in (missing, null):
        impl = adapt(snap)
        assert getattr(impl, key) == []


def test_formula_text_renders_nested_formulas_readably():
    snapshot = {
        "report_suite": {"rsid": "test"},
        "dimensions": [],
        "metrics": [],
        "calculated_metrics": [
            {
                "id": "cm_nested",
                "name": "Nested",
                "definition": {
                    "formula": {
                        "func": "divide",
                        "args": [
                            {"func": "add", "args": ["metrics/orders", "metrics/units"]},
                            "metrics/visits",
                        ],
                    }
                },
            }
        ],
    }
    impl = adapt(snapshot)
    cm = impl.calculated_metrics[0]
    assert cm.formula_text == "divide(add(metrics/orders, metrics/units), metrics/visits)"
    assert "{" not in cm.formula_text  # no Python repr leaking to users


# ---------------------------------------------------------------------------
# Wrong-typed optional timestamps (visualizer parity): a non-string
# created/modified is missing, not a value worth fabricating. Owner needs no
# equivalent guard — its owner_id path is already cast. Mirrored from
# sdr-visualizer.
# ---------------------------------------------------------------------------


def test_component_non_string_timestamps_become_none():
    from sdr_grader.adapters.aa import _component_from_record

    comp = _component_from_record(
        {"id": "evar1", "created": 1735689600, "modified": 1735776000}, "dimension", {}
    )
    assert comp.created_at is None
    assert comp.modified_at is None


def test_calc_metric_non_string_timestamps_become_none():
    from sdr_grader.adapters.aa import _calc_from_record

    calc = _calc_from_record({"id": "cm1", "created": 1735689600, "modified": 1735776000})
    assert calc.created_at is None
    assert calc.modified_at is None


def test_segment_non_string_timestamps_become_none():
    from sdr_grader.adapters.aa import _segment_from_record

    seg = _segment_from_record({"id": "s1", "created": 1735689600, "modified": 1735776000})
    assert seg.created_at is None
    assert seg.modified_at is None


def test_classification_without_name_or_id_is_skipped():
    from sdr_grader.adapters.aa import _index_classifications

    idx = _index_classifications(
        [
            {"parent": "variables/evar1"},
            {"parent": "variables/evar1", "name": "Campaign"},
        ]
    )
    assert idx == {"variables/evar1": ["Campaign"]}


# ---------------------------------------------------------------------------
# Q5 (1.0.0): generator-version compatibility warning helper. Warn-only,
# never refuse. Mirrors the sdr-visualizer originals.
# ---------------------------------------------------------------------------


def test_newer_generator_version_warns():
    from sdr_grader.adapters.aa import (
        TESTED_THROUGH_GENERATOR_VERSION,
        generator_version_warning,
    )

    msg = generator_version_warning("99.0.0")
    assert msg is not None
    assert TESTED_THROUGH_GENERATOR_VERSION in msg
    assert "99.0.0" in msg


def test_equal_older_or_unparseable_versions_do_not_warn():
    from sdr_grader.adapters.aa import (
        TESTED_THROUGH_GENERATOR_VERSION,
        generator_version_warning,
    )

    assert generator_version_warning(TESTED_THROUGH_GENERATOR_VERSION) is None
    assert generator_version_warning("0.0.1") is None
    assert generator_version_warning("unknown") is None
    assert generator_version_warning("") is None
    assert generator_version_warning("3.5.x") is None


def test_tuple_length_mismatch_versions_compare_correctly():
    from sdr_grader.adapters.aa import generator_version_warning

    assert generator_version_warning("1.30") is not None
    assert generator_version_warning("1.29") is None
    assert generator_version_warning("1.28") is None
    assert generator_version_warning("1.27") is None


# ---------------------------------------------------------------------------
# Deterministic normalization and validation characterization
# ---------------------------------------------------------------------------


def _minimal_snapshot(**overrides):
    snapshot = {
        "report_suite": {"rsid": "rs1", "name": "Main suite"},
        "dimensions": [],
        "metrics": [],
    }
    snapshot.update(overrides)
    return snapshot


def test_report_suite_alias_and_snapshot_metadata_normalize():
    impl = adapt(
        {
            "reportSuite": {"RSID": "rs-alias", "name": "Alias suite"},
            "dimensions": [],
            "metrics": [],
            "captured": " 2026-07-18T12:00:00Z ",
            "tool_version": 7,
        },
        source="alias.json",
    )

    assert impl.instance_id == "rs-alias"
    assert impl.instance_name == "Alias suite"
    assert impl.snapshot_taken_at == "2026-07-18T12:00:00Z"
    assert impl.adapter_version == "7"
    assert impl.snapshot_source == "alias.json"


def test_aa_rejects_non_object_top_level_and_report_suite():
    with pytest.raises(InvalidSnapshotError, match="top-level JSON object, got list"):
        adapt([])  # type: ignore[arg-type]

    with pytest.raises(InvalidSnapshotError, match="report_suite.*object.*str"):
        adapt(_minimal_snapshot(report_suite="rs1"))


@pytest.mark.parametrize("key", ["dimensions", "metrics"])
def test_required_collections_reject_wrong_types(key):
    with pytest.raises(InvalidSnapshotError, match=rf"'{key}'.*list.*dict"):
        adapt(_minimal_snapshot(**{key: {}}))


@pytest.mark.parametrize(
    ("record", "message"),
    [
        (7, "expected dimension record to be an object, got int"),
        ({"name": "No ID"}, "dimension record is missing 'id'"),
    ],
)
def test_dimension_records_reject_invalid_shapes(record, message):
    with pytest.raises(InvalidSnapshotError, match=message):
        adapt(_minimal_snapshot(dimensions=[record]))


def test_classification_index_skips_invalid_entries_and_uses_id_fallback():
    from sdr_grader.adapters.aa import _index_classifications

    assert _index_classifications("not-a-list") == {}
    assert _index_classifications(
        [
            "not-an-object",
            {"name": "No parent"},
            {"parent": "variables/evar1", "id": "classifications/region"},
        ]
    ) == {"variables/evar1": ["classifications/region"]}


def test_formula_helpers_characterize_empty_scalar_and_recursive_shapes():
    from sdr_grader.adapters.aa import (
        _extract_aa_calc_refs,
        _stringify_formula,
    )

    assert _stringify_formula({}) == ""
    assert _stringify_formula({"func": "sum", "args": "metrics/orders"}) == ("sum(metrics/orders)")
    # Strings buried in an arbitrary nested list are walked but are not
    # promoted to references; only direct formula args carry reference meaning.
    assert _extract_aa_calc_refs(
        {
            "func": "add",
            "args": [
                ["metrics/orders", "variables/evar1", "not-a-reference"],
                {"func": "segment", "args": ["segments/buyers"]},
                "metrics/orders",
            ],
        }
    ) == ["segments/buyers", "metrics/orders"]


def test_segment_definition_references_are_normalized():
    raw = _minimal_snapshot(
        segments=[
            {
                "id": "segments/a",
                "name": "A",
                "definition": {
                    "func": "container",
                    "pred": {
                        "args": [
                            "segments/b",
                            "metrics/orders",
                            "not-a-reference",
                            "segments/b",
                        ]
                    },
                },
            }
        ]
    )

    assert adapt(raw).segments[0].references == [
        "segments/b",
        "metrics/orders",
    ]


def test_segments_that_name_each_other_by_segment_id_are_a_cycle():
    """aa_auto_sdr writes the saved segment inside another as `segment_id`."""
    from _rule_test_helpers import ctx
    from sdr_grader.rules.checks.segments import check_circular_segments

    impl = adapt(
        _minimal_snapshot(
            segments=[
                {
                    "id": ident,
                    "name": ident,
                    "definition": {
                        "func": "segment",
                        "container": {
                            "func": "container",
                            "context": "hits",
                            "pred": {"func": "segment", "segment_id": target},
                        },
                    },
                }
                for ident, target in (("s1", "s2"), ("s2", "s1"))
            ]
        )
    )
    assert [segment.references for segment in impl.segments] == [["s2"], ["s1"]]
    assert check_circular_segments(impl, ctx("SEG-004"))


@pytest.mark.parametrize(
    ("section", "record", "message"),
    [
        ("calculated_metrics", 7, "expected calculated metric to be an object"),
        ("calculated_metrics", {"name": "No ID"}, "calc metric missing 'id'"),
        ("segments", 7, "expected segment to be an object"),
        ("segments", {"name": "No ID"}, "segment missing 'id'"),
    ],
)
def test_optional_component_records_reject_invalid_shapes(section, record, message):
    with pytest.raises(InvalidSnapshotError, match=message):
        adapt(_minimal_snapshot(**{section: [record]}))


@pytest.mark.parametrize("section", ["calculated_metrics", "segments"])
def test_aa_definition_budget_is_enforced_before_recursive_summary(section):
    if section == "calculated_metrics":
        record = {
            "id": "cm1",
            "definition": {"formula": {"func": "add", "args": [0] * 10_000}},
        }
    else:
        record = {"id": "s1", "definition": {"children": [0] * 10_000}}

    with pytest.raises(InvalidSnapshotError, match="maximum of 10,000 nodes"):
        adapt(_minimal_snapshot(**{section: [record]}))


def test_governance_component_fields_and_malformed_tags_preserve_contract():
    snapshot = _minimal_snapshot(
        dimensions=[
            {
                "id": "variables/evar1",
                "description": 7,
                "polarity": " Positive ",
                "tags": "not-json",
                "owner_id": 42,
                "allocation": "most-recent",
            }
        ],
        metrics=[{"id": "metrics/orders", "polarity": "upward"}],
        calculated_metrics=[
            {
                "id": "cm1",
                "extra": {
                    "publishingStatus": {"published": False},
                    "shares": ["group-a", "group-b"],
                },
            }
        ],
        segments=[
            {
                "id": "s1",
                "extra": {
                    "publishingStatus": {"published": True},
                    "shares": [],
                },
            }
        ],
    )

    impl = adapt(snapshot)
    dimension = impl.dimensions[0]
    assert dimension.description is None
    assert dimension.polarity == "positive"
    assert dimension.tags == []
    assert dimension.owner == "42"
    assert dimension.platform_specific["allocation"] == "most-recent"
    assert impl.metrics[0].polarity is None
    assert (impl.calculated_metrics[0].approved, impl.calculated_metrics[0].shared_to_count) == (
        False,
        2,
    )
    assert (impl.segments[0].approved, impl.segments[0].shared_to_count) == (True, 0)


@pytest.mark.parametrize(
    "record",
    [
        {"id": "variables/evar1", "description": "\ud800"},
        {"id": "variables/evar1", "\udfff": "value"},
    ],
)
def test_aa_adapter_rejects_surrogate_values_and_mapping_keys(record):
    with pytest.raises(InvalidSnapshotError, match=r"AA snapshot.*surrogate"):
        adapt(_minimal_snapshot(dimensions=[record]))


def test_aa_embedded_tags_reject_resource_errors_and_decoded_surrogates(monkeypatch):
    from sdr_grader.adapters import aa

    with pytest.raises(InvalidSnapshotError, match="surrogate"):
        aa._parse_tag_list('["\\ud800"]')
    with pytest.raises(InvalidSnapshotError, match="surrogate"):
        aa._parse_tag_list('{"bad":"\\udfff"}')

    monkeypatch.setattr(
        aa.json,
        "loads",
        lambda _value, **_kwargs: (_ for _ in ()).throw(ValueError("integer limit")),
    )
    with pytest.raises(InvalidSnapshotError, match="JSON exceeds decoder limits"):
        aa._parse_tag_list('["value"]')


def test_aa_decoded_tag_node_budget_accepts_10000_and_rejects_10001():
    from sdr_grader.adapters.aa import _parse_tag_list

    _parse_tag_list(json.dumps([0] * (MAX_DEFINITION_NODES - 1)))

    with pytest.raises(InvalidSnapshotError, match=r"tag list.*10,000 nodes"):
        _parse_tag_list(json.dumps([0] * MAX_DEFINITION_NODES))


def test_aa_decoded_tag_depth_budget_accepts_100_and_rejects_101():
    from sdr_grader.adapters.aa import _parse_tag_list

    nested = "leaf"
    for _ in range(MAX_STRUCTURE_DEPTH):
        nested = [nested]
    _parse_tag_list(json.dumps(nested))

    nested = [nested]
    with pytest.raises(InvalidSnapshotError, match=r"tag list.*depth.*100"):
        _parse_tag_list(json.dumps(nested))


def test_aa_oversized_wrong_shaped_decoded_tags_are_rejected():
    from sdr_grader.adapters.aa import _parse_tag_list

    oversized_object = json.dumps({"values": [0] * (MAX_DEFINITION_NODES - 1)})

    with pytest.raises(InvalidSnapshotError, match=r"tag list.*10,000 nodes"):
        _parse_tag_list(oversized_object)


@pytest.mark.parametrize(
    ("value", "expected"),
    [(True, 0.0), (3, 3.0), (float("inf"), 0.0), (" 2.5 ", 2.5)],
)
def test_numeric_coercion_accepts_only_finite_non_boolean_values(value, expected):
    from sdr_grader.adapters.aa import _safe_float

    assert _safe_float(value) == expected


def test_cja_snapshot_forced_through_aa_keeps_platform_validation_failure():
    cja = json.loads((FIXTURES / "cja_snapshot_clean.json").read_text(encoding="utf-8"))

    with pytest.raises(InvalidSnapshotError, match="not an AA snapshot"):
        adapt(cja)


@pytest.mark.parametrize(
    "primary,secondary,expected",
    [
        (None, None, None),
        ("", "last-touch", "last-touch"),
        ("first-touch", "last-touch", "first-touch"),
        (None, "last-touch", "last-touch"),
    ],
)
def test_attribution_aliases_preserve_supported_evidence(primary, secondary, expected):
    snapshot = json.loads((FIXTURES / "aa_snapshot_messy.json").read_text())
    snapshot["calculated_metrics"][0].update(attribution=primary, attribution_model=secondary)
    impl = adapt(snapshot)
    assert impl.calculated_metrics[0].attribution_model == expected
    grade(impl, load_rubric(STRICT_PACK))


def test_oversized_integer_numeric_field_uses_default_aa():
    snap = json.loads((FIXTURES / "aa_snapshot_messy.json").read_text(encoding="utf-8"))
    snap["calculated_metrics"][0]["complexity_score"] = "N/A"
    expected = adapt(snap).calculated_metrics[0].complexity_score
    snap["calculated_metrics"][0]["complexity_score"] = 10**400
    assert adapt(snap).calculated_metrics[0].complexity_score == expected


@pytest.mark.parametrize("allocation", [{"type": "linear"}, ["linear"], 7, True])
def test_calc_metric_allocation_must_be_string_or_null(allocation):
    snapshot = _minimal_snapshot(calculated_metrics=[{"id": "cm1", "allocation": allocation}])

    with pytest.raises(
        InvalidSnapshotError, match="^calculated metric allocation must be a string or null$"
    ):
        adapt(snapshot, source="allocation.json")


@pytest.mark.parametrize("allocation", ["linear", None])
def test_calc_metric_string_or_null_allocation_is_kept(allocation):
    snapshot = _minimal_snapshot(calculated_metrics=[{"id": "cm1", "allocation": allocation}])

    impl = adapt(snapshot, source="allocation.json")

    assert impl.calculated_metrics[0].allocation == allocation


@pytest.mark.parametrize("missing", [float("nan"), float("inf")])
def test_non_finite_names_and_types_count_as_missing(missing):
    from sdr_grader.adapters.aa import (
        _calc_from_record,
        _component_from_record,
        _segment_from_record,
    )

    component = _component_from_record(
        {"id": "evar1", "name": missing, "type": missing, "owner_id": missing}, "dimension", {}
    )
    calc = _calc_from_record({"id": "cm1", "name": missing, "owner_id": missing})
    segment = _segment_from_record({"id": "s1", "name": missing, "owner_id": missing})
    impl = adapt(
        _minimal_snapshot(report_suite={"rsid": "rs1", "name": missing}), source="nan.json"
    )

    assert (component.name, component.data_type) == ("evar1", None)
    assert calc.name == "cm1"
    assert segment.name == "s1"
    assert (component.owner, calc.owner, segment.owner) == (None, None, None)
    assert impl.instance_name == "rs1"


@pytest.mark.parametrize(
    ("fetch_status", "expected"),
    [
        (None, []),
        ({}, []),
        ("degraded", []),
        ({"classifications": {"status": "healthy", "expansion_level": None}}, []),
        (
            {
                "virtual_report_suites": {"status": "partial", "expansion_level": "basic"},
                "classifications": {"status": "degraded", "expansion_level": None},
            },
            [
                "aa_auto_sdr reported the classifications fetch as degraded; classification "
                "tags may be missing, so findings about untagged dimensions can be overstated",
                "aa_auto_sdr reported the virtual_report_suites fetch as partial; the snapshot "
                "may be missing virtual_report_suites data",
            ],
        ),
        (
            {
                "\x1b]8;;x\x07family": {"status": "degraded"},
                "classifications": {"status": "\x1b[31m"},
            },
            [
                "aa_auto_sdr reported a component fetch that was not healthy; "
                "the snapshot may be incomplete",
            ],
        ),
        ({"classifications": "degraded", "virtual_report_suites": {"status": 3}}, []),
    ],
    ids=[
        "absent",
        "empty",
        "not-a-mapping",
        "healthy",
        "degraded-and-partial",
        "unknown-values",
        "malformed",
    ],
)
def test_fetch_status_warnings_name_only_known_families(fetch_status, expected):
    from sdr_grader.adapters.aa import fetch_status_warnings

    snapshot = (
        _minimal_snapshot()
        if fetch_status is None
        else _minimal_snapshot(fetch_status=fetch_status)
    )

    assert fetch_status_warnings(snapshot) == expected


@pytest.mark.parametrize(
    ("component_id", "builtin"),
    [
        ("variables/evar1", False),
        ("variables/eVar75", False),
        ("variables/evar12.merchandising", False),
        ("variables/prop4", False),
        ("variables/listvariable2", False),
        ("variables/hier3", False),
        # Adobe makes these for every enabled prop and list variable.
        ("variables/entryprop4", False),
        ("variables/exitprop4", False),
        ("variables/entrylistvariable2", False),
        ("variables/exitlistvariable2", False),
        # Numbered IDs that are Adobe's own and not custom slots.
        ("variables/pageeventvar2", True),
        ("variables/ipaddress1", True),
        ("variables/latlon3", True),
        ("variables/entrypage", True),
        ("variables/evar12x", True),
        ("variables/page", True),
        ("variables/eventlist", True),
        ("variables/proposition", True),
        ("variables/daterangeday", True),
    ],
)
def test_aa_adapter_marks_built_in_dimensions(messy_aa, component_id, builtin):
    snapshot = json.loads(json.dumps(messy_aa))
    snapshot["dimensions"] = [{"id": component_id, "name": "A"}]
    assert adapt(snapshot).dimensions[0].platform_specific["aa_builtin"] is builtin


@pytest.mark.parametrize(
    ("component_id", "builtin"),
    [
        ("metrics/event3", False),
        ("metrics/event1000", False),
        # Adobe makes an instances metric for every enabled eVar.
        ("metrics/evar12instances", False),
        ("metrics/pageviews", True),
        ("metrics/latlon1instances", True),
        ("metrics/videoprogress25", True),
        ("metrics/firsttouchchannel.3", True),
    ],
)
def test_aa_adapter_marks_built_in_metrics(messy_aa, component_id, builtin):
    snapshot = json.loads(json.dumps(messy_aa))
    snapshot["metrics"] = [{"id": component_id, "name": "A"}]
    assert adapt(snapshot).metrics[0].platform_specific["aa_builtin"] is builtin


def test_aa_adapter_built_in_mark_ignores_a_key_of_that_name_in_the_snapshot(messy_aa):
    snapshot = json.loads(json.dumps(messy_aa))
    snapshot["dimensions"] = [{"id": "variables/evar1", "name": "A", "aa_builtin": True}]
    assert adapt(snapshot).dimensions[0].platform_specific["aa_builtin"] is False
