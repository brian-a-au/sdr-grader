#!/usr/bin/env python3
"""Prove that the checks catch the past bugs that tests/guardrails/history.yaml lists.

For each bug this exports two versions of the repository: the commit before the
fix, and the fix. A check catches the bug when it reports something on the first
one that it no longer reports on the second one. The checks are always those of the
working copy, so a change that makes one of them blind shows up here.

Needs the whole Git history. Usage: uv run python scripts/backtest_guardrails.py [FIX ...]
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import tarfile
import tempfile
import tomllib
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "tests"), str(ROOT / "scripts")]

import check_contracts  # noqa: E402

from guardrails import workflows  # noqa: E402
from guardrails.history import RULES, SHARE, Bug, entries, left_out  # noqa: E402

WORKFLOW_RULES = {rule.__name__: rule for rule in workflows.RULES}
# Runs guards against the package that PYTHONPATH names. Its own output is dropped.
_RUNNER = """
import contextlib, io, json, os, signal, sys
import sdr_grader
from guardrails.registry import guards
assert sdr_grader.__file__.startswith(os.environ["TREE"]), sdr_grader.__file__
known, found = guards(), {}
for name in sys.argv[1:]:
    signal.alarm(120)
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        found[name] = known[name]()
    signal.alarm(0)
os.write(1, json.dumps(found).encode())
"""


def _export(commit: str, folder: Path) -> Path:
    tree = folder / commit.replace("^", "-before")
    data = subprocess.run(
        ["git", "archive", commit], cwd=ROOT, capture_output=True, check=True, timeout=60
    ).stdout
    with tarfile.open(fileobj=BytesIO(data)) as archive:
        archive.extractall(tree, filter="data")
    return tree


def _stable(problem: str) -> str:
    """Drop what differs between two runs: temporary paths, line numbers and details."""
    problem = re.sub(r"\S*/tmp\w+", "TMP", problem.split(" | ")[0])
    return re.sub(r":\d+(:\d+)?:", ":", problem)


def _guards(tree: Path, names: list[str]) -> dict[str, list[str]]:
    env = {
        **os.environ,
        "PYTHONPATH": os.pathsep.join([str(tree / "src"), str(ROOT / "tests")]),
        "PYTHONDONTWRITEBYTECODE": "1",
        "TREE": str(tree),
    }
    run = subprocess.run(
        [sys.executable, "-c", _RUNNER, *names], env=env, cwd=tree, capture_output=True, timeout=600
    )
    if run.returncode:
        raise RuntimeError(f"{tree.name}: {run.stderr.decode(errors='replace')[-600:]}")
    return json.loads(run.stdout)


def _ruff(tree: Path, code: str) -> list[str]:
    config = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    assert any(code.startswith(rule) for rule in config["tool"]["ruff"]["lint"]["select"]), code
    command = ["ruff", "check", "--config", str(ROOT / "pyproject.toml"), "--select", code]
    run = subprocess.run(
        [*command, "--no-cache", "--output-format", "concise", "src", "skills"],
        cwd=tree,
        capture_output=True,
        encoding="utf-8",
        timeout=60,
    )
    if run.returncode not in (0, 1):
        raise RuntimeError(run.stderr)
    return [line for line in run.stdout.splitlines() if re.match(r"\S+:\d+:", line)]


def _mypy(tree: Path) -> list[str]:
    # The configuration forbids `Any` in these modules, so older code reads as `object`.
    for pattern in ("adapters/*.py", "core/models.py"):
        for path in (tree / "src" / "sdr_grader").glob(pattern):
            text = path.read_text(encoding="utf-8")
            text = re.sub(r"^from typing import Any\n", "", text, flags=re.M)
            text = re.sub(r"\bAny, |, Any\b(?=.*$)", "", text, count=1, flags=re.M)
            path.write_text(re.sub(r"\bAny\b", "object", text), encoding="utf-8")
    run = subprocess.run(
        [
            "mypy",
            "--config-file",
            str(ROOT / "pyproject.toml"),
            "--no-error-summary",
            "--cache-dir",
            str(tree / ".mypy_cache"),
            "src/sdr_grader/adapters",
        ],
        cwd=tree,
        capture_output=True,
        encoding="utf-8",
        timeout=300,
    )
    if run.returncode not in (0, 1):
        raise RuntimeError(run.stdout + run.stderr)
    return run.stdout.splitlines()


def _drift(tree: Path) -> list[str]:
    """Do what the Examples drift job does."""
    folders = ("examples", "tests/fixtures")

    def content() -> dict[str, bytes]:
        paths = (path for folder in folders for path in (tree / folder).rglob("*"))
        return {str(path.relative_to(tree)): path.read_bytes() for path in paths if path.is_file()}

    committed = content()
    env = {**os.environ, "PYTHONPATH": str(tree / "src"), "PYTHONDONTWRITEBYTECODE": "1"}
    for script in (
        "build_cja_fixtures",
        "generate_examples",
        "generate_grade_examples",
        "generate_trend_example",
    ):
        path = tree / "scripts" / f"{script}.py"
        if path.exists():
            subprocess.run(
                [sys.executable, str(path)],
                cwd=tree,
                env=env,
                check=True,
                capture_output=True,
                timeout=300,
            )
    generated = content()
    return [name for name in generated if generated[name] != committed.get(name)]


def _reports(tree: Path, names: list[str]) -> dict[str, set[str]]:
    contracts = check_contracts.check(tree) if set(names) & set(check_contracts.RULES) else []
    found: dict[str, list[str]] = {}
    for name in names:
        if name in WORKFLOW_RULES:
            found[name] = WORKFLOW_RULES[name](tree)
        elif name in check_contracts.RULES:
            found[name] = [problem for problem in contracts if f": {name} " in problem]
        elif name == "mypy":
            found[name] = _mypy(tree)
        elif name == "examples-drift":
            found[name] = _drift(tree)
        elif name in RULES:
            found[name] = _ruff(tree, name)
    if rest := [name for name in names if name not in found]:
        found.update(_guards(tree, rest))
    return {name: {_stable(problem) for problem in problems} for name, problems in found.items()}


def _verify(bug: Bug, folder: Path) -> list[str]:
    names = list(bug.caught_by)
    try:
        before = _reports(_export(f"{bug.fix}^", folder), names)
        after = _reports(_export(bug.fix, folder), names)
    except (RuntimeError, subprocess.SubprocessError) as exc:
        return [f"{bug.fix}: {exc}"]
    return [
        f"{bug.fix}: {name} does not catch it ({bug.bug})"
        for name in names
        if not before[name] - after[name]
    ]


def _unrecorded() -> list[str]:
    """Fixes on this branch that the history does not have yet."""
    known = {bug.fix for bug in entries()} | {fix for group in left_out().values() for fix in group}
    log = subprocess.run(
        ["git", "log", "--no-merges", "--format=%H %s"],
        cwd=ROOT,
        capture_output=True,
        encoding="utf-8",
        check=True,
        timeout=60,
    ).stdout.splitlines()
    newest = next((i for i, line in enumerate(log) if line[:7] in known), len(log))
    return [line for line in log[:newest] if re.match(r"\w+ (fix|perf)\b", line)]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("fixes", nargs="*", help="only these commits")
    parser.add_argument("--jobs", type=int, default=max(1, (os.cpu_count() or 2) - 2))
    args = parser.parse_args()
    bugs = entries()
    chosen = [bug for bug in bugs if bug.caught_by and (not args.fixes or bug.fix in args.fixes)]
    with tempfile.TemporaryDirectory() as temporary, ThreadPoolExecutor(args.jobs) as pool:
        folder = Path(temporary).resolve()
        wrong = [
            problem for found in pool.map(lambda b: _verify(b, folder), chosen) for problem in found
        ]
    print("\n".join(wrong))
    if args.fixes:
        print(f"{len(chosen)} bugs checked, {len(wrong)} claims are wrong")
        return 1 if wrong else 0
    for line in _unrecorded():
        print(f"::warning::{line[:7]} is not in tests/guardrails/history.yaml: {line[41:]}")
    caught = len(chosen) - len({problem.split(":")[0] for problem in wrong})
    share = caught / len(bugs)
    print(f"{caught} of {len(bugs)} past bugs are caught ({share:.1%}); the goal is {SHARE:.0%}")
    return 1 if wrong or share < SHARE else 0


if __name__ == "__main__":
    raise SystemExit(main())
