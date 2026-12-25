# AI readiness pack

`ai-readiness@1.0` grades whether the names and descriptions in an Adobe
Analytics (AA) or Customer Journey Analytics (CJA) implementation are good
enough to serve as context for AI agents. One use of that context is the
`ai_context` block of an [Apache Ossie](https://github.com/apache/ossie)
semantic model, which a converter can fill from component names and
descriptions.

```bash
sdr-grader snapshot.json --pack ai-readiness --output grade.html --json grade.json
```

The pack is standalone. It is not part of `strict` or `pragmatic`, and its
score answers a different question, so do not compare it with a default pack
score. Like every bundled pack it is deterministic: the same snapshot and pack
version give the same report, byte for byte.

See `examples/grade-cja-ai-readiness.html` for a report on a synthetic snapshot.
`examples/grade-cja-messy.html` grades the same snapshot with `strict`.

## What it does not grade

Adobe components have no synonyms field, so this pack does not grade synonyms.
The pack also leaves out the default packs' `semantic_consistency` check
(NAME-004), which looks for mixed vocabulary such as `visit` in one name and
`session` in another. With the default word groups it fired on every
implementation it was tried on, so it could not separate one implementation
from another.

The pack reads the snapshot only. It does not run a converter, and it does not
check that a description is true.

## Rules

All nine rules apply to both platforms.

| Rule | Category | Check | Fires when |
| --- | --- | --- | --- |
| AIR-001 | Description coverage | `missing_descriptions` | Too many metrics or dimensions have no description |
| AIR-002 | Description coverage | `calc_metrics_missing_descriptions` | Too many calculated metrics have no description |
| AIR-003 | Description coverage | `segments_missing_descriptions` | Too many segments have no description |
| AIR-004 | Description quality | `description_echoes_name` | Too many descriptions only restate the component's name |
| AIR-005 | Description quality | `placeholder_descriptions` | Too many descriptions are placeholders such as "TBD" or "n/a" |
| AIR-006 | Description quality | `thin_descriptions` | Too many descriptions are shorter than `min_chars` characters or `min_words` words |
| AIR-007 | Name clarity | `default_labels_unrenamed` | Too many dimensions or metrics still carry a default label |
| AIR-008 | Name clarity | `duplicate_component_names` | Two components of one type share a name |
| AIR-009 | Name clarity | `cross_kind_name_collisions` | Too many dimensions and metrics share a name across kinds |

AIR-001, AIR-002, AIR-003 and AIR-008 reuse checks from the default packs
with the `strict@3.1` parameters, except that AIR-008 also sets
`ignore_builtin_only`. The other five checks are new in this pack.
Every parameter is listed in the
[rule params table](RUBRIC_FORMAT.md#rule-params).

## How the new checks measure

Each new check compares a share with a `threshold` parameter and fires when the
share is greater than the threshold. None of them counts components against a
fixed number.

**Text comparison.** Unless a rule says otherwise, names and descriptions are
compared after folding case and treating every run of punctuation or
whitespace as one space. Letters, digits and combining marks of any script are
kept, and text is put in Unicode NFC form first.

**AIR-004, AIR-005 and AIR-006 divide by components that have a description.**
A component with no description is graded by AIR-001 to AIR-003 and is left out
here, so one gap is not counted twice.

- AIR-004 counts a description when every word in it is a word of the
  component's name or one of the `filler_words`. "The Page Name value." echoes
  the name "Page Name". "Name of the page the hit fired on" does not.
- AIR-005 counts a description when it equals an entry of `placeholders`,
  ignoring case and surrounding space, or equals one once punctuation and
  spaces are removed, so "T.B.D." matches `tbd`. It also counts a description
  whose text before the first colon or dash is an entry of
  `placeholder_prefixes`, compared the same way: "TODO: write this",
  "To-Do - write this". A hyphen counts as a dash only with a space on at
  least one side, so "TBD-123 tracking code" and "todo-list count" are not
  counted, and neither is "TODO list item count".
- AIR-006 counts a description when it has fewer than `min_chars` characters
  or fewer than `min_words` words. It does not judge a description that
  contains Chinese, Japanese, Thai, Lao, Khmer or Myanmar characters: those
  scripts are written without spaces, so the two limits say nothing about
  them, and such a description is never counted as thin.

**AIR-008 does not report a name shared only by Adobe built-ins.** Adobe
Analytics ships built-in dimensions and metrics that share a name, and a
customer cannot rename a built-in. In eight demo report suites, every suite
had such pairs before any custom variable was counted. AIR-008 sets
`ignore_builtin_only`, so it reports a duplicated name only when at least one
of the components is a custom variable, which the customer can rename. The
default packs' SCH-001 sets it too. CJA is not affected, because every CJA
component is the customer's.

**AIR-007 divides by all components in `targets`** (dimensions and metrics by
default). The meaning of "default label" depends on the platform:

- AA: the whole name matches one of `aa_default_label_patterns`, ignoring
  case. The defaults cover the labels Adobe gives an enabled, unrenamed
  variable: "Custom Conversion N" for an eVar, "Custom Insight N" for a prop
  and "Custom Event N" for an event. These were read from real report suites.
  Adobe names a prop's entry and exit dimensions and an eVar's instances
  metric after the parent, so "Entry Custom Insight N", "Exit Custom Insight
  N" and "Custom Conversion N Instances" are counted too. One unrenamed prop
  is therefore three components with a default label, among the three
  components it adds to the total.
  The defaults also cover slot names people type, such as "eVar 12", "prop4",
  "event_7", "List Var 2" and "Hierarchy 1". "Prop" and "Event" are real
  words, so those two need the number attached: "Prop 65" and "Event 2024"
  are not counted. The default labels of list variables and hierarchies were
  not observed.
- CJA: the name equals the whole component ID or the last part of the
  component's schema path, ignoring case and surrounding space only. The name
  `pageViews` matches the path `web.webPageDetails.pageViews`; the chosen
  name `Page Views` does not. The schema path comes from the documented
  `schemaPath` key described in the [adapter guide](ADAPTER_GUIDE.md#rule-input-boundary).
  A component without a usable schema path is compared with its ID only. A
  one-word field that is already a good name, such as `orders`, still counts
  as a default label when the name repeats it.

**AIR-009 divides by all dimensions, derived fields, metrics and calculated
metrics.** It counts a component when a component of the other kind has the
same name, ignoring case, spacing and punctuation. Dimensions and derived
dimensions are one kind. Metrics, derived metrics and calculated metrics are the
other. Two dimensions that share a name are AIR-008's business, not AIR-009's.

## Thresholds are provisional

No implementation is admitted to grading calibration (see
[`CALIBRATION_CORPUS.md`](CALIBRATION_CORPUS.md)), so no threshold, severity
or category weight in this pack is calibrated. The reused rules keep their
`strict@3.1` values. The new rules use conservative defaults, each marked
`PROVISIONAL` in the pack's YAML. Treat a finding as a prompt to review the
listed components, not as a verdict.

To change a threshold, a word list or the AA label patterns, fork the pack as
described in [Customizing the grader](CUSTOMIZATION.md#forking-a-rubric-pack).

## Verification boundary

`tests/fixtures/ai_readiness/`, `tests/test_rules_ai_readiness.py` and
`tests/test_ai_readiness_pack.py` cover each new check and the whole pack on
synthetic AA and CJA snapshots, including byte-identical output across runs.
They do not show that a passing implementation works well with any particular
AI agent.
