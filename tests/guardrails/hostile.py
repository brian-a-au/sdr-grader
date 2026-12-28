"""Put a wrong value in every place that an adapter reads.

The adapters say which places those are: the export is read once through
dictionaries that record each key that is asked for.
"""

from __future__ import annotations

import contextlib
import copy
import importlib
import math
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from guardrails.exports import EXPORTS
from guardrails.shapes import misfits

MARKUP = '<i title="\'">&zz</i>'


# Every value that JSON, pandas or a person can put where another was expected.
def _deep(levels: int) -> Any:
    node: Any = "x"
    for _ in range(levels):
        node = {"func": "container", "context": "hits", "pred": node}
    return node


HOSTILE: dict[str, Any] = {
    "as-exported": ...,
    "null": None,
    "empty": "",
    "blank": "  ",
    "dash": "-",
    "true": True,
    "number": 7,
    "nan": math.nan,
    "infinity": math.inf,
    "huge": 10**400,
    "list": ["x"],
    "list-of-null": [None],
    "list-of-object": [{"x": 1}],
    "empty-object": {},
    "object": {"x": 1},
    "object-of-object": {"id": {"x": 1}, "name": {"x": 1}},
    "deep": _deep(3_000),
    "json-list": '["x"]',
    "json-scalars": "[null, 7, false]",
    "json-duplicate": '{"a": 1, "a": 2}',
    "json-deep": "[" * 100_000,
    "json-huge-number": "1" * 5_000,
    "json-nan": '{"enabled": true, "numPeriods": NaN}',
    "surrogate": "\ud800",
    "json-surrogate": '{"bad": "\\ud800"}',
    "markup": MARKUP,
}
# What Python makes of a value that nobody converted on purpose.
_REPRS = ("None", "True", "nan", "inf", "{'", "['", "[{", "[None")
_TEXT_FIELDS = (
    "name",
    "description",
    "data_type",
    "owner",
    "tags",
    "references",
    "container_types",
    "formula_text",
    "attribution_model",
    "allocation",
    "created_at",
    "modified_at",
)
_FAMILIES = ("metrics", "dimensions", "derived_fields", "calculated_metrics", "segments")


class _Recorder(dict):
    """A dictionary that writes down each key that is looked up."""

    def __init__(self, data: dict, path: tuple, log: dict[tuple, tuple]):
        super().__init__(data)
        self._path, self._log = path, log

    def _note(self, key: Any) -> None:
        path = (*self._path, key)
        self._log.setdefault(tuple("*" if isinstance(p, int) else p for p in path), path)

    def get(self, key: Any, default: Any = None) -> Any:
        self._note(key)
        return super().get(key, default)

    def __getitem__(self, key: Any) -> Any:
        self._note(key)
        return super().__getitem__(key)

    def __contains__(self, key: Any) -> bool:
        self._note(key)
        return super().__contains__(key)


def _recording(node: Any, path: tuple, log: dict[tuple, tuple]) -> Any:
    if isinstance(node, dict):
        return _Recorder({k: _recording(v, (*path, k), log) for k, v in node.items()}, path, log)
    if isinstance(node, list):
        return [_recording(v, (*path, i), log) for i, v in enumerate(node)]
    return node


def _adapter(platform: str) -> Any:
    return importlib.import_module(f"sdr_grader.adapters.{platform}")


def places(platform: str) -> dict[str, tuple]:
    """Name every place that the adapter or a rule reads, with one path to it."""
    log: dict[tuple, tuple] = {}
    export = _recording(EXPORTS[platform](), (), log)
    # The kind "as-exported" reports a crash on the export itself.
    with contextlib.suppress(Exception):
        _grade_all(_adapter(platform).adapt(export, source="guard"))
    # A rule can read a copy of a record, so what the export holds counts too.
    for name, path in _held(EXPORTS[platform](), ()):
        log.setdefault(name, path)
    return {".".join(map(str, name)): path for name, path in log.items()}


def _held(node: Any, path: tuple) -> Iterator[tuple[tuple, tuple]]:
    if path:
        yield tuple("*" if isinstance(p, int) else p for p in path), path
    if isinstance(node, (dict, list)):
        for key, child in node.items() if isinstance(node, dict) else enumerate(node):
            yield from _held(child, (*path, key))


def _put(export: Any, path: tuple, value: Any) -> None:
    node = export
    for step in path[:-1]:
        node = node[step]
    # A copy of the deep value would exceed the recursion limit by itself.
    node[path[-1]] = value if value is HOSTILE["deep"] else copy.deepcopy(value)


_RUBRICS: dict[str, Any] = {}


def _rubrics() -> dict[str, Any]:
    if not _RUBRICS:
        rubric = importlib.import_module("sdr_grader.rules.rubric")
        for pack in sorted(Path(rubric.__file__).parent.joinpath("packs").glob("*/_meta.yaml")):
            _RUBRICS[pack.parent.name] = rubric.load_rubric(pack.parent)
    return _RUBRICS


def _grade_all(impl: Any) -> list[Any]:
    grade = importlib.import_module("sdr_grader.core.grader").grade
    return [grade(impl, rubric) for rubric in _rubrics().values()]


def _texts(impl: Any) -> Iterator[tuple[str, str]]:
    yield "instance_name", str(impl.instance_name)
    yield "adapter_version", str(impl.adapter_version)
    for family in _FAMILIES:
        for component in getattr(impl, family):
            for field in _TEXT_FIELDS:
                value = getattr(component, field, None)
                for text in value if isinstance(value, list) else [value]:
                    if text is not None:
                        yield f"{family}.{field}", str(text)


def problems_of(platform: str, place: str, path: tuple, kind: str) -> Iterator[str]:
    """Yield what goes wrong when one place holds one hostile value."""
    errors = importlib.import_module("sdr_grader.core.exceptions")
    models = importlib.import_module("sdr_grader.core.models")
    render = importlib.import_module("sdr_grader.render").render
    where = f"{platform} {place} = {kind}"
    export = EXPORTS[platform]()
    if HOSTILE[kind] is not ...:
        _put(export, path, HOSTILE[kind])
    try:
        impl = _adapter(platform).adapt(export, source="guard")
        for misfit in misfits(impl, models.Implementation, "impl"):
            yield f"{where}: {misfit}"
        for field, text in _texts(impl):
            if (text.startswith(_REPRS) or "{'" in text) and text != HOSTILE[kind]:
                yield f"{where}: {field} became the text {text[:20]!r}"
        for report in _grade_all(impl):
            if kind == "markup" and MARKUP in render(report):
                yield f"{where}: markup reaches the report unescaped"
    except errors.InvalidSnapshotError:
        return
    except RecursionError:
        yield f"{where}: RecursionError"
    except Exception as exc:
        yield f"{where}: {type(exc).__name__}"


def problems(platform: str, kind: str) -> list[str]:
    found: list[str] = []
    for place, path in places(platform).items():
        found.extend(problems_of(platform, place, path, kind))
    return sorted(set(found))
