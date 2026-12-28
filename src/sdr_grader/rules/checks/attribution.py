"""Attribution coverage checks (ATTR-001..ATTR-003)."""

from __future__ import annotations

import re
from collections import defaultdict
from typing import TYPE_CHECKING

from sdr_grader.core.booleans import parse_boolean
from sdr_grader.core.exceptions import InvalidSnapshotError
from sdr_grader.render import Finding, FindingBlock
from sdr_grader.rules.checks._helpers import (
    make_finding,
    parse_platform_setting,
    percent_text,
)
from sdr_grader.rules.params import RATIO
from sdr_grader.rules.registry import register_check

if TYPE_CHECKING:
    from sdr_grader.core.models import CalculatedMetric, Implementation
    from sdr_grader.rules.engine import RuleContext


_REVENUE_NAME_RE = re.compile(
    r"\b(revenue|conversion|order|booking|sale|signup|subscribe)\b",
    re.IGNORECASE,
)


# ---------------------------------------------------------------------------
# ATTR-001: revenue/conversion metrics with default last-touch and no rationale
# ---------------------------------------------------------------------------


@register_check("attribution_default_last_touch")
def check_attribution_default_last_touch(
    impl: Implementation, ctx: RuleContext
) -> list[Finding]:
    candidates = [cm for cm in impl.calculated_metrics if _looks_revenue(cm)]
    suspects = [cm for cm in candidates if _looks_silent_last_touch(cm)]

    if not suspects:
        return []
    items = [f"{cm.id}  attribution={cm.attribution_model or '—'}" for cm in suspects]
    paragraph = (
        f"{len(suspects)} revenue / conversion metric{'s default' if len(suspects) != 1 else ' defaults'} "
        "to last-touch attribution without a documented rationale. Last-touch "
        "is appropriate for some use cases but should be a deliberate "
        "choice, not a silent default."
    )
    return [
        make_finding(
            ctx,
            title=f"{len(suspects)} undocumented last-touch metric{'s' if len(suspects) != 1 else ''}",
            paragraph=paragraph,
            extra_blocks=[FindingBlock(kind="components", items=items)],
        )
    ]


# ---------------------------------------------------------------------------
# ATTR-002: calc metrics where attribution model is not specified
# ---------------------------------------------------------------------------


@register_check("attribution_missing", params={"threshold": RATIO})
def check_attribution_missing(
    impl: Implementation, ctx: RuleContext
) -> list[Finding]:
    threshold = float(ctx.params.get("threshold", 0.30))
    if not impl.calculated_metrics:
        return []
    missing = [cm for cm in impl.calculated_metrics if not cm.attribution_model]
    rate = len(missing) / len(impl.calculated_metrics)
    if rate <= threshold:
        return []
    paragraph = (
        f"{len(missing)} of {len(impl.calculated_metrics)} calculated metrics "
        f"({percent_text(rate)}) have no attribution model specified. The "
        "platform falls back to its default model, which is silent until a "
        "stakeholder asks why two metrics that look similar disagree."
    )
    return [
        make_finding(
            ctx,
            title=f"{len(missing)} calc metric{'s lack' if len(missing) != 1 else ' lacks'} explicit attribution",
            paragraph=paragraph,
        )
    ]


# ---------------------------------------------------------------------------
# ATTR-003: inconsistent attribution choices across similar metrics
# ---------------------------------------------------------------------------


@register_check("attribution_inconsistency")
def check_attribution_inconsistency(
    impl: Implementation, ctx: RuleContext
) -> list[Finding]:
    """Same set of references, different attribution models -> inconsistency."""
    by_refs: dict[frozenset[str], list[tuple[str, str]]] = defaultdict(list)
    for cm in impl.calculated_metrics:
        if not cm.references or not cm.attribution_model:
            continue
        by_refs[frozenset(cm.references)].append((cm.id, cm.attribution_model))

    conflicts: list[tuple[frozenset[str], list[tuple[str, str]]]] = []
    for refs, members in by_refs.items():
        models = {m for _, m in members}
        if len(members) >= 2 and len(models) >= 2:
            conflicts.append((refs, members))

    if not conflicts:
        return []
    items = []
    for _refs, members in conflicts:
        items.append(", ".join(f"{cid}={model}" for cid, model in members))
    paragraph = (
        f"{len(conflicts)} group{'s of' if len(conflicts) != 1 else ' of'} calculated "
        "metrics share the same input references but disagree on attribution model. "
        "Unless one is intentionally an alternate-attribution variant, this is a "
        "consistency bug waiting to surface in dashboards."
    )
    return [
        make_finding(
            ctx,
            title=f"{len(conflicts)} attribution inconsistency group{'s' if len(conflicts) != 1 else ''}",
            paragraph=paragraph,
            extra_blocks=[FindingBlock(kind="components", items=items)],
        )
    ]


# ---------------------------------------------------------------------------
# ATTR-004: CJA Data View metric attribution overridden without description (CJA-only)
# ---------------------------------------------------------------------------


# CJA Data Views let operators override the default attribution model on
# a per-metric basis (`attributionSetting.enabled: true` with an explicit
# `attributionModel.func`). When two metrics look identical in the picker
# but report different numbers, the override is usually why — and the
# description is where a future reader will look. Premise: an explicit
# non-default attribution setting must be mentioned in the description.
_ATTR_DESC_MENTION_RE = re.compile(
    r"\b(attribution|allocation|last[\s-]?touch|first[\s-]?touch|"
    r"linear|participation|instance|model|time[\s-]decay)\b",
    re.IGNORECASE,
)


@register_check("attribution_setting_undocumented")
def check_attribution_setting_undocumented(
    impl: Implementation, ctx: RuleContext
) -> list[Finding]:
    """CJA-only. Fire when a metric carries a non-default attributionSetting
    that the description does not acknowledge. Explicit time-decay prose
    acknowledges the override without requiring the word attribution.

    Derived fields are not assessed. They can carry the setting too, but it is
    not decided whether an explicit last-touch model on them is an override.
    """
    if impl.platform != "cja":
        return []
    offenders: list[tuple[str, str, str]] = []
    for index, m in enumerate(impl.metrics):
        path = f"metrics[{index}].attributionSetting"
        setting = parse_platform_setting(
            m.platform_specific.get("attributionSetting"), label=path
        )
        if not setting or not parse_boolean(setting.get("enabled"), path=f"{path}.enabled"):
            continue
        am = setting.get("attributionModel")
        if am is None:
            am = {}
        if not isinstance(am, dict):
            raise InvalidSnapshotError(f"{path}.attributionModel: expected object or null")
        func = str(am.get("func") or "").strip()
        if not func:
            continue
        if _ATTR_DESC_MENTION_RE.search(m.description or ""):
            continue
        offenders.append((m.id, m.name, func))

    if not offenders:
        return []
    items = [
        f"{mid}  name={name!r}  model={func}"
        for mid, name, func in offenders
    ]
    plural = len(offenders) != 1
    paragraph = (
        f"{len(offenders)} metric{'s have' if plural else ' has'} an explicit "
        "non-default attribution model configured on the Data View, but the "
        "metric description does not mention attribution. When two metrics "
        "look identical in the picker but report different numbers, the "
        "Data View override is usually the reason — and the description is "
        "where a future reader will look first."
    )
    return [
        make_finding(
            ctx,
            title=f"{len(offenders)} metric{'s' if plural else ''} with undocumented attribution override",
            paragraph=paragraph,
            extra_blocks=[FindingBlock(kind="components", items=items)],
        )
    ]


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _looks_revenue(cm: CalculatedMetric) -> bool:
    return bool(_REVENUE_NAME_RE.search(cm.name) or _REVENUE_NAME_RE.search(cm.id))


def _looks_silent_last_touch(cm: CalculatedMetric) -> bool:
    model = (cm.attribution_model or "").lower().replace(" ", "-")
    if model and model not in {"last-touch", "lasttouch"}:
        return False
    return not (
        cm.description
        and re.search(r"attribution", cm.description, re.IGNORECASE)
    )
