"""Shared helpers for rules/checks/*.

See docs/CHECK_FUNCTION_GUIDE.md: check functions stay self-contained, but truly cross-cutting
formatting + iteration helpers belong here so each check module doesn't
re-derive the same conventions.
"""

from __future__ import annotations

import json
import unicodedata
from collections.abc import Iterable
from typing import TYPE_CHECKING, Any

from sdr_grader.core.exceptions import InvalidSnapshotError
from sdr_grader.core.structure_limits import validate_decoded_structure, validate_unicode_scalars
from sdr_grader.input.json_io import DuplicateJSONKeyError, unique_object
from sdr_grader.render import Finding, FindingBlock

if TYPE_CHECKING:
    from sdr_grader.core.models import Component, Implementation
    from sdr_grader.rules.engine import RuleContext


PLATFORM_NOUN = {"cja": "data view", "aa": "report suite"}


def category_display(slug: str) -> str:
    """Convert a rubric category slug to its human display name."""
    return slug.replace("_", " ")


def platform_noun(platform: str) -> str:
    return PLATFORM_NOUN.get(platform, "instance")


def all_components(impl: Implementation) -> list[Component]:
    """Metrics + dimensions + derived fields, in a stable order."""
    return [*impl.metrics, *impl.dimensions, *impl.derived_fields]


def all_component_ids(impl: Implementation) -> set[str]:
    return {c.id for c in all_components(impl)}


def all_calc_metric_ids(impl: Implementation) -> set[str]:
    return {cm.id for cm in impl.calculated_metrics}


def all_segment_ids(impl: Implementation) -> set[str]:
    return {s.id for s in impl.segments}


def collect_referenced_ids(impl: Implementation) -> set[str]:
    """Every component / segment / calc metric ID referenced by anything in impl."""
    referenced: set[str] = set()
    for seg in impl.segments:
        referenced.update(seg.references)
    for cm in impl.calculated_metrics:
        referenced.update(cm.references)
    referenced.update(impl.reference_aliases[ref] for ref in list(referenced)
                      if ref in impl.reference_aliases)
    return referenced


def percent_text(share: float) -> str:
    """A share as a percentage, with one decimal only when it is needed.

    A whole-number percentage would show one hit among hundreds of components
    as "0%" beside a threshold of 0%, and a threshold of 0.125 as "12%".
    """
    value = share * 100
    text = f"{value:.1f}".rstrip("0").rstrip(".")
    if text == "0" and value > 0:
        return "less than 0.1%"
    return f"{text}%"


def percent_of(numerator: int, denominator: int) -> str:
    """`numerator` of `denominator` as a percentage; "0%" when there is nothing to divide by."""
    if denominator <= 0:
        return "0%"
    return percent_text(numerator / denominator)


def join_with_and(parts: Iterable[str]) -> str:
    parts = list(parts)
    if not parts:
        return ""
    if len(parts) == 1:
        return parts[0]
    if len(parts) == 2:
        return f"{parts[0]} and {parts[1]}"
    return f"{', '.join(parts[:-1])}, and {parts[-1]}"


def compact(text: str) -> str:
    """Collapse a YAML-loaded multi-line string into a single line."""
    return " ".join(text.split())


def normalize_text(text: str) -> str:
    """Fold case and turn every run of punctuation or whitespace into one space.

    Letters, digits and combining marks of any script are kept, so vowel signs
    in scripts such as Thai or Devanagari stay part of their word. The text is
    put in Unicode NFC form first, so one name typed two ways compares equal.
    """
    folded = unicodedata.normalize("NFC", text.casefold())
    kept = (ch if unicodedata.category(ch)[0] in "LMN" else " " for ch in folded)
    return " ".join("".join(kept).split())


def text_key(text: str) -> str:
    """`normalize_text` with the spaces removed, for comparing labels."""
    return normalize_text(text).replace(" ", "")


def parse_platform_setting(
    value: object, *, label: str = "platform setting"
) -> dict[str, Any] | None:
    """Parse a CJA Data View setting value into a dict.

    `cja_auto_sdr` ships fields like `persistenceSetting` and
    `attributionSetting` as JSON-encoded strings (e.g.
    `'{"enabled": true, ...}'`) — or as the float `NaN` when the snapshot
    pandas pipeline encountered a missing value. Returns the parsed dict
    on success, or `None` for any value the rule should skip. Text that is
    JSON but repeats a key or exceeds the limits of embedded JSON is an
    error, as it is for definitions and tags.
    """
    if value is None or value == "":
        return None
    if isinstance(value, dict):
        return value
    if isinstance(value, str):
        try:
            parsed = json.loads(value, object_pairs_hook=unique_object)
        except json.JSONDecodeError:
            return None
        except DuplicateJSONKeyError:
            raise InvalidSnapshotError(f"{label} JSON contains duplicate object keys") from None
        except (ValueError, RecursionError) as exc:
            raise InvalidSnapshotError(f"{label} JSON exceeds decoder limits") from exc
        validate_decoded_structure(parsed, label=label)
        validate_unicode_scalars(parsed, label=label)
        return parsed if isinstance(parsed, dict) else None
    return None


def cycle_groups(graph: dict[str, list[str]]) -> list[list[str]]:
    """Strongly connected components of size >= 2, plus self-loops.

    Iterative Tarjan over sorted nodes and sorted, deduplicated
    neighbors, so the result is byte-stable no matter how the caller
    assembled the graph (sets, dicts, any insertion order). Each group
    is sorted; groups sort by first member. Edges pointing outside the
    graph's key set are ignored. Iterative so reference chains deeper
    than the recursion limit cannot crash a grading run.
    """
    nodes = sorted(graph)
    edges = {node: sorted(set(graph.get(node, []))) for node in nodes}

    index_of: dict[str, int] = {}
    lowlink: dict[str, int] = {}
    on_stack: set[str] = set()
    stack: list[str] = []
    groups: list[list[str]] = []
    counter = 0

    for root in nodes:
        if root in index_of:
            continue
        work: list[tuple[str, int]] = [(root, 0)]
        while work:
            node, edge_idx = work.pop()
            if edge_idx == 0:
                index_of[node] = counter
                lowlink[node] = counter
                counter += 1
                stack.append(node)
                on_stack.add(node)
            descended = False
            neighbors = edges[node]
            for i in range(edge_idx, len(neighbors)):
                nxt = neighbors[i]
                if nxt not in edges:
                    continue
                if nxt not in index_of:
                    work.append((node, i + 1))
                    work.append((nxt, 0))
                    descended = True
                    break
                if nxt in on_stack:
                    lowlink[node] = min(lowlink[node], index_of[nxt])
            if descended:
                continue
            if work:
                parent = work[-1][0]
                lowlink[parent] = min(lowlink[parent], lowlink[node])
            if lowlink[node] == index_of[node]:
                group: list[str] = []
                while True:
                    member = stack.pop()
                    on_stack.discard(member)
                    group.append(member)
                    if member == node:
                        break
                if len(group) > 1 or node in edges[node]:
                    groups.append(sorted(group))
    groups.sort()
    return groups


def make_finding(
    ctx: RuleContext,
    *,
    title: str,
    paragraph: str,
    distribution: str | None = None,
    extra_blocks: list[FindingBlock] | None = None,
) -> Finding:
    body: list[FindingBlock] = [FindingBlock(kind="paragraph", html=paragraph)]
    if distribution is not None:
        body.append(FindingBlock(kind="section", label="Distribution", body_html=distribution))
    if extra_blocks:
        body.extend(extra_blocks)
    if ctx.remediation:
        body.append(
            FindingBlock(
                kind="section",
                label="How to remediate",
                body_html=compact(ctx.remediation),
            )
        )
    return Finding(
        id=ctx.rule_id,
        severity=ctx.severity,  # type: ignore[arg-type]
        category=category_display(ctx.category),
        title=title,
        body=body,
    )
