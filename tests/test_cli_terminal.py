"""No text from a file, a filename or an option may control the terminal."""

from __future__ import annotations

import ast
import inspect
import json
import os
from collections.abc import Callable
from pathlib import Path

import pytest

from sdr_grader.cli import main as cli
from sdr_grader.cli.exit_codes import RUBRIC_VALIDATION_FAILURE, RUNTIME_ERROR, SUCCESS
from sdr_grader.cli.main import main
from sdr_grader.cli.terminal import visible_text

CLEAN = (Path(__file__).parent / "fixtures" / "cja_snapshot_clean.json").read_text(encoding="utf-8")
# A colour code, a line that looks like one of ours, a C1 code and a direction change.
BAD = "\x1b[31m\nwarning [fake]: x\x9b2J\u202e"
SHOWN = "\\x1b[31m\\nwarning [fake]: x\\x9b2J\\u202e"
WRONG_SHAPE = '{"metadata": {}, "metrics": [1], "dimensions": []}'


def _named(value: str) -> str:
    snapshot = json.loads(CLEAN)
    snapshot["metadata"]["Data View ID"] = value
    snapshot["data_view"] = {**(snapshot.get("data_view") or {}), "id": value}
    return json.dumps(snapshot)


def _write(name: str, text: str) -> str:
    Path(name).parent.mkdir(exist_ok=True)
    Path(name).write_text(text, encoding="utf-8")
    return name


def _folder(text: str) -> str:
    _write("d/s_2026-04-01.json", CLEAN)
    _write("d/s_2026-04-02.json", CLEAN)
    _write(f"d/{BAD}_2026-04-03.json", text)
    return "d"


def _run(arguments: list[str], capsys: pytest.CaptureFixture[str]) -> tuple[int, str]:
    if "--output" not in arguments:
        arguments = [*arguments, "--output", "out.html"]
    try:
        code = main(arguments)
    except SystemExit as exc:
        code = int(exc.code or 0)
    captured = capsys.readouterr()
    assert captured.out == ""
    return code, captured.err


def _assert_harmless(err: str) -> None:
    assert SHOWN in err
    assert all(c == "\n" or c.isprintable() for c in err)
    assert not any(line.startswith("warning [fake]") for line in err.splitlines())


@pytest.mark.parametrize(
    ("options", "expected"),
    [
        ([f"no{BAD}.json"], RUNTIME_ERROR),
        (["ok.json", f"--x{BAD}"], RUNTIME_ERROR),
        (["ok.json", "--rubric", f"no{BAD}"], RUNTIME_ERROR),
        (["ok.json", "--suppress-config", f"no{BAD}.yaml"], RUNTIME_ERROR),
        (["ok.json", "--extra-input", f"launch=no{BAD}.json"], RUNTIME_ERROR),
        (["ok.json", "--distribution-data", f"no{BAD}.json"], RUNTIME_ERROR),
        ([f"no{BAD}", "--trend"], RUNTIME_ERROR),
    ],
    ids=["snapshot", "option", "rubric", "suppression", "extra-input", "distribution", "trend"],
)
def test_an_option_cannot_control_the_terminal(tmp_path, monkeypatch, capsys, options, expected):
    monkeypatch.chdir(tmp_path)
    _write("ok.json", CLEAN)
    code, err = _run(options, capsys)
    assert code == expected
    _assert_harmless(err)


@pytest.mark.parametrize("mode", [[], ["--trend"]], ids=["snapshot", "trend"])
def test_a_data_view_id_cannot_control_the_terminal(tmp_path, monkeypatch, capsys, mode):
    monkeypatch.chdir(tmp_path)
    _write("d/s_2026-04-01.json", _named(f"dv{BAD}"))
    _write("d/s_2026-04-02.json", _named(f"dv{BAD}"))
    code, err = _run(["d", *mode], capsys)
    assert code == SUCCESS
    _assert_harmless(err)
    assert err.count("\n") == 1


@pytest.mark.skipif(os.name == "nt", reason="Windows does not allow these names")
@pytest.mark.parametrize(
    ("prepare", "expected"),
    [
        (lambda: [_write(f"bad{BAD}.json", "{")], RUNTIME_ERROR),
        (lambda: [_folder("{")], RUNTIME_ERROR),
        (lambda: [_folder(WRONG_SHAPE)], RUNTIME_ERROR),
        (lambda: [_folder("{"), "--trend"], RUNTIME_ERROR),
        (lambda: [_folder(WRONG_SHAPE), "--trend"], RUNTIME_ERROR),
        (
            lambda: [
                _write("ok.json", CLEAN),
                "--suppress-config",
                _write(f"s{BAD}.yaml", "suppress: 3"),
            ],
            RUBRIC_VALIDATION_FAILURE,
        ),
        (
            lambda: [
                _write("ok.json", CLEAN),
                "--suppress-config",
                _write(f"s{BAD}.yaml", "suppress:\n  - rule: GOV-005\n    reason: x\n"),
            ],
            SUCCESS,
        ),
        (lambda: [_write("ok.json", CLEAN), "--output", f"out{BAD}.html"], SUCCESS),
        (lambda: [_folder(CLEAN), "--trend", "--output", f"out{BAD}.html"], SUCCESS),
    ],
    ids=[
        "file",
        "folder-json",
        "folder-shape",
        "trend-json",
        "trend-shape",
        "suppression",
        "retired-rule",
        "output",
        "trend-output",
    ],
)
def test_a_filename_cannot_control_the_terminal(
    tmp_path, monkeypatch, capsys, prepare: Callable[[], list[str]], expected
):
    monkeypatch.chdir(tmp_path)
    code, err = _run(prepare(), capsys)
    assert code == expected
    _assert_harmless(err)


def test_ordinary_text_stays_as_it_is():
    # \u202f is the space that macOS puts into the names of screenshots.
    text = "C:\\data\\Übersicht 売上\u3000日次 é\u00a0x 3.04\u202fPM 🙂.json"
    assert visible_text(text) == text


def test_every_message_of_the_command_line_goes_through_the_same_function():
    """A new message that calls print() itself would skip the escaping."""
    callers = [
        function.name
        for function in ast.walk(ast.parse(inspect.getsource(cli)))
        if isinstance(function, ast.FunctionDef)
        for node in ast.walk(function)
        if isinstance(node, ast.Call) and getattr(node.func, "id", "") == "print"
    ]
    assert callers == []
