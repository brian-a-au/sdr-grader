"""A bundled rule must be able to fire at the worst possible input."""

from __future__ import annotations

import pytest

from _rule_test_helpers import calc, impl, segment
from sdr_grader.cli.main import BUNDLED_PACKS_DIR
from sdr_grader.core.grader import grade
from sdr_grader.rules.rubric import load_rubric


def _fired(described: int, undescribed: int) -> set[str]:
    texts = ["ok"] * described + [None] * undescribed
    value = impl(
        calc=[
            calc(f"c{i}", description=text, references=[f"metrics/{i}"], formula_text=f"f{i}")
            for i, text in enumerate(texts)
        ],
        segments=[
            segment(f"s{i}", description=text, definition={"id": i})
            for i, text in enumerate(texts)
        ],
    )
    return {finding.id for finding in grade(value, load_rubric(BUNDLED_PACKS_DIR / "pragmatic")).findings}


@pytest.mark.parametrize("total", [1, 5, 60])
def test_pragmatic_reports_when_nothing_has_a_description(total):
    assert {"CALC-001", "SEG-005"} <= _fired(0, total)


@pytest.mark.parametrize("total", [2, 5, 60, 500])
def test_pragmatic_accepts_a_single_description(total):
    assert not {"CALC-001", "SEG-005"} & _fired(1, total - 1)
