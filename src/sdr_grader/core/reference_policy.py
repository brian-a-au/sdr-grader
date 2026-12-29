"""Pure inventory comparison and narrow grading eligibility for references.

Exclusions retain unresolved status. They never augment inventory or rewrite
canonical references, which remain available to every other check.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, NamedTuple

from sdr_grader.core.models import Component, Implementation

POLICY_PARAM = "exclude_unresolved_calculated_metric_segments"
REFERENCE_CHECKS = frozenset({"broken_references", "calc_formula_broken_refs"})
# CJA metrics that every data view has. Their IDs carry the names of Adobe
# Analytics; the data view calls them Events, Sessions and People.
# https://developer.adobe.com/cja-apis/docs/endpoints/metrics/
CJA_CORE_METRICS = frozenset({"metrics/occurrences", "metrics/visits", "metrics/visitors"})
# More CJA components that every data view has. Customer dimensions also live
# under variables/, so only clear Adobe names are here.
_CJA_BUILT_IN = re.compile(
    r"(?:metrics/adobe_|(?:dimensions|variables)/(?:adobe_|daterange|timepart))", re.IGNORECASE
)


class ReferenceCandidate(NamedTuple):
    consumer_kind: str
    consumer_id: str
    target_id: str


@dataclass(frozen=True)
class ReferenceAssessment:
    resolved: tuple[ReferenceCandidate, ...]
    unresolved_scoring: tuple[ReferenceCandidate, ...]
    excluded: tuple[ReferenceCandidate, ...]

    @property
    def not_assessed(self) -> bool:
        """Only an excluded-only population changes existing applicability."""
        return bool(self.excluded) and not (self.resolved or self.unresolved_scoring)


def is_platform_built_in(platform: str, ref: str) -> bool:
    """Return whether ``ref`` is the ID of a CJA component that Adobe supplies."""
    return platform == "cja" and (ref in CJA_CORE_METRICS or _CJA_BUILT_IN.match(ref) is not None)


def is_supplied_by_adobe(impl: Implementation, component: Component) -> bool:
    """Return whether Adobe, and not the customer, made ``component`` and named it.

    On CJA its ID shows that. The AA adapter marks such a component, and one
    without the mark is the customer's.
    """
    return component.platform_specific.get("aa_builtin") is True or is_platform_built_in(
        impl.platform, component.id
    )


def assess_references(
    impl: Implementation, *, check_name: str, params: Mapping[str, Any]
) -> ReferenceAssessment:
    """Partition canonical candidates, preserving order and duplicate occurrences.

    Known IDs deliberately use the existing untyped inventory union. The policy
    applies afterward, only with an explicit boolean opt-in and unambiguous
    normalized segment typing on a uniquely identified calculated metric.
    A shortened ID that is not known is no candidate, because a missing
    component and an existing one look the same.
    """
    if check_name not in REFERENCE_CHECKS:
        raise ValueError(f"unsupported reference check: {check_name!r}")
    known = {
        item.id
        for collection in (
            impl.metrics,
            impl.dimensions,
            impl.derived_fields,
            impl.segments,
            impl.calculated_metrics,
        )
        for item in collection
    } | impl.available_reference_ids
    consumer_counts = Counter(cm.id for cm in impl.calculated_metrics)
    # Without the segments of the export nobody can check these references either.
    enabled = params.get(POLICY_PARAM) is True or "segments" in impl.missing_families
    resolved: list[ReferenceCandidate] = []
    scoring: list[ReferenceCandidate] = []
    excluded: list[ReferenceCandidate] = []

    if check_name == "broken_references":
        for segment in impl.segments:
            for ref in segment.references:
                candidate = ReferenceCandidate("segment", segment.id, ref)
                if ref in known or is_platform_built_in(impl.platform, ref):
                    resolved.append(candidate)
                elif ref not in segment.shortened_references:
                    scoring.append(candidate)
    for cm in impl.calculated_metrics:
        for ref in cm.references:
            candidate = ReferenceCandidate("calc_metric", cm.id, ref)
            if ref in known or is_platform_built_in(impl.platform, ref):
                resolved.append(candidate)
                continue
            if ref in cm.shortened_references:
                continue
            classification = cm.reference_classifications.get(ref)
            if (
                enabled
                and consumer_counts[cm.id] == 1
                and classification is not None
                and classification.kinds == frozenset({"segment"})
                and not classification.blockers
            ):
                excluded.append(candidate)
            else:
                scoring.append(candidate)
    return ReferenceAssessment(tuple(resolved), tuple(scoring), tuple(excluded))
