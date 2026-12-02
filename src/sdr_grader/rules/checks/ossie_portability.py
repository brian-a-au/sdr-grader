"""Ossie portability checks (PORT-001..PORT-004).

Each check compares a share of converter-reported outcomes with a YAML
threshold. Evidence validation and applicability live in
`core/ossie_portability.py`; the engine excludes these rules when the
evidence cannot be used, so a check only runs on assessed evidence.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from sdr_grader.core.ossie_portability import OssieAssessment, assess_ossie_portability
from sdr_grader.render import Finding, FindingBlock
from sdr_grader.rules.checks._helpers import make_finding
from sdr_grader.rules.params import RATIO
from sdr_grader.rules.registry import register_check

if TYPE_CHECKING:
    from sdr_grader.core.models import Implementation
    from sdr_grader.rules.engine import RuleContext

_PORTABLE = frozenset({"PORTABLE", "REWRITTEN"})


def _assessment(impl: Implementation, ctx: RuleContext, name: str) -> OssieAssessment:
    return ctx.ossie_assessment or assess_ossie_portability(impl, {name})[name]


def _percent(share: float) -> str:
    """A share as a percentage, with one decimal only when it is needed.

    A whole-number percentage would show one silent drop among hundreds of
    components as "0%" beside a threshold of 0%.
    """
    value = share * 100
    text = f"{value:.1f}".rstrip("0").rstrip(".")
    if text == "0" and value > 0:
        return "less than 0.1%"
    return f"{text}%"


def _share_finding(
    ctx: RuleContext,
    *,
    population: list[tuple[str, str, str]],
    listed: list[tuple[str, str, str]],
    share_of: int,
    limit: float,
    fires: bool,
    limit_text: str,
    paragraph: str,
) -> list[Finding]:
    if not fires:
        return []
    return [
        make_finding(
            ctx,
            title=ctx.rule_name,
            paragraph=paragraph,
            distribution=(
                f"{share_of} of {len(population)} ({_percent(share_of / len(population))}). "
                f"The rubric {limit_text} is {_percent(limit)}."
            ),
            extra_blocks=[
                FindingBlock(
                    kind="components",
                    items=[f"{kind}  {cid}  {outcome}" for kind, cid, outcome in sorted(listed)],
                )
            ],
        )
    ]


def _above_threshold(
    impl: Implementation,
    ctx: RuleContext,
    name: str,
    *,
    outcomes: frozenset[str],
    default: float,
    paragraph: str,
) -> list[Finding]:
    """Fire when the share of components with one of `outcomes` exceeds `threshold`."""
    threshold = float(ctx.params.get("threshold", default))
    assessment = _assessment(impl, ctx, name)
    population = list(assessment.outcomes)
    if assessment.not_assessed or not population:
        return []
    hits = [entry for entry in population if entry[2] in outcomes]
    return _share_finding(
        ctx,
        population=population,
        listed=hits,
        share_of=len(hits),
        limit=threshold,
        fires=len(hits) / len(population) > threshold,
        limit_text="threshold",
        paragraph=paragraph,
    )


@register_check("ossie_calc_metrics_portable", params={"min_share": RATIO})
def check_ossie_calc_metrics_portable(impl: Implementation, ctx: RuleContext) -> list[Finding]:
    """Fire when too few calculated metrics convert as PORTABLE or REWRITTEN."""
    min_share = float(ctx.params.get("min_share", 0.50))
    assessment = _assessment(impl, ctx, "ossie_calc_metrics_portable")
    population = [entry for entry in assessment.outcomes if entry[0] == "calculated_metric"]
    if assessment.not_assessed or not population:
        return []
    portable = [entry for entry in population if entry[2] in _PORTABLE]
    return _share_finding(
        ctx,
        population=population,
        listed=[entry for entry in population if entry[2] not in _PORTABLE],
        share_of=len(portable),
        limit=min_share,
        fires=len(portable) / len(population) < min_share,
        limit_text="minimum share",
        paragraph=(
            "Too few calculated metrics reach the Ossie model with a portable expression. "
            "The listed calculated metrics were reported with another outcome. A converter "
            "that carries descriptions only, with no feed binding, reports this for every "
            "calculated metric; that is expected and is not a defect in the implementation."
        ),
    )


@register_check("ossie_vendor_only_or_placeholder", params={"threshold": RATIO})
def check_ossie_vendor_only_or_placeholder(impl: Implementation, ctx: RuleContext) -> list[Finding]:
    """Fire when too many components survive only in vendor form or as a placeholder."""
    return _above_threshold(
        impl,
        ctx,
        "ossie_vendor_only_or_placeholder",
        outcomes=frozenset({"SURVIVED_VENDOR_ONLY", "PLACEHOLDER"}),
        default=0.50,
        paragraph=(
            "These components reach the Ossie model only in a vendor dialect or as a "
            "placeholder, so another tool cannot use their logic. A converter that carries "
            "descriptions only, with no feed binding, reports this for almost every "
            "component; that is expected and is not a defect in the implementation."
        ),
    )


@register_check("ossie_dropped_silent", params={"threshold": RATIO})
def check_ossie_dropped_silent(impl: Implementation, ctx: RuleContext) -> list[Finding]:
    """Fire when components are dropped with no diagnostic."""
    return _above_threshold(
        impl,
        ctx,
        "ossie_dropped_silent",
        outcomes=frozenset({"DROPPED_SILENT"}),
        default=0.0,
        paragraph=(
            "These components are missing from the Ossie model and the converter gave no "
            "warning. A converter must report what it drops; a silent drop leaves the "
            "model's reader with no way to know the component existed."
        ),
    )


@register_check("ossie_dropped_or_rejected", params={"threshold": RATIO})
def check_ossie_dropped_or_rejected(impl: Implementation, ctx: RuleContext) -> list[Finding]:
    """Fire when too many components are dropped with a diagnostic or rejected."""
    return _above_threshold(
        impl,
        ctx,
        "ossie_dropped_or_rejected",
        outcomes=frozenset({"DROPPED_DIAGNOSED", "REJECTED"}),
        default=0.10,
        paragraph=(
            "The converter reported these components as dropped with a diagnostic or as "
            "rejected. They do not reach the Ossie model."
        ),
    )
