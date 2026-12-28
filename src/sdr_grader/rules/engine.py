"""Rule runner.

Given a normalized Implementation and a loaded Rubric, produces the list of
Findings the grader assembles into a Report. Checks are pure functions;
this module is the only place that calls them.
"""

from __future__ import annotations

from collections.abc import Collection, Sequence
from dataclasses import dataclass, field
from typing import Any

from sdr_grader.core.aa_admin import AA_CHECKS, AAAdminAssessment, assess_aa_admin
from sdr_grader.core.models import Implementation
from sdr_grader.core.ossie_portability import (
    OSSIE_CHECKS,
    OssieAssessment,
    assess_ossie_portability,
)
from sdr_grader.core.reference_policy import (
    REFERENCE_CHECKS,
    ReferenceAssessment,
    assess_references,
)
from sdr_grader.render import Finding
from sdr_grader.rules.needs import missing_evidence, unmet_need
from sdr_grader.rules.registry import get_check
from sdr_grader.rules.rubric import Rubric, RuleDefinition


@dataclass(frozen=True)
class RuleContext:
    """Per-rule execution context handed to each check function."""

    rule_id: str
    rule_name: str
    severity: str
    category: str
    platforms: list[str]
    params: dict[str, Any] = field(default_factory=dict)
    rationale: str = ""
    remediation: str = ""
    aa_admin_assessment: AAAdminAssessment | None = None
    ossie_assessment: OssieAssessment | None = None
    reference_assessment: ReferenceAssessment | None = None


RuleInventory = tuple[RuleDefinition, ...]


@dataclass(frozen=True)
class RuleResolution:
    configured_rules: RuleInventory
    effective_rules: RuleInventory
    reference_assessments: dict[str, ReferenceAssessment]
    aa_admin_assessments: dict[str, AAAdminAssessment] = field(default_factory=dict)
    ossie_assessments: dict[str, OssieAssessment] = field(default_factory=dict)
    # Rules that cannot be assessed, with the kinds of component they lack.
    unmet_needs: dict[str, tuple[str, ...]] = field(default_factory=dict)
    # Rules that cannot be assessed for another lack of evidence, with the reason.
    missing_evidence: dict[str, str] = field(default_factory=dict)


def resolve_rule_inventory(
    impl: Implementation,
    rubric: Rubric,
    *,
    excluded_rule_ids: Collection[str] = (),
) -> RuleResolution:
    """Resolve applicability once, retaining excluded references for diagnostics."""
    excluded = set(excluded_rule_ids)
    configured = tuple(
        rule
        for rule in rubric.rules
        if rule.id not in excluded and _applies_to_platform(rule, impl)
    )
    unmet = {rule.id: need for rule in configured if (need := unmet_need(rule, impl))}
    without_evidence = {
        rule.id: reason
        for rule in configured
        if rule.id not in unmet and (reason := missing_evidence(rule, impl))
    }
    assessments = {
        rule.id: assess_references(impl, check_name=rule.check, params=rule.params)
        for rule in configured
        if rule.check in REFERENCE_CHECKS and rule.id not in unmet
    }
    aa_by_check = assess_aa_admin(
        impl, {rule.check for rule in configured if rule.check in AA_CHECKS}
    )
    aa_assessments = {
        rule.id: aa_by_check[rule.check] for rule in configured if rule.check in aa_by_check
    }
    ossie_by_check = assess_ossie_portability(
        impl, {rule.check for rule in configured if rule.check in OSSIE_CHECKS}
    )
    ossie_assessments = {
        rule.id: ossie_by_check[rule.check] for rule in configured if rule.check in ossie_by_check
    }
    effective = tuple(
        rule
        for rule in configured
        if rule.id not in unmet
        and rule.id not in without_evidence
        and (rule.id not in assessments or not assessments[rule.id].not_assessed)
        and (rule.id not in aa_assessments or not aa_assessments[rule.id].not_assessed)
        and (rule.id not in ossie_assessments or not ossie_assessments[rule.id].not_assessed)
    )
    return RuleResolution(
        configured,
        effective,
        assessments,
        aa_assessments,
        ossie_assessments,
        unmet,
        without_evidence,
    )


def resolve_effective_rules(
    impl: Implementation,
    rubric: Rubric,
    *,
    excluded_rule_ids: Collection[str] = (),
) -> RuleInventory:
    """Return the ordered rules that can affect this implementation."""
    return resolve_rule_inventory(impl, rubric, excluded_rule_ids=excluded_rule_ids).effective_rules


def run_rules(
    impl: Implementation,
    rubric: Rubric,
    *,
    rule_inventory: Sequence[RuleDefinition] | None = None,
    aa_admin_assessments: dict[str, AAAdminAssessment] | None = None,
    ossie_assessments: dict[str, OssieAssessment] | None = None,
    reference_assessments: dict[str, ReferenceAssessment] | None = None,
) -> list[Finding]:
    """Execute one resolved rule inventory for the implementation."""
    rules: Sequence[RuleDefinition]
    if rule_inventory is None:
        resolution = resolve_rule_inventory(impl, rubric)
        rules = resolution.effective_rules
        aa_admin_assessments = resolution.aa_admin_assessments
        ossie_assessments = resolution.ossie_assessments
        reference_assessments = resolution.reference_assessments
    else:
        rules = rule_inventory
    findings: list[Finding] = []
    for rule in rules:
        ctx = _build_context(
            rule,
            (aa_admin_assessments or {}).get(rule.id),
            (ossie_assessments or {}).get(rule.id),
            (reference_assessments or {}).get(rule.id),
        )
        check = get_check(rule.check)
        produced = check(impl, ctx)
        unexpected_ids = {finding.id for finding in produced if finding.id != rule.id}
        if unexpected_ids:
            raise ValueError(
                f"check {rule.check!r} for rule {rule.id!r} returned "
                f"finding IDs for other rules: {sorted(unexpected_ids)!r}"
            )
        findings.extend(produced)
    return findings


def _applies_to_platform(rule: RuleDefinition, impl: Implementation) -> bool:
    if not rule.platforms:
        return True
    return impl.platform in rule.platforms


def _build_context(
    rule: RuleDefinition,
    assessment: AAAdminAssessment | None = None,
    ossie_assessment: OssieAssessment | None = None,
    reference_assessment: ReferenceAssessment | None = None,
) -> RuleContext:
    return RuleContext(
        rule_id=rule.id,
        rule_name=rule.name,
        severity=rule.severity,
        category=rule.category,
        platforms=list(rule.platforms),
        params=dict(rule.params),
        rationale=rule.rationale,
        remediation=rule.remediation,
        aa_admin_assessment=assessment,
        ossie_assessment=ossie_assessment,
        reference_assessment=reference_assessment,
    )
