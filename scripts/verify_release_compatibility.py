#!/usr/bin/env python3
"""Compare the candidate against immutable v1.2.2 and v1.2.9 behavior contracts."""

from __future__ import annotations

import argparse
import copy
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tarfile
import tempfile
from concurrent.futures import ThreadPoolExecutor
from itertools import groupby
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
BASELINE_TAG = "v1.2.2"
BASELINE_COMMIT = "1978eb6d6e8d865e66f2dd464624db9a377417de"
PUBLIC_REMOTE = "https://github.com/brian-a-au/sdr-grader.git"
UV_VERSION = "0.13.6"
README_COMMAND = "sdr-grader cja_snapshot_clean.json --output grade.html --json grade.json --quiet"
NORMALIZED_VERSION_FIELD = "tool_version"
NORMALIZED_COPY_FIELDS = (
    "methodology.paragraphs",
    "distribution.charts[].label",
)
APPROVED_CJA_REFERENCE_IDS = frozenset(
    {"metrics/occurrences", "metrics/visits", "metrics/visitors"}
)
APPROVED_REFERENCE_REMEDIATION = (
    "Verify each unresolved ID in the source platform and export the relevant "
    "inventory for the correct data view or report suite. If the reference is "
    "confirmed invalid, restore the component or update its consumers."
)
BASELINE_REFERENCE_REMEDIATIONS = {
    "SCH-002": (
        "Re-create the missing component, or update the segment / calculated "
        "metric to point at the current canonical equivalent."
    ),
    "CALC-002": (
        "Update the formula to reference the current canonical component or "
        "retire the calculated metric."
    ),
}
# The public messy fixture's summary is now displayed with its original case.
# Bind this copy correction to the exact item, including every component ID.
BASELINE_REPEATED_FORMULA_ITEM = (
    "'revenue / visits': calculatedMetrics/cm_rev_per_visit_final, "
    "calculatedMetrics/cm_rev_per_visit_v2, calculatedMetrics/cm_rev_visit_linear, "
    "calculatedMetrics/cm_revenue_per_visit, calculatedMetrics/cm_revenue_visit_corrected, "
    "calculatedMetrics/cm_revpv_lasttouch, calculatedMetrics/cm_rpv_marketing"
)
APPROVED_REPEATED_FORMULA_ITEM = BASELINE_REPEATED_FORMULA_ITEM.replace(
    "'revenue / visits'", "'Revenue / Visits'", 1
)
APPROVED_COMPONENT_COUNTS = {
    ("AA", "clean.prod", 19): 32,
    ("AA", "messy.prod", 75): 79,
    ("CJA", "dv_clean_prod_web", 40): 53,
    ("CJA", "dv_messy_prod_web", 487): 542,
    # The clean trend point adopts the messy fixture's identity, while
    # retaining the clean fixture's inventories.
    ("CJA", "dv_messy_prod_web", 40): 53,
}
FIXTURE_FAIL_BELOW_A_EXITS = {
    "cja_snapshot_clean.json": 0,
    "cja_snapshot_messy.json": 2,
    "aa_snapshot_clean.json": 0,
    "aa_snapshot_messy.json": 2,
}


class CompatibilityError(Exception):
    """The candidate could not be proven compatible with the baseline."""


def _run(
    command: list[str],
    *,
    cwd: Path,
    env: dict[str, str] | None = None,
    capture: bool = False,
) -> subprocess.CompletedProcess[str]:
    try:
        return subprocess.run(
            command,
            cwd=cwd,
            env=env,
            text=True,
            stdout=subprocess.PIPE if capture else None,
            stderr=subprocess.PIPE if capture else None,
            check=False,
        )
    except OSError as exc:
        raise CompatibilityError(f"could not execute {command[0]!r}") from exc


def _checked_output(command: list[str], *, cwd: Path, env: dict[str, str] | None = None) -> str:
    result = _run(command, cwd=cwd, env=env, capture=True)
    if result.returncode != 0:
        detail = (result.stderr or result.stdout or "").strip()
        raise CompatibilityError(f"command failed ({' '.join(command)}): {detail}")
    return result.stdout.strip()


def _clean_environment() -> dict[str, str]:
    environment = os.environ.copy()
    for name in (
        "PYTHONPATH",
        "PYTHONHOME",
        "VIRTUAL_ENV",
        "GH_TOKEN",
        "GITHUB_TOKEN",
    ):
        environment.pop(name, None)
    environment.update(
        {
            "PYTHONNOUSERSITE": "1",
            "GIT_TERMINAL_PROMPT": "0",
        }
    )
    return environment


def _verify_uv(uv: str, *, repo_root: Path, environment: dict[str, str]) -> None:
    output = _checked_output([uv, "--version"], cwd=repo_root, env=environment)
    if output.split()[:2] != ["uv", UV_VERSION]:
        raise CompatibilityError(f"uv {UV_VERSION} is required, got {output!r}")


def _fetch_and_verify_baseline(repo_root: Path, environment: dict[str, str], *,
                               tag: str = BASELINE_TAG, commit: str = BASELINE_COMMIT) -> None:
    fetch = [
        "git",
        "-c",
        "credential.helper=",
        "-c",
        "core.askPass=",
        "fetch",
        "--no-tags",
        "--force",
        PUBLIC_REMOTE,
        f"+refs/tags/{tag}:refs/tags/{tag}",
    ]
    result = _run(fetch, cwd=repo_root, env=environment, capture=True)
    if result.returncode != 0:
        detail = (result.stderr or result.stdout or "").strip()
        raise CompatibilityError(f"credential-free baseline tag fetch failed: {detail}")
    peeled = _checked_output(
        ["git", "rev-parse", f"refs/tags/{tag}^{{}}"],
        cwd=repo_root,
        env=environment,
    )
    if peeled != commit:
        raise CompatibilityError(f"{tag} peeled to {peeled}, expected {commit}")


def _extract_baseline(repo_root: Path, destination: Path, environment: dict[str, str], *,
                      commit: str = BASELINE_COMMIT) -> None:
    archive_path = destination.parent / "baseline.tar"
    result = _run(
        ["git", "archive", "--format=tar", "-o", str(archive_path), commit],
        cwd=repo_root,
        env=environment,
        capture=True,
    )
    if result.returncode != 0:
        raise CompatibilityError("could not archive the verified baseline commit")
    destination.mkdir()
    resolved_destination = destination.resolve()
    try:
        with tarfile.open(archive_path) as archive:
            for member in archive.getmembers():
                resolved = (destination / member.name).resolve()
                if not resolved.is_relative_to(resolved_destination):
                    raise CompatibilityError("baseline archive member escapes its root")
            archive.extractall(destination, filter="data")
    except (OSError, tarfile.TarError) as exc:
        raise CompatibilityError("could not extract the verified baseline commit") from exc


def _sync_environment(
    uv: str,
    *,
    source_root: Path,
    environment_root: Path,
    base_environment: dict[str, str],
) -> dict[str, str]:
    environment = base_environment.copy()
    environment.update(
        {
            "VIRTUAL_ENV": str(environment_root),
            "UV_PROJECT_ENVIRONMENT": str(environment_root),
        }
    )
    create = _run(
        [uv, "venv", "--python", "3.12", str(environment_root)],
        cwd=source_root,
        env=environment,
        capture=True,
    )
    if create.returncode != 0:
        raise CompatibilityError(f"could not create environment for {source_root.name}")
    sync = _run(
        [
            uv,
            "sync",
            "--locked",
            "--no-dev",
            "--no-editable",
            # Without this, uv can install a cached build of older code.
            "--reinstall-package",
            "sdr-grader",
            "--active",
            "--project",
            str(source_root),
        ],
        cwd=source_root,
        env=environment,
        capture=True,
    )
    if sync.returncode != 0:
        detail = (sync.stderr or sync.stdout or "").strip()
        raise CompatibilityError(f"locked sync failed for {source_root.name}: {detail}")
    return environment


def _readme_arguments(repo_root: Path) -> list[str]:
    readme = (repo_root / "README.md").read_text(encoding="utf-8")
    matches = re.findall(r"^sdr-grader cja_snapshot_clean\.json .*?$", readme, re.MULTILINE)
    if matches != [README_COMMAND]:
        raise CompatibilityError(
            "README must contain exactly the canonical first-run command argument sequence"
        )
    return shlex.split(matches[0])


def _environment_paths(environment_root: Path) -> tuple[Path, Path]:
    scripts = "Scripts" if os.name == "nt" else "bin"
    executable = "sdr-grader.exe" if os.name == "nt" else "sdr-grader"
    python = "python.exe" if os.name == "nt" else "python"
    return environment_root / scripts / executable, environment_root / scripts / python


def _normalize_report(payload: dict[str, Any]) -> dict[str, Any]:
    normalized = _legacy_timestamp_fields(copy.deepcopy(payload))
    normalized[NORMALIZED_VERSION_FIELD] = "<normalized-version>"
    methodology = normalized.get("methodology")
    if isinstance(methodology, dict) and "paragraphs" in methodology:
        methodology["paragraphs"] = "<normalized-copy>"
    distribution = normalized.get("distribution")
    if isinstance(distribution, dict):
        for chart in distribution.get("charts", []):
            if isinstance(chart, dict) and "label" in chart:
                chart["label"] = "<normalized-copy>"
    return normalized


def _legacy_timestamp_fields(report: dict[str, Any]) -> dict[str, Any]:
    """Compare schema-1 fields while validating the additive timestamp source."""
    if "generated_at_source" not in report:
        return report
    source = report.pop("generated_at_source")
    if source not in ("snapshot", "fallback"):
        raise CompatibilityError("invalid generated_at_source")
    if source == "fallback" and report.get("generated_at") != "2026-01-01T00:00:00Z":
        raise CompatibilityError("timestamp fallback must retain the schema-1 sentinel")
    return report


def _expected_candidate_from_baseline(baseline: dict[str, Any]) -> dict[str, Any]:
    """Apply only reviewed reference-resolution and exact copy deltas."""
    expected = copy.deepcopy(baseline)
    _transform_reports(expected)
    return expected


def _transform_reports(value: Any) -> None:
    if isinstance(value, dict):
        if {"schema_version", "findings", "categories"}.issubset(value):
            _transform_reference_findings(value)
            _transform_component_count(value)
        for child in value.values():
            _transform_reports(child)
    elif isinstance(value, list):
        for child in value:
            _transform_reports(child)


def _transform_component_count(report: dict[str, Any]) -> None:
    """Account for segments/calculated metrics in these exact public cases."""
    platform = report.get("adapter", {}).get("platform")
    old_count = report.get("components_evaluated")
    new_count = APPROVED_COMPONENT_COUNTS.get((platform, report.get("instance_id"), old_count))
    if new_count is None:
        return
    noun = "data view" if platform == "CJA" else "report suite"
    old_copy = f"The grader evaluated {old_count} components in this {noun} "
    new_copy = f"The grader evaluated {new_count} components in this {noun} "
    tldr = report.get("tldr_html")
    if not isinstance(tldr, str) or tldr.count(old_copy) != 1:
        raise CompatibilityError("unexpected public component-count copy in v1.2.2 baseline")
    report["components_evaluated"] = new_count
    report["tldr_html"] = tldr.replace(old_copy, new_copy, 1)


def _transform_reference_findings(report: dict[str, Any]) -> None:
    is_cja = report.get("adapter", {}).get("platform") == "CJA"
    transformed = []
    for finding in report["findings"]:
        rule_id = finding.get("id")
        if is_cja and rule_id == "CALC-015":
            for block in finding.get("body", []):
                if block.get("kind") == "components":
                    block["items"] = [
                        APPROVED_REPEATED_FORMULA_ITEM
                        if item == BASELINE_REPEATED_FORMULA_ITEM
                        else item
                        for item in block.get("items", [])
                    ]
        if rule_id not in {"SCH-002", "CALC-002"}:
            transformed.append(finding)
            continue
        blocks = finding.get("body", [])
        paragraph = next((block for block in blocks if block.get("kind") == "paragraph"), None)
        components = next((block for block in blocks if block.get("kind") == "components"), None)
        if paragraph is None or components is None or not isinstance(components.get("items"), list):
            raise CompatibilityError(f"unexpected {rule_id} finding shape in v1.2.2 baseline")
        if is_cja:
            components["items"] = [
                item
                for item in components["items"]
                if _referenced_id(rule_id, item) not in APPROVED_CJA_REFERENCE_IDS
            ]
            # PR #63 sorts references inside each CJA consumer. Transform only
            # baseline expectations: candidate contents, multiplicity, consumer
            # order, scores and all other findings still compare exactly.
            components["items"] = [
                item
                for _, group in groupby(
                    components["items"], key=lambda item: item.partition(" -> ")[0]
                )
                for item in sorted(group)
            ]
        count = len(components["items"])
        if not count:
            continue
        if rule_id == "SCH-002":
            finding["title"] = f"{count} unresolved reference{'s' if count != 1 else ''}"
            paragraph["html"] = (
                f"{count} reference{'s are' if count != 1 else ' is'} unresolved — "
                "segments or calculated metrics point at IDs not found in this snapshot. "
                "This does not prove the live implementation is broken: the export may "
                "omit components or inventories. Verify the reference in the source "
                "platform and re-export the relevant inventory before changing it."
            )
        else:
            finding["title"] = (
                f"{count} unresolved calculated metric reference{'s' if count != 1 else ''}"
            )
            paragraph["html"] = (
                f"{count} calculated metric reference{'s are' if count != 1 else ' is'} "
                "unresolved — the formula points at components, segments, or other "
                "calculated metrics not found in this snapshot. This does not prove the "
                "live implementation is broken: the export may omit components or "
                "inventories. Verify the reference in the source platform and re-export "
                "the relevant inventory before changing it."
            )
        for block in blocks:
            if (
                block.get("kind") == "section"
                and block.get("label") == "How to remediate"
                and block.get("body_html") == BASELINE_REFERENCE_REMEDIATIONS[rule_id]
            ):
                block["body_html"] = APPROVED_REFERENCE_REMEDIATION
        transformed.append(finding)
    report["findings"] = transformed
    for remediation in report.get("remediations", []):
        for rule_id, old_copy in BASELINE_REFERENCE_REMEDIATIONS.items():
            if remediation.get("refs") == [rule_id] and remediation.get("text") == old_copy:
                remediation["text"] = APPROVED_REFERENCE_REMEDIATION


def _referenced_id(rule_id: str, item: Any) -> str | None:
    if not isinstance(item, str):
        return None
    separator = " -> missing " if rule_id == "SCH-002" else " -> "
    _, found, reference_id = item.partition(separator)
    return reference_id if found else None


def _verify_expected_candidate(candidate: dict[str, Any], baseline: dict[str, Any]) -> None:
    if candidate != _expected_candidate_from_baseline(baseline):
        raise CompatibilityError(
            "candidate structured scores/findings/categories/exit/trend/schema differ "
            "from v1.2.2 beyond the approved CJA reference-resolution, exact copy, "
            "reference ordering, and public component-count corrections "
            "after normalizing only tool_version, " + ", ".join(NORMALIZED_COPY_FIELDS)
        )


def _run_grades(
    *,
    environment_root: Path,
    environment: dict[str, str],
    work_root: Path,
    fixture_root: Path,
    readme_arguments: list[str],
) -> dict[str, Any]:
    console, python = _environment_paths(environment_root)
    work_root.mkdir(parents=True)
    probe = _run(
        [
            str(python),
            "-c",
            (
                "import pathlib,sys,sdr_grader; "
                "checkout=pathlib.Path(sys.argv[1]).resolve(); "
                "origin=pathlib.Path(sdr_grader.__file__).resolve(); "
                "assert not origin.is_relative_to(checkout), origin; "
                "assert all(not pathlib.Path(p or '.').resolve().is_relative_to(checkout) "
                "for p in sys.path), sys.path"
            ),
            str(ROOT),
        ],
        cwd=work_root,
        env=environment,
        capture=True,
    )
    if probe.returncode != 0:
        raise CompatibilityError("installed-package import escaped into the source checkout")

    canonical_fixture = fixture_root / "cja_snapshot_clean.json"
    results: dict[str, Any] = {
        "readme": _run_report_case(
            console=console,
            environment=environment,
            case_root=work_root / "readme-command",
            fixture=canonical_fixture,
            arguments=readme_arguments[1:],
            expected_exit=0,
            case_name="exact README command",
        ),
        "bundled": _run_report_case(
            console=console,
            environment=environment,
            case_root=work_root / "bundled-distribution",
            fixture=canonical_fixture,
            arguments=[
                *readme_arguments[1:],
                "--distribution-data",
                "bundled",
            ],
            expected_exit=0,
            case_name="bundled distribution",
        ),
        "fixtures": {},
    }

    fixture_results: dict[str, Any] = results["fixtures"]
    for filename, expected_threshold_exit in FIXTURE_FAIL_BELOW_A_EXITS.items():
        fixture = fixture_root / filename
        fixture_case = work_root / "fixture-matrix" / fixture.stem
        normal_arguments = [
            filename,
            "--output",
            "grade.html",
            "--json",
            "grade.json",
            "--quiet",
        ]
        normal = _run_report_case(
            console=console,
            environment=environment,
            case_root=fixture_case / "normal",
            fixture=fixture,
            arguments=normal_arguments,
            expected_exit=0,
            case_name=f"normal {filename}",
        )
        threshold = _run_report_case(
            console=console,
            environment=environment,
            case_root=fixture_case / "fail-below-a",
            fixture=fixture,
            arguments=[*normal_arguments, "--fail-below", "A"],
            expected_exit=expected_threshold_exit,
            case_name=f"--fail-below A {filename}",
        )
        fixture_results[filename] = {
            "normal_exit": normal["exit"],
            "report": normal["report"],
            "fail_below_a_exit": threshold["exit"],
            "fail_below_a_report": threshold["report"],
        }

    trend_dir = work_root / "trend-input"
    trend_dir.mkdir()
    _write_nontrivial_trend_inputs(fixture_root, trend_dir)
    trend_probe = (
        "import json,sys; from sdr_grader.rules.rubric import load_rubric; "
        "from sdr_grader.cli.main import BUNDLED_PACKS_DIR; "
        "from sdr_grader.trend.runner import build_trend_report; "
        "from sdr_grader.render.json_output import REPORT_SCHEMA_VERSION,report_to_dict; "
        "trend=build_trend_report(sys.argv[1],load_rubric(BUNDLED_PACKS_DIR/'strict')); "
        "print(json.dumps({'schema_version':REPORT_SCHEMA_VERSION,'instance_id':trend.instance_id,"
        "'platform':trend.platform,'points':[{'timestamp':p.timestamp.isoformat(),"
        "'report':report_to_dict(p.report)} for p in trend.points]},sort_keys=True))"
    )
    trend = _run(
        [str(python), "-c", trend_probe, str(trend_dir)],
        cwd=work_root,
        env=environment,
        capture=True,
    )
    if trend.returncode != 0:
        raise CompatibilityError(f"trend probe failed: {trend.stderr.strip()}")
    trend_payload = json.loads(trend.stdout)
    for point in trend_payload["points"]:
        point["report"] = _normalize_report(point["report"])
    trend_scores = [point["report"]["overall_pct"] for point in trend_payload["points"]]
    if len(trend_scores) != 2 or len(set(trend_scores)) != 2:
        raise CompatibilityError("trend probe did not exercise a nontrivial two-score series")
    results["trend"] = {"exit": trend.returncode, "report": trend_payload}
    return results


def _run_report_case(
    *,
    console: Path,
    environment: dict[str, str],
    case_root: Path,
    fixture: Path,
    arguments: list[str],
    expected_exit: int,
    case_name: str,
) -> dict[str, Any]:
    if not fixture.is_file():
        raise CompatibilityError(f"required compatibility fixture is missing: {fixture.name}")
    case_root.mkdir(parents=True)
    shutil.copyfile(fixture, case_root / fixture.name)
    result = _run(
        [str(console), *arguments],
        cwd=case_root,
        env=environment,
        capture=True,
    )
    if result.returncode != expected_exit:
        raise CompatibilityError(
            f"{case_name} exited {result.returncode}, expected {expected_exit}"
        )
    output = case_root / "grade.json"
    if not output.is_file() or not (case_root / "grade.html").is_file():
        raise CompatibilityError(f"{case_name} did not create HTML and JSON")
    payload = json.loads(output.read_text(encoding="utf-8"))
    required = {"schema_version", "overall_pct", "findings", "categories"}
    if not required.issubset(payload):
        raise CompatibilityError(f"{case_name} JSON is missing structured contract fields")
    return {
        "exit": result.returncode,
        "report": _normalize_report(payload),
    }


def _write_nontrivial_trend_inputs(fixture_root: Path, trend_dir: Path) -> None:
    try:
        clean = json.loads((fixture_root / "cja_snapshot_clean.json").read_text())
        messy = json.loads((fixture_root / "cja_snapshot_messy.json").read_text())
    except (OSError, json.JSONDecodeError) as exc:
        raise CompatibilityError("could not prepare current CJA trend fixtures") from exc
    clean["data_view"] = copy.deepcopy(messy["data_view"])
    for key in ("Data View ID", "Data View Name"):
        clean["metadata"][key] = messy["metadata"][key]
    (trend_dir / "snapshot_2026-01-01.json").write_text(
        json.dumps(clean, sort_keys=True),
        encoding="utf-8",
    )
    (trend_dir / "snapshot_2026-02-01.json").write_text(
        json.dumps(messy, sort_keys=True),
        encoding="utf-8",
    )


def verify_compatibility(repo_root: Path = ROOT, *, uv: str = "uv") -> None:
    repo_root = Path(repo_root).resolve()
    environment = _clean_environment()
    _verify_uv(uv, repo_root=repo_root, environment=environment)
    _fetch_and_verify_baseline(repo_root, environment)
    readme_arguments = _readme_arguments(repo_root)

    with tempfile.TemporaryDirectory(prefix="sdr-grader-compat-") as temporary:
        temp_root = Path(temporary).resolve()
        if temp_root.is_relative_to(repo_root):
            raise CompatibilityError("compatibility workspace must be outside the checkout")
        baseline_source = temp_root / "baseline-source"
        _extract_baseline(repo_root, baseline_source, environment)
        candidate_env = temp_root / "candidate-env"
        baseline_env = temp_root / "baseline-env"
        candidate_environment = _sync_environment(
            uv,
            source_root=repo_root,
            environment_root=candidate_env,
            base_environment=environment,
        )
        baseline_environment = _sync_environment(
            uv,
            source_root=baseline_source,
            environment_root=baseline_env,
            base_environment=environment,
        )
        fixture_root = repo_root / "tests" / "fixtures"
        candidate = _run_grades(
            environment_root=candidate_env,
            environment=candidate_environment,
            work_root=temp_root / "candidate-output",
            fixture_root=fixture_root,
            readme_arguments=readme_arguments,
        )
        baseline = _run_grades(
            environment_root=baseline_env,
            environment=baseline_environment,
            work_root=temp_root / "baseline-output",
            fixture_root=fixture_root,
            readme_arguments=readme_arguments,
        )
        policy = _load_policy_contract(fixture_root)
        policy_expected = _apply_policy_deltas(
            _expected_candidate_from_baseline(baseline), policy["public_deltas"]
        )
        expected_candidate = _apply_report_readability_layer(
            _apply_policy_deltas(
                _apply_default_aa_admin_contract(
                    policy_expected, _load_default_aa_admin_contract(fixture_root)
                ),
                _load_exact_percentage_contract(fixture_root)["public_deltas"],
            ),
            _load_report_readability_contract(fixture_root)["public_deltas"],
        )
        expected_candidate = _apply_policy_deltas(
            expected_candidate, _load_bundled_rule_text_contract(fixture_root)["public_deltas"]
        )
        expected_candidate = _apply_chart_label_layer(expected_candidate)
        expected_candidate = _apply_policy_deltas(
            expected_candidate,
            _load_missing_calc_evidence_contract(fixture_root)["public_deltas"],
        )
        retired = _load_retired_rule_contract(fixture_root)
        expected_candidate = _apply_policy_deltas(
            _drop_retired_rule(expected_candidate, retired), retired["public_deltas"]
        )
        _require_equal(
            "public",
            candidate,
            expected_candidate,
            "public matrix differs beyond exact reference-policy deltas, the "
            "reviewed default-AA-admin layer, the exact-percentage layer, the "
            "report-readability layer, the bundled-rule-text layer, the "
            "missing-calc-evidence layer, the chart-label layer or the "
            "retired-tag-rule layer",
        )


# This gate is deliberately separate from the historical v1.2.2 transforms.
CORRECTNESS_BASELINE_TAG = "v1.2.9"
CORRECTNESS_BASELINE_COMMIT = "9687fcc66622d454cc121cd49daa319c0c01a939"


def _correctness_payload(value: Any) -> Any:
    """Normalize package identity and the validated additive timestamp source."""
    if isinstance(value, dict):
        if {"generated_at", "findings", "categories"}.issubset(value):
            value = _legacy_timestamp_fields(dict(value))
        return {k: "<package-version>" if k == "tool_version" else _correctness_payload(v)
                for k, v in value.items()}
    if isinstance(value, list):
        return [_correctness_payload(v) for v in value]
    return value


def _exact_json_equal(before: Any, after: Any) -> bool:
    """Compare decoded JSON without equating booleans, integers, and floats."""
    if type(before) is not type(after):
        return False
    if isinstance(before, dict):
        return before.keys() == after.keys() and all(
            _exact_json_equal(value, after[key]) for key, value in before.items()
        )
    if isinstance(before, list):
        return len(before) == len(after) and all(
            _exact_json_equal(a, b) for a, b in zip(before, after, strict=True)
        )
    return before == after


def _exact_deltas(before: Any, after: Any, path: str = "") -> list[dict[str, Any]]:
    if _exact_json_equal(before, after):
        return []
    if isinstance(before, dict) and isinstance(after, dict) and before.keys() == after.keys():
        return [delta for key in sorted(before) for delta in _exact_deltas(
            before[key], after[key], path + "/" + key.replace("~", "~0").replace("/", "~1"))]
    if isinstance(before, list) and isinstance(after, list) and len(before) == len(after):
        return [delta for i, (a, b) in enumerate(zip(before, after, strict=True))
                for delta in _exact_deltas(a, b, path + f"/{i}")]
    return [{"path": path, "before": before, "after": after}]


def _verify_correctness_case(name, baseline, candidate, contract):
    if not _exact_json_equal(baseline, contract["baseline"]):
        raise CompatibilityError(f"{name}: reviewed v1.2.9 baseline outcome drifted")
    if not _exact_json_equal(candidate, contract["candidate"]):
        raise CompatibilityError(f"{name}: candidate differs beyond exact approved deltas")
    if not _exact_json_equal(_exact_deltas(baseline, candidate), contract["deltas"]):
        raise CompatibilityError(f"{name}: recorded exact deltas do not match outcomes")


_TREND_PROBE = '''import json,sys
from sdr_grader.cli.main import BUNDLED_PACKS_DIR
from sdr_grader.rules.rubric import load_rubric
from sdr_grader.trend.runner import build_trend_report
from sdr_grader.render.json_output import report_to_dict
trend=build_trend_report('snapshots',load_rubric(BUNDLED_PACKS_DIR/sys.argv[1]))
print(json.dumps({'instance_id':trend.instance_id,'platform':trend.platform,'points':[
 {'timestamp':p.timestamp.isoformat(),'source':p.source,'report':report_to_dict(p.report)} for p in trend.points]},sort_keys=True))
'''


def _run_correctness_case(*, console, python, environment, case_root, fixture_root, case):
    """Run twice, preserving complete report or typed contextual error outcomes."""
    case_root.mkdir(parents=True)
    for filename, data in case.get("files", {}).items():
        path = case_root / filename
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data, sort_keys=True), encoding="utf-8")
    if "fixture" in case:
        shutil.copyfile(fixture_root / case["fixture"], case_root / "input.json")
    rubric_args = ["--pack", case.get("pack", "strict")]
    if "rubric" in case:
        # YAML is a superset of JSON; avoid importing candidate dependencies here.
        (case_root / "pack").mkdir()
        for filename, data in case["rubric"].items():
            (case_root / "pack" / filename).write_text(json.dumps(data), encoding="utf-8")
        rubric_args = ["--rubric", "pack"]
    trend = case.get("mode") == "trend"
    args = [str(console), case.get("input", "input.json"), *rubric_args,
            "--output", "grade.html", "--quiet", "--fail-below", "A"]
    args += ["--trend"] if trend else ["--json", "grade.json"]
    if case.get("mode") == "at":
        args += ["--at", "2026-04-25T00:00:00Z"]
    previous = None
    for _ in range(2):
        for filename in ("grade.html", "grade.json"):
            (case_root / filename).unlink(missing_ok=True)
        result = _run(args, cwd=case_root, env=environment, capture=True)
        files = {name: (case_root / name).read_bytes() for name in ("grade.html", "grade.json")
                 if (case_root / name).exists()}
        if result.returncode in (1, 3):
            if files:
                raise CompatibilityError(f"{case['name']}: error published success artifacts")
            prefix = "rubric error:" if result.returncode == 3 else "error:"
            diagnostic = result.stderr.strip()
            if not diagnostic.startswith(prefix) or "Traceback" in diagnostic:
                raise CompatibilityError(f"{case['name']}: untyped failure: {diagnostic}")
            outcome = {"kind": "rubric-error" if result.returncode == 3 else "invalid-input",
                       "exit": result.returncode, "diagnostic": diagnostic,
                       "html_present": False, "json_present": False}
        elif result.returncode in (0, 2):
            if "grade.html" not in files or (not trend and "grade.json" not in files):
                raise CompatibilityError(f"{case['name']}: success missing reports")
            if trend:
                probe = _run([str(python), "-c", _TREND_PROBE, case['pack']],
                             cwd=case_root, env=environment, capture=True)
                if probe.returncode:
                    raise CompatibilityError(f"{case['name']}: trend structure probe failed")
                payload = json.loads(probe.stdout)
            else:
                payload = json.loads(files["grade.json"])
                if not {"schema_version", "overall_pct", "findings", "categories"} <= payload.keys():
                    raise CompatibilityError(f"{case['name']}: missing report contract")
            outcome = {"kind": "report", "exit": result.returncode,
                       "report": _correctness_payload(payload), "html_present": True,
                       "json_present": not trend}
        else:
            raise CompatibilityError(f"{case['name']}: unexpected CLI exit {result.returncode}")
        observed = (outcome, files)
        if previous is not None and observed != previous:
            raise CompatibilityError(f"{case['name']}: repeated outputs are not deterministic")
        previous = observed
    return outcome


def _load_policy_contract(fixtures: Path) -> dict[str, Any]:
    contract = json.loads((fixtures / "reference_grading_policy/compatibility.json").read_text())
    if (contract["package_version"], contract["rubric_version"], contract["schema_version"]) != (
        "1.4.0", "2.1", 1
    ):
        raise CompatibilityError("reference-policy expectation identity differs")
    return contract


def _load_default_aa_admin_contract(fixtures: Path) -> dict[str, Any]:
    contract = json.loads(
        (fixtures / "default_aa_admin_compatibility/compatibility.json").read_text()
    )
    identity = (
        contract.get("package_version"),
        contract.get("rubric_version"),
        contract.get("prior_rubric_version"),
        contract.get("schema_version"),
    )
    if identity != ("1.5.1", "3.0", "2.1", 1):
        raise CompatibilityError("default-AA-admin expectation identity differs")
    return contract


def _apply_default_aa_admin_contract(original: Any, contract: dict[str, Any]) -> Any:
    """Apply the reviewed 2.1 -> 3.0 default-pack behavior contract."""
    expected = copy.deepcopy(original)
    old_version = contract["prior_rubric_version"]
    new_version = contract["rubric_version"]
    default_packs = set(contract["packs"])
    skipped = contract["absent_evidence"]["skipped"]
    methodology_copy = contract["methodology_copy"]

    def replace_once(text: str, before: str, after: str, label: str) -> str:
        if text.count(before) != 1:
            raise CompatibilityError(f"default-AA-admin {label} precondition differs")
        return text.replace(before, after, 1)

    def transform(value: Any) -> None:
        if isinstance(value, dict):
            rubric = value.get("rubric")
            adapter = value.get("adapter")
            methodology = value.get("methodology")
            if isinstance(methodology, dict):
                paragraphs = methodology.get("paragraphs")
                if isinstance(paragraphs, list):
                    matches = [index for index, paragraph in enumerate(paragraphs)
                               if isinstance(paragraph, str)
                               and methodology_copy["before"] in paragraph]
                    if matches != [0]:
                        raise CompatibilityError(
                            "default-AA-admin methodology copy precondition differs"
                        )
                    paragraphs[0] = replace_once(
                        paragraphs[0], methodology_copy["before"],
                        methodology_copy["after"], "methodology copy"
                    )
            if (
                isinstance(rubric, dict)
                and rubric.get("pack") in default_packs
                and rubric.get("version") == old_version
                and isinstance(adapter, dict)
            ):
                rubric["version"] = new_version
                old_marker = f"{rubric['pack']}@{old_version}"
                new_marker = f"{rubric['pack']}@{new_version}"
                if isinstance(methodology, dict):
                    paragraphs = methodology.get("paragraphs")
                    if isinstance(paragraphs, list):
                        methodology["paragraphs"] = [
                            replace_once(paragraph, old_marker, new_marker, "rubric copy")
                            if index == 0 and isinstance(paragraph, str) else paragraph
                            for index, paragraph in enumerate(paragraphs)
                        ]
                    if adapter.get("platform") == "AA":
                        if methodology.get("skipped") != []:
                            raise CompatibilityError(
                                "default-AA-admin skipped precondition differs"
                            )
                        methodology["skipped"] = copy.deepcopy(skipped)
                tldr = value.get("tldr_html")
                if isinstance(tldr, str):
                    value["tldr_html"] = replace_once(
                        tldr, old_marker, new_marker, "summary copy"
                    )
            for child in value.values():
                transform(child)
        elif isinstance(value, list):
            for child in value:
                transform(child)

    transform(expected)
    return expected


_PERCENTAGE = re.compile(r"(?<![\d.])\d+(?:\.\d)?%")


def _is_exact_percentage_change(before: Any, after: Any) -> bool:
    """True when two texts differ only in percentages shown with more precision."""
    if not isinstance(before, str) or not isinstance(after, str) or before == after:
        return False
    if _PERCENTAGE.sub("%", before) != _PERCENTAGE.sub("%", after):
        return False
    old_values = _PERCENTAGE.findall(before)
    new_values = _PERCENTAGE.findall(after)
    if len(old_values) != len(new_values):
        return False
    for old, new in zip(old_values, new_values, strict=True):
        if old == new:
            continue
        # The old text was a whole percent. The new text is the same share with
        # one decimal, so it lies within half a percent plus display rounding.
        if "." in old or abs(float(new[:-1]) - float(old[:-1])) > 0.55 + 1e-9:
            return False
    return True


def _verify_exact_percentage_contract(contract: dict[str, Any]) -> None:
    # No package version here: the layer is checked in before its release has one.
    identity = (contract.get("rubric_version"), contract.get("schema_version"))
    if identity != ("3.0", 1):
        raise CompatibilityError("exact-percentage expectation identity differs")
    groups = [contract["public_deltas"], *contract["correctness_cases"].values()]
    for deltas in groups:
        for delta in deltas:
            if not _is_exact_percentage_change(delta.get("before"), delta.get("after")):
                raise CompatibilityError(
                    "exact-percentage delta changes more than a percentage: "
                    f"{delta.get('path')}"
                )


def _load_exact_percentage_contract(fixtures: Path) -> dict[str, Any]:
    """Load the reviewed layer for whole-percent text that became exact."""
    contract = json.loads((fixtures / "exact_percentage_text/compatibility.json").read_text())
    _verify_exact_percentage_contract(contract)
    return contract


TOP_REMEDIATIONS = 5


def _require_equal(name: str, candidate: Any, expected: Any, message: str) -> None:
    """Fail unless the candidate is exactly the reviewed expectation."""
    if not _exact_json_equal(candidate, expected):
        raise CompatibilityError(message)


def _remediation_weight_order(entry: dict[str, Any]) -> tuple[int, str]:
    refs = entry.get("refs") or [""]
    return (-entry["priority_weight"], refs[0])


def _is_remediation_merge(before: Any, after: Any) -> bool:
    """True when `after` is `before` with same-text entries merged.

    The old list held one entry per rule, cut to the top five. The new list
    merges entries that give the same text: one entry names every rule, highest
    weight first, and carries the highest weight. The places this frees may be
    filled only by entries for rules the old list had cut off. Nothing else may
    change: no text, weight or ordering rule.
    """
    if not isinstance(before, list) or not isinstance(after, list):
        return False
    if not all(isinstance(e, dict) and set(e) == {"text", "refs", "priority_weight",
               "impact_pts"} for e in [*before, *after]):
        return False
    if any(len(e["refs"]) != 1 or e["impact_pts"] != e["priority_weight"] for e in before):
        return False
    if any(e["impact_pts"] != e["priority_weight"] or not e["refs"] for e in after):
        return False
    texts = [e["text"] for e in before]
    if len(set(texts)) == len(texts):
        return False  # nothing to merge: the layer may not record other change
    weight_by_ref = {e["refs"][0]: e["priority_weight"] for e in before}
    merged: dict[str, dict[str, Any]] = {}
    for entry in before:
        group = merged.setdefault(entry["text"], {"text": entry["text"], "refs": [],
                                                  "priority_weight": 0})
        group["refs"].append(entry["refs"][0])
        group["priority_weight"] = max(group["priority_weight"], entry["priority_weight"])
    after_by_text = {e["text"]: e for e in after}
    if len(after_by_text) != len(after) or len(after) > TOP_REMEDIATIONS:
        return False
    for text, group in merged.items():
        entry = after_by_text.get(text)
        if entry is None or entry["priority_weight"] != group["priority_weight"]:
            return False
        if not set(group["refs"]) <= set(entry["refs"]):
            return False
        known = [ref for ref in entry["refs"] if ref in weight_by_ref]
        if known != sorted(known, key=lambda ref: (-weight_by_ref[ref], ref)):
            return False
    added = [e for e in after if e["text"] not in merged]
    if any(ref in weight_by_ref for e in added for ref in e["refs"]):
        return False
    if len(added) > len(before) - len(merged):
        return False
    return after == sorted(after, key=_remediation_weight_order)


_GRADE_SCALE_SENTENCE = re.compile(
    r"Letter grades map from percentages using the pack's grade scale: "
    r"[^&<>]+&nbsp;\d+(?:\.\d+)?\+(?:, [^&<>]+&nbsp;\d+(?:\.\d+)?\+)*"
    r", [^&<>]+&nbsp;below&nbsp;\d+(?:\.\d+)?\."
)


def _is_grade_scale_insertion(before: Any, after: Any) -> bool:
    """True when the only change is the grade-scale sentence as paragraph two."""
    if not isinstance(before, list) or not isinstance(after, list) or not before:
        return False
    if len(after) != len(before) + 1 or not isinstance(after[1], str):
        return False
    return (
        _GRADE_SCALE_SENTENCE.fullmatch(after[1]) is not None
        and _exact_json_equal([after[0], *after[2:]], before)
    )


def _verify_report_readability_contract(contract: dict[str, Any]) -> None:
    # No package version here: the layer is checked in before its release has one.
    identity = (contract.get("rubric_version"), contract.get("schema_version"))
    if identity != ("3.0", 1):
        raise CompatibilityError("report-readability expectation identity differs")
    groups = [contract["public_deltas"], *contract["correctness_cases"].values()]
    for entries in groups:
        for entry in entries:
            path = entry.get("path")
            before, after = entry.get("before"), entry.get("after")
            if isinstance(path, str) and path.endswith("/remediations"):
                accepted = _is_remediation_merge(before, after)
            elif isinstance(path, str) and path.endswith("/methodology/paragraphs"):
                accepted = _is_grade_scale_insertion(before, after)
            else:
                raise CompatibilityError(
                    f"report-readability entry is not a reviewed list: {path}"
                )
            if not accepted:
                raise CompatibilityError(
                    f"report-readability entry changes more than reviewed: {path}"
                )


def _load_report_readability_contract(fixtures: Path) -> dict[str, Any]:
    """Load the reviewed layer for merged remediations and the grade-scale sentence."""
    contract = json.loads((fixtures / "report_readability/compatibility.json").read_text())
    _verify_report_readability_contract(contract)
    return contract


def _apply_report_readability_layer(original: Any, entries: list[dict[str, Any]]) -> Any:
    """Replace whole lists whose exact old value was reviewed."""
    expected = copy.deepcopy(original)
    seen: set[str] = set()
    for entry in entries:
        path = entry["path"]
        if path in seen:
            raise CompatibilityError(f"report-readability path repeats: {path}")
        seen.add(path)
        tokens = [token.replace("~1", "/").replace("~0", "~") for token in path[1:].split("/")]
        parent = expected
        try:
            for token in tokens[:-1]:
                parent = parent[int(token)] if isinstance(parent, list) else parent[token]
            if not _exact_json_equal(parent[tokens[-1]], entry["before"]):
                raise CompatibilityError(f"report-readability before value differs at {path}")
            parent[tokens[-1]] = copy.deepcopy(entry["after"])
        except (KeyError, IndexError, TypeError, ValueError) as exc:
            raise CompatibilityError(
                f"report-readability pointer does not identify an existing value: {path}"
            ) from exc
    return expected


_PLACEHOLDER_FIX = "Same as strict."


def _is_placeholder_list_replacement(before: Any, after: Any) -> bool:
    """True when `after` is `before` with the placeholder entry split into real fixes.

    Every other entry stays as it was. The new entries may name only rules of
    the placeholder entry, may not weigh more than it did, and keep the order.
    """
    if not isinstance(before, list) or not isinstance(after, list):
        return False
    if not all(isinstance(e, dict) and set(e) == {"text", "refs", "priority_weight",
               "impact_pts"} for e in [*before, *after]):
        return False
    hidden = [e for e in before if e["text"] == _PLACEHOLDER_FIX]
    kept = [e for e in before if e["text"] != _PLACEHOLDER_FIX]
    if len(hidden) != 1 or len(after) > TOP_REMEDIATIONS:
        return False
    if any(entry not in after for entry in kept):
        return False
    added = [e for e in after if e not in kept]
    if not added or len({e["text"] for e in after}) != len(after):
        return False
    for entry in added:
        if not entry["text"] or entry["text"] == _PLACEHOLDER_FIX or not entry["refs"]:
            return False
        if not set(entry["refs"]) <= set(hidden[0]["refs"]):
            return False
        if entry["impact_pts"] != entry["priority_weight"]:
            return False
    if max(e["priority_weight"] for e in added) != hidden[0]["priority_weight"]:
        return False
    return after == sorted(after, key=_remediation_weight_order)


def _is_bundled_rule_text_change(path: Any, before: Any, after: Any) -> bool:
    """True for a real fix in place of the placeholder, or for the AA platform noun."""
    if not isinstance(path, str):
        return False
    if path.endswith("/remediations"):
        return _is_placeholder_list_replacement(before, after)
    if not isinstance(before, str) or not isinstance(after, str) or not after:
        return False
    if re.search(r"/findings/\d+/body/\d+/body_html$|/remediations/\d+/text$", path):
        return before == _PLACEHOLDER_FIX != after
    if re.search(r"/findings/\d+/(?:title|body/\d+/html)$", path):
        return before != after == before.replace("data view", "report suite")
    return False


def _verify_bundled_rule_text_contract(contract: dict[str, Any]) -> None:
    identity = (contract.get("rubric_version"), contract.get("schema_version"))
    if identity != ("3.0", 1):
        raise CompatibilityError("bundled-rule-text expectation identity differs")
    for deltas in [contract["public_deltas"], *contract["correctness_cases"].values()]:
        for delta in deltas:
            if not _is_bundled_rule_text_change(
                delta.get("path"), delta.get("before"), delta.get("after")
            ):
                raise CompatibilityError(
                    f"bundled-rule-text delta changes more than reviewed: {delta.get('path')}"
                )


def _load_bundled_rule_text_contract(fixtures: Path) -> dict[str, Any]:
    """Load the reviewed layer for real `pragmatic` fixes and the AA platform noun."""
    contract = json.loads((fixtures / "bundled_rule_text/compatibility.json").read_text())
    _verify_bundled_rule_text_contract(contract)
    return contract


_MISSING_COMPLEXITY = {
    "ids": ["CALC-003"],
    "reason": "Not assessed: the export has no complexity score of any calculated metric.",
}
_OVERALL_SCORE = re.compile(r"(?<=</strong> \()\d+(?=%\)\. The grader evaluated )")
_SCORED_RULES = re.compile(r"(?<=This assessment scores )\d+(?= rules)")


def _is_missing_calc_evidence_change(path: Any, before: Any, after: Any) -> bool:
    """True for the skipped rule and for what follows from it in a report."""
    if not isinstance(path, str):
        return False
    if path.endswith("/methodology/skipped"):
        return isinstance(before, list) and after == [_MISSING_COMPLEXITY, *before]
    if path.endswith("/methodology/paragraphs/0"):
        if not isinstance(before, str) or not isinstance(after, str):
            return False
        counts = [_SCORED_RULES.findall(text) for text in (before, after)]
        return (
            [len(one) for one in counts] == [1, 1]
            and int(counts[0][0]) - int(counts[1][0]) == 1
            and _SCORED_RULES.sub("N", before) == _SCORED_RULES.sub("N", after)
        )
    if path.endswith("/categories/3/pct"):
        return type(before) is type(after) is int and 0 < before - after <= 5
    if path.endswith("/categories/3/grade"):
        return (before, after) in (("C+", "C"), ("C−", "D+"))
    if path.endswith("/report/overall_pct"):
        return type(before) is type(after) is int and before - after == 1
    if path.endswith("/report/tldr_html"):
        # Only the overall score in the first sentence, and not the letter.
        return (
            isinstance(before, str)
            and isinstance(after, str)
            and before != after
            and _OVERALL_SCORE.sub("N", before) == _OVERALL_SCORE.sub("N", after)
        )
    return False


def _verify_missing_calc_evidence_contract(contract: dict[str, Any]) -> None:
    if (contract.get("rubric_version"), contract.get("schema_version")) != ("3.0", 1):
        raise CompatibilityError("missing-calc-evidence expectation identity differs")
    changes = [(delta.get("path"), delta) for delta in contract["public_deltas"]]
    for name, deltas in contract["correctness_cases"].items():
        prefix = "/fixtures/aa_" if name.startswith("aa-") else f"/{name}"
        changes += [(f"{prefix}{delta.get('path')}", delta) for delta in deltas]
    for path, delta in changes:
        if not str(path).startswith("/fixtures/aa_") or not _is_missing_calc_evidence_change(
            path, delta.get("before"), delta.get("after")
        ):
            raise CompatibilityError(
                f"missing-calc-evidence delta changes more than reviewed: {path}"
            )


def _load_missing_calc_evidence_contract(fixtures: Path) -> dict[str, Any]:
    """Load the reviewed layer for AA rules whose evidence no export has."""
    path = fixtures / "aa_calculated_metric_evidence/compatibility.json"
    contract = json.loads(path.read_text(encoding="utf-8"))
    _verify_missing_calc_evidence_contract(contract)
    return contract


def _apply_policy_deltas(original: Any, deltas: list[dict[str, Any]]) -> Any:
    """Apply exact reviewed pointer changes without normalizing candidate behavior."""
    expected = copy.deepcopy(original)
    for delta in deltas:
        path = delta["path"]
        if path == "":
            if not _exact_json_equal(expected, delta["before"]):
                raise CompatibilityError("policy root before value differs")
            expected = copy.deepcopy(delta["after"])
            continue
        if not isinstance(path, str) or not path.startswith("/"):
            raise CompatibilityError("policy delta has an invalid JSON pointer")
        tokens = [token.replace("~1", "/").replace("~0", "~") for token in path[1:].split("/")]
        parent = expected
        try:
            for token in tokens[:-1]:
                parent = parent[int(token)] if isinstance(parent, list) else parent[token]
            key = int(tokens[-1]) if isinstance(parent, list) else tokens[-1]
            if not _exact_json_equal(parent[key], delta["before"]):
                raise CompatibilityError(f"policy before value differs at {path}")
            parent[key] = copy.deepcopy(delta["after"])
        except (KeyError, IndexError, TypeError, ValueError) as exc:
            raise CompatibilityError(f"policy pointer does not identify an existing value: {path}") from exc
    if not _exact_json_equal(_exact_deltas(original, expected), deltas):
        raise CompatibilityError("policy deltas are not the exact canonical change list")
    return expected


def _apply_nothing_graded_gate(expected: dict[str, Any]) -> dict[str, Any]:
    """`--fail-below` also fails when the graded snapshot holds no components.

    Every case runs with that option. The exit code is the only value that changes,
    and only from 0 to 2; the report must still match exactly.
    """
    report = expected.get("report")
    if expected["exit"] != 0 or not isinstance(report, dict):
        return expected
    graded = report["points"][-1]["report"] if "points" in report else report
    if graded["components_evaluated"] != 0:
        return expected
    return {**expected, "exit": 2}


_RETIRED_RULE = "GOV-005"
_FIRED_RULES = re.compile(r"(?<=; )\d+(?= fired against this snapshot)")


def _drop_retired_rule(original: Any, contract: dict[str, Any]) -> Any:
    """Apply what follows by rule from the removal of GOV-005 in pack 3.1.

    The version, the finding and the counts of rules change in a known way. The
    scores and the list of remediations are recorded values in the contract.
    """
    old, new = contract["prior_rubric_version"], contract["rubric_version"]
    expected = copy.deepcopy(original)

    def less_one(pattern: re.Pattern[str], text: str) -> str:
        if len(pattern.findall(text)) != 1:
            raise CompatibilityError("retired-tag-rule methodology precondition differs")
        return pattern.sub(lambda match: str(int(match.group()) - 1), text)

    def transform(value: Any) -> None:
        children = value.values() if isinstance(value, dict) else value
        if not isinstance(value, (dict, list)):
            return
        for child in children:
            transform(child)
        rubric = value.get("rubric") if isinstance(value, dict) else None
        if not isinstance(rubric, dict) or rubric.get("version") != old:
            return
        if rubric.get("pack") not in ("strict", "pragmatic"):
            return
        rubric["version"] = new
        marker = f"{rubric['pack']}@"
        value["tldr_html"] = value["tldr_html"].replace(marker + old, marker + new)
        kept = [finding for finding in value["findings"] if finding["id"] != _RETIRED_RULE]
        paragraphs = value["methodology"]["paragraphs"]
        if isinstance(paragraphs, list):  # the public matrix does not compare this text
            text = less_one(_SCORED_RULES, paragraphs[0].replace(marker + old, marker + new))
            fired = len(kept) != len(value["findings"])
            paragraphs[0] = less_one(_FIRED_RULES, text) if fired else text
        value["findings"] = kept

    transform(expected)
    return expected


def _is_retired_rule_change(path: Any, before: Any, after: Any) -> bool:
    """True for a score that the governance category moves, or for the next remediation."""
    if not isinstance(path, str):
        return False
    if path.endswith("/categories/5/pct"):
        return type(before) is type(after) is int and 0 <= after <= 100
    if path.endswith(("/categories/5/grade", "/report/grade")):
        return isinstance(before, str) and isinstance(after, str) and before != after
    if path.endswith("/overall_pct"):
        return type(before) is type(after) is int and 0 < abs(before - after) <= 5
    if path.endswith("/tldr_html"):
        return (
            isinstance(before, str)
            and isinstance(after, str)
            and _without_scores(before) == _without_scores(after)
        )
    if path.endswith("/remediations"):
        return _is_remediation_list_without_retired_rule(before, after)
    return False


def _without_scores(text: str) -> str:
    text = re.sub(r"graded <strong>[^<]+</strong> \(\d+%\)", "graded", text)
    return re.sub(
        r"governance posture</strong> \(\d+%\); \d of \d rules", "governance posture", text
    )


def _is_remediation_list_without_retired_rule(before: Any, after: Any) -> bool:
    """The entry of the retired rule is gone, and the next one can take the last place."""
    if not isinstance(before, list) or not isinstance(after, list):
        return False
    if any(_RETIRED_RULE in entry["refs"] for entry in after):
        return False
    kept = [entry for entry in before if _RETIRED_RULE not in entry["refs"]]
    return (
        len(before) == len(kept) + 1
        and after[: len(kept)] == kept
        and len(kept) <= len(after) <= TOP_REMEDIATIONS
    )


def _load_retired_rule_contract(fixtures: Path) -> dict[str, Any]:
    """Load the reviewed layer for pack 3.1, which no longer has GOV-005."""
    path = fixtures / "retired_tag_rule/compatibility.json"
    contract = json.loads(path.read_text(encoding="utf-8"))
    _verify_retired_rule_contract(contract)
    return contract


def _verify_retired_rule_contract(contract: dict[str, Any]) -> None:
    keys = ("rubric_version", "prior_rubric_version", "schema_version")
    if tuple(contract.get(key) for key in keys) != ("3.1", "3.0", 1):
        raise CompatibilityError("retired-tag-rule expectation identity differs")
    for deltas in [contract["public_deltas"], *contract["correctness_cases"].values()]:
        for delta in deltas:
            change = (delta.get("path"), delta.get("before"), delta.get("after"))
            if not _is_retired_rule_change(*change):
                raise CompatibilityError(
                    f"retired-tag-rule delta changes more than reviewed: {change[0]}"
                )


_CENTERED_LABEL = 'text-anchor="middle" fill="#1a1a1a">you · 100<'


def _apply_chart_label_layer(expected: dict[str, Any]) -> dict[str, Any]:
    """The label of a score of 100 ends at the edge of the chart, which cut it off before."""
    expected = copy.deepcopy(expected)
    chart = expected["bundled"]["report"]["distribution"]["charts"][0]
    if chart["svg"].count(_CENTERED_LABEL) != 1:
        raise CompatibilityError("chart label before value differs")
    label = _CENTERED_LABEL.replace('"middle"', '"end"')
    chart["svg"] = chart["svg"].replace(_CENTERED_LABEL, label)
    return expected


def _verify_policy_correctness_case(name, baseline, candidate, legacy_contract, policy_deltas):
    # Verify the immutable historical contract before applying the separate policy layer.
    _verify_correctness_case(name, baseline, legacy_contract["candidate"], legacy_contract)
    expected = _apply_policy_deltas(legacy_contract["candidate"], policy_deltas)
    if not _exact_json_equal(candidate, expected):
        raise CompatibilityError(f"{name}: candidate differs beyond exact reference-policy deltas")


def _run_correctness_matrix(*, environment_root, environment, work_root, fixture_root):
    console, python = _environment_paths(environment_root)
    cases = json.loads((fixture_root / "correctness_1_3/cases.json").read_text())

    def run(case):
        return _run_correctness_case(
            console=console, python=python, environment=environment,
            case_root=work_root / case["name"], fixture_root=fixture_root, case=case)

    # Each case owns its directory and subprocesses, so cases run concurrently;
    # map() keeps contract order and re-raises the first failing case.
    with ThreadPoolExecutor(max_workers=os.cpu_count() or 1) as executor:
        return {case["name"]: outcome for case, outcome in zip(cases, executor.map(run, cases), strict=True)}


def _verify_default_aa_admin_full_evidence(
    *, console: Path, environment: dict[str, str], work_root: Path,
    fixture_root: Path, contract: dict[str, Any]
) -> None:
    """Prove the four newly defaulted rules score complete AA admin evidence."""
    work_root.mkdir(parents=True)
    snapshot = fixture_root / "aa_admin/snapshot.json"
    evidence = json.loads((fixture_root / "aa_admin/evidence.json").read_text())
    evidence["expectations"]["evars"][0].update(
        allocation="linear", expiration_days=90, binding_events=[]
    )
    evidence["expectations"]["events"][0].update(
        event_type="currency", serialization="always"
    )
    evidence_path = work_root / "evidence.json"
    evidence_path.write_text(json.dumps(evidence, sort_keys=True), encoding="utf-8")
    for pack in contract["packs"]:
        case_root = work_root / pack
        case_root.mkdir()
        shutil.copyfile(snapshot, case_root / "snapshot.json")
        pack_arguments = [] if pack == "strict" else ["--pack", pack]
        result = _run(
            [str(console), "snapshot.json", *pack_arguments, "--extra-input",
             f"aa_admin={evidence_path}", "--output", "grade.html", "--json",
             "grade.json", "--quiet"],
            cwd=case_root, env=environment, capture=True,
        )
        if result.returncode != 0:
            raise CompatibilityError(f"{pack}: full AA admin evidence probe failed")
        report = json.loads((case_root / "grade.json").read_text())
        finding_ids = [finding["id"] for finding in report["findings"]
                       if finding["id"].startswith("AA-")]
        expected_ids = contract["full_evidence"]["expected_finding_ids"]
        if set(finding_ids) != set(expected_ids) or len(finding_ids) != len(expected_ids):
            raise CompatibilityError(f"{pack}: full AA admin evidence did not score all rules")
        reviewed = contract["full_evidence"]["expected_scores"][pack]
        categories = {category["name"]: category["pct"] for category in report["categories"]}
        actual_scores = {
            "overall_pct": report["overall_pct"],
            "schema_hygiene_pct": categories.get("schema hygiene"),
            "attribution_coverage_pct": categories.get("attribution coverage"),
        }
        if actual_scores != reviewed:
            raise CompatibilityError(f"{pack}: full AA admin evidence scores differ")
        if report["methodology"]["skipped"]:
            raise CompatibilityError(f"{pack}: full AA admin evidence was not fully assessed")


def verify_correctness_compatibility(repo_root: Path = ROOT, *, uv: str = "uv") -> None:
    repo_root = Path(repo_root).resolve()
    environment = _clean_environment()
    _verify_uv(uv, repo_root=repo_root, environment=environment)
    _fetch_and_verify_baseline(repo_root, environment, tag=CORRECTNESS_BASELINE_TAG,
                               commit=CORRECTNESS_BASELINE_COMMIT)
    fixtures = repo_root / "tests/fixtures"
    expected = json.loads((fixtures / "correctness_1_3/expectations.json").read_text())
    policy = _load_policy_contract(fixtures)
    default_aa_admin = _load_default_aa_admin_contract(fixtures)
    exact_percentage = _load_exact_percentage_contract(fixtures)
    report_readability = _load_report_readability_contract(fixtures)
    rule_text = _load_bundled_rule_text_contract(fixtures)
    calc_evidence = _load_missing_calc_evidence_contract(fixtures)
    retired = _load_retired_rule_contract(fixtures)
    for pack, score in retired["full_evidence_overall_pct"].items():
        # Without GOV-005 the governance category moves the overall score.
        default_aa_admin["full_evidence"]["expected_scores"][pack]["overall_pct"] = score
    if expected["baseline_commit"] != CORRECTNESS_BASELINE_COMMIT:
        raise CompatibilityError("correctness expectation baseline identity differs")
    with tempfile.TemporaryDirectory(prefix="sdr-grader-correctness-") as temporary:
        temp = Path(temporary).resolve()
        if temp.is_relative_to(repo_root):
            raise CompatibilityError("correctness workspace must be outside the checkout")
        baseline_source = temp / "baseline-source"
        _extract_baseline(repo_root, baseline_source, environment, commit=CORRECTNESS_BASELINE_COMMIT)
        outcomes = []
        for label, source in [("baseline", baseline_source), ("candidate", repo_root)]:
            env_root = temp / f"{label}-env"
            env = _sync_environment(uv, source_root=source, environment_root=env_root,
                                    base_environment=environment)
            _, python = _environment_paths(env_root)
            origin = _checked_output(
                [str(python), "-c", "import sdr_grader; print(sdr_grader.__file__)"],
                cwd=temp, env=env)
            if not Path(origin).resolve().is_relative_to(env_root.resolve()):
                raise CompatibilityError(f"{label}: correctness import escaped installed environment")
            outcomes.append(_run_correctness_matrix(environment_root=env_root, environment=env,
                             work_root=temp / label, fixture_root=fixtures))
            if label == "candidate":
                console, _ = _environment_paths(env_root)
                _verify_default_aa_admin_full_evidence(
                    console=console, environment=env,
                    work_root=temp / "candidate-aa-admin-full-evidence",
                    fixture_root=fixtures, contract=default_aa_admin,
                )
        baseline, candidate = outcomes
        if baseline.keys() != expected["cases"].keys() or candidate.keys() != baseline.keys():
            raise CompatibilityError("correctness case matrix differs from reviewed contract")
        if policy["correctness_cases"].keys() != baseline.keys():
            raise CompatibilityError("reference-policy case matrix differs")
        if exact_percentage["correctness_cases"].keys() != baseline.keys():
            raise CompatibilityError("exact-percentage case matrix differs")
        if report_readability["correctness_cases"].keys() != baseline.keys():
            raise CompatibilityError("report-readability case matrix differs")
        if rule_text["correctness_cases"].keys() != baseline.keys():
            raise CompatibilityError("bundled-rule-text case matrix differs")
        if calc_evidence["correctness_cases"].keys() != baseline.keys():
            raise CompatibilityError("missing-calc-evidence case matrix differs")
        if retired["correctness_cases"].keys() != baseline.keys():
            raise CompatibilityError("retired-tag-rule case matrix differs")
        for name in baseline:
            legacy = expected["cases"][name]
            _verify_correctness_case(name, baseline[name], legacy["candidate"], legacy)
            policy_expected = _apply_policy_deltas(
                legacy["candidate"], policy["correctness_cases"][name]
            )
            current_expected = _apply_report_readability_layer(
                _apply_policy_deltas(
                    _apply_default_aa_admin_contract(policy_expected, default_aa_admin),
                    exact_percentage["correctness_cases"][name],
                ),
                report_readability["correctness_cases"][name],
            )
            current_expected = _apply_policy_deltas(
                current_expected, rule_text["correctness_cases"][name]
            )
            current_expected = _apply_policy_deltas(
                _apply_nothing_graded_gate(current_expected),
                calc_evidence["correctness_cases"][name],
            )
            current_expected = _apply_policy_deltas(
                _drop_retired_rule(current_expected, retired),
                retired["correctness_cases"][name],
            )
            _require_equal(
                name,
                candidate[name],
                current_expected,
                f"{name}: candidate differs beyond exact default-AA-admin, "
                "exact-percentage, report-readability, bundled-rule-text, empty-gate, "
                "missing-calc-evidence or retired-tag-rule deltas",
            )
    print(f"v1.2.9 correctness compatibility verified: {len(baseline)} exact outcomes; "
          "all five corrections, both platforms/packs, custom packs, typed errors, "
          "threshold exits and repeated report determinism")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo-root", type=Path, default=ROOT)
    parser.add_argument("--uv", default="uv")
    args = parser.parse_args(argv)
    try:
        verify_compatibility(args.repo_root, uv=args.uv)
        verify_correctness_compatibility(args.repo_root, uv=args.uv)
    except (CompatibilityError, OSError, json.JSONDecodeError) as exc:
        print(f"compatibility verification failed: {exc}", file=sys.stderr)
        return 1
    print(
        "v1.2.2 compatibility verified: approved reference, exact copy, "
        "and public component-count corrections match; "
        "scores, categories, exits, trend structure, schema, and other findings are unchanged"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
