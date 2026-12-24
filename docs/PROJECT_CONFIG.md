# Project config (`.sdr-grader.yaml`)

A `.sdr-grader.yaml` file in your working directory tunes the grader to
your project's context — silencing rules that don't apply, reweighting
categories that matter more to you, or downgrading the severity of a
rule you accept but want recorded. The file is opt-in. Without one, the
selected rubric pack runs unmodified.

Configuration YAML must use UTF-8 encoding. Malformed YAML, YAML aliases (`*name` references to an anchor; a plain anchor with no alias still loads),
nesting deeper than 64 levels, invalid scalar values, numeric `_meta.yaml` fields
outside their ranges, invalid or undeclared rule params (see
[Rule params](RUBRIC_FORMAT.md#rule-params)), and unknown keys (see
[Unknown keys](RUBRIC_FORMAT.md#unknown-keys-and-x_-extensions)) raise
`RubricValidationError` through the loader API. The CLI reports a configuration
error with exit code 3 before publishing HTML or JSON reports.

## Discovery

By default the grader looks for `./.sdr-grader.yaml` in the working
directory at startup. Pass `--suppress-config PATH` to point at a
different file (the flag errors if `PATH` doesn't exist; the default
filename is silently absent).

## Schema

```yaml
suppress:
  - rule: NAME-002
    reason: "We use legacy IDs with hyphens; agreed by team."
  - rule: SCH-004
    reason: "Tracked in JIRA SDR-142; ignoring until cleanup ships."

severity_overrides:
  CALC-014: medium      # demoted from high
  GOV-001: low          # we treat this as an FYI

category_weights:
  governance_posture: 0.30
  schema_hygiene:     0.20
```

All three top-level keys are optional; omit any you don't need.

The top level accepts only `suppress`, `severity_overrides` and
`category_weights`; each `suppress` entry accepts only `rule`, `reason` and
`components`. Any other key, such as a misspelled `supress:`, exits with
code 3 before any report is written. Keys starting with `x_` (for example
`x_owner:`) are ignored, so you can keep notes in the file. Inside
`severity_overrides` and `category_weights` an `x_` key is not skipped: it
is read as a rule ID or category name, so an unknown one is rejected.

### `suppress`

A list of suppression entries. Each entry must have:

- `rule` *(required, string)* — the rule ID to suppress, e.g. `NAME-002`. It must be
  printable text of at most 64 characters.
- `reason` *(optional, string)* — free-text explanation. Surfaces in the
  rendered report's methodology section under the rule ID, so reviewers
  can see *why* a rule was silenced rather than wondering whether it
  was missed.
- `components` *(optional, list of strings)* — currently declared but
  not actively applied: the current finding shape doesn't carry
  per-component identity, so component-level suppressions are passed
  through without suppressing findings or changing scores. They are unapplied
  requests, not skipped rules. Present values must be lists
  of strings: null, booleans, numbers, mappings, and non-string entries are
  rejected rather than converted to whole-rule suppressions. Whole-rule suppression
  is the only enforcement today. Tracked for a future release.

An entry for a rule that left the bundled packs, e.g., `GOV-005`, has no effect.
The grader prints `warning [retired-rule]` and goes on. An entry for a rule that never
existed is an error, because it is probably a typing error.

Suppression must leave at least one applicable rule in a category with a
positive weight. If every applicable rule in the weighted categories is
suppressed, nothing would be scored, so this is a configuration error and
exits with code 3.

### `severity_overrides`

A mapping of rule ID → new severity. Each key must be printable text of at
most 64 characters. The value must be one of
`critical`, `high`, `medium`, `low`. Overrides affect the scoring math
(severity weights come from the pack's `_meta.yaml`) and the rendered
report's severity badge, but don't change whether the rule fires.

### `category_weights`

A mapping of category slug → numeric weight. Overrides are merged into
the pack's `category_weights` map, then the full set is re-normalized to
sum to 1.0. You can rebalance one or two categories without restating
all six — unspecified categories keep their original ratios.

Categories with weight 0 are excluded from the overall score entirely,
which is useful when a whole category doesn't apply to your project.
Override values must be finite YAML numbers from 0 through 1. Booleans,
quoted numeric strings, negative values, NaN, and infinity are rejected.
Overriding weights so that no category keeps a positive weight is a
configuration error and exits with code 3.

## Validation

Any structural problem in the file (invalid YAML, non-mapping at the
root, malformed suppress entry, invalid severity value, or invalid
weight) raises
`RubricValidationError` and exits with code 3. Failures are loud by
design: a typo'd suppression should never silently let a rule keep firing
when you thought you'd silenced it.

References are validated against the selected rubric before grading:

- every `suppress[].rule` must name a rule in that pack;
- every `severity_overrides` key must name a rule in that pack; and
- every `category_weights` key must exactly match a pack category slug; and
- the resulting weights must leave at least one category with a positive weight; and
- suppression must leave at least one applicable rule in a positive-weight category.

An unknown reference exits with code 3 before HTML or JSON output is
published. When moving to bundled pack `2.0`, remove suppressions or
severity overrides for `GOV-002`, `GOV-007`, and `GOV-008`.

## How suppressions show up in the report

The rendered HTML's methodology section lists suppressed rule IDs
grouped by reason, so anyone reviewing the report can see at a glance
which rules were silenced and why. Severity overrides apply transparently
— a `CALC-014` finding rendered after a `medium` override looks like
any other medium-severity finding.
