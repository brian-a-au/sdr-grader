"""An export says which component families it does not hold; the grader must read that."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from sdr_grader.adapters import aa, cja
from sdr_grader.cli.main import main
from sdr_grader.core.exceptions import InvalidSnapshotError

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
    snapshot = _aa(collected_components=["metrics", "segments", "calculated_metrics"])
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
