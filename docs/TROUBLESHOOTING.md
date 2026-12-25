# Troubleshooting installed `sdr-grader`

This guide covers the public, installed-user failure modes for `sdr-grader`
1.12.2. Run `sdr-grader --version` first so the diagnostic is tied to a known
release. File, directory, and stdin grading are local; only `--dataview` and
`--rsid` invoke child generators that call Adobe APIs.

## Correctness upgrade input errors

An `expected boolean` error identifies the consumed structural field. Supply
`true` or `false` (or trimmed case-insensitive strings), not 0/1, an empty
string, a list, or an object. Null means unavailable. Resolve disagreeing
aliases within that source. Snapshot evidence returns exit 1; invalid consumed
custom-rule overrides return exit 3. Valid higher-priority overrides still win
over lower-priority metadata.

A `malformed filename timestamp` error requires fixing the complete timestamp,
including the offset/fraction suffix. Renaming a malformed token to an undated
name changes directory selection to mtime and excludes it from trends; prefer
preserving the intended valid instant.

A `same normalized segment ID` conflict requires reconciling the two source
records. Reordering rows cannot select a preferred definition. Equal normalized
duplicates remain accepted and counted. These errors preserve existing output
reports and do not publish new successful ones.

Changed gates after upgrading may reflect corrected evidence. Inspect the
[before/after contract](CORRECTNESS_AUDIT_1.3.0.md), then compare snapshots using
one pinned package/pack before accepting a new baseline.

## Missing generator

An error such as `cja_auto_sdr not found` or `aa_auto_sdr not found` applies
only to the child-generator modes. Install the generator separately; it is not
a dependency of `sdr-grader`:

- CJA: follow the upstream
  [installation instructions](https://github.com/brian-a-au/cja_auto_sdr#install-from-pypi-recommended).
- AA: follow the upstream
  [installation instructions](https://github.com/brian-a-au/aa_auto_sdr#install-from-pypi-recommended).

Confirm that the executable is on the same `PATH` used to launch the grader:

```bash
command -v cja_auto_sdr   # macOS or Linux
command -v aa_auto_sdr
```

```powershell
Get-Command cja_auto_sdr  # Windows PowerShell
Get-Command aa_auto_sdr
```

If the generator remains unavailable, generate the JSON in its own documented
environment and grade the downloaded file with `sdr-grader snapshot.json`.

## Adobe authentication

Adobe authentication is owned by `cja_auto_sdr` or `aa_auto_sdr`, not by the
grader. Configure the relevant generator's Adobe credentials and test that
generator directly before using `sdr-grader --dataview` or `--rsid`:

- [CJA credential configuration](https://github.com/brian-a-au/cja_auto_sdr#3-configure-credentials)
- [AA credential configuration](https://github.com/brian-a-au/aa_auto_sdr#3-configure-credentials-adobe-analytics-api-20-oauth-server-to-server)

Check the organization, client ID, scopes, and secret or certificate selected
by the generator. Do not paste credentials into a snapshot, report, issue, CI
log, or troubleshooting request. Child diagnostics are intentionally bounded;
rerun the generator itself when its full authentication error is needed.

sdr-grader shows one part of the generator's stderr: its notice and error
lines. A notice tells you something about the credential the generator found.
An error line says why the generator's credential lookup stopped, e.g., a
source that sets only some of the four credential fields. The forms come from
the shared Adobe credentials standard. sdr-grader passes these lines only:

- a line that starts with `Notice [code]: `, where the code holds lower-case
  letters, digits and underscores. `cja_auto_sdr` 3.14.0 and later and
  `aa_auto_sdr` 1.27.0 and later print this form.
- a line that starts with `Error [code]: `, with the same kind of code.
  `cja_auto_sdr` 3.15.0 and later and `aa_auto_sdr` 1.27.0 and later print
  this form when the credential lookup stops.
- a line that starts with `notice: `. `aa_auto_sdr` 1.26 and earlier print this
  form.

sdr-grader removes control characters and terminal escape sequences from each
line. It prints each distinct line once, cuts a line after 2000 characters, and
prints at most 20 lines. When the generator printed more, a line that starts
with `warning [shell-child-notices]` says how many were not shown. Every other
line of the generator's stderr stays hidden. When the environment sets
`LOG_FORMAT=json`, `cja_auto_sdr` writes its notices and error lines as JSON
records and not as plain lines, so sdr-grader does not show them. sdr-grader
does not change the generator's environment, so unset the variable to see
them. `aa_auto_sdr` prints plain lines in either case.

The generator finds the credential by its own lookup. sdr-grader reads no
credential, and the child generator inherits the environment and the working
folder unchanged. To use one of the generator's credential profiles, add
`--profile NAME` to the `--dataview` or `--rsid` command.

When the generator exits with an error, sdr-grader prints the generator's
notice and error lines, hides the rest of its error output and prints the command that
tests a profile:

```text
error: shell error [child-exit]: cja_auto_sdr returned status 1. The error output of cja_auto_sdr is hidden, except its notice and error lines. To test the credential of a profile, run: cja_auto_sdr --profile-test client-a
```

Run that command. It signs in to Adobe with the profile and reports the result.
When you gave no `--profile`, the command shows `NAME` in place of a profile
name. A generator can also fail for a reason other than the credential, e.g., a
data view ID that does not exist. Run the generator itself to read its full
error.

These `--profile` errors come from sdr-grader, before the generator starts:

- `--profile requires --dataview or --rsid`: you gave `--profile` in a mode that
  starts no generator. Remove the option.
- `--profile is not supported with --trend`: trend mode reads a snapshot folder
  and starts no generator, so it cannot use a profile. Remove the option.
- `invalid profile name [invalid_profile_name]`: the name breaks the profile
  name rule. A name holds letters, digits, dots, underscores and hyphens only.
  It starts with a letter or a digit, and it is 64 characters or fewer. An
  empty name, e.g., `--profile ""`, also gives this error.

## Incomplete export

`warning [export-incomplete]` names the kinds of component that the snapshot does
not hold. Both exporters write this into the snapshot.

- **"could not fetch"**: Adobe did not return them, e.g., because the account may
  not read segments. Check the log of the exporter and export again.
- **"has no"**: the run left them out, e.g., with `--metrics-only`.

A kind that was exported and is empty gives no warning.

Rules that need a missing kind are not assessed. The report lists them with the
reason, and they do not count in the score. A category without any assessed rule
shows 100%, which is not a result.

`warning [nothing-graded]` means that the snapshot holds no components or that no
scoring rule could be assessed. `--fail-below` then fails; see
[Exit codes](CI_INTEGRATION.md#exit-codes).

## Incomplete CJA inventory

For a file or pipeline created directly by `cja_auto_sdr`, use
`--include-all-inventory`. Without it, calculated metrics and segments can be
absent, so their rules are not assessed. The grader then prints
`warning [export-incomplete]`. Regenerate, then grade the new JSON:

```bash
cja_auto_sdr dv_prod_web --include-all-inventory --format json --output snapshot.json
sdr-grader snapshot.json --output grade.html --json grade.json
```

The installed `sdr-grader --dataview dv_prod_web` convenience mode supplies
`--include-all-inventory` automatically. `aa_auto_sdr` includes its component
inventories by default.

## Platform detection

The grader detects CJA or AA from the snapshot's JSON shape. If detection says
the shape is unknown or ambiguous, first confirm the file is the generator's
JSON output rather than an HTML, CSV, truncated download, or shell diagnostic.
You may explicitly select a known shape to diagnose it:

```bash
sdr-grader snapshot.json --platform cja --output grade.html
sdr-grader snapshot.json --platform aa --output grade.html
```

`--platform` does not convert one platform to another and does not make an
invalid or partial snapshot valid. Use the option only when you know which
generator produced the file.

## Mixed-platform and mixed-instance directories

Keep one platform and one Data View or report suite per directory. Ordinary
directory grading selects one candidate and only uses same-platform,
same-instance siblings as history evidence. A trend run must have timestamped
filenames and rejects a mixed-platform or mixed-instance directory.

A portable layout is:

```text
snapshots/
  cja/dv_prod_web/snapshot_2026-07-01.json
  cja/dv_prod_web/snapshot_2026-08-01.json
  aa/prod_us/snapshot_2026-08-01.json
```

Move files with Finder or `mv` on macOS, a file manager or `mv` on Linux, and
File Explorer or `Move-Item` on Windows. Then point `sdr-grader --trend` at a
single leaf directory.

## Generator compatibility warning

`warning [generator-version]` means the snapshot reports a generator version
newer than the newest version tested with this grader release. The warning is
not an authentication error and does not stop grading, but newer snapshot
fields may not be represented. Check the
[sdr-grader changelog](https://github.com/brian-a-au/sdr-grader/blob/main/CHANGELOG.md)
for a newer compatible release. If none exists, retain the warning with the
grade and review the resulting findings before using them as a gate.

Do not silence the warning by editing the snapshot's version field; that would
make its provenance inaccurate.

## Degraded AA fetch warning

`warning [aa-fetch-status]` means aa_auto_sdr recorded in the snapshot's
`fetch_status` that it could not fully fetch a component family. Grading still
runs, and the grade is computed the same way. When the classifications fetch
is degraded, classification tags may be missing from the snapshot, so findings
about untagged dimensions can be overstated. Regenerate the snapshot when the
Adobe API is healthy before you use the grade as a gate.

## Output-path error

HTML and JSON destinations must resolve to different regular files. A symlink,
the same path supplied to both flags, an unwritable parent, a read-only file, or
an invalid platform-specific filename can produce an output-path error.

Use a writable local directory and distinct extensions:

```bash
mkdir -p reports  # macOS or Linux
sdr-grader snapshot.json --output reports/grade.html --json reports/grade.json
```

```powershell
New-Item -ItemType Directory -Force reports | Out-Null  # Windows PowerShell
sdr-grader snapshot.json --output reports\grade.html --json reports\grade.json
```

The grader creates missing parent directories, but it cannot bypass operating
system permissions. Avoid network shares while diagnosing a write failure.
Do not choose an input file as an output destination. This includes a snapshot
inside a snapshot directory or trend directory and a YAML file inside a
`--rubric` directory. The grader rejects these with "collides with an input
path" and exit code 1. On a disk that ignores case, such as the macOS default,
`Snap.json` and `snap.json` are the same file, so that pair is rejected too.

Do not save a `--json` report inside the snapshot directory. The next directory
run reads every `.json` file there as a snapshot and can pick the report.

## Privacy and safe diagnostics

Snapshots and reports can retain production-derived component names, IDs,
configuration fragments, and findings. Keep them local until the exact bytes
have been reviewed. Do not attach a raw snapshot or unreviewed report to a
public issue, chat, or CI artifact.

The current authority for what each output and sharing surface retains is the
[report-sharing privacy matrix](https://github.com/brian-a-au/sdr-grader/blob/main/SECURITY.md#report-sharing-privacy-matrix).
Prefer a synthetic reduction when reporting a defect, and follow that policy
before transferring any production-derived material.

## An unresolved segment reference is not a finding

Under bundled policy 2.1, an explicitly typed calculated-metric-to-segment
reference can remain unresolved but unscored. Read its unverified methodology
diagnostic. The snapshot cannot establish whether it is internal, deleted,
inaccessible, or otherwise unavailable; exclusion does not establish validity.
Missing metric/dimension references and segment-consumer references remain
scored. A mixed finding retains its full rule penalty, so a score increase is
not guaranteed. Existing snapshots need no re-export. See
[Reference grading policy](REFERENCE_GRADING_POLICY.md).
