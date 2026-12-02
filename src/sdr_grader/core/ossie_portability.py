"""Validated, offline Ossie portability evidence and rule applicability.

A converter that turns a snapshot into an Apache Ossie model reports one
outcome per component. This module validates that report and decides, once
per run, whether the portability rules can be assessed. It imports no
converter. See docs/OSSIE_PORTABILITY_INPUT.md.
"""

from __future__ import annotations

import unicodedata
from collections.abc import Collection
from dataclasses import dataclass
from typing import Any

from sdr_grader.core.exceptions import InvalidSnapshotError
from sdr_grader.core.models import Implementation

EVIDENCE_KEY = "ossie_portability"
PROTOCOL_VERSION = 1

# Outcome vocabulary of the Apache Ossie portability manifest
# (apache/ossie compliance/portability/manifest.yaml, commit 32508d1). The
# names are the manifest's; do not rename them.
OUTCOMES = frozenset(
    {
        "PORTABLE",
        "REWRITTEN",
        "SURVIVED_VENDOR_ONLY",
        "PLACEHOLDER",
        "ADDED",
        "RELABELED",
        "DROPPED_DIAGNOSED",
        "DROPPED_SILENT",
        "REJECTED",
    }
)
RUNGS = frozenset(f"M{n}" for n in range(9))
# Evidence kind -> Implementation collection.
KINDS = {
    "dimension": "dimensions",
    "metric": "metrics",
    "calculated_metric": "calculated_metrics",
    "segment": "segments",
    "derived_field": "derived_fields",
}
OSSIE_CHECKS = frozenset(
    {
        "ossie_calc_metrics_portable",
        "ossie_vendor_only_or_placeholder",
        "ossie_dropped_silent",
        "ossie_dropped_or_rejected",
    }
)

_ROOT_KEYS = frozenset(
    {
        "protocol_version",
        "converter_name",
        "converter_version",
        "ossie_spec_version",
        "platform",
        "instance_id",
        "components",
    }
)
_COMPONENT_REQUIRED = frozenset({"component_id", "kind", "outcome"})
_COMPONENT_KEYS = _COMPONENT_REQUIRED | {"rung", "reason"}

_ABSENT = "ossie_portability input absent; portability remains unmeasured."
_UNSUPPORTED = "ossie_portability protocol version is unsupported; this grader reads version 1."
_OTHER_INSTANCE = "ossie_portability evidence is for another platform, report suite or data view."
_UNKNOWN_COMPONENT = "ossie_portability evidence names components this snapshot does not hold."
_EMPTY = "ossie_portability evidence has nothing to measure; this snapshot holds no components."
_INCOMPLETE = "ossie_portability evidence does not cover every component in this snapshot."


@dataclass(frozen=True)
class OssieAssessment:
    """One run's verdict on the evidence, shared by every portability rule."""

    reason: str = ""
    # Sorted (kind, component_id, outcome). ADDED entries are left out: they
    # name elements the snapshot does not hold.
    outcomes: tuple[tuple[str, str, str], ...] = ()
    converter: str = ""

    @property
    def not_assessed(self) -> bool:
        return bool(self.reason)


def _invalid() -> None:
    # Do not echo supplied names, identifiers, reasons or versions.
    raise InvalidSnapshotError("ossie_portability: malformed or duplicate evidence")


def _text(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


# Converter name and versions are printed in the report's methodology.
_MAX_LABEL_CHARS = 200


# Control characters, surrogates, unassigned and private-use code points, and
# line and paragraph separators. Spaces and joiners of any script are allowed.
_UNPRINTED_CATEGORIES = frozenset({"Cc", "Cs", "Cn", "Co", "Zl", "Zp"})
# Marks that change the direction of the text around them in the report.
_DIRECTION_MARKS = frozenset(
    "\u061c\u200e\u200f\u202a\u202b\u202c\u202d\u202e\u2066\u2067\u2068\u2069"
)


def _label(value: Any) -> bool:
    return (
        _text(value)
        and len(value) <= _MAX_LABEL_CHARS
        and not any(
            unicodedata.category(char) in _UNPRINTED_CATEGORIES or char in _DIRECTION_MARKS
            for char in value
        )
    )


def _token(value: Any, allowed: Collection[str]) -> bool:
    # isinstance first: an unhashable value cannot be looked up in a set.
    return isinstance(value, str) and value in allowed


def _entries(components: Any) -> dict[tuple[str, str], str]:
    """Validate `components[]` and return outcome by (kind, component_id)."""
    if not isinstance(components, list):
        _invalid()
    entries: dict[tuple[str, str], str] = {}
    for record in components:
        if (
            not isinstance(record, dict)
            or set(record) - _COMPONENT_KEYS
            or not set(record) >= _COMPONENT_REQUIRED
            or not _text(record["component_id"])
            or not _token(record["kind"], KINDS)
            or not _token(record["outcome"], OUTCOMES)
            or ("rung" in record and not _token(record["rung"], RUNGS))
            or ("reason" in record and not isinstance(record["reason"], str))
        ):
            _invalid()
        key = (record["kind"], record["component_id"])
        if key in entries:
            _invalid()
        entries[key] = record["outcome"]
    return entries


def _assess(impl: Implementation) -> OssieAssessment:
    if EVIDENCE_KEY not in impl.supplementary_data:
        return OssieAssessment(reason=_ABSENT)
    document = impl.supplementary_data[EVIDENCE_KEY]
    # The version comes first, so a later protocol is excluded and never
    # called malformed by a grader that cannot read it.
    if (
        not isinstance(document, dict)
        or type(document.get("protocol_version")) is not int
        or document["protocol_version"] != PROTOCOL_VERSION
    ):
        return OssieAssessment(reason=_UNSUPPORTED)
    if (
        set(document) != _ROOT_KEYS
        or not all(
            _label(document[key])
            for key in ("converter_name", "converter_version", "ossie_spec_version")
        )
        or not _text(document["instance_id"])
        or not _token(document["platform"], ("aa", "cja"))
    ):
        _invalid()
    entries = _entries(document["components"])
    if document["platform"] != impl.platform or document["instance_id"] != impl.instance_id:
        return OssieAssessment(reason=_OTHER_INSTANCE)
    inventory = {
        (kind, component.id)
        for kind, collection in KINDS.items()
        for component in getattr(impl, collection)
    }
    graded = {key: outcome for key, outcome in entries.items() if outcome != "ADDED"}
    if (entries.keys() - graded.keys()) & inventory:
        # ADDED means "not in the input"; it cannot describe a snapshot component.
        _invalid()
    if not graded.keys() <= inventory:
        return OssieAssessment(reason=_UNKNOWN_COMPONENT)
    if not inventory:
        return OssieAssessment(reason=_EMPTY)
    if graded.keys() != inventory:
        return OssieAssessment(reason=_INCOMPLETE)
    return OssieAssessment(
        outcomes=tuple(sorted((kind, cid, outcome) for (kind, cid), outcome in graded.items())),
        converter=(
            f"{document['converter_name'].strip()} {document['converter_version'].strip()}, "
            f"Ossie spec {document['ossie_spec_version'].strip()}"
        ),
    )


def assess_ossie_portability(
    impl: Implementation, checks: Collection[str]
) -> dict[str, OssieAssessment]:
    """Assess the evidence once per run; every requested check shares the verdict."""
    if not checks:
        return {}
    assessment = _assess(impl)
    return {check: assessment for check in sorted(checks)}
