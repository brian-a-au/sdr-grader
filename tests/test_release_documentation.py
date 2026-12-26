"""Release-facing documentation invariants."""

from __future__ import annotations

import re
import shlex
import subprocess
import tomllib
from collections import defaultdict
from dataclasses import fields, replace
from pathlib import Path
from urllib.parse import unquote, urlparse

import pytest
import yaml

from fixtures.demo_report import build_demo_report
from sdr_grader.cli.main import _build_parser
from sdr_grader.core.grader import _PLATFORM_NOUN, _PLATFORM_TOOL
from sdr_grader.core.models import Component
from sdr_grader.render.json_output import REPORT_SCHEMA_VERSION, report_to_dict
from sdr_grader.rules.checks._helpers import PLATFORM_NOUN
from sdr_grader.rules.rubric import VALID_PLATFORMS, load_rubric

REPO_ROOT = Path(__file__).resolve().parent.parent
REPOSITORY_URL = "https://github.com/brian-a-au/sdr-grader"
PAGES_URL = "https://brian-a-au.github.io/sdr-grader/"
RELEASE_TAG = "v1.12.3"


def _markdown_targets(document: str) -> list[str]:
    return [
        match.group(1).split(maxsplit=1)[0].strip("<>")
        for match in re.finditer(r"!?\[[^\]]*\]\(([^)]+)\)", document)
    ]


def _same_repository_target(url: str) -> tuple[str, str, str] | None:
    parsed = urlparse(url)
    parts = [unquote(part) for part in parsed.path.split("/") if part]
    if parsed.netloc == "github.com" and parts[:2] == ["brian-a-au", "sdr-grader"]:
        if len(parts) >= 5 and parts[2] in {"blob", "tree"}:
            return parts[2], parts[3], "/".join(parts[4:])
        return None
    if (
        parsed.netloc in {"raw.githubusercontent.com", "raw.githack.com"}
        and parts[:2] == ["brian-a-au", "sdr-grader"]
        and len(parts) >= 4
    ):
        return "blob", parts[2], "/".join(parts[3:])
    return None


def _markdown_table(document: str, heading: str) -> list[dict[str, str]]:
    section = document.split(heading, 1)[1]
    lines = section.splitlines()
    table_lines: list[str] = []
    for line in lines:
        if line.startswith("|"):
            table_lines.append(line)
        elif table_lines:
            break
    assert len(table_lines) >= 3, f"missing table after {heading}"
    headers = [cell.strip() for cell in table_lines[0].strip("|").split("|")]
    assert all(
        re.fullmatch(r":?-+:?", cell.strip()) for cell in table_lines[1].strip("|").split("|")
    )
    return [
        dict(zip(headers, (cell.strip() for cell in line.strip("|").split("|")), strict=True))
        for line in table_lines[2:]
    ]


def _json_type(value: object) -> str:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, str):
        return "string"
    if isinstance(value, int):
        return "integer"
    if isinstance(value, float):
        return "number"
    if isinstance(value, dict):
        return "object"
    if isinstance(value, list):
        return "array"
    raise AssertionError(f"unsupported serialized type: {type(value)}")


def _collect_json_paths(
    value: object,
    path: str,
    result: defaultdict[str, set[str]],
) -> None:
    if path:
        result[path].add(_json_type(value))
    if isinstance(value, dict):
        for key, child in value.items():
            child_path = f"{path}.{key}" if path else key
            _collect_json_paths(child, child_path, result)
    elif isinstance(value, list):
        for child in value:
            _collect_json_paths(child, f"{path}[]", result)


def _fenced_yaml(document: str, marker: str) -> dict[str, object]:
    section = document.split(marker, 1)[1]
    match = re.search(r"```yaml\n(.*?)\n```", section, re.DOTALL)
    assert match, f"missing YAML block after {marker}"
    parsed = yaml.safe_load(match.group(1))
    assert isinstance(parsed, dict)
    return parsed


def _fenced_commands(document: str, marker: str) -> list[list[str]]:
    section = document.split(marker, 1)[1]
    match = re.search(r"```(?:bash|console)\n(.*?)\n```", section, re.DOTALL)
    assert match, f"missing shell block after {marker}"
    commands: list[list[str]] = []
    for line in match.group(1).splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        commands.append(shlex.split(line))
    return commands


def _generator_scripts(command_text: str) -> list[str]:
    return re.findall(r"scripts/(?:build|generate)_[a-z_]+\.py", command_text)


def test_readme_keeps_live_test_badge_without_fixed_numeric_count():
    readme = (REPO_ROOT / "README.md").read_text(encoding="utf-8")

    assert "actions/workflows/test.yml/badge.svg" in readme
    assert not re.search(r"shields\.io/badge/tests-[0-9]", readme)


def test_readme_repository_targets_are_pypi_safe_and_release_pinned():
    readme = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
    targets = _markdown_targets(readme)
    relative_targets = [
        target for target in targets if not target.startswith("#") and not urlparse(target).scheme
    ]
    assert relative_targets == []
    assert "#supplementary-inputs" in targets

    tracked = set(
        subprocess.check_output(["git", "ls-files"], cwd=REPO_ROOT, text=True).splitlines()
    )
    release_pinned_roots = {"docs", "examples", "skills", "src", "tests"}
    mapped_targets = [mapped for target in targets if (mapped := _same_repository_target(target))]
    assert mapped_targets
    for target_type, ref, repo_path in mapped_targets:
        resolved = (REPO_ROOT / repo_path).resolve()
        assert resolved.is_relative_to(REPO_ROOT.resolve()), repo_path
        assert repo_path in tracked or any(path.startswith(f"{repo_path}/") for path in tracked)
        assert target_type == ("blob" if repo_path in tracked else "tree")
        expected_ref = RELEASE_TAG if repo_path.split("/", 1)[0] in release_pinned_roots else "main"
        assert ref == expected_ref, repo_path


def test_readme_first_run_is_auth_free_and_platform_complete():
    readme = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
    first_run = readme.split("## First local grade", 1)[1].split("## ", 1)[0]
    fixture_url = (
        "https://raw.githubusercontent.com/brian-a-au/sdr-grader/"
        "v1.12.3/tests/fixtures/cja_snapshot_clean.json"
    )

    assert "cja_auto_sdr" in first_run and "aa_auto_sdr" in first_run
    assert first_run.count("Installation") >= 2
    assert first_run.count("Adobe credentials") >= 2
    assert "macOS and Linux" in first_run
    assert "Windows PowerShell" in first_run
    assert first_run.count(fixture_url) == 2
    assert (
        "sdr-grader cja_snapshot_clean.json --output grade.html --json grade.json --quiet"
        in first_run
    )
    assert first_run.index(fixture_url) < first_run.index("Live snapshots have two separate")
    assert "--include-all-inventory" in readme
    assert re.search(r"without.*inventory.*empty|inventory.*incomplete", readme, re.I | re.S)


def test_readme_network_claim_and_information_architecture_are_truthful():
    readme = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
    lowered = readme.lower()

    assert re.search(r"file.*directory.*no (?:network|api)", lowered, re.S)
    assert re.search(r"--dataview.*--rsid.*child.*adobe api", lowered, re.S)
    headings = re.findall(r"^## (.+)$", readme, re.MULTILINE)
    for heading in (
        "Using sdr-grader",
        "Integrating sdr-grader",
        "Extending sdr-grader",
        "Maintaining sdr-grader",
    ):
        assert heading in headings
    assert headings.index("First local grade") < headings.index("Output")
    assert headings.index("Output") < headings.index("Maintaining sdr-grader")
    assert headings.index("Troubleshooting") < headings.index("Maintaining sdr-grader")


def test_readme_maintenance_regeneration_sequence_matches_examples_drift_ci():
    workflow = yaml.safe_load(
        (REPO_ROOT / ".github" / "workflows" / "test.yml").read_text(encoding="utf-8")
    )
    expected = [
        script
        for step in workflow["jobs"]["examples-drift"]["steps"]
        for script in _generator_scripts(str(step.get("run", "")))
    ]
    readme = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
    maintenance = readme.split("## Maintaining sdr-grader", 1)[1].split("## ", 1)[0]

    assert _generator_scripts(maintenance) == expected


def test_project_metadata_exposes_complete_release_urls_and_markdown_readme():
    project = tomllib.loads((REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]

    assert project["readme"] == {"file": "README.md", "content-type": "text/markdown"}
    assert project["urls"] == {
        "Homepage": PAGES_URL,
        "Documentation": f"{REPOSITORY_URL}/blob/{RELEASE_TAG}/README.md",
        "Source": f"{REPOSITORY_URL}/tree/{RELEASE_TAG}",
        "Issues": f"{REPOSITORY_URL}/issues",
        "Changelog": f"{REPOSITORY_URL}/blob/main/CHANGELOG.md",
    }


def test_pull_request_package_gate_is_read_only_isolated_and_complete():
    path = REPO_ROOT / ".github" / "workflows" / "test.yml"
    text = path.read_text(encoding="utf-8")
    workflow = yaml.safe_load(text)
    package = workflow["jobs"]["public-package"]

    assert workflow["permissions"] == {"contents": "read"}
    assert package["permissions"] == {"contents": "read"}
    assert "environment" not in package
    package_text = text.split("\n  public-package:", 1)[1]
    for forbidden in (
        "id-token: write",
        "contents: write",
        "secrets.",
        "github.token",
        "PYPI_API_TOKEN",
    ):
        assert forbidden not in package_text

    by_name = {step.get("name", "checkout"): step for step in package["steps"]}
    checkout = next(
        step
        for step in package["steps"]
        if str(step.get("uses", "")).startswith("actions/checkout@")
    )
    assert checkout["with"]["persist-credentials"] is False
    assert by_name["Install uv"]["with"]["version"] == "0.13.6"
    assert "--require-hashes" in by_name["Install release validators"]["run"]
    assert "check --strict dist/*" in by_name["Validate public distributions"]["run"]
    assert "scripts/verify_release_artifacts.py" in by_name["Validate public distributions"]["run"]
    assert (
        "scripts/verify_release_compatibility.py" in by_name["Verify v1.2.2 compatibility"]["run"]
    )

    smoke = by_name["Smoke installed wheel outside checkout"]["run"]
    assert "${RUNNER_TEMP}" in smoke
    assert "PYTHONPATH" in smoke and "PYTHONHOME" in smoke
    assert "PYTHONNOUSERSITE=1" in smoke
    assert "sys.path" in smoke and "GITHUB_WORKSPACE" in smoke
    assert "pathlib.Path(sys.prefix).resolve()" in smoke
    assert "pathlib.Path(sys.executable).resolve().parents[1]" not in smoke
    assert "readme-command.json" in smoke
    assert "--distribution-data bundled" in smoke
    assert "scripts/" not in smoke
    assert "--dataview" not in smoke and "--rsid" not in smoke


def test_release_validation_inputs_are_exact_and_every_locked_requirement_is_hashed():
    requirements = REPO_ROOT / "requirements"
    inputs = (requirements / "release-validation.in").read_text(encoding="utf-8")
    locked = (requirements / "release-validation.txt").read_text(encoding="utf-8")

    pins = {}
    for line in inputs.splitlines():
        match = re.fullmatch(r"([a-z-]+)(\[md\])?==([0-9]+(?:\.[0-9]+)+)", line)
        assert match is not None, f"Validator must have an exact version pin: {line}"
        name, extra, version = match.groups()
        assert name not in pins, f"Duplicate validator: {name}"
        pins[name] = (extra, version)
    assert set(pins) == {"twine", "readme-renderer"}
    assert pins["twine"][0] is None
    assert pins["readme-renderer"][0] == "[md]"
    assert (
        "uv pip compile requirements/release-validation.in --universal --generate-hashes" in locked
    )
    locked_pins = {}
    for block in re.split(r"\n(?=\S)", locked):
        if block.startswith("#"):
            continue
        requirement = block.splitlines()[0]
        match = re.match(r"([a-z0-9-]+)==([^ ;]+)", requirement)
        assert match is not None, f"Locked requirement must be pinned: {requirement}"
        name, version = match.groups()
        locked_pins[name] = version
        assert re.search(r"^    --hash=sha256:[0-9a-f]{64}(?: \\)?$", block, re.MULTILINE), (
            f"Missing SHA-256 hash: {requirement}"
        )
    for name, (_, version) in pins.items():
        assert locked_pins[name] == version


def test_troubleshooting_covers_public_failure_modes_and_privacy_authority():
    document = (REPO_ROOT / "docs" / "TROUBLESHOOTING.md").read_text(encoding="utf-8")
    lowered = document.lower()

    for phrase in (
        "missing generator",
        "adobe authentication",
        "incomplete cja inventory",
        "platform detection",
        "mixed-platform",
        "mixed-instance",
        "generator compatibility warning",
        "output-path error",
    ):
        assert phrase in lowered
    assert "macos" in lowered and "linux" in lowered and "windows" in lowered
    assert "blob/main/SECURITY.md#report-sharing-privacy-matrix" in document


def test_canonical_json_reference_matches_representative_runtime_serialization():
    document = (REPO_ROOT / "docs" / "JSON_OUTPUT.md").read_text(encoding="utf-8")
    schema_match = re.search(r"Schema version:\s*`(\d+)`", document)
    assert schema_match
    assert int(schema_match.group(1)) == REPORT_SCHEMA_VERSION

    report = build_demo_report()
    representative = report_to_dict(
        replace(report, components_skipped_reason="unsupported component inventory")
    )
    nullable_variant = report_to_dict(
        replace(
            report,
            components_skipped_reason=None,
            distribution=None,
        )
    )
    runtime_paths: defaultdict[str, set[str]] = defaultdict(set)
    _collect_json_paths(representative, "", runtime_paths)
    _collect_json_paths(nullable_variant, "", runtime_paths)

    rows = _markdown_table(document, "## Complete serialized shape")
    documented = {
        row["Path"].strip("`"): set(row["JSON type"].strip("`").split(" or ")) for row in rows
    }
    assert documented == dict(runtime_paths)
    assert all(row["Required key"] == "yes" for row in rows)

    stable_rows = _markdown_table(document, "## Stable consumer fields")
    stable_paths = {
        row["Purpose"]: set(re.findall(r"`([^`]+)`", row["Paths"])) for row in stable_rows
    }
    assert stable_paths["Schema identity"] == {"schema_version"}
    assert stable_paths["Evaluated instance identity"] == {"instance_id", "instance_name"}
    assert stable_paths["Source identity"] == {
        "adapter.platform",
        "adapter.tool",
        "adapter.version",
    }
    assert stable_paths["Rubric identity"] == {"rubric.pack", "rubric.version"}
    assert stable_paths["Grader identity"] == {"tool_version", "tool_url"}
    assert stable_paths["Grade result"] == {"grade", "overall_pct", "categories[]"}

    block_rows = _markdown_table(document, "## Finding body variants")
    variants = {row["`kind`"].strip("`"): row["Content field or fields"] for row in block_rows}
    assert variants == {
        "paragraph": "`html`",
        "section": "`label`, optionally `body_html`",
        "components": "`items`",
        "code": "`text`",
    }
    assert {
        block["kind"] for finding in representative["findings"] for block in finding["body"]
    } == {
        "paragraph",
        "section",
        "components",
        "code",
    }

    assert re.search(r"retained throughout the\s+`1\.2\.x` release line", document)
    assert "`impact_pts`" in document
    assert "`priority_weight`" in document


def test_json_reference_defines_html_string_trust_after_serialization():
    document = (REPO_ROOT / "docs" / "JSON_OUTPUT.md").read_text(encoding="utf-8")
    rows = _markdown_table(document, "## HTML-bearing strings and trust")
    by_path = {row["Path"]: row for row in rows}

    assert set(by_path) == {
        "`tldr_html`",
        "`methodology.paragraphs[]`",
        "`findings[].body[].html` / `body_html`",
        "`distribution.charts[].svg`",
    }
    for row in rows:
        assert "ordinary JSON string" in row["JSON consumer rule"]
    assert by_path["`findings[].body[].html` / `body_html`"]["Renderer source"] == "untrusted text"
    assert "sanitize" in document.lower()


def test_security_is_the_five_surface_privacy_authority():
    security = (REPO_ROOT / "SECURITY.md").read_text(encoding="utf-8")
    rows = _markdown_table(security, "## Report-sharing privacy matrix")
    assert [row["Surface"] for row in rows] == [
        "HTML report",
        "Uncapped JSON",
        "CI logs",
        "GitHub Actions artifacts",
        "Claude conversation context",
    ]
    required_columns = {
        "Retained data",
        "Minimization / review",
        "Access audience",
        "Leaves the local machine?",
        "Retention effect",
    }
    for row in rows:
        assert required_columns < row.keys()
        assert all(len(row[column]) >= 12 for column in required_columns)

    artifact = rows[3]
    assert "opt in" in artifact["Minimization / review"].lower()
    assert "not confidential" in artifact["Access audience"].lower()
    assert "seven days" in artifact["Retention effect"].lower()
    assert "not access control" in artifact["Retention effect"].lower()

    ci = (REPO_ROOT / "docs" / "CI_INTEGRATION.md").read_text(encoding="utf-8")
    skill_readme = (REPO_ROOT / "skills" / "sdr-grader" / "README.md").read_text(encoding="utf-8")
    skill = (REPO_ROOT / "skills" / "sdr-grader" / "SKILL.md").read_text(encoding="utf-8")
    assert "../SECURITY.md" in ci
    assert "JSON_OUTPUT.md" in ci
    for document in (skill_readme, skill):
        assert "blob/v1.12.3/docs/JSON_OUTPUT.md" in document
        assert "blob/v1.12.3/SECURITY.md#report-sharing-privacy-matrix" in document


def test_claude_skill_requires_user_paths_consent_and_inert_data():
    skill = (REPO_ROOT / "skills" / "sdr-grader" / "SKILL.md").read_text(encoding="utf-8")
    lowered = skill.lower()

    assert "explicit, readable path" in lowered
    assert "ask the user for it" in lowered
    assert "do not search" in lowered
    assert "automatic discovery" in lowered
    assert "acknowledgment" in lowered
    assert "already explicitly acknowledges" in lowered
    assert "only user-supplied paths" in lowered
    assert "requested operation" in lowered
    assert "inert quoted data" in lowered
    assert "another file, tool, or operation" in lowered
    assert "catalog lookup" in lowered
    assert "current/newer" in lowered
    assert "baseline/older" in lowered
    assert "current minus baseline" in lowered
    assert "launch-001" in lowered
    assert "examples, not an exhaustive list" in lowered
    assert "deterministic helper tests and static policy tests" in lowered
    assert "do not prove model behavior against prompt injection" in lowered
    assert "immunity" not in lowered


def test_claude_skill_readme_preserves_install_forms_and_restart_caveat():
    readme = (REPO_ROOT / "skills" / "sdr-grader" / "README.md").read_text(encoding="utf-8")

    assert "/plugin marketplace add brian-a-au/sdr-grader" in readme
    assert "/plugin install sdr-grader@sdr-grader" in readme
    assert "/reload-plugins" in readme
    assert "~/.claude/skills/sdr-grader" in readme
    assert "restart Claude Code" in readme
    assert "created during the current session" in readme
    assert "sandbox" not in readme.lower()


def test_public_ci_example_uses_reviewed_pins_and_opt_in_artifacts():
    document = (REPO_ROOT / "docs" / "CI_INTEGRATION.md").read_text(encoding="utf-8")
    workflow = _fenced_yaml(document, "## GitHub Actions example")
    assert workflow["permissions"] == {"contents": "read"}

    jobs = workflow["jobs"]
    assert isinstance(jobs, dict)
    grade = jobs["grade"]
    assert isinstance(grade, dict)
    steps = grade["steps"]
    assert isinstance(steps, list)
    by_name = {step.get("name", "checkout"): step for step in steps}

    repo_workflow = (REPO_ROOT / ".github" / "workflows" / "test.yml").read_text(encoding="utf-8")
    reviewed_pins = dict(
        re.findall(
            r"uses:\s+((?:actions/checkout|astral-sh/setup-uv|actions/upload-artifact))@([0-9a-f]{40})",
            repo_workflow,
        )
    )
    public_uses = {
        step["uses"].split("@", 1)[0]: step["uses"].split("@", 1)[1]
        for step in steps
        if "uses" in step
    }
    assert public_uses == reviewed_pins

    checkout = next(
        step for step in steps if str(step.get("uses", "")).startswith("actions/checkout@")
    )
    assert checkout["with"]["persist-credentials"] is False
    assert by_name["Install uv"]["with"]["version"] == "0.13.6"
    assert by_name["Install sdr-grader"]["run"] == "uv tool install sdr-grader==1.12.3"

    grader_command = by_name["Run grader"]["run"].replace("\\\n", " ")
    assert "sdr-grader path/to/snapshot.json" in grader_command
    assert "--output reports/sdr-grade.html" in grader_command
    assert "--json reports/sdr-grade.json" in grader_command
    assert "--quiet" in grader_command
    assert "uv tool run" not in grader_command

    upload = by_name["Upload report"]
    assert "always()" in upload["if"]
    assert "vars.SDR_GRADER_UPLOAD_REPORTS == 'true'" in upload["if"]
    assert upload["with"]["if-no-files-found"] == "error"
    assert upload["with"]["retention-days"] == 7
    assert upload["with"]["path"] == "reports/sdr-grade.html\nreports/sdr-grade.json\n"
    assert "if: always()" not in document
    assert "retention is temporal cleanup" in document.lower()


def test_leaderboard_workflow_uses_portable_outputs_and_qualifies_repo_helper():
    document = (REPO_ROOT / "docs" / "LEADERBOARDS.md").read_text(encoding="utf-8")

    assert "/dev/null" not in document
    commands = _fenced_commands(document, "## Installed grading workflow")
    grader_commands = [command for command in commands if command[0] == "sdr-grader"]
    assert grader_commands
    for command in grader_commands:
        output = command[command.index("--output") + 1]
        json_output = command[command.index("--json") + 1]
        assert Path(output).suffix == ".html"
        assert Path(json_output).suffix == ".json"
        assert not Path(output).is_absolute()
        assert not Path(json_output).is_absolute()

    source_commands = _fenced_commands(document, "## Source-checkout aggregation")
    assert any("scripts/aggregate_distributions.py" in command for command in source_commands)
    source_section = document.split("## Source-checkout aggregation", 1)[1]
    assert "repository root" in source_section.split("##", 1)[0].lower()


def test_contributor_only_paths_are_labeled_as_source_checkout_workflows():
    documents = {
        "CUSTOMIZATION.md": "src/sdr_grader/rules/packs/strict",
        "RUBRIC_FORMAT.md": "src/sdr_grader/rules/packs/strict",
        "ADAPTER_GUIDE.md": "tests/test_adapters_cja.py",
        "CHECK_FUNCTION_GUIDE.md": "tests/test_rules_<category>.py",
    }
    for filename, repo_only_path in documents.items():
        document = (REPO_ROOT / "docs" / filename).read_text(encoding="utf-8")
        assert repo_only_path in document
        assert "source-checkout" in document.lower()
        assert "repository root" in document.lower()


def test_adapter_guide_matches_model_and_platform_extension_surfaces():
    document = (REPO_ROOT / "docs" / "ADAPTER_GUIDE.md").read_text(encoding="utf-8")

    component_rows = _markdown_table(document, "## Normalized `Component` vocabulary")
    assert {row["Field"].strip("`") for row in component_rows} == {
        field.name for field in fields(Component)
    }

    checklist = _markdown_table(document, "## Platform integration checklist")
    by_surface = {row["Surface"]: row for row in checklist}
    assert set(by_surface) == {
        "Detection",
        "Dispatch",
        "Normalization",
        "Validation",
        "CLI choices",
        "Labels",
        "Rule applicability",
    }
    assert "detect.py" in by_surface["Detection"]["Authority"]
    assert "adapt.py" in by_surface["Dispatch"]["Authority"]
    assert "models.py" in by_surface["Normalization"]["Authority"]
    assert "cli/main.py" in by_surface["CLI choices"]["Authority"]
    assert "rubric.py" in by_surface["Rule applicability"]["Authority"]
    platform_action = next(
        action for action in _build_parser()._actions if action.dest == "platform"
    )
    cli_choices = set(platform_action.choices or ())
    assert cli_choices == VALID_PLATFORMS
    assert set(_PLATFORM_NOUN) == set(_PLATFORM_TOOL) == set(PLATFORM_NOUN) == VALID_PLATFORMS
    for platform in cli_choices:
        assert f"`{platform}`" in by_surface["CLI choices"]["Required change"]

    boundary = _markdown_table(document, "## Rule input boundary")
    by_source = {row["Source"]: row for row in boundary}
    assert by_source["`Implementation.raw`"]["Rule contract"] == "No"
    assert by_source["Normalized model fields"]["Rule contract"] == "Yes"
    assert by_source["Documented supplementary input"]["Rule contract"] == "Yes"
    assert re.search(
        r"empty\s+effective\s+rule\s+inventory.*A\s*/\s*100",
        document,
        re.I | re.S,
    )


def test_check_guide_documents_the_renderer_trust_boundary():
    document = (REPO_ROOT / "docs" / "CHECK_FUNCTION_GUIDE.md").read_text(encoding="utf-8")
    rows = _markdown_table(document, "## Renderer trust boundary")
    by_value = {row["Value"]: row for row in rows}

    ordinary = by_value["Ordinary `str`"]
    assert "escaped" in ordinary["Renderer behavior"].lower()
    trusted = by_value["`Markup`"]
    assert "maintainer" in trusted["Allowed producer"].lower()
    assert "static" in trusted["Allowed producer"].lower()
    assert "reviewed" in trusted["Allowed producer"].lower()


def test_platform_coverage_matches_bundled_pack_applicability():
    document = (REPO_ROOT / "docs" / "PLATFORM_COVERAGE.md").read_text(encoding="utf-8")
    rows = _markdown_table(document, "## Bundled coverage inventory")
    documented = {
        row["Platform"].lower(): {
            "count": int(row["Applicable rules"]),
            "excluded": set(re.findall(r"[A-Z]+-\d+", row["Excluded IDs"])),
        }
        for row in rows
    }

    for pack_name in ("strict", "pragmatic"):
        rubric = load_rubric(REPO_ROOT / "src" / "sdr_grader" / "rules" / "packs" / pack_name)
        for platform in VALID_PLATFORMS:
            applicable = {rule.id for rule in rubric.rules if platform in rule.platforms}
            excluded = {rule.id for rule in rubric.rules} - applicable
            assert applicable
            assert documented[platform] == {"count": len(applicable), "excluded": excluded}


def test_public_check_counts_match_the_default_packs():
    readme = " ".join((REPO_ROOT / "README.md").read_text(encoding="utf-8").split())
    checklist = " ".join(CHECKLIST_PATH.read_text(encoding="utf-8").split())
    for pack in ("strict", "pragmatic"):
        rules = load_rubric(REPO_ROOT / "src/sdr_grader/rules/packs" / pack).rules
        aa = sum("aa" in rule.platforms for rule in rules)
        cja = sum("cja" in rule.platforms for rule in rules)
        assert (
            f"The default packs run {aa} checks for AA and {cja} for CJA, "
            f"from a shared catalog of {len(rules)}."
        ) in readme
        assert aa == cja
        assert (
            f"the default packs contain {len(rules)} rule definitions, "
            f"with {aa} applicable to each platform"
        ) in checklist


def test_contributor_regeneration_sequence_matches_examples_drift_ci():
    workflow = yaml.safe_load(
        (REPO_ROOT / ".github" / "workflows" / "test.yml").read_text(encoding="utf-8")
    )
    steps = workflow["jobs"]["examples-drift"]["steps"]
    ci_scripts = [
        script for step in steps for script in _generator_scripts(str(step.get("run", "")))
    ]

    contributing = (REPO_ROOT / "CONTRIBUTING.md").read_text(encoding="utf-8")
    contributor_commands = _fenced_commands(contributing, "## Regenerating fixtures and examples")
    contributor_scripts = [
        script
        for command in contributor_commands
        for script in _generator_scripts(" ".join(command))
    ]
    assert contributor_scripts == ci_scripts
    assert len([script for script in ci_scripts if "/build_" in script]) == 1
    assert len([script for script in ci_scripts if "/generate_" in script]) == 3


def test_public_bug_form_requires_synthetic_or_private_first_exact_byte_review():
    form = yaml.safe_load(
        (REPO_ROOT / ".github/ISSUE_TEMPLATE/bug_report.yml").read_text(encoding="utf-8")
    )
    guidance = form["body"][0]["attributes"]["value"]
    reproduction = next(item for item in form["body"] if item.get("id") == "reproduction")
    assert "synthetic" in guidance
    assert "Do not upload production-derived data here" in guidance
    assert "not permission to share" in guidance
    assert "SECURITY.md#reporting-false-positives-on-private-data" in guidance
    assert "before\nuploading" in guidance
    assert "SHA-256 digest" in guidance
    assert "later edits need fresh review" in guidance
    assert "only\nsynthetic data" in reproduction["attributes"]["description"]


def test_pages_preview_caveat_preserves_synthetic_example_links():
    document = (REPO_ROOT / "pages/index.html").read_text(encoding="utf-8")
    assert "Public preview" in document
    assert "provisional maintainer-judgment thresholds" in document
    assert "review aids, not certification" in document
    assert "synthetic examples" in document
    examples = re.findall(r'href="([^"/:]+\.html)"', document)
    assert set(examples) == {
        "grade-cja-clean.html",
        "grade-cja-messy.html",
        "grade-aa-clean.html",
        "grade-aa-messy.html",
        "grade-cja-ai-readiness.html",
        "templated-report.html",
        "trend-example.html",
    }
    # The deploy leaves out a link to a report that the release does not have.
    # So a wrong name must fail here, or the link would silently stay out.
    assert set(examples) == {path.name for path in (REPO_ROOT / "examples").glob("*.html")}


def test_pages_quickstart_matches_the_readme_and_pins_the_release():
    document = (REPO_ROOT / "pages/index.html").read_text(encoding="utf-8")
    commands = re.search(r"<pre[^>]*><code>(.*?)</code></pre>", document, re.DOTALL)
    assert commands is not None
    readme = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
    first_run = readme.split("## First local grade", 1)[1].split("## ", 1)[0]
    for command in commands.group(1).replace("__RELEASE_TAG__", RELEASE_TAG).splitlines():
        assert command in first_run.splitlines()

    # The deploy fills in the tag, so a link must not name a version itself.
    assert re.findall(r"/v\d+\.\d+\.\d+", document) == []
    guides = re.findall(r"/blob/__RELEASE_TAG__/([\w./-]+\.md)", document)
    assert "docs/CI_INTEGRATION.md" in guides
    for guide in guides:
        assert (REPO_ROOT / guide).is_file(), guide


def test_published_patch_records_are_not_marked_unpublished() -> None:
    changelog = (REPO_ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    section = changelog.split("## 1.12.3", 1)[1].split("\n## ", 1)[0]
    assert "not yet published" not in section
    assert "scoped public preview" in section
    beta = (REPO_ROOT / "docs/BETA_VALIDATION.md").read_text(encoding="utf-8")
    assert "The latest published release is [1.12.3](releases/1.12.3-readiness.md)" in beta


# ---------------------------------------------------------------------------
# Release tiers
# ---------------------------------------------------------------------------

CHECKLIST_PATH = REPO_ROOT / "docs" / "RELEASE_CHECKLIST.md"
TIER_SECTIONS = ("## Patch tier", "## Minor tier", "## Full tier")
EVERY_TIER = "Yes"
# Each row of the tier table, and the kind of answer in the patch, minor and
# full columns. "yes" means a cell that starts with "Yes", "no" a cell that
# starts with "No", "when" a cell that starts with "When" (a minor trigger),
# and "any" a cell that is not empty and does not start with "No".
TIER_TABLE = {
    "Tier and tier test answers in the record": ("yes", "yes", "yes"),
    "Automated gates of `release.yml` pass, including `Require complete release verification`": (
        "yes",
        "yes",
        "yes",
    ),
    "Changelog, version files and lock agree (`check_version_sync.py --tag`, `uv lock --check`)": (
        "yes",
        "yes",
        "yes",
    ),
    "Installed smoke checks of the built artifacts that the workflow runs": ("yes", "yes", "yes"),
    "PyPI and GitHub release digests match after publication": ("yes", "yes", "yes"),
    "Owner's go for the exact release commit before the tag push": ("yes", "yes", "yes"),
    "Actors named for the merge, the tag and each rerun": ("yes", "yes", "yes"),
    "Recovery procedure for a failed release run": ("yes", "yes", "yes"),
    "Rules set aside named with the reason": ("yes", "yes", "yes"),
    "Grade changes named in the record and the changelog": ("yes", "yes", "yes"),
    "Release record": ("any", "any", "any"),
    "Record finished": ("any", "any", "any"),
    "Run URLs of the stable required checks": ("no", "no", "yes"),
    "Fresh generator snapshots": ("no", "when", "yes"),
    "Private compatibility-cohort attestation": ("no", "when", "yes"),
    "Sibling `sdr-visualizer` parity and color-pack comparator": ("no", "when", "yes"),
    "Owner's live check with a real generator": ("no", "when", "yes"),
    "Strict plugin and clean local marketplace smoke": ("no", "when", "yes"),
    "Remote Claude marketplace install after publication": ("no", "when", "yes"),
    "GitHub Pages shows the tag and every synthetic example": ("no", "when", "yes"),
    "Calibration-cohort attestation": ("no", "no", "yes"),
    "Candidate-bound run of `scripts/calibrate_thresholds.py` on the admitted cohort": (
        "no",
        "no",
        "when",
    ),
    "Owner's security review of the diff": ("no", "when", "yes"),
    "Beta validation and exit decision": ("no", "no", "yes"),
    "Source/tag-preparation authorization": ("no", "no", "yes"),
    "Immutable candidate verification record": ("no", "when", "yes"),
    "Fresh evidence about hosted controls": ("no", "no", "yes"),
    "History and namespace scan": ("no", "no", "yes"),
    "Human security review": ("no", "no", "yes"),
    "Publication go with 24-hour expiry": ("no", "no", "yes"),
    "Required reviewer restored on `pypi` before the tag push and removed after publication": (
        "no",
        "no",
        "yes",
    ),
    "48-hour soak": ("no", "no", "yes"),
    "Post-48h private security clearance": ("no", "no", "yes"),
    "Final readiness audit": ("no", "no", "yes"),
    "Announcement decision": ("any", "any", "any"),
}
# The sections of the full rules. Each stays in the full tier.
FULL_TIER_SECTIONS = (
    "### Claim and evidence scope",
    "### Candidate identity",
    "### Required checks",
    "### Artifact evidence",
    "#### Source/tag-preparation authorization",
    "#### Immutable candidate verification",
    "### Hosted controls",
    "### History and namespace scan",
    "### Publication go",
    "### Announcement approval",
)
# Every checkbox item of the release checklist before the tiers existed. The
# full tier must keep each one. Eight items changed their wording when the tag
# push began to publish with no environment approval (the owner's decision).
# Each keeps its evidence intent:
# - the source/tag-preparation authorization is now the publication go;
# - the pending `pypi` approval became a reviewer that the owner restores before
#   the tag push of every full tier release, so the gates that need the
#   tag-built pair run before publication;
# - both environments allow only release tags and have no required reviewer;
# - the approver and the approval time became the owner and the time of the go;
# - the artifact digests are recorded from the tag run while it waits at `pypi`;
# - approving the protected stages became pushing the signed tag.
FULL_TIER_ITEMS = (
    "Version: `________`",
    "Candidate commit SHA (40 characters): `________`",
    "Annotated tag to create only after source/tag-preparation authorization: `v________`",
    "Package/plugin/marketplace version: `________`",
    "Bundled pack version: `________`",
    "JSON schema version: `________`",
    "Announcement scope and proposed copy: `________`",
    "Evidence revision and durable evidence location: `________`",
    "Verified environment/workflow matrix: `________`",
    "Candidate is the reviewed `main` commit and the working tree is clean.",
    "`python3 scripts/check_version_sync.py --tag v<version>` passes.",
    "No code, workflow, manifest, pack, generated example, or hosted control changed after the final evidence run.",
    "`Lint`: `________`",
    "`Tests / Python 3.11`: `________`",
    "`Tests / Python 3.12`: `________`",
    "`Tests / Python 3.13`: `________`",
    "`Tests / Python 3.14`: `________`",
    "`Examples drift`: `________`",
    "`Version identity`: `________`",
    "`Dependency review`: `________`",
    "`CodeQL / Python`: `________`",
    "`Public README and installed wheel`: `________`",
    "`actionlint`: `________`",
    "`lockfile`: `________`",
    "`dependabot-policy`: `________`",
    "Cross-repository color-pack contract comparator against the exact grader and visualizer candidate commits, including mirrored text/non-text contrast-pair gates: `________`",
    "Linked green sibling `sdr-visualizer` PR or commit from the same release cycle (URL and SHA): `________`",
    "Strict plugin and clean local marketplace smoke: `________`",
    "Private compatibility-cohort attestation and entry count: `________`",
    "Calibration-cohort attestation and admitted entry count: `________`",
    "Aggregate beta validation and exit decision (see `BETA_VALIDATION.md`): `________`",
    "Reviewed source SHA, version, and source-check run URLs: `________`",
    "Authorizer and authorization timestamp: `________`",
    "The authorization is the publication go. The tag run publishes the tag-built pair only when every gate of the workflow passes and the owner approves the deployment at the restored `pypi` reviewer.",
    "Before the tag push, the owner restores a required reviewer on the `pypi` environment for this release, so that the tag run waits there while the beta round and the other gates that need the tag-built pair run on the exact pair. A full tier tag is never pushed without it.",
    "Tag workflow run URL, attempt, source SHA, and retained artifact IDs: `________`",
    "Command in that run was exactly `uv build --no-sources --no-build-isolation --clear --no-create-gitignore`; the log says the wheel was built from the source distribution.",
    "Exactly one wheel and one sdist were produced.",
    "`scripts/verify_release_artifacts.py` passed and its JSON evidence is attached to the draft release.",
    "Wheel SHA-256: `________`",
    "Sdist SHA-256: `________`",
    "Wheel inventory tree SHA-256: `________`",
    "Sdist inventory tree SHA-256: `________`",
    "Wheel and sdist installed outside the checkout on Python 3.11 and 3.12; retain actual interpreter version, executable identity, OS, and installer version for each environment, not just the requested matrix.",
    "Installed `sdr-grader --version`, CJA HTML+JSON, AA HTML+JSON, bundled packs/templates/CSS/data, and packaged Claude resources passed.",
    "Wheel and sdist produced byte-identical CJA/AA HTML+JSON outputs.",
    "GitHub attestation subject digests, issuer, repository, workflow, and candidate SHA match the evidence: `________`",
    "Beta protocol and coverage were approved prospectively; independent beta used this exact retained pair and has a signed exit in `BETA_VALIDATION.md`.",
    "Repository description, homepage, and topics are correct.",
    "Private vulnerability reporting is enabled and a non-admin view exposes the Security policy/reporting route.",
    "Secret scanning and push protection are enabled.",
    "Dependency graph, Dependabot alerts, and security updates are enabled; no high/critical item is unresolved.",
    "A `main` ruleset requires pull requests, conversation resolution, and the stable checks above, prevents force pushes/deletion, and applies to administrators except for a narrow emergency bypass.",
    "A tag ruleset protects `v*` creation/update/deletion and prevents tag reuse.",
    "The `pypi` environment allows only release tags and has no required reviewer. PyPI trusted publishing names this repository, `release.yml`, and environment exactly; no long-lived PyPI token exists.",
    "The `github-release` environment allows only release tags and has no required reviewer.",
    "CODEOWNERS review is required where intended.",
    "Code of Conduct, enforcement route, Security policy, issue templates, and community profile are visible publicly.",
    "The maintainer has recorded the ruleset/environment IDs and a second verified recovery path before enforcement.",
    "Scan every reachable commit and tag, not only the working tree.",
    "Inspect `git lfs ls-files --all`, if LFS is configured.",
    "Inspect current and historical GitHub release assets and source archives.",
    "Inspect wheel/sdist member inventories and the public package namespace for every published version.",
    "Inspect plugin/marketplace archives and installed caches.",
    "Record each scanner/tool version and immutable build identity: `________`",
    "Resolve every high-confidence result. Each suppression names an owner, rationale, and expiry.",
    "Rotate a suspected live credential before history cleanup or disclosure investigation.",
    "Human security review covers HTML execution, sanitization, diagnostics, plugin authority, artifact inventory/provenance, and private-corpus handling: `________`",
    "Owner who gave the go: `________`",
    "Time of the go: `________`",
    "Candidate SHA: `________`",
    "Gate/evidence revision: `________`",
    "Artifact digests of the tag run, recorded while the run waits at `pypi`, before the owner approves the deployment: `________`",
    "Push the signed tag on that exact commit; the tag run publishes the exact bytes that it built; do not rebuild or substitute a local pair.",
    "PyPI bytes, GitHub release bytes, attestations, and clean Python 3.11/3.12 installs match the candidate.",
    "Remote Claude marketplace install and summary/findings/show/compare operations pass.",
    "GitHub Pages shows this published tag and every synthetic example generated from it; check the landing page and report links after deploy.",
    "Release commit, annotated tag object, and artifact digests: `________`",
    "Frozen monitor revision and candidate configuration digest: `________`",
    "Start checkpoint: `________`",
    "`+4h` checkpoint: `________`",
    "`+24h` checkpoint: `________`",
    "`+48h` checkpoint: `________`",
    "No observation gap exceeded four hours; measured maximum: `________`",
    "Complete timeline URL, SHA-256, and durable retained copy: `________`",
    "Post-48h owner-only private security clearance (at most two hours old): `________`",
    "Inbound reports were triaged with severity and recovery class.",
    "Final readiness audit path: `________`",
    "Exact permitted claims and announcement scope: `________`",
    "Announcement approver, timestamp, candidate SHA, and evidence revision: `________`",
)


def _checklist() -> str:
    return CHECKLIST_PATH.read_text(encoding="utf-8")


def _section(document: str, heading: str) -> str:
    """Return the text under ``heading`` up to the next heading of the same or a higher level.

    Lines inside fenced code blocks are not headings.
    """
    level = len(heading) - len(heading.lstrip("#"))
    assert document.count(f"\n{heading}\n") == 1, heading
    body = document.split(f"\n{heading}\n", 1)[1]
    kept: list[str] = []
    in_fence = False
    for line in body.splitlines(keepends=True):
        if line.startswith("```"):
            in_fence = not in_fence
        elif not in_fence and re.match(rf"#{{1,{level}}} ", line):
            break
        kept.append(line)
    return "".join(kept)


def _checkbox_items(text: str) -> list[str]:
    return [
        " ".join(item.split())
        for item in re.findall(r"^- \[ \] (.*(?:\n      .*)*)", text, re.MULTILINE)
    ]


def _cell_kind(cell: str) -> str:
    for kind, prefix in (("yes", "Yes"), ("no", "No"), ("when", "When")):
        if cell.startswith(prefix):
            return kind
    return "other"


def test_release_checklist_has_three_tiers_a_tier_test_and_shared_rules() -> None:
    checklist = _checklist()
    tiers = _section(checklist, "## Release tiers")
    for heading in (
        "### Tier test",
        "### Grading fixes",
        "### Security-relevant paths",
        "### What each tier needs",
        "### Rules for every tier",
    ):
        assert f"\n{heading}\n" in tiers
    positions = [checklist.index(f"\n{heading}\n") for heading in TIER_SECTIONS]
    assert positions == sorted(positions)
    assert checklist.index("\n## Full tier\n") < checklist.index("\n## Recovery procedure\n")

    tier_test = _section(checklist, "### Tier test")
    assert re.findall(r"\*\*(full|minor|patch) tier\*\*", tier_test) == ["full", "minor", "patch"]
    assert "treat it as yes" in tier_test
    flat_test = " ".join(tier_test.split())
    assert "The tier is not set by the version number." in flat_test
    assert "loosen a published contract" in flat_test
    # A change that can alter a grade or the --fail-below result is not a
    # feature that users can ignore. CONTRIBUTING.md gates it on calibration.
    assert "the grade or the `--fail-below` result of a snapshot that graded before" in flat_test
    assert (
        "A change to a threshold, severity or weight of an existing rule in a bundled "
        "pack is in the full tier. So is a new rule in a bundled pack." in flat_test
    )
    assert "`scripts/calibrate_thresholds.py`" in flat_test
    assert (
        "A fix that touches one of these paths is in the minor tier, not the patch tier."
        in flat_test
    )

    fixes = " ".join(_section(checklist, "### Grading fixes").split())
    assert "changes no threshold, severity, weight, rule set or pack version" in fixes
    assert "The record and the changelog name each rule whose results change." in fixes
    assert "A grade change is never silent." in fixes

    assert (
        "the other questions of the tier test still decide between the patch tier and the minor tier"
        in fixes
    )
    assert "stays out of the full tier only when all of these hold" in fixes


# The searches that make a file security-relevant. Each pattern names one
# reason from the section "Security-relevant paths" of the release checklist.
SECURITY_SEARCHES = {
    "starts a child process": r"\bsubprocess\b|\bPopen\b|os\.system\(|os\.exec|os\.spawn",
    "marks HTML as safe or sets its policy": (
        r"\bMarkup\b|markupsafe|\|\s*safe\b|autoescape|Content-Security-Policy"
    ),
    "reads input": (
        r"json\.loads?\(|yaml\.(?:safe_)?load|SafeLoader|tomllib\.load|\.read_text\(|"
        r"\.read_bytes\(|\.open\(|\bopen\(|sys\.stdin"
    ),
    "bounds untrusted input": (
        r"structure_limits|unique_object|DuplicateJSONKey|yaml_io|\bMAX_[A-Z_]+\s*="
    ),
    "writes a file or builds an output path": (
        r"os\.replace\(|\.write_text\(|\.write_bytes\(|os\.open\(|\.mkdir\(|tempfile"
    ),
    "removes or masks private data": r"(?i)redact|sanitiz|scrub|anonymi",
}
SEARCHED_ROOTS = ("src", "skills", "scripts", ".github", ".claude-plugin", "requirements")
# A file that a search finds but that is not security-relevant goes here, with
# the reason. Settle a new hit either by covering its path in the checklist
# section or by adding it here with a reason that a reviewer can check.
NOT_SECURITY_RELEVANT: dict[str, str] = {}
# Paths that a workflow names but that are not security-relevant, with the reason.
WORKFLOW_PATHS_NOT_SECURITY_RELEVANT = {
    "tests/": "Test files and synthetic fixtures. CI runs them with read-only tokens, and they do not ship.",
    "src/sdr_grader": "The coverage target of pytest. The security-relevant files under it are listed one by one.",
}


def _security_paths() -> list[str]:
    section = _section(_checklist(), "### Security-relevant paths")
    tokens = re.findall(r"`([^`]+)`", section)
    # A path in the section is a token with a slash that names a repository
    # file or folder, or one of the two root files. The section also names "/"
    # and the test file itself, which are not entries of the list.
    return [
        token
        for token in tokens
        if ("/" in token and not token.startswith(("/", "tests/")))
        or token in {"pyproject.toml", "uv.lock"}
    ]


def _covered(path: str, covered: list[str]) -> bool:
    return any(
        path == entry or (entry.endswith("/") and path.startswith(entry)) for entry in covered
    )


def test_security_paths_exist() -> None:
    paths = _security_paths()
    assert paths
    for path in paths:
        assert (REPO_ROOT / path).exists(), path
    for path in (
        "src/sdr_grader/input/",
        "src/sdr_grader/trend/",
        "src/sdr_grader/rules/yaml_io.py",
        ".github/",
        "scripts/",
        "requirements/",
        "pyproject.toml",
        "uv.lock",
    ):
        assert path in paths, path


def test_every_file_that_a_security_search_finds_is_a_security_path() -> None:
    covered = _security_paths()
    tracked = subprocess.check_output(
        ["git", "ls-files", *SEARCHED_ROOTS], cwd=REPO_ROOT, text=True
    ).splitlines()
    uncovered: dict[str, list[str]] = {}
    for path in tracked:
        file = REPO_ROOT / path
        if not file.is_file():
            continue
        text = file.read_text(encoding="utf-8", errors="replace")
        reasons = [name for name, pattern in SECURITY_SEARCHES.items() if re.search(pattern, text)]
        if reasons and not _covered(path, covered) and path not in NOT_SECURITY_RELEVANT:
            uncovered[path] = reasons
    assert uncovered == {}


def test_every_file_that_a_workflow_runs_or_installs_from_is_a_security_path() -> None:
    covered = _security_paths()
    workflow_files = [
        path
        for path in subprocess.check_output(
            ["git", "ls-files", ".github/workflows", ".github/actions", ".github/actionlint"],
            cwd=REPO_ROOT,
            text=True,
        ).splitlines()
    ]
    named: set[str] = set()
    for path in workflow_files:
        text = (REPO_ROOT / path).read_text(encoding="utf-8")
        named.update(
            re.findall(
                r"(?<![\w./-])\.?/?((?:scripts|requirements|skills|src|tests|\.github|\.claude-plugin)"
                r"/[A-Za-z0-9_./-]*[A-Za-z0-9_])",
                text,
            )
        )
        if re.search(r"\buv (?:sync|run|lock|build)\b", text):
            named.update({"uv.lock", "pyproject.toml"})
    assert "requirements/release-validation.txt" in named
    assert "scripts/verify_release_artifacts.py" in named
    uncovered = sorted(
        name
        for name in named
        if not _covered(name, covered)
        and not any(name.startswith(prefix) for prefix in WORKFLOW_PATHS_NOT_SECURITY_RELEVANT)
    )
    assert uncovered == []


def test_release_tier_table_is_complete() -> None:
    rows = _markdown_table(_checklist(), "### What each tier needs")
    assert list(rows[0]) == ["Requirement", "Patch", "Minor", "Full"]
    by_requirement = {row["Requirement"]: row for row in rows}
    assert len(by_requirement) == len(rows)
    assert set(by_requirement) == set(TIER_TABLE)
    for requirement, kinds in TIER_TABLE.items():
        row = by_requirement[requirement]
        for column, kind in zip(("Patch", "Minor", "Full"), kinds, strict=True):
            cell = row[column]
            assert cell, (requirement, column)
            if kind == "any":
                assert not cell.startswith("No"), (requirement, column)
            else:
                assert _cell_kind(cell) == kind, (requirement, column, cell)
        # The full tier holds every requirement.
        assert not row["Full"].startswith("No"), requirement


def test_each_release_tier_names_its_record_template() -> None:
    checklist = _checklist()
    row = {
        item["Requirement"]: item for item in _markdown_table(checklist, "### What each tier needs")
    }["Release record"]
    for heading, column in zip(TIER_SECTIONS, ("Patch", "Minor", "Full"), strict=True):
        tier = heading.removeprefix("## ").removesuffix(" tier")
        assert row[column] == f"{tier} record template"
        assert f"\n### {tier} record template\n" in _section(checklist, heading)

    patch = _section(checklist, "### Patch record template")
    template = re.search(r"```markdown\n(.*?)\n```", patch, re.DOTALL)
    assert template
    fields = [
        line.split(":", 1)[0] for line in template.group(1).splitlines() if line.startswith("- ")
    ]
    assert fields == [
        "- Tier",
        "- Version and tag",
        "- Commit",
        "- Release workflow run",
        "- Reruns",
        "- Changelog, version files and lock",
        "- Digest check",
        "- Owner's go",
        "- Actors",
        "- Grade changes",
        "- Rules set aside",
    ]
    lines = {line.split(":", 1)[0]: line for line in template.group(1).splitlines()}
    assert "who started it" in lines["- Reruns"]
    assert "reruns started by <who>" in lines["- Actors"]

    minor = _section(checklist, "### Minor record template")
    trigger_rows = _markdown_table(minor, "and add this table:")
    triggered_checks = " ".join(trigger["Check and evidence"] for trigger in trigger_rows)
    for requirement, kinds in TIER_TABLE.items():
        if kinds[1] == "when":
            assert requirement.lower() in triggered_checks.lower(), requirement
    assert all(trigger["Applied?"] == "yes or no" for trigger in trigger_rows)

    full = _section(checklist, "### Full record template")
    assert "Copy every checkbox item of the full tier" in full


def test_full_tier_keeps_every_section_of_the_full_rules() -> None:
    full = _section(_checklist(), "## Full tier")
    assert any(
        item.startswith("Candidate-bound run of `scripts/calibrate_thresholds.py`")
        for item in _checkbox_items(full)
    )
    for heading in FULL_TIER_SECTIONS:
        assert f"\n{heading}\n" in full, heading


@pytest.mark.parametrize("item", FULL_TIER_ITEMS)
def test_full_tier_keeps_each_requirement_of_the_full_rules(item: str) -> None:
    assert item in _checkbox_items(_section(_checklist(), "## Full tier"))


def test_hosted_controls_name_both_tag_rulesets() -> None:
    hosted = " ".join(_section(_checklist(), "### Hosted controls").split())
    assert (
        'The "Protect release tags" ruleset forbids deleting, force pushing and '
        "updating a `v*` tag and has no bypass." in hosted
    )
    assert (
        'The "Restrict release tag creation to owner" ruleset lets only the '
        "owner's account create a `v*` tag." in hosted
    )


def test_rules_for_every_release_tier_stay_in_force() -> None:
    checklist = _checklist()
    rules = _section(checklist, "### Rules for every tier")
    names = re.findall(r"^- \*\*([^*]+)\.\*\*", rules, re.MULTILINE)
    assert names == [
        "Automated gates",
        "Hosted controls",
        "One person",
        "Tag publishes",
        "Actors",
        "Rules set aside",
        "Contracts",
        "Recovery",
        "Timing",
        "Announcement",
    ]
    flat = " ".join(rules.split())
    assert "No tier turns off or loosens a control." in flat
    assert "Nothing is set aside without a word." in flat
    assert "It does not also say that the owner did that step." in flat
    assert "An announcement is a separate decision in every tier." in flat
    assert "broader grading claim needs the full tier, whatever the version number" in flat
    assert "publication is not announcement approval" in " ".join(checklist.split()[:120])

    recovery = " ".join(_section(checklist, "## Recovery procedure").split())
    assert recovery.startswith("This procedure holds in every tier.")
    table = _markdown_table(checklist, "## Recovery procedure")
    assert len(table) == 6


def test_each_recovery_row_names_a_kind_of_rerun_that_works() -> None:
    """Pin the recovery table after release run 46560107482, which no rerun could recover.

    A rerun of the failed jobs left the draft job skipped, and a complete rerun
    removes the retained pair. Each row now names the kind of rerun, or says
    to stop, and the rerun kinds are explained once.
    """
    checklist = _checklist()
    recovery = " ".join(_section(checklist, "## Recovery procedure").split())
    for phrase in (
        "with the kind of rerun that the row names",
        "GitHub removes the artifacts of the earlier attempts",
        "A complete rerun therefore works only when the exact draft exists.",
        "keeps the artifacts and runs the failed jobs and the jobs that depend on them",
        "Do not use this kind of rerun for a job behind such a condition.",
        "A rerun of one job (`gh run rerun --job <id>`) acts like a rerun of the failed jobs.",
        "The release workflow creates the exact draft right after the build, before every verifier.",
        "Each verifier job, i.e., both smoke jobs and the README link check, needs the draft job",
        "Its release record says how both went",
    ):
        assert phrase in recovery, phrase
    rows = {
        row["Observed state"]: row["Permitted recovery"]
        for row in _markdown_table(checklist, "## Recovery procedure")
    }
    flat = " ".join(checklist.split())
    assert "runs installed and plugin checks, then creates the immutable draft" not in flat
    assert "creates the immutable draft, then runs the installed and plugin checks" in flat
    no_draft = next(state for state in rows if state.startswith("No exact GitHub draft exists"))
    assert rows[no_draft].startswith("Stop, and rerun nothing.")
    assert "release a new version from a new commit" in rows[no_draft]
    assert not any("failed run has no exact GitHub release" in state for state in rows)
    for state, recovery_text in rows.items():
        if state == no_draft:
            continue
        if "exact GitHub draft exists" in state or "still a draft" in state:
            assert recovery_text.startswith("Run a complete rerun."), state
        elif state.startswith("GitHub release is public"):
            assert recovery_text.startswith("Rerun the failed jobs only."), state
        else:
            assert recovery_text.startswith("Stop"), state


def test_soak_and_beta_docs_name_the_full_tier() -> None:
    soak = " ".join((REPO_ROOT / "docs" / "RELEASE_SOAK.md").read_text(encoding="utf-8").split())
    beta = " ".join((REPO_ROOT / "docs" / "BETA_VALIDATION.md").read_text(encoding="utf-8").split())
    assert "The 48-hour soak is a requirement of the full release tier only." in soak
    assert "Beta evidence is a requirement of the full release tier." in beta


# The files that the release commit changes, as the bullet list of the section
# "The release commit" of the release checklist names them, in order. A folder
# ends with "/". "<version>" stands for the version of the release.
RELEASE_COMMIT_FILES = [
    "src/sdr_grader/__init__.py",
    ".claude-plugin/plugin.json",
    ".claude-plugin/marketplace.json",
    "pyproject.toml",
    "known-differences.json",
    "README.md",
    "skills/sdr-grader/README.md",
    "skills/sdr-grader/SKILL.md",
    "docs/AA_ADMIN_INPUT.md",
    "docs/RUBRIC_FORMAT.md",
    "docs/TROUBLESHOOTING.md",
    "docs/CI_INTEGRATION.md",
    "docs/BETA_VALIDATION.md",
    "docs/releases/<version>-readiness.md",
    "examples/",
    "tests/test_release_documentation.py",
    "CHANGELOG.md",
]


def _release_commit_bullets() -> str:
    """Return the text of the bullet list of files, and nothing else of the section."""
    section = _section(_checklist(), "### The release commit")
    list_start = section.index("The release commit changes these files")
    lines: list[str] = []
    for line in section[list_start:].splitlines()[1:]:
        if line.startswith("- ") or (line.startswith("  ") and lines):
            lines.append(line)
        elif lines:
            break
    return "\n".join(lines)


def _release_commit_files() -> list[str]:
    tokens = [
        token
        for token in re.findall(r"`([^`]+)`", _release_commit_bullets())
        if "/" in token or "." in token
    ]
    # Skip the TOML table name and the install command, which are not files.
    return [token for token in dict.fromkeys(tokens) if not token.startswith(("[", "uv tool"))]


def _current_version() -> str:
    match = re.search(
        r'^__version__ = "([^"]+)"',
        (REPO_ROOT / "src" / "sdr_grader" / "__init__.py").read_text(encoding="utf-8"),
        re.MULTILINE,
    )
    assert match
    return match.group(1)


def test_the_release_commit_sets_off_no_trigger_and_names_its_files() -> None:
    checklist = _checklist()
    assert "\n### The release commit\n" in _section(checklist, "## Release tiers")
    section = " ".join(_section(checklist, "### The release commit").split())
    assert (
        "On its own it gives no yes to question 2 of the tier test, in any of its parts" in section
    )
    for part in (
        "It sets off no trigger of the minor tier.",
        "It does not count as a change to a [security-relevant path](#security-relevant-paths).",
        "It does not count as a change to the packaging.",
    ):
        assert part in section, part
    assert "This rule is the only exemption." in section
    assert (
        "A change to one of these files that is more than this sets off its trigger as before"
        in section
    )
    assert (
        "A new changelog entry about a change that the release commit itself makes is not exempt."
        in section
    )
    bullets = " ".join(_release_commit_bullets().split())
    assert "`uv tool install sdr-grader==X.Y.Z`" in bullets
    assert "the summary paragraph of the release" in bullets
    assert "only the version footer changes" in bullets
    assert _release_commit_files() == RELEASE_COMMIT_FILES

    tier_test = " ".join(_section(checklist, "### Tier test").split())
    assert "The [release commit](#the-release-commit) alone does not count here." in tier_test
    minor = " ".join(_section(checklist, "## Minor tier").split())
    assert "The [release commit](#the-release-commit) alone sets off no trigger." in minor


def _named_by(path: str, entries: list[str], version: str) -> bool:
    for entry in entries:
        entry = entry.replace("<version>", version)
        if path == entry or (entry.endswith("/") and path.startswith(entry)):
            return True
    return False


def test_the_release_commit_rule_covers_every_file_that_holds_the_version() -> None:
    """Every file that holds the current version is one that the rule names.

    The release commit writes the version into these files, so each one must
    be in the list. The release record of the current version holds it too,
    and the rule names that record. A security-relevant path that a version
    bump touches must be named as an exact file, not only by a folder, so that
    the exemption is never wider than the version edit.
    """
    version = _current_version()
    holders = subprocess.check_output(
        ["git", "grep", "-l", "-F", version], cwd=REPO_ROOT, text=True
    ).splitlines()
    assert "src/sdr_grader/__init__.py" in holders
    entries = _release_commit_files()
    assert [path for path in holders if not _named_by(path, entries, version)] == []

    touched = [path for path in holders if _covered(path, _security_paths())]
    assert touched, "a version bump touches no security-relevant path; review this test"
    assert [path for path in touched if path not in entries] == []


def test_release_docs_ask_for_no_environment_approval():
    """The tag push publishes. The owner's go comes before it, and no rule asks
    a person to approve an environment, except the reviewer that the owner
    restores on `pypi` for every full tier release."""
    checklist = " ".join(_checklist().split())
    assert "The signed tag publishes the release." in checklist
    assert "with no further approval when every gate of the workflow passes" in checklist
    assert (
        "So in the patch and minor tiers every check that a person must make happens "
        "before the tag push." in checklist
    )
    for stale in (
        "Approve the protected publication stages",
        "environment approval pending",
        "Keep the protected `github-release` approval gated",
        "approved by <who>",
        "before waiting at `pypi`",
        "has the intended required reviewer",
    ):
        assert stale not in checklist, stale
    rules = " ".join(_section(_checklist(), "### Rules for every tier").split())
    assert "The owner's go for the exact release commit comes before the tag push." in rules
    beta = " ".join((REPO_ROOT / "docs" / "BETA_VALIDATION.md").read_text(encoding="utf-8").split())
    assert "Keep the protected `pypi` approval pending" not in beta
    assert "restores a required reviewer on the `pypi` environment" in beta
    for name in ("AGENTS.md", "CONTRIBUTING.md"):
        text = " ".join((REPO_ROOT / name).read_text(encoding="utf-8").split())
        assert "publishes" in text and "no manual approval" in text, name
    for name in ("AGENTS.md", "CONTRIBUTING.md", "docs/BETA_VALIDATION.md"):
        text = " ".join((REPO_ROOT / name).read_text(encoding="utf-8").split())
        assert "last stop" in text, name
        assert "removes the reviewer again after publication" in text, name


# The order of a full tier publication, as the "Publication go" section numbers
# it. Each step names the words that must appear in it. The beta round needs the
# pair that only the tag run builds, so the reviewer on `pypi` must be in place
# before the tag push, and the approval of that deployment is the last stop.
FULL_TIER_PUBLICATION_ORDER = (
    ("owner gives the go", "exact release commit"),
    ("restores a required reviewer", "`pypi`"),
    ("pushes the signed tag",),
    ("tag run builds the pair", "waits at `pypi`"),
    ("beta round", "exact pair that the tag run built"),
    ("approves the `pypi` deployment",),
    ("uploads to PyPI", "publishes the GitHub release"),
    ("removes the reviewer from `pypi`",),
)


def test_full_tier_publication_go_restores_the_reviewer_before_the_tag_push() -> None:
    go = _section(_checklist(), "### Publication go")
    steps = [
        " ".join(step.split()) for step in re.findall(r"^\d+\. (.*(?:\n   .*)*)", go, re.MULTILINE)
    ]
    assert len(steps) == len(FULL_TIER_PUBLICATION_ORDER), steps
    for step, words in zip(steps, FULL_TIER_PUBLICATION_ORDER, strict=True):
        for word in words:
            assert word in step, (word, step)

    flat = " ".join(go.split())
    assert "Complete beta" not in flat
    assert (
        "The owner's approval of the `pypi` deployment is the last stop in the full tier." in flat
    )
    assert "A tag pushed in the full tier without the restored reviewer publishes at once" in flat
    assert (
        "The `github-release` environment allows only release tags and has no required reviewer in any tier."
        in flat
    )
    assert (
        "Required reviewer restored on the `pypi` environment before the tag push, by whom and when: `________`"
        in _checkbox_items(go)
    )
    assert (
        "Reviewer removed from the `pypi` environment after publication, by whom and when: `________`"
        in _checkbox_items(go)
    )

    source = " ".join(_section(_checklist(), "#### Source/tag-preparation authorization").split())
    assert "A full tier tag is never pushed without it." in source
    assert "when a gate needs the tag-built pair" not in source
    assert "the tag push publishes the tag-built pair when every gate" not in source

    checklist = " ".join(_checklist().split())
    rules = " ".join(_section(_checklist(), "### Rules for every tier").split())
    assert (
        "In the full tier the record also names who restored the reviewer on `pypi`, who "
        "approved the `pypi` deployment, and who removed the reviewer." in rules
    )
    assert (
        "| Actors named for the merge, the tag and each rerun | Yes | Yes | Yes, and also for "
        "restoring the `pypi` reviewer, approving the `pypi` deployment and removing the "
        "reviewer |" in checklist
    )
    recovery = " ".join(_section(_checklist(), "## Recovery procedure").split())
    assert "In the patch and minor tiers a complete rerun uploads and publishes" in recovery
    assert "a complete rerun before publication stops at it again" in recovery
    assert not re.search(r"(?<!tiers )A complete rerun uploads and publishes", recovery)
    assert "recorded after publication" not in flat
