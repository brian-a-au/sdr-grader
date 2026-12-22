"""The fix text of a bundled rule must stand on its own in a report."""

from __future__ import annotations

import re

import pytest

from sdr_grader.cli.main import BUNDLED_PACKS_DIR
from sdr_grader.rules.rubric import load_rubric

PACKS = sorted(path.name for path in BUNDLED_PACKS_DIR.iterdir() if (path / "_meta.yaml").is_file())


@pytest.mark.parametrize("pack", PACKS)
def test_no_rule_text_points_to_another_pack(pack):
    for rule in load_rubric(BUNDLED_PACKS_DIR / pack).rules:
        for text in (rule.rationale, rule.remediation):
            assert text and text.strip(), rule.id
            assert not re.search(r"\bsame as\b", text, re.IGNORECASE), rule.id


def test_pragmatic_gives_the_same_fix_as_strict():
    strict = {rule.id: rule for rule in load_rubric(BUNDLED_PACKS_DIR / "strict").rules}
    for rule in load_rubric(BUNDLED_PACKS_DIR / "pragmatic").rules:
        assert rule.remediation == strict[rule.id].remediation, rule.id
