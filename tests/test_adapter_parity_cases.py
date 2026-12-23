"""Run the adapter cases that sdr-visualizer also runs (tests/parity_cases)."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from parity_cases.loader import expected, load_cases, named_fields
from parity_observer import TOOL, observe
from sdr_grader.adapters import aa

FOLDER = Path(__file__).parent / "parity_cases"
CASES = load_cases()


@pytest.mark.parametrize("case", CASES, ids=lambda case: case["name"])
def test_case(case):
    want = expected(case, TOOL)

    seen = observe(case["snapshot"], case["platform"])

    assert named_fields(seen, want) == want


def test_the_cases_are_an_unchanged_copy():
    """Change the original in sdr-visualizer first, then copy the folder and its hashes."""
    source = json.loads((FOLDER / "SOURCE.json").read_text(encoding="utf-8"))
    copied = {path.name for path in FOLDER.iterdir() if path.is_file()} - {"SOURCE.json"}

    assert set(source["files"]) == copied
    for name, sha256 in source["files"].items():
        assert hashlib.sha256((FOLDER / name).read_bytes()).hexdigest() == sha256, name


def test_the_cases_find_an_adapter_that_ignores_segment_id(monkeypatch):
    """The gap that this adapter once had."""
    monkeypatch.setattr(aa, "_SEGMENT_ID_KEYS", ("id",))
    failed = {
        case["name"]
        for case in CASES
        if observe(case["snapshot"], case["platform"])["links"] != expected(case, TOOL)["links"]
    }

    assert failed == {
        "aa-segment-node-segment-id",
        "aa-segment-node-segment-id-before-id-and-name",
    }
