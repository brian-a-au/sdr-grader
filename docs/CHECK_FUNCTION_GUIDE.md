# Writing a check function

Rules are YAML; checks are pure Python functions. Adding a new rule is a
YAML entry. Adding a new *kind* of check is a Python function plus a YAML
reference. This separation is non-negotiable.

This is a **source-checkout contributor workflow**. Run referenced tests and
direct check/helper invocations from the repository root; `src/`, `tests/`,
and contributor helpers are not installed workflows.

## The contract

A check function lives in `src/sdr_grader/rules/checks/<category>.py`.
It is registered with `@register_check("name", params={...})` and has the shape:

```python
from sdr_grader.rules.checks._helpers import category_display, compact
from sdr_grader.render import Finding, FindingBlock
from sdr_grader.rules.params import RATIO, TARGETS
from sdr_grader.rules.registry import register_check

@register_check("missing_descriptions", params={"threshold": RATIO, "targets": TARGETS})
def check_missing_descriptions(impl, ctx) -> list[Finding]:
    threshold = float(ctx.params.get("threshold", 0.10))
    # … pure logic against impl …
    return [
        Finding(
            id=ctx.rule_id,
            severity=ctx.severity,
            category=category_display(ctx.category),
            title=f"{count} components lack descriptions",
            body=[FindingBlock(kind="paragraph", html="…")],
        )
    ]
```

Declare every key the check reads from `ctx.params`, using the specs in
`rules/params.py`, and keep defaults in the check body. The rubric loader
rejects any param a check does not declare, and
`tests/test_param_contracts.py::test_every_check_declares_exactly_the_params_it_reads`
fails if the declaration and the code disagree. Add the new rows to the
param table in [Rubric format](RUBRIC_FORMAT.md#rule-params); a test keeps
that table in sync with the registry.

Say which kinds of component the check reads in `NEEDS` in `rules/needs.py`. A rule
is not assessed when an export lacks what its check needs, so the check itself
does not have to handle that.
`tests/test_missing_families.py::test_every_check_says_which_components_it_needs`
fails for a check that is not in the table.

## Properties

A check function must be:

- **Pure.** No I/O, no globals, no side effects. Same `Implementation`
  + same `RuleContext` -> same findings, byte-for-byte.
- **Returning a list.** Empty list = the rule passed cleanly. Multiple
  findings allowed for rules that surface several distinct issues.
- **Self-contained.** Don't reach into other check modules. Shared
  helpers go in `rules/checks/_helpers.py`.
- **Tolerant of shape variation.** The normalized model is stable but
  some fields can be `None` (e.g. `description`, `owner`, `data_type`).
  Default sensibly.

## Inputs

| Symbol            | Type                | What it is                          |
|-------------------|---------------------|-------------------------------------|
| `impl`            | `Implementation`    | Normalized model (`core/models.py`) |
| `ctx`             | `RuleContext`       | Per-rule context the engine assembles |
| `ctx.rule_id`     | `str`               | The rule ID from YAML               |
| `ctx.severity`    | `str`               | Already-overridden severity         |
| `ctx.category`    | `str`               | Slug; use `category_display()` to humanize |
| `ctx.params`      | `dict[str, Any]`    | Verbatim from the YAML rule's `params:` |
| `ctx.rationale`   | `str`               | YAML rationale (informational)      |
| `ctx.remediation` | `str`               | YAML remediation; useful as a finding section |

## FindingBlock kinds

The renderer understands four block kinds. Use them to compose finding
bodies:

- `paragraph` with `html` — ordinary prose; the historical field name does
  not make a plain string trusted HTML.
- `section` with `label` + optional `body_html` — labeled subsection
  (e.g. "Distribution", "Why this matters", "How to remediate").
- `components` with `items: list[str]` — each line renders as a row
  (used for ID lists).
- `code` with `text` — preformatted block.

Emit the **full** list of affected components in `items` — don't self-cap.
The HTML presentation is bounded at the render boundary
(`render.cap_component_items`, 50 items plus a deterministic
"… and N more" trailer), while the `--json` artifact always carries the
complete list.

Conventional finding shape:

```python
[
    FindingBlock(kind="paragraph", html="Top-line summary."),
    FindingBlock(kind="section", label="Distribution", body_html="Measured numbers."),
    FindingBlock(kind="components", items=["id1  some metadata", ...]),
    FindingBlock(kind="section", label="How to remediate", body_html="Suggested fix."),
]
```

## Renderer trust boundary

The report renderer uses Jinja autoescaping. A field named `html` or
`body_html` is not an instruction to bypass it.

| Value | Renderer behavior | Allowed producer |
|---|---|---|
| Ordinary `str` | HTML-escaped at the template sink | Every adapter, rule, YAML value, snapshot value, and supplementary input |
| `Markup` | Passed through as trusted markup | Maintainer-owned static presentation fragments only, constructed at reviewed renderer/rule sinks with dynamic insertions escaped by `Markup.format()` |

Never wrap snapshot text, YAML rationale/remediation, supplementary data, or a
fully assembled dynamic string in `Markup`. If a maintainer-owned sentence
needs a small static tag such as `<strong>`, start from a literal `Markup`
template and interpolate values through its `.format()` method. `components`
items, `code` text, labels, titles, and ordinary finding strings remain plain
strings and are escaped.

## Registering and wiring up

1. Add the function to the right `rules/checks/<category>.py`.
2. Add an import line for the module in
   `rules/registry.py::_import_all_checks()` if it's a new file.
3. Add the rule definition to the YAML in your pack:

   ```yaml
   - id: NEW-001
     name: My new rule
     severity: medium
     platforms: [cja, aa]
     check: my_check_function
     params:
       threshold: 0.20
     rationale: |
       Why this matters.
     remediation: |
       What to do about it.
   ```

4. Add at least one test in `tests/test_rules_<category>.py` that
   exercises the firing path and at least one quiet path.

Tests that call a registered check or `_helpers.py` function directly are
unit-level source-checkout tests, not examples that an installed-package user
must execute. Pair them with the pack-loading or grader path when wiring or
applicability is part of the contract.

## Determinism is testable

`tests/test_cli.py::test_cli_run_is_deterministic` asserts that two
runs over the same input produce byte-identical HTML. If your check
introduces randomness or wall-clock dependence, this test will catch
it. Don't bypass it; redesign the check.

## Reference-policy applicability

An empty finding list ordinarily means the check found no scored failure.
For `broken_references` and `calc_formula_broken_refs`, the engine first uses
the shared reference assessment to remove an excluded-only rule from execution
and scoring. Such a rule is **not assessed**, not a verified pass. Resolved
nonexcluded candidates keep it assessed; mixed unresolved candidates retain
its full penalty. Both checks use `core.reference_policy.assess_references`;
do not drop canonical references or add exclusions to known IDs. Diagnostics
belong in methodology, never informational Findings. See
[Reference grading policy](REFERENCE_GRADING_POLICY.md).
