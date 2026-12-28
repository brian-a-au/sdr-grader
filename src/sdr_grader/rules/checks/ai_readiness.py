"""AI-readiness checks: are names and descriptions usable as agent context?

Every check measures a ratio against a YAML threshold. The description
checks divide by components that have a description, because missing
descriptions are graded by the reused `*missing_descriptions` checks.
"""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Callable, Iterable
from typing import TYPE_CHECKING, Any

from sdr_grader.core.models import CalculatedMetric, Component
from sdr_grader.render import Finding, FindingBlock
from sdr_grader.rules.checks._helpers import (
    make_finding,
    normalize_text,
    percent_text,
    text_key,
)
from sdr_grader.rules.params import NON_NEGATIVE_INT, RATIO, REGEX_LIST, STRING_LIST, TARGETS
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
    "test", "testing", "temp", "tmp", "xxx", "fixme", "placeholder", "description",
    "lorem ipsum",
]  # fmt: skip
# A description that opens with one of these markers and a colon or dash
# ("TODO: write this") is a note to the author, not an explanation.
_DEFAULT_PLACEHOLDER_PREFIXES = ["todo", "tbd", "fixme"]
# A colon, an en or em dash, or a hyphen with a space on at least one side.
# A hyphen inside a word ("TBD-123", "todo-list") does not end a marker. The
# pattern matches no run of spaces before the separator, because such a run
# made the search take time that grew with the square of its length. The
# marker is compared without its spaces, so they need no match.
_MARKER_SEPARATOR = re.compile(r"[:\u2013\u2014]|\s-|-(?=\s|$)")


# Scripts written without spaces between words (Chinese, Japanese, Thai, Lao,
# Khmer, Myanmar). Character and word limits tuned for spaced scripts say
# nothing about them, so thin_descriptions does not judge such text.
_UNSPACED_SCRIPT = re.compile(
    "[\u0e00-\u0eff\u1000-\u109f\u1780-\u17ff\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff]"
)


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
            title=title.format(
                n=len(hits), s="" if len(hits) == 1 else "s", v="s" if len(hits) == 1 else ""
            ),
            paragraph=paragraph,
            distribution=(
                f"{len(hits)} of {len(population)} {population_noun} "
                f"({percent_text(len(hits) / len(population))}). "
                f"The rubric threshold is {percent_text(threshold)}."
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
        title="{n} description{s} that restate{v} the component name",
        paragraph=(
            "These descriptions repeat the component's name and add nothing to it. "
            "An AI agent choosing between components learns no more from them than "
            "from the name alone."
        ),
        population_noun="described components",
    )


@register_check(
    "placeholder_descriptions",
    params={
        "threshold": RATIO,
        "targets": TARGETS,
        "placeholders": STRING_LIST,
        "placeholder_prefixes": STRING_LIST,
    },
)
def check_placeholder_descriptions(impl: Implementation, ctx: RuleContext) -> list[Finding]:
    """Fire when too many descriptions are placeholders such as "TBD"."""
    threshold = float(ctx.params.get("threshold", 0.10))
    targets = list(ctx.params.get("targets", _ALL_TARGETS))
    placeholders = list(ctx.params.get("placeholders", _DEFAULT_PLACEHOLDERS))
    exact = {p.strip().casefold() for p in placeholders}
    keys = {text_key(p) for p in placeholders} - {""}
    prefix_keys = {
        text_key(p) for p in ctx.params.get("placeholder_prefixes", _DEFAULT_PLACEHOLDER_PREFIXES)
    } - {""}

    def is_placeholder(component: Any) -> bool:
        description = component.description.strip()
        if description.casefold() in exact or text_key(description) in keys:
            return True
        # The text before the first separator, compared the way whole values are.
        separator = _MARKER_SEPARATOR.search(description)
        return separator is not None and text_key(description[: separator.start()]) in prefix_keys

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
        if _UNSPACED_SCRIPT.search(description):
            return False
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


# Adobe Analytics names a new variable by its slot until someone renames it.
_DEFAULT_AA_LABEL_PATTERNS = [
    # The labels Adobe gives an enabled, unrenamed eVar, prop and event. Adobe
    # names a prop's entry and exit dimensions and an eVar's instances metric
    # after the parent, so they carry the same label.
    r"custom conversion[ _#-]*\d+( instances)?",
    r"(entry |exit )?custom insight[ _#-]*\d+",
    r"custom event[ _#-]*\d+",
    # Slot names people type. "Prop 65" and "Event 2024" are real words with a
    # number, so prop and event need the number attached.
    r"(custom )?e-?var[ _#-]*\d+",
    r"prop[_#-]*\d+",
    r"event[_#-]*\d+",
    r"(custom )?list ?(var|variable|prop)[ _#-]*\d+",
    r"hier(archy)?[ _#-]*\d+",
]
_SCHEMA_PATH_SEPARATORS = re.compile(r"[./]")


def _cja_default_labels(component: Any) -> set[str]:
    """Labels a CJA name has when nobody chose one: its ID or its schema field."""
    candidates = [component.id]
    schema_path = component.platform_specific.get("schemaPath")
    if isinstance(schema_path, str):
        parts = [part for part in _SCHEMA_PATH_SEPARATORS.split(schema_path) if part.strip()]
        candidates.extend(parts[-1:])
    return {candidate.strip().casefold() for candidate in candidates} - {""}


@register_check(
    "default_labels_unrenamed",
    params={
        "threshold": RATIO,
        "targets": TARGETS,
        "aa_default_label_patterns": REGEX_LIST,
    },
)
def check_default_labels_unrenamed(impl: Implementation, ctx: RuleContext) -> list[Finding]:
    """Fire when too many components still carry the label the platform gave them."""
    threshold = float(ctx.params.get("threshold", 0.20))
    targets = list(ctx.params.get("targets", ["dimensions", "metrics"]))
    patterns = [
        re.compile(pattern, re.IGNORECASE)
        for pattern in ctx.params.get("aa_default_label_patterns", _DEFAULT_AA_LABEL_PATTERNS)
    ]

    def is_default(component: Any) -> bool:
        if impl.platform == "aa":
            name = component.name.strip()
            return any(pattern.fullmatch(name) for pattern in patterns)
        return component.name.strip().casefold() in _cja_default_labels(component)

    return _ratio_finding(
        ctx,
        population=_targeted(impl, targets),
        matches=is_default,
        threshold=threshold,
        title="{n} component{s} still named by a default label",
        paragraph=(
            "These components keep the label the platform assigned: a variable slot "
            "in Adobe Analytics, or the component ID or schema field in Customer "
            "Journey Analytics. The label says where the data sits, not what it means, "
            "so an AI agent cannot match a business question to the component."
        ),
        population_noun="components",
    )


@register_check("cross_kind_name_collisions", params={"threshold": RATIO})
def check_cross_kind_name_collisions(impl: Implementation, ctx: RuleContext) -> list[Finding]:
    """Fire when too many dimensions and metrics share a name across kinds."""
    threshold = float(ctx.params.get("threshold", 0.05))
    derived_metrics = [c for c in impl.derived_fields if c.derived_kind == "metric"]
    derived_dimensions = [c for c in impl.derived_fields if c.derived_kind != "metric"]
    sides: dict[str, list[Component | CalculatedMetric]] = {
        "dimensions": [*impl.dimensions, *derived_dimensions],
        "metrics": [*impl.metrics, *derived_metrics, *impl.calculated_metrics],
    }
    ids_by_key: dict[str, dict[str, list[str]]] = {side: defaultdict(list) for side in sides}
    labels_by_key: dict[str, dict[str, list[str]]] = {side: defaultdict(list) for side in sides}
    for side, components in sides.items():
        for component in components:
            key = text_key(component.name)
            if key:
                ids_by_key[side][key].append(component.id)
                labels_by_key[side][key].append(f"{component.id} ({component.name})")
    shared = sorted(ids_by_key["dimensions"].keys() & ids_by_key["metrics"].keys())
    total = sum(len(components) for components in sides.values())
    colliding = sum(len(ids_by_key[side][key]) for side in sides for key in shared)
    if not total or colliding / total <= threshold:
        return []
    items = [
        f"{key!r} dimensions: {', '.join(sorted(labels_by_key['dimensions'][key]))}; "
        f"metrics: {', '.join(sorted(labels_by_key['metrics'][key]))}"
        for key in shared
    ]
    return [
        make_finding(
            ctx,
            title=(
                f"{len(shared)} name{'' if len(shared) == 1 else 's'} shared by a "
                "dimension and a metric"
            ),
            paragraph=(
                "A dimension and a metric (or calculated metric) carry the same name once "
                "case, spacing and punctuation are ignored. An AI agent mapping a question "
                "to a component cannot tell which one is meant."
            ),
            distribution=(
                f"{colliding} of {total} dimensions and metrics "
                f"({percent_text(colliding / total)}). "
                f"The rubric threshold is {percent_text(threshold)}."
            ),
            extra_blocks=[FindingBlock(kind="components", items=items)],
        )
    ]
