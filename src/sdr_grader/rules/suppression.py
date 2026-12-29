"""Project-level suppression config (.sdr-grader.yaml).

See docs/PROJECT_CONFIG.md: a project drops a YAML file in the working directory to
suppress noisy rules, override severities, or rebalance category weights
for their context. The file is opt-in; without it, the strict rubric runs
unmodified.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

from sdr_grader.core.exceptions import RubricValidationError
from sdr_grader.core.paths import entry_mode
from sdr_grader.render import Finding
from sdr_grader.rules.params import reject_unknown_keys
from sdr_grader.rules.rubric import VALID_SEVERITIES, Rubric, _validate_identifier
from sdr_grader.rules.yaml_io import describe_value, load_config_yaml

DEFAULT_SUPPRESSION_FILENAME = ".sdr-grader.yaml"
# Rules that left the bundled packs. A project file that still names one keeps
# working: the entry has nothing to act on, and the command line says so.
RETIRED_RULE_IDS = frozenset({"GOV-005"})
PROJECT_CONFIG_KEYS = frozenset({"suppress", "severity_overrides", "category_weights"})
SUPPRESS_ENTRY_KEYS = frozenset({"rule", "reason", "components"})


@dataclass(frozen=True)
class SuppressedRule:
    rule_id: str
    reason: str
    components: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class SkippedRulesSummary:
    """Used in the rendered report's methodology section."""

    ids: list[str]
    reason: str


@dataclass(frozen=True)
class Suppression:
    suppressed: list[SuppressedRule] = field(default_factory=list)
    severity_overrides: dict[str, str] = field(default_factory=dict)
    category_weight_overrides: dict[str, float] = field(default_factory=dict)

    @property
    def fully_suppressed_ids(self) -> set[str]:
        return {s.rule_id for s in self.suppressed if not s.components}

    @property
    def component_suppressions(self) -> dict[str, set[str]]:
        return {s.rule_id: set(s.components) for s in self.suppressed if s.components}


def load_suppression(path: str | Path) -> Suppression:
    """Load a suppression YAML file. Missing file -> empty Suppression."""
    p = Path(path)
    try:
        if entry_mode(p) is None:
            return Suppression()
    except OSError as exc:
        # Without its suppressions the project would get another grade.
        raise RubricValidationError(f"{p.name}: could not read YAML") from exc
    raw = load_config_yaml(p)
    if not isinstance(raw, dict):
        raise RubricValidationError(
            f"{path}: suppression config must be a mapping, got {type(raw).__name__}"
        )
    return _parse(raw, source=p.name)


def _parse(raw: dict[str, Any], *, source: str) -> Suppression:
    reject_unknown_keys(raw, PROJECT_CONFIG_KEYS, where=source)
    suppressed: list[SuppressedRule] = []
    suppressed_raw = raw.get("suppress", [])
    if not isinstance(suppressed_raw, list):
        raise RubricValidationError(f"{source}: suppress must be a list")
    seen_rules: set[str] = set()
    for entry in suppressed_raw:
        if not isinstance(entry, dict):
            raise RubricValidationError(
                f"{source}: suppress entries must be mappings; got {describe_value(entry)}"
            )
        rule_id = entry.get("rule")
        if not isinstance(rule_id, str) or not rule_id:
            raise RubricValidationError(f"{source}: suppress entry missing 'rule' string")
        _validate_identifier(rule_id, field="suppress rule", source=source)
        if rule_id in seen_rules:
            raise RubricValidationError(f"{source}: suppress lists {rule_id} more than once")
        seen_rules.add(rule_id)
        reject_unknown_keys(entry, SUPPRESS_ENTRY_KEYS, where=f"{source}: suppress[{rule_id}]")
        # rule_id was checked by _validate_identifier, so it is safe to echo below.
        reason_raw = entry.get("reason")
        if reason_raw is not None and not isinstance(reason_raw, str):
            raise RubricValidationError(f"{source} {rule_id}: 'reason' must be a string")
        reason = (reason_raw or "").strip()
        components = entry.get("components", [])
        if not isinstance(components, list):
            raise RubricValidationError(
                f"{source}: suppress[{rule_id}] 'components' must be a list"
            )
        if not all(isinstance(component, str) for component in components):
            raise RubricValidationError(
                f"{source}: suppress[{rule_id}] 'components' must be a list of strings"
            )
        suppressed.append(
            SuppressedRule(rule_id=rule_id, reason=reason, components=list(components))
        )

    severity_overrides_raw = raw.get("severity_overrides", {})
    if not isinstance(severity_overrides_raw, dict):
        raise RubricValidationError(f"{source}: severity_overrides must be a mapping")
    severity_overrides: dict[str, str] = {}
    for rule_id, sev in severity_overrides_raw.items():
        _validate_identifier(rule_id, field="severity_overrides key", source=source)
        if not isinstance(sev, str) or sev not in VALID_SEVERITIES:
            raise RubricValidationError(
                f"{source}: severity_overrides[{describe_value(rule_id)}] = "
                f"{describe_value(sev)} is not a valid severity"
            )
        severity_overrides[str(rule_id)] = str(sev)

    weight_overrides_raw = raw.get("category_weights", {})
    if not isinstance(weight_overrides_raw, dict):
        raise RubricValidationError(f"{source}: category_weights override must be a mapping")
    weight_overrides: dict[str, float] = {}
    for cat, w in weight_overrides_raw.items():
        if isinstance(w, bool) or not isinstance(w, (int, float)):
            raise RubricValidationError(
                f"{source}: category_weights[{describe_value(cat)}] is not numeric ("
                f"{describe_value(w)})"
            )
        try:
            number = float(w)
        except OverflowError as exc:
            raise RubricValidationError(
                f"{source}: category_weights[{describe_value(cat)}] must be a finite"
                f" number between 0 and 1"
            ) from exc
        if not math.isfinite(number) or not 0 <= number <= 1:
            raise RubricValidationError(
                f"{source}: category_weights[{describe_value(cat)}] must be a finite "
                f"number between 0 and 1 (got {describe_value(w)})"
            )
        weight_overrides[str(cat)] = number

    return Suppression(
        suppressed=suppressed,
        severity_overrides=severity_overrides,
        category_weight_overrides=weight_overrides,
    )


# ---------------------------------------------------------------------------
# Application
# ---------------------------------------------------------------------------


def apply_to_rubric(rubric: Rubric, suppression: Suppression) -> Rubric:
    """Return a new Rubric with severity + weight overrides applied.

    Suppressed rules stay in the rubric for methodology summaries; the grader
    excludes fully suppressed IDs when it resolves the effective rule
    inventory. Category weights are re-normalized so they continue to sum to
    1.0.
    """
    rule_ids = {rule.id for rule in rubric.rules} | RETIRED_RULE_IDS
    unknown_suppressed = sorted({entry.rule_id for entry in suppression.suppressed} - rule_ids)
    if unknown_suppressed:
        raise RubricValidationError(f"unknown suppressed rule ID: {unknown_suppressed[0]}")
    unknown_severity = sorted(set(suppression.severity_overrides) - rule_ids)
    if unknown_severity:
        raise RubricValidationError(f"unknown severity override rule ID: {unknown_severity[0]}")
    unknown_categories = sorted(
        set(suppression.category_weight_overrides) - set(rubric.category_weights)
    )
    if unknown_categories:
        raise RubricValidationError(f"unknown category weight override: {unknown_categories[0]}")

    new_rules = [
        replace(r, severity=suppression.severity_overrides.get(r.id, r.severity))
        for r in rubric.rules
    ]
    new_weights = dict(rubric.category_weights)
    for cat, w in suppression.category_weight_overrides.items():
        new_weights[cat] = w
    if math.fsum(w for w in new_weights.values() if w > 0) <= 0:
        raise RubricValidationError(
            "category_weights leave no positive weight; keep at least one category above 0"
        )
    new_weights = _renormalize(new_weights)
    return replace(rubric, rules=new_rules, category_weights=new_weights)


def retired_entries(rubric: Rubric, suppression: Suppression) -> list[str]:
    """Return the retired rules that a project file names and the pack does not have."""
    named = {entry.rule_id for entry in suppression.suppressed}
    named |= set(suppression.severity_overrides)
    return sorted(named & RETIRED_RULE_IDS - {rule.id for rule in rubric.rules})


def apply_to_findings(findings: list[Finding], suppression: Suppression) -> list[Finding]:
    """Drop findings for fully-suppressed rules; keep others.

    Component-level suppressions are honored only when the finding has a
    1:1 link to a single component, which the current finding shape does
    not expose. They are passed through unchanged for now and noted in
    the methodology summary.
    """
    fully = suppression.fully_suppressed_ids
    if not fully and not suppression.severity_overrides:
        return list(findings)
    out: list[Finding] = []
    for f in findings:
        if f.id in fully:
            continue
        new_severity = suppression.severity_overrides.get(f.id, f.severity)
        if new_severity != f.severity:
            out.append(_with_severity(f, new_severity))
        else:
            out.append(f)
    return out


def summarize_suppressed(
    suppression: Suppression, applicable_ids: set[str]
) -> list[SkippedRulesSummary]:
    """Group suppression entries for the rendered methodology section."""
    by_reason: dict[str, list[str]] = {}
    for s in suppression.suppressed:
        if not s.rule_id or s.components or s.rule_id not in applicable_ids:
            continue
        key = s.reason or "(no reason recorded)"
        by_reason.setdefault(key, []).append(s.rule_id)
    return [
        SkippedRulesSummary(ids=sorted(ids), reason=reason) for reason, ids in by_reason.items()
    ]


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _renormalize(weights: dict[str, float]) -> dict[str, float]:
    total = math.fsum(w for w in weights.values() if w > 0)
    if total <= 0:  # defensive: apply_to_rubric rejects all-zero weights first
        return weights
    return {k: (v / total if v > 0 else 0.0) for k, v in weights.items()}


def _with_severity(f: Finding, severity: str) -> Finding:
    return Finding(
        id=f.id,
        severity=severity,  # type: ignore[arg-type]
        category=f.category,
        title=f.title,
        body=list(f.body),
        actions=list(f.actions),
    )
