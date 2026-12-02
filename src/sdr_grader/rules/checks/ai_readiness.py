"""AI-readiness checks: are names and descriptions usable as agent context?

Every check measures a ratio against a YAML threshold. The description
checks divide by components that have a description, because missing
descriptions are graded by the reused `*missing_descriptions` checks.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from typing import TYPE_CHECKING, Any

from sdr_grader.render import Finding, FindingBlock
from sdr_grader.rules.checks._helpers import make_finding, normalize_text, pct, text_key
from sdr_grader.rules.params import NON_NEGATIVE_INT, RATIO, STRING_LIST, TARGETS
from sdr_grader.rules.registry import register_check

if TYPE_CHECKING:
    from sdr_grader.core.models import Implementation
    from sdr_grader.rules.engine import RuleContext

_ALL_TARGETS = ["metrics", "dimensions", "derived_fields", "calculated_metrics", "segments"]
_DEFAULT_FILLER_WORDS = [
    "a", "an", "the", "of", "for", "to", "this", "is",
    "metric", "dimension", "segment", "value", "name", "number", "count",
]  # fmt: skip
_DEFAULT_PLACEHOLDERS = [
    "tbd", "todo", "n/a", "na", "none", "null", "-", "--", ".", "?",
    "test", "testing", "temp", "tmp", "xxx", "placeholder", "description", "lorem ipsum",
]  # fmt: skip


def _targeted(impl: Implementation, targets: Iterable[str]) -> list[Any]:
    """Components of the configured collections, each once, in configured order."""
    components: list[Any] = []
    for target in dict.fromkeys(targets):
        components.extend(getattr(impl, target, None) or [])
    return components


def _described(impl: Implementation, targets: Iterable[str]) -> list[Any]:
    return [c for c in _targeted(impl, targets) if c.description and c.description.strip()]


def _ratio_finding(
    ctx: RuleContext,
    *,
    population: list[Any],
    matches: Callable[[Any], bool],
    threshold: float,
    title: str,
    paragraph: str,
    population_noun: str,
) -> list[Finding]:
    """Fire when the share of `population` satisfying `matches` exceeds `threshold`."""
    if not population:
        return []
    hits = [c for c in population if matches(c)]
    if len(hits) / len(population) <= threshold:
        return []
    return [
        make_finding(
            ctx,
            title=title.format(n=len(hits), s="" if len(hits) == 1 else "s"),
            paragraph=paragraph,
            distribution=(
                f"{len(hits)} of {len(population)} {population_noun} "
                f"({pct(len(hits), len(population))}%). "
                f"The rubric threshold is {round(threshold * 100)}%."
            ),
            extra_blocks=[
                FindingBlock(kind="components", items=sorted(f"{c.id}  {c.name}" for c in hits))
            ],
        )
    ]


@register_check(
    "description_echoes_name",
    params={"threshold": RATIO, "targets": TARGETS, "filler_words": STRING_LIST},
)
def check_description_echoes_name(impl: Implementation, ctx: RuleContext) -> list[Finding]:
    """Fire when too many descriptions only restate the component's name."""
    threshold = float(ctx.params.get("threshold", 0.20))
    targets = list(ctx.params.get("targets", _ALL_TARGETS))
    filler = {normalize_text(w) for w in ctx.params.get("filler_words", _DEFAULT_FILLER_WORDS)}

    def echoes(component: Any) -> bool:
        words = normalize_text(component.description).split()
        allowed = set(normalize_text(component.name).split()) | filler
        return bool(words) and all(word in allowed for word in words)

    return _ratio_finding(
        ctx,
        population=_described(impl, targets),
        matches=echoes,
        threshold=threshold,
        title="{n} description{s} only restate the component name",
        paragraph=(
            "These descriptions repeat the component's name and add nothing to it. "
            "An AI agent choosing between components learns no more from them than "
            "from the name alone."
        ),
        population_noun="described components",
    )


@register_check(
    "placeholder_descriptions",
    params={"threshold": RATIO, "targets": TARGETS, "placeholders": STRING_LIST},
)
def check_placeholder_descriptions(impl: Implementation, ctx: RuleContext) -> list[Finding]:
    """Fire when too many descriptions are placeholders such as "TBD"."""
    threshold = float(ctx.params.get("threshold", 0.10))
    targets = list(ctx.params.get("targets", _ALL_TARGETS))
    placeholders = list(ctx.params.get("placeholders", _DEFAULT_PLACEHOLDERS))
    exact = {p.strip().casefold() for p in placeholders}
    keys = {text_key(p) for p in placeholders} - {""}

    def is_placeholder(component: Any) -> bool:
        description = component.description
        return description.strip().casefold() in exact or text_key(description) in keys

    return _ratio_finding(
        ctx,
        population=_described(impl, targets),
        matches=is_placeholder,
        threshold=threshold,
        title="{n} placeholder description{s}",
        paragraph=(
            "These description fields hold a placeholder instead of an explanation. "
            "A placeholder reads as documented to a coverage count and gives an AI "
            "agent wrong or empty context."
        ),
        population_noun="described components",
    )


@register_check(
    "thin_descriptions",
    params={
        "threshold": RATIO,
        "targets": TARGETS,
        "min_chars": NON_NEGATIVE_INT,
        "min_words": NON_NEGATIVE_INT,
    },
)
def check_thin_descriptions(impl: Implementation, ctx: RuleContext) -> list[Finding]:
    """Fire when too many present descriptions are too short to explain anything."""
    threshold = float(ctx.params.get("threshold", 0.30))
    targets = list(ctx.params.get("targets", _ALL_TARGETS))
    min_chars = int(ctx.params.get("min_chars", 20))
    min_words = int(ctx.params.get("min_words", 3))

    def is_thin(component: Any) -> bool:
        description = component.description.strip()
        return len(description) < min_chars or len(normalize_text(description).split()) < min_words

    return _ratio_finding(
        ctx,
        population=_described(impl, targets),
        matches=is_thin,
        threshold=threshold,
        title="{n} description{s} too short to explain the component",
        paragraph=(
            f"These descriptions are shorter than {min_chars} characters or {min_words} "
            "words. A description that short rarely says what is measured, in which "
            "unit, or when to use the component."
        ),
        population_noun="described components",
    )
