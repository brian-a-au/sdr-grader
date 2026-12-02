"""Tests for the evidence-gated ossie-portability pack and its input protocol."""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from _rule_test_helpers import ctx
from sdr_grader.cli.exit_codes import GRADE_BELOW_THRESHOLD, SUCCESS
from sdr_grader.cli.main import main
from sdr_grader.core.exceptions import InvalidSnapshotError
from sdr_grader.core.grader import grade
from sdr_grader.core.ossie_portability import (
    OSSIE_CHECKS,
    OUTCOMES,
    assess_ossie_portability,
)
from sdr_grader.input.adapt import adapt_snapshot
from sdr_grader.render import render
from sdr_grader.render.json_output import report_to_dict
from sdr_grader.rules.engine import resolve_rule_inventory
from sdr_grader.rules.registry import get_check
from sdr_grader.rules.rubric import load_rubric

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


# ---------------------------------------------------------------------------
# Gating, methodology notes and the pack
# ---------------------------------------------------------------------------

PACK = Path(__file__).parents[1] / "src/sdr_grader/rules/packs/ossie-portability"
RULES = ["PORT-001", "PORT-002", "PORT-003", "PORT-004"]
OUTCOME_CASES = ["all_portable", "description_only", "mixed", "silent_drop", "dropped_and_rejected"]
EXCLUDED_CASES = {
    "excluded_unsupported_version": "version",
    "excluded_other_instance": "instance",
    "excluded_unknown_component": "unknown",
    "excluded_incomplete": "coverage",
}


def graded(platform, case=None, *, document=_NO_DOCUMENT):
    return grade(implementation(platform, case, document=document), load_rubric(PACK))


def fired(report):
    return sorted(finding.id for finding in report.findings)


def test_pack_holds_four_rules_for_both_platforms():
    rubric = load_rubric(PACK)
    assert (rubric.pack, rubric.version) == ("ossie-portability", "1.0")
    assert [rule.id for rule in rubric.rules] == RULES
    assert {rule.check for rule in rubric.rules} == OSSIE_CHECKS
    assert all(sorted(rule.platforms) == ["aa", "cja"] for rule in rubric.rules)
    assert {rule.id: rule.severity for rule in rubric.rules}["PORT-003"] == "high"


@pytest.mark.parametrize("platform", PLATFORMS)
def test_missing_evidence_excludes_every_rule_and_is_not_a_pass(platform):
    impl = implementation(platform)
    rubric = load_rubric(PACK)
    report = grade(impl, rubric)
    assert resolve_rule_inventory(impl, rubric).effective_rules == ()
    assert [s.ids for s in report.methodology.skipped] == [[rule] for rule in RULES]
    assert all(s.reason == "Not assessed: " + REASONS["absent"] for s in report.methodology.skipped)
    assert report.findings == []
    assert "No scoring rules were assessed" in render(report)


@pytest.mark.parametrize("platform", PLATFORMS)
@pytest.mark.parametrize("case", sorted(EXCLUDED_CASES))
def test_each_gating_reason_is_noted_in_html_and_json(platform, case):
    report = graded(platform, case)
    reason = "Not assessed: " + REASONS[EXCLUDED_CASES[case]]
    assert report.findings == []
    assert [s.reason for s in report.methodology.skipped] == [reason] * 4
    assert reason in render(report)
    skipped = report_to_dict(report)["methodology"]["skipped"]
    assert [entry["reason"] for entry in skipped] == [reason] * 4
    assert [entry["ids"] for entry in skipped] == [[rule] for rule in RULES]


@pytest.mark.parametrize("platform", PLATFORMS)
def test_assessed_evidence_names_the_converter_in_html_and_json(platform):
    report = graded(platform, "all_portable")
    note = (
        "Ossie portability rules read outcomes reported by synthetic-converter 0.1.0, "
        "Ossie spec 0.1. They measure the converter's output for this snapshot, not the "
        "quality of the implementation."
    )
    assert report.methodology.skipped == []
    assert report.findings == []
    assert report.overall_pct == 100
    assert note in render(report)
    assert note in [str(p) for p in report.methodology.paragraphs]
    assert note in report_to_dict(report)["methodology"]["paragraphs"]
    assert [str(p) for p in report.methodology.paragraphs].count(note) == 1


def test_converter_text_is_escaped_in_html():
    document = evidence("aa", "all_portable")
    document["converter_name"] = "<script>alert(1)</script>"
    html = render(graded("aa", document=document))
    assert "<script>alert(1)</script>" not in html
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in html


def test_other_packs_get_no_portability_note_even_with_evidence():
    strict = load_rubric(PACK.parent / "strict")
    with_evidence = grade(implementation("cja", "mixed"), strict)
    without = grade(implementation("cja"), strict)
    assert report_to_dict(with_evidence) == report_to_dict(without)
    assert "Ossie" not in render(with_evidence)


@pytest.mark.parametrize("platform", PLATFORMS)
@pytest.mark.parametrize(
    ("case", "expected"),
    [
        ("all_portable", []),
        ("description_only", ["PORT-001", "PORT-002"]),
        ("silent_drop", ["PORT-003"]),
        ("dropped_and_rejected", ["PORT-004"]),
    ],
)
def test_each_outcome_mix_fires_its_rules(platform, case, expected):
    report = graded(platform, case)
    assert fired(report) == expected
    assert report.methodology.skipped == []


@pytest.mark.parametrize("platform", PLATFORMS)
def test_mixed_evidence_lists_the_affected_components(platform):
    report = graded(platform, "mixed")
    assert fired(report) == ["PORT-001", "PORT-003", "PORT-004"]
    items = {
        finding.id: next(b.items for b in finding.body if b.kind == "components")
        for finding in report.findings
    }
    assert items["PORT-003"] == ["segment  segments/s1  DROPPED_SILENT"]
    assert items["PORT-004"] == [
        "calculated_metric  calculatedMetrics/cm2  DROPPED_DIAGNOSED",
        f"dimension  {implementation(platform).dimensions[2].id}  REJECTED",
    ]


def test_description_only_score_reflects_the_two_fired_rules():
    # Severity weights: medium 2 + low 1 fired, of 2 + 1 + 3 + 2 assessed.
    assert graded("aa", "description_only").overall_pct == round((8 - 3) / 8 * 100)


def _document_with(outcomes):
    """AA evidence whose non-calculated-metric components take `outcomes` in order."""
    document = evidence("aa", "all_portable")
    others = [c for c in document["components"] if c["kind"] != "calculated_metric"]
    for component, outcome in zip(others, outcomes, strict=True):
        component["outcome"] = outcome
    return document


def _check(name, impl, **params):
    return get_check(name)(impl, ctx("PORT-T", category="ossie_portability", **params))


def test_rules_are_silent_at_exactly_their_thresholds():
    # 8 components: 2 calculated metrics (1 portable-or-rewritten after the edit) and 6 others.
    document = _document_with(
        ["SURVIVED_VENDOR_ONLY", "PLACEHOLDER", "DROPPED_SILENT", "DROPPED_DIAGNOSED",
         "REJECTED", "PORTABLE"]
    )  # fmt: skip
    document["components"][5]["outcome"] = "RELABELED"
    assert document["components"][5]["kind"] == "calculated_metric"
    impl = implementation("aa", document=document)
    cases = [
        ("ossie_calc_metrics_portable", "min_share", 0.5, 0.51),
        ("ossie_vendor_only_or_placeholder", "threshold", 0.25, 0.24),
        ("ossie_dropped_silent", "threshold", 0.125, 0.12),
        ("ossie_dropped_or_rejected", "threshold", 0.25, 0.24),
    ]
    for name, param, silent_at, fires_at in cases:
        assert _check(name, impl, **{param: silent_at}) == [], name
        assert len(_check(name, impl, **{param: fires_at})) == 1, name


def test_one_silent_drop_among_many_components_fires_at_the_default_threshold():
    impl = implementation("cja", "silent_drop")
    assert len(impl.supplementary_data["ossie_portability"]["components"]) == 9
    assert len(_check("ossie_dropped_silent", impl)) == 1


def test_added_entries_change_no_share():
    document = _document_with(["PLACEHOLDER", "PLACEHOLDER", "PLACEHOLDER", "PORTABLE",
                               "PORTABLE", "PORTABLE"])  # fmt: skip
    impl = implementation("aa", document=document)
    assert _check("ossie_vendor_only_or_placeholder", impl, threshold=0.375) == []
    for n in range(20):
        document["components"].append(
            {"component_id": f"ossie/added_{n}", "kind": "metric", "outcome": "ADDED"}
        )
    impl = implementation("aa", document=document)
    assert _check("ossie_vendor_only_or_placeholder", impl, threshold=0.375) == []
    assert len(_check("ossie_vendor_only_or_placeholder", impl, threshold=0.37)) == 1


def test_calculated_metric_rule_is_silent_without_calculated_metrics():
    impl = implementation("aa")
    impl.calculated_metrics.clear()
    document = evidence("aa", "description_only")
    document["components"] = [c for c in document["components"] if c["kind"] != "calculated_metric"]
    impl.supplementary_data["ossie_portability"] = document
    assert _check("ossie_calc_metrics_portable", impl) == []
    assert fired(grade(impl, load_rubric(PACK))) == ["PORT-002"]


def test_checks_called_directly_without_evidence_return_no_findings():
    for name in sorted(OSSIE_CHECKS):
        assert _check(name, implementation("cja")) == []


@pytest.mark.parametrize("platform", PLATFORMS)
@pytest.mark.parametrize("case", [None, *OUTCOME_CASES, *sorted(EXCLUDED_CASES)])
def test_pack_output_is_identical_across_runs(platform, case):
    first, second = graded(platform, case), graded(platform, case)
    assert render(first) == render(second)
    assert report_to_dict(first) == report_to_dict(second)


@pytest.mark.parametrize("platform", PLATFORMS)
@pytest.mark.parametrize("case", ["mixed", "description_only", "excluded_incomplete"])
def test_cli_output_is_byte_identical_across_runs(tmp_path, platform, case):
    outputs = []
    for run in ("a", "b"):
        html, data = tmp_path / f"{run}.html", tmp_path / f"{run}.json"
        rc = main(
            [str(FIXTURES / platform / "snapshot.json"), "--pack", "ossie-portability",
             "--extra-input", f"ossie_portability={FIXTURES / platform / (case + '.json')}",
             "--output", str(html), "--json", str(data), "--quiet"]
        )  # fmt: skip
        assert rc in (SUCCESS, GRADE_BELOW_THRESHOLD)
        outputs.append((html.read_bytes(), data.read_bytes()))
    assert outputs[0] == outputs[1]
    assert b"ossie-portability" in outputs[0][0]


def test_cli_rejects_malformed_evidence_without_writing_a_report(tmp_path, capsys):
    document = evidence("aa", "all_portable")
    document["components"][0]["outcome"] = "portable"
    path = tmp_path / "evidence.json"
    path.write_text(json.dumps(document), encoding="utf-8")
    html = tmp_path / "grade.html"
    rc = main(
        [str(FIXTURES / "aa/snapshot.json"), "--pack", "ossie-portability",
         "--extra-input", f"ossie_portability={path}", "--output", str(html)]
    )  # fmt: skip
    assert rc not in (SUCCESS, GRADE_BELOW_THRESHOLD)
    assert "ossie_portability: malformed or duplicate evidence" in capsys.readouterr().err
    assert not html.exists()


# ---------------------------------------------------------------------------
# Inputs found in review
# ---------------------------------------------------------------------------


def _distribution(finding):
    return next(b.body_html for b in finding.body if b.label == "Distribution")


def test_a_small_silent_drop_share_is_not_shown_as_zero_percent():
    impl = implementation("aa")
    template = impl.dimensions[0]
    document = evidence("aa", "all_portable")
    for n in range(400):
        clone = copy.deepcopy(template)
        clone.id = f"variables/extra{n}"
        impl.dimensions.append(clone)
        document["components"].append(
            {"component_id": clone.id, "kind": "dimension", "outcome": "PORTABLE"}
        )
    document["components"][0]["outcome"] = "DROPPED_SILENT"
    impl.supplementary_data["ossie_portability"] = document
    (finding,) = _check("ossie_dropped_silent", impl)
    assert _distribution(finding) == "1 of 408 (0.2%). The rubric threshold is 0%."


def test_distribution_text_keeps_one_decimal_only_when_needed():
    impl = implementation("aa", "description_only")
    (finding,) = _check("ossie_vendor_only_or_placeholder", impl, threshold=0.125)
    assert _distribution(finding) == "8 of 8 (100%). The rubric threshold is 12.5%."
    (finding,) = _check("ossie_calc_metrics_portable", impl)
    assert _distribution(finding) == "0 of 2 (0%). The rubric minimum share is 50%."


def test_cja_derived_field_echoed_as_a_dimension_is_reported_once_as_a_derived_field():
    # cja_auto_sdr can repeat a derived field under dimensions; the grader's
    # model holds it once, as a derived field, and the evidence must match.
    snapshot = json.loads((FIXTURES / "cja/snapshot.json").read_text(encoding="utf-8"))
    snapshot["dimensions"].append(
        {"id": "derived/df_channel", "name": "Channel Group", "type": "string", "tags": []}
    )
    impl = adapt_snapshot(snapshot, source="snapshot.json", platform_override=None)
    impl.supplementary_data["ossie_portability"] = evidence("cja", "all_portable")
    assert not assess(impl).not_assessed
    echoed = evidence("cja", "all_portable")
    echoed["components"].append(
        {"component_id": "derived/df_channel", "kind": "dimension", "outcome": "PORTABLE"}
    )
    impl.supplementary_data["ossie_portability"] = echoed
    assert assess(impl).reason == REASONS["unknown"]


def test_reason_text_never_reaches_the_report():
    document = evidence("aa", "silent_drop")
    for component in document["components"]:
        component["reason"] = "<script>REASON-MARKER</script>"
    report = graded("aa", document=document)
    assert fired(report) == ["PORT-003"]
    assert "REASON-MARKER" not in render(report)
    assert "REASON-MARKER" not in json.dumps(report_to_dict(report))


@pytest.mark.parametrize("pack", ["strict", "pragmatic", "aa-admin"])
def test_malformed_evidence_does_not_touch_packs_without_portability_rules(tmp_path, pack):
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps({"protocol_version": 1, "components": "x"}), encoding="utf-8")
    outputs = []
    for extra in ([], ["--extra-input", f"ossie_portability={bad}"]):
        html = tmp_path / f"{len(outputs)}.html"
        data = tmp_path / f"{len(outputs)}.json"
        rc = main(
            [str(FIXTURES / "aa/snapshot.json"), "--pack", pack, "--output", str(html),
             "--json", str(data), "--quiet", *extra]
        )  # fmt: skip
        assert rc in (SUCCESS, GRADE_BELOW_THRESHOLD)
        outputs.append((html.read_bytes(), data.read_bytes()))
    assert outputs[0] == outputs[1]


def test_a_share_too_small_for_one_decimal_is_not_shown_as_zero():
    from sdr_grader.rules.checks._helpers import percent_text as _percent

    assert _percent(1 / 5000) == "less than 0.1%"
    assert _percent(0) == "0%"
    assert _percent(1) == "100%"


# ---------------------------------------------------------------------------
# Minor findings from review
# ---------------------------------------------------------------------------

EMPTY_REASON = (
    "ossie_portability evidence has nothing to measure; this snapshot holds no components."
)


def _empty_implementation(document):
    impl = implementation("aa")
    for collection in ("dimensions", "metrics", "calculated_metrics", "segments"):
        getattr(impl, collection).clear()
    impl.supplementary_data["ossie_portability"] = document
    return impl


def test_an_empty_snapshot_is_not_assessed_and_not_a_pass():
    document = evidence("aa", "all_portable")
    document["components"] = [
        {"component_id": "ossie/time", "kind": "dimension", "outcome": "ADDED"}
    ]
    impl = _empty_implementation(document)
    assert assess(impl).reason == EMPTY_REASON
    report = grade(impl, load_rubric(PACK))
    assert [s.reason for s in report.methodology.skipped] == ["Not assessed: " + EMPTY_REASON] * 4
    assert "No scoring rules were assessed" in render(report)


@pytest.mark.parametrize("field", ["converter_name", "converter_version", "ossie_spec_version"])
@pytest.mark.parametrize("value", ["conv\u0000", "conv‮evil", "line1\nline2", "x" * 201])
def test_converter_text_must_be_printable_and_short(field, value):
    document = evidence("aa", "all_portable")
    document[field] = value
    with pytest.raises(InvalidSnapshotError, match="malformed or duplicate evidence"):
        assess(implementation("aa", document=document))


def test_converter_text_of_two_hundred_characters_is_accepted():
    document = evidence("aa", "all_portable")
    document["converter_name"] = "x" * 200
    assert not assess(implementation("aa", document=document)).not_assessed


def test_an_added_record_for_a_component_the_snapshot_holds_is_malformed():
    document = evidence("aa", "all_portable")
    document["components"][0]["outcome"] = "ADDED"
    with pytest.raises(InvalidSnapshotError, match="malformed or duplicate evidence"):
        assess(implementation("aa", document=document))


def test_an_instance_mismatch_is_reported_before_unknown_components():
    document = evidence("aa", "excluded_unknown_component")
    document["instance_id"] = "another_instance"
    assert assess(implementation("aa", document=document)).reason == REASONS["instance"]


@pytest.mark.parametrize(("key", "value"), [("rung", "M9"), ("reason", 7)])
def test_optional_fields_are_validated_on_every_record(key, value):
    document = evidence("aa", "all_portable")
    document["components"][-1][key] = value
    with pytest.raises(InvalidSnapshotError):
        assess(implementation("aa", document=document))
