"""Run the command line the way a person or a CI job does, and look at what comes out."""

from __future__ import annotations

import argparse
import contextlib
import importlib
import io
import os
import sys
import tempfile
from collections.abc import Iterator
from pathlib import Path
from typing import NamedTuple

from guardrails.exports import as_text, cja_export

STAMPS = ("2026-04-25", "2026-04-26")


class Run(NamedTuple):
    code: int | str
    out: str
    files: dict[str, str]

    @property
    def crashed(self) -> bool:
        return isinstance(self.code, str)


def run(argv: list[str], folder: Path, stdin: bytes = b"") -> Run:
    """Run the CLI in a folder; a traceback becomes the name of its exception."""
    main = importlib.import_module("sdr_grader.cli.main")
    text = io.StringIO()
    before = Path.cwd()
    old_stdin = sys.stdin
    sys.stdin = io.TextIOWrapper(io.BytesIO(stdin), encoding="utf-8")
    os.chdir(folder)
    code: int | str
    try:
        with contextlib.redirect_stdout(text), contextlib.redirect_stderr(text):
            try:
                code = main.main(argv)
            except SystemExit as exc:
                code = exc.code if isinstance(exc.code, int) else 0
            except Exception as exc:
                code = type(exc).__name__
    finally:
        sys.stdin = old_stdin
        os.chdir(before)
    made = {
        path.name: path.read_bytes().decode("utf-8", "replace")
        for path in sorted(folder.iterdir())
        if path.suffix in {".html", ".json"} and os.path.isfile(path)
    }
    return Run(code, text.getvalue(), made)


@contextlib.contextmanager
def workspace() -> Iterator[Path]:
    """A folder with one snapshot, a folder of snapshots, and an empty place to work in."""
    with tempfile.TemporaryDirectory() as name:
        root = Path(name).resolve()
        (root / "work").mkdir()
        (root / "history").mkdir()
        snapshot = as_text(cja_export())
        (root / "one.json").write_text(snapshot, encoding="utf-8")
        for stamp in STAMPS:
            # Each file has its own title, so a report shows which one was graded.
            text = snapshot.replace('"Web"', f'"Web {stamp}"')
            (root / "history" / f"dv_{stamp}.json").write_text(text, encoding="utf-8")
        yield root


# ---------------------------------------------------------------------------
# Options: honored or rejected, in every mode
# ---------------------------------------------------------------------------

# A value that must change something: the files, the messages or the exit code.
# An option that the parser has and this table lacks is a problem of its own.
VALUES: dict[str, list[str]] = {
    "dataview": ["dv_other"],
    "rsid": ["other"],
    "profile": ["client-a"],
    "at": ["2026-04-25T23:00:00"],
    "trend": [],
    "rubric": ["{root}/no-such-pack"],
    "pack": ["ai-readiness"],
    "color_pack": ["OMTR"],
    "platform": ["aa"],
    "output": ["other.html"],
    "json_output": ["other.json"],
    "suppress_config": ["{root}/no-such-file.yaml"],
    "distribution_data": ["bundled"],
    "extra_input": ["launch={root}/no-such-file.json"],
    "fail_below": ["A"],
    "quiet": [],
}
MODES = {
    "file": ["{root}/one.json"],
    "folder": ["{root}/history"],
    "trend": ["{root}/history", "--trend"],
    "stdin": ["-"],
}
# An option that rightly changes nothing in a mode.
NO_EFFECT = {("trend", "trend")}


def _options() -> Iterator[tuple[str, str, argparse.Action]]:
    parser = importlib.import_module("sdr_grader.cli.main")._build_parser()
    for action in parser._actions:
        if action.option_strings and action.dest not in {"help", "version"}:
            yield action.dest, action.option_strings[-1], action


def _run_mode(mode: str, extra: list[str], *, poor: bool = False) -> Run:
    with workspace() as root:
        if poor:
            # Nothing in this one has a description, so it fails --fail-below.
            export = cja_export()
            for name in ("metrics", "dimensions"):
                export[name] = [{**row, "description": "-"} for row in export[name]]
            for path in (root / "one.json", *(root / "history").iterdir()):
                export["metadata"]["Data View Name"] = f"Web {path.stem}"
                path.write_text(as_text(export), encoding="utf-8")
        argv = [part.format(root=root) for part in (*MODES[mode], *extra)]
        stdin = (root / "one.json").read_bytes() if mode == "stdin" else b""
        seen = run(argv, root / "work", stdin)
        return Run(
            seen.code,
            seen.out.replace(str(root), "ROOT"),
            {name: text.replace(str(root), "ROOT") for name, text in seen.files.items()},
        )


def ignored_options(mode: str) -> list[str]:
    """Every option of the parser changes the run or stops it."""
    plain = _run_mode(mode, [], poor=True)
    found = [f"{mode}: a plain run gives {plain.code} | {plain.out}"] if plain.code != 0 else []
    for dest, flag, _action in _options():
        if dest not in VALUES:
            found.append(f"{flag} has no entry in guardrails.cli.VALUES")
        elif (mode, dest) not in NO_EFFECT:
            seen = _run_mode(mode, [flag, *VALUES[dest]], poor=True)
            if seen.crashed:
                found.append(f"{mode} {flag}: {seen.code}")
            elif seen == plain:
                found.append(f"{mode} {flag} is ignored")
    return found


def careless_options(mode: str) -> list[str]:
    """An empty or wrong value stops the run, and not with the code of a low grade."""
    found = []
    for dest, flag, action in _options():
        if action.nargs == 0:
            continue
        wrong = [] if dest in {"output", "json_output"} else ["=no such value"]
        if dest in {"dataview", "rsid"}:
            wrong = ["=--help"]
        for value in ("=", *wrong):
            seen = _run_mode(mode, [f"{flag}{value}"])
            if seen.code in (0, 2) or seen.crashed:
                found.append(f"{mode} {flag}{value} ends with {seen.code}")
    seen = _run_mode(mode, ["--no-such-option"])
    if seen.code != 1:
        found.append(f"{mode} --no-such-option ends with {seen.code}")
    return found


# ---------------------------------------------------------------------------
# Output: never over an input
# ---------------------------------------------------------------------------


def overwritten_inputs() -> list[str]:
    """No output option can replace a file that the same run reads."""
    packs = Path(importlib.import_module("sdr_grader.rules.rubric").__file__).parent / "packs"
    found = []
    for mode, flag in (
        (mode, flag) for mode in ("file", "folder", "trend") for flag in ("--output", "--json")
    ):
        if (mode, flag) == ("trend", "--json"):
            continue
        with workspace() as root:
            pack = root / "pack"
            pack.mkdir()
            for path in (packs / "strict").glob("*.yaml"):
                (pack / path.name).write_bytes(path.read_bytes())
            config = root / "config.yaml"
            config.write_text("suppress: []\n", encoding="utf-8")
            extra = ["--rubric", str(pack), "--suppress-config", str(config)]
            if mode != "trend":
                (root / "launch.json").write_text("{}", encoding="utf-8")
                extra += ["--extra-input", f"launch={root / 'launch.json'}"]
            inputs = [p for p in sorted(root.rglob("*")) if p.is_file()]
            if mode == "file":
                inputs = [p for p in inputs if p.parent.name != "history"]
            else:
                inputs = [p for p in inputs if p.name != "one.json"]
            for target in inputs:
                before = target.read_bytes()
                argv = [part.format(root=root) for part in MODES[mode]]
                for spelling in {target, *_other_spellings(target)}:
                    seen = run([*argv, *extra, flag, str(spelling)], root / "work")
                    if target.read_bytes() != before:
                        way = "" if spelling == target else " under another name"
                        found.append(f"{mode} {flag} replaces {target.relative_to(root)}{way}")
                        target.write_bytes(before)
                    elif seen.crashed:
                        found.append(f"{mode} {flag}={target.name}: {seen.code}")
        with workspace() as root:
            argv = [part.format(root=root) for part in MODES["file"]]
            seen = run([*argv, "--output", "a.out", "--json", "./a.out"], root / "work")
            if seen.code == 0:
                found.append("--output and --json write one file")
    return sorted(set(found))


def _other_spellings(target: Path) -> Iterator[Path]:
    yield target.parent / "." / ".." / target.parent.name / target.name
    # A disk that ignores case has a second name for each file.
    if (target.parent / target.name.upper()).exists():
        yield target.parent / target.name.upper()


def same_name_outputs() -> list[str]:
    """Two outputs that differ only in case are one file on many disks."""
    with workspace() as root:
        source = str(root / "one.json")
        seen = run([source, "--output", "Report.x", "--json", "report.x"], root / "work")
        made = len(list((root / "work").iterdir()))
        return [f"one of two reports is lost | {seen.out}"] if seen.code == 0 and made < 2 else []


# ---------------------------------------------------------------------------
# Terminal
# ---------------------------------------------------------------------------


def terminal_controls() -> list[str]:
    """No text of a person or an export can control the terminal."""
    evil = "\x1b[31m\x07"
    found = []
    with workspace() as root:
        source = str(root / "one.json")
        runs = {"a missing file": [f"{evil}.json"], "an unknown option": [source, f"--{evil}"]}
        for dest, flag, action in _options():
            if action.nargs != 0:
                runs[flag] = [source, f"{flag}={evil}"]
                runs[f"{flag} alone"] = [f"{flag}={evil}"]
        for name, argv in runs.items():
            seen = run(argv, root / "work")
            if "\x1b" in seen.out or "\x07" in seen.out:
                found.append(f"{name} writes a control character to the terminal")
        named = root / "history" / f"note{evil}.json"
        named.write_text("{}", encoding="utf-8")
        for mode in ("folder", "trend"):
            argv = [part.format(root=root) for part in MODES[mode]]
            if "\x1b" in run(argv, root / "work").out:
                found.append(f"a file name in {mode} mode controls the terminal")
    return found


# ---------------------------------------------------------------------------
# Trend and folder agree
# ---------------------------------------------------------------------------


def trend_agrees() -> list[str]:
    """The last point of a trend has the grade that the folder has."""
    found = []
    for name in ("two files", "a link to the only file"):
        with workspace() as root:
            first, second = sorted((root / "history").iterdir())
            if name != "two files":
                second.unlink()
                second.symlink_to(first)
            code = {}
            for mode in ("folder", "trend"):
                argv = [part.format(root=root) for part in MODES[mode]]
                seen = run(argv, root / "work")
                words = seen.out.split("grade ")[-1].split(" for ")[0]
                code[mode] = words
            if code["folder"] != code["trend"]:
                found.append(f"{name}: folder says {code['folder']}, trend says {code['trend']}")
    return found
