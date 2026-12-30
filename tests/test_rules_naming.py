"""Tests for rules/checks/naming.py (NAME-001..NAME-004)."""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import replace
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from sdr_grader.core.models import CalculatedMetric, Component, Implementation, Segment
from sdr_grader.rules.checks.naming import (
    _WORD_RE,
    _classify_casing,
    _count_word,
    _target_display,
    check_casing_consistency,
    check_prefix_consistency,
    check_regex_match_id,
    check_semantic_consistency,
)
from sdr_grader.rules.engine import RuleContext


def _component(
    idx: int,
    *,
    comp_type: str = "dimension",
    name: str | None = None,
    cid: str | None = None,
    tags: list[str] | None = None,
    platform_specific: dict[str, Any] | None = None,
) -> Component:
    return Component(
        id=cid or f"variables/evar{idx}",
        name=name or f"Custom Dimension {idx:02d}",
        description="ok",
        component_type=comp_type,  # type: ignore[arg-type]
        data_type="string",
        polarity=None,
        created_at=None,
        modified_at=None,
        owner=None,
        tags=tags or [],
        platform_specific=platform_specific or {},
    )


def _impl(
    *,
    metrics: list[Component] | None = None,
    dimensions: list[Component] | None = None,
    segments: list[Segment] | None = None,
    calculated_metrics: list[CalculatedMetric] | None = None,
) -> Implementation:
    return Implementation(
        platform="cja",
        instance_id="dv_test",
        instance_name="Test",
        snapshot_taken_at=None,
        snapshot_source="t",
        adapter_version="0",
        metrics=metrics or [],
        dimensions=dimensions or [],
        segments=segments or [],
        calculated_metrics=calculated_metrics or [],
        derived_fields=[],
        raw={},
    )


def _ctx(rule_id: str, **params: Any) -> RuleContext:
    return RuleContext(
        rule_id=rule_id,
        rule_name=rule_id,
        severity="low",
        category="naming_consistency",
        platforms=["cja", "aa"],
        params=params,
    )


# ---------------------------------------------------------------------------
# NAME-001 prefix consistency
# ---------------------------------------------------------------------------


def test_prefix_consistency_skips_pool_smaller_than_five():
    dims = [_component(i, cid=f"variables/c_{i}", tags=["custom"]) for i in range(3)]
    findings = check_prefix_consistency(
        _impl(dimensions=dims), _ctx("NAME-001", target="dimensions", tag_filter="custom")
    )
    assert findings == []


def test_prefix_consistency_passes_when_all_share_prefix():
    dims = [_component(i, cid=f"variables/c_dim_{i}", tags=["custom"]) for i in range(20)]
    findings = check_prefix_consistency(
        _impl(dimensions=dims),
        _ctx("NAME-001", target="dimensions", tag_filter="custom", min_consistency=0.80),
    )
    assert findings == []


def test_prefix_consistency_fires_below_threshold():
    dims = [_component(i, cid=f"variables/c_dim_{i}", tags=["custom"]) for i in range(15)]
    dims += [
        _component(50 + i, cid=f"variables/x_dim_{i}", tags=["custom"]) for i in range(5)
    ]  # 25% outliers
    findings = check_prefix_consistency(
        _impl(dimensions=dims),
        _ctx("NAME-001", target="dimensions", tag_filter="custom", min_consistency=0.80),
    )
    assert len(findings) == 1
    finding = findings[0]
    assert finding.id == "NAME-001"
    assert "75% of custom dimensions" in finding.body[0].html
    assert "c_" in finding.body[0].html


def test_prefix_consistency_filters_by_tag():
    dims = [_component(i, cid=f"variables/c_d_{i}", tags=["custom"]) for i in range(10)]
    dims += [
        _component(100 + i, cid=f"variables/native_{i}") for i in range(5)
    ]  # untagged, ignored
    findings = check_prefix_consistency(
        _impl(dimensions=dims),
        _ctx("NAME-001", target="dimensions", tag_filter="custom", min_consistency=0.80),
    )
    assert findings == []


# ---------------------------------------------------------------------------
# NAME-002 regex_match_id
# ---------------------------------------------------------------------------


def _adobe_dimensions() -> list[Component]:
    ids = ("variables/adobe_event_depth", "variables/adobe_timespent", "variables/daterangeday")
    return [_component(index, cid=cid) for index, cid in enumerate(ids)]


def _check_prefixes(dimensions: list[Component]):
    ctx = _ctx("NAME-001", target="dimensions", min_consistency=0.60)
    return check_prefix_consistency(_impl(dimensions=dimensions), ctx)


def test_prefix_consistency_takes_no_convention_from_adobe_components():
    """No customer chose `adobe_`, so nobody is told to rename a field to it."""
    own = [_component(index, cid=f"variables/field{index}") for index in range(9)]
    assert _check_prefixes(own + _adobe_dimensions()) == []


def test_prefix_consistency_measures_only_the_names_a_customer_chose():
    own = [_component(index, cid=f"variables/acme_field{index}") for index in range(5)]
    assert _check_prefixes(own + _adobe_dimensions() * 3) == []
    other = [_component(index, cid=f"variables/shop_field{index}") for index in range(5, 11)]
    (finding,) = _check_prefixes(own + other + _adobe_dimensions())
    items = [item for block in finding.body for item in block.items or []]
    assert len(items) == 5
    assert not any("adobe" in item or "daterange" in item for item in items)


def test_prefix_consistency_skips_a_pool_with_under_five_customer_ids():
    own = [_component(index, cid=f"variables/{letter}_x") for index, letter in enumerate("abcd")]
    assert _check_prefixes(own + _adobe_dimensions()) == []


def test_regex_match_id_accepts_the_organization_that_adobe_writes_in_an_id():
    """Adobe creates the ID of a segment or calculated metric; nobody can rename it."""
    ids = ["s300000001_66b1f0@AdobeOrg_5f2c", "s300000001_66b1f0@AdobeOrg_5f 2c", "s@example"]
    segments = [
        Segment(
            id=cid, name="S", description=None, definition={}, nesting_depth=0, container_types=[]
        )
        for cid in ids
    ]
    pattern = r"^[A-Za-z0-9_/.\-]+$"
    (finding,) = check_regex_match_id(
        _impl(segments=segments), _ctx("NAME-002", pattern=pattern, targets=["segments"])
    )
    items = [item for block in finding.body for item in block.items or []]
    assert items == [f"{ids[1]}  (segments)", f"{ids[2]}  (segments)"]


def test_regex_match_id_still_matches_a_pattern_that_names_the_organization():
    impl = _impl(dimensions=[_component(1, cid="s1@AdobeOrg")])
    ctx = _ctx("NAME-002", pattern=r"^s\d@AdobeOrg$", targets=["dimensions"])
    assert check_regex_match_id(impl, ctx) == []


def test_regex_match_id_passes_when_all_ids_compliant():
    dims = [_component(i, cid=f"variables/dim_{i}") for i in range(5)]
    findings = check_regex_match_id(
        _impl(dimensions=dims), _ctx("NAME-002", targets=["dimensions"])
    )
    assert findings == []


def test_regex_match_id_fires_on_whitespace_id():
    dims = [
        _component(1, cid="variables/good_id"),
        _component(2, cid="variables/bad id with spaces"),
        _component(3, cid="variables/another bad@one"),
    ]
    findings = check_regex_match_id(
        _impl(dimensions=dims), _ctx("NAME-002", targets=["dimensions"])
    )
    assert len(findings) == 1
    finding = findings[0]
    assert finding.id == "NAME-002"
    assert finding.title.startswith("2 IDs")
    assert "bad id with spaces" in finding.body[1].items[0]


def test_regex_match_id_uses_default_pattern_when_omitted():
    dims = [_component(1, cid="variables/with space")]
    findings = check_regex_match_id(
        _impl(dimensions=dims), _ctx("NAME-002", targets=["dimensions"])
    )
    assert len(findings) == 1


# ---------------------------------------------------------------------------
# NAME-003 casing consistency
# ---------------------------------------------------------------------------


def test_casing_consistency_passes_when_uniform():
    dims = [_component(i, name=f"Dimension {i:02d}", tags=["custom"]) for i in range(10)]
    findings = check_casing_consistency(
        _impl(dimensions=dims),
        _ctx("NAME-003", target="dimensions", tag_filter="custom", min_consistency=0.80),
    )
    assert findings == []


def test_casing_consistency_fires_on_mixed_styles():
    dims = [_component(i, name=f"camelCaseName{i}", tags=["custom"]) for i in range(15)]
    dims += [_component(50 + i, name=f"snake_case_{i}", tags=["custom"]) for i in range(5)]
    findings = check_casing_consistency(
        _impl(dimensions=dims),
        _ctx("NAME-003", target="dimensions", tag_filter="custom", min_consistency=0.80),
    )
    assert len(findings) == 1
    assert findings[0].id == "NAME-003"


def _check_casing(names: list[str]):
    dims = [_component(index, name=name) for index, name in enumerate(names)]
    ctx = _ctx("NAME-003", target="dimensions", min_consistency=0.60)
    return check_casing_consistency(_impl(dimensions=dims), ctx)


@pytest.mark.parametrize(
    "names",
    [
        ["Page", "Browser", "City", "SKU", "Page Name", "Browser Type", "Site Section"],
        ["page", "browser", "city", "country", "page_name", "browser_type", "site_section"],
        ["page", "browser", "city", "country", "pageName", "browserType", "siteSection"],
        ["page", "browser", "city", "country", "page-name", "browser-type", "site-section"],
        ["page", "browser", "city", "country", "page name", "browser type", "site section"],
        ["Page", "Browser", "City", "Country", "PageName", "BrowserType", "SiteSection"],
        ["URL", "SKU", "CITY", "COUNTRY", "PAGE_NAME", "UTM_SOURCE", "UTM_MEDIUM"],
        ["Page", "Browser", "City", "Country", "Language"],
    ],
)
def test_casing_consistency_counts_one_word_with_the_style_that_it_fits(names):
    """ "Page" next to "Page Name" is one style, not two."""
    assert _check_casing(names) == []


def test_casing_consistency_lists_one_word_names_only_when_they_do_not_fit():
    names = ["Page", "city", "page_name", "browser_type", "site_section", "Site Area", "User Type"]
    (finding,) = _check_casing([*names, "Visit Depth"])
    assert "50% of dimensions use Title Case" in finding.body[0].html
    items = [item for block in finding.body for item in block.items or []]
    assert [item.split("name=")[1] for item in items] == [
        "'city'", "'page_name'", "'browser_type'", "'site_section'"
    ]  # fmt: skip


def test_casing_consistency_needs_a_name_that_shows_a_style():
    """Lowercase words among names without any style, e.g., schema paths, prove nothing."""
    paths = ["web.webPageDetails.name", "web.webReferrer.URL", "commerce.order.id", "device.model"]
    assert _check_casing(["page", "browser", *paths]) == []


_NAME_PARTS = st.sampled_from(["page", "Page", "SKU", "page_name", "Page Name", "a.b", "12", "x-y"])


@given(names=st.lists(_NAME_PARTS, min_size=5, max_size=12))
def test_casing_consistency_never_judges_harder_than_one_style_per_name(names):
    counts = Counter(style for name in names if (style := _classify_casing(name)))
    if not counts or max(counts.values()) / len(names) >= 0.60:
        assert _check_casing(names) == []


_ADOBE_DIMENSIONS = {
    "cja": [
        ("variables/daterangeday", "Day", {}),
        ("variables/timepartdayofweek", "Day of Week", {}),
        ("variables/adobe_sessionstarts", "Session Starts", {}),
        ("variables/adobe_event_depth", "Event Depth", {}),
        ("variables/adobe_sessiontype", "Session Type", {}),
    ],
    "aa": [
        ("variables/clickmappage", "Activity Map Page", {"aa_builtin": True}),
        ("variables/marketingchannel", "Marketing Channel", {"aa_builtin": True}),
        ("variables/mobilebrowser", "Mobile Browser", {"aa_builtin": True}),
        ("variables/sitesection", "Site Section", {"aa_builtin": True}),
        ("variables/timepartdayofweek", "Day of Week", {"aa_builtin": True}),
    ],
}


def _check_casing_next_to_adobe(platform: str, names: list[str]):
    slot = {"cja": "variables/team_", "aa": "variables/evar"}[platform]
    mark = {"aa_builtin": False} if platform == "aa" else {}
    rows = [(f"{slot}{i}", name, mark) for i, name in enumerate(names, start=1)]
    dims = [
        _component(i, name=name, cid=id_, platform_specific=dict(specific))
        for i, (id_, name, specific) in enumerate(rows + _ADOBE_DIMENSIONS[platform])
    ]
    impl = replace(_impl(dimensions=dims), platform=platform)
    return check_casing_consistency(
        impl, _ctx("NAME-003", target="dimensions", min_consistency=0.60)
    )


@pytest.mark.parametrize("platform", ["cja", "aa"])
def test_casing_consistency_does_not_blame_a_team_for_the_names_of_adobe(platform):
    """Every name of the team is snake_case. Adobe's Title Case names are not its choice."""
    names = ["page_name", "browser_type", "site_section", "user_type", "order_kind"]
    assert _check_casing_next_to_adobe(platform, names) == []


@pytest.mark.parametrize("platform", ["cja", "aa"])
def test_casing_consistency_does_not_credit_a_team_with_the_names_of_adobe(platform):
    """Half of the team's names are Title Case. With Adobe's five it would be 73%."""
    names = ["Page Name", "Site Area", "User Type", "page_name", "browser_type", "site_section"]
    (finding,) = _check_casing_next_to_adobe(platform, names)
    assert "50% of dimensions use Title Case" in finding.body[0].html
    items = [item for block in finding.body for item in block.items or []]
    assert [item.split("name=")[1] for item in items] == [
        "'page_name'", "'browser_type'", "'site_section'"
    ]  # fmt: skip


@pytest.mark.parametrize("platform", ["cja", "aa"])
def test_casing_consistency_needs_five_names_of_the_team(platform):
    names = ["page_name", "browser_type", "siteSection", "userType"]
    assert _check_casing_next_to_adobe(platform, names) == []


def test_casing_consistency_does_not_depend_on_the_order_of_the_names():
    names = ["Page Name", "Site Area", "User Type", "page_name", "browser_type", "site_section"]
    first, second = _check_casing(names), _check_casing(names[::-1])
    assert first[0].body[0].html == second[0].body[0].html


def test_casing_consistency_skips_small_or_unclassifiable_pools():
    small = [_component(i, name=f"camelCase{i}") for i in range(4)]
    assert (
        check_casing_consistency(
            _impl(dimensions=small),
            _ctx("NAME-003", target="dimensions"),
        )
        == []
    )

    unclassifiable = [_component(i, name=str(10000 + i)) for i in range(5)]
    assert (
        check_casing_consistency(
            _impl(dimensions=unclassifiable),
            _ctx("NAME-003", target="dimensions"),
        )
        == []
    )


def test_casing_helpers_cover_supported_styles_and_display_fallbacks():
    assert _classify_casing("") is None
    assert _classify_casing("   ") is None
    assert _classify_casing("PascalCase") == "PascalCase"
    assert _classify_casing("snake_case") == "snake_case"
    assert _classify_casing("kebab-case") == "kebab-case"
    assert _classify_casing("SCREAMING_SNAKE") == "SCREAMING_SNAKE"
    assert _classify_casing("12345") is None
    assert _target_display("custom_targets", None) == "custom targets"


def test_regex_match_id_reports_an_id_that_ends_with_a_newline():
    dims = [_component(1, cid="variables/evar1\n")]
    assert len(check_regex_match_id(_impl(dimensions=dims), _ctx("NAME-002"))) == 1


# ---------------------------------------------------------------------------
# NAME-004 semantic_consistency
# ---------------------------------------------------------------------------


def test_semantic_consistency_passes_with_one_synonym_only():
    dims = [_component(i, name=f"User attribute {i}") for i in range(5)]
    findings = check_semantic_consistency(_impl(dimensions=dims), _ctx("NAME-004"))
    assert findings == []


def test_semantic_consistency_fires_when_synonyms_overlap():
    dims = [
        _component(1, name="User segment", cid="variables/user_segment"),
        _component(2, name="Visitor age", cid="variables/visitor_age"),
        _component(3, name="Page views", cid="variables/page_views"),
        _component(4, name="Screen views", cid="variables/screen_views"),
    ]
    findings = check_semantic_consistency(_impl(dimensions=dims), _ctx("NAME-004"))
    assert len(findings) == 1
    finding = findings[0]
    assert finding.id == "NAME-004"
    assert "user, visitor" in str(finding.body[1].items)
    assert "page, screen" in str(finding.body[1].items)


def test_semantic_consistency_reads_names_and_not_ids():
    # CJA keeps the ID "metrics/visits" for the metric it names "Sessions".
    metrics = [_component(1, name="Sessions", cid="metrics/visits")]
    assert check_semantic_consistency(_impl(metrics=metrics), _ctx("NAME-004")) == []


def test_semantic_consistency_ignores_names_of_aa_built_in_components():
    # Adobe names these, so the customer cannot rename them.
    built_in = [
        _component(1, name="Page", cid="variables/page", platform_specific={"aa_builtin": True}),
        _component(
            2, name="Screen Size", cid="variables/screen", platform_specific={"aa_builtin": True}
        ),
    ]
    custom = _component(
        3, name="Screen Type", cid="variables/evar1", platform_specific={"aa_builtin": False}
    )
    assert check_semantic_consistency(_impl(dimensions=built_in), _ctx("NAME-004")) == []
    assert check_semantic_consistency(_impl(dimensions=[*built_in, custom]), _ctx("NAME-004")) == []


@pytest.mark.parametrize(
    ("family", "cid", "name", "own"),
    [
        ("metrics", "metrics/visits", "Sessions", "Visit Depth"),
        ("metrics", "metrics/adobe_sessionstarts", "Session Starts", "Visit Depth"),
        ("dimensions", "variables/adobe_event_depth", "Page Depth", "Screen Type"),
        ("dimensions", "variables/timepartdayofweek", "Page Day", "Screen Type"),
    ],
)
def test_semantic_consistency_ignores_names_of_cja_built_in_components(family, cid, name, own):
    """The word that Adobe chose is no second word of the customer."""
    built_in = _component(1, name=name, cid=cid)
    custom = _component(2, name=own, cid=f"{family}/own")
    impl = _impl(**{family: [built_in, custom]})
    impl.platform = "cja"
    assert check_semantic_consistency(impl, _ctx("NAME-004")) == []
    # The same names on components of the customer still count.
    impl = _impl(**{family: [_component(1, name=name, cid=f"{family}/other"), custom]})
    impl.platform = "cja"
    assert len(check_semantic_consistency(impl, _ctx("NAME-004"))) == 1


def test_semantic_consistency_reads_cja_names_whose_ids_only_look_built_in():
    metrics = [
        _component(1, name="Sessions", cid="metrics/visits_custom"),
        _component(2, name="Visit Depth", cid="metrics/depth"),
    ]
    impl = _impl(metrics=metrics)
    impl.platform = "cja"
    assert len(check_semantic_consistency(impl, _ctx("NAME-004"))) == 1


def test_semantic_consistency_still_reports_names_the_customer_chose():
    dims = [
        _component(1, name="Page Type", cid="variables/evar1"),
        _component(2, name="Screen Type", cid="variables/evar2"),
    ]
    findings = check_semantic_consistency(_impl(dimensions=dims), _ctx("NAME-004"))
    assert findings[0].body[1].items == ["[page, screen] -> page: 1, screen: 1"]


def test_semantic_consistency_accepts_custom_synonym_groups():
    dims = [_component(1, name="customer cohort"), _component(2, name="member tier")]
    findings = check_semantic_consistency(
        _impl(dimensions=dims),
        _ctx("NAME-004", synonym_groups=[["customer", "member"]]),
    )
    assert len(findings) == 1


def test_semantic_consistency_default_groups_catch_adobe_domain_mismatches():
    """The May 2026 rubric audit added four Adobe-domain pairs to the
    default synonym list. Each pair should fire when its terms coexist."""
    cases = [
        ("Revenue per Visit", "Sales per Visit", ("revenue", "sales")),
        ("Cart Adds", "Basket Adds", ("cart", "basket")),
        ("Order Total", "Transaction Total", ("order", "transaction")),
        ("Purchase Completion", "Checkout Completion", ("purchase", "checkout")),
    ]
    for name_a, name_b, (term_a, term_b) in cases:
        dims = [
            _component(1, name=name_a, cid=f"variables/{name_a.lower().replace(' ', '_')}"),
            _component(2, name=name_b, cid=f"variables/{name_b.lower().replace(' ', '_')}"),
        ]
        findings = check_semantic_consistency(_impl(dimensions=dims), _ctx("NAME-004"))
        assert len(findings) == 1, f"expected one finding for {name_a!r} vs {name_b!r}"
        items_text = " ".join(" ".join(b.items or []) for b in findings[0].body if b.items)
        assert term_a in items_text and term_b in items_text, (
            f"expected both {term_a!r} and {term_b!r} in finding items "
            f"for {name_a!r} vs {name_b!r}; got: {items_text}"
        )


def test_semantic_consistency_event_and_conversion_NOT_in_defaults():
    """`event/conversion` was deliberately excluded from the defaults — `event`
    is an AA platform primitive that legitimately coexists with `conversion`
    in component names. A snapshot using both must not fire NAME-004."""
    dims = [
        _component(1, name="Custom Event Type", cid="variables/event_type"),
        _component(2, name="Conversion Rate", cid="metrics/conversion_rate"),
    ]
    findings = check_semantic_consistency(_impl(dimensions=dims), _ctx("NAME-004"))
    assert findings == []


_COUNT_ALPHABET = list("aps sitemé_0 |-.İı́ßſ 日本") + ["page", "pages", "s", "ss"]
_COUNT_TEXT = st.lists(st.sampled_from(_COUNT_ALPHABET), max_size=40).map("".join)


@settings(max_examples=2000, deadline=None)
@given(
    haystack=_COUNT_TEXT,
    word=st.one_of(
        st.sampled_from(["page", "s", "item", "é", "sku", "a b", "pa-ge", ""]),
        _COUNT_TEXT,
    ),
)
def test_count_word_matches_word_boundary_regex(haystack: str, word: str) -> None:
    expected = len(re.findall(rf"\b{re.escape(word)}s?\b", haystack))
    assert _count_word(haystack, word, Counter(_WORD_RE.findall(haystack))) == expected


def test_semantic_consistency_scans_default_words_in_one_pass(monkeypatch) -> None:
    calls = 0
    real_findall = re.findall

    def counting_findall(*args: Any, **kwargs: Any) -> list[Any]:
        nonlocal calls
        calls += 1
        return real_findall(*args, **kwargs)

    monkeypatch.setattr(re, "findall", counting_findall)
    dims = [
        _component(1, name="Page views", cid="variables/page_views"),
        _component(2, name="Screen views", cid="variables/screen_views"),
    ]
    findings = check_semantic_consistency(_impl(dimensions=dims), _ctx("NAME-004"))
    assert len(findings) == 1
    assert calls == 0
