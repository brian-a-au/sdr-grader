"""GOV-005 left the bundled packs. Custom packs and old project files keep working."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from sdr_grader.cli.exit_codes import RUBRIC_VALIDATION_FAILURE, SUCCESS
from sdr_grader.cli.main import BUNDLED_PACKS_DIR, main
from sdr_grader.rules.registry import get_check
from sdr_grader.rules.rubric import load_rubric

CLEAN = Path(__file__).parent / "fixtures" / "cja_snapshot_clean.json"
WARNING = (
    "warning [retired-rule]: GOV-005 is no longer in the bundled packs and has no effect "
    "in {name}; remove it there\n"
)


@pytest.mark.parametrize("pack", ["strict", "pragmatic"])
def test_the_bundled_packs_do_not_grade_tags(pack):
    rubric = load_rubric(BUNDLED_PACKS_DIR / pack)
    assert rubric.version == "3.1"
    assert "missing_tags" not in {rule.check for rule in rubric.rules}
    assert get_check("missing_tags")


def _run(tmp_path: Path, config: str, *options: str) -> int:
    project = tmp_path / "project.yaml"
    project.write_text(config, encoding="utf-8")
    out = ["--output", str(tmp_path / "r.html"), "--json", str(tmp_path / "r.json"), "--quiet"]
    return main([str(CLEAN), "--suppress-config", str(project), *out, *options])


@pytest.mark.parametrize(
    "config",
    [
        "suppress:\n  - rule: GOV-005\n    reason: no tags here\n",
        "severity_overrides:\n  GOV-005: high\n",
        "suppress:\n  - rule: GOV-005\nseverity_overrides:\n  GOV-005: high\n",
    ],
)
def test_a_project_file_that_names_the_retired_rule_still_works(tmp_path, capsys, config):
    assert _run(tmp_path, config) == SUCCESS
    assert capsys.readouterr().err == WARNING.format(name="project.yaml")
    report = json.loads((tmp_path / "r.json").read_text(encoding="utf-8"))
    assert "GOV-005" not in json.dumps(report)


def test_the_other_entries_of_the_file_still_count(tmp_path, capsys):
    config = "suppress:\n  - rule: GOV-005\n  - rule: GOV-001\n    reason: accepted\n"
    assert _run(tmp_path, config) == SUCCESS
    report = json.loads((tmp_path / "r.json").read_text(encoding="utf-8"))
    skipped = {rule for one in report["methodology"]["skipped"] for rule in one["ids"]}
    assert "GOV-001" in skipped


def test_an_unknown_rule_is_still_an_error(tmp_path, capsys):
    config = "suppress:\n  - rule: GOV-005\n  - rule: GOV-055\n"
    assert _run(tmp_path, config) == RUBRIC_VALIDATION_FAILURE
    assert "unknown suppressed rule ID: GOV-055" in capsys.readouterr().err


def test_a_trend_warns_once(tmp_path, capsys):
    folder = tmp_path / "series"
    folder.mkdir()
    for day in (1, 2):
        (folder / f"s_2026-04-0{day}.json").write_bytes(CLEAN.read_bytes())
    project = tmp_path / "project.yaml"
    project.write_text("suppress:\n  - rule: GOV-005\n", encoding="utf-8")
    options = ["--trend", "--suppress-config", str(project), "--quiet"]
    assert main([str(folder), *options, "--output", str(tmp_path / "t.html")]) == SUCCESS
    assert capsys.readouterr().err == WARNING.format(name="project.yaml")


def test_a_custom_pack_can_still_use_the_rule(tmp_path, capsys):
    """A pack that was copied from strict 3.0 has the rule, so the file means it."""
    pack = tmp_path / "pack"
    pack.mkdir()
    for source in (BUNDLED_PACKS_DIR / "strict").glob("*.yaml"):
        (pack / source.name).write_bytes(source.read_bytes())
    rule = {"id": "GOV-005", "name": "Tags", "severity": "low", "platforms": ["cja", "aa"]}
    rule |= {"check": "missing_tags", "params": {"threshold": 0.0}}
    extra = {"category": "governance_posture", "rules": [rule]}
    (pack / "tags.yaml").write_text(json.dumps(extra), encoding="utf-8")

    def skipped(config: str) -> bool:
        assert _run(tmp_path, config, "--rubric", str(pack)) == SUCCESS
        report = json.loads((tmp_path / "r.json").read_text(encoding="utf-8"))
        return any("GOV-005" in one["ids"] for one in report["methodology"]["skipped"])

    assert skipped("suppress:\n  - rule: GOV-005\n")
    assert not skipped("suppress: []\n")
    assert "retired-rule" not in capsys.readouterr().err
