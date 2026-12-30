# Rubric audit — bundled pack 3.1

This premise audit is synchronized to the YAML shipped in both bundled `3.1`
packs. `strict` and `pragmatic` contain the same 30 rule IDs in the same six
categories; their parameters and severities may differ. The YAML and registered
check functions are the runtime authorities when this narrative drifts.

Package v1.3.0 corrects how evidence reaches these unchanged checks: semantic
booleans, complete filename instants, explicit time-decay descriptions,
consistent segment identities, and shared custom governance date parsing.
These are implementation corrections, not rubric recalibration. See
[the current correctness disposition](CORRECTNESS_AUDIT_1.3.0.md); historical
audits remain evidence of their recorded package versions.

The May 2026 private-cohort work cited below was compatibility evidence, not an
admitted grading-calibration cohort. The 108 snapshots (100 CJA, 8 AA) helped
exercise adapters and premises, but zero entries met the later calibration
admission contract. Thresholds therefore remain maintainer judgment. Any future
accuracy or validation claim must satisfy the independent, held-out outcome
study and HOLD gate in
[`CALIBRATION_VALIDATION.md`](CALIBRATION_VALIDATION.md); descriptive
distribution confidence is not outcome validation.

Dispositions mean:

- **Solid** — the normalized model carries the signal and the check tests a
  defensible structural or ratio-based premise.
- **Limited** — the signal is useful but extrinsic, rare, or dependent on
  evidence that a snapshot may not carry.
- **Opt-in** — the registered check exists but is intentionally absent from
  both bundled packs. Opt-in checks are discussed separately and never counted
  as bundled rules.

## Schema hygiene (10 bundled rules)

| Rule | Disposition | Runtime-aligned note |
|---|---|---|
| SCH-001 | Solid | Detects duplicate names among the metrics and among the dimensions. A derived field counts with the kind that it is (`Component.derived_kind`). On AA it does not report a name shared only by Adobe built-in components, which a customer cannot rename. |
| SCH-002 | Solid | Compares canonical references against inventory; policy 2.1 excludes typed unresolved calculated-metric segment references, retaining unverified diagnostics and other penalties. A name that the CJA exporter shortened is no ID, so it is not reported as unresolved. |
| SCH-003 | Solid | Measures the maximum missing-description ratio across normalized metrics and dimensions; pack parameters set the threshold. |
| SCH-004 | Solid | Detects rate/percent-shaped names paired with integer-shaped normalized data types. Adobe's AA 2.0 API collapses counter/numeric detail, so this is a shape check, not an admin-event-type audit. |
| SCH-005 | Solid | Uses tags and bounded name markers to find deprecated normalized components that still have consumers. |
| SCH-007 | Solid, CJA-only | Reads the documented `persistenceSetting` extension in `Component.platform_specific` and enforces the 90-day CJA lookback cap for dimensions and derived fields. Persistence is graded; it is not a missing pack-2.0 capability. |
| SCH-008 | Solid, CJA-only | Detects cycles among normalized derived-field component references. |
| SCH-009 | Solid, CJA-only | Resolves derived-field component references after CJA namespace normalization and built-in filtering. |
| AA-002 | Limited, AA-only evidence | Compares observed success-event counter/numeric/currency configuration with declared expectations; the reporting metric type is not evidence. |
| AA-003 | Limited, AA-only evidence | Compares serialization settings with declared expectations; does not verify runtime event-ID delivery or deduplication. |

## Naming consistency (4 bundled rules)

| Rule | Disposition | Runtime-aligned note |
|---|---|---|
| NAME-001 | Solid | Measures the dominant prefix ratio across normalized dimensions; bundled packs do not restrict it to a `custom` tag. It leaves out the CJA components that Adobe supplies, e.g., `variables/adobe_event_depth`, because their IDs show no convention of the customer. |
| NAME-002 | Solid | Validates IDs across metrics, dimensions, derived fields, calculated metrics, and segments using the pack regex. It accepts `@AdobeOrg`, which Adobe writes into the IDs of CJA segments and calculated metrics and which nobody can rename. |
| NAME-003 | Solid | Measures dominant casing across normalized dimension names; bundled packs do not restrict it to a `custom` tag. A name of one word counts for every style that it fits, e.g., "Page" for "Page Name" and "PageName". It leaves out the dimensions that Adobe supplies, on AA and on CJA, because the customer did not choose their names. It judges a data view or a report suite only when at least five other dimensions remain. |
| NAME-004 | Solid | Detects mixed synonym vocabularies in component names, including the shipped Adobe-domain groups for revenue/sales, cart/basket, order/transaction, and purchase/checkout. It does not read component IDs. It leaves out the names of the components that Adobe supplies, on AA and on CJA (e.g., "Sessions" for `metrics/visits`), because the customer did not choose them. |

## Segment complexity (5 bundled rules)

| Rule | Disposition | Runtime-aligned note |
|---|---|---|
| SEG-002 | Solid | Uses normalized `Segment.container_types` to detect mixed CJA or AA container scopes. |
| SEG-004 | Solid | Detects cycles in normalized `Segment.references`. |
| SEG-005 | Solid | Measures the missing-description ratio across normalized segments. Never fires in `pragmatic`; see [Missing descriptions in `pragmatic`](#missing-descriptions-in-pragmatic). |
| SEG-006 | Solid | Canonicalizes normalized `Segment.definition` values to detect duplicate definitions. |
| SEG-007 | Solid | Enforces the pack's maximum normalized `Segment.nesting_depth`. |

## Calculated metrics (5 bundled rules)

| Rule | Disposition | Runtime-aligned note |
|---|---|---|
| CALC-001 | Solid | Measures the missing-description ratio across normalized `CalculatedMetric` records. Never fires in `pragmatic`; see [Missing descriptions in `pragmatic`](#missing-descriptions-in-pragmatic). |
| CALC-002 | Solid | Applies the same policy partition as SCH-002 to calculated-metric references; excluded-only cases are not assessed. |
| CALC-003 | Solid | Enforces the pack threshold against normalized `CalculatedMetric.complexity_score`. Not assessed when no calculated metric of the export has a score. `aa_auto_sdr` writes none. |
| CALC-014 | Solid | Uses Jaccard similarity over normalized `CalculatedMetric.references` to find near-duplicates. Similar metrics form one group, and each metric is listed once. Each metric is similar to at least one other metric in its group, but not always to all of them. |
| CALC-015 | Solid | Finds distinct calculated metrics with identical normalized `formula_text`. |

## Attribution (4 bundled rules)

| Rule | Disposition | Runtime-aligned note |
|---|---|---|
| ATTR-003 | Solid but rare | Flags inconsistent non-empty `CalculatedMetric.attribution_model` values among metrics with the same normalized references. The premise is structural even when explicit models are uncommon. Both adapters read the model from `allocation-model` in the formula. |
| ATTR-004 | Solid, CJA-only | Reads the documented `attributionSetting` extension in metric `Component.platform_specific` and requires a description to explain a non-default Data View override. Derived fields are not assessed yet. Data View attribution is graded; it is not a missing pack-2.0 capability. |
| AA-001 | Limited, AA-only evidence | Compares normalized eVar allocation and expiration against declared expectations, including days when required. |
| AA-004 | Limited, AA-only evidence | Compares merchandising syntax, allocation, and applicable binding IDs; does not verify runtime product binding. |

`ATTR-001` (silent last-touch default) and `ATTR-002` (ratio lacking explicit
attribution) remain registered for custom packs but are not bundled. Historical
compatibility observations were degenerate: the former fired on every
revenue-named calculated metric in its small eligible subset, and the latter
sat at 1.00 across its measured percentiles. Keeping them opt-in avoids counting
the common baseline as a default quality defect.

Those observations predate a fix to the CJA adapter, which did not read the
attribution model of a real export and so gave every calculated metric an empty
one. The two rules need a new measurement before a decision to bundle them.

## Missing descriptions in `pragmatic`

CALC-001 and SEG-005 never fire in `pragmatic`. Their threshold is 1.00, the
share of items with no description must be above it, and a share cannot exceed
1.00. The report counts both rules as passed. `strict` reports missing
descriptions with a threshold of 0.95.

The threshold stays, because in the private snapshots the gap is the common
case. No calculated metric has a description in 27 of the 31 implementations
that have calculated metrics, and no segment has one in 30 of the 41 that have
segments. A threshold that can fire would report the same implementations as
`strict`. These are counts, not calibration evidence. A change needs the
calibration process and a full tier release.

## Governance (2 bundled rules)

| Rule | Disposition | Runtime-aligned note |
|---|---|---|
| GOV-001 | Limited, explicit evidence | Uses normalized `Implementation.history_present`; directory/trend input can establish history while a lone snapshot often cannot. |
| GOV-003 | Limited, explicit evidence | Uses documented SDR metadata or documented supplementary input to decide whether implementation documentation exists. |

`GOV-005` (missing tags) left the bundled packs in 3.1. It fired on almost every
implementation, because few teams tag the metrics and dimensions of a data view or
report suite, and Adobe tags some of its own. A rule that fires everywhere does not
tell implementations apart; `ATTR-001` and `ATTR-002` left for the same reason. The
`missing_tags` check stays registered for custom packs.

`GOV-002` (snapshot age), `GOV-004` (missing owners), and the pack-1.0 absolute
sharing-count rules are not bundled. The model still has real owner, approval,
and sharing vocabulary: `Component.owner`, plus `Segment` and
`CalculatedMetric` fields `owner`, `approved`, and `shared_to_count`. Their
absence from pack 2.0 is deliberate: no current default rule turns raw tenant
size or sharing volume into a quality penalty.

## Remaining coverage gaps

The default packs now include four AA administration checks using documented
API expansions and the versioned `aa_admin` supplementary evidence contract.
They compare supplied settings with declared business expectations and are
excluded with a visible explanation if any declared target lacks required
evidence. See [AA administration evidence](AA_ADMIN_INPUT.md).

The remaining gaps are live exporter/tenant verification, runtime event-ID
delivery and deduplication, runtime merchandising product binding, and independent
validation of the business expectations themselves. Synthetic tests and settings
agreement do not establish those outcomes. AA and CJA each have 26 applicable
checks in the 30-ID catalog; effective counts depend on available evidence.
Default pack 3.1 retains prior reference-policy exemptions and category weights,
but changes scoring when AA administration evidence is assessed.

## Sources

- [Conversion Variables (eVar)](https://experienceleague.adobe.com/en/docs/analytics/admin/admin-tools/manage-report-suites/edit-report-suite/conversion-variables/conversion-var-admin)
- [Success events overview](https://experienceleague.adobe.com/en/docs/analytics/admin/admin-tools/manage-report-suites/edit-report-suite/conversion-variables/success-event)
- [Change the event type](https://experienceleague.adobe.com/en/docs/analytics/admin/admin-tools/manage-report-suites/edit-report-suite/conversion-variables/success-events/event-type)
- [Event ID serialization](https://experienceleague.adobe.com/en/docs/analytics/implementation/vars/page-vars/events/event-serialization)
- [Persistence Component Settings (CJA)](https://experienceleague.adobe.com/en/docs/analytics-platform/using/cja-dataviews/component-settings/persistence)
- [Attribution component settings (CJA)](https://experienceleague.adobe.com/en/docs/analytics-platform/using/cja-dataviews/component-settings/attribution)
- [Metric type and Attribution (calculated metrics)](https://experienceleague.adobe.com/en/docs/analytics/components/calculated-metrics/calcmetric-workflow/m-metric-type-alloc)
- [Manage calculated metrics](https://experienceleague.adobe.com/en/docs/analytics/components/calculated-metrics/calcmetric-workflow/cm-manager)
- [Manage segments (CJA)](https://experienceleague.adobe.com/en/docs/analytics-platform/using/cja-components/segments/seg-manage)
- [Derived fields](https://experienceleague.adobe.com/en/docs/analytics-platform/using/cja-dataviews/derived-fields)

See [Reference grading policy](REFERENCE_GRADING_POLICY.md) for the deliberate coverage loss, denominator behavior, and historical comparison boundary.
