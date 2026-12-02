"""Direct-call tests for the ai-readiness checks (AIR-004..AIR-007, AIR-009)."""

from __future__ import annotations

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
