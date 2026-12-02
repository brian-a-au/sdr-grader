"""Boundary tests for shared rule helpers."""

from __future__ import annotations

import pytest

from _rule_test_helpers import calc, impl
from sdr_grader.rules.checks._helpers import (
    all_calc_metric_ids,
    join_with_and,
    normalize_text,
    parse_platform_setting,
    percent_of,
    text_key,
)


def test_percentage_returns_zero_for_nonpositive_denominator():
    assert percent_of(4, 0) == "0%"
    assert percent_of(1, 3) == "33.3%"
    assert percent_of(1, 8) == "12.5%"
    assert percent_of(5, 10) == "50%"


def test_join_with_and_handles_empty_and_plural_inputs():
    assert join_with_and([]) == ""
    assert join_with_and(["a", "b", "c"]) == "a, b, and c"


def test_all_calc_metric_ids_collects_each_identifier():
    implementation = impl(calc=[calc("calc/a"), calc("calc/b")])
    assert all_calc_metric_ids(implementation) == {"calc/a", "calc/b"}


def test_parse_platform_setting_accepts_mappings_and_rejects_other_types():
    assert parse_platform_setting({"enabled": True}) == {"enabled": True}
    assert parse_platform_setting(42) is None


def test_normalize_text_folds_case_whitespace_and_punctuation():
    assert normalize_text("  Page_Name -- (v2)! ") == "page name v2"
    assert normalize_text("...") == ""


def test_text_key_removes_separators_and_keeps_non_ascii_letters():
    assert text_key("Web Page-Details") == "webpagedetails"
    assert text_key("  ") == ""
    assert text_key("Umsatz (€)") == "umsatz"
    assert text_key("収益") != text_key("売上")


def test_text_key_keeps_combining_marks_and_unifies_unicode_forms():
    # Thai and Devanagari vowel signs are marks, not punctuation.
    assert text_key("กิน") != text_key("กัน")
    assert text_key("कुल") != text_key("काल")
    assert normalize_text("कुल बिक्री") == "कुल बिक्री"
    assert text_key("Cafe\u0301") == text_key("Caf\u00e9")


@pytest.mark.parametrize(
    ("share", "text"),
    [
        (0, "0%"),
        (1, "100%"),
        (0.125, "12.5%"),
        (0.5, "50%"),
        (1 / 3, "33.3%"),
        (1 / 5000, "less than 0.1%"),
    ],
)
def test_percent_text_keeps_one_decimal_only_when_needed(share, text):
    from sdr_grader.rules.checks._helpers import percent_text

    assert percent_text(share) == text


def test_no_check_rounds_a_share_to_a_whole_percent():
    # A rounded share can read as equal to a threshold it exceeds, and a
    # threshold of 0.125 as "12%". Every check formats with percent_text.
    import re
    from pathlib import Path

    checks = Path(__file__).parents[1] / "src/sdr_grader/rules/checks"
    offenders = [
        f"{path.name}:{number}"
        for path in sorted(checks.glob("*.py"))
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1)
        if re.search(r"round\([^)]*\* 100\)|\bpct\(", line)
    ]
    assert offenders == []


def test_a_default_pack_finding_shows_an_exact_share_and_threshold():
    from _rule_test_helpers import component, ctx
    from sdr_grader.rules.checks.schema_hygiene import check_missing_descriptions

    dimensions = [
        component(i, comp_type="dimension", cid=f"variables/d{i}", description="ok")
        for i in range(1, 4)
    ]
    dimensions[0].description = None
    (finding,) = check_missing_descriptions(
        impl(dimensions=dimensions), ctx("SCH-003", threshold=0.125, targets=["dimensions"])
    )
    text = repr(finding)
    assert "1 of 3 missing (33.3%)" in text
    assert "The rubric threshold is 12.5%." in text
