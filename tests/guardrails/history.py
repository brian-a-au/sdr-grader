"""The past bugs of the project, each with the checks that catch it.

`history.yaml` has the list. `scripts/backtest_guardrails.py` proves it: a check
catches a bug when it reports something on the commit before the fix that it no
longer reports on the fix itself.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import yaml

# The share of all bugs that the checks have to catch.
SHARE = 0.9

# Checks that are not guards or contract rules, with the command that runs them.
RULES = {
    "mypy": "mypy",
    "DTZ": "ruff check",
    "PLW1514": "ruff check",
    "examples-drift": "the Examples drift job",
    "S701": "ruff check",
    "T20": "ruff check",
    "TID251": "ruff check",
}


@dataclass(frozen=True)
class Bug:
    fix: str
    bug: str
    caught_by: tuple[str, ...] = ()
    note: str = ""


def _load() -> dict:
    path = Path(__file__).with_name("history.yaml")
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def entries() -> list[Bug]:
    return [
        Bug(**{**row, "fix": str(row["fix"]), "caught_by": tuple(row.get("caught_by") or ())})
        for row in _load()["bugs"]
    ]


def left_out() -> dict[str, dict[str, str]]:
    """Commits that say "fix" and repair no bug, by the reason."""
    return _load()["left_out"]
