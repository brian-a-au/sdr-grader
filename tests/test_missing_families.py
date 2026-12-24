"""An export says which component families it does not hold; the grader must read that."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from sdr_grader.adapters import aa, cja
from sdr_grader.cli.main import BUNDLED_PACKS_DIR, main
from sdr_grader.core.exceptions import InvalidSnapshotError
from sdr_grader.core.grader import grade
from sdr_grader.rules.needs import NEEDS, unmet_need
from sdr_grader.rules.registry import registered_names
from sdr_grader.rules.rubric import RuleDefinition, load_rubric

FIXTURES = Path(__file__).parent / "fixtures"
INVENTORIES = {"derived_fields": "fields", "calculated_metrics": "metrics", "segments": "segments"}


def _cja(**updates: Any) -> dict[str, Any]:
    sections = {section: {key: []} for section, key in INVENTORIES.items()}
    metrics = [{"id": "metrics/orders", "name": "Orders"}]
    dimensions = [{"id": "variables/page", "name": "Page"}]
    base = {"metadata": {"Data View ID": "dv1"}, "metrics": metrics, "dimensions": dimensions}
    return {**base, **sections, **updates}


def _aa(**updates: Any) -> dict[str, Any]:
    names = ("metrics", "dimensions", "segments", "calculated_metrics")
    return {"report_suite": {"rsid": "rs1"}, **{name: [] for name in names}, **updates}


def _status_row(status: str) -> list[dict[str, str]]:
    """The one row that cja_auto_sdr writes for an inventory without records."""
    return [{"Status": status, "Data View ID": "dv1", "Note": "see logs"}]


def _coverage(**states: str) -> dict[str, Any]:
    return {"families": [{"family": name, "state": state} for name, state in states.items()]}


@pytest.mark.parametrize(("section", "key"), INVENTORIES.items())
def test_an_inventory_that_could_not_be_fetched_is_not_read_as_a_record(section, key):
    impl = cja.adapt(_cja(**{section: {key: _status_row("X inventory unavailable")}}))
    assert getattr(impl, section) == []
    assert impl.missing_families == {section: "failed"}


def test_a_status_row_of_an_empty_inventory_is_no_gap():
    impl = cja.adapt(_cja(segments={"segments": _status_row("No segments found")}))
    assert (impl.segments, impl.missing_families) == ([], {})


def test_a_record_without_an_id_is_still_rejected():
    record = {**_status_row("x")[0], "name": "S"}
    with pytest.raises(InvalidSnapshotError, match="missing 'segment_id'"):
        cja.adapt(_cja(segments={"segments": [record]}))


@pytest.mark.parametrize("section", INVENTORIES)
@pytest.mark.parametrize("value", [{}, {"summary": {}}])
def test_a_cja_inventory_that_was_not_requested_is_left_out(section, value):
    assert cja.adapt(_cja(**{section: value})).missing_families == {section: "left_out"}


def test_a_file_without_the_key_of_a_section_says_nothing_about_it():
    """Both exporters write every key, so such a file was made or cut by hand."""
    for snapshot, adapter in ((_cja(), cja), (_aa(), aa)):
        for section in ("segments", "calculated_metrics"):
            del snapshot[section]
        assert adapter.adapt(snapshot).missing_families == {}
    assert cja.adapt(_cja(segments=None)).missing_families == {}


def test_a_complete_or_empty_export_has_no_gap():
    assert cja.adapt(_cja()).missing_families == {}
    assert cja.adapt(_cja(metrics=[], dimensions=[])).missing_families == {}
    assert aa.adapt(_aa()).missing_families == {}
    for name in ("cja_snapshot_clean.json", "cja_snapshot_messy.json"):
        assert cja.adapt(json.loads((FIXTURES / name).read_text())).missing_families == {}
    for name in ("aa_snapshot_clean.json", "aa_snapshot_messy.json"):
        assert aa.adapt(json.loads((FIXTURES / name).read_text())).missing_families == {}


@pytest.mark.parametrize(
    ("state", "reason"),
    [
        ("failed", "failed"),
        ("degraded", "failed"),
        ("excluded", "left_out"),
        ("not_requested", "left_out"),
        ("collected_empty", None),
        ("collected", None),
        ("unknown_scope", None),
        ("something new", None),
        (["failed"], None),
    ],
)
def test_coverage_of_the_export_names_the_gaps(state, reason):
    expected = {"dimensions": reason} if reason else {}
    coverage = _coverage(dimensions=state)
    assert cja.adapt(_cja(dimensions=[], coverage=coverage)).missing_families == expected
    assert aa.adapt(_aa(coverage=coverage)).missing_families == expected


def test_collected_components_of_the_export_name_the_gaps():
    impl = aa.adapt(_aa(collected_components=["metrics"], metrics=[{"id": "metrics/a"}]))
    assert impl.missing_families == dict.fromkeys(
        ("dimensions", "calculated_metrics", "segments"), "left_out"
    )
    assert aa.adapt(_aa(collected_components=None)).missing_families == {}


def test_components_that_are_there_win_over_what_the_export_says():
    snapshot = _cja(coverage=_coverage(metrics="excluded"), collected_components=[])
    assert "metrics" not in cja.adapt(snapshot).missing_families


@pytest.mark.parametrize(
    "junk", [None, 1, "x", [], {"families": None}, {"families": [None, 1, {}, {"family": []}]}]
)
def test_unreadable_coverage_says_nothing(junk):
    assert cja.adapt(_cja(coverage=junk, collected_components="metrics")).missing_families == {}


def _run(tmp_path: Path, snapshot: dict[str, Any], *options: str) -> int:
    path = tmp_path / "snapshot.json"
    path.write_text(json.dumps(snapshot), encoding="utf-8")
    return main([str(path), "--output", str(tmp_path / "report.html"), "--quiet", *options])


def test_the_command_line_names_what_the_export_could_not_fetch(tmp_path, capsys):
    segments = {"segments": _status_row("Segments inventory unavailable")}
    assert _run(tmp_path, _cja(segments=segments)) == 0
    assert capsys.readouterr().err == (
        "warning [export-incomplete]: the export could not fetch the segments, "
        "so no rule could check them\n"
    )


def test_the_command_line_names_what_a_cja_export_left_out(tmp_path, capsys):
    assert _run(tmp_path, _cja(segments={}, calculated_metrics={})) == 0
    assert capsys.readouterr().err == (
        "warning [export-incomplete]: the export has no calculated metrics or segments, "
        "so no rule could check them; cja_auto_sdr adds the calculated metrics and segments "
        "with --include-all-inventory\n"
    )


def test_the_hint_names_only_what_the_option_adds(tmp_path, capsys):
    """Derived fields are also rows of the dimensions and metrics, so rules do check them."""
    snapshot = _cja(dimensions=[], derived_fields={}, coverage=_coverage(dimensions="excluded"))
    assert _run(tmp_path, snapshot) == 0
    assert capsys.readouterr().err == (
        "warning [export-incomplete]: the export has no dimensions, so no rule could check them\n"
        "warning [export-incomplete]: the export has no derived field inventory, so no rule could "
        "check what the derived fields refer to; cja_auto_sdr adds the derived fields with "
        "--include-all-inventory\n"
    )


def test_the_command_line_names_what_an_aa_export_left_out(tmp_path, capsys):
    collected = ["metrics", "segments", "calculated_metrics"]
    snapshot = _aa(collected_components=collected, metrics=[{"id": "metrics/a"}])
    assert _run(tmp_path, snapshot) == 0
    assert capsys.readouterr().err == (
        "warning [export-incomplete]: the export has no dimensions, so no rule could check them\n"
    )


def test_a_complete_export_gives_no_warning(tmp_path, capsys):
    assert _run(tmp_path, _cja()) == 0
    assert capsys.readouterr().err == ""


def test_an_error_comes_without_a_warning_about_the_grade(tmp_path, capsys):
    snapshot = _cja(segments={}, metadata={"Data View ID": "dv1", "sdr_doc_present": "maybe"})
    assert _run(tmp_path, snapshot) == 1
    assert capsys.readouterr().err.startswith("error: ")


def test_a_trend_names_each_gap_once(tmp_path, capsys):
    for day in (1, 2):
        (tmp_path / f"s_2026-04-0{day}.json").write_text(json.dumps(_cja(segments={})))
    options = ["--trend", "--output", str(tmp_path / "trend.html"), "--quiet"]
    assert main([str(tmp_path), *options]) == 0
    assert capsys.readouterr().err.count("warning [export-incomplete]") == 1


# ---------------------------------------------------------------------------
# Rules whose components are not in the export
# ---------------------------------------------------------------------------


def _report(snapshot: dict[str, Any], pack: str = "strict"):
    impl = (aa if "report_suite" in snapshot else cja).adapt(snapshot)
    return grade(impl, load_rubric(BUNDLED_PACKS_DIR / pack))


def _not_assessed(report) -> dict[str, list[str]]:
    skipped = report.methodology.skipped
    return {one.reason: one.ids for one in skipped if one.reason.startswith("Not assessed")}


def _segments() -> dict[str, Any]:
    record = {"segment_id": "s1", "dimension_references": ["page"], "metric_references": ["orders"]}
    record["definition_json"] = {
        "func": "and",
        "preds": [{"func": "attr", "name": "variables/page"}, {"func": "event", "name": "metrics/orders"}],
    }
    return {"segments": [record]}


def test_every_check_says_which_components_it_needs():
    bundled = {name for name in registered_names() if not name.startswith("_")}
    assert set(NEEDS) == bundled


def test_rules_about_a_missing_inventory_are_not_assessed():
    segments = {"segments": _status_row("Segments inventory unavailable")}
    assert _not_assessed(_report(_cja(segments=segments))) == {
        "Not assessed: the export could not fetch the segments.": [
            "SEG-002", "SEG-004", "SEG-005", "SEG-006", "SEG-007",
        ]
    }  # fmt: skip


def test_each_missing_kind_takes_out_its_own_rules():
    reasons = _not_assessed(_report(_cja(derived_fields={}, calculated_metrics={})))
    assert reasons == {
        "Not assessed: the export has no derived field inventory.": ["SCH-008", "SCH-009"],
        "Not assessed: the export has no calculated metrics.": [
            "ATTR-003", "CALC-001", "CALC-002", "CALC-003", "CALC-014", "CALC-015",
        ],
    }  # fmt: skip


def test_an_export_without_dimensions_gives_no_false_broken_reference():
    complete = _cja(segments=_segments())
    partial = {**complete, "dimensions": [], "coverage": _coverage(dimensions="failed")}
    deleted = {**complete, "dimensions": []}

    assert "SCH-002" not in {one.id for one in _report(complete).findings}
    assert "SCH-002" not in {one.id for one in _report(partial).findings}
    assert "SCH-002" in _not_assessed(_report(partial))[
        "Not assessed: the export could not fetch the dimensions."
    ]
    # A list that is really empty is still evidence.
    assert "SCH-002" in {one.id for one in _report(deleted).findings}


def test_a_rule_with_some_of_its_components_is_still_assessed():
    snapshot = _cja(dimensions=[], coverage=_coverage(dimensions="excluded"))
    report = _report(snapshot)
    skipped = {rule for ids in _not_assessed(report).values() for rule in ids}
    assert {"NAME-001", "NAME-003", "SCH-002"} <= skipped
    assert not {"SCH-001", "SCH-003", "NAME-002", "NAME-004", "GOV-005"} & skipped
    assert "GOV-005" in {one.id for one in report.findings}


def test_aa_rules_do_not_wait_for_derived_fields_which_aa_does_not_have():
    snapshot = _aa(coverage=_coverage(metrics="excluded", dimensions="excluded"))
    reasons = _not_assessed(_report(snapshot))
    assert "GOV-005" in reasons["Not assessed: the export has no metrics or dimensions."]


def test_a_missing_segment_inventory_makes_no_segment_reference_broken():
    """A custom pack can score these references; without the inventory nobody can check them."""
    metric = {
        "metric_id": "c1",
        "segment_references": ["s9"],
        "definition_json": {"func": "segment", "segment_id": "s9"},
    }
    rubric = load_rubric(BUNDLED_PACKS_DIR / "strict")
    for rule in rubric.rules:
        rule.params.pop("exclude_unresolved_calculated_metric_segments", None)
    calculated = {"metrics": [metric]}
    for segments, fires in (({"segments": []}, True), ({}, False)):
        impl = cja.adapt(_cja(calculated_metrics=calculated, segments=segments))
        ids = {one.id for one in grade(impl, rubric).findings}
        assert ("CALC-002" in ids) is fires


def test_needs_follow_the_targets_of_the_rule():
    impl = cja.adapt(_cja(segments={}))
    rules = {rule.id: rule for rule in load_rubric(BUNDLED_PACKS_DIR / "strict").rules}
    assert unmet_need(rules["NAME-002"], impl) == ()
    rules["NAME-002"].params["targets"] = ["segments"]
    assert unmet_need(rules["NAME-002"], impl) == ("segments",)


def test_a_rule_is_listed_once_when_its_data_is_missing():
    """The reference policy must not give a second reason for the same rule."""
    metric = {"metric_id": "c1", "definition_json": {"func": "segment", "segment_id": "s9"}}
    snapshot = _cja(calculated_metrics={"metrics": [metric]}, segments={}, dimensions=[])
    snapshot["coverage"] = _coverage(dimensions="excluded")
    skipped = [rule for one in _report(snapshot).methodology.skipped for rule in one.ids]
    assert "CALC-002" in skipped
    assert len(skipped) == len(set(skipped))


@pytest.mark.parametrize(
    ("check", "missing", "unmet"),
    [
        # An item counts as unused only when everything that could use it is there.
        ("orphan_segments", {"calculated_metrics"}, True),
        ("orphan_calc_metrics", {"segments"}, True),
        ("deprecated_components", {"segments", "calculated_metrics"}, True),
        ("deprecated_components", {"segments"}, False),
        ("broken_references", {"segments"}, False),
        ("broken_references", {"metrics"}, True),
        ("cross_kind_name_collisions", {"dimensions"}, False),
        ("cross_kind_name_collisions", {"dimensions", "derived_fields"}, True),
        ("cross_kind_name_collisions", {"metrics"}, False),
        ("cross_kind_name_collisions", {"metrics", "calculated_metrics"}, True),
        ("missing_tags", {"metrics"}, False),
        ("snapshot_history_absent", {"metrics", "dimensions"}, False),
    ],
)
def test_needs_of_a_check(check, missing, unmet):
    impl = cja.adapt(_cja())
    impl.missing_families = dict.fromkeys(missing, "failed")
    rule = RuleDefinition("X-1", "x", "low", ["cja"], check, "schema_hygiene")
    assert bool(unmet_need(rule, impl)) is unmet


def test_a_complete_export_assesses_every_rule():
    assert _not_assessed(_report(_cja())) == {}


# ---------------------------------------------------------------------------
# Nothing graded
# ---------------------------------------------------------------------------

_NOTHING = "warning [nothing-graded]: "


@pytest.mark.parametrize("pack", ["strict", "pragmatic", "ai-readiness"])
def test_a_snapshot_without_components_cannot_pass_a_gate(tmp_path, capsys, pack):
    snapshot = _cja(metrics=[], dimensions=[])
    assert _run(tmp_path, snapshot, "--pack", pack) == 0
    expected = (
        "the snapshot holds no components, so the grade says nothing about this implementation"
    )
    assert capsys.readouterr().err == f"{_NOTHING}{expected}\n"
    assert _run(tmp_path, snapshot, "--pack", pack, "--fail-below", "F") == 2
    assert capsys.readouterr().err == f"{_NOTHING}{expected}; --fail-below fails\n"
    assert (tmp_path / "report.html").exists()


def test_a_run_that_assesses_no_rule_cannot_pass_a_gate(tmp_path, capsys):
    options = ("--pack", "ossie-portability", "--fail-below", "B")
    assert _run(tmp_path, _cja(), *options) == 2
    assert capsys.readouterr().err == (
        f"{_NOTHING}no scoring rule was assessed, so the grade says nothing about this "
        "implementation; --fail-below fails\n"
    )


def test_the_json_report_keeps_its_keys(tmp_path):
    out = tmp_path / "report.json"
    assert _run(tmp_path, _cja(), "--json", str(out)) == 0
    assert not {"nothing_graded", "rule_gaps"} & json.loads(out.read_text(encoding="utf-8")).keys()


def _trend(tmp_path: Path, snapshots: list[dict[str, Any]], *options: str) -> tuple[int, str]:
    folder = tmp_path / "series"
    folder.mkdir(parents=True)
    for day, snapshot in enumerate(snapshots, start=1):
        (folder / f"s_2026-04-0{day}.json").write_text(json.dumps(snapshot), encoding="utf-8")
    out = tmp_path / "trend.html"
    code = main([str(folder), "--trend", "--output", str(out), "--quiet", *options])
    return code, out.read_text(encoding="utf-8")


def test_a_trend_says_which_rules_were_not_assessed_and_when(tmp_path):
    code, html = _trend(tmp_path, [_cja(), _cja(segments={}), _cja()])
    assert code == 0
    section = html[html.index("Rules not assessed") : html.index("Findings churn")]
    assert "2026-04-02" in section and "2026-04-01" not in section
    assert "SEG-002, SEG-004, SEG-005, SEG-006, SEG-007" in section
    assert "the export has no segments" in section


def test_a_trend_without_gaps_has_no_such_section(tmp_path):
    assert "Rules not assessed" not in _trend(tmp_path, [_cja(), _cja()])[1]


def test_a_trend_calls_no_finding_resolved_when_its_rule_was_not_assessed(tmp_path):
    same = {"func": "container", "context": "hits", "pred": {"func": "exists"}}
    twins = [{"segment_id": name, "definition_json": same} for name in ("s1", "s2")]
    code, html = _trend(tmp_path, [_cja(segments={"segments": twins}), _cja(segments={})])
    assert code == 0
    churn = html[html.index("Findings churn") :]
    assert "SEG-006" not in churn[churn.index("Resolved") :]


def test_a_trend_calls_no_finding_new_when_its_rule_was_not_assessed_before(tmp_path):
    same = {"func": "container", "context": "hits", "pred": {"func": "exists"}}
    twins = [{"segment_id": name, "definition_json": same} for name in ("s1", "s2")]
    html = _trend(tmp_path, [_cja(segments={}), _cja(segments={"segments": twins})])[1]
    churn = html[html.index("Findings churn") :]
    assert "SEG-006" not in churn


def test_a_trend_calls_no_finding_resolved_when_a_part_of_its_data_is_gone(tmp_path):
    """NAME-002 reads every kind, so it is still assessed without the segments."""
    odd = {"segments": [{"segment_id": "s 1"}]}
    gone, still_there = _cja(segments={}), _cja(segments={"segments": []})
    for latest, resolved in ((gone, False), (still_there, True)):
        html = _trend(tmp_path / str(resolved), [_cja(segments=odd), latest])[1]
        assert ("NAME-002" in html[html.index("Findings churn") :]) is resolved


def test_a_trend_still_shows_a_change_when_both_snapshots_lack_the_same_kind(tmp_path):
    odd = [{"id": "metrics/a b", "name": "A"}]
    html = _trend(tmp_path, [_cja(segments={}, metrics=odd), _cja(segments={})])[1]
    assert "NAME-002" in html[html.index("Findings churn") :]


def test_a_trend_joins_rules_with_one_reason(tmp_path):
    html = _trend(tmp_path, [_aa(metrics=[{"id": "metrics/a"}]) for _ in range(2)])[1]
    section = html[html.index("Rules not assessed") : html.index("Findings churn")]
    assert section.count("<li>") == 1
    assert "AA-001, AA-002, AA-003, AA-004" in section and "every snapshot" in section


def test_a_trend_whose_latest_snapshot_assesses_nothing_cannot_pass_a_gate(tmp_path, capsys):
    options = ("--pack", "ossie-portability", "--fail-below", "B")
    code, _html = _trend(tmp_path, [_cja(), _cja()], *options)
    assert code == 2
    assert _NOTHING in capsys.readouterr().err
