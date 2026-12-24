"""Command-line entry point.

All four input modes land here: snapshot file, snapshot
directory, shell-out to cja_auto_sdr / aa_auto_sdr, and stdin. Exit
codes mirror cja_auto_sdr.
"""

from __future__ import annotations

import argparse
import contextlib
import sys
from pathlib import Path
from typing import NoReturn

from sdr_grader import __version__
from sdr_grader.cli.exit_codes import (
    GRADE_BELOW_THRESHOLD,
    RUBRIC_VALIDATION_FAILURE,
    RUNTIME_ERROR,
    SUCCESS,
)
from sdr_grader.cli.output import (
    OutputPathError,
    OutputPublishError,
    portable_leaf,
    publish_text_artifacts,
    validate_output_paths,
)
from sdr_grader.core.exceptions import (
    InvalidSnapshotError,
    RubricValidationError,
    UnknownPlatformError,
)
from sdr_grader.core.grader import grade
from sdr_grader.core.interrupts import interrupt_on_termination
from sdr_grader.core.structure_limits import validate_snapshot_structure
from sdr_grader.input.adapt import InputWarning, input_warnings
from sdr_grader.input.adapt import adapt_snapshot as _adapt_snapshot
from sdr_grader.input.json_io import DuplicateJSONKeyError, unique_object
from sdr_grader.input.loader import STDIN_TOKEN, list_snapshot_candidates, load_snapshot
from sdr_grader.input.shell_out import require_profile_name, shell_aa, shell_cja
from sdr_grader.render import cap_component_items, render
from sdr_grader.render.color_packs import COLOR_PACK_CODES
from sdr_grader.rules.rubric import load_rubric
from sdr_grader.rules.suppression import (
    DEFAULT_SUPPRESSION_FILENAME,
    load_suppression,
    retired_entries,
)

BUNDLED_PACKS_DIR = Path(__file__).resolve().parent.parent / "rules" / "packs"


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    for flag, value in _string_option_values(args):
        if value == "":
            print(f"error: {flag} requires a non-empty value", file=sys.stderr)
            return RUNTIME_ERROR
    if args.profile is not None:
        # --profile is a generator option. Reject it before any other work in
        # a mode that starts no generator, and check the name before a child
        # can receive it.
        try:
            if not (args.dataview or args.rsid):
                raise InvalidSnapshotError("--profile requires --dataview or --rsid")
            if args.trend:
                # Trend mode reads a snapshot folder and starts no generator,
                # even beside --dataview or --rsid.
                raise InvalidSnapshotError("--profile is not supported with --trend")
            require_profile_name(args.profile)
        except InvalidSnapshotError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return RUNTIME_ERROR

    rubric_dir = _resolve_rubric_dir(args)
    if rubric_dir is None:
        return RUNTIME_ERROR
    try:
        rubric = load_rubric(rubric_dir)
    except RubricValidationError as exc:
        print(f"rubric error: {exc}", file=sys.stderr)
        return RUBRIC_VALIDATION_FAILURE

    if args.suppress_config:
        suppression_path = Path(args.suppress_config)
        if not suppression_path.exists():
            print(
                f"error: suppression config not found: {suppression_path}",
                file=sys.stderr,
            )
            return RUNTIME_ERROR
    else:
        suppression_path = Path(DEFAULT_SUPPRESSION_FILENAME)
    try:
        suppression = load_suppression(suppression_path)
    except RubricValidationError as exc:
        print(f"rubric error: {exc}", file=sys.stderr)
        return RUBRIC_VALIDATION_FAILURE

    for rule_id in retired_entries(rubric, suppression):
        print(
            f"warning [retired-rule]: {rule_id} is no longer in the bundled packs and has "
            f"no effect in {suppression_path.name}; remove it there",
            file=sys.stderr,
        )

    # Check the label before any work, so a wrong one leaves no report behind.
    min_pct = None
    if args.fail_below:
        min_pct = _grade_to_min_pct(args.fail_below, rubric)
        if min_pct is None:
            print(
                f"error: --fail-below value {args.fail_below!r} not found in rubric grade scale.",
                file=sys.stderr,
            )
            return RUNTIME_ERROR

    if args.trend:
        ignored = [
            flag
            for flag, value in (
                ("--json", args.json_output),
                ("--extra-input", args.extra_input),
                ("--distribution-data", args.distribution_data),
                ("--at", args.at),
                ("--dataview", args.dataview),
                ("--rsid", args.rsid),
            )
            if value
        ]
        if ignored:
            print(
                f"error: {', '.join(ignored)} not supported with --trend",
                file=sys.stderr,
            )
            return RUNTIME_ERROR
        return _run_trend(
            args,
            rubric,
            suppression,
            rubric_dir,
            suppression_path,
            min_pct,
        )

    live = bool(args.dataview or args.rsid)
    try:
        with interrupt_on_termination() if live else contextlib.nullcontext():
            snapshot, source = _load_snapshot_for_args(args)
    except InvalidSnapshotError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return RUNTIME_ERROR
    except KeyboardInterrupt:
        if not live:
            raise
        print("error: live export interrupted; no report written", file=sys.stderr)
        return RUNTIME_ERROR

    # In a folder the grader chose the file, so an error about it has to name it.
    chosen = f"{source}: " if args.snapshot and Path(args.snapshot).is_dir() else ""
    try:
        impl = _adapt_snapshot(snapshot, source=source, platform_override=args.platform)
    except (InvalidSnapshotError, UnknownPlatformError) as exc:
        print(f"error: {chosen}{exc}", file=sys.stderr)
        return RUNTIME_ERROR
    _emit_generator_version_warning(
        impl.platform,
        impl.adapter_version,
    )

    if args.snapshot and Path(args.snapshot).is_dir():
        from sdr_grader.input.history import matching_snapshot_sibling_exists

        impl.history_present = matching_snapshot_sibling_exists(
            Path(args.snapshot),
            selected_source=Path(source),
            selected=impl,
            platform_override=args.platform,
        )

    try:
        _attach_extra_inputs(impl, args.extra_input)
    except InvalidSnapshotError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return RUNTIME_ERROR

    try:
        report = grade(impl, rubric, suppression=suppression)
    except InvalidSnapshotError as exc:
        # An error about an --extra-input starts with its name.
        about_input = str(exc).startswith(tuple(f"{key}:" for key in impl.supplementary_data))
        print(f"error: {'' if about_input else chosen}{exc}", file=sys.stderr)
        return RUNTIME_ERROR
    except RubricValidationError as exc:
        print(f"rubric error: {exc}", file=sys.stderr)
        return RUBRIC_VALIDATION_FAILURE
    # These are about the grade, so they wait until there is one.
    _emit_input_warnings(input_warnings(impl))
    report = _maybe_attach_distribution(report, args)
    if report is None:
        return RUNTIME_ERROR
    output_path = Path(args.output) if args.output else _default_output_path(report)
    json_path = Path(args.json_output) if args.json_output else None
    destinations = [output_path, *([json_path] if json_path is not None else [])]
    read_paths = _read_paths_for_args(args, rubric_dir, suppression_path)

    try:
        validate_output_paths(destinations, read_paths=read_paths)
    except OutputPathError as exc:
        print(f"error: could not publish report outputs: {exc}", file=sys.stderr)
        return RUNTIME_ERROR

    try:
        # HTML gets the display-capped copy; JSON serializes the full report.
        # Both artifacts are fully rendered before either reaches a final path.
        html = render(cap_component_items(report), color_pack=args.color_pack)
        artifacts = {output_path: html}
        if json_path is not None:
            import json as _json

            from sdr_grader.render.json_output import report_to_dict

            artifacts[json_path] = (
                _json.dumps(report_to_dict(report), indent=2, ensure_ascii=False) + "\n"
            )
    except Exception:
        print("error: could not prepare report outputs", file=sys.stderr)
        return RUNTIME_ERROR

    try:
        publish_text_artifacts(artifacts, read_paths=read_paths)
    except (OutputPathError, OutputPublishError) as exc:
        print(f"error: could not publish report outputs: {exc}", file=sys.stderr)
        return RUNTIME_ERROR

    if not args.quiet:
        print(
            f"Wrote {output_path}: grade {report.grade} "
            f"({report.overall_pct}%) for {impl.instance_id}",
            file=sys.stderr,
        )
    _warn_when_nothing_was_graded(report, gated=min_pct is not None)

    if min_pct is not None:
        return _check_threshold(report, min_pct)
    return SUCCESS


# ---------------------------------------------------------------------------
# Argument parsing
# ---------------------------------------------------------------------------


class _Parser(argparse.ArgumentParser):
    """argparse exits with 2, which here means a grade below --fail-below."""

    def error(self, message: str) -> NoReturn:
        self.print_usage(sys.stderr)
        self.exit(RUNTIME_ERROR, f"{self.prog}: error: {message}\n")


def _build_parser() -> argparse.ArgumentParser:
    parser = _Parser(
        prog="sdr-grader",
        description=(
            "Deterministic, rule-based linter for Adobe CJA and AA implementations. "
            "Reads a cja_auto_sdr / aa_auto_sdr JSON snapshot and emits an HTML "
            "report card."
        ),
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"%(prog)s {__version__}",
    )
    parser.add_argument(
        "snapshot",
        nargs="?",
        help=(
            "Path to a snapshot JSON file or directory; '-' for stdin. "
            "Omit when using --dataview or --rsid."
        ),
    )
    parser.add_argument(
        "--dataview",
        help="Shell out to cja_auto_sdr against the given Data View ID (Mode 3).",
    )
    parser.add_argument(
        "--rsid",
        help="Shell out to aa_auto_sdr against the given Report Suite ID (Mode 3).",
    )
    parser.add_argument(
        "--profile",
        metavar="NAME",
        help=(
            "Used with --dataview or --rsid: pass this credential profile name "
            "to the generator as --profile NAME. sdr-grader reads no credential "
            "itself."
        ),
    )
    parser.add_argument(
        "--at",
        help=(
            "Used with a snapshot directory: pick the snapshot closest to "
            "(but not after) this ISO-8601 timestamp."
        ),
    )
    parser.add_argument(
        "--trend",
        action="store_true",
        help=(
            "Used with a snapshot directory: grade every dated snapshot and "
            "render a trend report instead of grading a single snapshot."
        ),
    )
    parser.add_argument(
        "--rubric",
        help="Path to a rubric pack directory. Overrides --pack if both are set.",
    )
    parser.add_argument(
        "--pack",
        default="strict",
        help="Name of a bundled rubric pack. Default: strict.",
    )
    parser.add_argument(
        "--color-pack",
        choices=COLOR_PACK_CODES,
        default="default",
        help="Color pack for generated HTML. Default: default.",
    )
    parser.add_argument(
        "--platform",
        choices=["cja", "aa"],
        help="Override platform auto-detection.",
    )
    parser.add_argument(
        "--output",
        help=(
            "HTML output path. Default: ./grade-{report.id}.html "
            "(e.g. grade-SDR-2026-0520-DV-PROD-WEB.html)."
        ),
    )
    parser.add_argument(
        "--json",
        dest="json_output",
        help="Also emit a machine-readable JSON representation to PATH.",
    )
    parser.add_argument(
        "--suppress-config",
        help=("Path to a project-level suppression YAML. Default: ./.sdr-grader.yaml if present."),
    )
    parser.add_argument(
        "--distribution-data",
        help=(
            "Path to a distribution data JSON (percentile reference for the "
            "report's distribution charts). Use 'bundled' for the packaged "
            "default; omit to skip the distribution section."
        ),
    )
    parser.add_argument(
        "--extra-input",
        action="append",
        default=[],
        help=(
            "Attach a supplementary JSON input under the given key. Format: "
            "KEY=PATH. Repeat to attach multiple "
            "(--extra-input launch=launch.json --extra-input workspace=ws.json). "
            "Available to rules via Implementation.supplementary_data[KEY]."
        ),
    )
    parser.add_argument(
        "--fail-below",
        help="Exit code 2 if the overall grade falls below this letter (e.g. 'B-').",
    )
    parser.add_argument(
        "--quiet",
        action="store_true",
        help="Suppress informational stderr output.",
    )
    return parser


# ---------------------------------------------------------------------------
# Supplementary inputs
# ---------------------------------------------------------------------------


def _attach_extra_inputs(impl, raw_specs: list[str]) -> None:
    """Parse --extra-input KEY=PATH specs and merge into supplementary_data."""
    if not raw_specs:
        return
    import json as _json

    for spec in raw_specs:
        if "=" not in spec:
            raise InvalidSnapshotError(f"--extra-input expected KEY=PATH, got {spec!r}")
        key, _, path_str = spec.partition("=")
        key = key.strip()
        if not key:
            raise InvalidSnapshotError(f"--extra-input has empty KEY in {spec!r}")
        path = Path(path_str.strip())
        if not path.is_file():
            raise InvalidSnapshotError(f"--extra-input {key}: file not found at {path}")
        try:
            text = path.read_text(encoding="utf-8-sig")
        except UnicodeError:
            raise InvalidSnapshotError("--extra-input is not valid UTF-8") from None
        except OSError as exc:
            raise InvalidSnapshotError(
                f"--extra-input {key}: could not read {path}: {exc}"
            ) from exc
        try:
            payload = _json.loads(text, object_pairs_hook=unique_object)
        except DuplicateJSONKeyError:
            raise InvalidSnapshotError(
                "--extra-input JSON contains duplicate object keys"
            ) from None
        except _json.JSONDecodeError as exc:
            raise InvalidSnapshotError(f"--extra-input {key}: not valid JSON: {exc}") from exc
        except (ValueError, RecursionError):
            raise InvalidSnapshotError("--extra-input JSON exceeds parsing limits") from None
        validate_snapshot_structure(payload, label=f"--extra-input {key}")
        if key in impl.supplementary_data:
            raise InvalidSnapshotError(f"--extra-input {key}: duplicate key (already attached)")
        impl.supplementary_data[key] = payload


# ---------------------------------------------------------------------------
# Distribution context
# ---------------------------------------------------------------------------


def _maybe_attach_distribution(report, args):
    """If --distribution-data was supplied, attach a Distribution block."""
    if not args.distribution_data:
        return report
    from dataclasses import replace as _replace

    from sdr_grader.core.exceptions import InvalidSnapshotError as _ISE
    from sdr_grader.render.distribution import (
        BUNDLED_PATH,
        build_distribution,
        load_distribution_data,
    )

    path = None if args.distribution_data == "bundled" else args.distribution_data
    try:
        data = load_distribution_data(path or BUNDLED_PATH)
    except _ISE as exc:
        print(f"error: {exc}", file=sys.stderr)
        return None
    return _replace(report, distribution=build_distribution(report, data))


# ---------------------------------------------------------------------------
# Trend mode
# ---------------------------------------------------------------------------


def _run_trend(args, rubric, suppression, rubric_dir, suppression_path, min_pct) -> int:
    """Drive the trend pipeline. Requires snapshot to be a directory path."""
    from sdr_grader.core.exceptions import InvalidSnapshotError as _ISE
    from sdr_grader.trend import build_trend_report, render_trend

    if not args.snapshot:
        print("error: --trend requires a snapshot directory path", file=sys.stderr)
        return RUNTIME_ERROR
    directory = Path(args.snapshot)
    if not directory.is_dir():
        print(
            f"error: --trend requires a directory; {directory} is not one",
            file=sys.stderr,
        )
        return RUNTIME_ERROR
    try:
        trend = build_trend_report(
            directory,
            rubric,
            suppression=suppression,
            platform_override=args.platform,
        )
    except RubricValidationError as exc:
        print(f"rubric error: {exc}", file=sys.stderr)
        return RUBRIC_VALIDATION_FAILURE
    except (_ISE, UnknownPlatformError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return RUNTIME_ERROR

    warned_generators: set[tuple[str, str]] = set()
    for point in trend.points:
        adapter = point.report.adapter
        key = (adapter.platform.lower(), adapter.version)
        if key in warned_generators:
            continue
        warned_generators.add(key)
        _emit_generator_version_warning(*key)
    _warn_about_skipped_files(trend.skipped_files)
    _emit_input_warnings(
        list(dict.fromkeys(warning for point in trend.points for warning in point.input_warnings))
    )

    output_path = Path(args.output) if args.output else _default_trend_output_path(trend)
    read_paths = _read_paths_for_args(args, rubric_dir, suppression_path)
    try:
        validate_output_paths([output_path], read_paths=read_paths)
    except OutputPathError as exc:
        print(f"error: could not publish trend output: {exc}", file=sys.stderr)
        return RUNTIME_ERROR

    try:
        html = render_trend(trend, color_pack=args.color_pack)
    except Exception:
        print("error: could not prepare trend output", file=sys.stderr)
        return RUNTIME_ERROR

    try:
        publish_text_artifacts({output_path: html}, read_paths=read_paths)
    except (OutputPathError, OutputPublishError) as exc:
        print(f"error: could not publish trend output: {exc}", file=sys.stderr)
        return RUNTIME_ERROR

    if not args.quiet:
        latest = trend.latest.report
        print(
            f"Wrote {output_path}: trend over {len(trend.points)} snapshots, "
            f"latest grade {latest.grade} ({latest.overall_pct}%) for "
            f"{trend.instance_id}",
            file=sys.stderr,
        )
    _warn_when_nothing_was_graded(trend.latest.report, gated=min_pct is not None)
    if min_pct is not None:
        return _check_threshold(trend.latest.report, min_pct)
    return SUCCESS


# ---------------------------------------------------------------------------
# Input-mode dispatch
# ---------------------------------------------------------------------------


def _load_snapshot_for_args(args) -> tuple[dict, str]:
    """Pick the right input mode from CLI args and return (snapshot, source)."""
    explicit_modes = sum(1 for v in (args.snapshot, args.dataview, args.rsid) if v)
    if explicit_modes == 0:
        raise InvalidSnapshotError(
            "no input specified; pass a snapshot path, '-' for stdin, "
            "or --dataview / --rsid to shell out."
        )
    if explicit_modes > 1:
        raise InvalidSnapshotError(
            "multiple input modes specified; pick one of snapshot / --dataview / --rsid."
        )
    if args.at is not None and (
        args.dataview
        or args.rsid
        or args.snapshot == STDIN_TOKEN
        or (Path(args.snapshot).exists() and not Path(args.snapshot).is_dir())
    ):
        raise InvalidSnapshotError("--at requires a snapshot directory")
    # Without --profile the generator call is the same as before the option
    # existed.
    profile_options = {} if args.profile is None else {"profile": args.profile}
    if args.dataview:
        return shell_cja(args.dataview, **profile_options)
    if args.rsid:
        return shell_aa(args.rsid, **profile_options)
    # Mode 1, 2, or 4 — handled by the loader.
    if args.snapshot != STDIN_TOKEN and not Path(args.snapshot).exists():
        # Preserve the historical "snapshot file not found" message for the
        # explicit-file failure mode.
        raise InvalidSnapshotError(f"snapshot file not found: {args.snapshot}")
    return load_snapshot(args.snapshot, at=args.at)


# ---------------------------------------------------------------------------
# Rubric resolution
# ---------------------------------------------------------------------------


def _resolve_rubric_dir(args) -> Path | None:
    if args.rubric:
        path = Path(args.rubric)
        if not path.is_dir():
            print(f"error: rubric directory not found: {path}", file=sys.stderr)
            return None
        return path
    # --pack takes a pack name, never a path: match it exactly against the
    # bundled pack directories so "../x", "strict/" or a case variant on a
    # case-insensitive filesystem cannot select another directory.
    names = _bundled_pack_names()
    if args.pack not in names:
        print(
            f"error: bundled pack {args.pack!r} not found; choose one of: "
            f"{', '.join(names)}, or pass --rubric PATH to use a custom pack.",
            file=sys.stderr,
        )
        return None
    return BUNDLED_PACKS_DIR / args.pack


def _bundled_pack_names() -> list[str]:
    return sorted(
        entry.name
        for entry in BUNDLED_PACKS_DIR.iterdir()
        if entry.is_dir() and (entry / "_meta.yaml").is_file()
    )


# ---------------------------------------------------------------------------
# Output and threshold
# ---------------------------------------------------------------------------


def _default_output_path(report) -> Path:
    # report.id is `SDR-{YYYY-MMDD}-{INSTANCE-TOKEN}` (see core/grader.py
    # _report_id) — already sanitized for filesystem use and keyed by
    # instance, so batch runs across many instances don't collide on
    # filename. Same-instance re-runs on the same day overwrite, which
    # mirrors --trend's `trend-{instance}-{YYYYMMDD}.html` convention.
    return Path(portable_leaf("grade-", report.id, ".html"))


def _default_trend_output_path(trend) -> Path:
    identity = f"{trend.instance_id}-{trend.latest.timestamp:%Y%m%d}"
    return Path(portable_leaf("trend-", identity, ".html"))


def _string_option_values(args) -> list[tuple[str, str | None]]:
    """Options whose empty value would otherwise be dropped as if unset."""
    return [
        ("--dataview", args.dataview),
        ("--rsid", args.rsid),
        # An empty --profile is not listed. main() checks it as a profile
        # name and reports it with the code invalid_profile_name.
        ("--at", args.at),
        ("--rubric", args.rubric),
        ("--pack", args.pack),
        ("--output", args.output),
        ("--json", args.json_output),
        ("--suppress-config", args.suppress_config),
        ("--distribution-data", args.distribution_data),
        ("--fail-below", args.fail_below),
    ]


def _read_paths_for_args(args, rubric_dir: Path, suppression_path: Path) -> list[Path]:
    paths = [Path(rubric_dir), Path(suppression_path)]
    # Protect the files read from inside input directories, not only the
    # directories themselves: the rubric pack's YAML files and every snapshot
    # candidate a directory or trend run may read.
    paths.extend(sorted(Path(rubric_dir).glob("*.yaml")))
    if args.snapshot and args.snapshot != STDIN_TOKEN:
        snapshot_path = Path(args.snapshot)
        paths.append(snapshot_path)
        if snapshot_path.is_dir():
            paths.extend(list_snapshot_candidates(snapshot_path))
    for spec in args.extra_input:
        if "=" in spec:
            _key, _separator, path = spec.partition("=")
            paths.append(Path(path.strip()))
    if args.distribution_data and args.distribution_data != "bundled":
        paths.append(Path(args.distribution_data))
    return paths


def _warn_when_nothing_was_graded(report, *, gated: bool) -> None:
    if not report.nothing_graded:
        return
    reason = (
        "no scoring rule was assessed"
        if report.components_evaluated
        else "the snapshot holds no components"
    )
    print(
        f"warning [nothing-graded]: {reason}, so the grade says nothing about this "
        f"implementation{'; --fail-below fails' if gated else ''}",
        file=sys.stderr,
    )


def _check_threshold(report, min_pct: float) -> int:
    if report.nothing_graded or report.overall_pct < min_pct:
        return GRADE_BELOW_THRESHOLD
    return SUCCESS


def _grade_to_min_pct(grade_label: str, rubric) -> float | None:
    """Look up the minimum score required to earn the given letter grade.

    ``-`` and ``−`` are the same character here, in the option and in the pack.
    """
    wanted = grade_label.strip().replace("-", "−")
    for band in rubric.grade_scale:
        if band.grade.strip().replace("-", "−") == wanted:
            return band.min_score
    return None


def _warn_about_skipped_files(names: tuple[str, ...]) -> None:
    if not names:
        return
    # A filename can hold control characters, which must not reach the terminal.
    shown = [
        "".join(c if c.isprintable() else repr(c)[1:-1] for c in name) for name in names[:5]
    ]
    more = f" and {len(names) - 5} more" if len(names) > 5 else ""
    verb, are = ("has", "is") if len(names) == 1 else ("have", "are")
    print(
        f"warning [trend-skipped-files]: {len(names)} file{'' if len(names) == 1 else 's'} {verb} "
        f"no date such as 2026-04-25 in the name and {are} not in the trend: "
        f"{', '.join(shown)}{more}",
        file=sys.stderr,
    )


def _emit_input_warnings(warnings: list[InputWarning]) -> None:
    for warning in warnings:
        print(f"warning [{warning.code}]: {warning.text}", file=sys.stderr)


def _emit_generator_version_warning(
    platform: str,
    adapter_version: str,
) -> None:
    warning = None
    if platform.lower() == "cja":
        from sdr_grader.adapters.cja import generator_version_warning

        warning = generator_version_warning(adapter_version)
    elif platform.lower() == "aa":
        from sdr_grader.adapters.aa import generator_version_warning

        warning = generator_version_warning(adapter_version)
    if warning is not None:
        print(
            f"warning [generator-version]: {warning}",
            file=sys.stderr,
        )
