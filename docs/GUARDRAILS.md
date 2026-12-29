# Guardrails

Guardrails are checks for a whole kind of bug, not for one bug. They run on every
pull request. This page says what they are, how to add one, and how we know that
they work.

## The four kinds

Use the first kind that can catch the bug.

| Kind | Where | Runs in |
|---|---|---|
| Types | `[tool.mypy]` in `pyproject.toml` | `Lint` |
| Lint rules | `[tool.ruff.lint]` in `pyproject.toml` | `Lint` |
| Contract rules, SG01 to SG10 | `scripts/check_contracts.py` | `Lint` |
| Guards and workflow rules | `tests/guardrails/`, run by `tests/test_guardrails.py` | `Tests` |

**Types.** The package is checked in strict mode. The adapters and the model may not
use `Any`. A value from a snapshot is an `object` until the code has looked at what it is.

**Lint rules.** Ruff finds calls that have caused bugs here, for example a date
without a time zone, a file opened without an encoding, or a `print` outside the
CLI. The table of banned calls names the function to use instead.

**Contract rules.** These are rules of this project that ruff does not have, for
example which layer may import which, or that JSON is read with a check for repeated
keys. Run `uv run python scripts/check_contracts.py`.

**Guards.** A guard is a function that returns a list of problems. It tries many
inputs and checks something that must hold for all of them, for example that no wrong
value in an export stops the grader. A workflow rule does the same for the files in
`.github/`.

The guards find most of their cases in the code itself: the keys that an adapter
reads, the options of the CLI, the rules of each pack and the compiled patterns. A
new key, option, rule or pattern is covered without a change to the guard.

## When a check fails

Fix the code. If the check is wrong about one line, say why on that line:

- mypy: `# type: ignore[code]  # reason`
- ruff: `# noqa: CODE reason`
- a contract rule: `# contract: allow SG05 reason`, on the line or the line above it

Some guards have a list of exceptions, each with a reason, such as `LEFT_OUT` in
`evidence.py`. A guard also fails when an exception is no longer needed. `UNDECIDED`
in `rules.py` and `forms.py` lists known problems whose fix would change grades.

## When you fix a bug

1. Find the kind of the bug, and write the check for the kind. Check that it
   reports the bug before your fix.
2. A new guard goes into a module of `tests/guardrails/` and into `registry.py`.
   In a problem, put text that can differ between two runs after ` | `.
3. After the merge, add a row to `tests/guardrails/history.yaml` with the commit and
   the names of the checks. If no check can catch it, write a `note` that says why.

## How we know that they work

`tests/guardrails/history.yaml` lists the past bugs and the checks that catch each
one. This command proves the list:

```bash
uv run python scripts/backtest_guardrails.py           # every bug
uv run python scripts/backtest_guardrails.py 5fe3079   # one bug
```

For each bug it exports the commit before the fix and the fix, and runs today's
checks on both. A check catches the bug when it reports something on the first that
it does not report on the second. The regression test that came with a fix does not
count. When one commit fixed several bugs, one of them is enough.

The command fails when a check does not catch what the list says, or when the checks
catch less than 90% of all bugs. The `guardrails` workflow runs it every week and on
each pull request that changes a check. It also names the fixes that have no row yet.

Most of the bugs that no check catches are in the release workflow. They show only
when GitHub runs a release again, or when PyPI is slow.
