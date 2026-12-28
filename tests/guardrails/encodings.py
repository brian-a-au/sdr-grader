"""Every file that a person hands over is read by the same rules."""

from __future__ import annotations

import importlib
import json
import os
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

from guardrails.cli import MODES, Run, run, workspace
from guardrails.exports import as_text, cja_export

PACK = "strict"


def _pack_text() -> dict[str, bytes]:
    packs = Path(importlib.import_module("sdr_grader.rules.rubric").__file__).parent / "packs"
    return {path.name: path.read_bytes() for path in sorted((packs / PACK).glob("*.yaml"))}


def _snapshot(root: Path, data: bytes, mode: str) -> Run:
    for path in (root / "one.json", *(root / "history").iterdir()):
        path.write_bytes(data)
    argv = [part.format(root=root) for part in MODES[mode]]
    return run(argv, root / "work", data)


def _option(root: Path, data: bytes, flag: str) -> Run:
    path = root / "given"
    path.write_bytes(data)
    value = f"launch={path}" if flag == "--extra-input" else str(path)
    return run([str(root / "one.json"), flag, value], root / "work")


def _rubric(root: Path, data: bytes, name: str) -> Run:
    pack = root / "pack"
    pack.mkdir()
    for file, text in _pack_text().items():
        (pack / file).write_bytes(data if file == name else text)
    return run([str(root / "one.json"), "--rubric", str(pack)], root / "work")


Route = tuple[Callable[[], bytes], Callable[[Path, bytes], Run]]


def _distribution() -> bytes:
    package = Path(importlib.import_module("sdr_grader").__file__).parent
    return (package / "data" / "distribution.json").read_bytes()


ROUTES: dict[str, Route] = {
    "file": (lambda: as_text(cja_export()).encode(), lambda r, d: _snapshot(r, d, "file")),
    "folder": (lambda: as_text(cja_export()).encode(), lambda r, d: _snapshot(r, d, "folder")),
    "trend": (lambda: as_text(cja_export()).encode(), lambda r, d: _snapshot(r, d, "trend")),
    "stdin": (lambda: as_text(cja_export()).encode(), lambda r, d: _snapshot(r, d, "stdin")),
    "extra-input": (lambda: b'{"properties": []}', lambda r, d: _option(r, d, "--extra-input")),
    "distribution": (_distribution, lambda r, d: _option(r, d, "--distribution-data")),
    "suppression": (lambda: b"suppress: []\n", lambda r, d: _option(r, d, "--suppress-config")),
    "rubric-meta": (lambda: _pack_text()["_meta.yaml"], lambda r, d: _rubric(r, d, "_meta.yaml")),
    "rubric-rules": (
        lambda: _pack_text()["naming.yaml"],
        lambda r, d: _rubric(r, d, "naming.yaml"),
    ),
}
WRONG: dict[str, bytes] = {
    "empty": b"",
    "latin-1": '{"name": "Café"}'.encode("latin-1"),
    "a repeated key": b'{"metadata": {}, "metadata": {}}',
    "deep nesting": b"[" * 100_000,
    "a huge number": b'{"x": ' + b"9" * 5_000 + b"}",
    "a list": b"[1, 2]",
    "a number": b"7",
    "cut short": b'{"metadata": {"a": ',
    "a lone surrogate": b'{"metadata": "\\ud800"}',
}
# The grader takes any JSON value as an extra input, and an empty YAML file is no setting.
FINE = {
    ("extra-input", "a list"),
    ("extra-input", "a number"),
    ("suppression", "empty"),
    ("distribution", "a lone surrogate"),
}


def problems(route: str) -> list[str]:
    original, use = ROUTES[route]
    found = []
    for name, data in {"a byte order mark": b"\xef\xbb\xbf" + original(), **WRONG}.items():
        with workspace() as root:
            seen = use(root, data)
        if seen.crashed:
            found.append(f"{route} with {name}: {seen.code}")
        elif name == "a byte order mark":
            if seen.code != 0:
                found.append(f"{route} with {name} is rejected | {seen.out}")
        elif seen.code not in (1, 3) and (route, name) not in FINE:
            found.append(f"{route} with {name} ends with {seen.code}")
        elif seen.code in (1, 3) and not seen.out.strip():
            found.append(f"{route} with {name} says nothing")
    return found


def _python(code: list[str], folder: Path, stdin: bytes, **env: str) -> tuple[int, bytes, bytes]:
    paths = os.pathsep.join(str(Path(p).resolve()) for p in sys.path if p)
    settings = {**os.environ, "PYTHONPATH": paths, "PYTHONUTF8": "0", **env}
    done = subprocess.run(
        [sys.executable, *code],
        cwd=folder,
        input=stdin,
        env=settings,
        capture_output=True,
        timeout=60,
        check=False,
    )
    return done.returncode, done.stdout, done.stderr


def foreign_locale() -> list[str]:
    """A terminal that does not speak UTF-8 changes no name and stops no command."""
    found = []
    export = cja_export()
    export["metadata"]["Data View Name"] = "Café Ünïcode"
    source = as_text(export).encode()
    with workspace() as root:
        work = root / "work"
        code, _, err = _python(
            ["-m", "sdr_grader", "-", "--output", "r.html", "--json", "r.json"],
            work,
            source,
            PYTHONIOENCODING="latin-1",
        )
        if code != 0:
            found.append(f"stdin under latin-1 ends with {code} | {err[-200:]!r}")
        elif "Café Ünïcode" not in (work / "r.html").read_text(encoding="utf-8"):
            found.append("stdin under latin-1 changes a name")
        else:
            report = json.loads((work / "r.json").read_text(encoding="utf-8"))
            report["grade"] = "B\u2212"
            (work / "r.json").write_text(json.dumps(report), encoding="utf-8")
            helper = _helper()
            for command in (["summary"], ["findings"], ["compare", str(work / "r.json")]):
                code, _, err = _python(
                    [str(helper), *command, str(work / "r.json")],
                    work,
                    b"",
                    PYTHONIOENCODING="cp1252:strict",
                )
                if code != 0:
                    last = err.decode("ascii", "replace").strip().splitlines()[-1:]
                    found.append(f"query_grade {command[0]} under cp1252: {last}")
    return found


def _helper() -> Path:
    package = Path(importlib.import_module("sdr_grader").__file__).resolve().parent
    return package.parents[1] / "skills" / "sdr-grader" / "scripts" / "query_grade.py"
