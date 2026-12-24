# Supplementary inputs (`--extra-input`)

Rules can optionally grade against data the snapshot doesn't carry by
reading from `Implementation.supplementary_data`. Operators feed that
map via `--extra-input KEY=PATH` (repeatable); rules whose key is
absent stay silent, so attaching extra inputs only matters for rules
that ask for them.

Most runs don't need this flag. Reach for it when a specific rule in
your rubric pack documents a key it expects — and skip it otherwise.

## Opt-in by absence

A supplementary-input rule reads the key it needs and stays silent if
the key is missing:

```python
launch = impl.supplementary_data.get("launch")
if not isinstance(launch, dict):
    return []
```

A silent check emits no finding, but silence alone does not remove the rule
from the scoring denominator: a rule without a finding counts as passed. Add
the check to `missing_evidence()` in `rules/needs.py`, as for the Launch check, and
the rule is not assessed without a usable input.

The AA administration checks in default packs `strict@3.1` and `pragmatic@3.1`
(also available alone as `aa-admin@1.0`) provide that gating: missing,
unsupported, or incomplete evidence excludes the affected rule and records a
methodology explanation in HTML and JSON. See [AA administration evidence](AA_ADMIN_INPUT.md)
for its versioned `aa_admin` protocol, collection instructions, and four checks.

The standalone `ossie-portability@1.0` pack is gated the same way. Its four
rules read converter-reported outcomes from the `ossie_portability` key. They
are excluded with a methodology explanation when the evidence is missing, has
an unsupported version, is for another platform or instance, names components
the snapshot does not hold, or does not cover every component, and when the
snapshot holds no components. Evidence that declares version 1 and breaks its
shape stops the run with an input error. See [Ossie portability evidence](OSSIE_PORTABILITY_INPUT.md)
for its versioned protocol.

## Usage

```bash
sdr-grader snapshot.json --extra-input KEY=path/to/data.json
```

Each `--extra-input` file is read as UTF-8, with or without a byte order
mark. It is limited to nesting depth 100 and 1,000,000 nodes and must not
contain surrogate code points; larger or deeper inputs exit 1.
Keys must be unique within each JSON object, including nested objects.
Duplicate keys exit 1 before grading and preserve existing reports, even if
the repeated values are identical. Repeated keys in separate objects are valid.

The flag is repeatable; pass it once per attached file:

```bash
sdr-grader snapshot.json \
  --extra-input launch=launch_property.json \
  --extra-input workspace=workspace_project.json
```

The CLI loads each file and stores its parsed JSON under
`Implementation.supplementary_data[KEY]`. The key name is whatever the
rule's check function asks for — there's no global registry — and the
shape of the JSON is the *rule's* contract.

## There are no built-in exporters

Nothing in `sdr-grader` produces these files for you. When a rule
asks for a key, the operator supplies whatever JSON the rule's
docstring describes, sourcing it from whatever tool naturally exports
that data (a Launch API export, an AEP profile-store query, a custom
SDR pipeline, a hand-edited file).

This is intentional. The grader stays a pure linter; the data-fetch
problem belongs upstream.

## Worked example: `LAUNCH-001`

`src/sdr_grader/rules/checks/supplementary.py` contains the worked
example. Its docstring documents the expected JSON shape — start there
when writing your own supplementary-input check:

```json
{
  "property": {"name": "Production Web"},
  "data_elements": [
    {"name": "page_name", "type": "..."},
    {"name": "user_id",   "type": "..."}
  ]
}
```

The check fires when required data elements (declared in the rule's
`params.required` list) are missing from the attached `data_elements`
array.

## Writing a new supplementary check

See [docs/CHECK_FUNCTION_GUIDE.md](CHECK_FUNCTION_GUIDE.md) for the
check function contract. The supplementary-input pattern is just a
normal check function that happens to read `impl.supplementary_data`
instead of (or in addition to) the normalized component data.
