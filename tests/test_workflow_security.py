from __future__ import annotations

import os
import re
import shutil
import subprocess
import tomllib
from pathlib import Path

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent
WORKFLOWS = REPO_ROOT / ".github" / "workflows"
ACTIONS = REPO_ROOT / ".github" / "actions"
FULL_SHA_USE = re.compile(
    r"^\s*(?:-\s+)?uses:\s+[^@\s]+@[0-9a-f]{40}(?:\s+#\s+.+)?$",
    re.MULTILINE,
)
ANY_USE = re.compile(
    r"^\s*(?:-\s+)?uses:\s+\S+@\S+.*$",
    re.MULTILINE,
)


def _workflow_text(name: str) -> str:
    return (WORKFLOWS / name).read_text(encoding="utf-8")


def _action_text(name: str) -> str:
    return (ACTIONS / name / "action.yml").read_text(encoding="utf-8")


def test_soak_completion_retains_exact_comment_before_disabling(tmp_path):
    if not shutil.which("jq") or not shutil.which("bash"):
        pytest.skip("workflow shell regression requires bash and jq")
    workflow = yaml.safe_load(_workflow_text("release-soak.yml"))
    step = next(
        step
        for job in workflow["jobs"].values()
        for step in job.get("steps", [])
        if step.get("name") == "Retain durable full evidence and stop monitor"
    )
    config = tmp_path / ".github/release-soak/candidate.json"
    config.parent.mkdir(parents=True)
    config.write_text('{"issue_number": 1}')
    (tmp_path / "soak-complete.md").write_text('Evidence "quoted"\n```json\n{}\n```\n')
    # Emulate GitHub's JSON response without making network requests.
    fake_gh = r"""
    gh() {
      if [[ "$*" == *"--method PUT"* ]]; then
        touch "$RUNNER_TEMP/disabled"
        return
      fi
      while [[ $# -gt 0 ]]; do
        case "$1" in
          --input) cat "$2"; return ;;
          --raw-field) jq -n --arg body "${2#body=}" '{body: $body}'; return ;;
        esac
        shift
      done
      return 1
    }
    """
    completed = subprocess.run(
        ["bash", "-c", fake_gh + step["run"]],
        cwd=tmp_path,
        env={**os.environ, "RUNNER_TEMP": str(tmp_path), "GITHUB_REPOSITORY": "owner/repo"},
        capture_output=True,
        text=True,
    )
    assert completed.returncode == 0, completed.stderr
    assert (tmp_path / "disabled").exists()


def test_every_workflow_action_is_pinned_and_checkout_drops_credentials():
    workflows = sorted(WORKFLOWS.glob("*.yml"))
    assert workflows

    for path in workflows:
        text = path.read_text(encoding="utf-8")
        uses = ANY_USE.findall(text)
        assert uses, f"{path.name} has no auditable action identity"
        assert all(FULL_SHA_USE.fullmatch(line) for line in uses), (
            f"{path.name} contains a mutable action reference: {uses}"
        )
        lines = text.splitlines()
        for index, line in enumerate(lines):
            if "uses: actions/checkout@" not in line:
                continue
            block = "\n".join(lines[index : index + 8])
            assert "persist-credentials: false" in block, (
                f"{path.name} checkout persists repository credentials"
            )


def test_every_setup_uv_step_pins_the_uv_version():
    """The Dependabot standard asks every workflow to pin the uv that setup-uv installs."""
    found = 0
    for path in sorted(WORKFLOWS.glob("*.yml")):
        workflow = yaml.safe_load(path.read_text(encoding="utf-8"))
        for job_name, job in workflow["jobs"].items():
            for step in job.get("steps", []):
                if str(step.get("uses", "")).startswith("astral-sh/setup-uv@"):
                    found += 1
                    assert str(step.get("with", {}).get("version")) == "0.13.6", (
                        f"{path.name} job {job_name} does not pin uv"
                    )
    assert found


def test_every_composite_action_dependency_is_pinned():
    actions = sorted(ACTIONS.glob("*/action.yml"))
    assert actions

    for path in actions:
        text = path.read_text(encoding="utf-8")
        uses = ANY_USE.findall(text)
        assert uses, f"{path.parent.name} has no auditable action dependency"
        assert all(FULL_SHA_USE.fullmatch(line) for line in uses), (
            f"{path.parent.name} contains a mutable action reference: {uses}"
        )


def test_pr_workflows_have_read_only_defaults_and_stable_check_names():
    required_checks = {
        "lint.yml": "name: Lint",
        "test.yml": "name: Tests / Python ${{ matrix.python-version }}",
        "version-sync.yml": "name: Version identity",
        "commit-identity.yml": "name: Commit identity",
        "dependency-review.yml": "name: Dependency review",
        "codeql.yml": "name: CodeQL / Python",
    }
    for filename, check_name in required_checks.items():
        text = _workflow_text(filename)
        assert "pull_request:" in text
        assert re.search(
            r"^permissions:\n\s+contents:\s+read$",
            text,
            re.MULTILINE,
        )
        assert check_name in text


REQUIRED_CHECKS = [
    "Lint",
    "Tests / Python 3.11",
    "Tests / Python 3.12",
    "Tests / Python 3.13",
    "Tests / Python 3.14",
    "Examples drift",
    "Version identity",
    "Dependency review",
    "CodeQL / Python",
    "Public README and installed wheel",
    "actionlint",
    "lockfile",
    "dependabot-policy",
]
TRUSTED_TOOLS = ["ruff", "pytest", "pytest-cov", "pytest-xdist", "hypothesis"]


def _pr_workflows() -> dict[str, dict]:
    found = {}
    for path in WORKFLOWS.glob("*.yml"):
        workflow = yaml.load(path.read_text(encoding="utf-8"), Loader=yaml.BaseLoader)
        if "pull_request" in workflow.get("on", {}):
            found[workflow["name"]] = workflow
    return found


def _check_names(job_key: str, job: dict) -> list[str]:
    name = job.get("name", job_key)
    if "${{ matrix.python-version }}" not in name:
        return [name]
    versions = job["strategy"]["matrix"]["python-version"]
    if isinstance(versions, str):  # BaseLoader keeps a flow list as text
        versions = re.findall(r"[\d.]+", versions)
    return [name.replace("${{ matrix.python-version }}", v) for v in versions]


def test_auto_merge_retries_subscribe_to_the_workflows_of_the_required_checks():
    # GitHub matches workflow_run subscriptions against display names, including
    # case. The merge job must run again when any workflow that produces a
    # required check finishes, and only then.
    producers = {}
    for workflow_name, workflow in _pr_workflows().items():
        for key, job in workflow["jobs"].items():
            for check in _check_names(key, job):
                if check in REQUIRED_CHECKS:
                    producers.setdefault(check, set()).add(workflow_name)
    assert sorted(producers) == sorted(REQUIRED_CHECKS)
    expected = {name for names in producers.values() for name in names}
    auto_merge = yaml.load(_workflow_text("dependabot-auto-merge.yml"), Loader=yaml.BaseLoader)
    subscriptions = auto_merge["on"]["workflow_run"]["workflows"]
    assert len(subscriptions) == len(set(subscriptions))
    assert set(subscriptions) == expected
    assert "dependabot-policy" in subscriptions


def _args(text: str, flag: str) -> list[str]:
    return re.findall(rf'^\s+--{flag} "([^"]+)"', text, re.MULTILINE)


def test_dependabot_workflows_follow_the_standard():
    policy = _workflow_text("dependabot-policy.yml")
    merge = _workflow_text("dependabot-auto-merge.yml")
    parsed = yaml.load(merge, Loader=yaml.BaseLoader)
    job = parsed["jobs"]["review-and-merge"]
    # Concurrency sits on the job, so a run for another workflow cannot cancel it.
    assert "concurrency" not in parsed
    assert job["concurrency"]["cancel-in-progress"] == "false"
    assert parsed["on"]["workflow_run"]["types"] == ["completed"]
    assert parsed["on"]["workflow_run"]["branches"] == ["dependabot/uv/**"]
    for part in (
        "github.event.workflow_run.event == 'pull_request'",
        "github.event.workflow_run.conclusion == 'success'",
        "startsWith(github.event.workflow_run.head_branch, 'dependabot/uv/')",
        "github.event.workflow_run.head_repository.full_name == github.repository",
    ):
        assert part in job["if"]
    assert job["permissions"] == {
        "contents": "write",
        "pull-requests": "write",
        "checks": "read",
        "actions": "read",
    }
    assert "ref: main" in merge
    assert "ref: ${{ github.event.pull_request.base.sha }}" in policy
    policy_parsed = yaml.load(policy, Loader=yaml.BaseLoader)
    assert policy_parsed["permissions"] == {"contents": "read", "pull-requests": "read"}
    for text in (policy, merge):
        assert "--approve" not in text and "gh pr review" not in text
        assert "version: 0.13.6" in text
        assert text.count("persist-credentials: false") == 1
        assert text.count("enable-cache: false") == 1
        assert _args(text, "package") == ["sdr-grader"]
        assert _args(text, "trusted") == TRUSTED_TOOLS
        assert _args(text, "required-check") == REQUIRED_CHECKS
    assert "--apply" in merge and "--apply" not in policy
    config = yaml.safe_load((REPO_ROOT / ".github" / "dependabot.yml").read_text(encoding="utf-8"))
    uv = next(u for u in config["updates"] if u["package-ecosystem"] == "uv")
    assert uv["groups"]["dev-minor-and-patch"]["patterns"] == TRUSTED_TOOLS


def test_dependabot_config_follows_the_standard():
    config = yaml.safe_load((REPO_ROOT / ".github" / "dependabot.yml").read_text(encoding="utf-8"))
    by_name = {u["package-ecosystem"]: u for u in config["updates"]}
    assert set(by_name) == {"uv", "github-actions", "docker", "pip"}
    days = {"uv": "monday", "github-actions": "wednesday", "docker": "friday", "pip": "friday"}
    cooldown = {"uv": 4, "github-actions": 7, "docker": 7, "pip": 4}
    prefix = {"uv": "build", "github-actions": "ci", "docker": "ci", "pip": "build"}
    for name, update in by_name.items():
        assert update["schedule"] == {"interval": "weekly", "day": days[name]}
        if name in cooldown:
            assert update["cooldown"] == {"default-days": cooldown[name]}
            assert update["commit-message"]["prefix"] == prefix[name]
    uv = by_name["uv"]
    assert list(uv["groups"]) == ["dev-minor-and-patch", "runtime-minor-and-patch"]
    assert uv["groups"]["dev-minor-and-patch"]["patterns"] == [
        "ruff",
        "pytest",
        "pytest-cov",
        "pytest-xdist",
        "hypothesis",
    ]
    assert uv["groups"]["runtime-minor-and-patch"]["patterns"] == ["*"]
    actions = by_name["github-actions"]["groups"]["actions-minor-and-patch"]
    assert actions == {"patterns": ["*"], "update-types": ["minor", "patch"]}


def test_release_workflow_is_tag_only_build_once_and_authority_isolated():
    text = _workflow_text("release.yml")
    assert "pull_request:" not in text
    assert "branches:" not in text
    assert "tags:" in text
    assert text.count("id-token: write") == 2
    assert "PYPI_API_TOKEN" not in text
    assert "password:" not in text.lower()
    assert "uv build --no-sources --no-build-isolation --clear --no-create-gitignore" in text
    assert "scripts/verify_release_artifacts.py" in text
    assert "draft: true" in text
    assert (
        "name: ${{ github.event_name == 'workflow_dispatch' && 'release-verifier-harness' || 'pypi' }}"
        in text
    )
    assert (
        "name: ${{ github.event_name == 'workflow_dispatch' && 'release-verifier-harness' || 'github-release' }}"
        in text
    )
    assert "--draft=false" in text
    assert "verify-public:" in text

    candidate = text.split("\n  candidate:", 1)[1].split("\n  build:", 1)[0]
    assert "contents: write" not in candidate
    assert "id-token: write" not in candidate
    build = text.split("\n  build:", 1)[1].split("\n  check-dist:", 1)[0]
    assert "id-token: write" in build
    assert "attestations: write" in build
    assert "Attest immutable distributions for rerun recovery" in build
    assert 'subject-path: "dist/*"' in build
    publisher = text.split("\n  publish-pypi:", 1)[1].split(
        "\n  publish-github:",
        1,
    )[0]
    assert "id-token: write" in publisher
    assert "attestations: write" in publisher


def test_release_workflow_builds_before_isolated_frozen_wheel_plugin_smoke():
    text = _workflow_text("release.yml")

    candidate = text.split("\n  candidate:", 1)[1].split(
        "\n  build:",
        1,
    )[0]
    build = text.split("\n  build:", 1)[1].split(
        "\n  check-dist:",
        1,
    )[0]
    plugin_smoke = text.split("\n  plugin-smoke:", 1)[1].split(
        "\n  draft-github:",
        1,
    )[0]
    draft = text.split("\n  draft-github:", 1)[1].split(
        "\n  publish-pypi:",
        1,
    )[0]

    assert "uv build --no-sources --no-build-isolation --clear --no-create-gitignore" not in candidate
    assert "npm install" not in candidate
    assert "needs: candidate" in build
    assert "uv build --no-sources --no-build-isolation --clear --no-create-gitignore" in build
    assert "npm install" not in build
    assert "claude plugin" not in build
    assert "needs: [candidate, build, recover, draft-github]" in plugin_smoke
    assert "Fetch frozen release candidate" in plugin_smoke
    assert "uv pip install" in plugin_smoke
    assert "dist/*.whl" in plugin_smoke
    assert "npm install --global @anthropic-ai/claude-code@" in plugin_smoke
    assert 'STRICT_PLUGIN_ROOT="${RUNNER_TEMP}/strict-plugin"' in plugin_smoke
    assert 'claude plugin validate "${STRICT_PLUGIN_ROOT}" --strict' in plugin_smoke
    assert "claude plugin install sdr-grader@sdr-grader" in plugin_smoke
    assert "plugin compare smoke" in plugin_smoke
    assert "--suppress-config" in plugin_smoke
    assert '"${RUNNER_TEMP}/plugin-grade-suppressed.json"' in plugin_smoke
    assert "needs: [candidate, build, check-dist, recover]" in draft


def test_release_workflow_digest_gates_idempotent_pypi_recovery():
    text = _workflow_text("release.yml")

    assert "scripts/check_pypi_release_state.py" in text
    assert (
        "if: ${{ github.event_name != 'workflow_dispatch' && steps.pypi-state.outputs.state != 'matching' }}"
        in text
    )
    assert "skip-existing: true" in text
    assert text.index("Verify recoverable PyPI state") < text.index(
        "Publish exact candidate to PyPI"
    )


def test_release_build_job_installs_only_the_locked_backend_and_runs_nothing_after_it():
    """The job that holds the signing permissions installs no development package."""
    document = yaml.safe_load(_workflow_text("release.yml"))
    jobs = document["jobs"]
    build = jobs["build"]
    text = yaml.safe_dump(build)
    for forbidden in ("--dev", "--all-extras", "--extra", "uvx", "uv pip", "uv run", "twine"):
        assert forbidden not in text, forbidden

    steps = build["steps"]
    setup = next(s for s in steps if str(s.get("uses", "")).startswith("astral-sh/setup-uv@"))
    assert setup["with"]["version"] == "0.13.6"
    assert setup["with"]["enable-cache"] is False

    runs = [s.get("run", "") for s in steps]
    sync = next(i for i, run in enumerate(runs) if "uv sync" in run)
    assert "uv sync --locked --only-group build --no-install-project" in runs[sync]
    built = next(i for i, run in enumerate(runs) if "uv build" in run)
    assert sync < built
    assert (
        "uv build --no-sources --no-build-isolation --clear --no-create-gitignore"
        in runs[built]
    )

    # After the build only the hash, the attestation and the uploads run.
    after = steps[built + 1 :]
    allowed = ("sha256sum", "attest-build-provenance@", "upload-artifact@")
    for step in after:
        if "uses" in step:
            assert any(name in step["uses"] for name in allowed), step
        else:
            assert "sha256sum" in step["run"], step
    assert any("sha256sum" in s.get("run", "") for s in after)
    assert any(str(s.get("uses", "")).startswith("actions/upload-artifact@") for s in after)

    # The locked group holds the build backend, and no other group does.
    pyproject = tomllib.loads((REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    assert pyproject["dependency-groups"]["build"] == ["hatchling"]
    assert "hatchling" not in " ".join(pyproject["dependency-groups"]["dev"])


def test_release_jobs_check_files_against_the_build_output_before_use():
    jobs = yaml.safe_load(_workflow_text("release.yml"))["jobs"]
    assert jobs["build"]["outputs"] == {"sums_sha256": "${{ steps.sums.outputs.sums_sha256 }}"}
    sums = next(s for s in jobs["build"]["steps"] if s.get("id") == "sums")
    assert "sha256sum release-hashes/SHA256SUMS" in sums["run"]
    assert "sums_sha256=" in sums["run"]
    for name in ("check-dist", "draft-github", "publish-pypi", "publish-github"):
        job = jobs[name]
        assert "build" in job["needs"], name
        steps = job["steps"]
        check = next(
            i
            for i, s in enumerate(steps)
            if "needs.build.outputs.sums_sha256" in str(s.get("env", {}))
            and "sha256sum -c" in s.get("run", "")
        )
        run = steps[check]["run"]
        assert 'sha256sum release-hashes/SHA256SUMS' in run
        assert '= "${EXPECTED_SUMS_SHA256}"' in run
        assert run.index("EXPECTED_SUMS_SHA256") < run.index("sha256sum -c")
        # A file that the list does not name fails the job.
        assert "diff <(LC_ALL=C find dist -mindepth 1" in run, name
        assert 'test -n "${EXPECTED_SUMS_SHA256}"' in run, name
        if name != "check-dist":
            gated = [s for s in steps if "needs.build" in str(s.get("if", ""))]
            assert gated and all(s["if"] == "${{ needs.build.result == 'success' }}" for s in gated), name
        # Nothing publishes, uploads or reads the files before this check.
        consumers = ("publish", "gh-release", "upload-artifact")
        for step in steps[:check]:
            assert not any(word in str(step.get("uses", "")) for word in consumers), name
            assert "verify_release_artifacts" not in step.get("run", ""), name
            assert "twine" not in step.get("run", ""), name


def test_release_jobs_that_run_packages_have_read_only_permissions():
    jobs = yaml.safe_load(_workflow_text("release.yml"))["jobs"]
    installs = ("uv pip install", "uv sync", "uv run", "npm install", "uvx")
    checked = []
    for name, job in jobs.items():
        if name == "build":
            # It holds the signing permissions and installs only the locked
            # backend; another test covers it.
            continue
        text = " ".join(step.get("run", "") for step in job["steps"])
        if any(command in text for command in installs):
            checked.append(name)
            permissions = job.get("permissions", {})
            assert permissions, name
            assert set(permissions.values()) == {"read"}, name
            assert "id-token" not in permissions, name
    assert {"candidate", "check-dist", "install-smoke", "plugin-smoke"} <= set(checked)


def test_release_check_dist_runs_the_checks_after_the_build_and_gates_publication():
    document = yaml.safe_load(_workflow_text("release.yml"))
    jobs = document["jobs"]
    check = jobs["check-dist"]
    assert check["needs"] == "build"
    assert check["if"] == "github.run_attempt == 1"
    assert set(check["permissions"].values()) == {"read"}
    assert "check-dist" in jobs["publish-pypi"]["needs"]
    assert "check-dist" in jobs["draft-github"]["needs"]
    assert "check-dist" in jobs["verify-completion"]["needs"]

    steps = check["steps"]
    runs = [s.get("run", "") for s in steps]
    names = [s.get("name", "") for s in steps]

    def index(fragment):
        return next(i for i, run in enumerate(runs) if fragment in run)

    assert any(str(s.get("uses", "")).startswith("actions/download-artifact@") for s in steps)
    assert (
        index("sha256sum -c")
        < index("--require-hashes -r requirements/release-validation.txt")
        < index("twine check --strict dist/*")
        < index("scripts/verify_release_artifacts.py")
    )
    # The evidence and the harness backup come from the checked files.
    assert "Upload candidate evidence" in names
    assert names.index("Upload candidate evidence") > index("scripts/verify_release_artifacts.py")
    assert names.index("Save immutable harness backup") > index(
        "scripts/verify_release_artifacts.py"
    )


def test_release_workflow_pins_validation_and_builds_candidate_only_once():
    text = _workflow_text("release.yml")

    assert text.count("uv build --no-sources --no-build-isolation --clear --no-create-gitignore") == 1
    assert "if: github.run_attempt == 1" in text
    assert "uv sync --locked --all-extras --dev" in text
    assert "--require-hashes -r requirements/release-validation.txt" in text
    assert "twine check --strict dist/*" in text

    setup_blocks = re.findall(
        r"- name: Install uv\n(?P<body>(?:\s+.*\n){1,8})",
        text,
    )
    assert setup_blocks
    assert all("version: 0.13.6" in block for block in setup_blocks)

    for job_name in (
        "install-smoke",
        "plugin-smoke",
        "verify-prepublication",
        "draft-github",
        "publish-pypi",
        "verify-pypi-publication",
        "verify-public",
    ):
        job = text.split(f"\n  {job_name}:", 1)[1]
        next_job = re.search(r"\n  [a-z][a-z0-9-]+:", job)
        if next_job:
            job = job[: next_job.start()]
        assert "uv build " not in job
        assert "./.github/actions/fetch-release-candidate" in job
        assert job.index("actions/checkout@") < job.index(
            "./.github/actions/fetch-release-candidate"
        )

    for job_name in ("install-smoke", "plugin-smoke"):
        job = text.split(f"\n  {job_name}:", 1)[1]
        next_job = re.search(r"\n  [a-z][a-z0-9-]+:", job)
        if next_job:
            job = job[: next_job.start()]
        assert "always()" in job
        assert "needs: [candidate, build, recover, draft-github]" in job
        assert "!cancelled()" in job
        assert "needs.candidate.result" not in job
        assert "needs.build.result" not in job
        assert "needs.recover.result" not in job


def test_release_candidate_fetch_is_rerun_safe_and_commit_bound():
    action = _action_text("fetch-release-candidate")

    assert "inputs.source == 'artifacts'" in action
    assert "inputs.source == 'release'" in action
    assert "if: inputs.harness != 'true' && (inputs.source == 'release'" in action
    assert 'f"candidate-dist-{suffix}"' in action
    assert 'f"candidate-evidence-{suffix}"' in action
    assert 'gh release download "${GITHUB_REF_NAME}"' in action
    assert '--pattern "*.whl"' in action
    assert '--pattern "*.tar.gz"' in action
    assert '--pattern "release-artifacts.json"' in action
    assert "scripts/verify_published_readme.py candidate" in action
    assert '--source-sha "${GITHUB_SHA}"' in action
    assert "Verify recovered distribution provenance" in action
    assert 'gh attestation verify "${ARTIFACT}"' in action
    assert '--signer-workflow "${GITHUB_REPOSITORY}/.github/workflows/release.yml"' in action
    assert '--source-ref "${GITHUB_REF}"' in action
    assert '--source-digest "${GITHUB_SHA}"' in action
    assert "--deny-self-hosted-runners" in action
    assert "GH_TOKEN" in action


def test_release_workflow_reuses_an_existing_draft_during_recovery():
    text = _workflow_text("release.yml")
    draft = text.split("\n  draft-github:", 1)[1].split(
        "\n  publish-pypi:",
        1,
    )[0]

    assert "Inspect existing GitHub release" in draft
    assert "gh release view" in draft
    assert "Verify existing GitHub release assets" in draft
    assert "steps.release-state.outputs.exists == 'true'" in draft
    assert "scripts/verify_github_release_assets.py" in draft
    assert "release-evidence/release-artifacts.json" in draft
    assert "release-metadata.json" in draft
    assert "release not found" in draft
    assert "gh release download" not in draft
    assert "steps.release-state.outputs.exists != 'true'" in draft
    assert (
        draft.index("Inspect existing GitHub release")
        < draft.index("Verify existing GitHub release assets")
        < draft.index("Create draft from frozen bytes")
    )


def test_release_workflow_runs_bounded_readme_checks_before_and_after_publication():
    text = _workflow_text("release.yml")
    pre = text.split("\n  verify-prepublication:", 1)[1].split("\n  draft-github:", 1)[0]
    draft = text.split("\n  draft-github:", 1)[1].split("\n  publish-pypi:", 1)[0]
    publish = text.split("\n  publish-pypi:", 1)[1].split("\n  verify-pypi-publication:", 1)[0]
    post = text.split("\n  verify-pypi-publication:", 1)[1].split("\n  publish-github:", 1)[0]
    github_release = text.split("\n  publish-github:", 1)[1].split("\n  verify-public:", 1)[0]

    assert "needs: [install-smoke, plugin-smoke, draft-github]" in pre
    assert "scripts/verify_published_readme.py prepublication" in pre
    assert "--evidence release-evidence/release-artifacts.json" in pre
    assert "needs: [candidate, build, check-dist, recover]" in draft
    assert (
        "needs: [build, check-dist, draft-github, install-smoke, plugin-smoke, verify-prepublication]"
        in publish
    )
    assert "needs: publish-pypi" in post
    assert "scripts/verify_published_readme.py postpublication" in post
    assert "--evidence release-evidence/release-artifacts.json" in post
    assert "needs: [build, publish-pypi, verify-pypi-publication]" in github_release
    assert (
        text.index("\n  publish-pypi:")
        < text.index("\n  verify-pypi-publication:")
        < text.index("\n  publish-github:")
    )
    assert "postpublication" not in publish
    assert "GH_TOKEN" not in pre
    assert "GH_TOKEN" not in post
    assert "continue-on-error" not in pre
    assert "continue-on-error" not in post


def test_release_soak_is_frozen_least_privilege_and_self_terminating():
    text = _workflow_text("release-soak.yml")

    assert 'cron: "23 * * * *"' in text
    assert "if: github.ref == 'refs/heads/main'" in text
    assert "validate_release_soak_config.py" in text
    assert "candidate.json" in text
    assert "needs.config.outputs.active == 'true'" in text
    assert "announcement GO" not in text
    assert "issues/46" not in text
    assert "pypi-attestations==0.0.30" in text
    assert '--source-digest "${GRADER_COMMIT}"' in text
    assert "security-events: read" in text
    assert "retention-days: 90" in text
    assert "actions/workflows/release-soak.yml/disable" in text
    assert "timeline.json" in text
    assert "--current-jobs" in text
    assert "--start-jobs" in text
    assert "--readiness-output" in text
    assert text.count("if: steps.readiness.outputs.ready == 'true'") == 2

    verify = text.split("\n  verify:", 1)[1].split("\n  hosted-state:", 1)[0]
    hosted = text.split("\n  hosted-state:", 1)[1].split(
        "\n  checkpoint:",
        1,
    )[0]
    finalize = text.split("\n  finalize:", 1)[1]
    assert "security-events:" not in verify
    assert "issues: write" not in verify
    assert "actions: write" not in verify
    assert "npm install" not in hosted
    assert "uvx" not in hosted
    assert "issues: read" in hosted
    document = yaml.safe_load(text)
    assert document["jobs"]["hosted-state"]["permissions"] == {
        "contents": "read",
        "issues": "read",
        "security-events": "read",
        "vulnerability-alerts": "read",
    }
    assert "vulnerability-alerts:" not in verify
    assert "vulnerability-alerts:" not in finalize
    assert "actions: write" in finalize
    assert "issues: write" in finalize


def test_actionlint_image_is_digest_pinned_and_tracked_by_dependabot():
    workflow = yaml.safe_load(_workflow_text("lint.yml"))
    uses = [step.get("uses") for step in workflow["jobs"]["actionlint"]["steps"]]
    assert "./.github/actionlint" in uses
    dockerfile = (REPO_ROOT / ".github" / "actionlint" / "Dockerfile").read_text(encoding="utf-8")
    images = re.findall(r"^FROM\s+(\S+)\s*$", dockerfile, re.MULTILINE)
    assert len(images) == 1
    assert re.fullmatch(r"rhysd/actionlint:\d+\.\d+\.\d+@sha256:[0-9a-f]{64}", images[0])
    dependabot = yaml.safe_load(
        (REPO_ROOT / ".github" / "dependabot.yml").read_text(encoding="utf-8")
    )
    assert {"package-ecosystem": "docker", "directory": "/.github/actionlint"}.items() <= next(
        update for update in dependabot["updates"] if update["package-ecosystem"] == "docker"
    ).items()


def test_actionlint_exception_is_one_container_argument_and_scope_specific():
    action = yaml.safe_load(
        (REPO_ROOT / ".github" / "actionlint" / "action.yml").read_text(encoding="utf-8")
    )
    assert action["runs"]["using"] == "docker"
    # Docker action args are process arguments, not shell text: avoid quoting.
    args = action["runs"]["args"]
    assert len(args) == 2 and args[0] == "-ignore"
    assert not any(quote in args[1] for quote in ("'", '"'))
    diagnostic = (
        'unknown permission scope "vulnerability-alerts". '
        'all available permission scopes are "contents", "security-events"'
    )
    assert re.fullmatch(args[1], diagnostic)
    assert not re.fullmatch(args[1], diagnostic.replace("vulnerability-alerts", "unknown"))
    assert not re.fullmatch(args[1], '"write" is invalid as permission of scope "contents"')


def test_vulnerability_alerts_permissions_are_read_only():
    # actionlint 1.7.12 predates GitHub's supported read/none permission.
    for path in sorted([*WORKFLOWS.glob("*.yml"), *WORKFLOWS.glob("*.yaml")]):
        workflow = yaml.safe_load(path.read_text(encoding="utf-8"))
        scopes = [workflow.get("permissions", {})] + [
            job.get("permissions", {}) for job in workflow.get("jobs", {}).values()
        ]
        for permissions in scopes:
            if isinstance(permissions, dict) and "vulnerability-alerts" in permissions:
                assert permissions["vulnerability-alerts"] in {"read", "none"}, path.name


def _package_minor_rows() -> list[str]:
    init = (REPO_ROOT / "src" / "sdr_grader" / "__init__.py").read_text(encoding="utf-8")
    match = re.search(r'^__version__ = "(\d+)\.(\d+)\.\d+"$', init, re.MULTILINE)
    assert match, "no X.Y.Z __version__ in src/sdr_grader/__init__.py"
    minor = f"{match.group(1)}.{match.group(2)}"
    return [
        f"| Latest published `{minor}.x` patch | Supported |",
        f"| Earlier patches and `<{minor}` | Not supported |",
    ]


def _supported_minor_rows(security: str) -> list[str]:
    section = security.split("## Supported versions", 1)[1].split("\n## ", 1)[0]
    rows = [line.strip() for line in section.splitlines() if line.startswith("| ")]
    assert rows[0] == "| Version | Security support |"
    return rows[1:]


def test_codeql_dependency_updates_and_governance_files_are_configured():
    codeql = _workflow_text("codeql.yml")
    assert "security-events: write" in codeql
    assert "languages: python" in codeql

    dependabot = yaml.safe_load(
        (REPO_ROOT / ".github" / "dependabot.yml").read_text(encoding="utf-8")
    )
    ecosystems = {update["package-ecosystem"] for update in dependabot["updates"]}
    assert ecosystems == {"github-actions", "uv", "pip", "docker"}
    pip = next(u for u in dependabot["updates"] if u["package-ecosystem"] == "pip")
    assert pip["directory"] == "/requirements"
    assert pip["open-pull-requests-limit"] == 0
    assert pip["ignore"] == [{"dependency-name": "*"}]

    codeowners = (REPO_ROOT / ".github" / "CODEOWNERS").read_text(encoding="utf-8")
    assert "* @brian-a-au" in codeowners
    assert "/.github/workflows/ @brian-a-au" in codeowners

    conduct = (REPO_ROOT / "CODE_OF_CONDUCT.md").read_text(encoding="utf-8")
    security = (REPO_ROOT / "SECURITY.md").read_text(encoding="utf-8")
    checklist = (REPO_ROOT / "docs" / "RELEASE_CHECKLIST.md").read_text(encoding="utf-8")
    assert "Enforcement" in conduct
    assert _supported_minor_rows(security) == _package_minor_rows()
    assert "private security advisory" in security.lower()
    for required in (
        "Candidate identity",
        "Artifact evidence",
        "Hosted controls",
        "History and namespace scan",
        "Recovery procedure",
        "Publication go",
        "Announcement approval",
    ):
        assert required in checklist


def test_draft_recovery_has_write_access_without_granting_it_to_smoke_jobs():
    workflow = yaml.safe_load(_workflow_text("release.yml"))
    jobs = workflow["jobs"]
    recovery = jobs["recover"]
    assert recovery["permissions"] == {
        "contents": "write",
        "actions": "read",
        "attestations": "read",
    }
    assert recovery["needs"] == "candidate"
    assert recovery["if"] == "github.run_attempt > 1"
    steps = recovery["steps"]
    fetch = next(s for s in steps if s.get("uses") == "./.github/actions/fetch-release-candidate")
    assert (
        fetch["with"]["source"]
        == "${{ github.event_name == 'workflow_dispatch' && 'artifacts' || 'auto' }}"
    )
    assert not any("uv pip install" in s.get("run", "") for s in steps)
    uploads = [s for s in steps if s.get("uses", "").startswith("actions/upload-artifact@")]
    assert len(uploads) == 2
    assert all("overwrite" not in s["with"] for s in uploads)
    assert all("-recovery-${{ github.run_attempt }}" in s["with"]["name"] for s in uploads)
    for name in ("install-smoke", "plugin-smoke"):
        job = jobs[name]
        assert "recover" in job["needs"]
        assert "!cancelled()" in job["if"]
        assert job.get("permissions", workflow["permissions"])["contents"] == "read"
    for name, job in jobs.items():
        for step in job["steps"]:
            if step.get("uses") == "./.github/actions/fetch-release-candidate" and name not in {
                "recover",
                "verify-public",
                "verify-completion",
            }:
                assert step.get("with", {}).get("source", "artifacts") == "artifacts"


def test_release_publication_jobs_override_skipped_ancestors_but_require_success():
    """An unused build/recovery branch must not skip a tested release."""
    jobs = yaml.safe_load(_workflow_text("release.yml"))["jobs"]
    expected_dependencies = {
        "draft-github": ["candidate", "build", "check-dist", "recover"],
        "publish-pypi": [
            "build",
            "check-dist",
            "draft-github",
            "install-smoke",
            "plugin-smoke",
            "verify-prepublication",
        ],
        "publish-github": ["build", "publish-pypi", "verify-pypi-publication"],
    }
    for name, dependencies in expected_dependencies.items():
        job = jobs[name]
        assert job["needs"] == (dependencies[0] if len(dependencies) == 1 else dependencies)
        condition = " ".join(job.get("if", "").split()).removeprefix("${{ ").removesuffix(" }}")
        # A status function removes GitHub's implicit success() check over
        # ancestors. Explicit direct-dependency checks still block publication
        # on failure, cancellation, or an unexpectedly skipped prerequisite.
        terms = condition.split(" && ")
        assert terms[:2] == ["always()", "!cancelled()"], name
        required = [
            f"needs.{dependency}.result == 'success'"
            for dependency in dependencies
            if dependency not in {"build", "check-dist", "recover"}
        ]
        if name == "draft-github":
            required.append(
                "(needs.check-dist.result == 'success' || needs.recover.result == 'success')"
            )
        assert sorted(terms[2:]) == sorted(required), name


def test_read_only_verifiers_run_after_partial_rerun_ancestor_skips():
    jobs = yaml.safe_load(_workflow_text("release.yml"))["jobs"]
    for name, dependencies in (
        ("verify-prepublication", ["install-smoke", "plugin-smoke", "draft-github"]),
        ("verify-pypi-publication", "publish-pypi"),
    ):
        job = jobs[name]
        assert job["needs"] == dependencies
        assert job["if"] == "${{ always() && !cancelled() }}"
        assert set(job["permissions"].values()) == {"read"}
        steps = job["steps"]
        fetch = next(
            i
            for i, step in enumerate(steps)
            if step.get("uses") == "./.github/actions/fetch-release-candidate"
        )
        validations = [i for i, step in enumerate(steps) if "publication" in step.get("run", "")]
        assert validations and all(fetch < index for index in validations)
        assert not any(step.get("continue-on-error") for step in steps)


def test_public_recovery_runs_even_after_skipped_publisher_and_is_read_only():
    jobs = yaml.safe_load(_workflow_text("release.yml"))["jobs"]
    public = jobs["verify-public"]
    assert public["if"] == "${{ always() && !cancelled() }}"
    assert set(public["permissions"].values()) == {"read"}
    steps = public["steps"]
    fetch = next(s for s in steps if s.get("uses") == "./.github/actions/fetch-release-candidate")
    assert (
        fetch["with"]["source"]
        == "${{ github.event_name == 'workflow_dispatch' && 'artifacts' || 'public' }}"
    )
    assert next(i for i, s in enumerate(steps) if "postpublication" in s.get("run", "")) < next(
        i for i, s in enumerate(steps) if "uv pip install" in s.get("run", "")
    )
    terminal = jobs["verify-completion"]
    assert terminal["if"] == "${{ always() }}"
    assert set(terminal["needs"]) == set(jobs) - {"verify-completion"}
    assert "scripts/verify_release_completion.py" in str(terminal)


def test_smoke_checks_remain_eligible_on_partial_reruns_without_hiding_intentional_skip():
    jobs = yaml.safe_load(_workflow_text("release.yml"))["jobs"]
    for name in ("install-smoke", "plugin-smoke"):
        condition = " ".join(jobs[name]["if"].split())
        assert "github.run_attempt" not in condition
        assert "needs." not in condition
        assert "always() && !cancelled()" in condition
    assert jobs["install-smoke"]["if"] == "${{ always() && !cancelled() }}"
    assert (
        "!(github.event_name == 'workflow_dispatch' && inputs.scenario == 'skip')"
        in jobs["plugin-smoke"]["if"]
    )


def test_frozen_draft_exists_before_the_live_link_check_and_gates_stay_in_place():
    """A transient verifier failure must leave a draft that a complete rerun recovers.

    In release run 46560107482 the link check ran before the draft. A
    failed-jobs rerun passed the check but left the draft job skipped, and a
    complete rerun removes the retained artifacts, so no rerun could publish
    the built bytes. Now the draft comes first. These properties must hold:
    no job rebuilds, every consumer fetches and verifies the frozen pair, the
    draft is not public, the protected environments gate the upload and the
    public release, and no job gains a permission.
    """
    jobs = yaml.safe_load(_workflow_text("release.yml"))["jobs"]

    # Order: the draft right after the build or the recovery, then every
    # verifier, then the protected upload, which requires each of them. Each
    # verifier needs the draft job directly, so none starts before the draft
    # job ends.
    assert jobs["draft-github"]["needs"] == ["candidate", "build", "check-dist", "recover"]
    verifiers = ("install-smoke", "plugin-smoke", "verify-prepublication")
    assert jobs["install-smoke"]["needs"] == ["candidate", "build", "recover", "draft-github"]
    assert jobs["plugin-smoke"]["needs"] == ["candidate", "build", "recover", "draft-github"]
    assert jobs["verify-prepublication"]["needs"] == [
        "install-smoke",
        "plugin-smoke",
        "draft-github",
    ]
    assert set(jobs["publish-pypi"]["needs"]) == {"build", "check-dist", "draft-github", *verifiers}
    publish_if = " ".join(jobs["publish-pypi"]["if"].split())
    for dependency in ("draft-github", *verifiers):
        assert f"needs.{dependency}.result == 'success'" in publish_if

    # The draft holds the tested pair and stays a draft until publish-github.
    draft_steps = jobs["draft-github"]["steps"]
    create = next(s for s in draft_steps if s.get("name") == "Create draft from frozen bytes")
    assert create["with"]["draft"] is True
    fetch = next(
        i
        for i, s in enumerate(draft_steps)
        if s.get("uses") == "./.github/actions/fetch-release-candidate"
    )
    assert fetch < draft_steps.index(create)
    assert set(jobs["publish-github"]["needs"]) == {
        "build",
        "publish-pypi",
        "verify-pypi-publication",
    }

    # The protected environments still gate the upload and the public release.
    assert "'pypi'" in jobs["publish-pypi"]["environment"]["name"]
    assert "'github-release'" in jobs["publish-github"]["environment"]["name"]

    # The smoke jobs take the pair from the run artifacts, never from the
    # draft, and keep read-only permissions.
    for smoke in ("install-smoke", "plugin-smoke"):
        assert set(jobs[smoke]["permissions"].values()) == {"read"}
        fetches = [
            s
            for s in jobs[smoke]["steps"]
            if s.get("uses") == "./.github/actions/fetch-release-candidate"
        ]
        assert fetches and all(
            s.get("with", {}).get("source", "artifacts") == "artifacts" for s in fetches
        )

    # The permissions of the moved jobs did not grow.
    assert jobs["draft-github"]["permissions"] == {
        "contents": "write",
        "actions": "read",
        "attestations": "read",
    }
    assert jobs["verify-prepublication"]["permissions"] == {
        "contents": "read",
        "actions": "read",
        "attestations": "read",
    }

    # Only the first attempt builds. A complete rerun recovers from the draft.
    assert jobs["build"]["if"] == "github.run_attempt == 1"
    assert jobs["recover"]["if"] == "github.run_attempt > 1"
    recover_fetch = next(
        s
        for s in jobs["recover"]["steps"]
        if s.get("uses") == "./.github/actions/fetch-release-candidate"
    )
    assert "'auto'" in recover_fetch["with"]["source"]


# ---------------------------------------------------------------------------
# The signed tag publishes with no manual approval
# ---------------------------------------------------------------------------

UPLOAD_GATES = ("draft-github", "install-smoke", "plugin-smoke", "verify-prepublication")
# Jobs whose success the upload depends on, directly or through the draft job,
# and the job that makes the draft public. None of them may fail and go on.
GATE_JOBS = (
    "candidate",
    "build",
    "draft-github",
    *UPLOAD_GATES[1:],
    "publish-pypi",
    "publish-github",
)
DRAFT_CHECK_STEP = "Verify the draft holds the exact candidate"
DRAFT_CHECK_COMMANDS = (
    "set -euo pipefail",
    'python3 scripts/retry_gh.py gh release view "${GITHUB_REF_NAME}" --repo '
    '"${GITHUB_REPOSITORY}" --json assets,isDraft,tagName > draft-metadata.json',
    "python3 scripts/verify_github_release_assets.py --release-metadata draft-metadata.json "
    "--evidence release-evidence/release-artifacts.json --dist-dir dist "
    '--expected-tag "${GITHUB_REF_NAME}" --release-state either',
)
TAG_STEP = "Verify signed tag on a main commit"
TAG_STEP_LINES = (
    'REF_JSON="$(python3 scripts/retry_gh.py gh api "repos/${GITHUB_REPOSITORY}/git/ref/tags/${GITHUB_REF_NAME}")"',
    'test "$(jq -r \'.object.type\' <<<"${REF_JSON}")" = tag',
    'test "$(jq -r \'.tag\' <<<"${TAG_JSON}")" = "${GITHUB_REF_NAME}"',
    'test "$(jq -r \'.object.sha\' <<<"${TAG_JSON}")" = "${GITHUB_SHA}"',
    'test "$(jq -r \'.verification.verified\' <<<"${TAG_JSON}")" = true',
    'STATUS="$(python3 scripts/retry_gh.py gh api "repos/${GITHUB_REPOSITORY}/compare/${GITHUB_SHA}...main" --jq \'.status\')"',
    "identical|ahead) ;;",
    '*) echo "tagged commit is not on main: ${STATUS}" >&2; exit 1 ;;',
)
SMOKE_LINES = (
    'test "$("${ENV_DIR}/bin/sdr-grader" --version)" = "sdr-grader ${RELEASE_VERSION#v}"',
    '"${ENV_DIR}/bin/sdr-grader" --help > /dev/null',
)
TAG_ONLY = "${{ github.event_name != 'workflow_dispatch' }}"


def _condition(job_or_step: dict) -> str:
    text = " ".join(str(job_or_step.get("if", "")).split())
    return text.removeprefix("${{ ").removesuffix(" }}")


def _live_lines(run: str) -> list[str]:
    """Return the lines of a shell script that are not blank and not comments."""
    return [
        line.strip()
        for line in run.splitlines()
        if line.strip() and not line.strip().startswith("#")
    ]


def _gate_problems(jobs: dict) -> list[str]:
    problems: list[str] = []
    upload = jobs["publish-pypi"]
    terms = _condition(upload).split(" && ")
    if terms[:2] != ["always()", "!cancelled()"] or "||" in _condition(upload):
        problems.append("upload condition is not a plain conjunction")
    for gate in UPLOAD_GATES:
        if gate not in upload["needs"]:
            problems.append(f"upload does not need {gate}")
        if f"needs.{gate}.result == 'success'" not in terms:
            problems.append(f"upload does not require the success of {gate}")
    if _condition(jobs["draft-github"]).split(" && ") != [
        "always()",
        "!cancelled()",
        "needs.candidate.result == 'success'",
        "(needs.check-dist.result == 'success' || needs.recover.result == 'success')",
    ]:
        problems.append("draft condition changed")
    if "'pypi'" not in upload["environment"]["name"]:
        problems.append("upload lost the pypi environment")
    for name in GATE_JOBS:
        job = jobs[name]
        if job.get("continue-on-error"):
            problems.append(f"{name} may fail without stopping the release")
        for step in job["steps"]:
            if step.get("continue-on-error"):
                problems.append(f"{name} step {step.get('name')} may fail")
    return problems


def _candidate_problems(jobs: dict) -> list[str]:
    problems: list[str] = []
    steps = {step.get("name"): step for step in jobs["candidate"]["steps"]}
    for name, command in (("Lint", "uv run ruff check"), ("Test", None)):
        step = steps.get(name)
        if step is None or step.get("if") != TAG_ONLY or step.get("continue-on-error"):
            problems.append(f"{name} does not run on every tag push")
            continue
        lines = _live_lines(step["run"])
        if command and lines != [command]:
            problems.append(f"{name} runs another command")
        if not command and not (lines and lines[0].startswith("uv run pytest")):
            problems.append("Test does not run pytest")
    tag = steps.get(TAG_STEP)
    if tag is None or tag.get("if") != TAG_ONLY or tag.get("continue-on-error"):
        return [*problems, "the tag step does not run on every tag push"]
    lines = _live_lines(tag["run"])
    if lines[:1] != ["set -euo pipefail"]:
        problems.append("the tag step does not stop at the first failure")
    for required in TAG_STEP_LINES:
        if required not in lines:
            problems.append(f"the tag step lost: {required}")
    if any("|| true" in line for line in lines):
        problems.append("the tag step ignores a failure")
    return problems


def _is_smoke_step(step: dict) -> bool:
    return 'bin/sdr-grader" --version' in step.get("run", "")


def _smoke_problems(jobs: dict) -> list[str]:
    problems: list[str] = []
    for name in ("install-smoke", "verify-public"):
        steps = [step for step in jobs[name]["steps"] if _is_smoke_step(step)]
        if len(steps) != 1:
            problems.append(f"{name} has no single version check step")
            continue
        step = steps[0]
        if "if" in step or step.get("continue-on-error"):
            problems.append(f"{name} version check can be skipped")
        lines = _live_lines(step["run"])
        for required in SMOKE_LINES:
            if required not in lines:
                problems.append(f"{name} lost: {required}")
    return problems


def _commands(run: str) -> list[str]:
    """Return the live commands of a shell script, with continued lines joined."""
    return [" ".join(line.split()) for line in _live_lines(run.replace("\\\n", " "))]


def _draft_check_problems(jobs: dict) -> list[str]:
    """The draft is compared with the candidate before the upload and again
    before it becomes public. No person makes that comparison."""
    problems: list[str] = []
    for name, before in (("draft-github", None), ("publish-github", "Publish the existing draft")):
        steps = jobs[name]["steps"]
        names = [step.get("name") for step in steps]
        if names.count(DRAFT_CHECK_STEP) != 1:
            problems.append(f"{name} has no single draft check")
            continue
        step = steps[names.index(DRAFT_CHECK_STEP)]
        if step.get("if") != TAG_ONLY or step.get("continue-on-error"):
            problems.append(f"{name} draft check does not run on every tag push")
        commands = _commands(step.get("run", ""))
        if commands != list(DRAFT_CHECK_COMMANDS):
            problems.append(f"{name} draft check runs other commands")
        if before is not None and (
            before not in names or names.index(before) < names.index(DRAFT_CHECK_STEP)
        ):
            problems.append(f"{name} publishes before the draft check")
    return problems


def _workflow_jobs() -> dict:
    return yaml.safe_load(_workflow_text("release.yml"))["jobs"]


def test_release_gates_candidate_and_smoke_checks_hold():
    jobs = _workflow_jobs()
    assert _gate_problems(jobs) == []
    assert _candidate_problems(jobs) == []
    assert _smoke_problems(jobs) == []
    assert _draft_check_problems(jobs) == []
    with_environment = {name for name, job in jobs.items() if "environment" in job}
    assert with_environment == {"publish-pypi", "publish-github"}
    assert jobs["candidate"]["permissions"] == {
        "contents": "read",
        "actions": "read",
        "attestations": "read",
    }


def _step(jobs, job, name):
    return next(step for step in jobs[job]["steps"] if step.get("name") == name)


def _smoke_step(jobs, job):
    return next(step for step in jobs[job]["steps"] if _is_smoke_step(step))


WEAKENINGS = {
    "upload or instead of and": lambda j: j["publish-pypi"].update(
        {"if": j["publish-pypi"]["if"].replace(" && needs.plugin-smoke", " || needs.plugin-smoke")}
    ),
    "gate job continue-on-error": lambda j: j["plugin-smoke"].update({"continue-on-error": True}),
    "gate step continue-on-error": lambda j: j["draft-github"]["steps"][-1].update(
        {"continue-on-error": True}
    ),
    "candidate step continue-on-error": lambda j: _step(j, "candidate", "Test").update(
        {"continue-on-error": True}
    ),
    **{
        f"upload drops {gate}": (
            lambda gate: (
                lambda j: j["publish-pypi"].update(
                    {"needs": [need for need in j["publish-pypi"]["needs"] if need != gate]}
                )
            )
        )(gate)
        for gate in UPLOAD_GATES
    },
    "lint skipped": lambda j: _step(j, "candidate", "Lint").update({"if": "false"}),
    "test skipped": lambda j: _step(j, "candidate", "Test").update({"if": "false"}),
    "tag step without pipefail": lambda j: _step(j, "candidate", TAG_STEP).update(
        {"run": _step(j, "candidate", TAG_STEP)["run"].replace("set -euo pipefail\n", "")}
    ),
    "tag name not compared": lambda j: _step(j, "candidate", TAG_STEP).update(
        {
            "run": _step(j, "candidate", TAG_STEP)["run"].replace(
                TAG_STEP_LINES[2], "# " + TAG_STEP_LINES[2]
            )
        }
    ),
    "main check does not fail": lambda j: _step(j, "candidate", TAG_STEP).update(
        {"run": _step(j, "candidate", TAG_STEP)["run"].replace("exit 1 ;;", "exit 0 ;;")}
    ),
    "signature check ignored": lambda j: _step(j, "candidate", TAG_STEP).update(
        {"run": _step(j, "candidate", TAG_STEP)["run"].replace("= true\n", "= true || true\n")}
    ),
    "version check commented out": lambda j: _smoke_step(j, "install-smoke").update(
        {
            "run": _smoke_step(j, "install-smoke")["run"].replace(
                SMOKE_LINES[0], "# " + SMOKE_LINES[0]
            )
        }
    ),
    "help removed": lambda j: _smoke_step(j, "verify-public").update(
        {"run": _smoke_step(j, "verify-public")["run"].replace(SMOKE_LINES[1], "true")}
    ),
    "smoke step skipped": lambda j: _smoke_step(j, "install-smoke").update({"if": "false"}),
    **{
        f"{job} draft verifier removed": (
            lambda job: (
                lambda j: _step(j, job, DRAFT_CHECK_STEP).update(
                    {
                        "run": _step(j, job, DRAFT_CHECK_STEP)["run"].replace(
                            "python3 scripts/verify_github_release_assets.py", "true"
                        )
                    }
                )
            )
        )(job)
        for job in ("draft-github", "publish-github")
    },
    **{
        f"{job} draft check skipped": (
            lambda job: lambda j: _step(j, job, DRAFT_CHECK_STEP).update({"if": "false"})
        )(job)
        for job in ("draft-github", "publish-github")
    },
    "publish-github draft check continue-on-error": lambda j: _step(
        j, "publish-github", DRAFT_CHECK_STEP
    ).update({"continue-on-error": True}),
    "publish-github job continue-on-error": lambda j: j["publish-github"].update(
        {"continue-on-error": True}
    ),
    "publish-github publish step continue-on-error": lambda j: _step(
        j, "publish-github", "Publish the existing draft"
    ).update({"continue-on-error": True}),
    "publish-github publishes before the draft check": lambda j: j["publish-github"].update(
        {
            "steps": [
                step
                for step in j["publish-github"]["steps"]
                if step.get("name") != DRAFT_CHECK_STEP
            ]
            + [_step(j, "publish-github", DRAFT_CHECK_STEP)]
        }
    ),
}


@pytest.mark.parametrize("weakening", sorted(WEAKENINGS))
def test_each_weakened_gate_is_caught(weakening):
    jobs = _workflow_jobs()
    WEAKENINGS[weakening](jobs)
    assert (
        _gate_problems(jobs)
        + _candidate_problems(jobs)
        + _smoke_problems(jobs)
        + _draft_check_problems(jobs)
    )


# A GitHub CLI call at the start of a command, not a name like ``retry_gh.py``.
GH_CALL = re.compile(r"(?<![\w./-])gh\s+[a-z]")
RETRY_PREFIX = "python3 scripts/retry_gh.py "
# Calls of the release path that stay direct, keyed by (file, step name, the
# call's first words), each with the reason. Every other call is retried.
DIRECT_GH_CALLS: dict[tuple[str, str, str], str] = {}


def _run_steps(steps, where):
    for step in steps:
        run = step.get("run")
        if run:
            yield where, step.get("name", ""), run


def _release_path_gh_calls():
    """Yield (file, step, line, offset) for every gh call in a run script."""
    workflow = yaml.safe_load(_workflow_text("release.yml"))
    action = yaml.safe_load(_action_text("fetch-release-candidate"))
    sources = [
        *(
            item
            for job in workflow["jobs"].values()
            for item in _run_steps(job["steps"], "release.yml")
        ),
        *_run_steps(action["runs"]["steps"], "fetch-release-candidate"),
    ]
    for where, step, run in sources:
        for line in _live_lines(run):
            for match in GH_CALL.finditer(line):
                yield where, step, line, match.start()


def test_every_github_call_in_the_release_path_is_retried():
    calls = list(_release_path_gh_calls())
    # The tag step has three call sites, the fetch action five (one of them in
    # a loop), and the draft and publish jobs two each.
    assert len(calls) >= 12
    for where, step, line, offset in calls:
        words = " ".join(line[offset:].split()[:3])
        if (where, step, words) in DIRECT_GH_CALLS:
            continue
        assert line[:offset].endswith(RETRY_PREFIX), (where, step, line)


def test_a_missing_release_still_reads_as_not_found_through_the_retry():
    """The inspect step runs before the draft exists. "release not found" is
    the answer it reads, so the retry must hand it back at once, and the step
    reads it from the last line of stderr, after any retry note."""
    step = _step(_workflow_jobs(), "draft-github", "Inspect existing GitHub release")
    lines = _live_lines(step["run"])
    assert lines[0] == "set -euo pipefail"
    assert any(line.startswith(RETRY_PREFIX + "gh release view") for line in lines)
    assert "--json assets,isDraft,tagName > release-view.out 2> release-view.err" in lines
    assert 'RELEASE_ERROR="$(tail -n 1 release-view.err)"' in lines
    assert 'elif [ "${RELEASE_ERROR}" = "release not found" ]; then' in lines
    assert 'exit "${RELEASE_STATUS}"' in lines


def test_retry_time_fits_each_job_timeout():
    """Every retried call ends within 60 s. Add each job's other bounded waits."""
    import importlib.util

    def load(name):
        spec = importlib.util.spec_from_file_location(
            f"bounds_{name}", REPO_ROOT / "scripts" / f"{name}.py"
        )
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    retry = load("retry_gh")
    readme = load("verify_published_readme")
    install = load("install_public_release")
    link = readme.LINK_CHECK_BUDGET_SECONDS
    postpublication = readme.PYPI_PROPAGATION_TIMEOUT_SECONDS + link
    public_install = (
        install.ATTEMPTS * install.TIMEOUT_SECONDS + (install.ATTEMPTS - 1) * install.DELAY_SECONDS
    )
    other_waits = {
        "verify-prepublication": link,
        "verify-pypi-publication": postpublication,
        "verify-public": postpublication + public_install,
    }
    jobs = _workflow_jobs()
    # The fetch action makes up to six retried calls: the artifact list, two
    # release downloads, one attestation check for each of the two files, and
    # the release view that checks the inventory.
    fetch_calls = 6
    margin = 180
    for name, job in jobs.items():
        if name == "verify-completion":
            continue
        direct = sum(
            line.count("scripts/retry_gh.py")
            for step in job["steps"]
            for line in _live_lines(step.get("run", ""))
        )
        fetches = sum(
            1
            for step in job["steps"]
            if step.get("uses") == "./.github/actions/fetch-release-candidate"
        )
        worst = (direct + fetches * fetch_calls) * retry.TOTAL_TIMEOUT_SECONDS
        worst += other_waits.get(name, 0)
        assert worst + margin <= job["timeout-minutes"] * 60, name


def test_pages_deploy_waits_for_a_separate_build_job():
    """The deploy job looks up the site upload only after the build job ends.

    With upload and deploy in one job, `deploy-pages` sometimes asked for the
    upload a second after it finished and was told that none existed.
    """
    jobs = yaml.safe_load(_workflow_text("pages.yml"))["jobs"]
    assert set(jobs) == {"build", "deploy"}

    build, deploy = jobs["build"], jobs["deploy"]
    build_uses = [step.get("uses", "") for step in build["steps"]]
    deploy_uses = [step.get("uses", "") for step in deploy["steps"]]
    assert any(use.startswith("actions/upload-pages-artifact@") for use in build_uses)
    assert not any(use.startswith("actions/deploy-pages@") for use in build_uses)
    assert [use.split("@")[0] for use in deploy_uses] == ["actions/deploy-pages"]

    assert deploy["needs"] == "build"
    assert build["permissions"] == {"contents": "read"}
    assert deploy["permissions"] == {"pages": "write", "id-token": "write"}
    assert "environment" not in build
    assert deploy["environment"]["name"] == "github-pages"


def _assemble_site(tmp_path: Path, reports: list[str]) -> subprocess.CompletedProcess[str]:
    """Run the assembly step of the Pages workflow for a release with ``reports``."""
    steps = yaml.safe_load(_workflow_text("pages.yml"))["jobs"]["build"]["steps"]
    script = next(step["run"] for step in steps if step.get("name") == "Assemble site")
    (tmp_path / "examples").mkdir()
    for report in reports:
        (tmp_path / "examples" / report).write_text("report", encoding="utf-8")
    runner_temp = tmp_path / "runner"
    runner_temp.mkdir()
    page = (REPO_ROOT / "pages" / "index.html").read_text(encoding="utf-8")
    (runner_temp / "pages-index.html").write_text(page, encoding="utf-8")
    return subprocess.run(
        ["bash", "-c", script],
        cwd=tmp_path,
        env={**os.environ, "RELEASE_TAG": "v9.9.9", "RUNNER_TEMP": str(runner_temp)},
        capture_output=True,
        text=True,
    )


def test_pages_links_a_new_report_only_when_the_release_has_it(tmp_path):
    reports = sorted(path.name for path in (REPO_ROOT / "examples").glob("*.html"))
    new = "grade-cja-ai-readiness.html"

    for name, released in (
        ("current", reports),
        ("older", [report for report in reports if report != new]),
    ):
        folder = tmp_path / name
        folder.mkdir()
        result = _assemble_site(folder, released)
        assert result.returncode == 0, result.stderr
        page = (folder / "_site" / "index.html").read_text(encoding="utf-8")
        assert sorted(re.findall(r'href="([^"/:]+\.html)"', page)) == released
        assert (new in result.stdout) == (name == "older")
        assert "__RELEASE_TAG__" not in page
        # Only the line of the missing report is gone.
        source = (REPO_ROOT / "pages" / "index.html").read_text(encoding="utf-8")
        assert len(source.splitlines()) - len(page.splitlines()) == len(reports) - len(released)


def test_pages_stops_when_the_release_has_a_report_without_a_link(tmp_path):
    reports = [path.name for path in (REPO_ROOT / "examples").glob("*.html")]
    assert _assemble_site(tmp_path, [*reports, "unlinked.html"]).returncode != 0
