# Changelog

All notable changes follow the [Keep a Changelog](https://keepachangelog.com/en/1.1.0/)
spirit. The version numbers follow [Semantic Versioning](https://semver.org/).

## 1.15.0 — 2026-12-30

Release preparation for a scoped public preview, not yet published. Announcement remains
on HOLD; see the [release record](docs/releases/1.15.0-readiness.md).

1.15.0 changes one rule: NAME-003 judges only the names that the team chose. Grades of
snapshots that graded before can go up or down, on CJA and on AA, so the `--fail-below`
result can change for them. No threshold, severity, weight, rule set or pack version
changes.

**Grades that change**

- NAME-003 no longer counts the names of the dimensions that Adobe supplies, on CJA and on
  AA, for example "Session Starts" or "Marketing Channel". Adobe writes them in Title Case.
  Before, a team that writes all its names in snake_case could get a finding because of
  them, and a team with mixed names could get none. The rule now needs at least five
  dimensions of the team. The grade can go up or down, so the `--fail-below` result can
  change. The thresholds stay at 0.60 in the strict pack and 0.50 in the pragmatic pack.

## 1.14.1 — 2026-12-30

Published December 30, 2026 (UTC) as a scoped public preview. Announcement remains
on HOLD; see the [release record](docs/releases/1.14.1-readiness.md).

1.14.1 raises the tested exporter version for CJA. No grade changes. No threshold,
severity, weight, rule set or pack version changes.

- `cja_auto_sdr` 3.19.1 is now the newest tested version. Snapshots from this version no
  longer print a "newer than tested" warning.

## 1.14.0 — 2026-12-29

Published December 29, 2026 as a scoped public preview. Announcement remains
on HOLD; see the [release record](docs/releases/1.14.0-readiness.md).

1.14.0 removes two kinds of false findings for CJA. Grades of snapshots that graded
before can go up, so the `--fail-below` result can change for them. AA grades do not
change.

**Grades that change**

- NAME-004 no longer reads the names of the CJA components that Adobe supplies, for
  example "Sessions" for `metrics/visits` or "Session Starts". Before, one component of
  the customer with "visit" in its name was enough for a finding about mixed words in
  the strict pack, which compares "session" with "visit". The grade can go up. AA
  already worked this way.
- SCH-002 and CALC-002 no longer report a shortened name in the reference lists of a CJA
  segment or calculated metric. `cja_auto_sdr` writes `orders` for `metrics/web/orders`.
  Without a usable definition, or when two referenced metrics share the short name, the
  grader reported `orders` as a component that does not exist. The grade can go up. A
  missing full ID is still reported. Without a definition, a reference to a deleted
  calculated metric is no longer reported, because it looks like a shortened name.

**Exporter versions**

- `cja_auto_sdr` 3.19.0 and `aa_auto_sdr` 1.29.2 are now the newest tested versions.
  Snapshots from these versions do not print a "newer than tested" warning.

## 1.13.0 — 2026-12-29

Published December 29, 2026 as a scoped public preview. Announcement remains
on HOLD; see the [release record](docs/releases/1.13.0-readiness.md).

1.13.0 handles damaged input better. Snapshots without damaged values keep their
grades. Some damaged snapshots get another grade or are now refused, so the
`--fail-below` result and the exit code can change for them.

**Grades that change**

- A name, data type, owner ID, tool version or classification name that is a list, an
  object, a boolean or NaN is now a missing value. Before, the report showed it as
  Python text, for example `{'x': 1}`. Components with such names no longer count as
  duplicates of each other. This changes the results of SCH-001, AIR-006 and AIR-008,
  and the grade can go up.

**Input that is now refused**

The exit code is 1, and 3 for a rubric pack or a `.sdr-grader.yaml`.

- A snapshot in which the ID of the data view, the report suite or a component is a
  list, an object, a boolean or NaN. Before, the Python text became the ID.
- A `persistenceSetting` or `attributionSetting` whose JSON repeats a key. Before, the
  last value was used.
- A rubric pack folder that cannot be listed. Before, the grader read it as a pack
  without rules and gave a perfect grade.
- A `--distribution-data` file with a repeated key.
- On Python 3.14, a linked snapshot or a linked `.sdr-grader.yaml` that cannot be
  reached. Before, the grader left it out, which could change the grade.

**Other fixes**

- A `persistenceSetting` or `attributionSetting` with very deep or very large JSON no
  longer stops the grader with a traceback. The same is true for a very deep
  `last_updated_at` in an `sdr` extra input on Python 3.11.
- A path that the system cannot reach, for example in a folder without permission or
  with a name that is too long, now gives an error message. Before, it stopped the
  grader with a traceback on Python 3.11 to 3.13.
- On Python 3.14, if one of two output files cannot be written because of its name, the
  other one is no longer written.

**Development**

- New checks run in CI: strict types, more lint rules, contract rules and guards. The
  [guardrails guide](docs/GUARDRAILS.md) describes them.

## 1.12.3 — 2026-12-25

Published December 25, 2026 as a scoped public preview. Announcement remains
on HOLD; see the [release record](docs/releases/1.12.3-readiness.md).

1.12.3 adds an example report. The grader itself does not change: no grade, report,
message or exit code changes.

- A new example report grades a synthetic CJA snapshot with the `ai-readiness` pack.
  The examples page shows it from this release on.

## 1.12.2 — 2026-12-25

Published December 25, 2026 as a scoped public preview. Announcement remains
on HOLD; see the [release record](docs/releases/1.12.2-readiness.md).

1.12.2 raises the tested exporter versions. No grade changes. No threshold,
severity, weight, rule set or pack version changes.

- `cja_auto_sdr` 3.18.0 and `aa_auto_sdr` 1.29.1 are now the newest tested
  versions. Snapshots from these versions no longer print a "newer than tested"
  warning. No grade changes.

## 1.12.1 — 2026-12-25

Published December 25, 2026 as a scoped public preview. Announcement remains
on HOLD; see the [release record](docs/releases/1.12.1-readiness.md).

1.12.1 makes the grader faster. No grade, report, message or exit code changes.

- A snapshot folder that holds many data views or report suites is graded about twice
  as fast with 12 files. The search for snapshot history no longer reads the components
  of files whose ID belongs to another instance.
- CALC-014 compares far fewer pairs of calculated metrics when many of them share
  references. With 4,000 such metrics a run takes about half the time.
- The size and depth check of a snapshot is three to four times as fast, and each broken
  reference rule reads the references once instead of twice.
- The bundled packs load with the C parser of PyYAML when it is installed. Custom packs
  and suppression files keep the Python parser, which is stricter about tabs.

## 1.12.0 — 2026-12-24

Published December 24, 2026 as a scoped public preview. Announcement remains
on HOLD; see the [release record](docs/releases/1.12.0-readiness.md).

1.12.0 corrects how the grader judges names, references and incomplete exports, and
it removes one rule. Many grades change, so read these points before you update a
CI job:

- **Grades.** The packs `strict` and `pragmatic` are now version 3.1, without
  GOV-005. The results of these rules can also change for a complete export:
  NAME-001, NAME-002, NAME-003, SCH-001, SCH-002, CALC-002, CALC-003, CALC-014,
  ATTR-003, AIR-008 and AIR-009. Most grades go up. Some go down. Do not compare
  them with grades of an older version.
- **Exit code 1** now also stands for a wrong option. It was 2 before.
- **`--fail-below`** now fails with exit code 2 when nothing was graded.
- **Incomplete exports.** Rules without data are now not assessed, so a grade of an
  incomplete export can change in any rule.

No threshold, severity, weight or report schema changes.

### Grades

- The bundled packs `strict` and `pragmatic` are now version 3.1 and no longer have
  GOV-005, which reported components without tags. The rule fired on almost every
  implementation, so it did not tell them apart. Most grades go up a little or stay
  the same. An implementation that passed the rule can lose a few points, because a
  passed rule no longer counts for it. Do not compare grades of pack 3.0 and 3.1.
  - The `missing_tags` check stays available for custom packs.
  - A project file that suppresses GOV-005 or changes its severity keeps working. The
    entry has no effect, and `warning [retired-rule]` says so.
- NAME-001 no longer reads a naming convention from the CJA components that Adobe
  supplies, e.g., `variables/adobe_event_depth`. Before, a report could ask for
  every dimension to be renamed to start with `adobe_`. Grades can go up, and in
  rare cases down, because the share is now measured over fewer components.
- NAME-002 accepts the `@AdobeOrg` that Adobe writes into the IDs of CJA segments
  and calculated metrics. Nobody can rename these IDs. Grades can go up.
- NAME-003 no longer counts names of one word as a style of their own. "Page" and
  "Page Name" are both Title Case, and "page" and "page_name" are both snake_case.
  Before, a schema with one consistent style could fail. Grades can go up.
- SCH-001, AIR-008 and AIR-009 now treat a derived field as the metric or the
  dimension that it is. Grades of CJA data views with derived fields can go up or
  down.
  - SCH-001 and AIR-008 no longer report a derived field that is used both as a
    metric and as a dimension. They now report a derived dimension that has the name
    of another dimension, and the same for metrics.
  - AIR-009 no longer lists a derived metric as a dimension. It now lists a derived
    field that is used as both, because a metric and a dimension share its name.
- An AA calculated metric that names another one as `metrics/<id>` now refers to it.
  `aa_auto_sdr` keeps the ID as the formula has it, with or without `metrics/`.
  Before, SCH-002 and CALC-002 could report such a reference as broken. Grades can
  go up.
- The attribution of an AA calculated metric is now read from `allocation-model` in
  its formula, as in CJA. ATTR-003 can then find two metrics that differ only in it.
- CALC-003 is now not assessed for exports of `aa_auto_sdr`, which have no complexity
  score of a calculated metric. Before, the rule counted as passed. Scores can go
  down a little when another rule about calculated metrics fails.
- A CJA calculated metric without a definition now refers to the dimensions that
  its `dimension_references` list names by their full ID, e.g., `variables/page`.
  Before, the grader ignored this list. The rules that read references can then
  change: SCH-002, CALC-002, CALC-014 and ATTR-003. `cja_auto_sdr` always writes the definition
  too, so the grades of its exports stay the same.
- A CJA component whose owner is an object, e.g., `{"id": 1, "name": "A. Person"}`,
  now has that owner. `cja_auto_sdr` writes such an object with `--json-typed`,
  and as text without it. Before, the grader read the object as no owner and took
  the text as a name, even when it named nobody. This can change
  GOV-004, which no bundled pack turns on. Grades from the bundled packs stay the
  same.

### Incomplete exports

- A CJA export in which `cja_auto_sdr` could not fetch the segments, the calculated
  metrics or the derived fields can now be graded. Before, the run stopped with
  "segment record is missing 'segment_id'".
- A new warning, `[export-incomplete]`, names the kinds of component that a
  snapshot does not hold, because the exporter could not fetch them or left them
  out. Before, such a snapshot was graded with no message.
- Rules that need a missing kind of component are now not assessed. The report and
  the trend report list them with the reason. Before, they passed, or SCH-002 and
  CALC-002 reported references as broken only because their targets were not
  exported. Grades of incomplete exports can go up or down. For a CJA export
  without the derived field inventory, SCH-008 and SCH-009 no longer count as passed. Grades of
  complete exports stay the same.

### Exit codes and input

- A wrong option, e.g., `--fail-bellow` or `--platform CJA`, now exits with code 1.
  Before, it exited with code 2, which means a grade below `--fail-below`, so a CI job
  could take a typing error for a low grade. A script that checks for code 2 after a
  wrong option needs a change.
- `--fail-below` now fails with exit code 2 when nothing was graded: the snapshot
  holds no components, or no scoring rule could be assessed. A new warning,
  `[nothing-graded]`, gives the reason. Before, such a run scored 100 or close to
  it and passed, e.g., the `ossie-portability` pack without its evidence.
- A time that follows the date after a space in a filename, e.g.,
  `snapshot_2026-04-25 18-30-00.json`, now counts. Before, the time was dropped
  with no message, so with several snapshots of one day the grader could take the
  oldest one, and a trend could show them in the wrong order. The graded snapshot
  and the `--fail-below` result can change for such folders.

### Reports, trends and the Claude skill

- A trend names the files that it leaves out because their names have no date, in
  `warning [trend-skipped-files]`. It rejects `--dataview` and `--rsid`, which it
  ignored before.
- A trend report no longer lists a finding as resolved when the latest snapshot
  could not show it, because its rule was skipped or the export lacks a kind of
  component that the rule reads.
- An error about a snapshot in a folder or a trend now names the file.
- The HTML report shows how many components a finding affects when it lists only the
  first 50, e.g., "Affected components (800, first 50 listed)". Before, it said 50.
- The distribution chart no longer cuts off the label of a score near 0 or 100, and
  a median that the distribution data does not have is no longer drawn as 0.
- The `compare` command of the Claude skill no longer lists a finding as resolved
  when its rule was suppressed or not assessed in the current report. It lists such
  findings separately with the reason, and warns when the two reports skip
  different rules.
- The Claude skill no longer stops with a `UnicodeEncodeError` on Windows when a
  grade has a minus, e.g., B−.
- The `launch_required_data_elements` check, which no bundled pack uses, is now not
  assessed without a usable `launch` input. Before, it passed, also after a typing
  error in the name of the input.
- Messages on the terminal now show a control character as its escape, e.g., `\x1b`.
  Before, a filename, an option or a data view ID that holds such a character could
  change the colors of the terminal or add a line that looks like a message of the
  grader. The Claude skill does the same. Reports and exit codes stay the same.

## 1.11.3 — 2026-12-23

Published December 23, 2026 as a scoped public preview. Announcement remains
on HOLD; see the [release record](docs/releases/1.11.3-readiness.md).

1.11.3 fixes a segment reference that the grader missed in AA snapshots. This
grading fix changes some grades of snapshots that graded before, and the
`--fail-below` result can change: SCH-002, SEG-004, CALC-002, CALC-014 and
ATTR-003. It applies only to AA snapshots with a definition that names a segment
in a `segment` node. No threshold, severity, weight, rule set or pack version
changes.

- An AA calculated metric or segment that names a segment by `segment_id`, or
  else by `id`, now refers to it, as it already did in CJA. Before, the grader
  missed that reference.
  - SEG-004 can find a cycle of such segments.
  - SCH-002 can find a segment that names a missing one.
  - SCH-002 and CALC-002 still leave a missing segment of a calculated metric out
    of the score. They count it only when its IDs disagree or are malformed, or
    when the same ID is also used for something other than a segment.
    If a rule then has no other reference to check, it counts as not assessed.
    The score can move a little without a new finding.
  - CALC-014 and ATTR-003 count the segment when they compare the references of
    two metrics. They no longer report two metrics that are alike except for
    their segments.
- The `pragmatic` pack and the rubric audit now say that CALC-001 and SEG-005
  never fire in that pack. Their texts said that the rules fire when nothing has
  a description. No grade changes.

## 1.11.2 — 2026-12-22

Published December 22, 2026 as a scoped public preview. Announcement remains
on HOLD; see the [release record](docs/releases/1.11.2-readiness.md).

1.11.2 raises the tested CJA exporter version. No grade changes. No threshold,
severity, weight, rule set or pack version changes.

- `cja_auto_sdr` 3.17.0 is now the newest tested version. A CJA snapshot now
  states the version of the exporter that made it, so 1.11.1 prints a "newer than
  tested" warning for a snapshot from 3.17.0. This version does not. Snapshots
  from 3.17.0 grade the same as from 3.16.0.

## 1.11.1 — 2026-12-22

Published December 22, 2026 as a scoped public preview. Announcement remains
on HOLD; see the [release record](docs/releases/1.11.1-readiness.md).

1.11.1 raises the tested exporter versions. No grade changes. No threshold,
severity, weight, rule set or pack version changes.

- `cja_auto_sdr` 3.16.0 and `aa_auto_sdr` 1.28.0 are now the newest tested
  versions. A snapshot from `aa_auto_sdr` 1.28.0 no longer prints a "newer than
  tested" warning. Snapshots from these versions grade the same as from the
  versions before them.

## 1.11.0 — 2026-12-21

Published December 21, 2026 as a scoped public preview. Announcement remains
on HOLD; see the [release record](docs/releases/1.11.0-readiness.md).

1.11.0 fixes wrong findings, live mode, and input and output handling. These
grading fixes change some grades of snapshots that graded before, and the
`--fail-below` result can change: NAME-002, NAME-004, SCH-002, SCH-004, SCH-005,
SCH-007, SCH-009, CALC-002, ATTR-003 and GOV-005. No threshold, severity, weight,
rule set or pack version changes.

### Grades

- NAME-004 now reads only component names, as its description says. It no
  longer finds synonyms in IDs or in Adobe's built-in Adobe Analytics
  components.
- SCH-002, CALC-002 and SCH-009 no longer report references to CJA components
  that every data view has, such as `metrics/adobe_*` and
  `variables/daterange*`. No export lists them.
- SCH-004 and SCH-005 match words separated by an underscore, such as
  `bounce_rate` and `region_old`.
- SCH-007 uses the longer of expiration and lookback. It ignored the lookback
  when both were set.
- NAME-002 reports an ID that ends in a line break.
- Derived fields in CJA snapshots keep their tags, owner, dates and data view
  settings. GOV-005 no longer counts a tagged derived field as untagged, and
  SCH-005 and SCH-007 check their tags and persistence setting.
- The attribution model of a CJA calculated metric is read from each metric in its
  formula, where `cja_auto_sdr` exports hold it. Before, every CJA calculated
  metric counted as having no model. ATTR-003 can now report metrics that share
  their references but use different models. ATTR-001 and ATTR-002, which no
  bundled pack uses, no longer count these metrics as having no model.

### Reports

- Findings and top fixes from the `pragmatic` pack show the real fix text. They
  showed "Same as strict."
- GOV-001 and GOV-005 say "report suite" for Adobe Analytics.
- CALC-014 lists each near-duplicate calculated metric once, in one group with
  the metrics similar to it. It listed every pair, so 800 similar metrics gave
  an 8 MB JSON report. Its grade effect is the same, but the group count in its
  title and the items in the JSON output change.

### Live mode

- A second Ctrl-C, SIGTERM or SIGHUP during a `--dataview` or `--rsid` run no
  longer interrupts the cleanup. Before, it could leave the exported snapshot
  in the temp folder.

### Input and output

- On a disk that ignores case, such as the macOS default, two output paths that
  differ only in letter case or Unicode form are now an error. One report
  replaced the other.
- An unknown `--fail-below` label is reported before the run starts.
- A distribution data file may start with a byte order mark.
- A timestamp with a very long run of spaces no longer slows the run down.

## 1.10.1 — 2026-12-21

Published December 21, 2026 as a scoped public preview. Announcement remains
on HOLD; see the [release record](docs/releases/1.10.1-readiness.md).

1.10.1 fixes live mode and input reading. One grading fix can change the grade
and the `--fail-below` result of an Adobe Analytics snapshot with empty owner
cells: GOV-004 now counts those components as having no owner, as its
description says. No threshold, severity, weight, rule set or pack version
changes.

### Live mode

- Stopping a `--dataview` or `--rsid` run with Ctrl-C, SIGTERM or SIGHUP now
  also stops the exporter that it started and removes the temporary snapshot.
  Before, the exporter kept running in the background and could keep calling
  Adobe. The run prints one line, writes no report and exits with code 1.

### Input

- Directory mode, `--at` and `--trend` now read filename times without
  separators, such as `T091400`. Before, one such file stopped the run with a
  "malformed filename timestamp" error.
- An empty owner cell in an Adobe Analytics snapshot no longer counts as an owner
  named "nan". GOV-004 can now report components that it missed before, so the
  grade and the `--fail-below` result can change for such a snapshot.
- Empty data type cells of CJA derived fields and an empty data view name no
  longer show as "nan".
- `cja_auto_sdr` 3.15.1 and `aa_auto_sdr` 1.27.1 are now the newest tested
  versions. An `--rsid` run with 1.27.1 no longer prints a "newer than tested"
  warning. Snapshots from these versions grade the same as from the versions
  before them.

## 1.10.0 — 2026-12-20

Published December 20, 2026 as a scoped public preview. Announcement remains
on HOLD; see the [release record](docs/releases/1.10.0-readiness.md).

1.10.0 makes the HTML report easier to read and act on. No rule, pack
version, threshold, severity, weight or score changes, so every grade and
every `--fail-below` result stays the same. One change reaches the JSON
output: rules that give the same remediation text now share one entry in
`remediations[]`, and that entry's `refs` list names each of them. The JSON
schema version stays 1. The release build now installs only its build backend.

### HTML report

- The grade now sits beside the summary as a large letter with its overall
  percentage. It takes the color of the category bars: the critical color
  below 60% and the warning color below 70%. The grade and overall cells
  left the top strip.
- Rule IDs in the top remediations list now link to their findings, and the
  finding you land on gets a rule down its left edge.
- The findings section now opens with a count per severity, such as
  "4 High · 5 Medium · 2 Low".
- A list of affected components longer than 12 rows shows the first 12 and
  folds the rest under "Show N more". The fold uses the HTML `details`
  element, so it needs no script. Printed reports show every row.
- The methodology now states the pack's grade scale, so readers can tell
  which percentages give which letter.
- Rules that give the same remediation text now share one entry in the top
  remediations list, in both the HTML and the JSON output. Before, SCH-002
  and CALC-002 could fill two of the five places with the same advice.
- The release compatibility gate has a reviewed layer for these changes,
  `tests/fixtures/report_readability/compatibility.json`. It records each
  remediations list that changes and each methodology that gains the grade
  scale sentence. The gate rejects an entry unless it only merges entries with
  the same text, fills a freed place with a rule the old list had cut off, or
  adds the grade scale sentence as the second paragraph.

### Release process

- Dependabot now follows version 1 of the shared Dependabot standard. The
  `uv` updates run on Monday with a 4 day cooldown in two groups, the trusted
  tools (`ruff`, `pytest`, `pytest-cov`, `pytest-xdist`, `hypothesis`) and
  everything else. GitHub Actions run on Wednesday and the actionlint image on
  Friday, each with a 7 day cooldown. The review script is now a copy of the
  shared script, a test checks its recorded SHA-256, and the auto-merge
  workflow no longer approves pull requests. The `pip` entry for
  `/requirements` still ignores every dependency, so the owner updates
  `requirements/release-validation.txt` by hand.
- Every `setup-uv` step in every workflow now installs uv 0.13.6, as the
  Dependabot standard asks. Before, five steps used the newest uv. A test
  checks each workflow.
- The release job that builds the wheel and the sdist now installs only its
  build backend, `hatchling`, from `uv.lock`, in a new `build` dependency
  group. It no longer holds any development package, and it runs nothing after
  the build except the file hashes, the provenance attestation and the
  uploads. The build runs `uv build --no-sources --no-build-isolation --clear
  --no-create-gitignore`. The wheel and the sdist hold the same files as before.
- A new `check-dist` job runs the checks that used to follow the build. It
  checks the file hashes, installs the hash-locked validation tools, runs
  `twine check --strict` and writes the artifact evidence. The GitHub draft
  and the PyPI upload wait for it. The build job gives the SHA-256 of the file
  that lists the hashes, and `check-dist`, the draft job and both publish jobs
  compare the downloaded files with it before they use them.

## 1.9.0 — 2026-12-08

Published December 8, 2026 as a scoped public preview. Announcement remains
on HOLD; see the [release record](docs/releases/1.9.0-readiness.md).

1.9.0 adds two standalone packs, `ai-readiness@1.0` and
`ossie-portability@1.0`. Neither is part of the default packs, so neither
changes a grade unless you select it with `--pack`. In the default packs, one
grading fix changes some Adobe Analytics grades: SCH-001 no longer reports a
name shared only by Adobe built-in components. The pack versions, thresholds,
severities, weights and rule sets of `strict` and `pragmatic` are the same.
Findings now show exact percentages, e.g., `12.5%` where they showed `12%`.
In `--dataview` and `--rsid` modes, sdr-grader now shows the error line that
`cja_auto_sdr` 3.15.0 and `aa_auto_sdr` 1.27.0 print when their credential
lookup stops. This is the first release that a signed tag publishes with no
manual approval, as the release process section says.

### Ossie portability pack

- A new standalone pack, `ossie-portability@1.0`, grades how much of an AA or
  CJA implementation survives conversion to an Apache Ossie semantic model.
  Select it with `--pack ossie-portability` and supply a converter's report
  with `--extra-input ossie_portability=FILE`. It has four rules, PORT-001 to
  PORT-004. `docs/OSSIE_PORTABILITY_INPUT.md` defines version 1 of the input
  protocol, which uses the outcome names of the Apache Ossie portability
  manifest.
- The rules are excluded from the score and reported as not assessed when the
  evidence is absent, has an unsupported protocol version, is for another
  platform, report suite or data view, names components the snapshot does not
  hold, or does not cover every component, or when the snapshot holds no
  components. Malformed version 1 evidence stops the run with an input error.
- A converter that carries descriptions only is expected to trip PORT-001 and
  PORT-002, which is not a defect in the implementation. `aa_auto_sdr` 1.27.0
  and `cja_auto_sdr` 3.15.0 each have such a converter, `--format ossie`. The
  real converter reports in the tests are written by those releases. Every severity and threshold in the pack is provisional.
- PORT-001 is low. The pack was run on real `aa_auto_sdr` converter reports,
  and at medium one calculated metric among a hundred components cost 25
  points. A description-only conversion that drops nothing scores B (86%)
  for a snapshot with no calculated metrics and C− (71%) for one with any.

### AI readiness pack

- A new standalone pack, `ai-readiness@1.0`, grades whether names and
  descriptions are good enough to serve as context for AI agents, on AA and
  CJA. Select it with `--pack ai-readiness`. It has nine rules, AIR-001 to
  AIR-009. Four reuse existing checks and five use new checks:
  `description_echoes_name`, `placeholder_descriptions`, `thin_descriptions`,
  `default_labels_unrenamed` and `cross_kind_name_collisions`. The pack does
  not grade synonyms, because Adobe components have no synonyms field. Its
  thresholds are provisional. See `docs/AI_READINESS.md`.
- AIR-005 also counts a description whose text before the first colon or dash
  is a marker such as `TODO`. The markers are the `placeholder_prefixes` param.
- Adding this pack changes nothing in the `strict`, `pragmatic` and `aa-admin`
  packs or in the report schema. The one change to the default packs in this
  release is listed under "Default packs" below.
- Custom packs can use the five new checks. `aa_default_label_patterns` takes
  a list of regular expressions, checked when the pack loads.
- `schemaPath` is now a documented CJA `platform_specific` key.
- AIR-007 matches the labels Adobe gives an unrenamed variable, "Custom
  Conversion N", "Custom Insight N" and "Custom Event N", as read from real
  report suites, and the entry, exit and instances components Adobe names
  after them. It no longer matches a spaced "Prop N" or "Event N", such as
  "Prop 65" or "Event 2024".
- AIR-008 no longer reports a name shared only by Adobe built-in components on
  AA, which a customer cannot rename. The `duplicate_component_names` check
  has a new param for this, `ignore_builtin_only`, which is off by default.
- `aa_builtin` is a new documented AA `platform_specific` key, set by the AA
  adapter on every dimension and metric.

### Default packs

One fix changes the output of `strict` and `pragmatic`. The pack versions,
thresholds, severities, weights and rule sets are the same.

- **SCH-001 on Adobe Analytics: some grades change.** SCH-001 no longer
  reports a name shared only by Adobe built-in components. Adobe ships
  built-in dimensions and metrics that share a name, and a customer cannot
  rename a built-in, so the rule asked for a fix that was not possible. A
  built-in name reused by a custom variable is still reported. For an AA
  snapshot whose only duplicate names were built-in pairs, SCH-001 no longer
  fires, the grade rises, and the `--fail-below` result can change from exit
  code 2 to exit code 0. CJA results are the same. A custom pack that uses
  `duplicate_component_names` keeps the old behavior unless it sets
  `ignore_builtin_only: true`.

### Input

- When the input is a diff snapshot from `aa_auto_sdr` or `cja_auto_sdr` (the
  file written with `--snapshot`), the error now says so and names the SDR
  JSON file written with `--format json` as the file to grade. Before, the
  error only said the platform could not be detected. The grader still does
  not read diff snapshots.

### Generator error lines

- In `--dataview` and `--rsid` modes, sdr-grader now also shows the
  generator's error lines, `Error [code]: message`. `cja_auto_sdr` 3.15.0 and
  `aa_auto_sdr` 1.27.0 print one when their credential lookup stops, e.g., when
  a source sets only some of the four credential fields. Before, sdr-grader
  hid this line, so you saw only that the generator failed. The line follows
  the same rules as notice lines: control characters are removed, each line is
  shown once, and the length and number of lines are limited. Every other line
  of the generator's stderr stays hidden.
- The hint after a failed generator now says that its notice and error lines
  are shown.
- With `LOG_FORMAT=json` set, `cja_auto_sdr` writes these lines as JSON
  records, which sdr-grader does not show. sdr-grader does not change the
  generator's environment.

### Tested generator versions

- The tested-through markers move to `cja_auto_sdr` 3.15.0 and `aa_auto_sdr`
  1.27.0. A snapshot that declares one of these versions no longer prints the
  `warning [generator-version]` line, and a later version still gets the
  warning. Live snapshots of the same report suite from `aa_auto_sdr` 1.24.5
  and 1.27.0, and of the same data view from `cja_auto_sdr` 3.13.6 and 3.15.0,
  graded the same under `strict`, `pragmatic` and `ai-readiness`, apart from
  the version fields. `cja_auto_sdr` writes no version in its JSON SDR, so in
  practice only the AA warning changes.

### Percentages in findings

- **Percentages in findings are exact: no grade changes.** Findings showed a
  share or a threshold rounded to a whole percent, so 54.7% read as "55%" and
  a custom threshold of 0.125 as "12%". They now show one decimal when it is
  needed. This changes report text in `strict` and `pragmatic` at the same
  pack version, for the bundled rules that show a share: SCH-003, NAME-001,
  NAME-003, GOV-005, CALC-001 and SEG-005, and AIR-001, AIR-002 and AIR-003,
  which reuse three of those checks. A custom pack sees the same change in
  `attribution_missing`, `doc_drift`, `missing_owners`, `orphan_calc_metrics`,
  `orphan_segments` and `launch_required_data_elements`. No rule fires
  differently and no score changes. A reader that parses the finding text may
  need an update.
- The release compatibility gate has a reviewed layer for this change,
  `tests/fixtures/exact_percentage_text/compatibility.json`. It records the 13
  finding texts that change on the public fixtures, and the gate rejects an
  entry in it that changes anything other than a whole percentage into the
  same share with one decimal.

### Release process

These files are not part of the published package.

- A signed `v*` tag on the merged release commit now publishes the release to
  PyPI and GitHub with no manual approval, once the owner removes the required
  reviewers of the `pypi` and `github-release` environments. The owner's go for
  the exact commit comes before the tag push. For a full tier release only,
  the owner restores a required reviewer on `pypi` before the tag push. The run
  waits there while the beta round runs on the pair that the tag run built, the
  owner's approval of that deployment is the last stop, and the owner removes
  the reviewer again after publication. The release checklist, the beta
  validation page, `AGENTS.md` and `CONTRIBUTING.md` say so.
- The release workflow now checks what a person checked before each approval:
  - The candidate job checks that the tag is an annotated tag whose signature
    GitHub verifies, and that it points to a commit on `main`.
  - The draft job checks that the new draft holds exactly the candidate files,
    before the upload can start.
  - The job that publishes the GitHub release checks the draft against the
    candidate again before it makes the release public.
  - The installed-package checks now compare the exact output of `--version`
    with the release version and run `--help`.
- Every GitHub CLI call of the release workflow and of the candidate fetch is
  retried on HTTP 429 or 5xx, a network error, or a try that runs past its own
  limit of 15 seconds. It gets up to 5 tries within 60 seconds, so that a short
  GitHub outage or a hung call does not cost a version. Any other error fails
  at once, and the check for an existing release still reads "release not
  found" as its answer. Five job timeouts grew to fit the worst case. A test
  requires the retry for every such call.
- The release workflow tests now also fail when the draft check of the draft
  job or of the job that publishes the GitHub release loses its verifier, is
  skipped, or may fail and go on.

## 1.8.2 — 2026-12-01

Published November 30, 2026 (Pacific), which is December 1, 2026 in UTC, as a
scoped public preview. Announcement remains on HOLD; see the
[release record](docs/releases/1.8.2-readiness.md).

This release replaces 1.8.1, which was tagged and never published. The tag
`v1.8.1` exists, but no files reached PyPI and no GitHub release was made. The
release run stopped twice at the README link check before the draft release
existed, because file pages on github.com answered HTTP 503. A rerun of the
failed jobs then passed the link check, but GitHub skipped the draft job again.
A complete rerun would have removed the only copy of the built files, and the
release workflow never builds them a second time. So no rerun could publish
the built 1.8.1 files.

1.8.2 carries the same product code as the `v1.8.1` tag, plus the release
fixes of #197 below. If you use 1.8.0, the change you see is the one that the
1.8.1 section describes: in the `--dataview` and `--rsid` modes, sdr-grader now
shows the notice lines of `cja_auto_sdr` and `aa_auto_sdr`. Grades, outputs and
exit codes are the same as the 1.8.1 section describes, and the release fixes
change no grade, no output and no exit code of `sdr-grader`.

### Release process

These files are not part of the published package.

- (#197) The README link check in `scripts/verify_published_readme.py` now
  proves a file link, e.g.,
  `https://github.com/brian-a-au/sdr-grader/blob/<ref>/<path>`, through the
  raw file at the same ref on `raw.githubusercontent.com`. A file page on
  github.com answers HTTP 503 now and then, even at a slow pace, and one page
  can stay at 503 for a minute. The raw file proves the same thing: the file
  exists at that ref and is public. A missing file still fails at once with
  HTTP 404. The tag page, folder pages and the other pages are still fetched
  as written. The check never read the anchor of a link, so nothing is lost
  there.
- (#197) The link check also rides out a short rate limit. It waits 1 second
  before each link after the first. It tries one link up to 6 times within 120
  seconds, with waits of 2, 4, 8, 16 and 30 seconds. A `Retry-After` header
  can make a wait longer than this, up to 30 seconds, and never shorter. The
  whole link check ends within 240 seconds. A persistent error, e.g., HTTP
  404, still fails at once. Before, it tried a link 3 times with waits of 1
  and 2 seconds.
- (#197) The release workflow now creates the draft GitHub release right after
  the build. The smoke jobs and the README link check wait for the draft job,
  and the smoke jobs still take the built files from the run, not from the
  draft. The draft is not public, and the protected `pypi` and
  `github-release` environments still gate the upload and the public release.
  The upload now requires the success of the draft, both smoke jobs and the
  link check. A failed verifier now leaves an exact draft, and a complete
  rerun recovers the same bytes from it.
- (#197) The job "Verify PyPI publication before announcement" may now run for
  15 minutes, up from 10, to fit the PyPI wait and the paced link check.
- (#197) The recovery table in `docs/RELEASE_CHECKLIST.md` now names the kind
  of rerun for each state, and it says what each kind does to the retained
  files. The state with no draft says to stop and release a new version.
  Before, that row named a recovery that did not work.

## 1.8.1 — 2026-11-30

This release shows the notice lines of `cja_auto_sdr` and `aa_auto_sdr` in the
`--dataview` and `--rsid` modes. The grading code is unchanged. The bundled
`strict`, `pragmatic` and `aa-admin` packs are unchanged, and the report schema
is unchanged at 1. For the same snapshot, grades and report bytes are the same
apart from the version footer. No exit code changes. sdr-grader still reads no
Adobe credential, and the generator starts with the same arguments, environment
and working folder as in 1.8.0, so the credential that it looks up is the same.

### Adobe credentials

- (#192) In the `--dataview` and `--rsid` modes, sdr-grader now prints the
  notice lines of `cja_auto_sdr` and `aa_auto_sdr` on its own stderr. A notice
  says that a later release of the generator, e.g., `cja_auto_sdr` 3.15 or
  `aa_auto_sdr` 1.27.0, will use a different credential in your setup. Before,
  sdr-grader hid every line of the generator's stderr, so you got no warning.
  The lines pass when the generator succeeds and when it fails.
- (#192) Only two forms of line pass. One starts with `Notice [code]: `, where
  the code holds lower-case letters, digits and underscores, as `cja_auto_sdr`
  prints it. The other starts with `notice: `, as `aa_auto_sdr` prints it.
  `cja_auto_sdr` 3.14.0 and `aa_auto_sdr` 1.26.0 print their notices in these
  forms. Every other line of the generator's stderr stays hidden, as before.
- (#192) sdr-grader removes control characters and terminal escape sequences
  from each notice line. It prints each distinct line once and cuts a line
  after 2000 characters. It prints at most 20 notice lines. When the generator
  printed more, sdr-grader prints a line that starts with `warning
  [shell-child-notices]` and says how many were not shown.
- (#192) The line `warning [shell-child-diagnostics]: <tool> emitted
  diagnostics; content suppressed` still follows a successful run that wrote
  to stderr.
- (#192) The error after a failed generator now says `The error output of
  <tool> is hidden, except its notice lines.` A script that compares the whole
  line needs an update. The exit codes are unchanged.
- (#192) `--profile ""` now gives the error `invalid profile name
  [invalid_profile_name]`, as any other invalid name does. Before, it gave
  `--profile requires a non-empty value` with no code. The exit status is 1,
  as before.
- (#192) `docs/TROUBLESHOOTING.md` and the README now say which generator
  lines sdr-grader shows.

### Tests and repository files

These files are not part of the published package.

- (#192) The adapter test of the shared cases now fails when a rule that
  applies in part, e.g., `L1.1`, gets a case that `known-differences.json`
  does not name. Before, the test skipped such a case without a failure.
- (#193) `tests/standard_cases` holds a new copy of the shared cases of the
  standard, from the standard's commit ba04324. Only `codes-v1.json` changed.
  It has four new notice codes, and sdr-grader prints none of them itself.
- (#194) `docs/RELEASE_CHECKLIST.md` sorts the release rules into patch, minor
  and full tiers, with a tier test, a table of what each tier needs, and a
  record template for each tier. The soak, the beta evidence and the final
  audit belong to the full tier. Tests pin the tiers and the full-tier rules.

## 1.8.0 — 2026-11-29

Published November 29, 2026 as a scoped public preview. Announcement remains on
HOLD; see the [release record](docs/releases/1.8.0-readiness.md).

This minor release adds the `--profile` option to the `--dataview` and `--rsid`
modes. With it, sdr-grader meets the parts of the Adobe credentials standard,
version 1, that apply to it. The grading code is unchanged. The bundled
`strict`, `pragmatic` and `aa-admin` packs are unchanged, and the report schema
is unchanged at 1. For the same snapshot, grades and report bytes are the same
apart from the version footer.

### Adobe credentials

- (#186) You can now add `--profile NAME` to a `--dataview` or `--rsid`
  command. sdr-grader passes the name to `cja_auto_sdr` or `aa_auto_sdr` as
  `--profile NAME`. sdr-grader still reads no Adobe credential. A command
  without `--profile` starts the generator with the same arguments,
  environment and working folder as before.
- (#186) A profile name holds letters, digits, dots, underscores and hyphens
  only. It starts with a letter or a digit, and it is 64 characters or fewer.
  An invalid name is an error with the code `invalid_profile_name`, and the
  generator does not start. The message does not repeat the name.
- (#186) `--profile` is an error without `--dataview` or `--rsid`. It is also
  an error with `--trend`, because trend mode starts no generator. Each of
  these errors exits with status 1.
- (#186) When the generator exits with an error, the message now says that the
  generator's error output is hidden. It also names the command that tests a
  profile, e.g., `cja_auto_sdr --profile-test client-a`. When you gave no
  `--profile`, the command shows `NAME` in place of a profile name. Before, the
  message gave only the exit status. The message still starts with
  `shell error [child-exit]: <tool> returned status <n>`. A script that
  compares the whole line needs an update.
- (#186) The README and the troubleshooting guide now say that the generator
  finds the credential by its own lookup. They also say that the generator
  inherits the environment and the working folder unchanged.

### Tests and repository files

These files are not part of the published package.

- (#186, #187) `tests/standard_cases` holds a copy of the shared cases of the
  standard. This release has the final copy, from the standard's commit
  7198243. A new adapter test runs the 12 profile name cases and the case that
  checks the arguments of the generator. It skips every other case and gives
  the reason.
- (#186, #187) `known-differences.json` lists the rules of the standard that
  do not apply to sdr-grader, with a reason for each. It lists no differences.
- A new `.gitattributes` file keeps the copied cases with LF line endings, so
  their checksums match on every system.

## 1.7.2 — 2026-11-26

Published November 26, 2026 as a scoped public preview. Announcement remains on
HOLD; see the [release record](docs/releases/1.7.2-readiness.md).

This patch changes how the CJA and AA adapters read malformed snapshots. The
bundled `strict`, `pragmatic` and `aa-admin` packs are unchanged, and the
report schema is unchanged at 1. For a valid snapshot, grades and report bytes
are the same apart from the version footer. sdr-visualizer makes the same
adapter changes in brian-a-au/sdr-visualizer#144.

### Input contract changes

- (#179) A CJA `definition_json` value that decodes to a list or another
  non-object value now has the same limits as an object, which are a depth of
  100 and 10,000 nodes. A snapshot with a value over these limits is rejected
  as invalid input. A small non-object value is still read as an empty
  definition.
- (#179) For AA calculated metrics, these limits now apply to the whole
  `definition`, not only to `definition.formula`.
- (#179) An AA segment whose `definition` is not an object is now read as an
  empty definition before it is checked. Before, the adapter stored an empty
  definition but still reported depth, contexts and references from the
  original value.

### Grading changes for malformed input

- (#179) The adapters now treat these values as missing when they are not
  strings:
  - attribution and allocation settings
  - the calculated metric formula summary and formula functions
  - segment container contexts and the declared container type
  - component references

  Before, the adapters turned such a value into text, e.g., `"True"`.
- (#179) A segment container whose context is not a string no longer counts
  toward nesting depth. Before, such a container could trigger SEG-002 or
  SEG-007.
- (#179) SCH-008 and SCH-009 now use only references that are non-blank
  strings. Before, a derived field reference that was not a string, e.g., an
  object, was reported as a missing reference.

### Dependencies

- (#183) The lock file now pins PyYAML 6.0.4. The package still requires
  `pyyaml>=6.0`, so this does not change what an install requires.
- (#178, #180, #181, #182) Development and CI dependencies were updated. None
  of them ship in the package.

## 1.7.1 — 2026-11-13

Published November 13, 2026 as a scoped public preview. Announcement remains on
HOLD; see the [release record](docs/releases/1.7.1-readiness.md).

This patch changes no grading code. The bundled `strict`, `pragmatic` and
`aa-admin` packs are unchanged, and grades and report bytes for the same
snapshot are the same apart from the version footer.

- (#172) The README, and so the PyPI project page, now states that sdr-grader
  is an independent project and is not affiliated with or endorsed by Adobe.
- (#172) Code comments and the bundled distribution reference description no
  longer point to an internal design document. They point to the public docs
  instead. The description is not shown in reports.
- (#173, #174, #175) Development and CI dependencies were updated. None of
  them ship in the package.

## 1.7.0 — 2026-10-31

Published October 31, 2026 as a scoped public preview. Announcement remains on
HOLD; see the [release record](docs/releases/1.7.0-readiness.md).

This minor release fixes grading bugs, tightens several input contracts and
speeds up grading of large snapshots. The bundled `strict`, `pragmatic` and
`aa-admin` packs are unchanged at 3.0, 3.0 and 1.0, and the report schema is
unchanged at 1. Some CJA grades change, as described under "Grading changes".

### Grading changes

- (#167) CJA segment nesting depth now counts nested containers, as the AA
  adapter already did. The CJA adapter used to copy `cja_auto_sdr`'s
  `nesting_depth`, which also counts predicate and sequence step levels, so a
  single-container segment had a depth of 2 to 4. SEG-007 now gives the same
  result for the same definition on both platforms. CJA segments report a
  lower depth, SEG-007 fires less often under `strict`, and SEG-002 lists the
  new depths. The exported value is still used for a segment with no
  definition.
- (#166) Null, number, boolean and empty-string tag values are dropped
  instead of becoming the tags "None", "7" and "False". A component whose only
  tags are such values now counts as untagged for GOV-005. sdr-visualizer
  makes the same change.
- (#164) Trend mode counts each snapshot file once. A symlink to another
  snapshot in the directory no longer adds a second point or counts as
  history, so trend and directory mode agree.

### Input contract changes

- (#164) A rubric `grade_scale` with a repeated grade label is a rubric error
  (exit 3). `-` and `−` count as the same character, as they do in
  `--fail-below`.
- (#164) `--pack` accepts only the name of a bundled pack. A path such as
  `../packs/strict`, a trailing slash or a case variant now exits 1 and lists
  the available packs. Use `--rubric PATH` for other packs.
- (#155) Path, ID and grade options reject an empty value with exit 1. Before,
  `--fail-below ""` turned the threshold off.
- (#155) `--at` is rejected unless the input is a snapshot directory.
- (#155) `--rsid` and `--dataview` reject an ID that starts with `-`.
- (#155) `--output` and `--json` can no longer replace a snapshot inside a
  snapshot or trend directory, or a YAML file inside a `--rubric` directory.
- (#156) Duplicate keys inside JSON-encoded definitions, tag lists and
  reference lists are rejected, as they already are in the snapshot itself.
- (#156) An AA calculated metric whose `allocation` is not a string or null is
  rejected with a clean error instead of a traceback.
- (#165) The snapshot structure budget is raised from 250,000 to 1,000,000
  nodes. The largest snapshot in the private compatibility corpus has about
  130,000 nodes.

### Fixes

- (#156) Snapshots on stdin are read as UTF-8 whatever the terminal's locale,
  and they may start with a byte order mark, like files.
- (#165) `--extra-input` files may start with a byte order mark.
- (#165) A NaN name or type in a snapshot counts as missing instead of
  becoming the text "nan".
- (#165) Platform detection reads the same AA report suite key as the
  adapter.
- (#165) The CLI prints `warning [aa-fetch-status]` when an AA snapshot
  records a degraded or partial fetch. Grading is unchanged.
- (#155) An unreadable snapshot directory is reported as unreadable instead of
  empty.

### Performance

- (#154) NAME-004 counts synonym words in one pass, and structure validation
  skips the surrogate check for ASCII strings. On the largest test snapshot a
  run takes about a third less time, and a six-snapshot trend run about 40%
  less. Output is unchanged.

## 1.6.3 — 2026-10-30

Published October 30, 2026 as a scoped public preview. Announcement remains on
HOLD; see the [release record](docs/releases/1.6.3-readiness.md).

This patch changes no grading code. The bundled `strict`, `pragmatic` and
`aa-admin` packs are unchanged, and grades and report bytes for the same
snapshot are the same apart from the version footer.

- (#151) Advance the tested-through generator markers to `cja_auto_sdr` 3.13.6
  and `aa_auto_sdr` 1.24.5. Snapshots that declare those versions no longer
  print a newer-than-tested warning. Later versions are still accepted with the
  warning.
- With `cja_auto_sdr` 3.13.6, some segments report a greater nesting depth,
  because that release now counts the steps of sequential segments. SEG-007 can
  flag more segments as a result. This comes from the generator's snapshot, not
  from a change in sdr-grader.

## 1.6.2 — 2026-10-30

Published October 30, 2026 as a scoped public preview. Announcement remains on
HOLD; see the [release record](docs/releases/1.6.2-readiness.md).

This patch changes no grading behavior. The bundled `strict`, `pragmatic` and
`aa-admin` packs are unchanged, and grades and report bytes are the same apart
from the version footer.

- (#144, #145) Python 3.13 and 3.14 join the verified matrix. The source suite
  runs on Python 3.11 through 3.14, and the release workflow installs the built
  wheel and sdist and the published package on all four versions. The README,
  platform coverage guide and package classifiers now name Python 3.11 through
  3.14. The installation requirement is still Python 3.11 or newer.
- (#140) The README preview notice is shorter, and its Python badge matches
  `sdr-visualizer`.
- Maintainer tooling only: CI runs tests in parallel (#143), and the pinned uv
  moves to 0.13.6 (#147, #148). The release installer's PyPI retry accepts the
  newer uv wording of the same "no such version" diagnostic.

## 1.6.1 — 2026-10-27

Published October 27, 2026 as a scoped public preview. Announcement remains on
HOLD; see the [release record](docs/releases/1.6.1-readiness.md).

This patch changes no grading behavior. The bundled `strict`, `pragmatic` and
`aa-admin` packs are unchanged, and grades and report bytes are the same apart
from the version footer.

- (#137) Advance the tested-through generator markers to `cja_auto_sdr` 3.13.2
  and `aa_auto_sdr` 1.24.1. Snapshots that declare those versions no longer
  print a newer-than-tested warning. Later versions are still accepted with the
  warning. Real `cja_auto_sdr` exports do not declare a tool version, so they
  never warn.

## 1.6.0 — 2026-10-27

Published October 27, 2026 as a scoped public preview. Announcement remains on
HOLD; see the [release record](docs/releases/1.6.0-readiness.md).

This release narrows the accepted input. Custom rubric packs and
`.sdr-grader.yaml` files that loaded with 1.5.5 can now fail with exit code 3.
The bundled `strict`, `pragmatic` and `aa-admin` packs are unchanged, and their
grades and report bytes are the same apart from the version footer.

- (#133) Each check declares the params it reads. A rule param that its check
  does not declare is a configuration error (exit 3), and the message suggests
  the closest valid key. Before this change, a misspelled param such as
  `min_consistancy` was ignored and the check ran with its default.
- (#133) Declared param values are checked when the pack loads, e.g.,
  `target: dimensons` and `deprecated_allocations: "linear"` are now errors.
  `targets: []` is rejected because it grades nothing. `null` is rejected on
  params whose check does not treat null as "not given". A `reference_date` or
  `last_sdr_update_at` that the grader cannot parse is an error. A blank value
  (`""`) still loads.
- (#133) Unknown keys are rejected in `_meta.yaml`, in `grade_scale` entries, in
  category files, in rule entries, at the top level of `.sdr-grader.yaml` and in
  its `suppress` entries, e.g., a misspelled `supress:` section.
- (#133) Any string key that starts with `x_` is ignored at all of those levels
  and inside `params`. Use it for your own notes. To migrate a pack or config
  that now fails, correct the key, delete it, or add the `x_` prefix.
- (#133) Every rule's params are checked when the pack loads, including rules
  that are suppressed and rules whose `platforms` exclude the snapshot. A bad
  `sdr_doc_present` or `history_present` override in such a rule now fails;
  before, it was checked only when the rule ran. The error text is unchanged.
- (#127) A duplicate key within one JSON object is rejected before grading
  (exit 1) instead of silently keeping the last value, even if the repeated
  values are identical. This applies to snapshot files, stdin, child-generator
  output, trend inputs and `--extra-input` files. Malformed optional history
  siblings are ignored and do not count as history evidence.

## 1.5.5 — 2026-10-17

Published October 17, 2026 as a scoped public preview. Announcement remains on
HOLD; see the [release record](docs/releases/1.5.5-readiness.md).

- (#119) Reject YAML aliases (`*name` references to an anchor) and YAML nested
  deeper than 64 levels in rubric packs and `.sdr-grader.yaml`. A plain anchor
  without an alias still loads. This breaks configs that used aliases; inline
  the values instead.
- (#119) Validate numeric rule params when the rubric loads: `threshold`,
  `min_consistency`, `min_similarity` in [0, 1]; `max_complexity` ≥ 0;
  `max_depth`, `cap_days`, `max_age_days` integers ≥ 0.
- (#119) Reject suppression `category_weights` that leave no positive weight
  (exit 3); previously these graded A (100%).
- (#122, closes #118) Reject suppression that leaves no applicable rule in a
  weighted category (exit 3); previously this graded A (100%).
- (#119) Non-finite or oversized snapshot numbers and malformed
  `--distribution-data` files no longer cause a traceback; snapshot directories
  ignore broken symlinks and subdirectories named `*.json`.
- (#122) `--extra-input` payloads are checked like snapshots (depth 100,
  250,000 nodes, no surrogate code points) on every Python version; deeper
  inputs now exit 1.
- (#122) Rule IDs, `suppress` rules, and `severity_overrides` keys must be
  printable text of at most 64 characters; configuration error messages no
  longer echo long or control-character text.
- (#120) A rule listed twice under `suppress` is a configuration error. The
  skipped-rules list shows only rules that apply to the snapshot's platform; the
  component-scoped note names its rules; "1 rule skipped" is singular.
- (#120) The near-duplicate calculated metric check uses prefix filtering:
  findings are identical, and a 16,000-metric synthetic snapshot dropped from
  34.4 s to 0.65 s.
- (#120) Snapshot-tool runs give the child an empty stdin, report timeouts
  before pipe errors, and stop descendants that keep output pipes open more than
  5 seconds after the tool exits. Descendant cleanup applies on macOS and Linux;
  on Windows only the direct child is terminated.

## 1.5.4 — 2026-10-17

Published October 17, 2026 as a scoped public preview; announcement on hold. See
the [release record](docs/releases/1.5.4-readiness.md) for evidence and unverified
gaps.

- Report malformed suppression and rubric YAML as controlled validation errors
  (CLI exit 3), without a traceback or changes to existing reports. This covers
  list/mapping severities, invalid UTF-8, the reproduced scalar-construction
  failures, and overflowing numeric weights or grade-band minima.

Accepted-input findings, scores, thresholds, severities, denominators, and
renderer behavior remain unchanged. Component-scoped suppression remains
unapplied. Default strict/pragmatic packs remain 3.0, standalone aa-admin remains
1.0, and report schema remains 1. Generated report version text changes to 1.5.4.

## 1.5.3 — 2026-10-16

Patch preparation recorded October 16, 2026. See the
[release record](docs/releases/1.5.3-readiness.md) for candidate evidence and the
[GitHub release](https://github.com/brian-a-au/sdr-grader/releases/tag/v1.5.3)
for publication status. Publication and announcement have separate gates.

- Reject malformed AA attribution aliases and Unicode/JSON numeric parsing
  failures with controlled input errors while preserving existing output files.
- Enforce generator deadlines when descendants retain pipes after the parent
  exits; clean up the process group and close pipes from their owning readers.
- Make plugin duplicate-key errors fixed and payload-free.
- Disclose component-scoped suppression as unapplied and count skipped rule IDs
  accurately. Component suppression still does not change findings or scores.
- Align preview, support, pack compatibility, installed commands, and public
  bug-report privacy guidance; reconcile release approval stages, required
  checks, dependency retry subscriptions, and frozen-main automation handling.

Valid-input grades, findings, thresholds, severities, and scoring denominators
are unchanged. Methodology strings and skipped-rule counts can change full
HTML/JSON bytes. Default packs remain 3.0, standalone aa-admin remains 1.0, and
the report schema remains 1. Pretag builds are engineering verification only.

## 1.5.2 — 2026-09-30

Published to PyPI and GitHub on 2026-10-01. Correction dated 2026-10-16:
this supersedes the preparation note “Patch candidate; not yet published.”
Publication does not constitute announcement approval. Bundled rubric versions
and JSON schema 1 remain unchanged.

- Resolve common CJA exporter timezone abbreviations in snapshot reporting and
  select usable timestamp aliases when an earlier field is blank, malformed,
  or the wrong type. Custom governance date parsing remains unchanged.
- Label report dates as “Snapshot captured” and display “Timestamp unavailable”
  when no timestamp can be resolved. Schema-1 JSON retains its legacy fallback
  timestamp and ID, with additive `generated_at_source` provenance so consumers
  can distinguish missing evidence from a real Jan 1 capture date.

## 1.5.1 — 2026-09-21

Documentation and release-metadata patch; no grading behavior change. The same
input and rubric produce the same grade as 1.5.0, apart from the version string
in the report footer. Bundled packs stay `strict@3.0` / `pragmatic@3.0`,
standalone `aa-admin@1.0`, and report schema 1.

- Reconcile the 1.5.0 changelog note to record that the release was published,
  keeping the distinction that publication is not announcement approval.
- Bump package, plugin, marketplace, and release-pinned documentation identities
  to 1.5.1 and regenerate examples so their footer carries the new version.

## 1.5.0 — 2026-09-20

Published to PyPI and GitHub on 2026-09-21 as a scoped public preview. Public
announcement remains gated on the release checklist.

- Normalize structured AA/CJA tag objects by name or ID, keeping tag-dependent
  checks consistent with the visualizer instead of stringifying object data.
- Include AA-001 through AA-004 in both default rubric packs, now version 3.0:
  31 total definitions, with 27 applicable checks each for AA and CJA. Compare
  expanded eVar fields and supplementary event configuration against declared
  expectations. Missing evidence is excluded and disclosed. Retain the
  standalone `aa-admin@1.0` pack. Existing scores without AA evidence stay the
  same; scores with assessed AA evidence use the expanded category denominators.
  Live tenant validation is pending.
- Make release-soak monitoring candidate-bound and inactive until explicitly
  configured. Verify actual checkpoint jobs and start evidence, retain a full
  timeline, and separate soak completion from human announcement approval.
- Add tracked beta/readiness records and an independent calibration protocol.
  Correct the AA API coverage description to distinguish supported eVar read
  expansions from unavailable success-event configuration and CJA-only rules.

- Reframe the project as a public preview with provisional, maintainer-judgment
  grading. Document the 27 applicable checks per platform
  and the administration evidence boundary, and require human review before
  production changes.
- Distinguish offline file and directory grading from credentialed, networked
  child-generator modes. Align support claims with the verified Ubuntu/Python
  3.11 and 3.12 matrix; describe macOS/Python 3.12 as historical local exercise
  and retain Windows instructions as unverified guidance.
- Mark package maturity as Beta and remove the OS-independent classifier while
  retaining the Python 3.11-or-newer installation constraint.

## 1.4.0 — 2026-09-12

- Bundled rubric policy `2.1` excludes explicitly typed, unresolved calculated-
  metric-to-segment references from SCH-002 and CALC-002 on AA and CJA, in both
  strict and pragmatic. They remain unresolved and unverified; genuinely invalid
  references in this category are also unscored.
- Preserve canonical references and all other checks. Mixed findings keep the
  full per-rule penalty. Excluded-only rules leave the scoring denominator and
  are disclosed as not assessed. Methodology retains all excluded relationships
  as non-scoring diagnostics, including when both checks cover the same pair.
- Preserve snapshot formats and report JSON schema `1`. Existing snapshots need
  no re-export. Custom packs without the new boolean parameter retain the old
  policy; policy `2.1` requires grader `1.4.0` or later.
- Regrading can change historical scores, grades, and threshold exits. Removing
  some entries does not necessarily improve a score: the six-pair CJA comparison
  stayed at 38 strict / 53 pragmatic because other references kept both rules
  failing. Compare reports using the same package and rubric policy.

## 1.3.1 — 2026-09-08

- Resolve CJA calculated-metric segment references stored in exporter-supported
  object/list wrappers. Preserve the full target ID before reconciling its
  abbreviated summary, removing false SCH-002/CALC-002 findings and their
  existing penalties when the exact segment is present in the snapshot.
- Retain findings for genuinely missing targets and missing dependencies inside
  resolved segments. Do not infer project-only availability or project bindings.
- Preserve offline, deterministic grading, AA behavior, global inventory counts,
  rubric pack `2.0`, JSON schema `1`, and scoring arithmetic. Corrected findings
  can change grades and threshold exits; compare snapshots with the same grader
  version and evidence coverage.

## 1.3.0 — 2026-09-07

One correctness release for boolean evidence, filename chronology, attribution
documentation, segment identities, and custom governance dates. Rubric pack
`2.0`, JSON schema `1`, thresholds, severities, category weights, grade bands,
and scoring arithmetic remain unchanged. Package version identifies corrected
behavior; rubric version alone does not imply identical findings across releases.

- Interpret governance flags and CJA setting `enabled` fields as booleans or
  trimmed, case-insensitive `true`/`false` strings. Null falls through; false
  stops fallback. Validate only the selected precedence source and reject
  conflicting aliases. Textual false may restore GOV-001/GOV-003 findings
  and lower grades, or remove spurious ATTR-004/SCH-007 findings for disabled
  settings. Unsupported flags produce snapshot exit 1 or consumed custom-rule
  override exit 3; malformed selected nested model objects produce exit 1.
- Preserve filename UTC offsets and fractional seconds in latest selection,
  `--at`, and trends. Malformed timestamp tokens now produce exit 1 instead of
  partial parsing or mtime fallback. Undated directory fallback and trend
  skipping remain. Correct chronology can change the selected grade, trend
  delta, and latest-point threshold exit.
- Recognize explicit `time decay` and `time-decay` descriptions in ATTR-004,
  without requiring the word `attribution`. Unrelated descriptions still fire.
  Removing the false positive can raise a grade and change a failing gate to
  a pass.
- Reject conflicting normalized segment IDs in both adapters and direct
  grading before scoring (exit 1, no new report). Equal normalized duplicates
  retain their counts; canonical reference comparison does not mutate records.
  Unique IDs, valid chains/cycles, and cross-kind ID reuse remain supported.
- Use the shared UTC parser in opt-in custom GOV-002/GOV-006. Offset/fractional
  ISO equivalents and the fixed shared timezone abbreviation allowlist now
  provide date evidence. Missing/invalid dates still do nothing; explicit
  reference dates and strict day/rate comparisons remain. Newly recognized
  dates can restore findings and change threshold exits from 0 to 2.
- Preserve prior reference-evidence, optional AA definition, stable score
  summation, suppression validation, and component-count corrections. Keep
  the immutable v1.2.2 comparison and add a separate pinned v1.2.9 comparison
  with exact expected corrections and reportless errors.

Upgrade: replace malformed flags with explicit booleans, resolve conflicting
segment records at their source, and fix malformed filename timestamps. Rerun
stored snapshots with one pinned package/pack combination before rebaselining
CI gates. Successful grading still exits 0, threshold failure exits 2, invalid
snapshot input exits 1, and invalid rubric input exits 3. Input errors preserve
existing reports. See `docs/CORRECTNESS_AUDIT_1.3.0.md` for evidence and limits.

Release verification is a separate prerequisite: immutable artifact identity
and every required public-install matrix entry must explicitly succeed; skipped
verification cannot count as release completion. No intermediate grading
release is published for these units.

## 1.2.9 — 2026-09-07

Patch scope: preserve CJA reference evidence across supported exporter
representations. Rubric pack `2.0`, JSON schema `1`, thresholds, severities,
and scoring arithmetic are unchanged. Corrected findings can change scores,
grades, and threshold-based exit codes for affected CJA exports.

- Preserve canonical references from nested calculated-metric and segment
  definitions, including full exports and records-only inventories.
- Reconcile shortened summaries only with a unique same-kind canonical
  reference in the same definition; keep ambiguous references unresolved.
- Accept native arrays, JSON array strings, and tabular reference lists without
  turning malformed values or comparison literals into component references.
- Sort and deduplicate references for deterministic findings. Update the
  immutable-baseline compatibility gate to allow only the documented CJA
  reference ordering change while preserving substantive comparisons.
- Preserve v1.2.8 category-weight ordering, suppression-scope validation, and
  malformed optional AA definition behavior.
- Document the v1.2.8 public-install propagation failure and skipped-verifier
  retry defect separately; this patch does not change the release workflow.

## 1.2.8 — 2026-09-07

Patch scope: deterministic CI gates and malformed-input validation. Rubric
pack `2.0`, JSON schema `1`, rule thresholds, severities, and grade bands stay
unchanged.

- Use stable sums for category weights and overall scores so equivalent YAML
  mapping orders cannot change a rounded score, letter grade, or CI exit.
- Reject malformed suppression component scopes instead of silently widening
  them to whole-rule suppressions; reject non-string component entries.
- Preserve the empty-formula fallback for malformed optional AA calculated-metric
  definitions, including nested and typed-node lists, without leaking references.
- Preserve the broader audit as baseline evidence. Findings 5, 6, and 10 are
  addressed here; reference normalization and other policy-sensitive work
  remain separate iterations.

## 1.2.7 — 2026-09-07

Correctness-evidence patch. Rubric pack `2.0`, JSON schema `1`, thresholds,
severities, and scoring arithmetic are unchanged. Corrected findings can
change scores, grades, and threshold-based exit codes for affected exports.

### Fixed

- Extract AA references from typed definition nodes; literal comparison
  values no longer become fake component references. Preserve named formula
  operands and saved-segment filters instead of collapsing formulas to empty
  function calls.
- Keep CJA metric and dimension namespaces distinct in derived-field cycle
  and reference checks, while preserving established dimension aliases.
  Apply those aliases when identifying deprecated components with consumers.
- Exclude unavailable segment definitions from duplicate detection. Preserve
  formula case and require known definitions to agree before grouping equal
  calculated-metric summaries; ignore empty and dash-only formula text.
- Describe unresolved references as export evidence in titles, explanations,
  and remediation for both packs. Verify the source platform before changing
  components; omitted inventories do not prove a broken live implementation.
- Include segments and calculated metrics in the evaluated-component count
  in JSON, the HTML footer, and the report summary.
- Detect saved-segment cycles using exported IDs, including IDs without a
  `segments/` prefix, while keeping valid chains and external references clear.
- Add synthetic positive/negative reproductions and HTML/JSON/exit-code
  regression coverage. See `docs/CORRECTNESS_AUDIT_1.2.7.md` for evidence and
  remaining limitations.

## 1.2.6 — 2026-09-07

Publishes the CJA reference fixes documented in the 1.2.5 candidate below,
plus a release-workflow correction. The 1.2.5 tag is retained as an
unpublished candidate; no 1.2.5 package was uploaded to PyPI.

### Fixed

- Continue publication after successful artifact and plugin checks even
  when the mutually exclusive build or recovery job is skipped. Every
  publication step still requires its direct prerequisites to succeed and
  stops on cancellation.
- Cover the complete publication dependency chain with a regression test
  so a successful build cannot silently skip all publication jobs again.


## 1.2.5 — 2026-09-07

CJA reference-resolution patch. Rubric pack `2.0`, JSON schema `1`, rule
thresholds, and severities are unchanged. Corrected findings can change
scores, grades, and threshold-based exit codes for affected snapshots.

### Fixed

- Recognize the built-in Events, Sessions, and People metrics even when
  the CJA export omits their inventory rows. Preserve Adobe's legacy API
  IDs (`metrics/occurrences`, `metrics/visits`, and `metrics/visitors`)
  while removing their false broken-reference entries from reports.
- Resolve CJA dimension references across `dimensions/` and `variables/`
  aliases without treating metrics as dimension aliases or adding
  fabricated components to inventory counts.
- Clarify that segment and calculated-metric references absent from an
  export are not proof of a broken live implementation; verify the source
  platform and exported inventory before changing components.

### Changed

- Refresh release-pinned documentation, plugin metadata, and generated
  report examples for 1.2.5.
- Allow the reviewed reference corrections in the pinned v1.2.2 compatibility
  check while retaining exact comparison of other findings, scores, schema,
  categories, exits, and trend data.

## 1.2.4 — 2026-09-04

Maintenance and performance patch. Grading rules, rubric `2.0`, JSON schema `1`,
findings, scores, and exit codes are unchanged.

### Changed

- Consolidated duplicate finding construction and score-to-letter logic while
  preserving both existing grading-helper import paths.
- Removed unused Pydantic and four exclusive transitive dependencies.
- Replaced per-character Python Unicode validation with an equivalent compiled
  range check. On four bundled fixtures, adaptation and grading measured
  1.38–1.77× faster; HTML and JSON output hashes remained identical.
- Removed no-op mappings, unreachable checks, an import-only smoke assertion,
  and a machine-speed assertion while retaining behavioral coverage.
- Updated development and release dependencies through Dependabot, and made
  release-validator tests enforce exact pins and hashes without freezing versions.
- Refreshed release-pinned documentation, plugin metadata, and example footers.

## 1.2.3 — 2026-08-09

Maintainer-approved presentation-only patch release paired with
`sdr-visualizer` 1.0.8. Grading, report JSON, rubric `2.0`, and schema `1`
contracts are unchanged.

- Added four deterministic, HTML-only presentation palettes in the exact
  public order `default`, `ADBE`, `OMTR`, `BLUE` for normal and trend reports.
  Rubric selection, report data, JSON, findings, scores, grades, and exit codes
  are unchanged.
- Added a copy-safe color-pack contract snapshot for cross-repository parity
  checks over catalog, source swatches, role names, and text/non-text contrast
  pairs, and made a green, linked `sdr-visualizer` sibling change in the same
  release cycle a release requirement. Palette names and source swatches are
  inspiration only; they include no logos and imply no affiliation,
  endorsement, or official approval.
- Corrected the default high-severity presentation color to the accessible
  shared role value, recolored the default distribution view without changing
  report JSON, and expanded mirrored contrast gates for text and controls.

## 1.2.2 — 2026-08-03

Documentation and release-assurance patch. Grading rules, rubric pack `2.0`,
report schema `1`, CLI behavior, scores, findings, and exit codes are unchanged.

### Fixed

- The package README now uses release-aware absolute links that render and
  resolve from PyPI, gives an installed-wheel quickstart for each supported
  operating-system command style, and distinguishes installed workflows from
  source-checkout maintenance tasks.
- Public schema, privacy, CI, customization, troubleshooting, extension, and
  Claude follow-up guidance now matches the shipped package and its actual
  trust, network, provenance, and helper boundaries.
- Generated report copy uses the provenance-neutral distribution label
  `Overall score vs reference distribution` and describes the real rule-audit
  path without promising a per-finding source-YAML link.

### Changed

- Release validation now checks strict long-description rendering, wheel and
  sdist description equality, exact package inventory, isolated installation,
  and compatibility with the immutable `v1.2.1` baseline.
- The tagged workflow pins uv `0.11.16`, builds immutable distributions once,
  and passes their named artifacts and digests through smoke, approval,
  publication, and post-publication verification jobs without rebuilding.

### Security

- Pre- and post-publication README checks use bounded unauthenticated HTTPS,
  validate every redirect against explicit host and path allowlists, and
  distinguish exhausted transient transport failures from persistent content
  or policy defects.

## 1.2.1 — 2026-08-01

Patch release aligning the public grader package with the input-safety boundary
qualified for [`sdr-visualizer` v1.0.6](https://github.com/brian-a-au/sdr-visualizer/releases/tag/v1.0.6).
Grading rules, rubric pack `2.0`, report schema `1`, and scoring output are
unchanged.

### Fixed

- CJA tag/reference lists and AA tag lists decoded from embedded JSON now use
  the shared depth-100 and 10,000-node resource limits. Decoder resource
  failures are reported as invalid input rather than being silently coerced.
- Snapshot and embedded-JSON strings reject Unicode surrogate code points,
  preventing malformed values from reaching diagnostics or rendered reports.
- Directory selection, history evidence, and trend discovery now consume one
  complete, stable `*.json` candidate list and report directory inspection
  failures through the normal invalid-input path.

### Changed

- Shared adapter and input defenses are parity-aligned with `sdr-visualizer`
  v1.0.6. The tested-through generators remain CJA `3.11.7` and AA `1.21.10`.
- The README relies on the live test-workflow badge instead of a fixed numeric
  test-count badge that could drift as coverage grows.
- GitHub Actions and development-only dependencies were refreshed. Runtime
  dependencies and supported Python versions are unchanged.

## 1.2.0 — 2026-07-29

### Changed

- **The report JSON contract is now schema `1`.** JSON includes stable
  `instance_id` alongside platform/adapter, rubric, and grader version
  context. The deprecated `impact_pts` remediation alias remains equal
  to `priority_weight` throughout `1.2.x`.
- **Claude report comparisons are context-gated.** The bundled helper
  compares only schema-1 reports for the same instance, platform,
  adapter family, and rubric pack/version. Legacy reports remain
  readable for single-report operations with a visible warning.
- **Bundled rubric packs are now `2.0`.** Strict and pragmatic contain
  27 rules. Scores produced by pack `2.0` are not comparable with pack
  `1.0`; re-baseline CI thresholds, regenerate stored trends, and
  rebuild leaderboard distributions before comparing results.
- **Snapshot history is evidence-based.** Directory and trend modes
  recognize history only when another readable snapshot has the same
  platform and instance ID. Every point in a multi-snapshot trend uses
  the same history evidence; unrelated, mixed-platform, malformed, and
  single-snapshot inputs do not silence `GOV-001`.
- **Suppression references are validated.** Unknown rule IDs in
  suppressions or severity overrides, and unknown category-weight keys,
  now fail with rubric-validation exit code 3 before any report is
  published.
- **Configuration failures are controlled.** Malformed rubric or
  suppression YAML, boolean/non-finite/negative weights, fractional or
  non-positive severity weights, and out-of-range grade bands now fail
  with contextual exit code 3 and no output.
- **Generator compatibility warnings are live.** Newer parseable
  `cja_auto_sdr` and `aa_auto_sdr` versions warn once through the normal
  CLI path; the validated CJA 3.11.7 and AA 1.21.10 releases, older versions,
  and unparseable versions stay quiet.
- **Finding evidence is complete in JSON.** Rule checks no longer discard
  component evidence before serialization. HTML remains bounded to 50
  displayed items per component block and reports the hidden-item count.
- **SCH-003 now measures the statistic it grades.** The bundled rule and
  threshold-analysis script both evaluate configured targets independently and
  use the maximum missing-description ratio. Strict uses `0.56` and pragmatic
  uses `0.81`; these remain maintainer-selected thresholds rather than a
  calibration claim.
- **Private evidence is now described accurately.** The 108-snapshot private
  cohort (100 CJA Data Views and 8 AA report suites) is compatibility evidence.
  Zero entries are currently admitted to the calibration cohort, so v1.2.0
  makes no grading-calibration claim. Release approval binds aggregate-only
  results to the exact candidate without publishing snapshots, identifiers,
  fingerprints, raw scores, or local paths.
- **Paired compatibility is released.** The current generator and snapshot
  paths were validated alongside
  [`sdr-visualizer` v1.0.4](https://github.com/brian-a-au/sdr-visualizer/releases/tag/v1.0.4).
- **AA segment references are normalized.** Component and segment IDs embedded
  in AA segment definitions now reach cross-reference, broken-reference, and
  circular-segment checks.

### Removed

- `GOV-002`, `GOV-007`, and `GOV-008` are no longer bundled. `GOV-002`
  had no deterministic reference-date input in a default run, while
  `GOV-007` and `GOV-008` treated raw share counts as grading evidence.
  The deterministic `snapshot_age` check remains registered for custom
  packs that provide an explicit `reference_date`.
- The registered raw-count checks `cardinality_concerns`,
  `calc_metric_shared_unapproved`, and
  `segment_shared_unapproved` have been removed. Replacement rules must
  measure a normalized rate, structural invariant, or explicit policy
  rather than raw tenant size.

### Added

- A valid repository Claude Code marketplace. Install with `/plugin
  marketplace add brian-a-au/sdr-grader`, `/plugin install
  sdr-grader@sdr-grader`, and `/reload-plugins`; invoke the plugin skill
  as `/sdr-grader:sdr-grader`.
- Installed release identity is available through `sdr-grader
  --version`. Release candidates now require one sdist and one
  sdist-built wheel whose versions, inventories, packaged resources,
  source bytes, and SHA-256 provenance all pass the repository verifier.
- Release automation now keeps pull-request checks read-only, creates a
  tested GitHub draft before publication, gates trusted PyPI publishing
  and GitHub publication through separate environments, attests the
  exact candidate bytes, and verifies both public endpoints afterward.
- The repository now includes CodeQL and dependency review workflows,
  CODEOWNERS, a Code of Conduct, a supported-version security policy,
  and a maintainer release/recovery checklist.

### Security

- The Claude helper bounds and validates its input, rejects duplicate
  keys and non-finite values, performs no writes/network/subprocess
  operations, and pre-approves only its exact Python command prefix.
- Release archives reject path escapes, links, duplicate members,
  expanded-size overruns, and private/local/cache/test content before
  their digests can become publishable evidence.
- Every GitHub Action is pinned to a reviewed full commit SHA, checkout
  credentials are not persisted, and OIDC authority exists only in the
  protected PyPI publisher job.

### Performance

- `CALC-014` uses a deterministic inverted index to avoid comparing disjoint
  calculated-metric reference sets. Its output is oracle-equivalent to the
  previous pairwise implementation, and a 10,000-disjoint-metric regression
  performs zero Jaccard comparisons within the registered budget.

## 1.1.5 — 2026-07-19

Test and reliability hardening for validation, adapter normalization,
CLI failures, input loading, rule boundaries, and trend reporting. No
grading rules, thresholds, CLI exit codes, or normalized outputs change.

### Internal

- Expanded deterministic characterization and boundary coverage across
  the shipped package, including malformed-input and dependency-failure
  paths.
- Raised the shared local, pull-request, and tagged-release line-coverage
  gate from 90% to 99.00% with two-decimal precision. The deterministic
  no-fuzz suite reports 100.00% coverage.
- Kept generated root specs and local `docs/specs/` and `docs/plans/`
  artifacts out of release diffs through explicit Git ignore rules.

## 1.1.4 — 2026-07-18

Hardening and cleanup from the v1.1.2 branch review (findings F38 to
F49), plus the remaining follow-ups from issue #18. No rule thresholds
or grade calculations change.

### Fixed

- **LAUNCH-001** no longer crashes when the launch payload carries a
  null or non-dict property; the finding renders with the property
  name shown as unknown.
- **Rubric loading.** A pack whose `category_weights` keys collapse to
  the same category slug now fails to load with an error naming both
  keys, instead of rendering a page that silently merges categories.
- **Trend report.** Header cards and table rows resolve duplicate
  category slugs the same way (first wins). `TrendReport.first` and
  `.latest` raise a clear error on an empty report instead of a bare
  `IndexError`, and `dir(sdr_grader.trend)` now lists
  `build_trend_report`.
- **Charts.** The category comparison chart clamps its median ticks to
  the axis, matching the 1.1.2 histogram fix. Distribution data files
  now fail loudly at load when percentile values are invalid or the
  interquartile range is inverted.
- **Snapshot selection.** Filename timestamps and filesystem mtimes now
  share an aware UTC scale, so local-time mtime conversion cannot
  misorder an untimestamped file against a timestamped file.

### Internal

- One canonical naive-means-UTC helper is shared by the timestamp
  parser and renderers, alongside one ISO-Z formatter, one human-date
  formatter, and a single raw timestamp conversion per trend row.
- The trend table cell template collapsed to a single element, with a
  whitespace-only update to the generated trend example.
- Removed the stale hand-built `examples/sample-report.html`; the
  generated `examples/templated-report.html` remains the canonical
  renderer golden.
- Added regression coverage for the trend package's lazy-attribute
  failure path and its bare `.delta` header rule.
- Source distributions explicitly exclude local `.claude/` state and
  worktrees so development artifacts cannot enter a published archive.

## 1.1.3 — 2026-07-18

Adapter fixes for real-world CJA and AA exports, mirrored from the
sdr-visualizer corpus-fidelity round. No rules, checks, or grades change.

### Fixed

- **CJA adapter.** Real cja_auto_sdr exports carry the generation
  timestamp only under the key "Generated Date & timestamp and
  timezone"; the adapter now reads it, after the existing synthetic
  keys, so `snapshot_taken_at` is populated for real exports.
- **Both adapters.** `created_at` and `modified_at` come back as None
  when the raw export carries a non-string value, instead of passing a
  fabricated value through, and the CJA derived-field `data_type` gets
  the same string cast the metric and dimension paths already used.

## 1.1.2 — 2026-07-17

Trend report bug fixes and small rendering fixes, plus one adapter
feature merged earlier in this cycle. No rules, checks, or grades
change.

### Added

- **Adapters.** A generator-version warning (PR #17): when a snapshot
  was produced by a newer cja_auto_sdr generator than the newest version
  this release was tested against, the adapter warns that newer snapshot
  fields may not be represented. Unparseable versions never warn.

### Fixed

- **Trend report.** The snapshot table keeps its columns aligned when a
  snapshot is missing a category. The page header and container are now
  styled; the template previously referenced CSS classes that no
  stylesheet defined. An empty trend report raises a clear error instead
  of crashing. The trend renderer no longer imports the grading engine,
  restoring the renderer-standalone contract.
- **Date rendering.** Month names come from a fixed English table
  instead of the process locale, and naive datetimes are treated as UTC
  everywhere, so embedding hosts get identical output regardless of
  locale or machine timezone.
- **Charts.** The distribution histogram clamps its inputs and tolerates
  inverted percentiles instead of emitting a rect with negative width.
- **LAUNCH-001** no longer emits an empty paragraph block when a rule
  has no remediation text.

### Docs

- The SCH-005 docstring no longer promises `stale_days` behavior the
  check does not implement; the real check is deferred to 1.2.0.

## 1.1.1 — 2026-07-13

A packaging-only release. No rules, checks, or grades change, so grades
are identical to 1.1.0.

### Fixed

- **Local working artifacts no longer ship in the source distribution.**
  The `.superpowers/` and `.hypothesis/` directories were bundled into the
  sdist because `.gitignore` did not cover them, and hatchling reads
  `.gitignore` to decide what the sdist contains. They are now ignored,
  and `pyproject.toml` excludes them from the sdist target as a second
  guard. The sdist is uploaded to PyPI and is world-readable regardless of
  the git repository's visibility, so these never belonged in it. The
  wheel was already clean and is unchanged.

### Changed

- **Richer PyPI metadata.** Added trove classifiers and keywords to
  `pyproject.toml`. No runtime change.

## 1.1.0 — 2026-07-11

This release adds six rules, removes two rules that a corpus audit showed
could not tell a good implementation from a bad one, and fixes a wide set
of bugs in the adapters, the input pipeline, and the renderer. The default
packs now hold 30 rules across the same 6 categories. Grades can shift
from 1.0.0 because the default packs changed.

### Added

- **Six new rules** in both default packs:
  - `SCH-007` and `ATTR-004` grade CJA Data View settings.
  - `SCH-008` finds cycles between CJA derived fields.
  - `SCH-009` finds CJA derived fields that reference components that do
    not exist.
  - `GOV-007` and `GOV-008` flag calculated metrics and segments that are
    shared but never approved.
- **Default output filenames keyed to the report id.** When you do not
  pass `--output`, the CLI names the file `grade-<report id>.html`. The
  old default used a timestamp, so a batch run that graded several
  instances within the same second wrote them all to one file. (#2)
- **Capped component lists in the report.** A finding now shows at most
  50 affected components plus a line with the count of the hidden ones.
  The `--json` output keeps the full list. (#5)
- **Full inventory in shell-out mode.** Runs started with `--dataview` or
  `--rsid` now pass `--include-all-inventory` to the snapshot tool.

### Changed

- **`ATTR-001` and `ATTR-002` are out of the default packs.** A corpus
  audit (`docs/RUBRIC_AUDIT.md`) showed that `ATTR-001` fired on 100% of
  the metrics it watched, and that every fixture scored the same on
  `ATTR-002`, so its threshold could not separate anything. Both check
  functions stay registered for custom packs.
- **`NAME-001` and `NAME-003` grade again.** The CJA adapter now parses
  tags that arrive as JSON-encoded strings, which is what real snapshots
  contain. Before this fix the two rules matched nothing.
- **Faster rendering of large reports.** The renderer caches compiled
  templates and CSS, and the report skips layout work for findings that
  are off-screen.
- **Docs reorganized.** Reference material moved out of the README into
  `docs/`, including a customization hub, platform coverage, supplementary
  inputs, leaderboards, and the rubric audit.

### Fixed

- **HTML escaping.** The report and trend templates rendered values
  without escaping, and the comparison chart did not escape category
  labels in its SVG. Both are fixed, so snapshot content can no longer
  inject markup into a report.
- **Input handling.** Snapshot files with a UTF-8 BOM load. Timestamps
  with UTC offsets or fractional seconds parse. A snapshot whose platform
  cannot be determined raises a clear error instead of being guessed.
  Directory mode ranks all snapshots on one timestamp scale.
- **Shell-out mode.** The subprocess call has a timeout, decodes output
  as UTF-8, surfaces warnings from the snapshot tool, and reports decode
  failures as the standard invalid-snapshot error.
- **Rule engine.** Pattern and target params are validated when the
  rubric loads instead of failing mid-run. Cycle detection for `SCH-008`
  and `SEG-004` is iterative and deterministic. Expiration blocks with
  NaN or Infinity `numPeriods` no longer crash.
- **AA adapter.** It rejects exports whose dimension, metric, calculated
  metric, or segment sections are missing or not lists. It guards against
  wrongly typed tags, reference lists, and numbers. It counts nesting
  depth the same way the CJA adapter does. It renders nested formula text
  readably and skips blank classification tags.
- **CJA adapter.** Derived-field deduplication normalizes IDs before
  comparing them.
- **CLI.** `--fail-below` works in trend mode, and trend mode rejects
  flags it does not support.

### Discipline

- 402 tests pass and ruff is clean.
- Determinism holds. The same snapshot and rubric still produce
  byte-identical HTML and JSON.

## 1.0.0 — 2026-05-20

First public release. The grader covers the full surface the design SPEC
laid out, plus a Claude Code skill bundle for follow-up question support.
Default rubric thresholds are calibrated against a 108-snapshot corpus of
real CJA + AA production implementations — see
[`docs/threshold_calibration.md`](docs/threshold_calibration.md) for the
distributions and the per-rule confidence rating behind each threshold.

### Added

- **Deterministic, rule-based linter** for Adobe CJA and AA implementations.
  Reads `cja_auto_sdr` / `aa_auto_sdr` JSON snapshots; emits a single
  self-contained HTML report card and a parallel machine-readable JSON.
- **26 rules across 6 categories**: schema hygiene, naming consistency,
  segment complexity, calc metric maintainability, attribution coverage,
  governance posture. Every rule in the default packs grades against
  data the snapshot itself carries; check functions that need external
  evidence (Launch exports, cardinality, ownership, downstream usage,
  SDR docs) ship registered but unwired so operators can include them
  in a forked pack.
- **No cardinality rules.** Rules measure shape, ratio, or correctness —
  never raw counts. See SPEC §11 for the principle and rationale.
- **Two bundled rubric packs (v1.0)**: `strict` (master-cert-grade,
  calibrated p75–p90 thresholds) and `pragmatic` (sanity-check,
  calibrated p90–p95 thresholds, same rule IDs).
- **Four input modes**: file path, snapshot directory (with
  `--at TIMESTAMP` and `--trend`), shell-out via `--dataview` /
  `--rsid`, and stdin.
- **Trend reports**: `--trend` walks a snapshot directory chronologically
  and renders an HTML trajectory with sparklines, per-category deltas,
  and a findings churn summary.
- **Distribution context**: `--distribution-data PATH` (or `bundled`)
  populates the report's overall histogram and category comparison
  charts from a percentile data file.
- **Project-level suppression**: `.sdr-grader.yaml` lets operators
  suppress rules, override severities, and rebalance category weights.
  Skipped rules surface in the rendered methodology section.
- **Supplementary inputs**: `--extra-input KEY=PATH` attaches arbitrary
  JSON files under `Implementation.supplementary_data[KEY]`. The shape
  and key are entirely the rule's contract; the default packs don't
  consume them. Operators who want to grade external evidence write a
  custom rubric pack that targets the registered check functions.
- **JSON output**: `--json PATH` writes the full Report data structure
  for CI dashboards and downstream tooling. Datetimes normalize to UTC
  ISO-8601 with `Z` suffix.
- **CI integration**: `--fail-below GRADE` exits 2 when the grade drops
  below the threshold letter, suitable for PR gates.
- **Claude Code skill bundle** at `skills/sdr-grader/`: SKILL.md plus a
  bundled `query_grade.py` helper for filtering findings, looking up
  remediations, and comparing two grade JSONs from inside Claude Code.
- **Documentation set**: `docs/RUBRIC_FORMAT.md`, `docs/CHECK_FUNCTION_GUIDE.md`,
  `docs/ADAPTER_GUIDE.md`, `docs/CI_INTEGRATION.md`, plus README quickstart.
- **Examples**: clean and messy grade cards per platform
  (`examples/grade-cja-clean.html` A 100%, `examples/grade-cja-messy.html`
  F 44%, `examples/grade-aa-clean.html` A 100%, `examples/grade-aa-messy.html`
  F 39%), a multi-snapshot `examples/trend-example.html`, and the
  renderer-output golden `examples/templated-report.html`.

### Discipline

- **Determinism is testable.** The same snapshot + rubric produces
  byte-identical HTML and JSON; tests assert this across two runs.
- **261 tests** cover adapters, rules, engine, grader, CLI, trend
  pipeline, distribution context, supplementary inputs, and the skill
  helper. All pass; ruff clean.
- **Phase discipline preserved**: each commit produced a working,
  reviewable artifact. The full commit graph from scaffold to 1.0.0 is
  visible in the git history.

### Calibration-driven design decisions

Calibration against a 108-snapshot corpus of real CJA + AA production
implementations exposed three rule design problems that this release
addresses:

- **Adobe APIs don't expose `owner` on inline dimensions / metrics.**
  Every tenant in the corpus measured 100% missing owners even after
  normalizing the `"Unknown User"` sentinel. `GOV-004 missing_owners`
  has been moved out of the default packs (still registered for
  operators with their own ownership data).
- **SDR snapshots don't carry downstream usage.** "Orphan" detection
  for segments and calculated metrics in the corpus showed every
  tenant at 100% — segments and calc metrics in production are
  referenced by Workspace projects, dashboards, and alerts, none of
  which the SDR captures. `SEG-003 orphan_segments` and
  `CALC-005 orphan_calc_metrics` have been moved out of the default
  packs.
- **Description discipline is universally poor.** ≥90% of real
  segment-bearing tenants and ≈100% of calc-metric-bearing tenants
  have 100% of those components missing descriptions.
  `SEG-005 segments_missing_descriptions` and
  `CALC-001 calc_metrics_missing_descriptions` are kept in the default
  packs at low severity with near-saturation thresholds (0.95 strict,
  1.0 pragmatic) — they flag the most egregious tenants without
  swamping the grade.

### Registered but not in the default packs

These check functions are registered and tested, but the default
`strict` / `pragmatic` packs don't reference them — they require
evidence the snapshot itself doesn't carry. Operators with that
evidence can include them in a custom rubric pack:

- `orphan_segments` (slot `SEG-003`) and `orphan_calc_metrics` (slot
  `CALC-005`) — require downstream Workspace / dashboard usage data.
- `missing_owners` (slot `GOV-004`) — requires owner attribution data
  that Adobe's APIs don't expose on dims/metrics.
- `doc_drift` (slot `GOV-006`) — reads `last_sdr_update_at` (param),
  `supplementary_data['sdr']['last_updated_at']`, or
  `metadata['SDR Last Updated']`.
- `cardinality_concerns` (slot `SCH-006`) — reads
  `supplementary_data['cardinality']` (a `component_id -> int` map).
- `launch_required_data_elements` (slot `LAUNCH-001`) — reads
  `supplementary_data['launch']`; the canonical worked example for the
  `--extra-input` extension pattern.
- `calc_deprecated_allocations` (slot `CALC-022`) — needs a concrete
  `deprecated_allocations` set via params; default ships placeholder
  values.

### Known limitations

- `cja_auto_sdr` / `aa_auto_sdr` are required to produce the JSON
  snapshots the grader consumes; they are separate projects.
- The bundled `data/distribution.json` ships seed percentile data.
  `scripts/aggregate_distributions.py` lets teams build their own
  internal leaderboards from a directory of grade JSONs;
  `--distribution-data PATH` plugs the result into the report. A
  centralized opt-in submission service is out of scope for this repo.
- README screenshots require manual capture (open
  `examples/grade-cja-messy.html` in a browser and screenshot the page).
  Embedded SVG sparklines + the inlined CSS make the report itself a
  high-fidelity preview when rendered.
