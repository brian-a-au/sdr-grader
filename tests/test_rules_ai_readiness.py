"""Direct-call tests for the ai-readiness checks (AIR-004..AIR-007, AIR-009)."""

from __future__ import annotations

import time

import pytest

from _rule_test_helpers import calc, component, ctx, impl, segment
from sdr_grader.rules.registry import _import_all_checks, get_check

_import_all_checks()

PLATFORMS = ["aa", "cja"]


def _dims(pairs):
    """Dimensions from (name, description) pairs."""
    return [
        component(i, comp_type="dimension", cid=f"variables/d{i}", name=name, description=desc)
        for i, (name, desc) in enumerate(pairs, start=1)
    ]


def _run(check, implementation, **params):
    return get_check(check)(implementation, ctx("AIR-T", category="description_quality", **params))


def _items(finding):
    return next(block.items for block in finding.body if block.kind == "components")


GOOD = "Net revenue after returns and discounts"


# ---------------------------------------------------------------------------
# description_echoes_name
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("platform", PLATFORMS)
def test_echo_fires_and_lists_only_echoing_components(platform):
    implementation = impl(
        platform=platform,
        dimensions=_dims(
            [
                ("Page Name", "page name"),
                ("Page Name", "The Page_Name value."),
                ("Page Name", "Name of the page the hit fired on"),
                ("Page Name", "..."),
            ]
        ),
    )
    findings = _run("description_echoes_name", implementation, threshold=0.2)
    assert len(findings) == 1
    assert _items(findings[0]) == ["variables/d1  Page Name", "variables/d2  Page Name"]


@pytest.mark.parametrize("platform", PLATFORMS)
def test_echo_is_silent_at_exactly_the_threshold(platform):
    implementation = impl(
        platform=platform, dimensions=_dims([("Orders", "Orders"), ("Revenue", GOOD)])
    )
    assert _run("description_echoes_name", implementation, threshold=0.5) == []
    assert len(_run("description_echoes_name", implementation, threshold=0.49)) == 1


def test_echo_leaves_missing_descriptions_out_of_the_denominator():
    # 1 echo of 2 described = 50%; the three undescribed do not dilute it.
    pairs = [("Orders", "orders"), ("Revenue", GOOD), ("A", None), ("B", "   "), ("C", None)]
    implementation = impl(dimensions=_dims(pairs))
    assert len(_run("description_echoes_name", implementation, threshold=0.4)) == 1


def test_echo_uses_configured_filler_words_and_targets():
    implementation = impl(dimensions=_dims([("Orders", "Total orders")]))
    assert _run("description_echoes_name", implementation, threshold=0.0) == []
    assert (
        len(_run("description_echoes_name", implementation, threshold=0.0, filler_words=["total"]))
        == 1
    )
    assert (
        _run(
            "description_echoes_name",
            implementation,
            threshold=0.0,
            filler_words=["total"],
            targets=["metrics"],
        )
        == []
    )


def test_echo_covers_segments_and_calculated_metrics_by_default():
    implementation = impl(
        segments=[segment("s1", description="S1")],
        calc=[calc("cm1", name="Conversion Rate", description="conversion rate")],
    )
    findings = _run("description_echoes_name", implementation, threshold=0.0)
    assert _items(findings[0]) == ["cm1  Conversion Rate", "s1  s1"]


def test_echo_compares_non_ascii_names_by_their_letters():
    implementation = impl(dimensions=_dims([("収益", "収益"), ("収益", "売上")]))
    findings = _run("description_echoes_name", implementation, threshold=0.0)
    assert _items(findings[0]) == ["variables/d1  収益"]


# ---------------------------------------------------------------------------
# placeholder_descriptions
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("platform", PLATFORMS)
def test_placeholder_fires_on_listed_values_only(platform):
    pairs = [
        ("A", "TBD"),
        ("B", " n/a "),
        ("C", "-"),
        ("D", "Test"),
        ("E", "T.B.D."),
        ("F", "Tested checkout step"),
        ("G", GOOD),
    ]
    implementation = impl(platform=platform, dimensions=_dims(pairs))
    findings = _run("placeholder_descriptions", implementation, threshold=0.1)
    assert len(findings) == 1
    assert _items(findings[0]) == [f"variables/d{i}  {name}" for i, name in enumerate("ABCDE", 1)]


def test_placeholder_is_silent_at_exactly_the_threshold():
    implementation = impl(dimensions=_dims([("A", "todo"), ("B", GOOD)]))
    assert _run("placeholder_descriptions", implementation, threshold=0.5) == []
    assert len(_run("placeholder_descriptions", implementation, threshold=0.49)) == 1


def test_placeholder_list_is_a_param():
    implementation = impl(dimensions=_dims([("A", "TBD"), ("B", "fill me in")]))
    findings = _run(
        "placeholder_descriptions", implementation, threshold=0.0, placeholders=["Fill me in"]
    )
    assert _items(findings[0]) == ["variables/d2  B"]


def test_placeholder_punctuation_only_description_needs_a_listed_value():
    implementation = impl(dimensions=_dims([("A", "..."), ("B", "?")]))
    findings = _run("placeholder_descriptions", implementation, threshold=0.0)
    assert _items(findings[0]) == ["variables/d2  B"]


# ---------------------------------------------------------------------------
# thin_descriptions
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("platform", PLATFORMS)
def test_thin_fires_on_short_or_few_word_descriptions(platform):
    pairs = [
        ("A", "Revenue"),
        ("B", "..."),
        ("C", "Supercalifragilisticexpialidocious identifier"),
        ("D", "a b c d"),
        ("E", GOOD),
    ]
    implementation = impl(platform=platform, dimensions=_dims(pairs))
    findings = _run("thin_descriptions", implementation, threshold=0.3)
    assert len(findings) == 1
    assert _items(findings[0]) == [f"variables/d{i}  {name}" for i, name in enumerate("ABCD", 1)]


def test_thin_is_silent_at_exactly_the_threshold_and_reads_its_limits():
    implementation = impl(dimensions=_dims([("A", "Revenue"), ("B", GOOD)]))
    assert _run("thin_descriptions", implementation, threshold=0.5) == []
    assert len(_run("thin_descriptions", implementation, threshold=0.49)) == 1
    assert _run("thin_descriptions", implementation, threshold=0.0, min_chars=1, min_words=1) == []


@pytest.mark.parametrize(
    "check", ["description_echoes_name", "placeholder_descriptions", "thin_descriptions"]
)
@pytest.mark.parametrize("platform", PLATFORMS)
def test_description_checks_are_silent_without_described_components(check, platform):
    assert _run(check, impl(platform=platform), threshold=0.0) == []
    undescribed = impl(platform=platform, dimensions=_dims([("A", None), ("B", "  ")]))
    assert _run(check, undescribed, threshold=0.0) == []


# ---------------------------------------------------------------------------
# default_labels_unrenamed
# ---------------------------------------------------------------------------


def _named(names, *, prefix="variables/d"):
    return [
        component(i, comp_type="dimension", cid=f"{prefix}{i}", name=name)
        for i, name in enumerate(names, start=1)
    ]


def _cja_dim(cid, name, schema_path="unset"):
    dim = component(1, comp_type="dimension", cid=cid, name=name)
    if schema_path != "unset":
        dim.platform_specific["schemaPath"] = schema_path
    return dim


def test_default_labels_aa_matches_default_variants_only():
    defaults = [
        # The labels Adobe gives an enabled, unrenamed eVar, prop and event.
        "Custom Conversion 12", "Custom Insight 3", "Custom Event 7", "custom insight 75",
        # Adobe names a prop's entry and exit dimensions and an eVar's
        # instances metric after the parent, so they carry its default label.
        "Entry Custom Insight 3", "Exit Custom Insight 3", "Custom Conversion 12 Instances",
        # Slot names people type.
        "eVar 12", "evar12", "Custom eVar 3", "prop4", "event7", "List Var 2", " eVar 5 ",
    ]  # fmt: skip
    renamed = [
        "Event Registration", "eVar 12 - Campaign", "Proposal 4", "Internal Search Term",
        # A real word followed by a number is a chosen name, not a slot.
        "Event 2024", "Prop 65", "Event 7", "Prop 4", "Custom Conversion Rate",
        "Custom Insight", "Custom 5", "Entry Custom Conversion 12", "Custom Insight 3 Instances",
        "Custom Event 7 Instances", "Entry Page",
    ]  # fmt: skip
    implementation = impl(platform="aa", dimensions=_named(defaults + renamed))
    findings = _run("default_labels_unrenamed", implementation, threshold=0.2)
    assert len(findings) == 1
    assert _items(findings[0]) == sorted(
        f"variables/d{i}  {name}" for i, name in enumerate(defaults, start=1)
    )


def test_default_labels_aa_patterns_are_a_param():
    implementation = impl(platform="aa", dimensions=_named(["eVar 1", "Slot 9"]))
    findings = _run(
        "default_labels_unrenamed", implementation, threshold=0.0,
        aa_default_label_patterns=[r"slot \d+"],
    )  # fmt: skip
    assert _items(findings[0]) == ["variables/d2  Slot 9"]


def test_default_labels_cja_matches_the_id_or_the_schema_path_tail_only():
    dims = [
        _cja_dim("variables/evar2", "variables/evar2"),
        _cja_dim("variables/a3", "Value", "web.webPageDetails.pageViews.value"),
        _cja_dim("variables/a4", " pageViews ", "web/webPageDetails/pageViews"),
        # A chosen name that resembles the field or the ID is not a default label.
        _cja_dim("variables/a5", "Order Status", "_tenant.orderStatus"),
        _cja_dim("variables/a6", "Tracking Code", "marketing.trackingCode"),
        _cja_dim("metrics/orders", "Orders"),
        _cja_dim("variables/evar1", "evar1"),
        _cja_dim("variables/a9", "page_views", "web.webPageDetails.pageViews"),
    ]
    findings = _run("default_labels_unrenamed", impl(dimensions=dims), threshold=0.3)
    assert len(findings) == 1
    assert _items(findings[0]) == [
        "variables/a3  Value",
        "variables/a4   pageViews ",
        "variables/evar2  variables/evar2",
    ]


@pytest.mark.parametrize("schema_path", [None, 7, "", "...", ["a", "b"]])
def test_default_labels_cja_ignores_unusable_schema_paths(schema_path):
    dims = [_cja_dim("variables/a1", "Orders", schema_path)]
    assert _run("default_labels_unrenamed", impl(dimensions=dims), threshold=0.0) == []


def test_default_labels_keeps_platform_rules_apart():
    aa_style = _named(["eVar 1"], prefix="variables/x")
    assert _run("default_labels_unrenamed", impl(dimensions=aa_style), threshold=0.0) == []
    cja_style = [_cja_dim("variables/evar1", "lookup", "a.lookup")]
    assert (
        _run("default_labels_unrenamed", impl(platform="aa", dimensions=cja_style), threshold=0.0)
        == []
    )


@pytest.mark.parametrize("platform", PLATFORMS)
def test_default_labels_threshold_targets_and_empty_implementation(platform):
    names = ["eVar 1", "Orders"] if platform == "aa" else ["variables/d1", "Orders"]
    implementation = impl(platform=platform, dimensions=_named(names))
    assert _run("default_labels_unrenamed", implementation, threshold=0.5) == []
    assert len(_run("default_labels_unrenamed", implementation, threshold=0.49)) == 1
    assert (
        _run("default_labels_unrenamed", implementation, threshold=0.0, targets=["metrics"]) == []
    )
    assert _run("default_labels_unrenamed", impl(platform=platform), threshold=0.0) == []


# ---------------------------------------------------------------------------
# cross_kind_name_collisions
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("platform", PLATFORMS)
def test_cross_kind_collision_between_dimension_metric_and_calculated_metric(platform):
    implementation = impl(
        platform=platform,
        dimensions=_named(["Orders", "Channel"]),
        metrics=[component(1, name="orders", cid="metrics/m1"), component(2, name="Revenue")],
        calc=[calc("cm1", name="ORDERS!"), calc("cm2", name="Margin")],
    )
    findings = _run("cross_kind_name_collisions", implementation, threshold=0.4)
    assert len(findings) == 1
    assert _items(findings[0]) == [
        "'orders' dimensions: variables/d1 (Orders); metrics: cm1 (ORDERS!), metrics/m1 (orders)"
    ]
    assert _run("cross_kind_name_collisions", implementation, threshold=0.5) == []


def test_cross_kind_counts_derived_fields_as_dimensions():
    implementation = impl(
        derived=[component(1, comp_type="derived_field", cid="df1", name="Orders")],
        metrics=[component(1, name="Orders", cid="metrics/m1")],
    )
    findings = _run("cross_kind_name_collisions", implementation, threshold=0.0)
    assert _items(findings[0]) == [
        "'orders' dimensions: df1 (Orders); metrics: metrics/m1 (Orders)"
    ]


def test_cross_kind_ignores_same_kind_duplicates_and_empty_keys():
    same_kind = impl(dimensions=_named(["Orders", "Orders"]))
    assert _run("cross_kind_name_collisions", same_kind, threshold=0.0) == []
    punctuation = impl(
        dimensions=_named(["--"]), metrics=[component(1, name="!!", cid="metrics/m1")]
    )
    assert _run("cross_kind_name_collisions", punctuation, threshold=0.0) == []
    assert _run("cross_kind_name_collisions", impl(), threshold=0.0) == []


def test_cross_kind_keeps_distinct_non_ascii_names_apart():
    implementation = impl(
        dimensions=_named(["収益"]), metrics=[component(1, name="売上", cid="metrics/m1")]
    )
    assert _run("cross_kind_name_collisions", implementation, threshold=0.0) == []


# ---------------------------------------------------------------------------
# Inputs found in review
# ---------------------------------------------------------------------------


def test_cross_kind_keeps_names_apart_that_differ_only_by_a_vowel_sign():
    implementation = impl(
        dimensions=_named(["กิน"]), metrics=[component(1, name="กัน", cid="metrics/m1")]
    )
    assert _run("cross_kind_name_collisions", implementation, threshold=0.0) == []


def test_thin_does_not_judge_scripts_written_without_spaces():
    pairs = [
        ("A", "購入が完了した注文の件数です。"),
        ("B", "ยอดขายสุทธิหลังหักส่วนลด"),
        ("C", "Revenue"),
    ]
    findings = _run("thin_descriptions", impl(dimensions=_dims(pairs)), threshold=0.0)
    assert _items(findings[0]) == ["variables/d3  C"]


def test_checks_accept_a_component_with_an_empty_name():
    import dataclasses

    blank = dataclasses.replace(_dims([("x", "Some description of it")])[0], name="")
    for platform in PLATFORMS:
        implementation = impl(platform=platform, dimensions=[blank], metrics=[blank])
        for check in (
            "description_echoes_name", "placeholder_descriptions", "thin_descriptions",
            "default_labels_unrenamed", "cross_kind_name_collisions",
        ):  # fmt: skip
            assert _run(check, implementation, threshold=0.9) == []


# ---------------------------------------------------------------------------
# Minor findings from review
# ---------------------------------------------------------------------------


def _distribution(finding):
    return next(block.body_html for block in finding.body if block.label == "Distribution")


def test_titles_read_correctly_for_one_and_for_many():
    one = impl(dimensions=_dims([("Orders", "orders"), ("Revenue", GOOD)]))
    many = impl(dimensions=_dims([("Orders", "orders"), ("Revenue", "revenue")]))
    assert _run("description_echoes_name", one, threshold=0.0)[0].title == (
        "1 description that restates the component name"
    )
    assert _run("description_echoes_name", many, threshold=0.0)[0].title == (
        "2 descriptions that restate the component name"
    )


def test_distribution_shows_a_fractional_threshold_exactly():
    implementation = impl(dimensions=_dims([("A", "tbd"), ("B", GOOD), ("C", GOOD)]))
    (finding,) = _run("placeholder_descriptions", implementation, threshold=0.125)
    assert _distribution(finding) == (
        "1 of 3 described components (33.3%). The rubric threshold is 12.5%."
    )
    collision = impl(
        dimensions=_named(["Orders"]), metrics=[component(1, name="Orders", cid="metrics/m1")]
    )
    (finding,) = _run("cross_kind_name_collisions", collision, threshold=0.005)
    assert _distribution(finding) == (
        "2 of 2 dimensions and metrics (100%). The rubric threshold is 0.5%."
    )


def test_cross_kind_finding_shows_the_original_names():
    implementation = impl(
        dimensions=_named(["Revenue ($)"]),
        metrics=[component(1, name="Revenue (€)", cid="metrics/m1")],
    )
    (finding,) = _run("cross_kind_name_collisions", implementation, threshold=0.0)
    assert _items(finding) == [
        "'revenue' dimensions: variables/d1 (Revenue ($)); metrics: metrics/m1 (Revenue (€))"
    ]


def test_default_labels_aa_accepts_underscore_hash_and_hyphen_separators():
    names = ["evar_1", "eVar #2", "Prop-3", "event_4", "eVar 5 (unused)"]
    implementation = impl(platform="aa", dimensions=_named(names))
    (finding,) = _run("default_labels_unrenamed", implementation, threshold=0.0)
    assert _items(finding) == sorted(
        f"variables/d{i}  {name}" for i, name in enumerate(names[:4], start=1)
    )


def test_default_labels_cja_reads_the_last_named_part_of_a_schema_path():
    dims = [_cja_dim("variables/a1", "pageViews", "web/webPageDetails/pageViews/")]
    assert len(_run("default_labels_unrenamed", impl(dimensions=dims), threshold=0.0)) == 1


def test_placeholder_matches_a_marker_followed_by_a_colon_or_dash():
    pairs = [
        ("A", "TODO: write this"),
        ("B", "tbd - ask the analytics team"),
        ("C", "FIXME – wrong unit"),
        ("D", "Todo:"),
        ("E", "fixme"),
        ("F", "T.B.D.: ask finance"),
        ("G", "To-Do: write this"),
        ("H", "TODO \u2014 write this"),
        ("I", "TODO- write this"),
        ("J", "TODO list item count per visit"),
        ("K", "Tbd by finance each quarter, then fixed"),
        ("L", "TBD-123 tracking code"),
        ("M", "todo-list count per visit"),
        ("N", "TODO list: item count"),
        ("O", "Revenue - net of tax, in the reporting currency"),
        ("P", GOOD),
    ]
    findings = _run("placeholder_descriptions", impl(dimensions=_dims(pairs)), threshold=0.0)
    assert _items(findings[0]) == [
        f"variables/d{i}  {name}" for i, name in enumerate("ABCDEFGHI", 1)
    ]


def test_placeholder_marker_may_have_spaces_before_its_separator():
    pairs = [
        ("A", "TODO   : write this"),
        ("B", "tbd \t - ask the analytics team"),
        ("C", "FIXME  \u2013 wrong unit"),
        ("D", "TODO   list item count per visit"),
    ]
    findings = _run("placeholder_descriptions", impl(dimensions=_dims(pairs)), threshold=0.0)
    assert _items(findings[0]) == [f"variables/d{i}  {name}" for i, name in enumerate("ABC", 1)]


def test_placeholder_search_stays_fast_on_a_long_run_of_spaces() -> None:
    # The separator search once took time that grew with the square of a run
    # of spaces inside a description, so one crafted description could hold a
    # run for hours. 200,000 spaces took minutes; now it takes milliseconds.
    spaces = " " * 200_000
    pairs = [("A", "a" + spaces + "b"), ("B", "TODO" + spaces + ": x"), ("C", GOOD)]
    started = time.perf_counter()
    findings = _run("placeholder_descriptions", impl(dimensions=_dims(pairs)), threshold=0.0)
    assert time.perf_counter() - started < 2.0
    assert _items(findings[0]) == ["variables/d2  B"]


def test_placeholder_prefixes_are_a_param():
    pairs = [("A", "TODO: write this"), ("B", "WIP: draft wording")]
    implementation = impl(dimensions=_dims(pairs))
    findings = _run(
        "placeholder_descriptions", implementation, threshold=0.0, placeholder_prefixes=["wip"]
    )
    assert _items(findings[0]) == ["variables/d2  B"]
    # An entry may carry its own separator or punctuation.
    for prefixes in (["wip:"], ["W.I.P."], ["", "  ", "wip"]):
        findings = _run(
            "placeholder_descriptions", implementation, threshold=0.0, placeholder_prefixes=prefixes
        )
        assert _items(findings[0]) == ["variables/d2  B"], prefixes
    assert (
        _run("placeholder_descriptions", implementation, threshold=0.0, placeholder_prefixes=[])
        == []
    )
