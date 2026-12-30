# Writing a platform adapter

Adapters know vocabularies; rules don't. Adding a new platform is a
matter of producing the normalized `Implementation` model from whatever
JSON shape the platform's snapshot tool emits.

This is a **source-checkout contributor workflow**. Run referenced tests and
helper scripts from the repository root. The installed wheel supports the
platforms already registered in the release; it does not install `tests/`,
fixture builders, or a platform-scaffolding command.

## Where to start

The two reference adapters live at:

- `src/sdr_grader/adapters/cja.py` — reads `cja_auto_sdr` JSON output.
- `src/sdr_grader/adapters/aa.py` — reads `aa_auto_sdr` JSON output.

Read both. They are small (~300 LoC each) and demonstrate the pattern.

## The contract

```python
def adapt(snapshot: dict[str, Any], *, source: str = "<unknown>") -> Implementation:
    """Convert a parsed JSON snapshot into a normalized Implementation."""
```

The function takes a parsed dict (the loader handles file IO and JSON
parsing) and returns an `Implementation` (see `src/sdr_grader/core/models.py`). No async, no
I/O, no globals.

## Normalized `Component` vocabulary

Rules and adapters must use the field names the model actually exposes. The
`metrics`, `dimensions`, and `derived_fields` collections all contain this
same `Component` type.

| Field | Meaning |
|---|---|
| `id` | Stable platform component identifier |
| `name` | Display name |
| `description` | Normalized description or `None` |
| `component_type` | `metric`, `dimension`, or `derived_field` |
| `data_type` | Normalized data type or `None` |
| `polarity` | `positive`, `negative`, `neutral`, or `None` |
| `created_at` | Source timestamp string or `None` |
| `modified_at` | Source timestamp string or `None` |
| `owner` | Normalized owner string or `None` |
| `tags` | Normalized tag strings |
| `platform_specific` | Explicit, adapter-owned extensions needed by registered rules |
| `derived_kind` | `metric` or `dimension` for a derived field, else `None` |

## Responsibilities

The adapter must:

1. **Validate the input shape.** Raise `InvalidSnapshotError` with an
   explicit message when required fields are missing or malformed. The
   grader exits 1 on these, so "shape doesn't match this platform" is a
   useful signal — operators can re-run with `--platform` overridden.
2. **Map platform vocabulary** to the normalized model:
   - eVars + props (AA) -> `dimensions`
   - events (AA) / metrics (CJA) -> `metrics`
   - segments -> `segments`
   - calculated metrics -> `calculated_metrics`
   - derived fields (CJA-only) -> `derived_fields`. The CJA export also lists
     each one under metrics or dimensions. That row is dropped, but its tags,
     owner, dates, `persistenceSetting` and `attributionSetting` are kept when
     the derived-field record has none. `Component.derived_kind` says if the field
     is a metric or a dimension.
3. **Compute derived fields.** Segment nesting depth, distinct
   container contexts, calc metric reference lists, complexity scores.
   Some of these come from the upstream snapshot directly; others
   require parsing JSON-encoded `definition_json` strings.
   `Segment.nesting_depth` counts nested `func: container` levels that
   declare a `context`, on both platforms. A single container is depth 1.
   The CJA adapter computes it from the definition. It does not copy
   cja_auto_sdr's `nesting_depth`, which also counts predicate and sequence
   step levels, except when a segment has no definition.
4. **Preserve raw JSON for provenance and compatibility.** Set
   `Implementation.raw = snapshot`, but do not make arbitrary snapshot paths a
   new rule contract. Promote a stable signal into an explicit normalized
   field (including a documented `platform_specific` key when the signal is
   component-local), or define a supplementary-input contract.
5. **Normalize sentinels.** cja_auto_sdr writes `"-"` for missing
   descriptions; AA may use `null`. The adapter must coerce both to
   `None` so rules don't have to learn each platform's convention.
6. **Self-report version.** Read the upstream tool's version from the
   snapshot metadata and put it in `Implementation.adapter_version`.
   This goes into the rendered report's "Adapter" field. The normal CLI
   path emits one warning when a parseable generator version is newer
   than the release's tested-through version; current, older, and
   unparseable versions remain quiet.

## Rule input boundary

Reference resolution also uses two adapter-owned `Implementation` fields:
`available_reference_ids` lists established built-ins and aliases that resolve
without inventory rows; `reference_aliases` maps an established alias to its
exported canonical ID for graph traversal. Neither adds components to counts.
AA maps the other spelling of each calculated metric, with or without `metrics/`,
because a formula can use both. CJA maps only the `dimensions/` and `variables/` namespace equivalence; exact
exported IDs take precedence. Matching bare suffixes across metric and dimension
namespaces are not evidence of identity.

`missing_families` maps each kind of component that the export does not hold to
`"failed"` or `"left_out"`. `adapters/coverage.py` reads it from the `coverage` and
`collected_components` sections of both exporters. The CJA adapter also reads `{}`,
which `cja_auto_sdr` writes for an inventory that was not requested, and the status
row that it writes for a failed one. An adapter must not guess a gap from an empty
list or a missing key: a kind can be exported and have no components, and only a
file made by hand lacks the key.

`missing_calc_fields` names the fields that no calculated metric of the export has,
although it has some. `rules/needs.py` says which rules need them.

No export lists the CJA components that every data view has. References to IDs
that start with `metrics/adobe_`, or with `adobe_`, `daterange` or `timepart`
under `dimensions/` or `variables/`, resolve without an inventory row
(`is_platform_built_in` in `src/sdr_grader/core/reference_policy.py`).

CJA calculated-metric and segment inventories accept native/JSON-encoded
reference lists and exporter tabular comma-separated references (`-` is empty).
Segments accept both `other_segment_references` and the tabular
`segment_references` alias. Non-string list members contribute no IDs.
From the `dimension_references` list of a calculated metric, only full IDs that
start with `variables/` or `dimensions/` count. `cja_auto_sdr` writes short names
there, and the definition already gives their full IDs.
Typed reference slots in usable definitions retain their complete IDs, including
nested operands and filter context. A summary abbreviation expands only when
that same definition supplies exactly one reference of the matching kind with
that exporter abbreviation; conflicting or otherwise unmatched summary evidence
is retained as unresolved evidence. No inventory-wide suffix lookup is used.
A retained metric or dimension entry without a slash is a shortened ID, and
`shortened_references` of the segment or calculated metric lists it. It still
shows what a record uses, e.g., to find near duplicates, but SCH-002 and CALC-002
do not report it, because the name does not say which component is meant.
For calculated metrics, CJA also unwraps exporter-supported object/list values
inside a typed `segment` reference slot, preserving the full segment ID before
reconciling its abbreviated summary. Missing targets remain unresolved; this
does not establish project-only availability or infer a project binding.
Normalized references are deduplicated and sorted. Missing/malformed optional
definitions still use the empty fallback and do not discard independent summary
references. This CJA inventory-specific behavior leaves the shared
`_parse_ref_list` helper and AA's malformed-definition fallback unchanged.

An empty normalized segment `definition` means no usable definition was
available; duplicate checks must not treat two such values as an observed
duplicate. Calculated-metric `formula_text` can be an abbreviated export
summary. When definitions are available, differing definitions override equal
summary text as duplicate evidence. AA named operands and outer filter context
are retained rather than collapsed into an empty function call.

| Source | Rule contract | Guidance |
|---|---|---|
| Normalized model fields | Yes | Preferred cross-platform contract; add or populate an explicit field in `core/models.py` and the adapters. |
| Documented `platform_specific` key | Yes | Use for a component-local platform setting, with its key and shape covered by adapter and rule tests. |
| Documented supplementary input | Yes | Use `--extra-input KEY=PATH` when the snapshot does not carry the signal. |
| `Implementation.raw` | No | Retained for provenance and compatibility, not an invitation for new rules to depend on arbitrary upstream paths. |

`schemaPath` is a documented CJA `platform_specific` key on dimensions and
metrics. It is a string holding the component's XDM path, with segments
separated by `.` or `/`, as cja_auto_sdr exports it. The
`default_labels_unrenamed` check reads its last segment. An absent, empty or
non-string value means no evidence.

`aa_builtin` is a documented AA `platform_specific` key on dimensions and
metrics. The AA adapter always sets it, to `true` or `false`, and overwrites a
key of that name in the snapshot. It is `false` when the component ID is a
numbered custom slot (`evarN`, `propN`, `eventN`, `listvariableN` or `hierN`,
with or without a prefix such as `variables/` and a derived part such as
`.merchandising`). It is also `false` for the components Adobe makes from a
slot and names after it: `entrypropN`, `exitpropN`, `entrylistvariableN`,
`exitlistvariableN` and `evarNinstances`. It is `true` for every other
component, including other numbered IDs such as `pageeventvarN`, which Adobe
ships and a customer cannot rename. The `hierN` shape was not seen in a real
capture. The `duplicate_component_names` check reads it when
`ignore_builtin_only` is set, and the `casing_consistency` and `semantic_consistency`
checks leave out the names of components marked `true`. CJA components do not carry the key, because
their ID shows whether Adobe supplies them. To leave out what the customer did not
choose, a check asks `is_supplied_by_adobe` in `core/reference_policy.py`, which
covers both platforms. A renamed CJA component of Adobe also counts as Adobe's,
because an export does not say whether its name was changed.

## Platform integration checklist

Adding an adapter module alone does not make a platform executable. Update
every authority below in one change.

| Surface | Authority | Required change |
|---|---|---|
| Detection | `src/sdr_grader/input/detect.py` | Add an unambiguous snapshot discriminator and ambiguity tests. |
| Dispatch | `src/sdr_grader/input/adapt.py` | Dispatch the detected or overridden platform to its adapter. |
| Normalization | `src/sdr_grader/core/models.py` and the adapter | Produce the complete `Implementation` contract and the actual `Component`, `Segment`, and `CalculatedMetric` vocabulary. |
| Validation | `src/sdr_grader/adapters/<platform>.py` | Reject missing or malformed required sections with `InvalidSnapshotError`; normalize optional shapes and sentinels. |
| CLI choices | `src/sdr_grader/cli/main.py` | Extend the `--platform` choices; add a shell-out selector only if a real supported exporter exists. Current choices are `cja` and `aa`. |
| Labels | `src/sdr_grader/core/grader.py` and `src/sdr_grader/rules/checks/_helpers.py` | Add the report adapter tool label and the human platform noun used in findings. |
| Rule applicability | `src/sdr_grader/rules/rubric.py` and pack YAML `platforms:` lists | Extend `VALID_PLATFORMS`, then opt rules in only where normalized evidence exists. |

**Empty-rule warning.** A newly accepted platform with an empty effective rule
inventory can still produce A / 100 because categories with no applicable
rules score 100 under the current grading contract. Treat nonzero bundled rule
coverage as part of adapter completion; a successful parse alone is not a
meaningful grade.

## Auto-detection

Add a discriminator branch to `src/sdr_grader/input/detect.py`. The
function inspects top-level keys and returns a platform string:

- CJA: `metadata` object with a `Data View ID` key.
- AA: `report_suite` object with an `rsid` key.

If your shape is similar to one of these, prefer a more specific marker
(a unique top-level key) so detection stays unambiguous.

## CLI dispatch

Add a branch to `src/sdr_grader/input/adapt.py::adapt_snapshot()`:

```python
if platform == "your_platform":
    from sdr_grader.adapters.your_platform import adapt
    return adapt(snapshot, source=source)
```

Also complete the CLI-choice, label, and rule-applicability rows above. Without
them, `--platform your_platform` is rejected, report vocabulary falls back to
generic labels, or every bundled rule is filtered out.

## Boolean evidence

Governance `history_present` / `History Present` and `sdr_doc_present` /
`SDR Doc Present`, plus CJA attribution and persistence `enabled` fields,
accept booleans or trimmed, case-insensitive `true` / `false` strings.
Missing or null evidence is unavailable; explicit false remains false.
Numbers (including 0/1), other strings, lists, and objects are invalid flag
values. Consumed malformed snapshot evidence returns CLI exit 1 without
replacing an existing report. Enabled settings require object-or-null nested
attribution/allocation models.

Governance checks consume custom parameters first, then runtime same-instance
history when applicable, then metadata. Only the selected source is validated;
agreeing aliases are accepted and conflicting aliases are invalid. Adapters
retain metadata so a valid override can replace lower-priority evidence.
Textual false can now restore governance findings and lower a score, or keep
CJA settings disabled and remove a spurious finding. Rebaseline gates with
the same package version and rubric pack.

## Segment identity consistency

Within an AA or CJA segment inventory, each normalized ID must identify one
consistent complete normalized Segment record. Conflicting duplicate records
raise a contextual invalid-input error before scoring (CLI exit 1, no new
report). Repeated equal records remain accepted and retain their inventory
counts. Reference order and repeated graph edges are ignored only for this
equality comparison; the records themselves are preserved. Other component
kinds can legitimately reuse the same ID.

Both adapters and the public `grade(Implementation, ...)` boundary enforce this
invariant. Invalid history siblings cannot establish history; an invalid selected
snapshot or timestamped trend input fails instead of producing a score.

## Supplementary inputs

Some rules need data the snapshot itself doesn't carry. Rather than
building a dedicated adapter for each side input, the CLI accepts
arbitrary JSON files attached at run time:

```bash
sdr-grader snapshot.json --extra-input KEY=PATH
```

The CLI parses each spec, loads the JSON, and stores it under
`Implementation.supplementary_data[KEY]`. The key name and the JSON
shape are entirely the rule's contract — there is no schema, no
adapter, and no built-in exporter that produces these files. Operators
supply whatever JSON the rule's docstring asks for.

Rules opt in by reading the key they need and returning empty when it's
absent, so an opt-in rule stays silent on snapshots that don't attach
it:

```python
@register_check("my_supplementary_check")
def check_my_supplementary_check(impl, ctx) -> list[Finding]:
    data = impl.supplementary_data.get("my_key")
    if not isinstance(data, dict):
        return []  # rule is opt-in; key not attached -> no findings
    # … inspect `data` and emit findings …
```

For a worked example, see `LAUNCH-001`
(`launch_required_data_elements` in
`src/sdr_grader/rules/checks/supplementary.py`). Its docstring
documents the JSON shape it expects and is the template to follow when
adding new supplementary-input rules.

## Vendoring parity with sdr-visualizer

`adapters/{cja,aa}.py` share a defensive-coercion layer with
[`sdr-visualizer`](https://github.com/brian-a-au/sdr-visualizer). The adapters are not byte-identical, but changes to these
shared helpers must be mirrored to the sibling repository in the same cycle:

- `_parse_tag_list` / `_parse_ref_list` parse JSON-encoded list strings and
  tolerate native lists. Ordinary JSON syntax failures drop to `[]`; decoder
  resource failures raise `InvalidSnapshotError`. Every successful decode is
  limited to depth 100 and 10,000 nodes before shape fallback or coercion;
  this decoded-structure guard is part of the required sibling parity behavior.
  A tag list keeps non-empty strings and the `name` (or else `id`) of tag
  objects. Null, numbers, booleans and empty strings are dropped, so they never
  count a component as tagged.
- Snapshot structure validation rejects surrogate code points in string values
  and mapping keys before normalization. Embedded JSON helpers repeat that
  Unicode-scalar check after decoding, when escaped surrogates first materialize.
- `_optional_list` (AA) treats an absent optional section as `[]` while a
  present non-list raises `InvalidSnapshotError`; CJA gets the equivalent
  guarantee through `_section_records`.
- `TESTED_THROUGH_GENERATOR_VERSION`, `generator_version_warning`, and
  `_version_tuple` implement the Q5 compatibility warning. Helper behavior is
  identical; the constant value is deliberately platform- and release-specific.
- `_optional_timestamp` keeps `created_at` / `modified_at` only when already a
  non-empty string, so malformed timestamp scalars become missing values.
- `_present` returns text, or a number as text. NaN, a boolean, a list and an
  object are missing values, so a name, an ID, a data type, an owner ID or a tool
  version never becomes a Python repr such as `"{'x': 1}"`. A record whose ID is
  one of those has no ID.
- `_normalize_owner` (CJA) reads the name inside an owner object, with the field
  order that `cja_auto_sdr` uses. The object can also be JSON text, because
  `cja_auto_sdr` writes it so unless it runs with `--json-typed`. Text that is
  not one readable object is taken as a name. The visualizer does the same in
  `adapters/owners.py`. In the grader only, a placeholder such as "Unknown User"
  and a bare number are no owner, because GOV-004 looks for a person to ask.
- `_parse_definition_json` (CJA) limits every decoded `definition_json` value
  to depth 100 and 10,000 nodes before the object-shape fallback, so a decoded
  list or scalar cannot skip the definition budget. The budget runs before the
  unbounded surrogate check of decoded text, as it does for tags and refs. A
  small non-object still becomes `{}`.
- AA definitions are limited wherever they are walked. A calculated-metric
  `definition` is checked as a whole, not only its `formula`, because reference
  extraction walks all of it. A segment `definition` that is not an object is
  treated as `{}` before it is validated, walked, or stored.
- `_parse_ref_list` (CJA) keeps only non-empty strings. Null, objects, numbers,
  and booleans are dropped instead of becoming IDs such as `"None"`. In the
  grader this helper is test-only: calculated-metric and segment references
  are read by `_inventory_ref_list` (#63), and derived-field
  `component_references` stay raw in `platform_specific`. The helper stays
  behavior-identical with the visualizer.
- Derived-field `component_references` (grader only) — the visualizer
  normalizes them in the adapter. The grader keeps them raw, and
  `schema_hygiene._derived_field_refs` uses only non-blank strings, so SCH-008
  and SCH-009 never treat null, objects, numbers, or booleans as reference IDs.
- `_extract_attribution` (CJA) and `core/attribution.py` read the
  `allocation-model` on each metric of a formula. The model name drops its
  `allocation-` prefix, `allocation` holds the container and the lookback window,
  and distinct values are joined with `; `. ATTR-001 to ATTR-003 use the result.
- `_extract_attribution`, the calculated-metric formula summary, and segment
  container contexts (CJA) keep only non-empty strings. A list, object, number,
  or boolean is treated as missing instead of being stringified into a Python
  repr.
- AA segment container contexts and calculated-metric `func` values keep only
  non-empty strings. A formula with a non-string `func` renders as an empty
  summary, and a nested one as `?`. In the grader, a container whose context is
  not a string also does not count toward `nesting_depth` (CJA and AA), so it
  cannot trigger SEG-002 or SEG-007.
- An AA `segment` node refers to the segment in its `segment_id`, or else its
  `id`. The visualizer also reads `name`, between the two. The grader does not,
  because a label that is read as an ID would be scored as a broken reference.

Both projects also run the same made-up snapshots, in `tests/parity_cases/`. Each
case gives the links and the main fields that an adapter must read, and `differs`
gives the answer of one tool with the reason. The original is in `sdr-visualizer`,
and `SOURCE.json` has the hash of each copied file. Change a case there first, then
copy the folder here and update the hashes. The
[adapter guide of sdr-visualizer](https://github.com/brian-a-au/sdr-visualizer/blob/main/docs/ADAPTER_GUIDE.md#shared-parity-cases)
says how to write a case, and how its script compares both adapters at two commits.
That script loads `tests/parity_observer.py` from this repository, so keep the shape
of its result.

Directory input, history evidence, and trend discovery share the loader-owned
`list_snapshot_candidates` helper so they consume the same complete, sorted
`*.json` candidate set. Output-destination collision policy is visualizer-only
and is intentionally not part of the grader parity contract.

## Testing

These tests and any direct helper invocation are **source-checkout workflows**
run from the repository root; none of these test modules is installed. Mirror
`tests/test_adapters_cja.py` / `tests/test_adapters_aa.py`. Cover
at least:

- Round-trip of every record kind.
- Sentinel normalization (e.g. `"-"` -> `None`).
- Derived-field computation (segment depth, calc complexity, references).
- Validation failures (missing top-level keys, wrong types).

Use a small, deterministic builder script under `scripts/` and check
both the messy and clean fixtures into `tests/fixtures/` so downstream
rule tests can assert specific counts against them.

## Reference classification for grading

`CalculatedMetric.reference_classifications` is optional normalized companion
metadata. Each canonical ID maps to `ReferenceClassification(kinds, blockers)`;
both fields are frozensets. Missing metadata means unknown. AA classifies the
full accepted definition before formula narrowing; CJA classifies decoded
`definition_json`. Supported structured positions and ambiguity rules are
specified in [Reference grading policy](REFERENCE_GRADING_POLICY.md).

Keep `references`, order, formula, inventories, available IDs, and aliases
unchanged. Only exactly segment typing with no blocker can qualify after
inventory resolution fails. Summaries, ID prefixes, and inventory absence
cannot grant eligibility. This field is internal adapter metadata, not a new
snapshot field or a target-availability assertion.
