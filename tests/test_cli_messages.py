"""Small promises of the command line, the charts and the trend: say what happened."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

import pytest

from sdr_grader.cli.exit_codes import RUNTIME_ERROR, SUCCESS
from sdr_grader.cli.main import main
from sdr_grader.render.distribution import build_distribution
from sdr_grader.render.svg import category_comparison_chart, histogram_chart

FIXTURES = Path(__file__).parent / "fixtures"
CLEAN = FIXTURES / "cja_snapshot_clean.json"


# ---------------------------------------------------------------------------
# Exit codes
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "options", [["--fail-bellow", "B"], ["--platform", "CJA"], ["--output"], ["a.json", "b.json"]]
)
def test_a_wrong_option_is_a_runtime_error_and_no_low_grade(capsys, options):
    """Exit code 2 means a grade below --fail-below, so a typing error must not use it."""
    with pytest.raises(SystemExit) as exc:
        main([str(CLEAN), *options])
    assert exc.value.code == RUNTIME_ERROR
    err = capsys.readouterr().err
    assert err.startswith("usage: sdr-grader") and "error: " in err


@pytest.mark.parametrize("option", ["--help", "--version"])
def test_help_and_version_still_succeed(capsys, option):
    with pytest.raises(SystemExit) as exc:
        main([option])
    assert exc.value.code == SUCCESS
    assert capsys.readouterr().out


# ---------------------------------------------------------------------------
# Charts
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(("score", "anchor"), [(0, "start"), (50, "middle"), (100, "end")])
def test_chart_labels_stay_inside_the_chart(score, anchor):
    svg = histogram_chart(your_score=score, median=score, p25=0, p75=100)
    x = score * 4
    assert f'<text x="{x}" y="14" font-size="10" font-weight="600" text-anchor="{anchor}"' in svg
    assert f'<text x="{x}" y="22" font-size="9" text-anchor="{anchor}"' in svg


def test_a_missing_median_is_not_drawn_as_zero():
    svg = histogram_chart(your_score=50, median=None, p25=None, p75=None)
    assert "median" not in svg and "<rect" not in svg and "you · 50" in svg
    with_median = category_comparison_chart([("A", 80, 60), ("B", 80, None)])
    assert with_median.count('stroke="#8a8a82"') == 1
    assert "median" in with_median
    assert "median" not in category_comparison_chart([("A", 80, None)])


def _report(*names: str) -> Any:
    from types import SimpleNamespace

    categories = [SimpleNamespace(name=name, pct=80) for name in names]
    return SimpleNamespace(overall_pct=80, categories=categories)


def test_the_distribution_says_median_only_when_there_is_one():
    data = {"n_instances": 142, "categories": {"schema_hygiene": {"median": 60}}}
    _overall, known = build_distribution(_report("schema hygiene", "name clarity"), data).charts
    assert known.label == "Category scores vs median (n = 142 instances)"
    _overall, unknown = build_distribution(_report("name clarity"), data).charts
    assert unknown.label == "Category scores"
    assert "median" not in unknown.svg


def test_a_median_of_zero_is_a_median():
    data = {"overall": {"median": 0}, "categories": {"schema_hygiene": {"median": 0}}}
    overall, categories = build_distribution(_report("schema hygiene"), data).charts
    assert "median 0" in overall.svg and "median" in categories.svg


# ---------------------------------------------------------------------------
# Report footer
# ---------------------------------------------------------------------------


def test_the_footer_has_no_space_before_the_full_stop(tmp_path):
    out = tmp_path / "r.html"
    assert main([str(CLEAN), "--output", str(out), "--quiet"]) == SUCCESS
    assert "0 components skipped." in " ".join(out.read_text(encoding="utf-8").split())


# ---------------------------------------------------------------------------
# Trend and folders
# ---------------------------------------------------------------------------


def _folder(tmp_path: Path, **files: str) -> Path:
    folder = tmp_path / "series"
    folder.mkdir()
    clean = CLEAN.read_text(encoding="utf-8")
    for name in ("s_2026-04-01", "s_2026-04-02"):
        (folder / f"{name}.json").write_text(clean, encoding="utf-8")
    for name, text in files.items():
        (folder / f"{name}.json").write_text(text or clean, encoding="utf-8")
    return folder


def _trend(tmp_path: Path, folder: Path, *options: str) -> int:
    out = str(tmp_path / "trend.html")
    return main([str(folder), "--trend", "--output", out, "--quiet", *options])


def test_a_trend_names_the_files_that_it_skips(tmp_path, capsys):
    folder = _folder(tmp_path, s_20260601="", latest="")
    assert _trend(tmp_path, folder) == SUCCESS
    assert capsys.readouterr().err == (
        "warning [trend-skipped-files]: 2 files have no date such as 2026-04-25 in the name "
        "and are not in the trend: latest.json, s_20260601.json\n"
    )


def test_a_trend_names_only_some_of_many_skipped_files(tmp_path, capsys):
    folder = _folder(tmp_path, **{f"x{index}": "" for index in range(9)})
    assert _trend(tmp_path, folder) == SUCCESS
    err = capsys.readouterr().err
    assert "9 files have no date" in err
    assert err.endswith("x0.json, x1.json, x2.json, x3.json, x4.json and 4 more\n")


@pytest.mark.skipif(os.name == "nt", reason="Windows does not allow these names")
def test_a_skipped_name_cannot_control_the_terminal(tmp_path, capsys):
    folder = _folder(tmp_path)
    (folder / "x\n\x1b[31mred.json").write_text("{}", encoding="utf-8")
    assert _trend(tmp_path, folder) == SUCCESS
    err = capsys.readouterr().err
    assert err.count("\n") == 1 and "\x1b" not in err
    assert err.endswith("x\\n\\x1b[31mred.json\n")


def test_a_trend_of_dated_files_says_nothing(tmp_path, capsys):
    assert _trend(tmp_path, _folder(tmp_path)) == SUCCESS
    assert capsys.readouterr().err == ""


@pytest.mark.parametrize(
    "text",
    [
        '{"a": 1}',
        '{"a": 1, "a": 1}',
        '{"metadata": {"Data View ID": "d"}, "metrics": "x", "dimensions": []}',
        # A rule finds this one, after the file was read.
        '{"metadata": {"Data View ID": "dv_clean_prod_web"}, "dimensions": [], "metrics": '
        '[{"id": "m", "attributionSetting": {"enabled": "maybe"}}]}',
        '{"a": ' + "1" * 5000 + "}",
        "{",
    ],
)
@pytest.mark.parametrize("trend", [True, False])
def test_an_error_in_a_folder_names_the_file(tmp_path, capsys, text, trend):
    folder = _folder(tmp_path, **{"s_2026-04-03": text})
    if trend:
        assert _trend(tmp_path, folder) == RUNTIME_ERROR
    else:
        assert main([str(folder), "--output", str(tmp_path / "r.html")]) == RUNTIME_ERROR
    err = capsys.readouterr().err
    assert err.startswith("error: ")
    assert err.count("s_2026-04-03.json") == 1


def test_an_error_about_an_extra_input_does_not_blame_the_snapshot(tmp_path, capsys):
    folder = tmp_path / "aa"
    folder.mkdir()
    clean = (FIXTURES / "aa_snapshot_clean.json").read_text(encoding="utf-8")
    (folder / "s_2026-04-01.json").write_text(clean, encoding="utf-8")
    extra = tmp_path / "admin.json"
    extra.write_text('{"schema_version": 1, "expectations": 3}', encoding="utf-8")
    options = ["--extra-input", f"aa_admin={extra}", "--output", str(tmp_path / "r.html")]
    assert main([str(folder), *options]) == RUNTIME_ERROR
    assert capsys.readouterr().err.startswith("error: aa_admin: ")


def test_a_mixed_trend_names_the_file_that_does_not_fit(tmp_path, capsys):
    other = CLEAN.read_text(encoding="utf-8").replace("dv_clean", "dv_other")
    assert _trend(tmp_path, _folder(tmp_path, **{"s_2026-04-03": other})) == RUNTIME_ERROR
    err = capsys.readouterr().err
    assert "multiple instance IDs" in err and "s_2026-04-03.json" in err


@pytest.mark.parametrize("option", ["--dataview", "--rsid"])
def test_a_trend_rejects_a_live_export(tmp_path, capsys, option):
    assert _trend(tmp_path, _folder(tmp_path), option, "other") == RUNTIME_ERROR
    assert capsys.readouterr().err == f"error: {option} not supported with --trend\n"
    assert not (tmp_path / "trend.html").exists()


def test_json_reports_have_the_full_list_and_the_same_keys(tmp_path):
    snapshot = json.loads(CLEAN.read_text(encoding="utf-8"))
    snapshot["metrics"] += [{"id": f"metrics/bad {i}", "name": f"Bad {i}"} for i in range(60)]
    source, out = tmp_path / "s.json", tmp_path / "r.json"
    source.write_text(json.dumps(snapshot), encoding="utf-8")
    options = ["--json", str(out), "--output", str(tmp_path / "r.html"), "--quiet"]
    assert main([str(source), *options]) == SUCCESS
    findings = {one["id"]: one for one in json.loads(out.read_text())["findings"]}
    (block,) = [one for one in findings["NAME-002"]["body"] if one["kind"] == "components"]
    assert len(block["items"]) == 60 and block["label"] is None
