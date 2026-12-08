# Ossie portability evidence

`ossie-portability@1.0` is a standalone pack that grades how much of an Adobe
Analytics (AA) or Customer Journey Analytics (CJA) implementation survives
conversion to an [Apache Ossie](https://github.com/apache/ossie) semantic
model. The grader does not convert anything and imports no converter. It reads
a file in which a converter reports one outcome for each component of the
snapshot.

```bash
sdr-grader snapshot.json --pack ossie-portability \
  --extra-input ossie_portability=portability.json \
  --output grade.html --json grade.json
```

| Rule | Severity | Fires when |
| --- | --- | --- |
| PORT-001 | low | The share of calculated metrics that are `PORTABLE` or `REWRITTEN` is below `min_share` (0.50) |
| PORT-002 | low | The share of components that are `SURVIVED_VENDOR_ONLY` or `PLACEHOLDER` is above `threshold` (0.50) |
| PORT-003 | high | The share of components that are `DROPPED_SILENT` is above `threshold` (0, so any silent drop fires) |
| PORT-004 | medium | The share of components that are `DROPPED_DIAGNOSED` or `REJECTED` is above `threshold` (0.10) |

The pack is not part of `strict` or `pragmatic`. Its score measures a
converter's output for one snapshot, so do not compare it with a default pack
score.

## What a first converter reports

`aa_auto_sdr` and `cja_auto_sdr` each have a converter, `--format ossie`. It
is in `aa_auto_sdr` since 1.27.0 and in `cja_auto_sdr` since 3.15.0. Both carry names and descriptions
into the Ossie model without binding components to data feeds. Such a
converter reports almost every component as `SURVIVED_VENDOR_ONLY` or
`PLACEHOLDER`, and no calculated metric as `PORTABLE` or `REWRITTEN`.

With that evidence PORT-001 and PORT-002 fire by design. **This is the expected
result before feed binding exists. It is not a defect in the implementation**,
and changing the implementation will not clear it. Read those two findings as
a statement of how far the converter reaches today. PORT-003 is different: a
silent drop is a converter fault at any stage, because a converter must report
what it drops.

With a description-only report that drops nothing, the grade depends on one
thing, whether the snapshot has any calculated metric:

| Snapshot | Rules that fire | Score |
| --- | --- | --- |
| No calculated metrics | PORT-002 | B (86%) |
| One or more calculated metrics | PORT-001, PORT-002 | C− (71%) |

So today the score separates converters, not implementations.

## Version 1 protocol

The extra-input key is `ossie_portability`. The root object requires exactly
these fields:

| Field | Value |
| --- | --- |
| `protocol_version` | The integer `1` |
| `converter_name` | Text naming the converter |
| `converter_version` | Text |
| `ossie_spec_version` | Text naming the Ossie specification version the converter targets |
| `platform` | `aa` or `cja` |
| `instance_id` | The report suite ID (AA) or data view ID (CJA) the evidence applies to |
| `components` | Array of component records |

`converter_name`, `converter_version` and `ossie_spec_version` appear in the
report. Each must be nonempty and at most 200 characters. Letters, digits,
punctuation, spaces and joining characters of any script are accepted. Control
characters (including tab), line and paragraph breaks, unassigned and
private-use code points, and marks that change text direction are not.

Each component record has:

| Field | Required | Value |
| --- | --- | --- |
| `component_id` | yes | The component's ID exactly as the snapshot holds it |
| `kind` | yes | `dimension`, `metric`, `calculated_metric`, `segment` or `derived_field` |
| `outcome` | yes | One outcome name from the list below |
| `rung` | no | `M0` to `M8`, the rung of the Ossie portability ladder the component exercises |
| `reason` | no | Text explaining the outcome |

A record is identified by its `kind` and `component_id` together, so a
dimension and a metric may share an ID. AA eVars and props are `dimension`,
and AA events are `metric`, matching the grader's normalized model. IDs are
compared as text, with no trimming and no change of case.

Report a CJA derived field once, with the kind `derived_field`. A
cja_auto_sdr export can repeat a derived field under `dimensions` or
`metrics`. The grader keeps it once, as a derived field, so a record that
reports the repeated entry as a `dimension` or `metric` names a component the
snapshot does not hold, and the rules are excluded.

### Outcomes

The outcome names are those of the Apache Ossie portability manifest,
[`compliance/portability/manifest.yaml`](https://github.com/apache/ossie/blob/32508d1dadb2cf037d45d1bdb65a7d035332a502/compliance/portability/manifest.yaml)
in `apache/ossie`, read at commit `32508d1`. This protocol does not rename
them. The meanings below paraphrase the manifest; the manifest is the
authority.

| Outcome | Meaning |
| --- | --- |
| `PORTABLE` | Returned in a portable dialect with the expression unchanged |
| `REWRITTEN` | Same portable dialect, expression text changed |
| `SURVIVED_VENDOR_ONLY` | Returned in a vendor dialect only |
| `PLACEHOLDER` | Replaced by a valid stand-in that is not the authored content, with a diagnostic |
| `ADDED` | An element appears that was not in the input |
| `RELABELED` | Same text, different dialect tag than authored |
| `DROPPED_DIAGNOSED` | Removed with a warning or notice |
| `DROPPED_SILENT` | Removed with no diagnostic |
| `REJECTED` | The converter refuses the document |

The manifest also lists `TAG_PRESERVED`, a sub-flag under `PORTABLE`. Version 1
does not carry it, and it is not an accepted `outcome` value. The manifest
describes `REJECTED` as a refusal of the whole document; version 1 records it
on each affected component.

The manifest describes itself as a strawman, so its vocabulary can change. A
change to the accepted outcomes will come with a new `protocol_version`.

`rung` and `reason` are validated and otherwise unused by version 1 rules. They
are for the person reading the evidence.

## Complete example

This file covers an AA snapshot of report suite `suite` that holds two
dimensions, one metric, one calculated metric and one segment.

```json
{
  "protocol_version": 1,
  "converter_name": "example-converter",
  "converter_version": "0.1.0",
  "ossie_spec_version": "0.1",
  "platform": "aa",
  "instance_id": "suite",
  "components": [
    {"component_id": "variables/evar1", "kind": "dimension", "outcome": "SURVIVED_VENDOR_ONLY"},
    {"component_id": "variables/prop1", "kind": "dimension", "outcome": "SURVIVED_VENDOR_ONLY"},
    {"component_id": "metrics/event1", "kind": "metric", "outcome": "PORTABLE", "rung": "M0"},
    {"component_id": "calculatedMetrics/cm1", "kind": "calculated_metric",
     "outcome": "PLACEHOLDER", "rung": "M5",
     "reason": "Metric composition is not converted yet."},
    {"component_id": "segments/s1", "kind": "segment", "outcome": "DROPPED_DIAGNOSED",
     "reason": "Segments have no Ossie counterpart yet."},
    {"component_id": "ossie/time", "kind": "dimension", "outcome": "ADDED",
     "reason": "The converter adds a standard time dimension."}
  ]
}
```

## When the rules are not assessed

The evidence is checked once per run, and all four rules are assessed or
excluded together. In each case below every rule is excluded from execution
and from the scoring denominator, and the report says why under methodology
skipped rules, in HTML and in JSON (`methodology.skipped`). An excluded rule is
not a pass.

| Condition | Skipped-rule reason |
| --- | --- |
| No `ossie_portability` input was given | `Not assessed: ossie_portability input absent; portability remains unmeasured.` |
| The root is not an object, or `protocol_version` is not the integer `1` | `Not assessed: ossie_portability protocol version is unsupported; this grader reads version 1.` |
| `platform` or `instance_id` differs from the snapshot's | `Not assessed: ossie_portability evidence is for another platform, report suite or data view.` |
| A record other than an `ADDED` one names a `kind` and `component_id` the snapshot does not hold | `Not assessed: ossie_portability evidence names components this snapshot does not hold.` |
| The snapshot holds no component of the five kinds | `Not assessed: ossie_portability evidence has nothing to measure; this snapshot holds no components.` |
| A snapshot component of one of the five kinds has no record | `Not assessed: ossie_portability evidence does not cover every component in this snapshot.` |

The version is checked first, so a file written for a later protocol is
excluded and is never called malformed by a grader that cannot read it. The
coverage condition exists because a partial report could otherwise earn a pass
by leaving out the components that convert badly.

With no assessed rule the category's arithmetic score is 100, and the report
states that no scoring rules were assessed and that the score does not
establish verification.

### Malformed evidence is an input error

A file that declares version 1 and breaks its shape is a controlled input
error, not an exclusion: the run stops with
`ossie_portability: malformed or duplicate evidence` and writes no report.
This covers unknown or missing keys, a wrong value type, empty required text,
converter text that is too long or not printable, an unknown `platform`,
`kind`, `outcome` or `rung`, two records with the same `kind` and
`component_id`, and an `ADDED` record that names a component the snapshot
holds. The message does not echo input values. This
validation runs only when the selected pack has a portability rule that
applies to the snapshot's platform and is not suppressed, so the default packs
ignore the `ossie_portability` key entirely.

## Assessment and scoring

- `ADDED` records name elements that are not in the snapshot. They are exempt
  from the component check and are left out of every share.
- PORT-001 divides by the snapshot's calculated metrics. With none, it reports
  no finding.
- PORT-002, PORT-003 and PORT-004 divide by all snapshot components of the
  five kinds.
- A component is counted by its kind and ID. A snapshot that repeats an ID
  within one kind counts it once, and one record covers it.
- `RELABELED` components count in the denominators and fire no rule.
- Each rule compares a share with a parameter. No rule compares a count with a
  fixed number.
- When the rules are assessed, methodology names the converter, its version
  and the Ossie specification version, and states that the rules measure the
  converter's output, not the quality of the implementation.

The same snapshot, evidence and pack version give the same report, byte for
byte.

## Provisional values

Every severity and threshold in this pack is provisional. The pack was run on
reports from the `aa_auto_sdr` converter, before its first release with the
format and again with the released 1.27.0. Every component in every report had the outcome
`SURVIVED_VENDOR_ONLY`, so the reports could not calibrate a threshold. They
led to one change: PORT-001 is low, not medium. A description-only converter
trips PORT-001 and PORT-002 for the same reason, and at medium one calculated
metric among a hundred components cost 25 points. The values are marked
`PROVISIONAL` in the pack's YAML and will be revisited when a converter binds
feeds. To change one, fork the pack as described in
[Customizing the grader](CUSTOMIZATION.md#forking-a-rubric-pack).

## Verification boundary

`tests/fixtures/ossie_portability/` and `tests/test_ossie_portability.py`
cover the protocol, each exclusion reason, each rule, scoring, determinism and
CLI HTML and JSON output on synthetic AA and CJA snapshots. The empty-snapshot
reason is tested by emptying a snapshot in the test and has no fixture file. The evidence
files under `aa/` and `cja/` are synthetic and hand-written. The two files
under `aa_auto_sdr/` are real reports. The released `aa_auto_sdr` 1.27.0
wrote them with `--render-from` and `--format ossie`, offline, from the public
AA fixtures `aa_snapshot_clean.json` and `aa_snapshot_messy.json`. The report
under `cja_auto_sdr/` is real converter output too. The Ossie builder and
serializer of the released `cja_auto_sdr` 3.15.0 wrote it from the synthetic
snapshot beside it. The output of both releases is the same as the output of
the unreleased code that was tested before, except for `converter_version`. That snapshot has the shape of a real
export, where each derived field is listed as a dimension or metric row and
again in the derived field inventory. The older synthetic CJA fixtures list a
derived field only in the inventory, and the converter reports such a field
as `DROPPED_DIAGNOSED`, so they are not used for this test. The pack was also
run on live data views with both files written by `cja_auto_sdr`, and the
results matched. No real implementation's snapshot or report is in the
repository.
