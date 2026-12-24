# Release checklist

This is the canonical checklist for a release. Every release falls into one of
three tiers: patch, minor or full. The tier sets what the release needs. Find
the tier with the tier test below, then follow the section of that tier and the
rules for every tier. Record the release in a tracked
`docs/releases/<version>-readiness.md` file, using the template of its tier.
Preserve earlier records. A passing build is not the owner's go, and
publication is not announcement approval.

The signed tag publishes the release. The owner gives the go for one exact
release commit. Then the owner, or a helper on the owner's go, pushes the
signed, annotated tag `v<version>` on that commit. The push starts `release.yml`.
In the patch and minor tiers the run uploads to PyPI and publishes the GitHub
release with no further approval when every gate of the workflow passes. The
`pypi` and
`github-release` environments allow only release tags and have no required
reviewer. So in the patch and minor tiers every check that a person must make
happens before the tag push. The full tier is the one exception. For a full
tier release only, the owner restores a required reviewer on `pypi` before the
tag push. The run waits there while the beta round runs on the pair that the
tag run built. The owner's approval of that deployment is the last stop, and
the owner removes the reviewer again after publication. The
[publication go](#publication-go) gives the order.

## Release tiers

### Tier test

Answer these questions in order. The first answer of yes sets the tier. When
you are not sure of an answer, treat it as yes.

1. Is the release a new major version? Does it change or loosen a published
   contract? Does it, or its announcement, make a public claim broader than the
   current scoped public preview? If any answer is yes, the release is in the
   **full tier**. A published contract here is any of these:
   - a command-line option, its meaning, or an exit code
   - an output format or the report JSON schema, when the change can break a
     reader
   - a published budget or limit, e.g., the input structure budget
   - what the generator child receives: its arguments, its environment or its
     working folder, which decide the credential that the generator uses
   - the grade or the `--fail-below` result of a snapshot that graded before,
     except a grading fix as described under
     [Grading fixes](#grading-fixes)

   A change to a threshold, severity or weight of an existing rule in a bundled
   pack is in the full tier. So is a new rule in a bundled pack. Each one can
   change the grade of a snapshot that graded before, and with `--fail-below`
   it can change exit code 0 into exit code 2. CONTRIBUTING.md asks for an
   admitted, human-reviewed calibration cohort and a candidate-bound run of
   `scripts/calibrate_thresholds.py` for such a change, and the full tier holds
   both.
2. Does the release add a feature or a new output that existing users can
   ignore, e.g., a new option or a new output field? Does it touch a
   [security-relevant path](#security-relevant-paths) or the packaging? If any
   answer is yes, the release is in the **minor tier**. A fix that touches one
   of these paths is in the minor tier, not the patch tier. The
   [release commit](#the-release-commit) alone does not count here.
3. Otherwise the release is in the **patch tier**. A patch is a fix, a docs
   change, or an addition that breaks nothing.

The tier is not set by the version number. A release numbered as a patch that
meets a full-tier condition is in the full tier. The record names the tier and
the answer to each question.

### The release commit

The release commit sets the version of the release. On its own it gives no
yes to question 2 of the tier test, in any of its parts:

- It sets off no trigger of the minor tier.
- It does not count as a change to a
  [security-relevant path](#security-relevant-paths).
- It does not count as a change to the packaging.

This rule is the only exemption. The trigger lists, the path list and the
definition of the packaging stay as they are. The release pull requests #184
and #188 are the model. The release commit changes these files, and only in
these ways:

- the version in `src/sdr_grader/__init__.py`, `.claude-plugin/plugin.json`
  and `.claude-plugin/marketplace.json`
- the version links `Documentation` and `Source` under `[project.urls]` in
  `pyproject.toml`
- `tool_version` in `known-differences.json`
- the pinned version links and the version statements in `README.md`,
  `skills/sdr-grader/README.md` and `skills/sdr-grader/SKILL.md`
- the version statements "This guide targets grader X.Y.Z" or the like in
  `docs/AA_ADMIN_INPUT.md`, `docs/RUBRIC_FORMAT.md` and
  `docs/TROUBLESHOOTING.md`
- the pinned install command `uv tool install sdr-grader==X.Y.Z` in
  `docs/CI_INTEGRATION.md`
- the line about the current preparation and the latest published release in
  `docs/BETA_VALIDATION.md`
- the release record `docs/releases/<version>-readiness.md`, when the release
  commit adds it
- the regenerated files under `examples/`, when only the version footer changes
- the version strings in `tests/test_release_documentation.py`
- in `CHANGELOG.md`, the heading of the release, the summary paragraph of the
  release under it, and the entries moved from the unreleased heading

A change to one of these files that is more than this sets off its trigger as
before, e.g., a new line in `pyproject.toml`, an example whose grade or
findings change, or a changed sentence in a skill file. A new changelog entry
about a change that the release commit itself makes is not exempt.

### Grading fixes

A fix that changes the grade of a snapshot that graded before stays out of the
full tier only when all of these hold:

- The fix makes a rule work as its published description and the docs already
  say. It corrects incorrect grading logic, as CONTRIBUTING.md names a bug fix.
- It changes no threshold, severity, weight, rule set or pack version.
- The record and the changelog name each rule whose results change. They say
  that some grades of snapshots that graded before change, and that the
  `--fail-below` result can change.

Otherwise the change is in the full tier. A grade change is never silent. When
a fix meets these conditions, the other questions of the tier test still decide
between the patch tier and the minor tier, e.g., a fix that touches a
security-relevant path is in the minor tier.

### Security-relevant paths

A change to one of these paths needs the owner's security review of that diff,
and the record says so. A path that ends with `/` covers every file below it,
including a new file. The list follows the human security review of the full
tier. It was built from searches of the code, and a test in
`tests/test_release_documentation.py` repeats those searches and fails when a
file that they find is not covered.

- Code that starts a child process or builds its arguments or environment:
  `src/sdr_grader/input/`, which holds `shell_out.py`.
- Code that reads untrusted input or bounds it:
  - snapshots and their embedded JSON: `src/sdr_grader/input/`,
    `src/sdr_grader/adapters/`, `src/sdr_grader/core/structure_limits.py` and
    `src/sdr_grader/rules/checks/_helpers.py`
  - rubric packs and suppression files from `--rubric` and `--suppress-config`:
    `src/sdr_grader/rules/yaml_io.py`, `src/sdr_grader/rules/rubric.py`,
    `src/sdr_grader/rules/params.py` and `src/sdr_grader/rules/suppression.py`
  - `--extra-input`, `--distribution-data` and snapshot folders for trends:
    `src/sdr_grader/cli/`, `src/sdr_grader/render/` and `src/sdr_grader/trend/`
- Code that builds an output path from user input or writes a report:
  `src/sdr_grader/cli/`.
- Code that escapes HTML, marks it as safe with `Markup`, sets `autoescape`, or
  holds a Content-Security-Policy: `src/sdr_grader/render/` and its templates,
  `src/sdr_grader/trend/` and its templates, `src/sdr_grader/core/grader.py`,
  `src/sdr_grader/rules/checks/naming.py` and
  `src/sdr_grader/rules/checks/schema_hygiene.py`.
- Plugin authority: `skills/` and `.claude-plugin/`.
- Every repository script, including the sanitizer for private data, the
  calibration and corpus scripts, and the release and security scripts that
  the workflows run: `scripts/`.
- Workflows, local actions, their scripts, Dependabot and the review rules:
  `.github/`.
- The hash-locked tooling that the workflows install: `requirements/`.
- Dependencies that a workflow or a user installs: the `dependencies` list,
  the `[dependency-groups]` table and the `[build-system]` table in
  `pyproject.toml`, and every locked package in `uv.lock` except the entry of
  `sdr-grader` itself.

The packaging is `pyproject.toml` outside those tables and the package data
that the wheel and sdist carry.

### What each tier needs

The minor tier needs every patch item. The full tier needs every patch and
minor item and the items in the [full tier](#full-tier) section. "When ..."
means that the item is needed only when that trigger applies, and the record
says whether it applied.

| Requirement | Patch | Minor | Full |
| --- | --- | --- | --- |
| Tier and tier test answers in the record | Yes | Yes | Yes |
| Automated gates of `release.yml` pass, including `Require complete release verification` | Yes | Yes | Yes |
| Changelog, version files and lock agree (`check_version_sync.py --tag`, `uv lock --check`) | Yes | Yes | Yes |
| Installed smoke checks of the built artifacts that the workflow runs | Yes | Yes | Yes |
| PyPI and GitHub release digests match after publication | Yes | Yes | Yes |
| Owner's go for the exact release commit before the tag push | Yes | Yes | Yes, as the full publication go |
| Actors named for the merge, the tag and each rerun | Yes | Yes | Yes, and also for restoring the `pypi` reviewer, approving the `pypi` deployment and removing the reviewer |
| Recovery procedure for a failed release run | Yes | Yes | Yes |
| Rules set aside named with the reason | Yes | Yes | Yes |
| Grade changes named in the record and the changelog | Yes | Yes | Yes |
| Release record | Patch record template | Minor record template | Full record template |
| Record finished | After the publication checks, before any announcement and before the next release | Before the tag push, with publication receipts added after | Before the tag push, with the gates that need the tag-built pair added while the run waits at `pypi`, and publication receipts added after |
| Run URLs of the stable required checks | No, the `main` ruleset enforces them | No, the `main` ruleset enforces them | Yes |
| Fresh generator snapshots | No | When input handling or an adapter changed | Yes, when input handling or an adapter changed |
| Private compatibility-cohort attestation | No | When input handling or an adapter changed | Yes |
| Sibling `sdr-visualizer` parity and color-pack comparator | No | When shared code or a shared contract changed | Yes, or not applicable with the reviewed diff and reason |
| Owner's live check with a real generator | No | When code that starts a generator changed | Yes, when code that starts a generator changed |
| Strict plugin and clean local marketplace smoke | No | When plugin or skill files changed | Yes |
| Remote Claude marketplace install after publication | No | When plugin or skill files changed | Yes |
| GitHub Pages shows the tag and the six synthetic examples | No | When rendering, templates or examples changed | Yes |
| Calibration-cohort attestation | No | No | Yes |
| Candidate-bound run of `scripts/calibrate_thresholds.py` on the admitted cohort | No | No | When a threshold, severity or weight of an existing rule changed, or a new rule was added |
| Owner's security review of the diff | No | When a security-relevant path changed | Yes, as the human security review |
| Beta validation and exit decision | No | No | Yes |
| Source/tag-preparation authorization | No | No | Yes |
| Immutable candidate verification record | No, the workflow gates run | When the packaging changed | Yes |
| Fresh evidence about hosted controls | No, the controls stay on | No, the controls stay on | Yes |
| History and namespace scan | No | No | Yes |
| Human security review | No | No | Yes |
| Publication go with 24-hour expiry | No | No | Yes |
| Required reviewer restored on `pypi` before the tag push and removed after publication | No | No | Yes |
| 48-hour soak | No | No | Yes |
| Post-48h private security clearance | No | No | Yes |
| Final readiness audit | No | No | Yes |
| Announcement decision | Separate decision, if any | Separate decision, if any | Separate decision |

### Rules for every tier

- **Automated gates.** The jobs and steps of the release workflow run in every
  tier, in the same order. No tier skips or weakens one.
- **Hosted controls.** The hosted security controls listed under
  [Hosted controls](#hosted-controls) stay on in every tier. A patch or minor
  release does not collect fresh evidence about them. No tier turns off or
  loosens a control.
- **One person.** The owner is the only reviewer. One person may hold every
  role that this checklist names, e.g., author, reviewer and authorizer. The
  record says so once.
- **Tag publishes.** The owner's go for the exact release commit comes before
  the tag push. In the patch and minor tiers the tag push publishes with no
  further approval, so a gate that the workflow does not check must be met,
  or set aside in the record, before the push. The full tier keeps that rule
  for every gate except those that need the tag-built pair. No rule asks a person to approve an environment in the
  patch or minor tier. In the full tier the owner restores a required
  reviewer on `pypi` before the tag push, so that the gates that need the
  tag-built pair run before publication, and the owner's approval of that
  deployment is the last stop.
- **Actors.** The record names who merged the release PR, who created the tag,
  who signed it and with which key, who pushed it, and who started each rerun.
  When a tool or a helper did a step for the owner, the record says so in that
  one place. It does not also say that the owner did that step. In the full
  tier the record also names who restored the reviewer on `pypi`, who
  approved the `pypi` deployment, and who removed the reviewer.
- **Rules set aside.** When a release goes ahead while a rule of its tier is
  not met, the record lists that rule under "Rules set aside" with the reason
  and the owner's decision. Nothing is set aside without a word. In the minor
  and full tiers this list is written before the tag push. A rule
  of the tier that shows pending in a published record, and is not on this
  list, is a fault in the record.
- **Contracts.** A release that loosens a published budget, limit or contract
  is in the full tier. If it is not, the record names the conflict and the
  owner's decision.
- **Recovery.** The [recovery procedure](#recovery-procedure) holds in every
  tier. The record lists each attempt of the release run with the row of the
  recovery table that it used.
- **Timing.** The patch record may be finished after the publication checks.
  It must exist before any announcement and before the next release. The minor
  and full records keep the timing of the full rules. The gates are met, or set
  aside in the record, before the tag push, and the publication receipts are
  added after publication. In the full tier the gates that need the tag-built
  pair are the one exception. They are met while the tag run waits at the
  restored `pypi` reviewer, before the owner approves that deployment.
- **Announcement.** An announcement is a separate decision in every tier. It
  needs the finished record of the release and a recorded owner decision with
  the exact copy. A patch or minor announcement may claim no more than the
  current scoped public preview. An announcement of a broader grading claim
  needs the full tier, whatever the version number.

## Patch tier

A patch needs only the patch items in the table above. It needs no soak, no
beta evidence, no private corpus run, no sibling review, no announcement
decision and no sign-off by several roles.

### Patch record template

```markdown
# <version> patch record

- Tier: patch. Tier test answers: 1 no, 2 no.
- Version and tag: <version>, `v<version>`, tag object `<SHA>`
- Commit: `<40-character SHA>`
- Release workflow run: <URL>, attempt <n>; `Require complete release verification` passed
- Reruns: none, or each attempt with the row of the recovery table that it used and who started it
- Changelog, version files and lock: agree (`check_version_sync.py --tag`, `uv lock --check`)
- Digest check: the PyPI and GitHub release SHA-256 digests match (wheel `<SHA-256>`, sdist `<SHA-256>`)
- Owner's go: <who, when and where>
- Actors: release PR merged by <who>; tag created by <who>, signed with <key>, pushed by <who>; reruns started by <who>. One person held every role.
- Grade changes: none, or each rule whose results change, as the changelog names them
- Rules set aside: none, or each rule with the reason
```

## Minor tier

A minor release needs the patch items and each check below whose trigger
applies. The record says which triggers applied, and it gives the evidence for
each check that ran. The [release commit](#the-release-commit) alone sets off
no trigger.

### Minor record template

Copy the patch record template, change its first two lines to the minor tier,
and add this table:

```markdown
| Trigger | Applied? | Check and evidence |
| --- | --- | --- |
| Input handling or an adapter changed | yes or no | Fresh generator snapshots and the private compatibility-cohort attestation |
| Shared code or a shared contract with `sdr-visualizer` changed | yes or no | Sibling `sdr-visualizer` parity and color-pack comparator |
| Code that starts a generator changed | yes or no | Owner's live check with a real generator |
| Plugin or skill files changed | yes or no | Strict plugin and clean local marketplace smoke, and the remote Claude marketplace install after publication |
| Rendering, templates or examples changed | yes or no | GitHub Pages shows the tag and the six synthetic examples |
| A security-relevant path changed | yes or no | Owner's security review of the diff, with the paths and the result |
| The packaging changed | yes or no | Immutable candidate verification record |
```

## Full tier

The full tier keeps every rule below. It needs the patch items and every minor
check whose trigger applies.

### Full record template

Copy every checkbox item of the full tier sections below into the record, with
the lines of the patch record template and the trigger table of the minor
record template. Before version selection, use
`docs/releases/next-readiness.md` with identity fields explicitly pending, and
rename it when the candidate is selected. Complete the record against one
immutable release commit.

### Claim and evidence scope

A full-tier announcement, in either scope below, requires current publication,
hosted-control, security, plugin, beta, compatibility, final-audit, and 48-hour
soak evidence. Missing or stale evidence means **Hold**, including for a public
preview.

- **Scoped public preview:** provisional, versioned maintainer-judgment grades;
  the default packs contain 30 rule definitions, with 26 applicable to each
  platform. Without the administration evidence, the four AA
  administration rules are explicitly unassessed. So is CALC-003 for each AA
  export with calculated metrics, because `aa_auto_sdr` gives no complexity
  score. Then AA assesses 21 of its 26 rules. These are snapshot checks, not a complete platform audit.
  A current candidate-bound attestation
  of zero admitted calibration entries is acceptable only with that limitation
  prominent in the public copy. Compatibility evidence is not calibration.
- **Broader grading claims:** additionally require an independently reviewed
  healthy/unhealthy outcome model and evaluation supporting each claimed rule,
  platform, population, and grade interpretation. Admitting snapshots or
  reporting threshold distributions alone does not meet this gate.
- **Environment claims:** distinguish the Python installation requirement from
  the verified environment matrix. Record actual OS, Python, exporter, and
  workflow versions; unverified Windows, later Python, and live-generator
  workflows cannot be advertised as verified.

Record the intended announcement scope, exact proposed copy, unresolved risks,
and permitted claims. A completed soak is evidence for the human decision,
never automatic announcement approval.

### Candidate identity

- [ ] Version: `________`
- [ ] Candidate commit SHA (40 characters): `________`
- [ ] Annotated tag to create only after source/tag-preparation authorization: `v________`
- [ ] Package/plugin/marketplace version: `________`
- [ ] Bundled pack version: `________`
- [ ] JSON schema version: `________`
- [ ] Announcement scope and proposed copy: `________`
- [ ] Evidence revision and durable evidence location: `________`
- [ ] Verified environment/workflow matrix: `________`
- [ ] Candidate is the reviewed `main` commit and the working tree is
      clean.
- [ ] `python3 scripts/check_version_sync.py --tag v<version>` passes.
- [ ] No code, workflow, manifest, pack, generated example, or hosted
      control changed after the final evidence run.

### Required checks

Record the successful run URLs for these stable checks:

- [ ] `Lint`: `________`
- [ ] `Tests / Python 3.11`: `________`
- [ ] `Tests / Python 3.12`: `________`
- [ ] `Tests / Python 3.13`: `________`
- [ ] `Tests / Python 3.14`: `________`
- [ ] `Examples drift`: `________`
- [ ] `Version identity`: `________`
- [ ] `Dependency review`: `________`
- [ ] `CodeQL / Python`: `________`
- [ ] `Public README and installed wheel`: `________`
- [ ] `actionlint`: `________`
- [ ] `lockfile`: `________`
- [ ] `dependabot-policy`: `________`
- [ ] Cross-repository color-pack contract comparator against the exact grader
      and visualizer candidate commits, including mirrored text/non-text
      contrast-pair gates: `________`
- [ ] Linked green sibling `sdr-visualizer` PR or commit from the same release
      cycle (URL and SHA): `________`
- [ ] Strict plugin and clean local marketplace smoke: `________`
- [ ] Private compatibility-cohort attestation and entry count: `________`
- [ ] Calibration-cohort attestation and admitted entry count: `________`
- [ ] Candidate-bound run of `scripts/calibrate_thresholds.py` on the admitted
      cohort, when a threshold, severity or weight of an existing rule changed
      or a new rule was added: `________`
- [ ] Aggregate beta validation and exit decision (see `BETA_VALIDATION.md`):
      `________`

An unavailable, inconclusive, skipped, or stale check is a failure. The
private corpus stays outside Git and public CI; its aggregate evidence must
identify the candidate, tool version, corpus revision, compatibility count,
and calibration-admitted count without customer identifiers, stable
fingerprints, raw scores, or local paths. A compatibility pass is not
calibration evidence.

Color-pack changes are a paired release gate. The comparator must prove exact
equality of the ordered catalog, every ordered source-swatch list, and the
required semantic-role list exported by both repositories. The linked sibling
PR or commit must be green in the same release cycle. Do not publish a
one-sided grader or visualizer color-pack change. If no color-pack contract
changes, record these paired gates as not applicable with the reviewed diff
and rationale; do not inherit an unrelated companion release as a gate.

### Artifact evidence

The tag workflow builds the release pair itself; it does not ingest a locally
approved pair. Pretag builds are disposable engineering verification, not the
immutable candidate for beta or for the publication go.

#### Source/tag-preparation authorization

- [ ] Reviewed source SHA, version, and source-check run URLs: `________`
- [ ] Authorizer and authorization timestamp: `________`
- [ ] The authorization is the publication go. The tag run publishes the
      tag-built pair only when every gate of the workflow passes and the
      owner approves the deployment at the restored `pypi` reviewer.
- [ ] Before the tag push, the owner restores a required reviewer on the
      `pypi` environment for this release, so that the tag run waits there
      while the beta round and the other gates that need the tag-built pair
      run on the exact pair. A full tier tag is never pushed without it.

Create the authorized tag from the reviewed source. The tag run builds,
validates and attests its wheel/sdist, creates the immutable draft, then runs
the installed and plugin checks and the README link check. In the patch and
minor tiers, when they pass, it uploads to PyPI, verifies the PyPI bytes and
publishes the draft, with no stop. In the full tier the run waits at the
reviewer that the owner restored on `pypi`. Retrieve that run's exact pair and
manifest for independent verification and prospective beta testing while it
waits. The [publication go](#publication-go) gives the full order, up to the
removal of the reviewer after publication. Neither the authorization to
prepare a tag nor a successful draft creation is an announcement approval.

#### Immutable candidate verification

- [ ] Tag workflow run URL, attempt, source SHA, and retained artifact IDs:
      `________`
- [ ] Command in that run was exactly `uv build --no-sources
      --no-build-isolation --clear --no-create-gitignore`; the log says the
      wheel was built from the source distribution.
- [ ] Exactly one wheel and one sdist were produced.
- [ ] `scripts/verify_release_artifacts.py` passed and its JSON evidence
      is attached to the draft release.
- [ ] Wheel SHA-256: `________`
- [ ] Sdist SHA-256: `________`
- [ ] Wheel inventory tree SHA-256: `________`
- [ ] Sdist inventory tree SHA-256: `________`
- [ ] Wheel and sdist installed outside the checkout on Python 3.11 and
      3.12; retain actual interpreter version, executable identity, OS, and
      installer version for each environment, not just the requested matrix.
- [ ] Installed `sdr-grader --version`, CJA HTML+JSON, AA HTML+JSON,
      bundled packs/templates/CSS/data, and packaged Claude resources
      passed.
- [ ] Wheel and sdist produced byte-identical CJA/AA HTML+JSON outputs.
- [ ] GitHub attestation subject digests, issuer, repository, workflow,
      and candidate SHA match the evidence: `________`
- [ ] Beta protocol and coverage were approved prospectively; independent beta
      used this exact retained pair and has a signed exit in `BETA_VALIDATION.md`.

Never rebuild this pair after its immutable-artifact evidence. A failed candidate is discarded; do not
move or reuse a published tag or version.

### Hosted controls

Save the before/after JSON or screenshots in the restricted release
evidence store. A repository file is not proof that a hosted setting is
effective.

- [ ] Repository description, homepage, and topics are correct.
- [ ] Private vulnerability reporting is enabled and a non-admin view
      exposes the Security policy/reporting route.
- [ ] Secret scanning and push protection are enabled.
- [ ] Dependency graph, Dependabot alerts, and security updates are
      enabled; no high/critical item is unresolved.
- [ ] A `main` ruleset requires pull requests, conversation resolution,
      and the stable checks above, prevents force pushes/deletion, and
      applies to administrators except for a narrow emergency bypass.
- [ ] A tag ruleset protects `v*` creation/update/deletion and prevents
      tag reuse.
- [ ] Both tag rulesets are active. The "Protect release tags" ruleset
      forbids deleting, force pushing and updating a `v*` tag and has no
      bypass. The "Restrict release tag creation to owner" ruleset lets
      only the owner's account create a `v*` tag.
- [ ] The `pypi` environment allows only release tags and has no required
      reviewer. PyPI trusted publishing names this repository,
      `release.yml`, and environment exactly; no long-lived PyPI token
      exists.
- [ ] The `github-release` environment allows only release tags and has no
      required reviewer.
- [ ] CODEOWNERS review is required where intended.
- [ ] Code of Conduct, enforcement route, Security policy, issue
      templates, and community profile are visible publicly.
- [ ] The maintainer has recorded the ruleset/environment IDs and a
      second verified recovery path before enforcement.

The two environment items describe the standing state. Collect their evidence
before the owner restores the reviewer on `pypi` for this release. That
reviewer is the one planned change to a hosted control in the full tier, and
the owner removes it after publication, as the publication go says.

### History and namespace scan

- [ ] Scan every reachable commit and tag, not only the working tree.
- [ ] Inspect `git lfs ls-files --all`, if LFS is configured.
- [ ] Inspect current and historical GitHub release assets and source
      archives.
- [ ] Inspect wheel/sdist member inventories and the public package
      namespace for every published version.
- [ ] Inspect plugin/marketplace archives and installed caches.
- [ ] Record each scanner/tool version and immutable build identity:
      `________`
- [ ] Resolve every high-confidence result. Each suppression names an
      owner, rationale, and expiry.
- [ ] Rotate a suspected live credential before history cleanup or
      disclosure investigation.
- [ ] Human security review covers HTML execution, sanitization,
      diagnostics, plugin authority, artifact inventory/provenance, and
      private-corpus handling: `________`

Confirmed private artifacts, live credentials, unexplained
high-confidence results, or unresolved high/critical advisories block
publication.

### Publication go

The owner's go for the exact release commit comes before the tag push,
because the tag push publishes. Before the go, complete the candidate-bound
private attestations, the hosted-control evidence, the history and namespace
scan, the human security review, and every other applicable gate that does not
need the tag-built pair. The beta round and the other gates that need the pair,
such as the immutable candidate verification, cannot run before the tag push,
because only the tag run builds that pair. So in the full tier the run waits
for them at the `pypi` environment, in this order.

1. The owner gives the go for the exact release commit.
2. The owner restores a required reviewer on the `pypi` environment.
3. The owner, or a helper on the owner's go, pushes the signed tag on that
   commit.
4. The tag run builds the pair, creates the draft, passes its checks, and
   waits at `pypi`.
5. The beta round and the other gates that need the pair run on the exact
   pair that the tag run built.
6. The owner approves the `pypi` deployment.
7. The run uploads to PyPI, verifies the PyPI bytes, and publishes the GitHub
   release.
8. The owner removes the reviewer from `pypi` again.

The owner's approval of the `pypi` deployment is the last stop in the full
tier. The owner approves only when every gate of the full tier is met, or was
named under "Rules set aside" before the tag push. If a gate fails while the
run waits, the owner rejects the deployment. Nothing is published, and the
candidate is discarded. The `github-release` environment allows only release
tags and has no required reviewer in any tier. So after the approval the run
publishes the GitHub release through it with no further stop.

A tag pushed in the full tier without the restored reviewer publishes at once,
before the beta round or any other gate that needs the pair can run. So the
owner does not push the tag until the reviewer is in place. The go expires
after 24 hours if the tag is not pushed. Any candidate change, and any control
change other than the planned reviewer on `pypi`, invalidates it.

- [ ] Owner who gave the go: `________`
- [ ] Time of the go: `________`
- [ ] Candidate SHA: `________`
- [ ] Gate/evidence revision: `________`
- [ ] Artifact digests of the tag run, recorded while the run waits at
      `pypi`, before the owner approves the deployment: `________`
- [ ] Each gate of the full tier is met, or the record names it under "Rules
      set aside" with the reason and the owner's decision: `________`
- [ ] Required reviewer restored on the `pypi` environment before the tag
      push, by whom and when: `________`
- [ ] Push the signed tag on that exact commit; the tag run publishes the exact
      bytes that it built; do not rebuild or substitute a local pair.
- [ ] Owner who approved the `pypi` deployment, and the time, after every gate
      that needs the tag-built pair was met: `________`
- [ ] Reviewer removed from the `pypi` environment after publication, by whom
      and when: `________`
- [ ] PyPI bytes, GitHub release bytes, attestations, and clean Python
      3.11/3.12 installs match the candidate.
- [ ] Remote Claude marketplace install and summary/findings/show/compare
      operations pass.
- [ ] GitHub Pages shows this published tag and all six synthetic examples
      generated from it; check the landing page and report links after deploy.

### Announcement approval

Start the 48-hour soak only when PyPI, GitHub, provenance, and the remote
plugin are simultaneously live and healthy.

- [ ] Release commit, annotated tag object, and artifact digests: `________`
- [ ] Frozen monitor revision and candidate configuration digest: `________`
- [ ] Start checkpoint: `________`
- [ ] `+4h` checkpoint: `________`
- [ ] `+24h` checkpoint: `________`
- [ ] `+48h` checkpoint: `________`
- [ ] No observation gap exceeded four hours; measured maximum: `________`
- [ ] Complete timeline URL, SHA-256, and durable retained copy: `________`
- [ ] Post-48h owner-only private security clearance (at most two hours old):
      `________`
- [ ] Inbound reports were triaged with severity and recovery class.
- [ ] Final readiness audit path: `________`
- [ ] Exact permitted claims and announcement scope: `________`
- [ ] Announcement approver, timestamp, candidate SHA, and evidence revision:
      `________`

The reusable `.github/workflows/release-soak.yml` reads the reviewed
`.github/release-soak/candidate.json`. It ships inactive: merging preparation
work must not begin an observation window. See [the soak runbook](RELEASE_SOAK.md)
for activation, authenticated start proof, evidence retention, and finalization.

Bind three identities separately: the published release commit, the earlier
reviewed monitoring implementation commit, and the frozen activation/main
revision containing the candidate configuration. Verify monitoring code against
its pinned implementation commit; retain the configuration digest. Freeze main,
monitoring code, and applicable hosted controls throughout observation. Changes
invalidate the window rather than inheriting observations from another revision.
Before activation, save and pause only dependency auto-merge and drain its
in-flight runs as described in [the automation procedure](DEPENDABOT_AUTOMATION.md#frozen-main-release-window).
Keep required checks and security scans enabled. Restore the recorded automation
state only after the human decision or abandonment, retaining the restoration
receipt outside the frozen branch during observation.

GitHub scheduled runs are best-effort and have skipped for 5–13 hours. During a
window, run the external driver in
[the soak runbook](RELEASE_SOAK.md#keep-observations-within-the-gap-limit).

Start evidence must prove that all required public surfaces actually passed; the
48 hours run from that successful observation, not from publication time or a
configured clock value alone. New or updated grader issues block until a
maintainer applies `soak-triaged-nonblocking` or `soak-triaged-resolved`. Every
new update requires
fresh triage; an old disposition must not excuse a newly reported regression.

A failed workflow run does not count as an observation. Infrastructure-only
failures need an owner disposition bound to this release/window/run and cannot
excuse an excessive gap. Release-health failures restart observation after
repair. Never rerun a failed observation: use a new manual dispatch so the failed
attempt remains visible. Missing, skipped, duplicate, or failed required jobs
cannot establish a completed checkpoint, including the current finalizing run.

The workflow token cannot establish private vulnerability-report or secret-
scanning clearance. Finalization requires a separate owner-authenticated,
post-48h clearance, no more than two hours old, containing aggregate counts
only. Refresh it if it expires before the human announcement decision.

Retain the complete timeline and digest durably in the reviewed evidence
location, not only in expiring workflow artifacts. Automated `SOAK_COMPLETE`
means observation evidence is ready for review. It is not an announcement GO,
a claim that live Adobe flows passed, or a waiver of the final readiness audit.
The release owner records the final audit and a separate approval with the exact
candidate, evidence revision, timestamp, scope, and permitted announcement copy.

In the full tier, do not announce while any release, security, control,
calibration, plugin, or soak evidence is missing or stale.

## Recovery procedure

This procedure holds in every tier. Before each rerun of a failed release run,
find the observed state in the release-state recovery table below and use only
the recovery that its row permits, with the kind of rerun that the row names.
The release record lists each attempt with the row that it used.

GitHub offers three kinds of rerun, and they treat the run differently:

- A complete rerun ("Re-run all jobs", or `gh run rerun <run>`) runs every job
  again in a new attempt. GitHub removes the artifacts of the earlier attempts,
  so the retained pair of attempt 1 is gone. `Build immutable distributions`
  runs only in attempt 1, so it does not run again. `Recover immutable
  artifacts` takes the pair from the exact GitHub draft, verifies its identity
  and provenance, and keeps attempt-qualified copies for the other jobs. A
  complete rerun therefore works only when the exact draft exists.
- A rerun of the failed jobs ("Re-run failed jobs", or `gh run rerun <run>
  --failed`) keeps the artifacts and runs the failed jobs and the jobs that
  depend on them. A job that is not run again keeps its earlier result. In
  practice, a dependent job whose condition requires the success of such a
  job was skipped again: `Publish GitHub release` in attempts 3 and 4 of the
  1.8.0 run, and `Create immutable GitHub draft` in attempts 2 to 4 of release
  run 46560107482. GitHub does not document why. Do not use this kind of rerun for a
  job behind such a condition. It works for the public verifiers and the
  terminal job, whose conditions are `always() && !cancelled()` or `always()`,
  as attempt 6 of the 1.8.0 run showed.
- A rerun of one job (`gh run rerun --job <id>`) acts like a rerun of the
  failed jobs. It left `Create immutable GitHub draft` skipped in attempt 4 of
  release run 46560107482.

In the patch and minor tiers a complete rerun uploads and publishes with no
stop when its gates pass, because no environment waits for a person. In the
full tier the reviewer stays on `pypi` until the run has published, so a
complete rerun before publication stops at it again. The owner approves that
deployment again only when every gate of the full tier still holds. Before you
start a complete rerun in any tier, check these things by hand:

- The observed state matches the row that you use, i.e., the PyPI files and
  their digests, and the draft with its assets.
- The cause of the failure is understood and is outside the candidate, e.g.,
  a transient service fault. A failure that points at the candidate bytes
  means a new version, not a rerun.
- The owner's go for this release still holds: the commit and the controls
  have not changed since the go, apart from the planned reviewer on `pypi` in
  the full tier.

The release workflow creates the exact draft right after the build, before
every verifier. Each verifier job, i.e., both smoke jobs and the README link
check, needs the draft job, so none starts before the draft job ends. A failure
of a verifier or a later job therefore leaves a draft, and a complete rerun
recovers the same bytes from it. When the draft job itself fails, the smoke
jobs still run on the run artifacts, and the upload stays skipped.

The first release made with this order is also its first real test on a GitHub
runner, together with the README link check through raw files. Its release
record says how both went: whether the draft came before every verifier, and
whether the link check passed at once, after retries, or not at all.

Before changing a rule or environment, export its current configuration
and record its numeric ID. Confirm that the maintainer can still reach
repository settings through an independent authenticated session.

If a required-check rename or ruleset error blocks maintenance:

1. Prefer a normal pull request that restores the expected check name.
2. If that is impossible, use only the named maintainer emergency
   bypass on the affected ruleset.
3. Restore the saved configuration or correct the single affected rule;
   do not disable unrelated scanners or tag protection.
4. Record the actor, time, reason, before/after state, and recovery
   commit.
5. Re-enable enforcement immediately and verify from a non-admin/public
   view.

If publication partially succeeds, leave the GitHub release in draft,
classify the PyPI result, and follow the release-state recovery table.
Do not reuse the version. Yank an unsafe package and publish security
guidance when the defect affects privacy or security.

| Observed state | Permitted recovery |
| --- | --- |
| No exact GitHub draft exists, and no candidate files are on PyPI. A job before the draft failed: the candidate check, the build, or the draft job itself | Stop, and rerun nothing. A complete rerun removes the retained pair, and no draft exists to recover it from, so it would fail without a rebuild. A rerun of the failed jobs is not a proven recovery here. Fix the cause, keep the tag, and release a new version from a new commit. Never move or reuse the tag. |
| No candidate files on PyPI; GitHub release is still a draft with the exact candidate assets | Run a complete rerun. Recovery verifies the draft distributions' tag-bound provenance and retained SHA-bound evidence, the smoke jobs and the README link check run again on the same bytes, and the normal publication path uploads them. |
| Some candidate files exist on PyPI, every existing digest matches, and the exact GitHub draft exists | Run a complete rerun. Recovery verifies the draft distributions' provenance and evidence; the digest gate permits only the missing candidate file to upload, then publication continues. |
| All candidate files exist on PyPI, every digest matches, and the exact GitHub draft exists | Run a complete rerun. Recovery verifies the draft distributions' provenance and evidence; upload is skipped and publication continues against the same bytes. |
| Any PyPI filename or digest differs from the frozen candidate | Stop. Do not upload, publish the draft, move the tag, or reuse the version. Classify the incident and choose a new version only after review. |
| GitHub release is public but endpoint verification fails | Rerun the failed jobs only. The public verifiers recover the published assets read-only, and the terminal job checks every attempt. Compare PyPI, GitHub, and evidence digests; never rebuild or replace assets. Fix forward or yank if the security classification requires it. |

On reruns, `Recover immutable artifacts` alone receives repository write access
for draft visibility. It selects the original retained candidate/evidence pair
first, or verifies frozen release assets when those artifacts are unavailable.
Recovery copies use attempt-qualified names and never overwrite the originals.
GitHub removes run artifacts during a full rerun; their prior presence does not
guarantee availability. Production must recover the exact frozen release assets
when no retained pair remains, or fail without rebuilding.
Every consumer validates manifest identity and provenance bound to repository,
source ref/SHA, and `release.yml` before executing package code. Smoke jobs use
read-only access. Public verifiers independently recover published assets with
read-only access, even when a publication dependency was skipped.

The terminal `Require complete release verification` job requires explicit success
for both artifact Python versions, frozen plugin smoke, prepublication README,
PyPI publication verification, and both public-install Python versions. It
checks every attempt of the same run and frozen SHA. A newer failed, skipped,
cancelled, or incomplete job supersedes an older success. Missing, ambiguous,
or unavailable API evidence fails closed; workflow color alone is not proof.

After a successful PyPI upload, version-specific metadata may take time to
propagate. The postpublication verifier allows up to five minutes for that
endpoint, with at most 16 attempts and backoff capped at 30 seconds. Ordinary
missing links remain immediate failures; digest or content mismatches are never
retried as propagation failures. Keep the GitHub release in draft if this bound
is exhausted and classify the observed PyPI state before recovery.

After matching public bytes and provenance are established, exact-version
installation discovery gets at most six attempts, five ten-second delays, and
a 120-second process timeout per attempt. Only the pinned uv diagnostic for the
requested version being absent permits retry, with refreshed index metadata.
Other resolver errors, wrong installed versions, and identity mismatches fail
immediately. Ordered installation diagnostics remain in attempt-qualified
artifacts. These recovery changes do not alter grading behavior.

A dispatch of `release.yml` is always a nonpublishing harness; only tag pushes
can publish. Use the checked-out version and a named scenario, for example
`gh workflow run release.yml --ref main -f version=1.2.9 -f scenario=success`.
Run all-jobs, failed-only, and individual-job reruns against the original run;
preserve job IDs, attempts, immutable hashes, and explicit negative outcomes.
The harness also saves its initial distributions and manifest under an exact
repository/run/source-SHA cache key and checks that the save succeeded. Full
reruns restore that same entry without prefix fallback, then validate provenance
and manifest identity before execution. A missing cache fails closed. This
backup is harness-only; production uses frozen release assets.
Harness fixture endpoint evidence does not substitute for public v1.3.0 checks.

Release workflow revisions are frozen into each tag. A fix merged after a tag
cannot change that tag's historical workflow run or make it load a new local
action. Apply this recovery path only to future tags that contain it; preserve
older red runs as incident evidence and use a new main-branch verification or
soak run to prove the fix.

## Reference-policy 2.1 implementation verification

For package 1.4.0, verify both platforms/packs, mixed and excluded-only findings,
exact denominator/threshold behavior, complete escaped diagnostics, legacy packs,
and preserved canonical references with the offline reference-policy fixtures.
Run the historical compatibility comparator with the separate exact policy
expectations; preserve old baseline artifacts. Report schema stays 1. Existing
snapshots require no re-export, credentials, Adobe API collection, exporter
changes, or exporter-evidence source gates. U6 visualizer wording is independent
and does not gate the grader policy release. Paired color-pack gates apply when
color-pack contracts change; this release changes none.

Local implementation verification does not publish a release or establish
hosted controls, attestations, private-cohort admission, or the publication go.
Complete applicable publication gates above separately for an immutable candidate.
