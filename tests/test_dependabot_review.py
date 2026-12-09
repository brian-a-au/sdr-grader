"""The review script is a copy of the shared Dependabot standard, version 1."""

import hashlib
import json
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = REPO_ROOT / "scripts"


def test_review_script_matches_the_standard():
    record = json.loads((SCRIPTS / "dependabot_review.SOURCE.json").read_text(encoding="utf-8"))
    digest = hashlib.sha256((SCRIPTS / "dependabot_review.py").read_bytes()).hexdigest()
    assert record["file"] == "dependabot_review.py"
    assert record["sha256"] == digest
