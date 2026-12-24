"""Which kinds of component each check reads.

An export can lack a kind of component, e.g., because Adobe did not return the
segments. A rule that reads only missing kinds has nothing to judge: it is not
assessed. Without this table it would pass, or report references as broken only
because their targets were not exported.
"""

from __future__ import annotations

from typing import NamedTuple

from sdr_grader.core.models import Implementation
from sdr_grader.rules.rubric import RuleDefinition


class _Param(NamedTuple):
    """The kinds that a param of the rule names, or the default of the check."""

    key: str
    default: tuple[str, ...]


_METRICS, _DIMENSIONS = ("metrics",), ("dimensions",)
_DERIVED, _SEGMENTS, _CALCULATED = ("derived_fields",), ("segments",), ("calculated_metrics",)
_COMPONENTS = ("metrics", "dimensions", "derived_fields")
_CONSUMERS = ("segments", "calculated_metrics")
_ALL = (*_COMPONENTS, *_CONSUMERS)

# Every group of a check needs at least one of its kinds in the export.
NEEDS: dict[str, tuple[tuple[str, ...] | _Param, ...]] = {
    # Schema hygiene
    "missing_descriptions": (_Param("targets", _COMPONENTS),),
    "duplicate_component_names": (_Param("targets", _COMPONENTS),),
    "broken_references": (_CONSUMERS, _METRICS, _DIMENSIONS),
    "type_name_mismatch": (_METRICS,),
    "deprecated_components": (_COMPONENTS, _CONSUMERS),
    "persistence_lookback_exceeds_cap": (("dimensions", "derived_fields"),),
    "derived_field_cycles": (_DERIVED,),
    "derived_field_broken_refs": (_DERIVED, _METRICS, _DIMENSIONS),
    # Naming
    "prefix_consistency": (_Param("target", _DIMENSIONS),),
    "casing_consistency": (_Param("target", _DIMENSIONS),),
    "regex_match_id": (_Param("targets", _ALL),),
    "semantic_consistency": (_ALL,),
    # Segments
    "container_mixing": (_SEGMENTS,),
    "circular_segments": (_SEGMENTS,),
    "segments_missing_descriptions": (_SEGMENTS,),
    "duplicate_segments": (_SEGMENTS,),
    "segment_nesting_depth": (_SEGMENTS,),
    "orphan_segments": (_SEGMENTS, _CALCULATED),
    # Calculated metrics
    "calc_metrics_missing_descriptions": (_CALCULATED,),
    "calc_formula_broken_refs": (_CALCULATED, _METRICS, _DIMENSIONS),
    "calc_complexity_threshold": (_CALCULATED,),
    "calc_near_duplicates": (_CALCULATED,),
    "calc_identical_formula_text": (_CALCULATED,),
    "calc_deprecated_allocations": (_CALCULATED,),
    "orphan_calc_metrics": (_CALCULATED, _SEGMENTS),
    # Attribution
    "attribution_default_last_touch": (_CALCULATED,),
    "attribution_missing": (_CALCULATED,),
    "attribution_inconsistency": (_CALCULATED,),
    "attribution_setting_undocumented": (_METRICS,),
    # Governance
    "missing_owners": (_COMPONENTS,),
    "missing_tags": (_COMPONENTS,),
    "doc_drift": (_COMPONENTS,),
    "snapshot_history_absent": (),
    "snapshot_age": (),
    "sdr_doc_absent": (),
    # AI readiness
    "description_echoes_name": (_Param("targets", _ALL),),
    "placeholder_descriptions": (_Param("targets", _ALL),),
    "thin_descriptions": (_Param("targets", _ALL),),
    "default_labels_unrenamed": (_Param("targets", ("dimensions", "metrics")),),
    "cross_kind_name_collisions": (
        ("dimensions", "derived_fields"),
        ("metrics", "calculated_metrics"),
    ),
    # These read supplementary evidence. The aa_* and ossie_* checks have their own
    # assessment; for the Launch check see missing_evidence().
    "aa_allocation_expiration": (),
    "aa_event_type": (),
    "aa_serialization": (),
    "aa_merchandising": (),
    "ossie_calc_metrics_portable": (),
    "ossie_vendor_only_or_placeholder": (),
    "ossie_dropped_silent": (),
    "ossie_dropped_or_rejected": (),
    "launch_required_data_elements": (),
}


# The field of a calculated metric that a check judges.
_CALC_FIELDS = {"calc_complexity_threshold": "complexity_score"}


def missing_evidence(rule: RuleDefinition, impl: Implementation) -> str | None:
    """Say which evidence the rule lacks although its components are there."""
    calc_field = _CALC_FIELDS.get(rule.check)
    if calc_field in impl.missing_calc_fields:
        return f"the export has no {calc_field.replace('_', ' ')} of any calculated metric"
    if rule.check == "launch_required_data_elements":
        if "launch" not in impl.supplementary_data:
            return "launch input absent"
        launch = impl.supplementary_data["launch"]
        if not isinstance(launch, dict) or not isinstance(launch.get("data_elements"), list):
            return "launch input has no data_elements list"
    return None


def unmet_need(rule: RuleDefinition, impl: Implementation) -> tuple[str, ...]:
    """Return the missing kinds that keep a rule from being assessed, or ().

    A rule that finds a part of its components in the export is assessed on that
    part. A check that is not in NEEDS is always assessed.
    """
    for group in _groups(rule, impl):
        if group and all(kind in impl.missing_families for kind in group):
            return tuple(kind for kind in impl.missing_families if kind in group)
    return ()


def missing_kinds(rule: RuleDefinition, impl: Implementation) -> tuple[str, ...]:
    """Return every missing kind that the rule reads, assessed or not."""
    read = {kind for group in _groups(rule, impl) for kind in group}
    return tuple(kind for kind in impl.missing_families if kind in read)


def _groups(rule: RuleDefinition, impl: Implementation) -> list[tuple[str, ...]]:
    groups = []
    for group in NEEDS.get(rule.check, ()):
        if isinstance(group, _Param):
            named = rule.params.get(group.key) or group.default
            group = (named,) if isinstance(named, str) else tuple(named)
        if impl.platform == "aa":  # AA has no derived fields
            group = tuple(kind for kind in group if kind != "derived_fields")
        groups.append(group)
    return groups
