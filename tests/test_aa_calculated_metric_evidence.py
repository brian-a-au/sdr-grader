"""What aa_auto_sdr writes about a calculated metric, and what it does not."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from sdr_grader.adapters import aa, cja
from sdr_grader.cli.main import BUNDLED_PACKS_DIR, main
from sdr_grader.core.grader import grade
from sdr_grader.core.reference_policy import assess_references
from sdr_grader.rules.checks._helpers import collect_referenced_ids
from sdr_grader.rules.rubric import RuleDefinition, load_rubric


def _metric(metric_id: str, *names: str, **fields: Any) -> dict[str, Any]:
    nodes = [{"func": "metric", "name": name} for name in names]
    definition = {"func": "calc-metric", "formula": {"func": "add", "args": nodes}}
    return {"id": metric_id, "name": metric_id, "definition": definition, **fields}


def _snapshot(*calculated: dict[str, Any], **updates: Any) -> dict[str, Any]:
    return {
        "report_suite": {"rsid": "rs1"},
        "metrics": [{"id": "metrics/orders", "name": "Orders"}],
        "dimensions": [],
        "segments": [],
        "calculated_metrics": list(calculated),
        **updates,
    }


def _unresolved(impl) -> list[str]:
    result = assess_references(impl, check_name="calc_formula_broken_refs", params={})
    return [one.target_id for one in result.unresolved_scoring]


# ---------------------------------------------------------------------------
# A nested calculated metric can be written with or without `metrics/`
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("exported", "written"),
    [
        ("cm300_rate", "metrics/cm300_rate"),
        ("metrics/cm300_rate", "cm300_rate"),
        ("cm300_rate", "cm300_rate"),
    ],
)
def test_a_nested_calculated_metric_resolves_in_both_spellings(exported, written):
    impl = aa.adapt(_snapshot(_metric(exported, "metrics/orders"), _metric("cm300_pct", written)))
    assert _unresolved(impl) == []
    assert exported in collect_referenced_ids(impl)


def test_an_exported_id_wins_over_the_other_spelling():
    impl = aa.adapt(_snapshot(_metric("orders", "metrics/orders")))
    assert impl.reference_aliases == {}


def test_the_other_spelling_is_only_for_calculated_metrics():
    impl = aa.adapt(_snapshot(_metric("cm1", "orders"), segments=[{"id": "s1"}]))
    assert _unresolved(impl) == ["orders"]
    impl = aa.adapt(_snapshot(_metric("cm1", "metrics/s1"), segments=[{"id": "s1"}]))
    assert _unresolved(impl) == ["metrics/s1"]


def test_a_missing_calculated_metric_is_still_a_broken_reference():
    impl = aa.adapt(_snapshot(_metric("cm1", "metrics/cm300_gone")))
    assert _unresolved(impl) == ["metrics/cm300_gone"]


# ---------------------------------------------------------------------------
# Rules whose evidence the export does not have
# ---------------------------------------------------------------------------


def _skipped(impl, *checks: str) -> dict[str, str]:
    rubric = load_rubric(BUNDLED_PACKS_DIR / "strict")
    rubric.rules.extend(
        RuleDefinition(f"X-{check}", check, "low", ["aa", "cja"], check, "schema_hygiene")
        for check in checks
    )
    report = grade(impl, rubric)
    return {
        rule_id: one.reason
        for one in report.methodology.skipped
        for rule_id in one.ids
        if not rule_id.startswith("AA-")
    }


COMPLEXITY = "Not assessed: the export has no complexity score of any calculated metric."


def test_the_complexity_rule_is_not_assessed_for_an_aa_export():
    impl = aa.adapt(_snapshot(_metric("cm1", "metrics/orders")))
    checks = ("attribution_missing", "attribution_default_last_touch")
    assert _skipped(impl, *checks) == {"CALC-003": COMPLEXITY}


def test_one_record_with_the_field_is_enough():
    metrics = (_metric("cm1", "metrics/orders"), _metric("cm2", complexity_score=0))
    assert _skipped(aa.adapt(_snapshot(*metrics))) == {}


def _with_model(metric_id: str, model: str) -> dict[str, Any]:
    metric = _metric(metric_id, "metrics/orders")
    (node,) = metric["definition"]["formula"]["args"]
    node["allocation-model"] = {"func": f"allocation-{model}"}
    return metric


def test_metrics_that_differ_only_in_attribution_are_found():
    metrics = (_with_model("cm1", "firstTouch"), _with_model("cm2", "lastTouch"))
    report = grade(aa.adapt(_snapshot(*metrics)), load_rubric(BUNDLED_PACKS_DIR / "strict"))
    (finding,) = [one for one in report.findings if one.id == "ATTR-003"]
    items = [item for block in finding.body for item in block.items or []]
    assert items == ["cm1=firstTouch, cm2=lastTouch"]


def test_an_export_without_calculated_metrics_has_nothing_to_judge():
    assert _skipped(aa.adapt(_snapshot())) == {}


def test_cja_exports_always_have_the_evidence():
    snapshot = {
        "metadata": {"Data View ID": "dv1"},
        "metrics": [],
        "dimensions": [],
        "calculated_metrics": {"metrics": [{"metric_id": "c1"}]},
    }
    assert _skipped(cja.adapt(snapshot)) == {}


# ---------------------------------------------------------------------------
# The Launch check
# ---------------------------------------------------------------------------


def _launch_pack(tmp_path: Path) -> Path:
    pack = tmp_path / "pack"
    pack.mkdir()
    scale = [{"min": 90, "grade": "A"}, {"min": 0, "grade": "F"}]
    severities = {"critical": 4, "high": 3, "medium": 2, "low": 1}
    meta = {"pack": "launch", "version": "1", "category_weights": {"launch": 1.0}}
    meta |= {"severity_weights": severities, "grade_scale": scale}
    rule = {"id": "LAUNCH-001", "name": "x", "severity": "high", "platforms": ["cja", "aa"]}
    rule |= {"check": "launch_required_data_elements", "params": {"required": ["page"]}}
    (pack / "_meta.yaml").write_text(json.dumps(meta), encoding="utf-8")
    rules = {"category": "launch", "rules": [rule]}
    (pack / "launch.yaml").write_text(json.dumps(rules), encoding="utf-8")
    return pack


ABSENT = "Not assessed: launch input absent."
UNUSABLE = "Not assessed: launch input has no data_elements list."


@pytest.mark.parametrize(
    ("key", "payload", "code", "reason"),
    [
        ("launch", {"data_elements": [{"name": "page"}]}, 0, None),
        ("launch", {"data_elements": []}, 2, None),
        ("launch", {"data_elements": {"page": 1}}, 2, UNUSABLE),
        ("launch", {}, 2, UNUSABLE),
        ("launch", [], 2, UNUSABLE),
        ("lanuch", {"data_elements": [{"name": "page"}]}, 2, ABSENT),
        (None, {}, 2, ABSENT),
    ],
)
def test_the_launch_check_cannot_pass_without_its_input(
    tmp_path, capsys, key, payload, code, reason
):
    snapshot, launch = tmp_path / "s.json", tmp_path / "launch.json"
    snapshot.write_text(json.dumps(_snapshot()), encoding="utf-8")
    launch.write_text(json.dumps(payload), encoding="utf-8")
    extra = ["--extra-input", f"{key}={launch}"] if key else []
    options = ["--rubric", str(_launch_pack(tmp_path)), "--output", str(tmp_path / "r.html")]
    options += ["--json", str(tmp_path / "r.json"), "--quiet", "--fail-below", "A"]
    assert main([str(snapshot), *options, *extra]) == code
    report = json.loads((tmp_path / "r.json").read_text(encoding="utf-8"))
    expected = [reason] if reason else []
    assert [one["reason"] for one in report["methodology"]["skipped"]] == expected
    assert ("[nothing-graded]" in capsys.readouterr().err) is bool(expected)
