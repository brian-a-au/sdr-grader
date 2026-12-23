"""CALC-001 and SEG-005 never fire in `pragmatic`, as docs/RUBRIC_AUDIT.md says."""

from __future__ import annotations

import pytest

from _rule_test_helpers import calc, impl, segment
from sdr_grader.cli.main import BUNDLED_PACKS_DIR
from sdr_grader.core.grader import grade
from sdr_grader.rules.rubric import load_rubric

RULES = {"CALC-001", "SEG-005"}


@pytest.mark.parametrize(("pack", "fired"), [("strict", RULES), ("pragmatic", set())])
def test_only_strict_reports_that_nothing_has_a_description(pack, fired):
    value = impl(
        calc=[calc(f"c{i}", description=None, references=[f"metrics/{i}"]) for i in range(5)],
        segments=[segment(f"s{i}", description=None, definition={"id": i}) for i in range(5)],
    )
    report = grade(value, load_rubric(BUNDLED_PACKS_DIR / pack))
    assert {finding.id for finding in report.findings} & RULES == fired
