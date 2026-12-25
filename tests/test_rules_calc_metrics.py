"""Tests for calc_metric_maint rules (CALC-*)."""

from __future__ import annotations

import itertools
import random

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from _rule_test_helpers import calc, component, ctx, impl, segment
from sdr_grader.rules.checks import calc_metrics
from sdr_grader.rules.checks.calc_metrics import (
    _jaccard,
    _near_duplicate_candidates,
    check_calc_complexity_threshold,
    check_calc_deprecated_allocations,
    check_calc_formula_broken_refs,
    check_calc_identical_formula_text,
    check_calc_metrics_missing_descriptions,
    check_calc_near_duplicates,
    check_orphan_calc_metrics,
)


# CALC-001
def test_calc_missing_descriptions_fires():
    cms = [calc(f"c{i}", description=None) for i in range(3)]
    cms += [calc(f"c{i + 3}", description="ok") for i in range(2)]  # 60% missing
    findings = check_calc_metrics_missing_descriptions(
        impl(calc=cms),
        ctx("CALC-001", category="calc_metric_maint", threshold=0.20),
    )
    assert len(findings) == 1


def test_calc_missing_descriptions_quiet_under_threshold():
    cms = [calc(f"c{i}", description="ok") for i in range(9)]
    cms += [calc("c_bad", description=None)]
    findings = check_calc_metrics_missing_descriptions(
        impl(calc=cms),
        ctx("CALC-001", category="calc_metric_maint", threshold=0.20),
    )
    assert findings == []


# CALC-002
def test_calc_formula_broken_refs_fires():
    metrics = [component(1, cid="metrics/visits")]
    cms = [calc("c", references=["metrics/visits", "metrics/missing"])]
    findings = check_calc_formula_broken_refs(
        impl(metrics=metrics, calc=cms),
        ctx("CALC-002", category="calc_metric_maint"),
    )
    assert len(findings) == 1
    assert "1 unresolved" in findings[0].title


def test_calc_formula_broken_refs_quiet_when_resolved():
    metrics = [
        component(1, cid="metrics/visits"),
        component(2, cid="metrics/orders"),
    ]
    cms = [calc("c", references=["metrics/visits", "metrics/orders"])]
    findings = check_calc_formula_broken_refs(
        impl(metrics=metrics, calc=cms),
        ctx("CALC-002", category="calc_metric_maint"),
    )
    assert findings == []


# CALC-003
def test_calc_complexity_fires_above_threshold():
    cms = [calc("c1", complexity_score=80.0), calc("c2", complexity_score=20.0)]
    findings = check_calc_complexity_threshold(
        impl(calc=cms),
        ctx("CALC-003", category="calc_metric_maint", max_complexity=75.0),
    )
    assert len(findings) == 1


# CALC-005
def test_orphan_calc_metrics_fires_when_unreferenced():
    cms = [calc(f"c{i}") for i in range(5)]
    findings = check_orphan_calc_metrics(
        impl(calc=cms),
        ctx("CALC-005", category="calc_metric_maint", threshold=0.50),
    )
    assert len(findings) == 1


def test_orphan_calc_metrics_quiet_when_referenced_enough():
    cms = [calc(f"c{i}") for i in range(5)]
    referencing = [segment("segments/s", references=[c.id for c in cms[:3]])]
    findings = check_orphan_calc_metrics(
        impl(calc=cms, segments=referencing),
        ctx("CALC-005", category="calc_metric_maint", threshold=0.50),
    )
    assert findings == []


def test_orphan_calc_metrics_quiet_when_empty_or_all_referenced():
    context = ctx("CALC-005", category="calc_metric_maint", threshold=0.50)
    assert check_orphan_calc_metrics(impl(), context) == []

    cms = [calc("c1"), calc("c2")]
    referencing = [segment("segments/s", references=[cm.id for cm in cms])]
    assert (
        check_orphan_calc_metrics(
            impl(calc=cms, segments=referencing),
            context,
        )
        == []
    )


# CALC-014
def test_near_duplicates_fires_on_shared_reference_set():
    refs = ["metrics/revenue", "metrics/visits"]
    cms = [
        calc("a", references=list(refs)),
        calc("b", references=list(refs)),
        calc("c", references=["metrics/orders", "metrics/visits"]),
    ]
    findings = check_calc_near_duplicates(
        impl(calc=cms),
        ctx("CALC-014", category="calc_metric_maint", min_similarity=0.85),
    )
    assert len(findings) == 1


def test_near_duplicates_fires_on_approximate_reference_overlap():
    cms = [
        calc("a", references=["metrics/a", "metrics/b", "metrics/c"]),
        calc("b", references=["metrics/a", "metrics/b", "metrics/d"]),
    ]
    findings = check_calc_near_duplicates(
        impl(calc=cms),
        ctx("CALC-014", category="calc_metric_maint", min_similarity=0.50),
    )
    assert len(findings) == 1
    assert "a, b" in findings[0].body[1].items[0]


def test_near_duplicates_quiet_when_reference_sets_do_not_overlap_enough():
    cms = [
        calc("a", references=["metrics/a", "metrics/b"]),
        calc("b", references=["metrics/c", "metrics/d"]),
    ]
    findings = check_calc_near_duplicates(
        impl(calc=cms),
        ctx("CALC-014", category="calc_metric_maint", min_similarity=0.85),
    )
    assert findings == []


def test_near_duplicates_lists_each_metric_once_per_group():
    shared = [f"metrics/s{i}" for i in range(12)]
    similar = [calc(f"c{i}", references=[*shared, f"metrics/own{i}"]) for i in range(40)]
    other = [calc(f"x{i}", references=["metrics/a", "metrics/b"]) for i in range(2)]
    findings = check_calc_near_duplicates(
        impl(calc=[*similar, *other]), ctx("CALC-014", min_similarity=0.85)
    )
    # Every pair of the 40 is similar. They are one group, and not 780 pairs.
    assert findings[0].title == "2 near-duplicate calculated metric groups"
    assert findings[0].body[1].items == [
        ", ".join(sorted(cm.id for cm in similar)),
        "x0, x1",
    ]


def test_near_duplicates_joins_a_chain_of_similar_metrics():
    # a and b are similar, and so are b and c. a and c alone are not.
    cms = [
        calc("a", references=["m1", "m2", "m3"]),
        calc("b", references=["m2", "m3", "m4"]),
        calc("c", references=["m3", "m4", "m5"]),
    ]
    findings = check_calc_near_duplicates(impl(calc=cms), ctx("CALC-014", min_similarity=0.5))
    assert findings[0].body[1].items == ["a, b, c"]


def test_near_duplicates_deduplicates_repeated_component_ids():
    cms = [
        calc("duplicate", references=["metrics/a", "metrics/b"]),
        calc("duplicate", references=["metrics/a", "metrics/b"]),
        calc("duplicate", references=["metrics/a", "metrics/b", "metrics/c"]),
    ]
    findings = check_calc_near_duplicates(
        impl(calc=cms),
        ctx("CALC-014", category="calc_metric_maint", min_similarity=0.60),
    )
    assert len(findings) == 1
    assert findings[0].body[1].items == ["duplicate"]


def _near_duplicate_oracle(cms, threshold: float) -> list[str]:
    """Join similar metrics by comparing every pair, and list groups in input order."""
    metrics = [(metric.id, frozenset(metric.references)) for metric in cms if metric.references]
    waiting = list(range(len(metrics)))
    items: list[str] = []
    while waiting:
        group = [waiting.pop(0)]
        for member in group:
            left = metrics[member][1]
            similar = [
                other
                for other in waiting
                if left == metrics[other][1]
                or len(left & metrics[other][1]) / len(left | metrics[other][1]) >= threshold
            ]
            group.extend(similar)
            waiting = [other for other in waiting if other not in similar]
        if len(group) > 1:
            items.append(", ".join(sorted({metrics[member][0] for member in group})))
    return items


@pytest.mark.parametrize("threshold", [0.0, 0.25, 0.5, 0.85, 1.1])
def test_near_duplicate_index_matches_pairwise_oracle(threshold):
    rng = random.Random(20260728)
    reference_pool = [f"metrics/{index}" for index in range(40)]
    cms = [
        calc(
            f"calc/{index}",
            references=rng.sample(reference_pool, rng.randint(1, 8)),
        )
        for index in range(250)
    ]

    findings = check_calc_near_duplicates(
        impl(calc=cms),
        ctx("CALC-014", category="calc_metric_maint", min_similarity=threshold),
    )
    actual = findings[0].body[1].items if findings else []
    assert actual == _near_duplicate_oracle(cms, threshold)


def test_near_duplicate_index_avoids_all_pairs_for_10k_disjoint_metrics(monkeypatch):
    cms = [
        calc(f"calc/{index}", references=[f"metrics/disjoint-{index}"]) for index in range(10_000)
    ]
    comparisons = 0
    original_jaccard = calc_metrics._jaccard

    def counted_jaccard(left, right):
        nonlocal comparisons
        comparisons += 1
        return original_jaccard(left, right)

    monkeypatch.setattr(calc_metrics, "_jaccard", counted_jaccard)
    findings = check_calc_near_duplicates(
        impl(calc=cms),
        ctx("CALC-014", category="calc_metric_maint", min_similarity=0.85),
    )

    assert findings == []
    assert comparisons == 0


# CALC-015
def test_identical_formula_text_fires():
    cms = [
        calc("a", formula_text="Revenue / Visits"),
        calc("b", formula_text="Revenue / Visits"),
        calc("c", formula_text="Orders / Visits"),
    ]
    findings = check_calc_identical_formula_text(
        impl(calc=cms),
        ctx("CALC-015", category="calc_metric_maint"),
    )
    assert len(findings) == 1


def test_identical_formula_text_quiet_when_unique():
    cms = [
        calc("a", formula_text="Revenue / Visits"),
        calc("b", formula_text="Orders / Visits"),
    ]
    findings = check_calc_identical_formula_text(
        impl(calc=cms),
        ctx("CALC-015", category="calc_metric_maint"),
    )
    assert findings == []


def test_identical_formula_text_ignores_empty_formulas():
    cms = [calc("empty", formula_text=""), calc("unique", formula_text="x / y")]
    findings = check_calc_identical_formula_text(
        impl(calc=cms),
        ctx("CALC-015", category="calc_metric_maint"),
    )
    assert findings == []


# CALC-022
def test_deprecated_allocations_fires_on_match():
    cms = [calc("a", allocation="linear-deprecated"), calc("b", allocation="most-recent")]
    findings = check_calc_deprecated_allocations(
        impl(calc=cms),
        ctx("CALC-022", category="calc_metric_maint"),
    )
    assert len(findings) == 1


def test_deprecated_allocations_quiet_otherwise():
    cms = [calc("a", allocation="most-recent")]
    findings = check_calc_deprecated_allocations(
        impl(calc=cms),
        ctx("CALC-022", category="calc_metric_maint"),
    )
    assert findings == []


# CALC-014 candidate generation
@settings(max_examples=300, deadline=None)
@given(
    sets=st.lists(
        st.frozensets(st.integers(0, 11).map(lambda n: f"t{n}"), min_size=1),
        max_size=40,
        unique=True,
    ),
    threshold=st.sampled_from([0.0, 0.5, 0.81, 0.85, 0.95, 1.0]),
)
def test_candidates_match_bruteforce_order(sets, threshold):
    got = [
        (left, right)
        for left, right in _near_duplicate_candidates(sets, threshold)
        if _jaccard(sets[left], sets[right]) >= threshold
    ]
    expected = [
        (left, right)
        for left in range(len(sets))
        for right in range(left + 1, len(sets))
        if _jaccard(sets[left], sets[right]) >= threshold
    ]
    assert got == expected


def test_shared_reference_scales_subquadratically():
    sets = [frozenset({"metrics/visits", f"metrics/m{i}"}) for i in range(16_000)]
    count = sum(1 for _ in _near_duplicate_candidates(sets, 0.85))
    # Each set's rarest token is unique (prefix length 1), so no pairs are generated.
    assert count == 0


def test_equal_sized_sets_that_cannot_be_similar_enough_are_never_paired():
    # Two distinct sets of 6 share at most 5 of 7 references (0.71).
    pool = [f"metrics/m{i}" for i in range(12)]
    sets = [frozenset(refs) for refs in itertools.combinations(pool, 6)]
    assert list(_near_duplicate_candidates(sets, 0.85)) == []
