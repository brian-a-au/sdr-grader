# Dependabot review and auto-merge

This repository follows version 1 of the Dependabot standard. Dependabot opens
one pull request each week for the minor and patch updates of the trusted
tools, one for the other minor and patch updates, and one for each major
update. A review script merges a group of trusted tools with no person when
every rule below holds. The owner merges every other update.

The trusted tools are `ruff`, `pytest`, `pytest-cov`, `pytest-xdist` and
`hypothesis`. The names are the same in `.github/dependabot.yml` and in the
`--trusted` arguments of the two Dependabot workflows.

## Schedule

| Ecosystem | Day | Cooldown | Commit prefix |
| --- | --- | --- | --- |
| `uv` | Monday | 4 days | `build` |
| `github-actions` | Wednesday | 7 days | `ci` |
| `docker` (the actionlint image) | Friday | 7 days | `ci` |
| `pip` (`/requirements`) | Friday | 4 days | `build` |

The `pip` entry opens no pull request. See "Release-validation lock" below.

## Review policy

`scripts/dependabot_review.py` is a copy of the shared script of the standard.
`scripts/dependabot_review.SOURCE.json` records the commit and the SHA-256 of
the copy, and a test fails when the script and the record differ. Change the
script only in the shared repository, then copy it again with its sync tool.

The script passes a pull request for a merge with no person only when the
author is Dependabot, every commit comes from Dependabot or from GitHub's web
flow, the branch is a `dependabot/uv/` branch in this repository, and only
`uv.lock` changes. It then compares the base and head lockfiles:

- Only trusted tools that are direct development dependencies change. A tool
  that a runtime dependency or an extra can reach needs a manual merge.
- Versions move forward within the same major version, with no prerelease.
- Every file URL, hash and size matches PyPI, no file is yanked, and each
  release is at least 3 days old.
- The lockfile `revision` must be the same on the base and on the head.

An integrity or API error fails the check. A pull request outside the rules
passes the check with "manual merge required" and nothing is merged.

## Workflows and trust boundary

`dependabot-policy.yml` runs on every pull request with a read-only token. It
checks out the **base** commit and reads the pull request lockfile as data
through the GitHub API. It never installs or runs code of the pull request. The
pull request that first adds the script has a base without it, so a person may
pass that one time, and Dependabot fails.

`dependabot-auto-merge.yml` runs from `main` after one of these workflows
finishes on a Dependabot branch: `dependabot-policy`, `tests`, `lint`,
`version-sync`, `Dependency review` and `CodeQL`. Each one produces a required
check. The run has write permissions, repeats the review and merges only when
every required check passed. It never approves a pull request. Its concurrency
setting is on the job, so a run for another workflow cannot cancel a run that
waits to merge.

## Repository settings

The required checks of `main` are:

`Lint`, `Tests / Python 3.11`, `Tests / Python 3.12`, `Tests / Python 3.13`, `Tests / Python 3.14`, `Examples drift`, `Version identity`, `Dependency review`, `CodeQL / Python`, `Public README and installed wheel`, `actionlint`, `lockfile`, `dependabot-policy`.

The `--required-check` arguments of both workflows list the same names.
"Allow auto-merge" is on. "Allow GitHub Actions to create and approve pull
requests" is off, because the workflow never approves. Branch protection
continues to require up-to-date branches and applies to administrators. The
dependency-review check rejects newly introduced vulnerabilities of moderate
severity or higher.

## Existing PRs and maintenance

To evaluate an existing PR without changes, pass the same arguments as `.github/workflows/dependabot-policy.yml`:

```bash
uv run --no-project --python 3.14 python scripts/dependabot_review.py \
  --repo brian-a-au/sdr-grader --package sdr-grader --pr 95 \
  --trusted ruff --trusted pytest --trusted pytest-cov \
  --trusted pytest-xdist --trusted hypothesis \
  --required-check "Lint" \
  --required-check "Tests / Python 3.11" \
  --required-check "Tests / Python 3.12" \
  --required-check "Tests / Python 3.13" \
  --required-check "Tests / Python 3.14" \
  --required-check "Examples drift" \
  --required-check "Version identity" \
  --required-check "Dependency review" \
  --required-check "CodeQL / Python" \
  --required-check "Public README and installed wheel" \
  --required-check "actionlint" \
  --required-check "lockfile" \
  --required-check "dependabot-policy"
```

After installation, dispatch the workflow to review an existing PR under the
same policy and merge if eligible and all required checks have passed:

```bash
gh workflow run dependabot-auto-merge.yml --ref main -f pr=95
```

An old PR must also receive the new required `dependabot-policy` check before
it can merge. Updating its branch through GitHub or a Dependabot rebase triggers
fresh PR checks. If another PR merges first, GitHub requires the remaining PR
to update and retest; automation never bypasses that requirement.

The built-in `GITHUB_TOKEN` does not trigger ordinary push workflows when it
merges a PR. Validation therefore happens before merging; main-branch badge
refresh workflows may need a manual dispatch. Use a separately configured GitHub
App if triggering those downstream workflows becomes necessary.

To pause automatic merging, disable `dependabot-auto-merge.yml`. Keep the policy and existing required CI checks.
Change the trusted tools only through a reviewed repository PR, in
`.github/dependabot.yml` and in both workflows together.

### Release-validation lock

`requirements/release-validation.txt` is a universal, hash-locked file used
only by CI release tooling. Dependabot's pip updater cannot regenerate it
correctly. In #131 it dropped the environment markers and a Windows-only
package. The `pip` entry in `.github/dependabot.yml` therefore ignores every
dependency in `/requirements`, and this is meant to cover security updates too.
Security alerts for this file still appear, and the owner updates the file by hand. To fix one, raise the floor in
`requirements/release-validation.in` if needed and regenerate the lock:

```bash
uv pip compile requirements/release-validation.in --universal --generate-hashes \
  --python-version 3.12 --output-file requirements/release-validation.txt
```

## Frozen-main release window

The release owner pauses only the merge workflow before a release-soak freeze.
Keep `dependabot-policy.yml`, dependency review, CodeQL, required checks, and
security features enabled. Do not turn off repository-wide Actions or branch
protection. Save receipts in the release evidence store outside the frozen
branch so recording observations does not itself change main.

1. Record the workflow's current state with
   `gh api repos/brian-a-au/sdr-grader/actions/workflows/dependabot-auto-merge.yml`
   and retain the response, actor, and time. Record whether it was already disabled.
2. Disable only this workflow with
   `gh workflow disable dependabot-auto-merge.yml --repo brian-a-au/sdr-grader`.
   This prevents new triggers; it does not cancel a run already able to merge.
3. List its runs using
   `gh run list --repo brian-a-au/sdr-grader --workflow dependabot-auto-merge.yml --limit 100 --json databaseId,status,conclusion,headSha,url`.
   Cancel every queued, pending, waiting, or in-progress merge run with
   `gh run cancel <run-id> --repo brian-a-au/sdr-grader`; wait for each to reach a
   terminal state. Recheck workflow state and runs, including additional pages
   if needed, until no merge-capable run remains. Retain the result.
4. Finish preparation merges and verify main again. Review and merge the
   activation-only manifest, then start the soak using the
   [release-soak runbook](RELEASE_SOAK.md). Freeze main and relevant controls.
   Do not manually dispatch auto-merge or merge dependency PRs during observation.
5. After the release owner's announcement decision or explicit abandonment of
   the window, restore the saved state. If it was active, use
   `gh workflow enable dependabot-auto-merge.yml --repo brian-a-au/sdr-grader`;
   if it was disabled, leave it disabled. Verify and retain the final state,
   actor, time, and decision reference. Do not restore early during a live window.

Pausing or restoring hosted automation requires the owner's authorization;
merging this documentation does not perform either action.
