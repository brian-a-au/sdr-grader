"""Calculated metric maintainability checks (CALC-*)."""

from __future__ import annotations

import json
import math
from bisect import bisect_right
from collections import Counter, defaultdict
from collections.abc import Iterator
from typing import TYPE_CHECKING

from sdr_grader.core.reference_policy import POLICY_PARAM, assess_references
from sdr_grader.render import Finding, FindingBlock
from sdr_grader.rules.checks._helpers import (
    collect_referenced_ids,
    make_finding,
    percent_text,
)
from sdr_grader.rules.params import LITERAL_BOOLEAN, NON_NEGATIVE_FLOAT, RATIO, STRING_LIST
from sdr_grader.rules.registry import register_check

if TYPE_CHECKING:
    from sdr_grader.core.models import Implementation
    from sdr_grader.rules.engine import RuleContext


# ---------------------------------------------------------------------------
# CALC-001: missing descriptions
# ---------------------------------------------------------------------------


@register_check("calc_metrics_missing_descriptions", params={"threshold": RATIO})
def check_calc_metrics_missing_descriptions(
    impl: Implementation, ctx: RuleContext
) -> list[Finding]:
    threshold = float(ctx.params.get("threshold", 0.20))
    if not impl.calculated_metrics:
        return []
    missing = [cm for cm in impl.calculated_metrics if not cm.description]
    if not missing:
        return []
    rate = len(missing) / len(impl.calculated_metrics)
    if rate <= threshold:
        return []
    paragraph = (
        f"{len(missing)} of {len(impl.calculated_metrics)} calculated metrics "
        f"({percent_text(rate)}) lack descriptions. Calculated metrics carry "
        "definitional choices (attribution, allocation, formula assumptions) "
        "that are invisible from the formula alone."
    )
    return [
        make_finding(
            ctx, title=f"{len(missing)} calculated metrics lack descriptions", paragraph=paragraph
        )
    ]


# ---------------------------------------------------------------------------
# CALC-002: formula references nonexistent components
# ---------------------------------------------------------------------------


@register_check("calc_formula_broken_refs", params={POLICY_PARAM: LITERAL_BOOLEAN})
def check_calc_formula_broken_refs(impl: Implementation, ctx: RuleContext) -> list[Finding]:
    assessment = ctx.reference_assessment or assess_references(
        impl, check_name="calc_formula_broken_refs", params=ctx.params
    )
    broken = [(ref.consumer_id, ref.target_id) for ref in assessment.unresolved_scoring]

    if not broken:
        return []
    items = [f"{cm_id} -> {missing}" for cm_id, missing in broken]
    paragraph = (
        f"{len(broken)} calculated metric reference{'s are' if len(broken) != 1 else ' is'} "
        "unresolved — the formula points at components, segments, or other "
        "calculated metrics not found in this snapshot. This does not prove the "
        "live implementation is broken: the export may omit components or "
        "inventories. Verify the reference in the source platform and re-export "
        "the relevant inventory before changing it."
    )
    return [
        make_finding(
            ctx,
            title=f"{len(broken)} unresolved calculated metric reference{'s' if len(broken) != 1 else ''}",
            paragraph=paragraph,
            extra_blocks=[FindingBlock(kind="components", items=items)],
        )
    ]


# ---------------------------------------------------------------------------
# CALC-003: formula complexity score exceeds threshold
# ---------------------------------------------------------------------------


@register_check("calc_complexity_threshold", params={"max_complexity": NON_NEGATIVE_FLOAT})
def check_calc_complexity_threshold(impl: Implementation, ctx: RuleContext) -> list[Finding]:
    max_complexity = float(ctx.params.get("max_complexity", 75.0))
    over = [cm for cm in impl.calculated_metrics if cm.complexity_score > max_complexity]
    if not over:
        return []
    over.sort(key=lambda cm: -cm.complexity_score)
    items = [f"{cm.id}  complexity={cm.complexity_score:.0f}" for cm in over]
    paragraph = (
        f"{len(over)} calculated metric{'s have' if len(over) != 1 else ' has'} a complexity "
        f"score above the rubric threshold of {max_complexity:.0f}. High-complexity "
        "formulas are hard to review and easy to miscalibrate."
    )
    return [
        make_finding(
            ctx,
            title=f"{len(over)} high-complexity calc metric{'s' if len(over) != 1 else ''}",
            paragraph=paragraph,
            extra_blocks=[FindingBlock(kind="components", items=items)],
        )
    ]


# ---------------------------------------------------------------------------
# CALC-005: orphan calculated metrics
# ---------------------------------------------------------------------------


@register_check("orphan_calc_metrics", params={"threshold": RATIO})
def check_orphan_calc_metrics(impl: Implementation, ctx: RuleContext) -> list[Finding]:
    threshold = float(ctx.params.get("threshold", 0.50))
    if not impl.calculated_metrics:
        return []
    referenced = collect_referenced_ids(impl)
    orphans = [cm for cm in impl.calculated_metrics if cm.id not in referenced]
    if not orphans:
        return []
    rate = len(orphans) / len(impl.calculated_metrics)
    if rate <= threshold:
        return []
    paragraph = (
        f"{len(orphans)} of {len(impl.calculated_metrics)} calculated metrics "
        f"({percent_text(rate)}) are not referenced by any other calculated "
        "metric or segment in this snapshot. Orphans accumulate until "
        "consolidation becomes prohibitively expensive."
    )
    return [
        make_finding(
            ctx,
            title=f"{len(orphans)} orphan calculated metric{'s' if len(orphans) != 1 else ''}",
            paragraph=paragraph,
            extra_blocks=[FindingBlock(kind="components", items=[cm.id for cm in orphans])],
        )
    ]


# ---------------------------------------------------------------------------
# CALC-014: near-duplicate calculated metrics (Jaccard >= threshold)
# ---------------------------------------------------------------------------


@register_check("calc_near_duplicates", params={"min_similarity": RATIO})
def check_calc_near_duplicates(impl: Implementation, ctx: RuleContext) -> list[Finding]:
    """Find groups of calculated metrics with identical or near-identical reference sets.

    Similar metrics join one group, so each metric is listed once. A list of
    pairs grows with the square of the number of similar metrics.

    Candidate pairs use prefix and size filtering: for positive thresholds,
    sets that cannot reach the Jaccard threshold are never compared, so the
    old all-pairs scan is avoided without changing finding semantics.
    """
    threshold = float(ctx.params.get("min_similarity", 0.85))
    metrics = [cm for cm in impl.calculated_metrics if cm.references]
    clusters: dict[frozenset[str], list[str]] = defaultdict(list)
    for cm in metrics:
        clusters[frozenset(cm.references)].append(cm.id)

    refs_seen = list(clusters.keys())
    # parent[i] leads to the first reference set of the group of set i.
    parent = list(range(len(refs_seen)))

    def first_of(index: int) -> int:
        while parent[index] != index:
            parent[index] = parent[parent[index]]
            index = parent[index]
        return index

    for left, right in _near_duplicate_candidates(refs_seen, threshold):
        first, second = sorted((first_of(left), first_of(right)))
        if first != second and _jaccard(refs_seen[left], refs_seen[right]) >= threshold:
            parent[second] = first

    groups: dict[int, list[str]] = defaultdict(list)
    for index, refs in enumerate(refs_seen):
        groups[first_of(index)].extend(clusters[refs])
    items = [", ".join(sorted(set(ids))) for _first, ids in sorted(groups.items()) if len(ids) >= 2]
    if not items:
        return []
    paragraph = (
        f"{len(items)} group{'s' if len(items) != 1 else ''} of calculated "
        "metrics have references overlapping at or above the Jaccard "
        f"similarity threshold ({threshold:.2f}). Near-duplicates produce "
        "subtly different numbers in different reports."
    )
    return [
        make_finding(
            ctx,
            title=f"{len(items)} near-duplicate calculated metric group{'s' if len(items) != 1 else ''}",
            paragraph=paragraph,
            extra_blocks=[FindingBlock(kind="components", items=items)],
        )
    ]


# ---------------------------------------------------------------------------
# CALC-015: identical formula text across distinct calculated metrics
# ---------------------------------------------------------------------------


@register_check("calc_identical_formula_text")
def check_calc_identical_formula_text(impl: Implementation, ctx: RuleContext) -> list[Finding]:
    groups: dict[tuple[str, str], list[str]] = defaultdict(list)
    for cm in impl.calculated_metrics:
        text = cm.formula_text.strip()
        if not text or text == "-":
            continue
        # Exporter summaries can be abbreviated or describe only the outer
        # operation. Known differing definitions must not be called duplicates.
        # Preserve case: IDs and literal values are not case-insensitive text.
        signature = json.dumps(cm.formula, sort_keys=True)
        groups[(text, signature)].append(cm.id)
    duplicates = {text: ids for text, ids in groups.items() if len(ids) > 1}
    if not duplicates:
        return []
    text_count = len({text for text, _signature in duplicates})
    items = [
        f"{text!r}: {', '.join(sorted(ids))}"
        for (text, _signature), ids in sorted(duplicates.items())
    ]
    paragraph = (
        f"{text_count} formula text{'s appear' if text_count != 1 else ' appears'} "
        "verbatim on more than one calculated metric. Identical formulas are a "
        "red flag for accidental copy-paste rather than intentional duplication."
    )
    return [
        make_finding(
            ctx,
            title=f"{text_count} repeated formula text{'s' if text_count != 1 else ''}",
            paragraph=paragraph,
            extra_blocks=[FindingBlock(kind="components", items=items)],
        )
    ]


# ---------------------------------------------------------------------------
# CALC-022: deprecated allocations (registered but not in default packs)
# ---------------------------------------------------------------------------


_DEPRECATED_ALLOCATIONS = {"linear-deprecated", "even-deprecated"}


@register_check("calc_deprecated_allocations", params={"deprecated_allocations": STRING_LIST})
def check_calc_deprecated_allocations(impl: Implementation, ctx: RuleContext) -> list[Finding]:
    """Fire on calc metrics still using deprecated allocation values.

    The deprecated set is a placeholder; real values land when CJA / AA
    formally retires named allocations. Operators can override via params.
    """
    deprecated = set(ctx.params.get("deprecated_allocations", _DEPRECATED_ALLOCATIONS))
    hits = [cm for cm in impl.calculated_metrics if cm.allocation in deprecated]
    if not hits:
        return []
    items = [f"{cm.id} allocation={cm.allocation}" for cm in hits]
    paragraph = (
        f"{len(hits)} calculated metric{'s use' if len(hits) != 1 else ' uses'} a "
        "deprecated allocation value. Deprecated allocations may behave "
        "unpredictably or be removed in a future platform release."
    )
    return [
        make_finding(
            ctx,
            title=f"{len(hits)} deprecated allocation{'s' if len(hits) != 1 else ''}",
            paragraph=paragraph,
            extra_blocks=[FindingBlock(kind="components", items=items)],
        )
    ]


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _near_duplicate_candidates(
    reference_sets: list[frozenset[str]], threshold: float
) -> Iterator[tuple[int, int]]:
    """Return deterministic candidate pairs that can meet ``threshold``.

    The sets must be distinct; the caller merges metrics with equal sets first.
    A non-positive threshold intentionally falls back to all pairs because
    disjoint sets meet that threshold under the historical implementation.
    """
    if threshold <= 0:
        for left in range(len(reference_sets)):
            for right in range(left + 1, len(reference_sets)):
                yield left, right
        return

    freq = Counter(ref for refs in reference_sets for ref in refs)
    ordered = [sorted(refs, key=lambda ref: (freq[ref], ref)) for refs in reference_sets]

    def prefix_len(size: int) -> int:
        return max(1, min(size, size - math.ceil(threshold * size - 1e-9) + 1))

    # For each reference, group the sets by size and by its position in the set,
    # so one bound decides for the whole group. Indexes in a group ascend.
    postings: dict[str, dict[tuple[int, int], list[int]]] = defaultdict(dict)
    for index, refs in enumerate(ordered):
        size = len(refs)
        for position, ref in enumerate(refs[: prefix_len(size)]):
            if freq[ref] > 1:  # a reference of one set makes no pair
                postings[ref].setdefault((size, position), []).append(index)
    for left, refs in enumerate(ordered):
        size = len(refs)
        rights: set[int] = set()
        for position, ref in enumerate(refs[: prefix_len(size)]):
            if freq[ref] == 1:
                continue
            for (other_size, other_position), members in postings[ref].items():
                if members[-1] <= left:
                    continue
                # If this is the first reference that both sets share, they can
                # share only what follows it in both.
                shared = size - position
                if other_size - other_position < shared:
                    shared = other_size - other_position
                if shared == size == other_size:
                    shared -= 1  # the sets are distinct
                if shared / (size + other_size - shared) >= threshold:
                    if members[0] > left:
                        rights.update(members)
                    else:
                        rights.update(members[bisect_right(members, left) :])
        yield from ((left, right) for right in sorted(rights))


def _jaccard(left: frozenset[str], right: frozenset[str]) -> float:
    shared = len(left & right)
    return shared / (len(left) + len(right) - shared)
