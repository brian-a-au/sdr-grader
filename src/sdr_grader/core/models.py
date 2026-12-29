"""Normalized internal model.

The contract every adapter produces and every rule consumes. Rules write
generic logic against this model; the renderer never sees it directly.

See docs/ADAPTER_GUIDE.md. The shapes here are load-bearing — adding fields is fine,
renaming or removing them breaks the rule contract.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

Platform = Literal["cja", "aa"]
ComponentType = Literal["metric", "dimension", "derived_field"]
Polarity = Literal["positive", "negative", "neutral"]


@dataclass
class Component:
    """Generic component: dimension, metric, or derived field."""

    id: str
    name: str
    description: str | None
    component_type: ComponentType
    data_type: str | None
    polarity: Polarity | None
    created_at: str | None
    modified_at: str | None
    owner: str | None
    tags: list[str] = field(default_factory=list)
    platform_specific: dict[str, object] = field(default_factory=dict)
    # What a derived field is in the data view. None for other components, and
    # when the export does not say it.
    derived_kind: Literal["metric", "dimension"] | None = None


@dataclass
class Segment:
    id: str
    name: str
    description: str | None
    definition: dict[str, object]
    nesting_depth: int
    container_types: list[str]
    references: list[str] = field(default_factory=list)
    created_at: str | None = None
    modified_at: str | None = None
    owner: str | None = None
    # Governance signals — adapters normalize across CJA's first-class
    # `approved`/`shared_to_count` and AA's `extra.publishingStatus.published`
    # / `len(extra.shares)`. None means the field was absent (no signal);
    # False/0 means the field was present and indicates not-approved /
    # not-shared.
    approved: bool | None = None
    shared_to_count: int | None = None
    platform_specific: dict[str, object] = field(default_factory=dict)
    # See CalculatedMetric.shortened_references.
    shortened_references: frozenset[str] = frozenset()


@dataclass(frozen=True)
class ReferenceClassification:
    """Definition-derived kinds and uncertainty; never target availability."""

    kinds: frozenset[str] = frozenset()
    blockers: frozenset[str] = frozenset()


@dataclass
class CalculatedMetric:
    id: str
    name: str
    description: str | None
    formula: dict[str, object]
    formula_text: str
    attribution_model: str | None
    allocation: str | None
    complexity_score: float
    references: list[str] = field(default_factory=list)
    created_at: str | None = None
    modified_at: str | None = None
    owner: str | None = None
    # Governance signals — see Segment.approved / Segment.shared_to_count.
    approved: bool | None = None
    shared_to_count: int | None = None
    platform_specific: dict[str, object] = field(default_factory=dict)
    # Companion metadata only: canonical references remain authoritative for
    # relationships. Missing classification means unknown, including legacy models.
    reference_classifications: dict[str, ReferenceClassification] = field(default_factory=dict)
    # Those of `references` that are only the last part of an ID, because the
    # exporter shortened it and nothing gives the whole ID. They show what is
    # used, but a missing component cannot be told from them.
    shortened_references: frozenset[str] = frozenset()


@dataclass
class Implementation:
    """Top-level container for a graded implementation."""

    platform: Platform
    instance_id: str
    instance_name: str
    snapshot_taken_at: str | None
    snapshot_source: str
    adapter_version: str
    metrics: list[Component]
    dimensions: list[Component]
    segments: list[Segment]
    calculated_metrics: list[CalculatedMetric]
    derived_fields: list[Component]
    raw: dict[str, object]
    # Optional supplementary inputs (Launch property exports, Workspace project
    # exports, AEP governance API outputs, etc.) keyed by user-supplied name.
    # Rules read from this when the appropriate key is present; absent keys
    # are simply skipped so rules that need supplementary data can opt-in
    # gracefully.
    supplementary_data: dict[str, object] = field(default_factory=dict)
    # Runtime-derived evidence that another snapshot exists for this exact
    # platform + instance. None means the input mode could not establish
    # either presence or absence.
    history_present: bool | None = None
    # Adapter-supplied IDs that resolve without an inventory row (built-ins
    # and aliases). Kept separate so they do not inflate component counts.
    available_reference_ids: set[str] = field(default_factory=set)
    # Adapter-proven aliases -> exported canonical IDs. Resolution must keep
    # namespaces distinct unless the adapter explicitly establishes an alias.
    reference_aliases: dict[str, str] = field(default_factory=dict)
    # Families that the export does not hold, e.g., {"segments": "failed"}, with
    # "failed" (Adobe did not return it) or "left_out" (the run did not ask for
    # it). Their lists are empty, but that says nothing about the platform.
    missing_families: dict[str, str] = field(default_factory=dict)
    # Fields that no calculated metric of the export has, although it has some
    # metrics. So far only "complexity_score".
    missing_calc_fields: frozenset[str] = frozenset()
