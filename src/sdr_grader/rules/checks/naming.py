"""Naming consistency checks (NAME-001..NAME-004)."""

from __future__ import annotations

import re
from collections import Counter
from typing import TYPE_CHECKING

from markupsafe import Markup

from sdr_grader.core.reference_policy import is_platform_built_in, is_supplied_by_adobe
from sdr_grader.render import Finding, FindingBlock
from sdr_grader.rules.checks._helpers import (
    all_components,
    make_finding,
    percent_of,
    percent_text,
)
from sdr_grader.rules.params import OPTIONAL_STRING, RATIO, REGEX, SYNONYM_GROUPS, TARGET, TARGETS
from sdr_grader.rules.registry import register_check

if TYPE_CHECKING:
    from sdr_grader.core.models import Component, Implementation
    from sdr_grader.rules.engine import RuleContext


# ---------------------------------------------------------------------------
# NAME-001: prefix consistency
# ---------------------------------------------------------------------------


_PREFIX_RE = re.compile(r"^([a-z]{1,5}[_-])", re.IGNORECASE)


@register_check(
    "prefix_consistency",
    params={"target": TARGET, "tag_filter": OPTIONAL_STRING, "min_consistency": RATIO},
)
def check_prefix_consistency(
    impl: Implementation, ctx: RuleContext
) -> list[Finding]:
    """Fire when a component group's prefix consistency falls below threshold.

    Adobe chose the IDs of the CJA components that every data view has, e.g.,
    ``variables/adobe_event_depth``. They show no convention of the customer,
    who cannot rename them either.
    """
    target = ctx.params.get("target", "dimensions")
    tag_filter = ctx.params.get("tag_filter")
    threshold = float(ctx.params.get("min_consistency", 0.80))

    pool = [
        c
        for c in _filter_pool(impl, target, tag_filter)
        if not is_platform_built_in(impl.platform, c.id)
    ]
    if len(pool) < 5:
        return []  # too small to call

    prefixes = [_extract_prefix(c.id) for c in pool]
    counts = Counter([p for p in prefixes if p])
    if not counts:
        return []
    dominant_prefix, dominant_count = counts.most_common(1)[0]
    consistency = dominant_count / len(pool)
    if consistency >= threshold:
        return []

    outliers = [
        c for c, p in zip(pool, prefixes, strict=True) if p != dominant_prefix
    ]
    items = [
        f"{c.id} (expected: {dominant_prefix}{_strip_existing_prefix(c.id)})"
        for c in outliers
    ]
    paragraph = Markup(
        '{} of {} follow the <span class="mono">{}</span> prefix convention. '
        "The rubric expects ≥ {}. {} component{} from the established pattern."
    ).format(
        percent_text(consistency),
        _target_display(target, tag_filter),
        dominant_prefix,
        percent_text(threshold),
        len(outliers),
        "s diverge" if len(outliers) != 1 else " diverges",
    )
    return [
        make_finding(
            ctx,
            title=(
                f"Inconsistent prefix convention in "
                f"{_target_display(target, tag_filter)}"
            ),
            paragraph=paragraph,
            extra_blocks=[FindingBlock(kind="components", items=items)] if items else None,
        )
    ]


# ---------------------------------------------------------------------------
# NAME-002: whitespace / special chars in IDs
# ---------------------------------------------------------------------------


_DEFAULT_ID_PATTERN = r"^[A-Za-z0-9_/.\-]+$"
# Adobe writes the organization into the IDs of CJA segments and calculated
# metrics, e.g., `s300000001_66b1f0@AdobeOrg_5f2c`. Nobody can rename them.
_ADOBE_ORG = "@AdobeOrg"


@register_check("regex_match_id", params={"pattern": REGEX, "targets": TARGETS})
def check_regex_match_id(
    impl: Implementation, ctx: RuleContext
) -> list[Finding]:
    """Fire when component IDs don't match the allowed pattern."""
    pattern_str = ctx.params.get("pattern", _DEFAULT_ID_PATTERN)
    targets: list[str] = list(
        ctx.params.get(
            "targets",
            ["metrics", "dimensions", "derived_fields", "calculated_metrics", "segments"],
        )
    )
    pattern = re.compile(pattern_str)

    violators: list[tuple[str, str]] = []  # (id, target)
    for target in targets:
        items = getattr(impl, target, None) or []
        for item in items:
            matched = pattern.match(item.id) or pattern.match(item.id.replace(_ADOBE_ORG, ""))
            # `$` also matches before a final newline, so name that case.
            if item.id.endswith("\n") or not matched:
                violators.append((item.id, target))

    if not violators:
        return []

    items = [f"{ident}  ({target})" for ident, target in violators]
    paragraph = Markup(
        '{} ID{} not match the allowed pattern <span class="mono">{}</span>. '
        "Whitespace or special characters in IDs break tooling that splits on "
        "whitespace, embeds IDs in URLs, or stores them as filename fragments."
    ).format(
        len(violators),
        "s do" if len(violators) != 1 else " does",
        pattern_str,
    )
    return [
        make_finding(
            ctx,
            title=f"{len(violators)} ID{'s' if len(violators) != 1 else ''} fail the ID pattern",
            paragraph=paragraph,
            extra_blocks=[FindingBlock(kind="components", items=items)],
        )
    ]


# ---------------------------------------------------------------------------
# NAME-003: casing consistency
# ---------------------------------------------------------------------------


@register_check(
    "casing_consistency",
    params={"target": TARGET, "tag_filter": OPTIONAL_STRING, "min_consistency": RATIO},
)
def check_casing_consistency(
    impl: Implementation, ctx: RuleContext
) -> list[Finding]:
    """Fire when component names mix casing styles beyond a tolerance.

    Only the names that the customer chose count. Adobe writes its own names in
    Title Case, which says nothing about the convention of the customer.
    """
    target = ctx.params.get("target", "dimensions")
    tag_filter = ctx.params.get("tag_filter")
    threshold = float(ctx.params.get("min_consistency", 0.80))

    pool = [
        c for c in _filter_pool(impl, target, tag_filter) if not is_supplied_by_adobe(impl, c)
    ]
    if len(pool) < 5:
        return []

    if not any(_classify_casing(c.name) for c in pool):
        return []  # no name shows a style; lowercase words alone do not
    fits = [_casing_styles(c.name) for c in pool]
    counts = Counter(style for styles in fits for style in styles)
    # A tie goes to the first style of _STYLES, whatever the order of the names.
    dominant_style = max(_STYLES, key=lambda style: counts[style])
    dominant_count = counts[dominant_style]
    consistency = dominant_count / len(pool)
    if consistency >= threshold:
        return []

    outliers = [
        c for c, styles in zip(pool, fits, strict=True) if dominant_style not in styles
    ]
    items = [f"{c.id}  name={c.name!r}" for c in outliers]
    paragraph = (
        f"{percent_of(dominant_count, len(pool))} of "
        f"{_target_display(target, tag_filter)} use {dominant_style}. The "
        f"rubric expects ≥ {percent_text(threshold)} on a single casing style. "
        f"{len(outliers)} component name{'s diverge' if len(outliers) != 1 else ' diverges'}."
    )
    return [
        make_finding(
            ctx,
            title=(
                f"Inconsistent casing in {_target_display(target, tag_filter)}"
            ),
            paragraph=paragraph,
            extra_blocks=[FindingBlock(kind="components", items=items)],
        )
    ]


# ---------------------------------------------------------------------------
# NAME-004: semantic inconsistency (synonym mixing)
# ---------------------------------------------------------------------------


_DEFAULT_SYNONYM_GROUPS: list[list[str]] = [
    ["user", "visitor"],
    ["page", "screen"],
    ["session", "visit"],
    ["product", "item", "sku"],
    ["customer", "member", "subscriber"],
    # Adobe-domain pairs from the May 2026 rubric audit. `event/conversion`
    # was deliberately excluded — `event` is an AA platform primitive that
    # legitimately coexists with `conversion` in component names.
    ["revenue", "sales"],
    ["cart", "basket"],
    ["order", "transaction"],
    ["purchase", "checkout"],
]


@register_check("semantic_consistency", params={"synonym_groups": SYNONYM_GROUPS})
def check_semantic_consistency(
    impl: Implementation, ctx: RuleContext
) -> list[Finding]:
    """Fire when names the customer chose mix synonyms from the same group."""
    raw_groups = ctx.params.get("synonym_groups") or _DEFAULT_SYNONYM_GROUPS
    groups: list[list[str]] = [[w.lower() for w in grp] for grp in raw_groups]

    haystack = _names_haystack(impl)
    token_counts = Counter(_WORD_RE.findall(haystack))
    conflicts: list[tuple[list[str], dict[str, int]]] = []
    for group in groups:
        counts = {word: _count_word(haystack, word, token_counts) for word in group}
        present = {w: c for w, c in counts.items() if c > 0}
        if len(present) >= 2:
            conflicts.append((group, present))

    if not conflicts:
        return []

    items = []
    for group, counts in conflicts:
        rendered = ", ".join(f"{w}: {c}" for w, c in sorted(counts.items()))
        items.append(f"[{', '.join(group)}] -> {rendered}")
    paragraph = (
        f"{len(conflicts)} synonym group{'s appear' if len(conflicts) != 1 else ' appears'} "
        "in component names with multiple terms in active use. Inconsistent "
        "vocabulary forces analysts to learn each team's idiolect; downstream "
        "tooling and segmentation drift apart over time."
    )
    return [
        make_finding(
            ctx,
            title=(
                f"Mixed synonym usage in {len(conflicts)} group"
                f"{'s' if len(conflicts) != 1 else ''}"
            ),
            paragraph=paragraph,
            extra_blocks=[FindingBlock(kind="components", items=items)],
        )
    ]


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _filter_pool(
    impl: Implementation, target: str, tag_filter: str | None
) -> list[Component]:
    components = getattr(impl, target, None) or []
    if tag_filter:
        return [c for c in components if tag_filter in (c.tags or [])]
    return list(components)


def _extract_prefix(component_id: str) -> str | None:
    # Trim any "namespace/" prefix the platform adds (e.g. variables/, metrics/).
    bare = component_id.rsplit("/", 1)[-1]
    match = _PREFIX_RE.match(bare)
    return match.group(1) if match else None


def _strip_existing_prefix(component_id: str) -> str:
    bare = component_id.rsplit("/", 1)[-1]
    match = _PREFIX_RE.match(bare)
    return bare[match.end():] if match else bare


def _target_display(target: str, tag_filter: str | None) -> str:
    target_label = {
        "metrics": "metrics",
        "dimensions": "dimensions",
        "derived_fields": "derived fields",
    }.get(target, target.replace("_", " "))
    if tag_filter:
        return f"{tag_filter} {target_label}"
    return target_label


_CAMEL_RE = re.compile(r"^[a-z]+(?:[A-Z][a-z0-9]*)+$")
_SNAKE_RE = re.compile(r"^[a-z][a-z0-9]*(?:_[a-z0-9]+)+$")
_KEBAB_RE = re.compile(r"^[a-z][a-z0-9]*(?:-[a-z0-9]+)+$")
_PASCAL_RE = re.compile(r"^(?:[A-Z][a-z0-9]*)+$")
_SCREAMING_RE = re.compile(r"^[A-Z][A-Z0-9_]*$")


_STYLES = (
    "Title Case",
    "PascalCase",
    "SCREAMING_SNAKE",
    "snake_case",
    "camelCase",
    "kebab-case",
    "lowercase phrase",
)
_CAPITALIZED_WORD_RE = re.compile(r"^[A-Z][a-z0-9]*$")
_UPPERCASE_WORD_RE = re.compile(r"^[A-Z][A-Z0-9]*$")
_LOWERCASE_WORD_RE = re.compile(r"^[a-z][a-z0-9]*$")


def _casing_styles(name: str) -> tuple[str, ...]:
    """Every style that a name fits.

    One word shows no separator, so it fits each style that starts like it: "Page"
    fits "Page Name" and "PageName", and "page" fits "page_name" and "pageName".
    """
    stripped = name.strip()
    if _UPPERCASE_WORD_RE.match(stripped):
        return ("Title Case", "PascalCase", "SCREAMING_SNAKE")
    if _CAPITALIZED_WORD_RE.match(stripped):
        return ("Title Case", "PascalCase")
    if _LOWERCASE_WORD_RE.match(stripped):
        return ("snake_case", "camelCase", "kebab-case", "lowercase phrase")
    style = _classify_casing(name)
    return (style,) if style else ()


def _classify_casing(name: str) -> str | None:
    if not name:
        return None
    stripped = name.strip()
    if not stripped:
        return None
    if " " in stripped:
        # Heuristic: Title Case Words vs lowercase phrases.
        first = stripped.split()[0]
        return "Title Case" if first[:1].isupper() else "lowercase phrase"
    if _CAMEL_RE.match(stripped):
        return "camelCase"
    if _PASCAL_RE.match(stripped):
        return "PascalCase"
    if _SNAKE_RE.match(stripped):
        return "snake_case"
    if _KEBAB_RE.match(stripped):
        return "kebab-case"
    if _SCREAMING_RE.match(stripped):
        return "SCREAMING_SNAKE"
    return None


def _names_haystack(impl: Implementation) -> str:
    """Join the names that the customer chose.

    An ID is not a name: CJA keeps ``metrics/visits`` for the metric it calls
    Sessions. Neither is that name a choice of the customer.
    """
    parts: list[str] = []
    for c in all_components(impl):
        if not is_supplied_by_adobe(impl, c):
            parts.append(c.name)
    for s in impl.segments:
        parts.append(s.name)
    for cm in impl.calculated_metrics:
        parts.append(cm.name)
    return " | ".join(parts).lower()


_WORD_RE = re.compile(r"\w+")


def _count_word(haystack: str, word: str, token_counts: Counter[str]) -> int:
    # For a word made only of \w characters, a `\bword s?\b` match is exactly
    # a whole \w+ token equal to `word` or `word + "s"`, so one tokenizing pass
    # over the haystack serves every such word. Other words keep the regex.
    if _WORD_RE.fullmatch(word):
        return token_counts[word] + token_counts[word + "s"]
    return len(re.findall(rf"\b{re.escape(word)}s?\b", haystack))
