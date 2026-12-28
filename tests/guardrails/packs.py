"""A mistake in a pack or in .sdr-grader.yaml is reported, and never ignored."""

from __future__ import annotations

import copy
import importlib
import tempfile
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import yaml

WRONG: dict[str, Any] = {
    "null": None,
    "a list": ["x"],
    "a mapping": {"x": 1},
    "a word": "no such value",
    "true": True,
    "a negative number": -1,
    "nan": float("nan"),
    "infinity": float("inf"),
    "a huge number": 10**400,
    "an empty list": [],
    "a broken pattern": "(",
    "long text": "x" * 5_000,
    "a control character": "R\x1b[31m",
}
# Text that only a person reads, and places where the value fits after all.
PROSE = {"name", "description", "rationale", "remediation", "fix_hint", "note", "reason"}
CONFIG = {
    "suppress": [{"rule": "SCH-001", "reason": "known"}],
    "severity_overrides": {"SCH-003": "low"},
    "category_weights": {"naming_consistency": 0.2},
}


def _error() -> type[Exception]:
    return importlib.import_module("sdr_grader.core.exceptions").RubricValidationError


def _packs() -> Path:
    return Path(importlib.import_module("sdr_grader.rules.rubric").__file__).parent / "packs"


def _slots(node: Any, path: tuple = ()) -> Iterator[tuple]:
    """Each place in a file; of a list of like entries only the first."""
    if path:
        yield path
    if isinstance(node, dict):
        for key, child in node.items():
            yield from _slots(child, (*path, key))
    elif isinstance(node, list) and node:
        yield from _slots(node[0], (*path, 0))


def _put(node: Any, path: tuple, value: Any) -> None:
    for step in path[:-1]:
        node = node[step]
    node[path[-1]] = value


def _outcome(load: Any) -> tuple[str, Any]:
    try:
        return "accepted", load()
    except _error() as exc:
        text = str(exc)
        if len(text) > 1_500 or "\x1b" in text:
            return "echoed", None
        return "rejected", None
    except Exception as exc:
        return type(exc).__name__, None


def _typos(data: Any) -> Iterator[tuple[str, Any]]:
    """The file with one key misspelled, for every mapping that has fixed keys."""
    for path in [(), *_slots(data)]:
        node = data
        for step in path:
            node = node[step]
        if isinstance(node, dict):
            changed = copy.deepcopy(data)
            target = changed
            for step in path:
                target = target[step]
            target["no_such_key"] = 1
            yield ".".join(map(str, path)) or "the top level", changed


def _check(
    label: str, data: Any, load: Any, same: Any, *, wrong: dict[str, Any] = WRONG
) -> Iterator[str]:
    for place, changed in _typos(data):
        outcome, _ = _outcome(lambda c=changed: load(c))
        if outcome != "rejected":
            yield f"{label}: an unknown key at {place} is {outcome}"
    for path in _slots(data):
        if any(step in PROSE for step in path):
            continue
        for name, value in wrong.items():
            changed = copy.deepcopy(data)
            _put(changed, path, value)
            outcome, result = _outcome(lambda c=changed: load(c))
            place = ".".join(map(str, path))
            if outcome not in ("rejected", "accepted"):
                yield f"{label}: {place} = {name} ends in {outcome}"
            elif outcome == "accepted" and not same(result, path, value):
                yield f"{label}: {place} = {name} is accepted"


def files() -> list[str]:
    """The files of the packs that grade by default."""
    return [path.name for path in sorted((_packs() / "strict").glob("*.yaml"))]


def pack_file(name: str) -> list[str]:
    rubrics = importlib.import_module("sdr_grader.rules.rubric")
    grader = importlib.import_module("sdr_grader.core.grader")
    impl = importlib.import_module("sdr_grader.adapters.cja").adapt(
        importlib.import_module("guardrails.exports").cja_export(), source="guard"
    )
    source = _packs() / "strict"
    data = yaml.safe_load((source / name).read_text(encoding="utf-8"))
    # The params differ from rule to rule, and the rest of a rule does not.
    shapes = [{**data, "rules": [rule]} for rule in data["rules"]] if "rules" in data else [data]
    found: list[str] = []
    with tempfile.TemporaryDirectory() as temporary:
        folder = Path(temporary)
        # Only this file and the metadata, because each change loads the pack again.
        (folder / "_meta.yaml").write_bytes((source / "_meta.yaml").read_bytes())

        def load(changed: Any) -> Any:
            text = yaml.safe_dump(changed, allow_unicode=True, sort_keys=False)
            (folder / name).write_text(text, encoding="utf-8")
            rubric = rubrics.load_rubric(folder)
            # A value that loads has to work when the rule runs.
            return rubric, grader.grade(impl, rubric)

        for shape in shapes:
            label = shape["rules"][0]["id"] if "rules" in shape else "meta"
            found.extend(_check(label, shape, load, _meaningful))
    return sorted(set(found))


def _meaningful(_result: Any, path: tuple, value: Any) -> bool:
    """Whether a value that was accepted can mean something in its place."""
    key = str(path[-1])
    if path == ("category_weights",) and isinstance(value, dict):
        return True  # A pack may name categories of its own.
    if value in (None, []) or (isinstance(value, (str, list)) and "params" in path):
        return "category_weights" not in path and "severity_weights" not in path
    if key in {"version", "pack", "category", "id", "grade"}:
        return isinstance(value, (str, int, float))
    if path[0] == "severity_weights":
        return isinstance(value, int) and value > 0
    if "category_weights" in path or key in {"min", "threshold"}:
        return False
    return isinstance(value, bool) and "params" in path


def suppression() -> list[str]:
    module = importlib.import_module("sdr_grader.rules.suppression")
    rubrics = importlib.import_module("sdr_grader.rules.rubric")
    grader = importlib.import_module("sdr_grader.core.grader")
    exports = importlib.import_module("guardrails.exports")
    impl = importlib.import_module("sdr_grader.adapters.cja").adapt(
        exports.cja_export(), source="guard"
    )
    rubric = rubrics.load_rubric(_packs() / "strict")
    with tempfile.TemporaryDirectory() as name:
        path = Path(name) / "config.yaml"

        def load(changed: Any) -> Any:
            path.write_text(yaml.safe_dump(changed, sort_keys=False), encoding="utf-8")
            config = module.load_suppression(path)
            return grader.grade(impl, rubric, suppression=config)

        found = list(_check("config", CONFIG, load, lambda _r, _p, value: value in (None, [])))
        # Settings that leave nothing to grade must not give a perfect score.
        rules = sorted({rule.id for rule in rubric.rules})
        nothing = {
            "every rule": {"suppress": [{"rule": rule, "reason": "all"} for rule in rules]},
            "every weight": {"category_weights": dict.fromkeys(rubric.category_weights, 0)},
            "one rule twice": {"suppress": CONFIG["suppress"] * 2},
        }
        for label, config in nothing.items():
            outcome, _ = _outcome(lambda c=config: load(c))
            if outcome != "rejected":
                found.append(f"config: {label} is {outcome}")
    return sorted(set(found))


def scales() -> list[str]:
    """Bands and categories that cannot be told apart are an error."""
    rubrics = importlib.import_module("sdr_grader.rules.rubric")
    source = _packs() / "strict"
    meta = yaml.safe_load((source / "_meta.yaml").read_text(encoding="utf-8"))
    bands = meta["grade_scale"]
    weights = meta["category_weights"]
    # The sum stays 1, so that only the two names are wrong.
    half = weights["naming_consistency"] / 2
    spelled_twice = {**weights, "naming_consistency": half, "Naming Consistency": half}
    changes = {
        "two bands with one label": {"grade_scale": [*bands[:-1], {**bands[-1], "grade": "A"}]},
        "two bands with one minimum": {"grade_scale": [bands[0], *bands]},
        "two spellings of a category": {"category_weights": spelled_twice},
    }
    found = []
    with tempfile.TemporaryDirectory() as name:
        folder = Path(name)
        for path in source.glob("*.yaml"):
            (folder / path.name).write_bytes(path.read_bytes())
        for label, change in changes.items():
            text = yaml.safe_dump({**meta, **change}, allow_unicode=True, sort_keys=False)
            (folder / "_meta.yaml").write_text(text, encoding="utf-8")
            outcome, _ = _outcome(lambda: rubrics.load_rubric(folder))
            if outcome != "rejected":
                found.append(f"{label}: {outcome}")
    return found


def twins() -> list[str]:
    """The two default packs have the same rules, and each text stands on its own."""
    found = []
    rules: dict[str, dict[str, Any]] = {}
    for pack in ("strict", "pragmatic"):
        rules[pack] = {
            rule["id"]: rule
            for path in sorted((_packs() / pack).glob("*.yaml"))
            for rule in (yaml.safe_load(path.read_text(encoding="utf-8")).get("rules") or [])
        }
    if set(rules["strict"]) != set(rules["pragmatic"]):
        found.append(f"only one pack has {sorted(set(rules['strict']) ^ set(rules['pragmatic']))}")
    for pack, entries in rules.items():
        for rule, entry in entries.items():
            for key in ("rationale", "remediation"):
                text = str(entry.get(key) or "")
                if len(text.split()) < 5 or "same as strict" in text.lower():
                    found.append(f"{pack} {rule}: {key} is no text of its own: {text[:40]!r}")
    return found
