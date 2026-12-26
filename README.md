# sdr-grader

[![PyPI](https://img.shields.io/pypi/v/sdr-grader)](https://pypi.org/project/sdr-grader/)
[![Tests](https://github.com/brian-a-au/sdr-grader/actions/workflows/test.yml/badge.svg)](https://github.com/brian-a-au/sdr-grader/actions/workflows/test.yml)
[![Lint](https://github.com/brian-a-au/sdr-grader/actions/workflows/lint.yml/badge.svg)](https://github.com/brian-a-au/sdr-grader/actions/workflows/lint.yml)
[![Version Sync](https://github.com/brian-a-au/sdr-grader/actions/workflows/version-sync.yml/badge.svg)](https://github.com/brian-a-au/sdr-grader/actions/workflows/version-sync.yml)
[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue.svg)](https://www.python.org/downloads/)
[![Coverage](https://img.shields.io/badge/coverage-99%25-brightgreen.svg)](https://github.com/brian-a-au/sdr-grader/tree/v1.12.3/tests)
[![Ruff](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/astral-sh/ruff/main/assets/badge/v2.json)](https://github.com/astral-sh/ruff)
[![uv](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/astral-sh/uv/main/assets/badge/v0.json)](https://github.com/astral-sh/uv)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](https://github.com/brian-a-au/sdr-grader/blob/main/LICENSE)

A deterministic, rule-based linter for Adobe Customer Journey Analytics
(CJA) and Adobe Analytics (AA) implementations. It consumes JSON snapshots
from [`cja_auto_sdr`](https://github.com/brian-a-au/cja_auto_sdr) and
[`aa_auto_sdr`](https://github.com/brian-a-au/aa_auto_sdr), evaluates them
against a versioned YAML rubric, and produces a self-contained HTML report
card plus machine-readable JSON.

> **Not affiliated with Adobe.** sdr-grader is an independent open source
> project. It is not affiliated with, endorsed by, sponsored by, or supported
> by Adobe Inc. Adobe, Adobe Analytics, and Customer Journey Analytics are
> trademarks of Adobe Inc. They are used here only to name the products this
> tool works with. For help with Adobe products, contact Adobe support.

These instructions match this source version. For the published package, use
the documentation linked from the [latest release](https://github.com/brian-a-au/sdr-grader/releases/latest).
Version-pinned links and examples become available when that version is released.

File and directory grading make no network requests or Adobe API calls: the
same input and rubric always produce the same grade. The convenience modes
`--dataview` and `--rsid` are different: they launch a child generator, and
that child calls Adobe APIs before the local grader runs.

## Public preview scope

This project is in public preview. A grade is a review aid, not certification.
The bundled thresholds and severities reflect maintainer judgment, and no
implementation has been admitted to grading calibration yet. Review each finding
against the source implementation before you change a production configuration.

The default packs run 26 checks for AA and 26 for CJA, from a shared catalog of
30. The checks read configuration only, so they do not confirm runtime event-ID
delivery or product binding. The report marks any check it could not assess.
Component-scoped suppression (`components:` in `.sdr-grader.yaml`) is recorded
but not applied. See the
[platform coverage guide](https://github.com/brian-a-au/sdr-grader/blob/v1.12.3/docs/PLATFORM_COVERAGE.md)
for the full check list.

The tool is verified on Ubuntu with Python 3.11 through 3.14. Other platforms
and later Python versions are not yet verified. The package installs on Python
3.11 or newer.

**See what the rubric marks healthy. Review what to fix.**

<a href="https://raw.githubusercontent.com/brian-a-au/sdr-grader/main/.github/assets/grader-showcase.png">
  <img src="https://raw.githubusercontent.com/brian-a-au/sdr-grader/main/.github/assets/grader-showcase.gif" width="1120" height="720" alt="SDR Grader demo: an A-grade CJA report at 100%, mixed category scores in a separate diagnostic example, a high-severity finding with remediation, and an A-grade Adobe Analytics report at 100%.">
</a>

*21-second loop · Actual report excerpts from independent synthetic snapshots.
Click the animation for a still image.* Explore the complete
[synthetic CJA report with no findings](https://brian-a-au.github.io/sdr-grader/grade-cja-clean.html),
[diagnostic CJA report](https://brian-a-au.github.io/sdr-grader/grade-cja-messy.html),
or [synthetic AA report with no findings](https://brian-a-au.github.io/sdr-grader/grade-aa-clean.html).

## What it grades

`sdr-grader` checks schema hygiene, naming consistency, segment complexity,
calculated metric maintainability, attribution coverage, and governance posture.
Choose `strict` for tighter thresholds or `pragmatic` for the same checks with
more forgiving thresholds and severities.

Three more packs are standalone and selected by name. A standalone pack scores
only its own rules, so its score is not comparable with a default pack score.

- `--pack aa-admin` grades Adobe Analytics administration evidence alone. The
  same rules are also part of `strict` and `pragmatic`. See
  `docs/AA_ADMIN_INPUT.md` in the repository.
- `--pack ai-readiness` grades whether names and descriptions are good enough
  to serve as context for AI agents. See the
  [example AI readiness report](https://brian-a-au.github.io/sdr-grader/grade-cja-ai-readiness.html)
  and `docs/AI_READINESS.md` in the repository.
- `--pack ossie-portability` grades how much of an implementation survives
  conversion to an Apache Ossie semantic model, from outcomes a converter
  reports through `--extra-input ossie_portability=FILE`. Without that file its
  rules are reported as not assessed. See `docs/OSSIE_PORTABILITY_INPUT.md` in
  the repository.

Rules assess the data in your snapshot. Unresolved references stay visible in the
report. A reference from a calculated metric to a segment is not scored when it
is explicitly typed, because the snapshot alone cannot establish whether the
segment is available or valid. This also leaves genuinely invalid references of
that kind unscored. Other reference penalties still apply. See the
[reference grading policy](https://github.com/brian-a-au/sdr-grader/blob/v1.12.3/docs/REFERENCE_GRADING_POLICY.md)
for eligibility and diagnostic details.

Optional checks can use operator-supplied JSON alongside the snapshot; see
[Supplementary inputs](#supplementary-inputs).

## How it grades

1. **Adapt** the platform snapshot into a normalized implementation.
2. **Run rules** from the selected rubric pack.
3. **Score** each weighted category from fired and available severity.
4. **Assign a letter** using the pack's descending grade-scale bands.

Penalties apply per failed rule, so removing some entries from a mixed finding
may leave its score unchanged. For consistent trends and comparisons, regrade
historical snapshots with the same package and rubric, and review CI thresholds
when upgrading. See the
[scoring implementation](https://github.com/brian-a-au/sdr-grader/blob/v1.12.3/src/sdr_grader/core/grade_calc.py)
for details.

## First local grade

This auth-free quickstart grades a tagged synthetic fixture, so you can confirm
the installation before using production data or configuring Adobe credentials.
It requires Python 3.11 or newer. The commands are verified on Ubuntu with
Python 3.11 through 3.14; the macOS path has historical local exercise on Python
3.12, and the Windows commands are unverified guidance.

Install the released grader with `uv` (or use `pipx` or another isolated Python
tool installer):

```bash
uv tool install sdr-grader
sdr-grader --version
```

Download the v1.12.3 synthetic CJA snapshot.

macOS and Linux:

```bash
curl -fL -o cja_snapshot_clean.json https://raw.githubusercontent.com/brian-a-au/sdr-grader/v1.12.3/tests/fixtures/cja_snapshot_clean.json
```

Windows PowerShell (unverified guidance):

```powershell
Invoke-WebRequest -Uri "https://raw.githubusercontent.com/brian-a-au/sdr-grader/v1.12.3/tests/fixtures/cja_snapshot_clean.json" -OutFile "cja_snapshot_clean.json"
```

Grade it with the installed command (Windows use is unverified):

```bash
sdr-grader cja_snapshot_clean.json --output grade.html --json grade.json --quiet
```

Open the local HTML report:

```bash
open grade.html                 # macOS
xdg-open grade.html             # Linux
```

```powershell
Start-Process .\grade.html      # Windows PowerShell
```

Live snapshots have two separate optional prerequisites:

- **CJA:** install `cja_auto_sdr` using its
  [Installation](https://github.com/brian-a-au/cja_auto_sdr#install-from-pypi-recommended)
  instructions, then configure its
  [Adobe credentials](https://github.com/brian-a-au/cja_auto_sdr#3-configure-credentials).
  Generate with `--include-all-inventory`; without the complete CJA inventory,
  the rules about calculated metrics and segments are not assessed.
- **AA:** install `aa_auto_sdr` using its
  [Installation](https://github.com/brian-a-au/aa_auto_sdr#install-from-pypi-recommended)
  instructions, then configure its
  [Adobe credentials](https://github.com/brian-a-au/aa_auto_sdr#3-configure-credentials-adobe-analytics-api-20-oauth-server-to-server).
  AA includes both inventories by default.

The upstream CJA
[Component Inventory Overview](https://github.com/brian-a-au/cja_auto_sdr/blob/main/docs/INVENTORY_OVERVIEW.md)
documents the complete set of `--include-*` switches.

## Using sdr-grader

The following are installed-user workflows. Generate live snapshots only after
installing and authenticating the appropriate prerequisite above:

```bash
# CJA: include the complete component inventory.
cja_auto_sdr dv_prod_web --include-all-inventory --format json --output snapshot.json

# AA: inventory is included by default.
aa_auto_sdr prod_us --format json --output snapshot.json

# Either platform is auto-detected from the resulting JSON.
sdr-grader snapshot.json --output grade.html --json grade.json
```

The grader reads the SDR JSON file that `--format json` writes. Both
generators also write a diff snapshot with `--snapshot`. That is a different
file, and the grader stops with an error that says so when it is given one.

For an installed streaming workflow on shells with pipe support (Windows is
unverified guidance):

```bash
cja_auto_sdr dv_prod_web --include-all-inventory --format json --output - | sdr-grader - --output grade.html
aa_auto_sdr prod_us --format json --output - | sdr-grader - --output grade.html
```

### Input modes

| Mode | Invocation | Network behavior |
|---|---|---|
| File | `sdr-grader path/to/snapshot.json` | Local only. |
| Directory | `sdr-grader path/to/snapshots/` | Local only; selects the newest snapshot. |
| Historical | `sdr-grader path/to/snapshots/ --at 2026-04-01` | Local only; selects the closest snapshot not after the date. |
| Trend | `sdr-grader path/to/snapshots/ --trend` | Local only; grades dated snapshots chronologically. |
| CJA child generator | `sdr-grader --dataview dv_prod_web` | `cja_auto_sdr` calls Adobe APIs; complete inventory is requested automatically. |
| AA child generator | `sdr-grader --rsid prod_us` | `aa_auto_sdr` calls Adobe APIs. |
| Stdin | `… \| sdr-grader -` | The grader is local; the producer determines whether the pipeline uses a network. |

One run grades one platform. Keep CJA and AA snapshots in separate directories.
Directory history uses only same-platform, same-instance siblings; trend mode
rejects mixed-platform or mixed-instance input rather than combining it.

### Credentials in the child generator modes

sdr-grader never reads an Adobe credential. With `--dataview` or `--rsid`, the
child generator finds the credential by its own lookup, exactly as it does when
you run `cja_auto_sdr` or `aa_auto_sdr` yourself. The child inherits the
environment and the working folder of sdr-grader unchanged, so it sees the same
variables, the same `.env` file and the same config files. The generator's
documentation describes the lookup.

To choose a credential profile of the generator, add `--profile NAME`:

```bash
sdr-grader --dataview dv_prod_web --profile client-a
sdr-grader --rsid prod_us --profile client-a
```

sdr-grader passes the name to the generator as `--profile NAME` and reads no
profile file itself. A profile name holds letters, digits, dots, underscores and
hyphens only. It starts with a letter or a digit, and it is 64 characters or
fewer. `--profile` is an error without `--dataview` or `--rsid`, and an invalid
name is an error before the generator starts.

sdr-grader hides the generator's error output, except its notice and error
lines. A notice line tells you something about the credential the generator
found, e.g., `Notice [dotenv_and_config_differ]: ...`. An error line says why
the generator's credential lookup stopped, e.g., `Error [partial_source]: ...`.
`cja_auto_sdr` 3.15.0 and `aa_auto_sdr` 1.27.0 print both forms, and older
`aa_auto_sdr` releases print `notice: ...`. sdr-grader prints each such line
once on its own stderr, when the generator succeeds and when it fails. When the generator
fails, the error names the command that tests a profile, e.g.,
`cja_auto_sdr --profile-test client-a`. Run that command to see whether the
credential works.

Snapshot JSON must have unique keys within each object, including nested
objects. Duplicate keys are rejected before grading instead of silently keeping
the last value. This applies to files, stdin, and child-generator output. It
also applies to definitions, tag lists, and reference lists that a snapshot
stores as JSON-encoded strings. Repeated keys in separate objects are valid.
Files and stdin are read as UTF-8, with or without a byte order mark, whatever
the terminal's locale. Invalid selected snapshots and
trend inputs exit 1 and preserve existing reports; malformed optional history
siblings are ignored and do not count as history evidence.

### Supplementary inputs

Forked rubrics can read optional JSON from `Implementation.supplementary_data`.
Attach it with repeatable `--extra-input KEY=PATH` flags. A rule whose key is
absent stays silent, and the bundled evidence-gated rules (`aa_admin`,
`ossie_portability`) are reported as not assessed. AA has extra checks that read admin evidence supplied this
way. See the
[AA administration input guide](https://github.com/brian-a-au/sdr-grader/blob/v1.12.3/docs/AA_ADMIN_INPUT.md).
The tagged
[supplementary-input contract](https://github.com/brian-a-au/sdr-grader/blob/v1.12.3/docs/SUPPLEMENTARY_INPUTS.md)
defines keys, paths, and failure behavior.

## Output

- **HTML report card** at `--output PATH` (default
  `grade-{report-id}.html`) is a single self-contained file with no external
  CSS or JavaScript.
- **JSON output** at `--json PATH` uses schema `1` and contains stable instance,
  adapter, rubric, and grader identity plus the complete report model. See the
  tagged [JSON output contract](https://github.com/brian-a-au/sdr-grader/blob/v1.12.3/docs/JSON_OUTPUT.md).

### HTML color packs

Generated HTML supports exactly four built-in color packs, in this public
order: `default`, `ADBE`, `OMTR`, `BLUE`. Select one for a normal report or a
trend report with the case-sensitive `--color-pack` option:

```bash
sdr-grader snapshot.json --color-pack ADBE --output grade.html
sdr-grader snapshots/ --trend --color-pack BLUE --output trend.html
```

The same choice is available to renderer API callers:

```python
from sdr_grader.render import render
from sdr_grader.trend import render_trend

grade_html = render(report, color_pack="OMTR")
trend_html = render_trend(trend, color_pack="BLUE")
```

`--pack` and `--color-pack` are independent. `--pack` selects the scoring
rubric (`strict`, `pragmatic`, or a standalone pack such as `ai-readiness` or
`ossie-portability`); `--color-pack` selects only the presentation
palette for generated HTML. It does not enter the report model or separately
written JSON, and does not change findings, scoring, grades, or exit codes.

The named palettes use source swatches as design inspiration only. They are
not official brand assets, contain no logos, and do not imply affiliation,
sponsorship, endorsement, or approval by any company. Reviewed text and
essential-graphic color pairs are tested at WCAG contrast thresholds, but
color is not the only severity cue: reports retain severity text and bordered
structure. Print-specific foreground, background, and border roles are also
tested. Every palette remains embedded in the same self-contained HTML, so
reports continue to work offline without external CSS or JavaScript.

Rendered examples from the [latest published release](https://brian-a-au.github.io/sdr-grader/):

| | Clean (A) | Messy (F) |
|---|---|---|
| **CJA** | [CJA clean](https://brian-a-au.github.io/sdr-grader/grade-cja-clean.html) | [CJA messy](https://brian-a-au.github.io/sdr-grader/grade-cja-messy.html) |
| **AA** | [AA clean](https://brian-a-au.github.io/sdr-grader/grade-aa-clean.html) | [AA messy](https://brian-a-au.github.io/sdr-grader/grade-aa-messy.html) |

The [CJA AI readiness report](https://brian-a-au.github.io/sdr-grader/grade-cja-ai-readiness.html)
grades the CJA messy snapshot with `--pack ai-readiness`. The pack scores only
names and descriptions, so its grade is not comparable with the grades in the
table.

## Troubleshooting

Missing generators, Adobe authentication, incomplete inventories, platform
detection, directory mixing, compatibility warnings, output paths, and privacy
are covered in the tagged
[troubleshooting guide](https://github.com/brian-a-au/sdr-grader/blob/v1.12.3/docs/TROUBLESHOOTING.md).

Before sharing an HTML or JSON report, follow the current
[report-sharing privacy matrix](https://github.com/brian-a-au/sdr-grader/blob/main/SECURITY.md#report-sharing-privacy-matrix).

## Integrating sdr-grader

- [CI integration](https://github.com/brian-a-au/sdr-grader/blob/v1.12.3/docs/CI_INTEGRATION.md) — use `--fail-below` safely in automation.
- [Trend reports](https://github.com/brian-a-au/sdr-grader/blob/v1.12.3/docs/TREND_REPORTS.md) — filename conventions and flag interactions.
- [Portfolio distribution reference](https://github.com/brian-a-au/sdr-grader/blob/v1.12.3/docs/LEADERBOARDS.md) — build a distribution reference from collected JSON outputs.
- [Supplementary inputs](https://github.com/brian-a-au/sdr-grader/blob/v1.12.3/docs/SUPPLEMENTARY_INPUTS.md) — attach repeatable `--extra-input KEY=PATH` data.
- [Claude Code skill](https://github.com/brian-a-au/sdr-grader/tree/v1.12.3/skills/sdr-grader) — query a grade without rerunning the grader.

## Extending sdr-grader

Start with the tagged
[customization guide](https://github.com/brian-a-au/sdr-grader/blob/v1.12.3/docs/CUSTOMIZATION.md),
then choose the narrowest extension surface:

- [Project configuration](https://github.com/brian-a-au/sdr-grader/blob/v1.12.3/docs/PROJECT_CONFIG.md) — suppressions in `.sdr-grader.yaml`.
- [Rubric format](https://github.com/brian-a-au/sdr-grader/blob/v1.12.3/docs/RUBRIC_FORMAT.md) — fork or create a YAML pack.
- [Check-function guide](https://github.com/brian-a-au/sdr-grader/blob/v1.12.3/docs/CHECK_FUNCTION_GUIDE.md) — add rule logic.
- [Adapter guide](https://github.com/brian-a-au/sdr-grader/blob/v1.12.3/docs/ADAPTER_GUIDE.md) — add a platform in a source checkout.

## Maintaining sdr-grader

These are source-checkout workflows. Run them from the repository root after
cloning the [v1.12.3 source tree](https://github.com/brian-a-au/sdr-grader/tree/v1.12.3):

```bash
uv sync
uv run pytest
uv run ruff check
uv run python scripts/build_cja_fixtures.py
uv run python scripts/generate_examples.py
uv run python scripts/generate_grade_examples.py
uv run python scripts/generate_trend_example.py
```

Maintainer references:

- [Platform coverage](https://github.com/brian-a-au/sdr-grader/blob/v1.12.3/docs/PLATFORM_COVERAGE.md) — CJA/AA compatibility evidence and known gaps.
- [Calibration corpus](https://github.com/brian-a-au/sdr-grader/blob/v1.12.3/docs/CALIBRATION_CORPUS.md) — private compatibility and calibration admission.
- [Threshold calibration](https://github.com/brian-a-au/sdr-grader/blob/v1.12.3/docs/threshold_calibration.md) — admitted-cohort status.
- [Rubric audit](https://github.com/brian-a-au/sdr-grader/blob/v1.12.3/docs/RUBRIC_AUDIT.md) — rule premises against Adobe documentation.
- [Release checklist](https://github.com/brian-a-au/sdr-grader/blob/v1.12.3/docs/RELEASE_CHECKLIST.md) — publication, recovery, and announcement gates.

## Community

- [Contributing](https://github.com/brian-a-au/sdr-grader/blob/main/CONTRIBUTING.md)
- [Code of Conduct](https://github.com/brian-a-au/sdr-grader/blob/main/CODE_OF_CONDUCT.md)
- [Security and privacy](https://github.com/brian-a-au/sdr-grader/blob/main/SECURITY.md)
- [Issues](https://github.com/brian-a-au/sdr-grader/issues)
