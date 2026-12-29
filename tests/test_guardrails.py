"""Run every guard on the code as it is now. See docs/GUARDRAILS.md."""

from __future__ import annotations

import shutil
import sys
from pathlib import Path

import pytest
import yaml

from guardrails import workflows
from guardrails.history import RULES, SHARE, entries
from guardrails.registry import guards

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import check_contracts  # noqa: E402

GUARDS = guards()


@pytest.mark.parametrize("name", sorted(GUARDS))
def test_guard(name):
    assert GUARDS[name]() == []


@pytest.mark.parametrize("rule", workflows.RULES, ids=lambda rule: rule.__name__)
def test_workflow_rule(rule):
    assert rule(ROOT) == []


# ---------------------------------------------------------------------------
# The contract lint
# ---------------------------------------------------------------------------


def test_contracts_hold():
    assert check_contracts.check() == []


# For each rule, lines that it has to report and lines that it has to leave alone.
SAMPLES = {
    "SG01": (["json.loads(text)", "_json.load(f)"], ["json.loads(t, object_pairs_hook=unique)"]),
    "SG02": (
        ["subprocess.run(command)", "subprocess.run(command, text=True, timeout=5)"],
        ["subprocess.run(command, text=True, encoding='utf-8', timeout=5)"],
    ),
    "SG03": (["f'{share:.0%}'", "f'{share:.0f}%' f'{x:.0%}'"], ["f'{share:.1f}'"]),
    "SG04": (["day.strftime('%b %d')", "f'{day:%B %Y}'"], ["f'{day:%Y-%m-%d}'"]),
    "SG05": (["folder.glob('*.json')"], ["folder.iterdir()"]),
    "SG06": (
        ["path.read_text(encoding='utf-8')", "data.decode('utf-8')", "path.open(encoding='utf-8')"],
        ["path.read_text(encoding='utf-8-sig')", "path.open('w', encoding='utf-8')"],
    ),
    "SG10": (
        ["Path(name).exists()", "path.is_dir()", "path.is_file()", "path.is_symlink()"],
        ["os.path.exists(path)", "os.path.isfile(path)"],
    ),
    "SG07": (["import sdr_grader.rules.engine"], ["import sdr_grader.core.models"]),
}
TEMPLATE_SAMPLES = {
    "SG08": (["{{ finding.title | safe }}"], ["<style>{{ css | safe }}</style>"]),
    "SG09": (
        ['<p class="missing">', '<p class="none-{{ x }}">'],
        ['<p class="known">', '<p class="sev-{{ level }}">'],
    ),
}


def test_every_contract_rule_has_samples():
    assert sorted([*SAMPLES, *TEMPLATE_SAMPLES]) == sorted(check_contracts.RULES)


@pytest.mark.parametrize("code", SAMPLES)
def test_contract_rule(code):
    path = Path("src/sdr_grader/render/sample.py")
    bad, good = SAMPLES[code]
    for line in bad:
        assert code in {p[1] for p in check_contracts.python_problems(path, line)}, line
        excused = f"{line}  # contract: allow {code} a reason"
        assert check_contracts.python_problems(path, excused) == [], line
        # An excuse without a reason is none.
        bare = f"{line}  # contract: allow {code}"
        assert check_contracts.python_problems(path, bare) != [], line
    for line in good:
        assert check_contracts.python_problems(path, line) == [], line


@pytest.mark.parametrize("code", TEMPLATE_SAMPLES)
def test_template_contract_rule(code):
    styles = ".known { color: red } .sev-high { color: red }"
    bad, good = TEMPLATE_SAMPLES[code]
    for line in bad:
        found = check_contracts.template_problems(Path("x.j2"), line, styles)
        assert [p[1] for p in found] == [code], line
    for line in good:
        assert check_contracts.template_problems(Path("x.j2"), line, styles) == [], line


def test_a_new_layer_has_to_be_named():
    path = Path("src/sdr_grader/novel/sample.py")
    problems = check_contracts.python_problems(path, "import sdr_grader.core.models")
    assert [p[1] for p in problems] == ["SG07"]


# ---------------------------------------------------------------------------
# The workflow rules
# ---------------------------------------------------------------------------


def _repository(tmp_path: Path, jobs: dict, name: str = "release") -> Path:
    folder = tmp_path / ".github" / "workflows"
    folder.mkdir(parents=True)
    (folder / "x.yml").write_text(yaml.safe_dump({"name": name, "jobs": jobs}), encoding="utf-8")
    badge = "https://github.com/o/r/actions/workflows/x.yml/badge.svg"
    (tmp_path / "README.md").write_text(f"![x]({badge})", encoding="utf-8")
    return tmp_path


def test_a_job_behind_a_skipped_job_needs_a_status_function(tmp_path):
    jobs = {
        "build": {"if": "github.run_attempt == 1"},
        "smoke": {"needs": "build", "if": "always()"},
        "publish": {"needs": ["smoke"]},
    }
    root = _repository(tmp_path, jobs)
    assert len(workflows.skipped_ancestors(root)) == 1
    jobs["publish"]["if"] = "!cancelled() && needs.smoke.result == 'success'"
    shutil.rmtree(tmp_path / ".github")
    assert workflows.skipped_ancestors(_repository(tmp_path, jobs)) == []


def test_a_badge_shows_a_name_in_lower_case(tmp_path):
    assert len(workflows.badges(_repository(tmp_path, {}, name="Release"))) == 1


def test_a_job_has_the_permissions_of_its_commands(tmp_path):
    job = {"steps": [{"run": "gh attestation verify x"}], "permissions": {"contents": "read"}}
    assert len(workflows.permissions(_repository(tmp_path, {"check": job}))) == 1
    job["permissions"]["attestations"] = "read"
    shutil.rmtree(tmp_path / ".github")
    assert workflows.permissions(_repository(tmp_path, {"check": job})) == []


def test_a_release_is_announced_after_a_check(tmp_path):
    jobs = {
        "upload": {"steps": [{"uses": "pypa/gh-action-pypi-publish@x"}]},
        "announce": {"needs": "upload", "steps": [{"run": "gh release edit v1 --draft=false"}]},
    }
    assert len(workflows.announced_last(_repository(tmp_path, jobs))) == 1
    jobs["check"] = {"needs": "upload"}
    jobs["announce"]["needs"] = "check"
    shutil.rmtree(tmp_path / ".github")
    assert workflows.announced_last(_repository(tmp_path, jobs)) == []


def test_an_interpreter_is_not_resolved(tmp_path):
    jobs = {"smoke": {"steps": [{"run": "pathlib.Path(sys.executable).resolve().parents[1]"}]}}
    assert len(workflows.interpreters(_repository(tmp_path, jobs))) == 1


# ---------------------------------------------------------------------------
# The history
# ---------------------------------------------------------------------------


def test_every_row_of_the_history_names_checks_that_exist():
    known = {*GUARDS, *RULES, *check_contracts.RULES, *(rule.__name__ for rule in workflows.RULES)}
    for entry in entries():
        assert set(entry.caught_by) <= known, entry.fix
        # A bug that nothing catches says why.
        assert entry.caught_by or entry.note, entry.fix


def test_no_bug_is_listed_twice():
    fixes = [entry.fix for entry in entries()]
    assert sorted(set(fixes)) == sorted(fixes)


def test_the_checks_catch_the_share_that_the_guide_promises():
    bugs = entries()
    caught = [entry for entry in bugs if entry.caught_by]
    assert len(caught) / len(bugs) >= SHARE
