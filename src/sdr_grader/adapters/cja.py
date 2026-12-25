"""CJA adapter: cja_auto_sdr JSON output -> normalized Implementation.

Reads the JSON shape produced by `cja_auto_sdr ... --format json`. Maps
platform vocabulary into the model in core/models.py. Validates the input
shape and raises InvalidSnapshotError with an explicit message on failure.

See core/models.py (model contract), docs/ADAPTER_GUIDE.md, and the
upstream cja_auto_sdr repo for the authoritative output shape.
"""

from __future__ import annotations

import json
import math
from dataclasses import replace
from typing import Any

from sdr_grader.adapters.coverage import missing_families
from sdr_grader.core.attribution import allocation_models
from sdr_grader.core.exceptions import InvalidSnapshotError
from sdr_grader.core.models import (
    CalculatedMetric,
    Component,
    Implementation,
    ReferenceClassification,
    Segment,
)
from sdr_grader.core.segment_identity import validate_segment_identities
from sdr_grader.core.structure_limits import (
    validate_decoded_structure,
    validate_definition_structure,
    validate_snapshot_structure,
    validate_unicode_scalars,
)
from sdr_grader.core.timeparse import select_snapshot_timestamp
from sdr_grader.input.json_io import DuplicateJSONKeyError, unique_object


def adapt(snapshot: dict[str, Any], *, source: str = "<unknown>") -> Implementation:
    """Convert a parsed cja_auto_sdr JSON snapshot into an Implementation."""
    if not isinstance(snapshot, dict):
        raise InvalidSnapshotError(f"expected top-level JSON object, got {type(snapshot).__name__}")
    validate_snapshot_structure(snapshot, label="CJA snapshot")

    metadata = _require_dict(snapshot, "metadata")
    metrics_raw = _require_list(snapshot, "metrics")
    dimensions_raw = _require_list(snapshot, "dimensions")

    instance_id = exported_instance_id(snapshot)
    if not instance_id:
        raise InvalidSnapshotError(
            "snapshot metadata is missing 'Data View ID'; not a CJA snapshot?"
        )

    instance_name = (
        _present(metadata.get("Data View Name"))
        or _present(metadata.get("data_view_name"))
        or _present(metadata.get("dataViewName"))
        or instance_id
    )
    snapshot_taken_at = select_snapshot_timestamp(
        metadata.get("Generation Timestamp"),
        metadata.get("generation_timestamp"),
        metadata.get("generated_at"),
        # The key real cja_auto_sdr exports actually carry (value like
        # "2026-05-20 10:56:29 PDT"). The grader parses the explicit
        # timezone allowlist without consulting host locale settings.
        # Found via the private corpus, 2026-07-17.
        metadata.get("Generated Date & timestamp and timezone"),
    )

    adapter_version = metadata.get("Tool Version") or metadata.get("tool_version") or "unknown"

    derived_fields = _adapt_derived_fields(snapshot.get("derived_fields"))
    # The --include-all-inventory export shape echoes each derived field's
    # ID into the inline dimensions/metrics arrays as well. Without
    # dedupe, the same component lands twice in all_components() and
    # SCH-001 (duplicate names) false-fires. The enriched record from
    # derived_fields wins (it carries complexity_score, functions_used,
    # etc.); the inline echo is dropped once its own evidence is kept.
    derived_ids = {df.id for df in derived_fields}

    def _echoes_derived_field(record: Any) -> bool:
        # Compare on the same normalized (str) IDs and the same aliases
        # _component_from_record accepts, or numeric/aliased echoes slip
        # through and SCH-001 false-fires on the duplicate name.
        if not isinstance(record, dict):
            return False
        inline_id = record.get("id") or record.get("component_id") or record.get("metric_id")
        return inline_id is not None and str(inline_id) in derived_ids

    echoes: dict[str, Component] = {}
    for collection, component_type, records in (
        ("metrics", "metric", metrics_raw),
        ("dimensions", "dimension", dimensions_raw),
    ):
        for index, record in enumerate(records):
            if _echoes_derived_field(record):
                echo = _component_from_record(
                    record, component_type, collection=collection, index=index
                )
                echoes.setdefault(echo.id, echo)
    derived_fields = [_with_inline_evidence(df, echoes.get(df.id)) for df in derived_fields]

    metrics = [
        _component_from_record(
            record,
            "metric",
            collection="metrics",
            index=index,
        )
        for index, record in enumerate(metrics_raw)
        if not _echoes_derived_field(record)
    ]
    dimensions = [
        _component_from_record(
            record,
            "dimension",
            collection="dimensions",
            index=index,
        )
        for index, record in enumerate(dimensions_raw)
        if not _echoes_derived_field(record)
    ]
    calculated_metrics = _adapt_calculated_metrics(snapshot.get("calculated_metrics"))
    segments = _adapt_segments(snapshot.get("segments"))
    reference_aliases = _reference_aliases([*dimensions, *derived_fields])

    impl = Implementation(
        platform="cja",
        instance_id=str(instance_id),
        instance_name=str(instance_name),
        snapshot_taken_at=snapshot_taken_at,
        snapshot_source=source,
        adapter_version=str(adapter_version),
        metrics=metrics,
        dimensions=dimensions,
        segments=segments,
        calculated_metrics=calculated_metrics,
        derived_fields=derived_fields,
        raw=snapshot,
        available_reference_ids=_available_reference_ids([*dimensions, *derived_fields]),
        reference_aliases=reference_aliases,
        missing_families=_missing_families(snapshot, metrics_raw, dimensions_raw),
    )
    validate_segment_identities(impl)
    return impl


def exported_instance_id(snapshot: dict[str, Any]) -> Any:
    """Return the data view ID as exported, or a falsy value without one."""
    metadata = snapshot.get("metadata")
    if not isinstance(metadata, dict):
        return None
    return (
        metadata.get("Data View ID") or metadata.get("data_view_id") or metadata.get("dataViewId")
    )


def _available_reference_ids(dimensions: list[Component]) -> set[str]:
    """CJA API IDs remain legacy-named even when the UI uses new labels.

    These core metrics exist independently of the exported inventory. Keep
    aliases namespace-specific: a metric must not resolve a dimension ID.
    https://developer.adobe.com/cja-apis/docs/endpoints/metrics/
    """
    available = {
        "metrics/occurrences",  # Events
        "metrics/visits",  # Sessions
        "metrics/visitors",  # People
    }
    available.update(_reference_aliases(dimensions))
    return available


def _reference_aliases(dimensions: list[Component]) -> dict[str, str]:
    """Map only the established dimension/variable namespace equivalence.

    An exact exported ID takes precedence over an alias. Neither bare suffixes
    nor metrics with matching suffixes establish additional aliases.
    """
    known = {component.id for component in dimensions}
    aliases = {}
    for component in dimensions:
        namespace, separator, name = component.id.partition("/")
        if separator and namespace in {"dimensions", "variables"}:
            alternate = "variables" if namespace == "dimensions" else "dimensions"
            alias = f"{alternate}/{name}"
            if alias not in known:
                aliases[alias] = component.id
    return aliases


# ---------------------------------------------------------------------------
# Component mapping (metrics, dimensions)
# ---------------------------------------------------------------------------


def _component_from_record(
    record: dict[str, Any],
    component_type: str,
    *,
    collection: str | None = None,
    index: int | None = None,
) -> Component:
    context = _record_context(collection or f"{component_type}s", index)
    if not isinstance(record, dict):
        raise InvalidSnapshotError(
            f"{context}: expected {component_type} record to be an object, "
            f"got {type(record).__name__}"
        )

    component_id = record.get("id") or record.get("component_id") or record.get("metric_id")
    if not component_id:
        raise InvalidSnapshotError(
            f"{context}: {component_type} record is missing 'id' "
            "(required identifier key: 'id', 'component_id', or 'metric_id')"
        )

    name = _present(record.get("name")) or _present(record.get("title")) or component_id
    description = _normalize_description(record.get("description"))
    data_type = _present(record.get("dataType")) or _present(record.get("type"))
    polarity = _normalize_polarity(record.get("polarity"))

    handled = {
        "id",
        "name",
        "title",
        "description",
        "dataType",
        "type",
        "polarity",
        "tags",
        "owner",
        "created",
        "modified",
        "created_at",
        "modified_at",
    }
    platform_specific = {k: v for k, v in record.items() if k not in handled}

    return Component(
        id=str(component_id),
        name=str(name),
        description=description,
        component_type=component_type,  # type: ignore[arg-type]
        data_type=str(data_type) if data_type else None,
        polarity=polarity,
        created_at=_optional_timestamp(record.get("created") or record.get("created_at")),
        modified_at=_optional_timestamp(record.get("modified") or record.get("modified_at")),
        owner=_normalize_owner(record.get("owner")),
        tags=_parse_tag_list(record.get("tags")),
        platform_specific=platform_specific,
    )


# ---------------------------------------------------------------------------
# Derived fields
# ---------------------------------------------------------------------------


def _adapt_derived_fields(section: Any) -> list[Component]:
    if section is None:
        return []
    fields = _section_records(section, "fields")
    return [_derived_field_from_record(record, index=index) for index, record in enumerate(fields)]


def _with_inline_evidence(field: Component, echo: Component | None) -> Component:
    """Fill what only the inline row of a derived field carries.

    The derived_fields section of cja_auto_sdr has no tags, owner, dates or
    data view settings. A value that the section does have wins.
    """
    if echo is None:
        return field
    settings = {
        key: echo.platform_specific[key]
        for key in ("persistenceSetting", "attributionSetting")
        if key in echo.platform_specific
    }
    return replace(
        field,
        tags=field.tags or echo.tags,
        owner=field.owner or echo.owner,
        created_at=field.created_at or echo.created_at,
        modified_at=field.modified_at or echo.modified_at,
        platform_specific={**settings, **field.platform_specific},
    )


def _derived_field_from_record(record: dict[str, Any], *, index: int | None = None) -> Component:
    context = _record_context("derived_fields", index)
    if not isinstance(record, dict):
        raise InvalidSnapshotError(
            f"{context}: expected derived field record to be an object, got {type(record).__name__}"
        )
    component_id = record.get("component_id") or record.get("id")
    if not component_id:
        raise InvalidSnapshotError(
            f"{context}: derived field record is missing 'component_id' "
            "(required identifier key: 'component_id' or 'id')"
        )

    name = _present(record.get("component_name")) or _present(record.get("name")) or component_id
    description = _normalize_description(record.get("description"))
    handled = {
        "component_id",
        "component_name",
        "id",
        "name",
        "description",
        "tags",
        "owner",
        "created",
        "modified",
        "created_at",
        "modified_at",
    }
    platform_specific = {k: v for k, v in record.items() if k not in handled}

    return Component(
        id=str(component_id),
        name=str(name),
        description=description,
        component_type="derived_field",
        data_type=_optional_str(
            _present(record.get("output_type")) or _present(record.get("inferred_output_type"))
        ),
        polarity=None,
        created_at=_optional_timestamp(record.get("created") or record.get("created_at")),
        modified_at=_optional_timestamp(record.get("modified") or record.get("modified_at")),
        owner=_normalize_owner(record.get("owner")),
        tags=_parse_tag_list(record.get("tags")),
        platform_specific=platform_specific,
        derived_kind=_derived_kind(record.get("component_type"), str(component_id)),
    )


def _derived_kind(component_type: Any, component_id: str) -> Any:
    """Return "metric" or "dimension" from the record, or else from the ID."""
    declared = component_type.strip().lower() if isinstance(component_type, str) else ""
    if declared in ("metric", "dimension"):
        return declared
    namespace = component_id.partition("/")[0] if "/" in component_id else ""
    kinds = {"metrics": "metric", "variables": "dimension", "dimensions": "dimension"}
    return kinds.get(namespace)


# ---------------------------------------------------------------------------
# Calculated metrics
# ---------------------------------------------------------------------------


def _adapt_calculated_metrics(section: Any) -> list[CalculatedMetric]:
    if section is None:
        return []
    records = _section_records(section, "metrics")
    return [_calc_metric_from_record(record, index=index) for index, record in enumerate(records)]


def _calc_metric_from_record(
    record: dict[str, Any], *, index: int | None = None
) -> CalculatedMetric:
    context = _record_context("calculated_metrics", index)
    if not isinstance(record, dict):
        raise InvalidSnapshotError(
            f"{context}: expected calculated metric record to be an object, "
            f"got {type(record).__name__}"
        )
    metric_id = record.get("metric_id") or record.get("id")
    if not metric_id:
        raise InvalidSnapshotError(
            f"{context}: calculated metric record is missing 'metric_id' "
            "(required identifier key: 'metric_id' or 'id')"
        )

    name = _present(record.get("metric_name")) or _present(record.get("name")) or metric_id
    description = _normalize_description(record.get("description"))
    formula = _parse_definition_json(
        record.get("definition_json"),
        label=f"calculated metric definition {metric_id!r}",
    )
    formula_text = (
        _text(record.get("formula_summary")) or _text(record.get("definition_summary")) or ""
    )
    references = _inventory_references(formula, record, segment=False)
    complexity = _safe_float(record.get("complexity_score"))

    attribution_model, allocation = _extract_attribution(formula)

    handled = {
        "metric_id",
        "id",
        "metric_name",
        "name",
        "description",
        "definition_json",
        "formula_summary",
        "definition_summary",
        "metric_references",
        "segment_references",
        "dimension_references",
        "complexity_score",
        "created",
        "modified",
        "created_at",
        "modified_at",
        "owner",
        "approved",
        "shared_to_count",
    }
    platform_specific = {k: v for k, v in record.items() if k not in handled}

    return CalculatedMetric(
        id=str(metric_id),
        name=str(name),
        description=description,
        formula=formula,
        formula_text=formula_text,
        attribution_model=attribution_model,
        allocation=allocation,
        complexity_score=complexity,
        references=references,
        reference_classifications=_cja_reference_classifications(formula, references),
        created_at=_optional_timestamp(record.get("created") or record.get("created_at")),
        modified_at=_optional_timestamp(record.get("modified") or record.get("modified_at")),
        owner=_normalize_owner(record.get("owner")),
        approved=_governance_approved(record),
        shared_to_count=_governance_shared_to_count(record),
        platform_specific=platform_specific,
    )


def _inventory_references(
    definition: dict[str, Any], record: dict[str, Any], *, segment: bool
) -> list[str]:
    """Retain typed definition IDs and reconcile exporter summary spellings.

    cja_auto_sdr 3.11.7/3.12.0 abbreviates summaries to the final slash (or
    dot) part. Only a unique typed reference *in this definition and kind*
    establishes that abbreviation. Inventory suffix matches are not aliases.
    Independent summary evidence survives absent/partial/unknown definitions.
    """
    typed: dict[str, set[str]] = {"metric": set(), "dimension": set(), "segment": set()}

    def add(kind: str, value: Any) -> None:
        if isinstance(value, str) and value.strip() and value.strip() != "-":
            typed[kind].add(value.strip())

    def walk(node: Any) -> None:
        if isinstance(node, dict):
            func = node.get("func")
            if func in ("metric", "event"):
                add("metric", node.get("name"))
            elif func == "attr":
                add("dimension", node.get("name"))
            elif func in ("segment", "segment-ref"):
                value = node.get("segment_id", node.get("id"))
                if not segment and func == "segment" and isinstance(value, (dict, list)):
                    value = _calc_segment_reference_id(value)
                add("segment", value)
            if segment:
                # CJA segment exporter also accepts these explicit ID slots.
                for key, kind in (
                    ("dimension", "dimension"),
                    ("dim", "dimension"),
                    ("metric", "metric"),
                    ("segment", "segment"),
                    ("seg", "segment"),
                ):
                    add(kind, node.get(key))
            for key, value in node.items():
                # Comparison literals are data, even if shaped like an AST.
                if key not in {"str", "list", "glob", "description", "name"}:
                    walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)

    walk(definition)
    fields = {"metric_references": "metric", "segment_references": "segment"}
    if segment:
        fields.update(dimension_references="dimension", other_segment_references="segment")
    refs = set().union(*typed.values())
    for field, kind in fields.items():
        abbreviations: dict[str, set[str]] = {}
        for ref in typed[kind]:
            short = ref.rsplit("/", 1)[-1] if "/" in ref else ref.rsplit(".", 1)[-1]
            abbreviations.setdefault(short, set()).add(ref)
        for ref in _inventory_ref_list(record.get(field)):
            matches = abbreviations.get(ref, set())
            if ref in typed[kind] or len(matches) != 1:
                refs.add(ref)
            else:
                refs.update(matches)
    if not segment:
        # cja_auto_sdr writes short names here, and the definition already gives
        # their full IDs. A short name that no definition explains would only be
        # reported as a broken reference, so just full IDs count.
        refs.update(
            ref
            for ref in _inventory_ref_list(record.get("dimension_references"))
            if ref.startswith(("variables/", "dimensions/"))
        )
    return sorted(refs)


def _calc_segment_reference_id(value: Any) -> str:
    """Unwrap the exporter's typed segment slot without shortening its ID.

    cja_auto_sdr 3.12.0 _normalize_reference_value selects the first usable
    list entry or mapping slot in this order. Only this reference-bearing
    slot establishes identity; arbitrary nested objects do not.
    """
    if isinstance(value, str):
        return value.strip() if value.strip().lower() not in {"", "nan", "none", "null"} else ""
    if isinstance(value, dict):
        value = [
            value[key]
            for key in ("segment_id", "id", "name", "metric", "value", "val")
            if key in value
        ]
    if isinstance(value, list):
        for item in value:
            if reference := _calc_segment_reference_id(item):
                return reference
    return ""


def _inventory_ref_list(value: Any) -> list[str]:
    """Full inventories use lists; tabular records use comma-separated IDs.

    Do not stringify malformed members into IDs. JSON-looking invalid input
    retains the optional-field empty fallback; resource limits still apply.
    This exporter-specific parser does not change the shared list helper.
    """
    if isinstance(value, str):
        value = value.strip()
        if not value or value == "-":
            return []
        if value[0] in '[{"' or value in {"null", "true", "false"}:
            try:
                value = json.loads(value, object_pairs_hook=unique_object)
            except json.JSONDecodeError:
                return []
            except DuplicateJSONKeyError:
                raise InvalidSnapshotError(
                    "reference list JSON contains duplicate object keys"
                ) from None
            except (ValueError, RecursionError) as exc:
                raise InvalidSnapshotError("reference list JSON exceeds decoder limits") from exc
            validate_decoded_structure(value, label="reference list")
            validate_unicode_scalars(value, label="reference list")
        else:
            value = value.split(",")
    if not isinstance(value, list):
        return []
    return [
        item.strip()
        for item in value
        if isinstance(item, str) and item.strip() and item.strip() != "-"
    ]


def _extract_attribution(formula: dict[str, Any]) -> tuple[str | None, str | None]:
    """Extract attribution model and allocation from a parsed CJA formula.

    CJA stores the setting on each metric of the formula, as `allocation-model`.
    Two older shapes come first: a flat top level (`{attribution, allocation,
    func: 'divide', ...}`) and the same keys under a func dict.
    """
    if not isinstance(formula, dict):
        return None, None
    attribution_model = (
        _text(formula.get("attribution"))
        or _text(formula.get("attribution_model"))
        or _text(formula.get("model"))
    )
    allocation = _text(formula.get("allocation"))
    func = formula.get("func")
    if isinstance(func, dict):
        attribution_model = (
            attribution_model or _text(func.get("attribution")) or _text(func.get("model"))
        )
        allocation = allocation or _text(func.get("allocation"))
    if attribution_model or allocation:
        return attribution_model, allocation
    return allocation_models(formula)


# ---------------------------------------------------------------------------
# Segments
# ---------------------------------------------------------------------------


def _adapt_segments(section: Any) -> list[Segment]:
    if section is None:
        return []
    records = _section_records(section, "segments")
    return [_segment_from_record(record, index=index) for index, record in enumerate(records)]


def _segment_from_record(record: dict[str, Any], *, index: int | None = None) -> Segment:
    context = _record_context("segments", index)
    if not isinstance(record, dict):
        raise InvalidSnapshotError(
            f"{context}: expected segment record to be an object, got {type(record).__name__}"
        )
    segment_id = record.get("segment_id") or record.get("id")
    if not segment_id:
        raise InvalidSnapshotError(
            f"{context}: segment record is missing 'segment_id' "
            "(required identifier key: 'segment_id' or 'id')"
        )

    name = _present(record.get("segment_name")) or _present(record.get("name")) or segment_id
    description = _normalize_description(record.get("description"))
    definition = _parse_definition_json(
        record.get("definition_json"),
        label=f"segment definition {segment_id!r}",
    )
    # cja_auto_sdr's nesting_depth also adds a level for every pred, preds,
    # exclude and sequence step, so it is not comparable with AA. Count
    # containers from the definition, as the AA adapter does, and keep the
    # exported value only when the snapshot carries no definition.
    if definition:
        nesting_depth = _container_depth(definition)
    else:
        nesting_depth = _safe_int(record.get("nesting_depth"))
    container_types = _extract_container_types(record.get("container_type"), definition)
    references = _inventory_references(definition, record, segment=True)

    handled = {
        "segment_id",
        "id",
        "segment_name",
        "name",
        "description",
        "definition_json",
        "nesting_depth",
        "container_type",
        "dimension_references",
        "metric_references",
        "other_segment_references",
        "segment_references",
        "created",
        "modified",
        "created_at",
        "modified_at",
        "owner",
        "approved",
        "shared_to_count",
    }
    platform_specific = {k: v for k, v in record.items() if k not in handled}

    return Segment(
        id=str(segment_id),
        name=str(name),
        description=description,
        definition=definition,
        nesting_depth=nesting_depth,
        container_types=container_types,
        references=references,
        created_at=_optional_timestamp(record.get("created") or record.get("created_at")),
        modified_at=_optional_timestamp(record.get("modified") or record.get("modified_at")),
        owner=_normalize_owner(record.get("owner")),
        approved=_governance_approved(record),
        shared_to_count=_governance_shared_to_count(record),
        platform_specific=platform_specific,
    )


def _extract_container_types(declared_container: Any, definition: dict[str, Any]) -> list[str]:
    """Collect distinct container 'context' values from a CJA segment definition.

    Falls back to the upstream-declared container_type if the definition shape
    doesn't expose nested containers (e.g. records-only output).
    """
    found: list[str] = []
    _walk_for_contexts(definition, found)
    if not found and _text(declared_container):
        found = [declared_container]
    seen: set[str] = set()
    ordered: list[str] = []
    for ctx in found:
        if ctx not in seen:
            seen.add(ctx)
            ordered.append(ctx)
    return ordered


def _container_depth(node: Any) -> int:
    """Count nested `func: container` levels that declare a context.

    Same measure as the AA adapter's segment walk. Recursion is bounded by
    the definition structure budget (depth 100) checked during parsing.
    """
    if isinstance(node, dict):
        inner = max((_container_depth(value) for value in node.values()), default=0)
        if node.get("func") == "container" and _text(node.get("context")):
            return inner + 1
        return inner
    if isinstance(node, list):
        return max((_container_depth(item) for item in node), default=0)
    return 0


def _walk_for_contexts(node: Any, out: list[str]) -> None:
    if isinstance(node, dict):
        if node.get("func") == "container" and _text(node.get("context")):
            out.append(node["context"])
        for value in node.values():
            _walk_for_contexts(value, out)
    elif isinstance(node, list):
        for item in node:
            _walk_for_contexts(item, out)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


# The newest cja_auto_sdr version this release was validated against.
# Advance from recorded release validation with that exact generator version
# and the historical compatibility corpus; snapshot declarations alone do not
# establish this marker. Undeclared versions stay unknown and do not warn.
# The compatibility policy warns about newer declared versions, never refuses.
TESTED_THROUGH_GENERATOR_VERSION = "3.17.0"


def generator_version_warning(adapter_version: str) -> str | None:
    """Return warning text when the snapshot's generator is newer than the
    newest version this release was tested against, else None. Unparseable
    versions ("unknown", empty, suffixed builds) never warn. Vendored
    parity: behavior-identical copy in sdr-visualizer (see docs/ADAPTER_GUIDE.md); the
    per-platform constant value is the one deliberate difference."""
    tested = _version_tuple(TESTED_THROUGH_GENERATOR_VERSION)
    seen = _version_tuple(adapter_version)
    if tested is None or seen is None or seen <= tested:
        return None
    return (
        f"snapshot generator version {adapter_version} is newer than the "
        f"newest version this release was tested against "
        f"({TESTED_THROUGH_GENERATOR_VERSION}); newer snapshot fields may "
        "not be represented"
    )


def _version_tuple(value: str) -> tuple[int, ...] | None:
    parts = str(value).strip().split(".")
    try:
        return tuple(int(p) for p in parts)
    except ValueError:
        return None


def _require_dict(snapshot: dict[str, Any], key: str) -> dict[str, Any]:
    value = snapshot.get(key)
    if not isinstance(value, dict):
        raise InvalidSnapshotError(
            f"snapshot is missing required object '{key}'"
            f"{' (got null)' if value is None else f' (got {type(value).__name__})'}"
        )
    return value


def _require_list(snapshot: dict[str, Any], key: str) -> list[Any]:
    value = snapshot.get(key)
    if not isinstance(value, list):
        raise InvalidSnapshotError(
            f"snapshot is missing required array '{key}'"
            f"{' (got null)' if value is None else f' (got {type(value).__name__})'}"
        )
    return value


def _section_records(section: Any, records_key: str) -> list[dict[str, Any]]:
    """Pull the records list out of a cja_auto_sdr section.

    cja_auto_sdr writes either { records_key: [...] } (records-only mode) or
    { "summary": {...}, records_key: [...] } (inventory mode). Bare arrays are
    also accepted for forward-compat.
    """
    if isinstance(section, list):
        return list(section)
    if isinstance(section, dict):
        records = section.get(records_key)
        if records is None:
            return []
        if not isinstance(records, list):
            raise InvalidSnapshotError(
                f"section '{records_key}' must be a list, got {type(records).__name__}"
            )
        return [] if _inventory_status(section, records_key) else records
    raise InvalidSnapshotError(f"section must be object or list, got {type(section).__name__}")


# Each optional inventory of an export, with the key of its records.
_INVENTORIES = {"derived_fields": "fields", "calculated_metrics": "metrics", "segments": "segments"}


def _inventory_status(section: Any, records_key: str) -> str | None:
    """Return the status that cja_auto_sdr writes in place of records, or None.

    An inventory that failed, or that is empty in some exports, holds one row such
    as ``{"Status": "Segments inventory unavailable", "Data View ID": ..., "Note": ...}``.
    sdr-visualizer has the same helper.
    """
    records = section.get(records_key) if isinstance(section, dict) else None
    if not isinstance(records, list) or len(records) != 1 or not isinstance(records[0], dict):
        return None
    if set(records[0]) != {"Status", "Data View ID", "Note"}:
        return None
    return str(records[0]["Status"])


def _missing_families(
    snapshot: dict[str, Any], metrics: list[Any], dimensions: list[Any]
) -> dict[str, str]:
    """Name the inventories that this export left out or could not fetch.

    cja_auto_sdr writes `{}` for an inventory that was not requested, and a record
    list for an empty one. A file without the key says nothing about it.
    """
    counts = {"metrics": len(metrics), "dimensions": len(dimensions)}
    absent, failed = [], []
    for name, records_key in _INVENTORIES.items():
        section = snapshot.get(name)
        counts[name] = len(_section_records(section, records_key)) if section is not None else 0
        if isinstance(section, dict) and section.get(records_key) is None:
            absent.append(name)
        if (_inventory_status(section, records_key) or "").endswith("unavailable"):
            failed.append(name)
    return missing_families(snapshot, counts, absent=absent, failed=failed)


def _record_context(collection: str, index: int | None) -> str:
    """Return bounded structural context without including record values."""
    suffix = f"[{index}]" if index is not None else " record"
    return f"CJA {collection}{suffix}"


def _parse_definition_json(value: Any, *, label: str = "definition") -> dict[str, Any]:
    """cja_auto_sdr ships definitions as JSON-encoded strings; tolerate dicts too."""
    if value is None or value == "":
        return {}
    if isinstance(value, dict):
        parsed = value
    elif isinstance(value, str):
        try:
            parsed = json.loads(value, object_pairs_hook=unique_object)
        except json.JSONDecodeError:
            return {}
        except DuplicateJSONKeyError:
            raise InvalidSnapshotError(f"{label} JSON contains duplicate object keys") from None
        except (ValueError, RecursionError) as exc:
            raise InvalidSnapshotError(f"{label} JSON exceeds decoder limits") from exc
    else:
        return {}
    # Limit every value before the shape fallback and before the unbounded
    # surrogate walk of decoded text, as tags and refs do.
    validate_definition_structure(parsed, label=label)
    if isinstance(value, str):
        validate_unicode_scalars(parsed, label=label)
    return parsed if isinstance(parsed, dict) else {}


def _text(value: Any) -> str | None:
    """Return a non-empty string; other JSON values are absent, never a repr."""
    return value if isinstance(value, str) and value else None


def _optional_str(value: Any) -> str | None:
    """Coerce an optional scalar (derived-field data_type) to a string, or None.

    cja_auto_sdr's output_type/inferred_output_type fields are declared
    str|None in the internal model but the raw export can carry a truthy
    non-string scalar; a bare passthrough leaks that shape straight into
    consumers (fuzz-surfaced in the sibling sdr-visualizer:
    $.components[*].data_type). Falsy input (including 0) stays None rather
    than becoming the string "0" — matching the pre-existing
    `str(x) if x else None` pattern the metric/dimension path already used.
    Mirrored from sdr-visualizer's copy; owner needs no
    equivalent here — `_normalize_owner` returns text or None."""
    return str(value) if value else None


def _optional_timestamp(value: Any) -> str | None:
    """Keep created_at/modified_at only if they're already a non-empty string.

    A non-string timestamp (e.g. an epoch int) is treated as *missing*
    rather than coerced to a numeric string — a malformed timestamp should
    read as absent, not as a fabricated one (fuzz-surfaced in the sibling
    sdr-visualizer: $.components[*].modified_at, where the render-path
    schema check caught it; here it protects rule inputs from the same
    shape). Mirrored from sdr-visualizer's copy."""
    return value if isinstance(value, str) and value else None


def _parse_tag_list(value: Any) -> list[str]:
    """cja_auto_sdr ships `tags` as a JSON-encoded list string (e.g. `'["a"]'`).

    Previously the adapter called `list(record.get("tags") or [])` which
    iterates the string as characters when it arrives in stringified form
    — producing fake tags like `'['`, `'"'`, `'c'`. This helper handles
    both the stringified and native-list shapes. Ordinary JSON syntax
    failures fall back to `[]`; decoder resource failures are invalid input.
    """
    if value is None or value == "":
        return []
    if isinstance(value, list):
        return _tag_names(value)
    if isinstance(value, str):
        try:
            parsed = json.loads(value, object_pairs_hook=unique_object)
        except json.JSONDecodeError:
            return []
        except DuplicateJSONKeyError:
            raise InvalidSnapshotError("tag list JSON contains duplicate object keys") from None
        except (ValueError, RecursionError) as exc:
            raise InvalidSnapshotError("tag list JSON exceeds decoder limits") from exc
        validate_decoded_structure(parsed, label="tag list")
        validate_unicode_scalars(parsed, label="tag list")
        if isinstance(parsed, list):
            return _tag_names(parsed)
        return []
    return []


def _tag_names(values: list[Any]) -> list[str]:
    """Keep string tags and reduce API tag objects to their useful identity.

    Null, numbers, booleans and empty strings are not tags. Turning them into
    "None", "7" or "False" would count an untagged component as tagged.
    """
    tags = []
    for value in values:
        if isinstance(value, dict):
            value = value.get("name") or value.get("id")
        if isinstance(value, str) and value:
            tags.append(value)
    return tags


def _parse_ref_list(value: Any) -> list[str]:
    """Reference lists arrive as native lists or (like tags) as
    JSON-encoded list strings; anything else contributes nothing."""
    if value is None or value == "":
        return []
    if isinstance(value, list):
        return _reference_strings(value)
    if isinstance(value, str):
        try:
            parsed = json.loads(value, object_pairs_hook=unique_object)
        except json.JSONDecodeError:
            return []
        except DuplicateJSONKeyError:
            raise InvalidSnapshotError(
                "reference list JSON contains duplicate object keys"
            ) from None
        except (ValueError, RecursionError) as exc:
            raise InvalidSnapshotError("reference list JSON exceeds decoder limits") from exc
        validate_decoded_structure(parsed, label="reference list")
        validate_unicode_scalars(parsed, label="reference list")
        if isinstance(parsed, list):
            return _reference_strings(parsed)
    return []


def _reference_strings(items: list[Any]) -> list[str]:
    """Keep non-empty string IDs; null, objects, and numbers are not references."""
    return [item for item in items if isinstance(item, str) and item.strip()]


def _present(value: Any) -> Any:
    """Treat a non-finite float as missing; pandas writes NaN for empty cells."""
    if isinstance(value, float) and not math.isfinite(value):
        return None
    return value


def _safe_float(value: Any, default: float = 0.0) -> float:
    """Coerce upstream numeric fields defensively — exports carry 'N/A',
    stringified numbers, or NaN where a float belongs."""
    if isinstance(value, bool):
        return default
    if isinstance(value, (int, float)):
        try:
            result = float(value)
        except OverflowError:
            return default
    elif isinstance(value, str):
        try:
            result = float(value.strip())
        except ValueError:
            return default
    else:
        return default
    return result if math.isfinite(result) else default


def _safe_int(value: Any, default: int = 0) -> int:
    return int(_safe_float(value, float(default)))


def _normalize_description(value: Any) -> str | None:
    """cja_auto_sdr writes '-' for missing descriptions; treat that as None."""
    if value is None:
        return None
    if not isinstance(value, str):
        return None
    stripped = value.strip()
    if not stripped or stripped == "-":
        return None
    return stripped


_OWNER_SENTINELS_EMPTY = frozenset(
    {
        "",
        "-",
        "unknown",
        "unknown user",
        "n/a",
        "none",
        "null",
    }
)


# The order that cja_auto_sdr uses when it turns an owner object into a name.
# sdr-visualizer has the same list in adapters/owners.py.
_OWNER_FIELDS = (
    "name",
    "fullName",
    "full_name",
    "ownerFullName",
    "login",
    "email",
    "imsUserId",
    "id",
)


# Text that cja_auto_sdr reads as an empty field of an owner object.
_OWNER_EMPTY_FIELDS = frozenset({"<na>", "n/a", "nan", "none", "null"})


def _owner_field_text(value: Any) -> str:
    """Return one field of an owner object as text, or "" when it names nobody."""
    if isinstance(value, str):
        text = value.strip()
        return "" if text.lower() in _OWNER_EMPTY_FIELDS else text
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return ""
    return str(value) if _present(value) else ""


def _decoded_owner(value: Any) -> Any:
    """Return the owner object that a cell holds as JSON text, else the cell itself.

    cja_auto_sdr writes the object of a metric or dimension in that form unless it
    runs with --json-typed. Text that is not one readable object stays text,
    because an owner is no reason to reject a snapshot. sdr-visualizer does the same.
    """
    if not isinstance(value, str) or not value.lstrip().startswith("{"):
        return value
    try:
        owner = json.loads(value, object_pairs_hook=unique_object)
        validate_decoded_structure(owner, label="owner")
        validate_unicode_scalars(owner, label="owner")
    except (ValueError, RecursionError, InvalidSnapshotError):
        return value
    return owner


def _normalize_owner(value: Any) -> str | None:
    """Treat Adobe API sentinel strings as missing.

    cja_auto_sdr pulls everything available from upstream; when Adobe's API
    doesn't expose a real owner it returns the literal string "Unknown User"
    (or similar placeholders). Letting those flow through as truthy values
    silently defeats GOV-004. See docs/threshold_calibration.md for the
    corpus evidence that prompted this.

    An export can also hold the owner object of the Adobe API, e.g.,
    ``{"id": 1, "name": "A. Person"}``, as it is or as JSON text. Its first
    filled field names the owner.
    """
    value = _decoded_owner(value)
    if isinstance(value, dict):
        names = (_owner_field_text(value.get(key)) for key in _OWNER_FIELDS)
        value = next(filter(None, names), None)
    if not isinstance(value, str):
        return None
    stripped = value.strip()
    if stripped.lower() in _OWNER_SENTINELS_EMPTY:
        return None
    return stripped


def _normalize_polarity(value: Any):
    if not isinstance(value, str):
        return None
    lowered = value.strip().lower()
    if lowered in {"positive", "negative", "neutral"}:
        return lowered  # type: ignore[return-value]
    return None


def _governance_approved(record: dict[str, Any]) -> bool | None:
    """Read CJA's first-class `approved` field; None means absent."""
    value = record.get("approved")
    return value if isinstance(value, bool) else None


def _governance_shared_to_count(record: dict[str, Any]) -> int | None:
    """Read CJA's first-class `shared_to_count`; None means absent."""
    value = record.get("shared_to_count")
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float) and math.isfinite(value):
        return int(value)
    return None


def _cja_reference_classifications(
    definition: dict[str, Any], references: list[str]
) -> dict[str, ReferenceClassification]:
    """Retain conservative typing separately from canonical summary reconciliation."""
    positions = {
        "formula",
        "args",
        "col",
        "col1",
        "col2",
        "metric",
        "filter",
        "filters",
        "container",
        "pred",
        "preds",
        "val",
        "evt",
    }
    kinds: dict[str, set[str]] = {ref: set() for ref in references}
    blockers: dict[str, set[str]] = {ref: set() for ref in references}

    def identities(value: Any) -> tuple[set[str], bool]:
        if isinstance(value, str):
            candidate = _calc_segment_reference_id(value)
            return ({candidate} if candidate else set()), False
        if value is None:
            return set(), False
        if isinstance(value, dict):
            keys = [key for key in ("segment_id", "id") if key in value]
            if not keys:
                keys = [key for key in ("name", "metric", "value", "val") if key in value]
            if not keys:
                return set(), True
            value = [value[key] for key in keys]
        if isinstance(value, list):
            candidates: set[str] = set()
            malformed = False
            for child in value:
                found, invalid = identities(child)
                candidates.update(found)
                malformed |= invalid
            return candidates, malformed
        return set(), True

    def observe(value: Any, kind: str, issues: set[str] | None = None) -> None:
        if isinstance(value, str) and value.strip() in kinds:
            ref = value.strip()
            kinds[ref].add(kind)
            blockers[ref].update(issues or ())

    def block_malformed(value: Any) -> None:
        if isinstance(value, str):
            ref = value.strip()
            if ref in blockers:
                blockers[ref].add("malformed")
        elif isinstance(value, dict):
            for child in value.values():
                block_malformed(child)
        elif isinstance(value, list):
            for child in value:
                block_malformed(child)

    def walk(node: Any) -> None:
        if isinstance(node, list):
            for child in node:
                walk(child)
        elif isinstance(node, dict):
            func = node.get("func")
            if func in ("metric", "event", "attr"):
                observe(node.get("name"), "dimension" if func == "attr" else "metric")
                if isinstance(node.get("name"), (dict, list)):
                    block_malformed(node["name"])
            elif func in ("segment", "segment-ref"):
                slots = [node[key] for key in ("segment_id", "id") if key in node]
                candidates, malformed = identities(slots)
                if func == "segment-ref" and any(isinstance(slot, (dict, list)) for slot in slots):
                    malformed = True
                issues = {"ambiguous"} if len(candidates) > 1 else set()
                if malformed:
                    issues.add("malformed")
                selected = node.get("segment_id", node.get("id"))
                if func == "segment" and isinstance(selected, (dict, list)):
                    selected = _calc_segment_reference_id(selected)
                # Canonical extraction can select a fallback label even when an
                # empty explicit slot prevents our identity proof. Keep it unknown.
                if isinstance(selected, str) and selected.strip() not in candidates:
                    issues.add("unknown")
                observe(selected, "segment", issues)
                for candidate in candidates:
                    if issues and candidate in blockers:
                        blockers[candidate].update(issues)
            else:
                for key in ("id", "segment_id", "name"):
                    value = node.get(key)
                    if isinstance(value, str) and value.strip() in blockers:
                        blockers[value.strip()].add("unknown")
                    elif isinstance(value, (dict, list)):
                        block_malformed(value)
            for key in positions:
                if key in node:
                    walk(node[key])

    walk(definition)
    return {
        ref: ReferenceClassification(
            frozenset(kinds[ref]), frozenset(blockers[ref] or (() if kinds[ref] else ("unknown",)))
        )
        for ref in references
    }
