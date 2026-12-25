"""Orchestrator: Implementation + Rubric -> render.Report.

The single one-way flow (see the README's "How it grades" section):
    input -> adapter -> Implementation -> grader -> Report -> renderer -> HTML

This module is the only place that knows about both the rule engine and the
renderer. Rules write Findings against Implementation; the grader assembles
those findings and the rubric's scoring metadata into a Report the renderer
can consume verbatim.

Determinism is a contract: identical (Implementation, Rubric) input must
produce a byte-identical Report. No `datetime.now()`; timestamps come from
the snapshot.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime

from markupsafe import Markup

from sdr_grader.core.aa_admin import AAAdminAssessment
from sdr_grader.core.exceptions import RubricValidationError
from sdr_grader.core.grade_calc import GradeResult, compute_grade
from sdr_grader.core.missing import describe_gaps
from sdr_grader.core.models import Implementation
from sdr_grader.core.ossie_portability import OssieAssessment
from sdr_grader.core.reference_policy import (
    ReferenceAssessment,
)
from sdr_grader.core.segment_identity import validate_segment_identities
from sdr_grader.core.timeparse import parse_snapshot_timestamp
from sdr_grader.render import (
    Adapter,
    Category,
    Finding,
    Methodology,
    Remediation,
    Report,
    SkippedRules,
)
from sdr_grader.render import (
    Rubric as RenderRubric,
)
from sdr_grader.rules.engine import RuleInventory, resolve_rule_inventory, run_rules
from sdr_grader.rules.needs import missing_kinds
from sdr_grader.rules.rubric import Rubric, RuleDefinition
from sdr_grader.rules.suppression import (
    Suppression,
    apply_to_findings,
    apply_to_rubric,
    summarize_suppressed,
)

TOP_REMEDIATIONS = 5
SEVERITY_TO_PRIORITY_WEIGHT = {"critical": 10, "high": 5, "medium": 3, "low": 1}
SEVERITY_RANK = {"critical": 0, "high": 1, "medium": 2, "low": 3}

# Legacy schema-1 sentinel for missing/unrecognized snapshot timestamps.
# generated_at_source identifies it; renderers must not present it as a date.
_FALLBACK_GENERATED_AT = datetime(2026, 1, 1, 0, 0, tzinfo=UTC)

_PLATFORM_NOUN = {"cja": "data view", "aa": "report suite"}
_PLATFORM_TOOL = {"cja": "cja_auto_sdr", "aa": "aa_auto_sdr"}


def grade(
    impl: Implementation,
    rubric: Rubric,
    suppression: Suppression | None = None,
) -> Report:
    """Run the rubric over an Implementation and return a render-ready Report."""
    validate_segment_identities(impl)
    if suppression is not None:
        rubric = apply_to_rubric(rubric, suppression)
    resolution = resolve_rule_inventory(
        impl,
        rubric,
        excluded_rule_ids=(suppression.fully_suppressed_ids if suppression is not None else ()),
    )
    if (
        suppression is not None
        and suppression.fully_suppressed_ids
        and not any(
            rubric.category_weights.get(rule.category, 0) > 0
            for rule in resolution.configured_rules
        )
    ):
        raise RubricValidationError(
            "suppression leaves no applicable rule in a weighted category; nothing would be scored"
        )
    rule_inventory = resolution.effective_rules
    assessments = resolution.reference_assessments
    raw_findings = run_rules(
        impl,
        rubric,
        rule_inventory=rule_inventory,
        aa_admin_assessments=resolution.aa_admin_assessments,
        ossie_assessments=resolution.ossie_assessments,
        reference_assessments=assessments,
    )
    findings = apply_to_findings(raw_findings, suppression) if suppression else raw_findings
    result = compute_grade(rubric, findings, rule_inventory=rule_inventory)

    snapshot_timestamp = _resolve_generated_at(impl.snapshot_taken_at)
    generated_at = snapshot_timestamp or _FALLBACK_GENERATED_AT
    components_evaluated = _component_count(impl)
    rules_by_id = {r.id: r for r in rule_inventory}

    return Report(
        id=_report_id(impl, generated_at),
        instance_name=impl.instance_name,
        instance_id=impl.instance_id,
        grade=result.overall_grade,
        overall_pct=result.overall_pct,
        components_evaluated=components_evaluated,
        components_skipped=0,
        components_skipped_reason=None,
        adapter=Adapter(
            platform=impl.platform.upper(),
            tool=_PLATFORM_TOOL.get(impl.platform, "auto_sdr"),
            version=impl.adapter_version,
        ),
        rubric=RenderRubric(pack=rubric.pack, version=rubric.version),
        generated_at=generated_at,
        generated_at_source="snapshot" if snapshot_timestamp is not None else "fallback",
        tldr_html=_build_tldr(impl, rubric, result),
        categories=[_render_category(cs) for cs in result.categories],
        remediations=_derive_remediations(rules_by_id, findings),
        findings=_sort_findings(findings),
        methodology=_build_methodology(
            rubric,
            result,
            findings,
            rule_inventory,
            suppression,
            assessments=assessments,
            aa_assessments=resolution.aa_admin_assessments,
            ossie_assessments=resolution.ossie_assessments,
            unmet_needs=resolution.unmet_needs,
            missing_evidence=resolution.missing_evidence,
            missing_families=impl.missing_families,
            platform=impl.platform,
        ),
        nothing_graded=components_evaluated == 0
        or not any(category.rules_total for category in result.categories),
        rule_gaps={
            rule.id: gaps
            for rule in resolution.configured_rules
            if (gaps := missing_kinds(rule, impl))
        },
        distribution=None,  # attached later by the CLI when --distribution-data is set
    )


# ---------------------------------------------------------------------------
# Categories and findings
# ---------------------------------------------------------------------------


def _render_category(cs) -> Category:  # type: ignore[no-untyped-def]
    return Category(
        name=_human_category(cs.slug),
        pct=cs.pct,
        grade=cs.grade,
    )


def _sort_findings(findings: list[Finding]) -> list[Finding]:
    return sorted(
        findings,
        key=lambda f: (SEVERITY_RANK.get(f.severity, 99), f.id),
    )


# ---------------------------------------------------------------------------
# Remediations
# ---------------------------------------------------------------------------


def _derive_remediations(
    rules_by_id: dict[str, RuleDefinition],
    findings: list[Finding],
) -> list[Remediation]:
    """Build top-N remediations from the rules whose findings actually fired."""
    by_rule: dict[str, list[Finding]] = {}
    for f in findings:
        by_rule.setdefault(f.id, []).append(f)

    # Rules that share the same remediation text collapse into one entry that
    # names every rule, so the top-N list never repeats the same advice.
    by_text: dict[str, Remediation] = {}
    for rule_id in sorted(by_rule):
        rule = rules_by_id.get(rule_id)
        if not rule or not rule.remediation:
            continue
        severity = by_rule[rule_id][0].severity
        text = _compact_text(rule.remediation)
        weight = SEVERITY_TO_PRIORITY_WEIGHT.get(severity, 1)
        existing = by_text.get(text)
        if existing is None:
            by_text[text] = Remediation(text=text, refs=[rule_id], priority_weight=weight)
            continue
        existing.refs.append(rule_id)
        existing.priority_weight = max(existing.priority_weight, weight)

    items = list(by_text.values())
    for item in items:
        # Highest-weight rule first, then by ID, so the lead ref is the one
        # that earned the entry its priority.
        item.refs.sort(
            key=lambda rule_id: (
                -SEVERITY_TO_PRIORITY_WEIGHT.get(by_rule[rule_id][0].severity, 1),
                rule_id,
            )
        )
    items.sort(
        key=lambda r: (-r.priority_weight, r.refs[0] if r.refs else ""),
    )
    return items[:TOP_REMEDIATIONS]


# ---------------------------------------------------------------------------
# TL;DR and methodology
# ---------------------------------------------------------------------------


def _build_tldr(impl: Implementation, rubric: Rubric, result: GradeResult) -> Markup:
    weakest = min(result.categories, key=lambda c: c.pct, default=None)
    pack_pin = Markup('<span class="mono">{}@{}</span>').format(
        rubric.pack,
        rubric.version,
    )
    components = _component_count(impl)
    parts = []
    if not any(category.rules_total for category in result.categories):
        parts.append(
            Markup(
                "No scoring rules were assessed. Scores and grades do not establish verification."
            )
        )
    parts.append(
        Markup(
            "This implementation graded <strong>{}</strong> "
            "({}%). The grader evaluated {} components in this {} "
            "using the {} rubric pack."
        ).format(
            result.overall_grade,
            result.overall_pct,
            components,
            _PLATFORM_NOUN.get(impl.platform, "instance"),
            pack_pin,
        )
    )
    parts.extend(_unassessed_category_disclosures(result))
    if weakest is not None and weakest.rules_failed > 0:
        parts.append(
            Markup(
                "The largest gap is in <strong>{}</strong> "
                "({}%); {} of {} rules in that category fired."
            ).format(
                _human_category(weakest.slug),
                weakest.pct,
                weakest.rules_failed,
                weakest.rules_total,
            )
        )
    return Markup(" ").join(parts)


def _unassessed_category_disclosures(result: GradeResult) -> list[Markup]:
    return [
        Markup(
            "No scoring rules were assessed in {}. Its score of 100 is an arithmetic "
            "default, not verification."
        ).format(_human_category(category.slug))
        for category in result.categories
        if category.rules_total == 0
    ]


def _build_methodology(
    rubric: Rubric,
    result: GradeResult,
    findings: list[Finding],
    rule_inventory: RuleInventory,
    suppression: Suppression | None = None,
    *,
    assessments: dict[str, ReferenceAssessment] | None = None,
    aa_assessments: dict[str, AAAdminAssessment] | None = None,
    ossie_assessments: dict[str, OssieAssessment] | None = None,
    unmet_needs: dict[str, tuple[str, ...]] | None = None,
    missing_evidence: dict[str, str] | None = None,
    missing_families: dict[str, str] | None = None,
    platform: str,
) -> Methodology:
    rule_count = len(rule_inventory)
    fired_count = len({f.id for f in findings})
    category_count = len(result.categories)
    sev_w = rubric.severity_weights

    paragraphs = [
        Markup(
            'This grade was produced by <span class="mono">sdr-grader</span> '
            'using the <span class="mono">{}@{}</span> '
            "rubric pack. This assessment scores {} rule{} across {} active "
            "categor{}; {} fired against this snapshot. Each rule contributes "
            "to a category subtotal weighted by severity (critical: {}, high: {}, "
            "medium: {}, low: {}). Category subtotals roll up to the overall score "
            "using the category weights defined in the rubric pack."
        ).format(
            rubric.pack,
            rubric.version,
            rule_count,
            "s" if rule_count != 1 else "",
            category_count,
            "ies" if category_count != 1 else "y",
            fired_count,
            sev_w["critical"],
            sev_w["high"],
            sev_w["medium"],
            sev_w["low"],
        ),
        _grade_scale_sentence(rubric),
        Markup(
            "The grader is rule-based and deterministic — the same input always "
            "produces the same grade. Findings carry stable rule IDs that can be "
            "checked against the rubric documentation and rule definitions in the "
            "sdr-grader repository. Rules can be suppressed or "
            'reweighted via a project-level <span class="mono">.sdr-grader.yaml</span>.'
        ),
    ]
    paragraphs.extend(_unassessed_category_disclosures(result))
    if not rule_inventory:
        paragraphs.append(
            Markup(
                "No scoring rules were assessed. Scores and grades do not establish verification."
            )
        )
    associations: dict[tuple[str, str, str], set[str]] = {}
    skipped = _rules_without_data(unmet_needs or {}, missing_families or {})
    ids_by_reason: dict[str, list[str]] = {}
    for rule_id, reason in sorted((missing_evidence or {}).items()):
        ids_by_reason.setdefault(reason, []).append(rule_id)
    for reason, ids in sorted(ids_by_reason.items()):
        skipped.append(SkippedRules(ids=ids, reason=f"Not assessed: {reason}."))
    for rule_id, assessment in sorted((assessments or {}).items()):
        for candidate in assessment.excluded:
            associations.setdefault(candidate, set()).add(rule_id)
        if assessment.not_assessed:
            skipped.append(
                SkippedRules(
                    ids=[rule_id],
                    reason=(
                        "Not assessed: all reference candidates were excluded by the "
                        "calculated-metric-to-segment policy; the references remain unverified."
                    ),
                )
            )
    for rule_id, assessment in sorted((aa_assessments or {}).items()):
        if assessment.not_assessed:
            skipped.append(SkippedRules(ids=[rule_id], reason="Not assessed: " + assessment.reason))
        else:
            paragraphs.append(
                Markup(
                    "{} assessed only declared targets: {}. Configuration agreement does not "
                    "verify runtime event-ID delivery or product binding."
                ).format(rule_id, ", ".join(assessment.targets))
            )
    ossie_converters: set[str] = set()
    for rule_id, ossie in sorted((ossie_assessments or {}).items()):
        if ossie.not_assessed:
            skipped.append(SkippedRules(ids=[rule_id], reason="Not assessed: " + ossie.reason))
        else:
            ossie_converters.add(ossie.converter)
    for converter in sorted(ossie_converters):
        paragraphs.append(
            Markup(
                "Ossie portability rules read outcomes reported by {}. They measure the "
                "converter's output for this snapshot, not the quality of the implementation."
            ).format(converter)
        )
    if associations:
        paragraphs.append(
            Markup(
                "Explicitly typed calculated-metric-to-segment references unresolved in this "
                "snapshot are excluded from the participating reference checks. Snapshot absence "
                "does not establish availability, validity, project ownership, or lifecycle; "
                "invalid references in this category are also unscored. These diagnostics "
                "do not contribute findings, remediations, or grading penalties."
            )
        )
        for (_, consumer, target), rule_ids in sorted(associations.items()):
            paragraphs.append(
                Markup(
                    "Unverified reference: calculated metric {} → segment {}. "
                    "Unresolved in this snapshot; excluded from grading by {}."
                ).format(consumer, target, ", ".join(sorted(rule_ids)))
            )
    if suppression:
        if suppression.component_suppressions:
            scoped_ids = ", ".join(sorted(suppression.component_suppressions))
            paragraphs.append(
                f"Component-scoped suppression requests were not applied for {scoped_ids}; "
                "these rules remain active and included in scoring."
            )
        applicable_ids = {r.id for r in rubric.rules if platform in r.platforms}
        for summary in summarize_suppressed(suppression, applicable_ids):
            skipped.append(SkippedRules(ids=summary.ids, reason=summary.reason))
    return Methodology(paragraphs=paragraphs, skipped=skipped)


def _rules_without_data(
    unmet_needs: dict[str, tuple[str, ...]], missing_families: dict[str, str]
) -> list[SkippedRules]:
    """Group the rules that the export gave nothing to judge by what they lack."""
    by_need: dict[tuple[str, ...], list[str]] = {}
    for rule_id, need in unmet_needs.items():
        by_need.setdefault(need, []).append(rule_id)
    return [
        SkippedRules(
            ids=sorted(ids),
            reason=f"Not assessed: {' and '.join(describe_gaps(gaps))}.",
        )
        for need, ids in sorted(by_need.items())
        if (gaps := {family: missing_families[family] for family in need})
    ]


# ---------------------------------------------------------------------------
# Formatting helpers
# ---------------------------------------------------------------------------


def _component_count(impl: Implementation) -> int:
    """Count every supplied normalized inventory considered by the grader."""
    return sum(
        len(items)
        for items in (
            impl.metrics,
            impl.dimensions,
            impl.derived_fields,
            impl.segments,
            impl.calculated_metrics,
        )
    )


def _human_category(slug: str) -> str:
    return slug.replace("_", " ").strip()


def _grade_scale_sentence(rubric: Rubric) -> Markup:
    """Spell out the pack's letter bands so readers can decode any grade."""
    scale = rubric.grade_scale
    bands = [
        Markup("{}&nbsp;{}+").format(band.grade, _format_band_min(band.min_score))
        for band in scale[:-1]
    ]
    floor = scale[-1]
    if len(scale) > 1:
        bands.append(
            Markup("{}&nbsp;below&nbsp;{}").format(
                floor.grade, _format_band_min(scale[-2].min_score)
            )
        )
    else:
        bands.append(Markup("{}&nbsp;for every score").format(floor.grade))
    return Markup("Letter grades map from percentages using the pack's grade scale: {}.").format(
        Markup(", ").join(bands)
    )


def _format_band_min(value: float) -> str:
    return str(int(value)) if float(value).is_integer() else f"{value:g}"


def _compact_text(text: str) -> str:
    """Collapse YAML-loaded multi-line text into a single line for the report."""
    return " ".join(text.split())


def _resolve_generated_at(snapshot_taken_at: str | None) -> datetime | None:
    return parse_snapshot_timestamp(snapshot_taken_at)


_INSTANCE_TOKEN_RE = re.compile(r"[^A-Z0-9]+")


def _report_id(impl: Implementation, generated_at: datetime) -> str:
    instance_token = _INSTANCE_TOKEN_RE.sub("-", impl.instance_id.upper()).strip("-")
    return f"SDR-{generated_at:%Y-%m%d}-{instance_token}"
