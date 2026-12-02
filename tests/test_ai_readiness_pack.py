"""Whole-pack tests for the bundled ai-readiness pack."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
import yaml

from sdr_grader.cli.main import main
from sdr_grader.core.grader import grade
from sdr_grader.input.adapt import adapt_snapshot
from sdr_grader.render import render
from sdr_grader.render.json_output import report_to_dict
from sdr_grader.rules.registry import get_check
from sdr_grader.rules.rubric import load_rubric

PACK = Path(__file__).parents[1] / "src/sdr_grader/rules/packs/ai-readiness"
FIXTURES = Path(__file__).parent / "fixtures/ai_readiness"
NEW_RULES = ["AIR-004", "AIR-005", "AIR-006", "AIR-007", "AIR-009"]
ALL_FIXTURES = ["aa_ready", "aa_unready", "cja_ready", "cja_unready"]


def _impl(name):
    path = FIXTURES / f"{name}.json"
    return adapt_snapshot(
        json.loads(path.read_text(encoding="utf-8")), source=path.name, platform_override=None
    )


def test_pack_holds_nine_rules_for_both_platforms():
    rubric = load_rubric(PACK)
    assert (rubric.pack, rubric.version) == ("ai-readiness", "1.0")
    assert [rule.id for rule in rubric.rules] == [f"AIR-{n:03d}" for n in range(1, 10)]
    # semantic_consistency fired on every implementation, so it is not in this pack.
    assert "semantic_consistency" not in {rule.check for rule in rubric.rules}
    assert all(sorted(rule.platforms) == ["aa", "cja"] for rule in rubric.rules)
    assert sum(rubric.category_weights.values()) == pytest.approx(1.0)


def test_pack_description_says_synonyms_are_not_graded():
    meta = yaml.safe_load((PACK / "_meta.yaml").read_text(encoding="utf-8"))
    assert "synonyms" in meta["description"]


@pytest.mark.parametrize("platform", ["aa", "cja"])
def test_ready_implementation_has_no_findings(platform):
    impl = _impl(f"{platform}_ready")
    assert impl.platform == platform
    report = grade(impl, load_rubric(PACK))
    assert report.findings == []
    assert report.overall_pct == 100
    assert report.methodology.skipped == []


@pytest.mark.parametrize("platform", ["aa", "cja"])
def test_unready_implementation_fires_every_new_rule_once(platform):
    report = grade(_impl(f"{platform}_unready"), load_rubric(PACK))
    fired = [finding.id for finding in report.findings]
    assert len(fired) == len(set(fired))
    assert set(NEW_RULES) <= set(fired)
    assert report.overall_pct < 100


@pytest.mark.parametrize("name", ALL_FIXTURES)
def test_pack_output_is_identical_across_runs(name):
    rubric = load_rubric(PACK)
    first, second = grade(_impl(name), rubric), grade(_impl(name), load_rubric(PACK))
    assert render(first) == render(second)
    assert report_to_dict(first) == report_to_dict(second)


@pytest.mark.parametrize("name", ALL_FIXTURES)
def test_cli_pack_output_is_byte_identical_across_runs(tmp_path, name):
    outputs = []
    for run in ("a", "b"):
        html, data = tmp_path / f"{run}.html", tmp_path / f"{run}.json"
        main(
            [str(FIXTURES / f"{name}.json"), "--pack", "ai-readiness", "--output", str(html),
             "--json", str(data), "--quiet"]
        )  # fmt: skip
        outputs.append((html.read_bytes(), data.read_bytes()))
    assert outputs[0] == outputs[1]
    assert b"ai-readiness" in outputs[0][0]


def test_pack_params_equal_the_checks_in_code_defaults(monkeypatch):
    # A custom pack that omits a param gets the same behavior as the bundled one.
    from sdr_grader.rules.engine import RuleContext

    class Recording(dict):
        def get(self, key, default=None):
            self.defaults[key] = default
            return default

    for rule in load_rubric(PACK).rules:
        if rule.id not in NEW_RULES:
            continue
        params = Recording()
        params.defaults = {}
        ctx = RuleContext(
            rule_id=rule.id, rule_name=rule.name, severity=rule.severity,
            category=rule.category, platforms=list(rule.platforms), params=params,
        )  # fmt: skip
        get_check(rule.check)(_impl("aa_ready"), ctx)
        assert params.defaults == rule.params, rule.id


@pytest.mark.parametrize("patterns", ["e-?var", ["("], [7]])
def test_pack_with_bad_aa_label_patterns_is_rejected_at_load(tmp_path, patterns):
    import shutil

    from sdr_grader.core.exceptions import RubricValidationError

    pack = tmp_path / "pack"
    shutil.copytree(PACK, pack)
    path = pack / "name_clarity.yaml"
    document = yaml.safe_load(path.read_text(encoding="utf-8"))
    rule = next(r for r in document["rules"] if r["id"] == "AIR-007")
    rule["params"]["aa_default_label_patterns"] = patterns
    path.write_text(yaml.safe_dump(document), encoding="utf-8")
    with pytest.raises(RubricValidationError, match="AIR-007"):
        load_rubric(pack)
