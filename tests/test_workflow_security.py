from __future__ import annotations

import os
import re
import shutil
import subprocess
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


def test_auto_merge_retries_subscribe_to_actual_pr_workflow_names():
    # GitHub matches workflow_run subscriptions against display names, including
    # case. Every PR workflow can be the last required check to finish.
    workflows = [
        yaml.load(path.read_text(encoding="utf-8"), Loader=yaml.BaseLoader)
        for path in WORKFLOWS.glob("*.yml")
    ]
    pr_names = {
        workflow["name"] for workflow in workflows if "pull_request" in workflow.get("on", {})
    }
    auto_merge = yaml.load(_workflow_text("dependabot-auto-merge.yml"), Loader=yaml.BaseLoader)
    subscriptions = auto_merge["on"]["workflow_run"]["workflows"]
    assert len(subscriptions) == len(set(subscriptions))
    assert set(subscriptions) == pr_names


def test_release_workflow_is_tag_only_build_once_and_authority_isolated():
    text = _workflow_text("release.yml")
    assert "pull_request:" not in text
    assert "branches:" not in text
    assert "tags:" in text
    assert text.count("id-token: write") == 2
    assert "PYPI_API_TOKEN" not in text
    assert "password:" not in text.lower()
    assert "uv build --no-sources --clear --no-create-gitignore" in text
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
    build = text.split("\n  build:", 1)[1].split("\n  recover:", 1)[0]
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
        "\n  recover:",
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

    assert "uv build --no-sources --clear --no-create-gitignore" not in candidate
    assert "npm install" not in candidate
    assert "needs: candidate" in build
    assert "uv build --no-sources --clear --no-create-gitignore" in build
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
    assert "needs: [candidate, build, recover]" in draft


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


def test_release_workflow_pins_validation_and_builds_candidate_only_once():
    text = _workflow_text("release.yml")

    assert text.count("uv build --no-sources --clear --no-create-gitignore") == 1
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
    assert "needs: [candidate, build, recover]" in draft
    assert "needs: [draft-github, install-smoke, plugin-smoke, verify-prepublication]" in publish
    assert "needs: publish-pypi" in post
    assert "scripts/verify_published_readme.py postpublication" in post
    assert "--evidence release-evidence/release-artifacts.json" in post
    assert "needs: [publish-pypi, verify-pypi-publication]" in github_release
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
    assert "Latest published `1.7.x` patch" in security
    assert "| Earlier patches and `<1.7` | Not supported |" in security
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
        "draft-github": ["candidate", "build", "recover"],
        "publish-pypi": ["draft-github", "install-smoke", "plugin-smoke", "verify-prepublication"],
        "publish-github": ["publish-pypi", "verify-pypi-publication"],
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
            if dependency not in {"build", "recover"}
        ]
        if name == "draft-github":
            required.append(
                "(needs.build.result == 'success' || needs.recover.result == 'success')"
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
    assert jobs["draft-github"]["needs"] == ["candidate", "build", "recover"]
    verifiers = ("install-smoke", "plugin-smoke", "verify-prepublication")
    assert jobs["install-smoke"]["needs"] == ["candidate", "build", "recover", "draft-github"]
    assert jobs["plugin-smoke"]["needs"] == ["candidate", "build", "recover", "draft-github"]
    assert jobs["verify-prepublication"]["needs"] == [
        "install-smoke",
        "plugin-smoke",
        "draft-github",
    ]
    assert set(jobs["publish-pypi"]["needs"]) == {"draft-github", *verifiers}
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
    assert set(jobs["publish-github"]["needs"]) == {"publish-pypi", "verify-pypi-publication"}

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


def _upload_job_requires_every_gate(jobs: dict) -> bool:
    upload = jobs["publish-pypi"]
    needs = set(upload["needs"])
    condition = " ".join(upload["if"].split())
    return all(
        gate in needs and f"needs.{gate}.result == 'success'" in condition for gate in UPLOAD_GATES
    )


def test_upload_job_requires_every_gate_and_keeps_the_pypi_environment():
    jobs = yaml.safe_load(_workflow_text("release.yml"))["jobs"]
    assert _upload_job_requires_every_gate(jobs)
    assert "always() && !cancelled()" in " ".join(jobs["publish-pypi"]["if"].split())
    assert "'pypi'" in jobs["publish-pypi"]["environment"]["name"]
    # The draft job needs the candidate job, which holds the tag, main, lint
    # and test gates, and the build or the recovery.
    draft_if = " ".join(jobs["draft-github"]["if"].split())
    assert "needs.candidate.result == 'success'" in draft_if
    assert "(needs.build.result == 'success' || needs.recover.result == 'success')" in draft_if
    # Only the two publishing jobs use an environment.
    with_environment = {name for name, job in jobs.items() if "environment" in job}
    assert with_environment == {"publish-pypi", "publish-github"}


@pytest.mark.parametrize("gate", UPLOAD_GATES)
def test_removing_a_gate_from_the_upload_job_is_caught(gate):
    jobs = yaml.safe_load(_workflow_text("release.yml"))["jobs"]
    jobs["publish-pypi"]["needs"] = [need for need in jobs["publish-pypi"]["needs"] if need != gate]
    assert not _upload_job_requires_every_gate(jobs)


def test_candidate_job_checks_the_signed_tag_main_lint_and_tests():
    jobs = yaml.safe_load(_workflow_text("release.yml"))["jobs"]
    steps = {step.get("name"): step for step in jobs["candidate"]["steps"]}
    assert (
        'check_version_sync.py --tag "v${RELEASE_VERSION#v}"'
        in steps["Verify immutable candidate identity"]["run"]
    )
    tag = steps["Verify signed tag on a main commit"]
    assert tag["if"] == "${{ github.event_name != 'workflow_dispatch' }}"
    for check in (
        "git/ref/tags/${GITHUB_REF_NAME}",
        'test "$(jq -r \'.object.type\' <<<"${REF_JSON}")" = tag',
        'test "$(jq -r \'.object.sha\' <<<"${TAG_JSON}")" = "${GITHUB_SHA}"',
        'test "$(jq -r \'.verification.verified\' <<<"${TAG_JSON}")" = true',
        "compare/${GITHUB_SHA}...main",
        "identical|ahead) ;;",
    ):
        assert check in tag["run"], check
    assert steps["Lint"]["run"] == "uv run ruff check"
    assert steps["Test"]["run"].startswith("uv run pytest")
    assert jobs["candidate"]["permissions"] == {
        "contents": "read",
        "actions": "read",
        "attestations": "read",
    }


def test_installed_wheel_smoke_checks_the_exact_version_and_help():
    text = _workflow_text("release.yml")
    for job_name in ("install-smoke", "verify-public"):
        job = text.split(f"\n  {job_name}:", 1)[1]
        next_job = re.search(r"\n  [a-z][a-z0-9-]+:", job)
        if next_job:
            job = job[: next_job.start()]
        assert (
            'test "$("${ENV_DIR}/bin/sdr-grader" --version)" = "sdr-grader ${RELEASE_VERSION#v}"'
            in job
        )
        assert '"${ENV_DIR}/bin/sdr-grader" --help > /dev/null' in job
        assert "--dataview" not in job and "--rsid" not in job


def test_the_draft_is_checked_against_the_candidate_before_upload_and_publication():
    jobs = yaml.safe_load(_workflow_text("release.yml"))["jobs"]
    for name, last in (
        ("draft-github", "Create draft from frozen bytes"),
        ("publish-github", None),
    ):
        steps = jobs[name]["steps"]
        names = [step.get("name") for step in steps]
        check = names.index("Verify the draft holds the exact candidate")
        run = steps[check]["run"]
        assert "scripts/verify_github_release_assets.py" in run
        assert "--evidence release-evidence/release-artifacts.json" in run
        assert steps[check]["if"] == "${{ github.event_name != 'workflow_dispatch' }}"
        fetch = next(
            i
            for i, step in enumerate(steps)
            if step.get("uses") == "./.github/actions/fetch-release-candidate"
        )
        assert fetch < check
        if last:
            assert names.index(last) < check
        else:
            assert check < names.index("Publish the existing draft")
    assert jobs["publish-github"]["permissions"] == {
        "contents": "write",
        "actions": "read",
        "attestations": "read",
    }
