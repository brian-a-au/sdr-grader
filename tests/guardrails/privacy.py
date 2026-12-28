"""`scripts/sanitize_sdr.py` leaves nothing that names the customer."""

from __future__ import annotations

import copy
import importlib
import importlib.util
import json
import sys
from pathlib import Path
from typing import Any

from guardrails.exports import EXPORTS

# The values of the export that name a customer, and what a real one could look like.
SECRETS = {
    "tenant ID": "zyxcorp.prod.42",
    "tenant name": "Zyxcorp Web",
    "owner": "q.zyxman@zyxcorp.example",
}


def _script() -> Any:
    path = Path(importlib.import_module("sdr_grader").__file__).parents[2]
    spec = importlib.util.spec_from_file_location(
        "sanitize_sdr_guard", path / "scripts" / "sanitize_sdr.py"
    )
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # A dataclass looks its module up.
    spec.loader.exec_module(module)
    return module


def _named(platform: str) -> dict[str, Any]:
    export = EXPORTS[platform]()
    if platform == "cja":
        export["metadata"].update(
            {"Data View ID": SECRETS["tenant ID"], "Data View Name": SECRETS["tenant name"]}
        )
        segments = export["segments"]["segments"]
    else:
        export["report_suite"].update(rsid=SECRETS["tenant ID"], name=SECRETS["tenant name"])
        segments = export["segments"]
    owner = {"id": -7654321, "name": "Q. Zyxman", "login": SECRETS["owner"]}
    export["metrics"][0].update(owner=SECRETS["owner"], owner_id=-7654321)
    export["dimensions"][0]["owner"] = owner
    segments[0]["owner"] = json.dumps(owner)
    # The same names also stand in other text, and in the names of keys.
    export["metrics"][1]["description"] = f"Copied from {SECRETS['tenant ID']}."
    export["dimensions"][0]["description"] = f"Ask {SECRETS['owner']}."
    export["metrics"][1]["extra"] = {SECRETS["tenant ID"]: SECRETS["tenant name"]}
    return export


def sanitizer() -> list[str]:
    script = _script()
    found = []
    for platform in EXPORTS:
        export = _named(platform)
        clean = getattr(script, f"sanitize_{platform}")(copy.deepcopy(export))
        text = json.dumps(clean)
        for label, secret in {
            **SECRETS,
            "owner's name": "Q. Zyxman",
            "owner ID": "7654321",
        }.items():
            if secret.lower() in text.lower():
                found.append(f"{platform}: the {label} is still there")
        again = getattr(script, f"sanitize_{platform}")(copy.deepcopy(export))
        if again != clean:
            found.append(f"{platform}: two runs differ")
    return found
