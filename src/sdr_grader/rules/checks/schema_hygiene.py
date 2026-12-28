"""Schema hygiene checks (SCH-001..SCH-009).

Each rule is registered by its `check:` name in the YAML rubric; the YAML
names and Python function names are intentionally decoupled so a single
function can serve multiple rule definitions if needed.
"""

from __future__ import annotations

import math
import re
from collections import defaultdict
from collections.abc import Sequence
from typing import TYPE_CHECKING, Any

from markupsafe import Markup

from sdr_grader.core.booleans import parse_boolean
from sdr_grader.core.exceptions import InvalidSnapshotError
from sdr_grader.core.reference_policy import (
    POLICY_PARAM,
    assess_references,
    is_platform_built_in,
)
from sdr_grader.render import Finding, FindingBlock
from sdr_grader.rules.checks._helpers import (
    all_component_ids,
    all_components,
    collect_referenced_ids,
    cycle_groups,
    join_with_and,
    make_finding,
    parse_platform_setting,
    percent_of,
    percent_text,
    platform_noun,
)
from sdr_grader.rules.params import LITERAL_BOOLEAN, NON_NEGATIVE_INT, RATIO, TARGETS
from sdr_grader.rules.registry import register_check

if TYPE_CHECKING:
    from sdr_grader.core.models import Component, Implementation
    from sdr_grader.rules.engine import RuleContext


# ---------------------------------------------------------------------------
# SCH-003: missing descriptions
# ---------------------------------------------------------------------------


@register_check("missing_descriptions", params={"threshold": RATIO, "targets": TARGETS})
def check_missing_descriptions(
    impl: Implementation, ctx: RuleContext
) -> list[Finding]:
    """Fire when the rate of components missing descriptions exceeds threshold."""
    threshold = float(ctx.params.get("threshold", 0.10))
    targets: list[str] = list(
        ctx.params.get("targets", ["metrics", "dimensions", "derived_fields"])
    )

    breakdown = missing_description_breakdown(impl, targets)
    over = [(t, m, n) for t, m, n in breakdown if (m / n) > threshold]
    if not over:
        return []

    total_missing = sum(m for _, m, _ in over)
    parts_str = join_with_and([f"{m} {_human_target(t)}" for t, m, _ in over])
    paragraph = Markup(
        '{} in this {} have empty <span class="mono">description</span> fields. '
        "Descriptions are the primary way new analysts and AI agents understand "
        "what a component measures; missing descriptions force readers to infer "
        "intent from names alone, which is frequently wrong."
    ).format(parts_str, platform_noun(impl.platform))
    distribution = " ".join(
        f"{_human_target(t).title()}: {m} of {n} missing ({percent_of(m, n)})."
        for t, m, n in over
    ) + f" The rubric threshold is {percent_text(threshold)}."
    return [
        make_finding(
            ctx,
            title=f"{total_missing} components lack descriptions",
            paragraph=paragraph,
            distribution=distribution,
        )
    ]


def missing_description_breakdown(
    impl: Implementation, targets: Sequence[str]
) -> list[tuple[str, int, int]]:
    """Measure SCH-003's configured populations in configured order."""
    breakdown: list[tuple[str, int, int]] = []
    for target in targets:
        components = getattr(impl, target, None)
        if not components:
            continue
        total = len(components)
        missing = sum(1 for c in components if not c.description)
        breakdown.append((target, missing, total))
    return breakdown


# ---------------------------------------------------------------------------
# SCH-001: duplicate component names within the same component type
# ---------------------------------------------------------------------------


@register_check(
    "duplicate_component_names",
    params={"targets": TARGETS, "ignore_builtin_only": LITERAL_BOOLEAN},
)
def check_duplicate_component_names(
    impl: Implementation, ctx: RuleContext
) -> list[Finding]:
    """Fire when components within the same type share a `name` value.

    A derived metric is compared with the metrics and a derived dimension with the
    dimensions, because users see them in the same lists.
    """
    targets: list[str] = list(
        ctx.params.get("targets", ["metrics", "dimensions", "derived_fields"])
    )
    # A name shared only by Adobe built-in components cannot be fixed by the
    # customer. The AA adapter marks built-ins; an unmarked component is not one.
    ignore_builtin_only = bool(ctx.params.get("ignore_builtin_only", False))
    duplicates: list[tuple[str, str, list[str]]] = []  # (target, name, component_ids)
    groups: dict[tuple[str, str], list[Any]] = defaultdict(list)
    for target in dict.fromkeys(targets):
        for c in getattr(impl, target, None) or []:
            kind = f"{c.derived_kind}s" if getattr(c, "derived_kind", None) else target
            groups[kind, c.name.strip().lower()].append(c)
    for (kind, normalized), members in groups.items():
        if len(members) < 2:
            continue
        if ignore_builtin_only and all(
            c.platform_specific.get("aa_builtin") is True for c in members
        ):
            continue
        derived_only = all(getattr(c, "derived_kind", None) for c in members)
        label = "derived_fields" if derived_only else kind
        duplicates.append((label, normalized, sorted(c.id for c in members)))

    if not duplicates:
        return []

    duplicates.sort()
    items = [
        f"{_human_target(target)}: {name!r} shared by {len(ids)} components ({', '.join(ids)})"
        for target, name, ids in duplicates
    ]
    paragraph = (
        f"{len(duplicates)} component name{'s are' if len(duplicates) != 1 else ' is'} "
        "shared across multiple distinct components. Duplicate names produce subtly "
        "different numbers in different reports and surface as “the dashboards "
        "disagree” complaints from executives."
    )
    return [
        make_finding(
            ctx,
            title=(
                f"{len(duplicates)} duplicate component "
                f"{'names' if len(duplicates) != 1 else 'name'}"
            ),
            paragraph=paragraph,
            extra_blocks=[FindingBlock(kind="components", items=items)],
        )
    ]


# ---------------------------------------------------------------------------
# SCH-002: broken references (segments / calc metrics referencing missing IDs)
# ---------------------------------------------------------------------------


@register_check("broken_references", params={POLICY_PARAM: LITERAL_BOOLEAN})
def check_broken_references(
    impl: Implementation, ctx: RuleContext
) -> list[Finding]:
    """Report references unresolved by the exported inventory and known aliases."""
    assessment = ctx.reference_assessment or assess_references(
        impl, check_name="broken_references", params=ctx.params
    )
    broken = assessment.unresolved_scoring

    if not broken:
        return []

    total = len(broken)
    items = [
        f"{ref_type} {referrer} -> missing {missing}"
        for ref_type, referrer, missing in broken
    ]
    paragraph = (
        f"{total} reference{'s are' if total != 1 else ' is'} unresolved — "
        "segments or calculated metrics point at IDs not found in this snapshot. "
        "This does not prove the live implementation is broken: the export may "
        "omit components or inventories. Verify the reference in the source "
        "platform and re-export the relevant inventory before changing it."
    )
    return [
        make_finding(
            ctx,
            title=f"{total} unresolved reference{'s' if total != 1 else ''}",
            paragraph=paragraph,
            extra_blocks=[FindingBlock(kind="components", items=items)],
        )
    ]


# ---------------------------------------------------------------------------
# SCH-004: type-name mismatches
# ---------------------------------------------------------------------------


_RATE_NAME_RE = re.compile(
    # An underscore separates words here, as in `bounce_rate`. `\b` does not
    # split on it.
    r"(?<![^\W_])(rate|pct|percent|ratio|share)(?![^\W_])",
    re.IGNORECASE,
)
# AA event type `counter` stores integers (no decimal); CJA/AEP schemas use
# `integer`/`int`/`long`. A metric whose name implies a rate/percent/ratio
# bound to any of these whole-number types silently truncates to 0%/100%.
#
# Note (2026-05): `counter` is forward-compat scaffolding. The AA 2.0
# Reporting API collapses counter and numeric success events to `INT`
# server-side (per the swagger AnalyticsMetric.type enum: STRING / INT /
# DECIMAL / CURRENCY / PERCENT / TIME / ENUM / ORDERED_ENUM). It will
# only fire if a supplementary admin source — legacy 1.4
# `ReportSuite.GetSuccessEvents` or an admin-console export — supplies
# raw counter values into the snapshot. See docs/RUBRIC_AUDIT.md SCH-004
# row for the corrected wiring trace.
_INTEGER_TYPES = {"integer", "int", "long", "counter"}


@register_check("type_name_mismatch")
def check_type_name_mismatch(
    impl: Implementation, ctx: RuleContext
) -> list[Finding]:
    """Fire when a metric's name suggests a rate/percent but data_type is integer.

    Best-effort heuristic — naming conventions vary, so this is conservative.
    """
    suspicious: list[tuple[str, str, str]] = []  # (id, name, data_type)
    for m in impl.metrics:
        if not m.data_type:
            continue
        if m.data_type.lower() not in _INTEGER_TYPES:
            continue
        if _RATE_NAME_RE.search(m.name) or _RATE_NAME_RE.search(m.id):
            suspicious.append((m.id, m.name, m.data_type))

    if not suspicious:
        return []

    items = [f"{mid}: name={name!r}, data_type={dtype}" for mid, name, dtype in suspicious]
    plural = len(suspicious) != 1
    paragraph = Markup(
        "{} metric{} implying a rate, percentage, or ratio (which should be a "
        'decimal/float) but the underlying <span class="mono">dataType</span> '
        "is an integer. The metric will round to whole numbers and report 0% "
        "or 100% in most cells."
    ).format(
        len(suspicious),
        "s have names" if plural else " has a name",
    )
    title = f"{len(suspicious)} metric type-name mismatch{'es' if plural else ''}"
    return [
        make_finding(
            ctx,
            title=title,
            paragraph=paragraph,
            extra_blocks=[FindingBlock(kind="components", items=items)],
        )
    ]


# ---------------------------------------------------------------------------
# SCH-005: deprecated/unused components
# ---------------------------------------------------------------------------


_DEPRECATED_RE = re.compile(
    # `tmp`, `temp`, and `v0` stay removed — their abstract false-positive
    # risks (matches inside `temperature`, `eVar0`, etc.) are real even at
    # word-boundary granularity in some name shapes. `\bold\b` was also
    # dropped in 1c2abf3 on the same reasoning, but corpus vetting (May
    # 2026 audit) showed the named risks (`Order Total`, `Holdovers`) can't
    # actually match `\bold\b` — and the narrowed regex lost 3 genuine
    # `(old)` deprecation flags across 108 fixtures (`Account Name (old)`,
    # `Old Order Status`, `Old Page Type`). `\bold\b` is back.
    # An underscore separates words too, as in `region_old`; `\b` does not
    # split on it. A letter or a digit still blocks a match, as in `gold`.
    r"(?<![^\W_])(deprecated|legacy|old|deleteme|do[_\s]?not[_\s]?use)(?![^\W_])",
    re.IGNORECASE,
)
_DEPRECATED_TAGS = {"deprecated", "legacy", "deleteme", "do_not_use"}


@register_check("deprecated_components")
def check_deprecated_components(
    impl: Implementation, ctx: RuleContext
) -> list[Finding]:
    """Fire when components appear deprecated by name/tag yet remain active.

    A component is "deprecated and active" when it has a deprecated
    marker (tag or name pattern) and is still referenced by segments or
    calculated metrics. Recency of modification is intentionally not
    consulted: a modified-within-N-days clause would change grades on
    real input, so it is deferred to the 1.2.0 semantics batch (spec
    2026-07-17 §3.8).
    """
    referenced = collect_referenced_ids(impl)
    deprecated_active: list[str] = []
    for c in all_components(impl):
        if not _looks_deprecated(c.id, c.name, c.tags):
            continue
        if c.id in referenced:
            deprecated_active.append(c.id)

    if not deprecated_active:
        return []

    items = sorted(deprecated_active)
    paragraph = (
        f"{len(items)} component{'s are' if len(items) != 1 else ' is'} marked "
        "as deprecated (by tag or name) yet still referenced by segments or "
        "calculated metrics in this implementation. Deprecation hasn't "
        "actually completed — consumers are still hitting the old definitions."
    )
    return [
        make_finding(
            ctx,
            title=f"{len(items)} deprecated component{'s' if len(items) != 1 else ''} still in use",
            paragraph=paragraph,
            extra_blocks=[FindingBlock(kind="components", items=items)],
        )
    ]


def _looks_deprecated(component_id: str, name: str, tags: list[str]) -> bool:
    if any(t.lower() in _DEPRECATED_TAGS for t in tags):
        return True
    return bool(_DEPRECATED_RE.search(name) or _DEPRECATED_RE.search(component_id))


# ---------------------------------------------------------------------------
# SCH-007: persistence lookback exceeds platform cap (CJA-only)
# ---------------------------------------------------------------------------


# Adobe documents 90 days as the maximum lookback for CJA dimension
# persistence. Values beyond that are silently clamped at query time,
# which masks the intended attribution behaviour. See:
# experienceleague.adobe.com/en/docs/analytics-platform/using/cja-dataviews/component-settings/persistence
_DAY_GRANULARITY = {"day", "days"}
_MONTH_GRANULARITY = {"month", "months"}


def _lookback_days(node: object) -> int | None:
    """Translate an `expiration` or `lookback` block to a day count, or None.

    Only handles the inactivity / lookback-period shapes the platform
    emits today: `{func, granularity, numPeriods}`. Container-based
    expirations (sessions, visitors) and unrecognized shapes return None
    so the rule stays a no-op for them.
    """
    if not isinstance(node, dict):
        return None
    granularity = str(node.get("granularity") or "").lower()
    periods = node.get("numPeriods")
    if not isinstance(periods, (int, float)) or periods <= 0:
        return None
    if isinstance(periods, float) and not math.isfinite(periods):
        return None
    periods = int(periods)
    if granularity in _DAY_GRANULARITY:
        return periods
    if granularity in _MONTH_GRANULARITY:
        return periods * 30
    return None


@register_check("persistence_lookback_exceeds_cap", params={"cap_days": NON_NEGATIVE_INT})
def check_persistence_lookback_cap(
    impl: Implementation, ctx: RuleContext
) -> list[Finding]:
    """CJA-only. Fire when a dimension's persistenceSetting encodes a lookback
    longer than Adobe's documented 90-day cap. A derived field can be a
    dimension with its own setting.
    """
    if impl.platform != "cja":
        return []
    cap_days = int(ctx.params.get("cap_days", 90))
    violations: list[tuple[str, str, int]] = []
    located = [
        *((f"dimensions[{index}]", d) for index, d in enumerate(impl.dimensions)),
        *((f"derived_fields[{index}]", d) for index, d in enumerate(impl.derived_fields)),
    ]
    for location, d in located:
        path = f"{location}.persistenceSetting"
        ps = parse_platform_setting(d.platform_specific.get("persistenceSetting"), label=path)
        if not ps or not parse_boolean(ps.get("enabled"), path=f"{path}.enabled"):
            continue
        am = ps.get("allocationModel")
        if am is None:
            am = {}
        if not isinstance(am, dict):
            raise InvalidSnapshotError(f"{path}.allocationModel: expected object or null")
        # Either block can break the cap, so report the longer one.
        days = max(
            _lookback_days(am.get("expiration")) or 0,
            _lookback_days(ps.get("lookback")) or 0,
        )
        if days > cap_days:
            violations.append((d.id, d.name, days))

    if not violations:
        return []
    items = [
        f"{cid}  name={name!r}  lookback={days} days"
        for cid, name, days in violations
    ]
    paragraph = (
        f"{len(violations)} dimension{'s set' if len(violations) != 1 else ' sets'} "
        f"a persistence lookback longer than the platform's {cap_days}-day cap. "
        "Adobe documents 90 days as the maximum for CJA Data View persistence "
        "component settings — values beyond that are silently clamped at query "
        "time, masking the intended attribution behaviour."
    )
    return [
        make_finding(
            ctx,
            title=f"{len(violations)} persistence lookback{'s' if len(violations) != 1 else ''} exceed cap",
            paragraph=paragraph,
            extra_blocks=[FindingBlock(kind="components", items=items)],
        )
    ]


# ---------------------------------------------------------------------------
# SCH-008: derived-field circular references (CJA-only)
# ---------------------------------------------------------------------------
#
# Derived fields in CJA can chain — a derived field's formula can read
# from another derived field. The Data View resolver follows the chain
# at query time; a cycle (A -> B -> A) causes either a silent compute
# failure or unbounded recursion depending on the resolver path. The
# bug class is real even if the private corpus happens not to contain
# any chains today.


@register_check("derived_field_cycles")
def check_derived_field_cycles(
    impl: Implementation, ctx: RuleContext
) -> list[Finding]:
    """Detect cycles in the derived-field reference graph.

    Builds the DF-to-DF subgraph by intersecting each derived field's
    references with the set of derived-field IDs in the same snapshot,
    then runs an iterative Tarjan pass to find strongly connected
    components of size ≥ 2, plus any self-loops.
    """
    if impl.platform != "cja":
        return []
    df_ids = {df.id for df in impl.derived_fields}
    if not df_ids:
        return []

    graph: dict[str, list[str]] = {df.id: [] for df in impl.derived_fields}
    for df in impl.derived_fields:
        for ref in _derived_field_refs(df):
            target = impl.reference_aliases.get(ref, ref)
            if target in df_ids:
                graph[df.id].append(target)

    groups = cycle_groups(graph)
    if not groups:
        return []

    items = [", ".join(group) for group in groups]
    plural = len(groups) != 1
    paragraph = (
        f"{len(groups)} derived-field cycle{'s' if plural else ''} detected in "
        "this data view. CJA resolves derived fields at query time by walking "
        "the dependency chain — a cycle causes either a silent compute failure "
        "or unbounded recursion depending on which entry point the resolver "
        "follows. Customers typically see this as a metric that returns NULL "
        "or fails to render in Workspace."
    )
    return [
        make_finding(
            ctx,
            title=f"{len(groups)} derived-field reference cycle{'s' if plural else ''}",
            paragraph=paragraph,
            extra_blocks=[FindingBlock(kind="components", items=items)],
        )
    ]


# ---------------------------------------------------------------------------
# SCH-009: derived-field broken references (CJA-only)
# ---------------------------------------------------------------------------
#
# Derived fields reference other components — schema fields (XDM paths),
# classifications (lookups), platform built-ins (date ranges, time-parts,
# Adobe-provisioned metrics), and occasionally other derived fields. A
# broken reference (component renamed or deleted without updating the DF)
# silently produces NULLs.
#
# Two corpus realities make a naive "ref not in snapshot" check noisy:
# (1) CJA platform built-ins (`metrics/adobe_*`, `dimensions/daterange*`,
# `dimensions/timepart*`, `dimensions/platform*` etc.) are referenced
# constantly but are not enumerated in the SDR's dimensions/metrics
# blocks; (2) CJA uses BOTH `dimensions/X` and `variables/X` namespace
# prefixes interchangeably (snapshots store dimensions under `variables/`
# but references frequently use `dimensions/`). The check normalizes
# both before declaring a ref broken.


_CJA_PLATFORM_BUILTIN_RE = re.compile(
    r"^("
    r"metrics/adobe_"
    r"|dimensions/(daterange|timepart|platform|adobe_|datasource|datasetid"
    r"|reportsuite|geo|browser|operatingsystem|mobile|userdevice"
    r"|usertechnology|firsttouch|lasttouch|persisted)"
    r")",
    re.IGNORECASE,
)


@register_check("derived_field_broken_refs")
def check_derived_field_broken_refs(
    impl: Implementation, ctx: RuleContext
) -> list[Finding]:
    """Report unresolved derived-field component IDs, preserving namespaces.

    The adapter supplies established aliases. An absent ID is evidence about
    this export, not proof that the live data view has a broken dependency.
    """
    if impl.platform != "cja":
        return []
    if not impl.derived_fields:
        return []

    known = all_component_ids(impl)
    known |= {s.id for s in impl.segments}
    known |= {cm.id for cm in impl.calculated_metrics}

    broken: list[tuple[str, str]] = []  # (referrer_id, missing_ref)
    for df in impl.derived_fields:
        for ref in _derived_field_refs(df):
            if (
                ref in impl.available_reference_ids
                or is_platform_built_in(impl.platform, ref)
                or _CJA_PLATFORM_BUILTIN_RE.match(ref)
            ):
                continue
            if impl.reference_aliases.get(ref, ref) in known:
                continue
            broken.append((df.id, ref))

    if not broken:
        return []
    items = [f"{df_id} -> missing {ref}" for df_id, ref in broken]
    paragraph = (
        f"{len(broken)} derived-field reference{'s point' if len(broken) != 1 else ' points'} "
        "at IDs not resolved by this snapshot. This does not prove the live "
        "implementation is broken: components or inventories may be omitted, "
        "or the reference may belong to another data view. Verify the reference "
        "in the source platform and re-export the relevant inventory before "
        "changing it. Established dimension aliases and recognized platform "
        "built-ins are excluded; metric and dimension namespaces remain distinct."
    )
    return [
        make_finding(
            ctx,
            title=f"{len(broken)} unresolved derived-field reference{'s' if len(broken) != 1 else ''}",
            paragraph=paragraph,
            extra_blocks=[FindingBlock(kind="components", items=items)],
        )
    ]


# ---------------------------------------------------------------------------
# Shared helpers (private)
# ---------------------------------------------------------------------------


def _derived_field_refs(df: Component) -> list[str]:
    """Collect component-graph references from a derived field.

    Only `component_references` carries IDs of other CJA components
    (dimensions, metrics, derived fields). `lookup_references` and
    `schema_fields` carry XDM schema paths (`<schema-id>.<field>`), not
    component IDs, and go through a different resolver — they're
    intentionally excluded here.
    """
    value = df.platform_specific.get("component_references")
    if isinstance(value, list):
        # Only non-blank strings are IDs; other JSON values must not become
        # fake references such as "{'y': 1}" or "None".
        return [r for r in value if isinstance(r, str) and r.strip()]
    return []


def _human_target(target: str) -> str:
    return {
        "metrics": "metrics",
        "dimensions": "dimensions",
        "derived_fields": "derived fields",
    }.get(target, target.replace("_", " "))
