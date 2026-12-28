"""AA adapter: aa_auto_sdr JSON output -> normalized Implementation.

See core/models.py and docs/ADAPTER_GUIDE.md. eVars and props both map to
dimensions (with platform_specific preserving allocation/expiration/prop-specific
flags); events map to metrics; classifications attach as tags on the parent
dimension.
"""

from __future__ import annotations

import json
import math
import re
from typing import Literal

from sdr_grader.adapters.coverage import missing_families
from sdr_grader.core.attribution import allocation_models
from sdr_grader.core.exceptions import InvalidSnapshotError
from sdr_grader.core.models import (
    CalculatedMetric,
    Component,
    Implementation,
    Polarity,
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

# A custom variable slot: an eVar, prop, event, list variable or hierarchy
# with its slot number, optionally followed by a derived part such as
# "variables/evar12.merchandising". Adobe also makes an entry and an exit
# dimension for each prop and list variable ("variables/entryprop4") and an
# instances metric for each eVar ("metrics/evar12instances"); they take the
# customer's name for the slot, so they are not built-ins either. Other
# numbered IDs, such as "variables/pageeventvar2", are Adobe's own.
_CUSTOM_SLOT_ID = re.compile(
    r"(?:[a-z]+/)?"
    r"(?:(?:entry|exit)?(?:prop|listvariable)\d+|evar\d+(?:instances)?|event\d+|hier\d+)"
    r"(?![a-z0-9])",
    re.IGNORECASE,
)


def adapt(snapshot: dict[str, object], *, source: str = "<unknown>") -> Implementation:
    """Convert a parsed aa_auto_sdr JSON snapshot into an Implementation."""
    if not isinstance(snapshot, dict):
        raise InvalidSnapshotError(f"expected top-level JSON object, got {type(snapshot).__name__}")
    validate_snapshot_structure(snapshot, label="AA snapshot")

    if "report_suite" in snapshot:
        rs = snapshot["report_suite"]
    elif "reportSuite" in snapshot:
        rs = snapshot["reportSuite"]
    else:
        raise InvalidSnapshotError("AA snapshot missing 'report_suite' object; not an AA snapshot?")
    if not isinstance(rs, dict):
        raise InvalidSnapshotError(
            f"AA snapshot 'report_suite' must be an object; got {type(rs).__name__}"
        )
    instance_id = exported_instance_id(snapshot)
    if not instance_id:
        raise InvalidSnapshotError("AA snapshot 'report_suite' missing 'rsid'")
    instance_name = _present(rs.get("name")) or instance_id
    snapshot_taken_at = select_snapshot_timestamp(
        snapshot.get("captured_at"),
        snapshot.get("captured"),
    )
    adapter_version = _present(snapshot.get("tool_version")) or "unknown"

    dims_raw = _ensure_list(snapshot, "dimensions")
    metrics_raw = _ensure_list(snapshot, "metrics")
    classifications_by_parent = _index_classifications(snapshot.get("classifications"))

    dimensions = [
        _component_from_record(
            record,
            "dimension",
            classifications_by_parent,
            collection="dimensions",
            index=index,
        )
        for index, record in enumerate(dims_raw)
    ]
    metrics = [
        _component_from_record(
            record,
            "metric",
            classifications_by_parent,
            collection="metrics",
            index=index,
        )
        for index, record in enumerate(metrics_raw)
    ]
    calculated_metrics = [
        _calc_from_record(record, index=index)
        for index, record in enumerate(_optional_list(snapshot, "calculated_metrics"))
    ]
    segments = [
        _segment_from_record(record, index=index)
        for index, record in enumerate(_optional_list(snapshot, "segments"))
    ]

    counts = {
        "metrics": len(metrics),
        "dimensions": len(dimensions),
        "calculated_metrics": len(calculated_metrics),
        "segments": len(segments),
    }

    aliases = _calculated_metric_aliases([*metrics, *dimensions, *segments], calculated_metrics)

    impl = Implementation(
        platform="aa",
        instance_id=instance_id,
        instance_name=instance_name,
        snapshot_taken_at=snapshot_taken_at,
        snapshot_source=source,
        adapter_version=adapter_version,
        metrics=metrics,
        dimensions=dimensions,
        segments=segments,
        calculated_metrics=calculated_metrics,
        derived_fields=[],  # CJA-only concept
        raw=snapshot,
        available_reference_ids=set(aliases),
        reference_aliases=aliases,
        missing_families=missing_families(snapshot, counts),
        missing_calc_fields=_missing_calc_fields(snapshot.get("calculated_metrics")),
    )
    validate_segment_identities(impl)
    return impl


def exported_instance_id(snapshot: dict[str, object]) -> str | None:
    """Return the report suite ID as text, or None without one."""
    rs = snapshot["report_suite"] if "report_suite" in snapshot else snapshot.get("reportSuite")
    return (_present(rs.get("rsid")) or _present(rs.get("RSID"))) if isinstance(rs, dict) else None


def _calculated_metric_aliases(
    others: list[Component | Segment], calculated_metrics: list[CalculatedMetric]
) -> dict[str, str]:
    """Map the other spelling of each calculated metric to its exported ID.

    A formula can name a nested calculated metric with or without `metrics/`, and
    aa_auto_sdr keeps the ID as the formula has it. An exported ID always wins.
    """
    exported = {item.id for item in (*others, *calculated_metrics)}
    aliases = {}
    for metric in calculated_metrics:
        bare = metric.id.removeprefix("metrics/")
        other = bare if bare != metric.id else f"metrics/{metric.id}"
        if other not in exported:
            aliases[other] = metric.id
    return aliases


def _missing_calc_fields(records: object) -> frozenset[str]:
    """aa_auto_sdr writes no complexity score of a calculated metric."""
    if not isinstance(records, list) or not records:
        return frozenset()
    if any(isinstance(record, dict) and "complexity_score" in record for record in records):
        return frozenset()
    return frozenset({"complexity_score"})


# ---------------------------------------------------------------------------
# Components (dimensions and metrics)
# ---------------------------------------------------------------------------


def _component_from_record(
    record: object,
    component_type: Literal["metric", "dimension"],
    classifications_by_parent: dict[str, list[str]],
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
    component_id = _present(record.get("id"))
    if not component_id:
        raise InvalidSnapshotError(
            f"{context}: {component_type} record is missing 'id' (required key)"
        )

    name = _present(record.get("name")) or component_id
    description = _normalize_description(record.get("description"))
    data_type = _present(record.get("type"))
    polarity = _normalize_polarity(record.get("polarity"))
    tags = _parse_tag_list(record.get("tags"))
    # Pick up classifications attached to this component as tags.
    extra_class_tags = classifications_by_parent.get(component_id, [])
    if extra_class_tags:
        tags = sorted(set([*tags, *extra_class_tags]))

    handled = {"id", "name", "description", "type", "polarity", "tags"}
    platform_specific = {k: v for k, v in record.items() if k not in handled}
    # Adobe ships every component that is not a numbered custom slot, and a
    # customer cannot rename one. Rules read this instead of parsing IDs.
    platform_specific["aa_builtin"] = _CUSTOM_SLOT_ID.match(component_id) is None

    if component_type == "dimension":
        # Preserve source separation so selected AA admin checks can reject
        # conflicts without changing legacy pack input acceptance.
        aliases = {
            "allocationType": "allocation",
            "expirationType": "expiration",
            "expirationCustomDays": "expiration_days",
            "bindingEvents": "binding_events",
            "merchandisingSyntax": "merchandising_syntax",
        }
        extra = record.get("extra")
        sources = [record, extra] if isinstance(extra, dict) else [record]
        # API nulls mean unavailable/not applicable, never a configured default.
        # Supplementary protocol nulls remain malformed in evidence validation.
        platform_specific["aa_admin_sources"] = [
            {
                target: source[key]
                for key, target in aliases.items()
                if key in source and source[key] is not None
            }
            for source in sources
        ]

    return Component(
        id=component_id,
        name=name,
        description=description,
        component_type=component_type,
        data_type=data_type,
        polarity=polarity,
        created_at=_optional_timestamp(record.get("created")),
        modified_at=_optional_timestamp(record.get("modified")),
        owner=_present(record.get("owner_id")),
        tags=tags,
        platform_specific=platform_specific,
    )


def _index_classifications(classifications: object) -> dict[str, list[str]]:
    """AA classifications attach to a parent dimension by ID; surface as tags."""
    out: dict[str, list[str]] = {}
    if not isinstance(classifications, list):
        return out
    for entry in classifications:
        if not isinstance(entry, dict):
            continue
        parent = _present(entry.get("parent"))
        if not parent:
            continue
        label = _present(entry.get("name")) or _present(entry.get("id"))
        if not label:
            continue
        out.setdefault(parent, []).append(label)
    return out


# ---------------------------------------------------------------------------
# Calculated metrics
# ---------------------------------------------------------------------------


def _stringify_formula(formula: dict[str, object]) -> str:
    func = _text(formula.get("func"))
    if not func:
        return ""
    # The API uses named operands (col1/col2/col), typed metric nodes,
    # and filters as well as args. Preserve those fields instead of
    # rendering unrelated formulas as the same empty function call.
    if set(formula) - {"func", "args"}:
        return json.dumps(formula, sort_keys=True, ensure_ascii=False)
    args = formula.get("args") or []
    if not isinstance(args, list):
        args = [args]
    return f"{func}({', '.join(_stringify_formula_arg(a) for a in args)})"


def _stringify_formula_arg(arg: object) -> str:
    if isinstance(arg, dict):
        # Nested formula: render it the same way instead of leaking a
        # Python dict repr into user-facing formula summaries.
        rendered = _stringify_formula(arg)
        return rendered or _text(arg.get("func")) or "?"
    return str(arg)


def _calc_from_record(record: object, *, index: int | None = None) -> CalculatedMetric:
    context = _record_context("calculated_metrics", index)
    if not isinstance(record, dict):
        raise InvalidSnapshotError(
            f"{context}: expected calculated metric to be an object, got {type(record).__name__}"
        )
    metric_id = _present(record.get("id"))
    if not metric_id:
        raise InvalidSnapshotError(f"{context}: calc metric missing 'id' (required key)")
    name = _present(record.get("name")) or metric_id
    description = _normalize_description(record.get("description"))
    definition = record.get("definition") or {}
    if not isinstance(definition, dict):
        definition = {}
    formula = definition.get("formula")
    # Saved segment filters can wrap the formula at the definition level.
    # Keep that context for formula comparisons and user-facing summaries.
    if isinstance(formula, dict) and set(definition) - {"func", "version", "formula"}:
        formula = definition
    if isinstance(formula, dict):
        validate_definition_structure(formula, label=f"calculated metric formula {metric_id!r}")
        formula_text = _stringify_formula(formula)
    else:
        formula_text = ""
    # Reference extraction walks the whole definition, not only its formula.
    validate_definition_structure(definition, label=f"calculated metric definition {metric_id!r}")
    references = _extract_aa_calc_refs(definition)

    extra = _object(record.get("extra"))
    approved, shared_to_count = _aa_governance_signals(extra)

    for alias in ("attribution", "attribution_model"):
        value = record.get(alias)
        if value is not None and not isinstance(value, str):
            raise InvalidSnapshotError("calculated metric attribution must be a string or null")
    allocation = record.get("allocation")
    if allocation is not None and not isinstance(allocation, str):
        raise InvalidSnapshotError("calculated metric allocation must be a string or null")
    attribution_model = record.get("attribution") or record.get("attribution_model")
    if not attribution_model and not allocation:
        # aa_auto_sdr writes neither field. It keeps the formula as Adobe returns it.
        attribution_model, allocation = allocation_models(formula)

    return CalculatedMetric(
        id=metric_id,
        name=name,
        description=description,
        formula=formula if isinstance(formula, dict) else {},
        formula_text=formula_text,
        attribution_model=attribution_model,
        allocation=allocation,
        complexity_score=_safe_float(record.get("complexity_score")),
        references=references,
        reference_classifications=_aa_reference_classifications(definition, references),
        created_at=_optional_timestamp(record.get("created") or record.get("created_at")),
        modified_at=_optional_timestamp(record.get("modified") or record.get("modified_at")),
        owner=_present(record.get("owner_id")),
        approved=approved,
        shared_to_count=shared_to_count,
        platform_specific=dict(extra),
    )


_AA_REF_PREFIXES = ("metrics/", "variables/", "segments/", "calculatedMetrics/")


_SEGMENT_ID_KEYS = ("segment_id", "id")
_SEGMENT_DEFINITION_KEYS = ("container", "pred", "definition")


def _aa_segment_node_ids(node: dict[str, object]) -> list[str]:
    """Return the IDs in a `segment` node, the one it refers to first.

    aa_auto_sdr reads `segment_id`; `id` is the fallback, as in CJA. A `name` is
    a label, not an ID. A node that holds a definition describes a segment and
    does not refer to one.
    """
    if node.get("func") != "segment" or any(key in node for key in _SEGMENT_DEFINITION_KEYS):
        return []
    slots = (node.get(key) for key in _SEGMENT_ID_KEYS)
    return [slot for slot in slots if isinstance(slot, str) and slot.strip()]


def _aa_node_refs(node: dict[str, object], *, include_args: bool = True) -> list[str]:
    """Read reference-bearing AST slots, never predicate literals or labels.

    Adobe's segment definition contract uses attr/name and event/name;
    calculated metrics use metric/name. segment-ref/id is the API-client
    representation of a saved segment filter, and segment/segment_id is the
    exporter's. Keep each ID as supplied.
    Legacy exported formulas also carry namespaced IDs directly in args.
    """
    refs: list[str] = []
    func = node.get("func")
    value = None
    if func in ("attr", "event", "metric"):
        value = node.get("name")
    elif func == "segment-ref":
        value = node.get("id")
    elif func == "segment":
        value = next(iter(_aa_segment_node_ids(node)), None)
    if isinstance(value, str) and value:
        refs.append(value)
    args = node.get("args")
    if include_args and isinstance(args, list):
        refs.extend(
            arg for arg in args if isinstance(arg, str) and arg.startswith(_AA_REF_PREFIXES)
        )
    return refs


def _extract_aa_calc_refs(formula: object) -> list[str]:
    """Walk an AA calc-metric formula and collect referenced component IDs.

    Recognized prefixes: metrics/, variables/, segments/, calculatedMetrics/.
    The cross-reference IDs let orphan checks see calc-metric→segment and
    calc-metric→calc-metric links instead of treating every component as
    unreferenced.
    """
    refs: list[str] = []
    seen: set[str] = set()

    def walk(node: object) -> None:
        if isinstance(node, dict):
            # Keep legacy args traversal order while recognizing typed
            # nodes; free strings outside these slots have no ID meaning.
            for ref in _aa_node_refs(node, include_args=False):
                if ref not in seen:
                    seen.add(ref)
                    refs.append(ref)
            args = node.get("args")
            if isinstance(args, list):
                for arg in args:
                    if isinstance(arg, str) and arg.startswith(_AA_REF_PREFIXES):
                        if arg not in seen:
                            seen.add(arg)
                            refs.append(arg)
                    else:
                        walk(arg)
            for value in node.values():
                if value is args:
                    continue
                walk(value)
        elif isinstance(node, list):
            for item in node:
                walk(item)

    walk(formula)
    return refs


# ---------------------------------------------------------------------------
# Segments
# ---------------------------------------------------------------------------


def _segment_from_record(record: object, *, index: int | None = None) -> Segment:
    context = _record_context("segments", index)
    if not isinstance(record, dict):
        raise InvalidSnapshotError(
            f"{context}: expected segment to be an object, got {type(record).__name__}"
        )
    segment_id = _present(record.get("id"))
    if not segment_id:
        raise InvalidSnapshotError(f"{context}: segment missing 'id' (required key)")
    name = _present(record.get("name")) or segment_id
    description = _normalize_description(record.get("description"))
    definition = record.get("definition") or {}
    if not isinstance(definition, dict):
        # Stored, walked, and reported shapes must agree; a non-object is empty.
        definition = {}
    validate_definition_structure(
        definition,
        label=f"segment definition {segment_id!r}",
    )
    nesting_depth, container_types, references = _analyze_segment_definition(definition)

    extra = _object(record.get("extra"))
    approved, shared_to_count = _aa_governance_signals(extra)

    return Segment(
        id=segment_id,
        name=name,
        description=description,
        definition=definition,
        nesting_depth=nesting_depth,
        container_types=container_types,
        references=references,
        created_at=_optional_timestamp(record.get("created")),
        modified_at=_optional_timestamp(record.get("modified")),
        owner=_present(record.get("owner_id")),
        approved=approved,
        shared_to_count=shared_to_count,
        platform_specific=dict(extra),
    )


def _aa_governance_signals(extra: dict[str, object]) -> tuple[bool | None, int | None]:
    """Normalize AA's `extra.publishingStatus` and `extra.shares` to the
    cross-platform `approved` + `shared_to_count` shape that the CJA
    adapter populates from first-class fields.

    AA `publishingStatus` is a dict like {'lookbackPeriod': N, 'published':
    bool, ...}; missing or non-dict means no signal (None). AA `shares` is
    a list of share targets; missing or non-list means no signal (None).
    """
    approved: bool | None = None
    publishing = extra.get("publishingStatus")
    if isinstance(publishing, dict) and isinstance(publishing.get("published"), bool):
        approved = publishing["published"]
    shared_to_count: int | None = None
    shares = extra.get("shares")
    if isinstance(shares, list):
        shared_to_count = len(shares)
    return approved, shared_to_count


def _walk_segment_definition(definition: object) -> tuple[int, list[str]]:
    """Compute nesting depth and distinct container contexts from an AA segment def."""
    depth, contexts, _references = _analyze_segment_definition(definition)
    return depth, contexts


def _analyze_segment_definition(
    definition: object,
) -> tuple[int, list[str], list[str]]:
    """Collect depth, container contexts, and references in one traversal."""
    contexts: list[str] = []
    seen_contexts: set[str] = set()
    references: list[str] = []
    seen_references: set[str] = set()

    def visit(node: object, depth: int) -> int:
        """Depth counts container nesting only — wrapper dicts/lists
        (pred, args, val, version...) pass depth through unchanged, so
        AA and CJA report the same semantic value (spec F6)."""
        max_depth = depth
        if isinstance(node, dict):
            for ref in _aa_node_refs(node):
                if ref not in seen_references:
                    seen_references.add(ref)
                    references.append(ref)
            ctx = _text(node.get("context")) if node.get("func") == "container" else None
            if ctx is not None:
                if ctx not in seen_contexts:
                    seen_contexts.add(ctx)
                    contexts.append(ctx)
                max_depth = max(max_depth, depth + 1)
            child_depth = depth + 1 if ctx is not None else depth
            for value in node.values():
                max_depth = max(max_depth, visit(value, child_depth))
        elif isinstance(node, list):
            for item in node:
                max_depth = max(max_depth, visit(item, depth))
        return max_depth

    return visit(definition, 0), contexts, references


def _extract_aa_segment_refs(definition: object) -> list[str]:
    """Collect component references embedded in an AA segment definition."""
    _depth, _contexts, references = _analyze_segment_definition(definition)
    return references


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


# The newest aa_auto_sdr version this release was validated against.
# Advance from recorded release validation with that exact generator version
# and the historical compatibility corpus; snapshot declarations alone do not
# establish this marker. Undeclared versions stay unknown and do not warn.
# The compatibility policy warns about newer declared versions, never refuses.
TESTED_THROUGH_GENERATOR_VERSION = "1.29.1"


# aa_auto_sdr writes `fetch_status` entries only for component families whose
# fetch was not healthy. Only these known families and statuses are named in a
# warning; anything else from the snapshot is summarized, never echoed.
_FETCH_FAMILY_EFFECTS = {
    "classifications": (
        "classification tags may be missing, so findings about untagged "
        "dimensions can be overstated"
    ),
    "virtual_report_suites": "the snapshot may be missing virtual_report_suites data",
}
_FETCH_STATUSES = frozenset({"degraded", "partial"})


def fetch_status_warnings(snapshot: object) -> list[str]:
    """Describe the non-healthy fetches an aa_auto_sdr snapshot reports."""
    status_by_family = snapshot.get("fetch_status") if isinstance(snapshot, dict) else None
    if not isinstance(status_by_family, dict):
        return []
    warnings: list[str] = []
    unrecognized = False
    for family, entry in status_by_family.items():
        status = entry.get("status") if isinstance(entry, dict) else None
        if not isinstance(status, str) or status == "healthy":
            continue
        if family in _FETCH_FAMILY_EFFECTS and status in _FETCH_STATUSES:
            warnings.append(
                f"aa_auto_sdr reported the {family} fetch as {status}; "
                f"{_FETCH_FAMILY_EFFECTS[family]}"
            )
        else:
            unrecognized = True
    if unrecognized:
        warnings.append(
            "aa_auto_sdr reported a component fetch that was not healthy; "
            "the snapshot may be incomplete"
        )
    return sorted(warnings)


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


def _optional_timestamp(value: object) -> str | None:
    """Keep created_at/modified_at only if they're already a non-empty string.

    aa_auto_sdr's created/modified fields are declared str|None in the
    internal model, but a raw export can carry a non-string value (e.g. an
    epoch int); a bare passthrough would leak that shape straight into
    consumers. A non-string timestamp is treated as *missing* rather than
    coerced to a numeric string — a malformed timestamp should read as
    absent, not fabricated (fuzz-surfaced in the sibling sdr-visualizer:
    $.components[*].modified_at). Same helper as cja.py's copy (adapters
    stay standalone reference examples, so it's intentionally duplicated).
    Mirrored from sdr-visualizer's copy; owner needs no
    equivalent mirror — its `owner_id` path is already cast here."""
    return value if isinstance(value, str) and value else None


def _parse_tag_list(value: object) -> list[str]:
    """aa_auto_sdr can ship `tags` as a JSON-encoded list string, same as
    cja_auto_sdr (see cja.py's copy — adapters stay standalone reference
    examples, so this helper is intentionally duplicated). Handles native
    lists and stringified lists. Ordinary JSON syntax failures fall back to
    `[]`; decoder resource failures are invalid input."""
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


def _tag_names(values: list[object]) -> list[str]:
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


def _text(value: object) -> str | None:
    """Return a non-empty string, or None for anything else."""
    return value if isinstance(value, str) and value else None


def _object(value: object) -> dict[str, object]:
    """Return an object of the export, or an empty one for anything else."""
    return value if isinstance(value, dict) else {}


def _present(value: object) -> str | None:
    """Return text or a number as text; every other value is a missing one.

    Pandas writes NaN for empty cells. A boolean, a list or an object names nothing,
    and its Python repr would only look like a name.
    """
    if isinstance(value, bool) or not isinstance(value, (str, int, float)):
        return None
    if isinstance(value, float) and not math.isfinite(value):
        return None
    return str(value) if value else None


def _safe_float(value: object, default: float = 0.0) -> float:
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


def _ensure_list(snapshot: dict[str, object], key: str) -> list[object]:
    if key not in snapshot or snapshot[key] is None:
        raise InvalidSnapshotError(
            f"AA snapshot missing '{key}' list; refusing to grade a "
            "truncated export as if it were clean"
        )
    value = snapshot[key]
    if not isinstance(value, list):
        raise InvalidSnapshotError(
            f"AA snapshot '{key}' must be a list, got {type(value).__name__}"
        )
    return value


def _optional_list(snapshot: dict[str, object], key: str) -> list[object]:
    """Optional sections (segments, calculated_metrics) may be absent or null,
    but a present non-list value is a malformed export, not an empty one."""
    value = snapshot.get(key)
    if value is None:
        return []
    if not isinstance(value, list):
        raise InvalidSnapshotError(
            f"AA snapshot '{key}' must be a list, got {type(value).__name__}"
        )
    return value


def _record_context(collection: str, index: int | None) -> str:
    """Return bounded structural context without including record values."""
    suffix = f"[{index}]" if index is not None else " record"
    return f"AA {collection}{suffix}"


def _normalize_description(value: object) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        return None
    stripped = value.strip()
    if not stripped or stripped == "-":
        return None
    return stripped


def _normalize_polarity(value: object) -> Polarity | None:
    known: dict[str, Polarity] = {
        "positive": "positive",
        "negative": "negative",
        "neutral": "neutral",
    }
    return known.get(value.strip().lower()) if isinstance(value, str) else None


def _aa_reference_classifications(
    definition: dict[str, object], references: list[str]
) -> dict[str, ReferenceClassification]:
    """Classify supported AST positions without changing legacy extraction."""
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

    def block_malformed(value: object) -> None:
        if isinstance(value, str):
            ref = value
            if ref in blockers:
                blockers[ref].add("malformed")
        elif isinstance(value, dict):
            for child in value.values():
                block_malformed(child)
        elif isinstance(value, list):
            for child in value:
                block_malformed(child)

    def walk(node: object) -> None:
        if isinstance(node, list):
            for child in node:
                walk(child)
        elif isinstance(node, dict):
            func = node.get("func")
            kind = (
                {
                    "segment-ref": "segment",
                    "metric": "metric",
                    "event": "metric",
                    "attr": "dimension",
                }.get(func)
                if isinstance(func, str)
                else None
            )
            segment_ids = _aa_segment_node_ids(node)
            if segment_ids:
                kind = "segment"
                value: object = segment_ids[0]
                slots = [node.get(key) for key in _SEGMENT_ID_KEYS]
                if any(slot is not None and not isinstance(slot, str) for slot in slots):
                    block_malformed([value, *slots])
                if len(set(segment_ids)) > 1:
                    for ref in segment_ids:
                        if ref in blockers:
                            blockers[ref].add("ambiguous")
            else:
                value = node.get("id" if func == "segment-ref" else "name")
            if isinstance(value, str) and value in kinds:
                if kind and value.strip():
                    kinds[value].add(kind)
                else:
                    blockers[value].add("unknown")
            if kind and isinstance(value, (dict, list)):
                block_malformed(value)
            if kind is None:
                for key in ("id", "segment_id", "name"):
                    unknown = node.get(key)
                    if isinstance(unknown, str) and unknown in blockers:
                        blockers[unknown].add("unknown")
                    elif isinstance(unknown, (dict, list)):
                        block_malformed(unknown)
            args = node.get("args")
            if isinstance(args, list):
                for arg in args:
                    if (
                        isinstance(arg, str)
                        and arg.startswith(_AA_REF_PREFIXES)
                        and arg in blockers
                    ):
                        blockers[arg].add("unknown")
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
