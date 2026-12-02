"""Tests for the evidence-gated ossie-portability pack and its input protocol."""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from sdr_grader.core.exceptions import InvalidSnapshotError
from sdr_grader.core.ossie_portability import (
    OSSIE_CHECKS,
    OUTCOMES,
    assess_ossie_portability,
)
from sdr_grader.input.adapt import adapt_snapshot

FIXTURES = Path(__file__).parent / "fixtures/ossie_portability"
PLATFORMS = ["aa", "cja"]
CHECK = "ossie_dropped_silent"
REASONS = {
    "absent": "ossie_portability input absent; portability remains unmeasured.",
    "version": "ossie_portability protocol version is unsupported; this grader reads version 1.",
    "instance": "ossie_portability evidence is for another platform, report suite or data view.",
    "unknown": "ossie_portability evidence names components this snapshot does not hold.",
    "coverage": "ossie_portability evidence does not cover every component in this snapshot.",
}


def evidence(platform, case):
    return json.loads((FIXTURES / platform / f"{case}.json").read_text(encoding="utf-8"))


_NO_DOCUMENT = object()


def implementation(platform, case=None, *, document=_NO_DOCUMENT):
    snapshot = json.loads((FIXTURES / platform / "snapshot.json").read_text(encoding="utf-8"))
    impl = adapt_snapshot(snapshot, source="snapshot.json", platform_override=None)
    if document is not _NO_DOCUMENT:
        impl.supplementary_data["ossie_portability"] = document
    elif case is not None:
        impl.supplementary_data["ossie_portability"] = evidence(platform, case)
    return impl


def assess(impl):
    return assess_ossie_portability(impl, {CHECK})[CHECK]


# ---------------------------------------------------------------------------
# Evidence assessment
# ---------------------------------------------------------------------------


def test_outcome_vocabulary_is_the_ossie_manifest_list():
    assert {
        "PORTABLE", "REWRITTEN", "SURVIVED_VENDOR_ONLY", "PLACEHOLDER", "ADDED",
        "RELABELED", "DROPPED_DIAGNOSED", "DROPPED_SILENT", "REJECTED",
    } == OUTCOMES  # fmt: skip


def test_no_requested_checks_means_no_assessment():
    assert assess_ossie_portability(implementation("aa", "all_portable"), set()) == {}


@pytest.mark.parametrize("platform", PLATFORMS)
def test_absent_evidence_leaves_every_check_unassessed(platform):
    result = assess_ossie_portability(implementation(platform), set(OSSIE_CHECKS))
    assert set(result) == OSSIE_CHECKS
    assert all(a.not_assessed and a.reason == REASONS["absent"] for a in result.values())


@pytest.mark.parametrize("platform", PLATFORMS)
@pytest.mark.parametrize(
    ("case", "reason"),
    [
        ("excluded_unsupported_version", "version"),
        ("excluded_other_instance", "instance"),
        ("excluded_unknown_component", "unknown"),
        ("excluded_incomplete", "coverage"),
    ],
)
def test_each_gating_fixture_is_excluded_with_its_reason(platform, case, reason):
    assessment = assess(implementation(platform, case))
    assert assessment.not_assessed
    assert assessment.reason == REASONS[reason]
    assert assessment.outcomes == ()


@pytest.mark.parametrize("version", [2, 0, 1.0, "1", True, None])
def test_only_the_integer_one_is_a_supported_version(version):
    document = evidence("aa", "all_portable")
    document["protocol_version"] = version
    assert assess(implementation("aa", document=document)).reason == REASONS["version"]


@pytest.mark.parametrize("document", ["text", ["list"], 7, None, {}])
def test_a_root_without_a_readable_version_is_unsupported_not_malformed(document):
    assert assess(implementation("aa", document=document)).reason == REASONS["version"]


def test_evidence_for_the_other_platform_is_excluded():
    document = evidence("aa", "all_portable")
    document["platform"] = "cja"
    assert assess(implementation("aa", document=document)).reason == REASONS["instance"]


@pytest.mark.parametrize("platform", PLATFORMS)
def test_empty_components_do_not_pass_a_non_empty_snapshot(platform):
    document = evidence(platform, "all_portable")
    document["components"] = []
    assert assess(implementation(platform, document=document)).reason == REASONS["coverage"]


def test_a_known_id_under_the_wrong_kind_is_not_in_the_snapshot():
    document = evidence("aa", "all_portable")
    document["components"][0]["kind"] = "metric"
    assert assess(implementation("aa", document=document)).reason == REASONS["unknown"]


@pytest.mark.parametrize("platform", PLATFORMS)
def test_assessed_evidence_reports_sorted_outcomes_without_added_entries(platform):
    impl = implementation(platform, "mixed")
    assessment = assess(impl)
    assert not assessment.not_assessed
    assert list(assessment.outcomes) == sorted(assessment.outcomes)
    assert all(outcome != "ADDED" for _, _, outcome in assessment.outcomes)
    assert ("segment", "segments/s1", "DROPPED_SILENT") in assessment.outcomes
    assert len(assessment.outcomes) == len(evidence(platform, "mixed")["components"]) - 1
    assert assessment.converter == "synthetic-converter 0.1.0, Ossie spec 0.1"
    assert assessment == assess(implementation(platform, "mixed"))


def test_one_id_may_be_both_a_dimension_and_a_metric():
    impl = implementation("aa", "all_portable")
    impl.metrics.append(copy.deepcopy(impl.dimensions[0]))
    document = evidence("aa", "all_portable")
    document["components"].append(
        {"component_id": impl.dimensions[0].id, "kind": "metric", "outcome": "PORTABLE"}
    )
    impl.supplementary_data["ossie_portability"] = document
    assert not assess(impl).not_assessed


def _mutations():
    def root(key, value):
        return lambda d: d.__setitem__(key, value)

    def component(key, value):
        return lambda d: d["components"][0].__setitem__(key, value)

    return {
        "unknown root key": root("captured_at", "2026-01-01"),
        "missing converter name": lambda d: d.pop("converter_name"),
        "blank converter version": root("converter_version", "  "),
        "numeric spec version": root("ossie_spec_version", 1),
        "unknown platform": root("platform", "ga4"),
        "blank instance": root("instance_id", ""),
        "components not a list": root("components", {}),
        "component not an object": lambda d: d["components"].__setitem__(0, "x"),
        "unknown component key": component("note", "x"),
        "missing outcome": lambda d: d["components"][0].pop("outcome"),
        "lowercase outcome": component("outcome", "portable"),
        "manifest sub-flag as outcome": component("outcome", "TAG_PRESERVED"),
        "unknown kind": component("kind", "event"),
        "list as kind": component("kind", ["dimension"]),
        "list as outcome": component("outcome", ["PORTABLE"]),
        "list as rung": component("rung", ["M1"]),
        "list as platform": root("platform", ["aa"]),
        "rung out of range": component("rung", "M9"),
        "numeric rung": component("rung", 3),
        "numeric reason": component("reason", 7),
        "blank component id": component("component_id", " "),
        "duplicate entry": lambda d: d["components"].append(dict(d["components"][0])),
    }


@pytest.mark.parametrize("name", sorted(_mutations()))
def test_malformed_version_one_evidence_is_an_input_error(name):
    document = evidence("aa", "all_portable")
    document["converter_name"] = "SECRET-CONVERTER"
    _mutations()[name](document)
    with pytest.raises(InvalidSnapshotError) as exc:
        assess(implementation("aa", document=document))
    assert str(exc.value) == "ossie_portability: malformed or duplicate evidence"


def test_malformed_evidence_is_reported_before_an_instance_mismatch():
    document = evidence("aa", "excluded_other_instance")
    document["components"][0]["outcome"] = "portable"
    with pytest.raises(InvalidSnapshotError):
        assess(implementation("aa", document=document))


def test_optional_rung_and_reason_are_accepted():
    document = evidence("cja", "all_portable")
    for rung in range(9):
        document["components"][0]["rung"] = f"M{rung}"
        document["components"][0]["reason"] = ""
        assert not assess(implementation("cja", document=document)).not_assessed
