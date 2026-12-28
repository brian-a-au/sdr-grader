"""The same input gives the same report, and twice the input takes twice the work."""

from __future__ import annotations

import importlib
import itertools
import os
import re
import signal
import subprocess
import sys
import tempfile
from collections.abc import Callable
from dataclasses import replace
from functools import partial
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from guardrails.exports import aa_export, as_text, cja_export


def _rubric(pack: str = "strict") -> Any:
    rubrics = importlib.import_module("sdr_grader.rules.rubric")
    return rubrics.load_rubric(Path(rubrics.__file__).parent / "packs" / pack)


def _derived(name: str, refs: list[str]) -> dict[str, Any]:
    return {
        "component_id": f"variables/{name}",
        "component_name": name.title(),
        "component_type": "Dimension",
        "description": "-",
        "component_references": refs,
    }


def tangled_export() -> dict[str, Any]:
    """Cycles, repeated names and missing targets: all that a rule collects in a set."""
    export = cja_export()
    names = [f"df{i}" for i in range(9)]
    export["derived_fields"]["fields"] = [
        _derived(
            name,
            [
                f"variables/{names[(i + 1) % 9]}",
                f"variables/{names[(i * 4) % 9]}",
                f"variables/gone{i}",
                "metrics/lost",
            ],
        )
        for i, name in enumerate(names)
    ]
    export["dimensions"] += [
        {"id": f"variables/{style}", "name": name, "type": "string", "description": "-"}
        for i in range(4)
        for style, name in (
            (f"x_{i}", "Same Name"),
            (f"camelCase{i}", f"visit {i}"),
            (f"PC-{i}", f"session {i} old"),
        )
    ]
    export["segments"]["segments"] = [
        {
            "segment_id": f"s{i}",
            "segment_name": f"Segment {i % 2}",
            "description": "-",
            "other_segment_references": [f"s{(i + 1) % 5}", f"s{(i + 2) % 5}", f"gone{i}"],
        }
        for i in range(5)
    ]
    export["calculated_metrics"]["metrics"] = [
        {
            "metric_id": f"cm{i}",
            "metric_name": f"Rate {i % 3}",
            "description": "-",
            "metric_references": ["metrics/orders", "metrics/margin", f"metrics/gone{i % 2}"],
            "formula_summary": "orders / margin",
        }
        for i in range(6)
    ]
    return export


def hash_seeds() -> list[str]:
    """The order of a set in memory never reaches a report."""
    results = {}
    with tempfile.TemporaryDirectory() as name:
        root = Path(name).resolve()
        source = root / "s.json"
        source.write_text(as_text(tangled_export()), encoding="utf-8")
        paths = os.pathsep.join(str(Path(p).resolve()) for p in sys.path if p)
        jobs = {}
        for seed in ("0", "1", "2", "3"):
            work = root / seed
            work.mkdir()
            jobs[seed] = subprocess.Popen(
                [
                    sys.executable,
                    "-m",
                    "sdr_grader",
                    str(source),
                    "--output",
                    "r.html",
                    "--json",
                    "r.json",
                ],
                cwd=work,
                env={**os.environ, "PYTHONPATH": paths, "PYTHONHASHSEED": seed},
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        for seed, job in jobs.items():
            code = job.wait(timeout=60)
            files = [root / seed / f for f in ("r.html", "r.json")]
            results[seed] = (code, *(f.read_bytes() for f in files if f.exists()))
    same = all(result == results["0"] for result in results.values())
    if results["0"][0] != 0:
        return [f"the run ends with {results['0'][0]}"]
    return [] if same else ["the report depends on PYTHONHASHSEED"]


def pack_order() -> list[str]:
    """The order of the keys in a pack is no opinion about a grade."""
    calc = importlib.import_module("sdr_grader.core.grade_calc")
    rubric = _rubric()
    slugs = sorted({rule.category for rule in rubric.rules})
    # Shares of a twentieth put many scores exactly between two whole percentages,
    # where a sum that depends on its order rounds to either side.
    parts = [p for p in itertools.product((1, 2, 3, 5), repeat=len(slugs) - 1) if sum(p) < 20]
    found = []
    for count in (1, 2, 3):
        fired = [SimpleNamespace(id=rule.id) for rule in rubric.rules[:: count + 1]]
        for part in parts[::3]:
            shares = [*part, 20 - sum(part)]
            weights = {slug: share / 20 for slug, share in zip(slugs, shares, strict=True)}
            turned = dict(reversed(weights.items()))
            scores = {
                calc.compute_grade(replace(rubric, category_weights=w), fired).overall_pct
                for w in (weights, turned)
            }
            if len(scores) > 1:
                found.append(
                    f"the order of the weights changes the score | {shares} gives {sorted(scores)}"
                )
    return found[:5]


def record_order() -> list[str]:
    """The order of the rows in an export is no opinion about a grade."""
    grade = importlib.import_module("sdr_grader.core.grader").grade
    found = []
    for name, export in (("cja", tangled_export()), ("aa", aa_export())):
        adapter = importlib.import_module(f"sdr_grader.adapters.{name}")
        seen = []
        for turn in (1, -1):
            node = {k: v[::turn] if isinstance(v, list) else v for k, v in export.items()}
            for key, inner in (
                ("derived_fields", "fields"),
                ("segments", "segments"),
                ("calculated_metrics", "metrics"),
            ):
                if name == "cja":
                    node[key] = {**node[key], inner: node[key][inner][::turn]}
            report = grade(adapter.adapt(node, source="guard"), _rubric())
            fired = sorted(f.rule_id if hasattr(f, "rule_id") else f.id for f in report.findings)
            seen.append((report.overall_pct, fired))
        if seen[0] != seen[1]:
            found.append(f"{name}: the order of the rows changes the result: {seen}")
    return found


# ---------------------------------------------------------------------------
# Work
# ---------------------------------------------------------------------------


# Shapes whose work may grow faster than the rows. The size of the report may not.
PAIRWISE = {"calculated metrics that are nearly the same": "CALC-014 compares them in pairs"}


def _many(kind: str, count: int) -> dict[str, Any]:
    export = cja_export()
    if kind == "calculated metrics that share references":
        shared = [f"metrics/m{i}" for i in range(8)]
        export["calculated_metrics"]["metrics"] = [
            {
                "metric_id": f"cm{i}",
                "metric_name": f"Metric {i}",
                "metric_references": [*shared, f"metrics/own{i}"],
                "formula_summary": f"f{i}",
            }
            for i in range(count)
        ]
    elif kind == "calculated metrics that are nearly the same":
        shared = [f"metrics/m{i}" for i in range(24)]
        export["calculated_metrics"]["metrics"] = [
            {
                "metric_id": f"cm{i}",
                "metric_name": f"Metric {i}",
                "metric_references": [*shared, f"metrics/own{i}"],
                "formula_summary": f"f{i}",
            }
            for i in range(count)
        ]
    elif kind == "dimensions with one name":
        export["dimensions"] += [
            {"id": f"variables/d{i}", "name": "Same", "type": "string"} for i in range(count)
        ]
    elif kind == "a chain of derived fields":
        export["derived_fields"]["fields"] = [
            _derived(f"df{i}", [f"variables/df{i + 1}"]) for i in range(count)
        ]
    elif kind == "a chain of segments":
        export["segments"]["segments"] = [
            {
                "segment_id": f"s{i}",
                "segment_name": f"S {i}",
                "other_segment_references": [f"s{i + 1}"],
            }
            for i in range(count)
        ]
    return export


SHAPES = (
    "calculated metrics that share references",
    "calculated metrics that are nearly the same",
    "dimensions with one name",
    "a chain of derived fields",
    "a chain of segments",
)


def growth(kind: str) -> list[str]:
    """Count calls instead of seconds, so the answer is the same on every machine."""
    to_dict = importlib.import_module("sdr_grader.render.json_output").report_to_dict
    adapter = importlib.import_module("sdr_grader.adapters.cja")
    grade = importlib.import_module("sdr_grader.core.grader").grade
    rubric = _rubric()
    grade(adapter.adapt(_many(kind, 3), source="guard"), rubric)
    calls, sizes = [], []
    for count in (300, 600):
        export = _many(kind, count)
        total = 0

        def note(_frame: Any, event: str, _arg: Any) -> None:
            nonlocal total
            total += event in ("call", "c_call")

        sys.setprofile(note)
        try:
            report = grade(adapter.adapt(export, source="guard"), rubric)
        finally:
            sys.setprofile(None)
        calls.append(total)
        sizes.append(len(as_text(to_dict(report))))
    found = []
    if kind not in PAIRWISE and calls[1] > calls[0] * 2.5:
        found.append(
            f"{kind}: the work grows faster than the rows | {calls[1] / calls[0]:.1f} times"
        )
    if sizes[1] > sizes[0] * 2.5:
        found.append(f"{kind}: twice the rows make {sizes[1] / sizes[0]:.1f} times the JSON")
    return found


def _modules() -> list[Any]:
    package = importlib.import_module("sdr_grader")
    root = Path(package.__file__).parent
    names = [
        ".".join(("sdr_grader", *path.relative_to(root).with_suffix("").parts))
        for path in sorted(root.rglob("*.py"))
        if path.name not in {"__init__.py", "__main__.py"}
    ]
    return [importlib.import_module(name) for name in names]


# A linear pattern needs about a millisecond for this. One that starts again at
# each position needs more than ten seconds.
_LONG = 60_000
_LIMIT = 2.0
_TEXTS = {
    "spaces": " " * _LONG,
    "letters": "a" * _LONG,
    "capitals": "A" * _LONG,
    "digits": "1" * _LONG,
    "hyphens": "-" * _LONG,
    "underscores": "_" * _LONG,
    "words": "Ab" * (_LONG // 2),
    "dots": "." * _LONG,
    "tags": "<" * _LONG,
    "spaced words": "a " * (_LONG // 2),
}


def patterns() -> list[tuple[str, Callable[[str], Any]]]:
    """Every pattern that a module compiles, with each way in which the module uses it."""
    found = {}
    for module in _modules():
        source = Path(module.__file__).read_text(encoding="utf-8")
        for name, value in vars(module).items():
            if not isinstance(value, re.Pattern) or not isinstance(value.pattern, str):
                continue
            for method in set(re.findall(rf"\b{re.escape(name)}\.(\w+)\(", source)) or {"search"}:
                use = getattr(value, method)
                call = partial(use, "") if method in {"sub", "subn"} else use
                found[f"{module.__name__}.{name}.{method}"] = call
    return sorted(found.items())


def _drain(result: Any) -> None:
    if hasattr(result, "__next__"):
        for _ in result:
            pass


def _works() -> list[tuple[str, Callable[[str], Any]]]:
    parse = importlib.import_module("sdr_grader.core.timeparse").parse_timestamp
    works: list[tuple[str, Callable[[str], Any]]] = [
        (name, lambda text, use=use: _drain(use(text + "!"))) for name, use in patterns()
    ]
    return [*works, ("parse_timestamp", lambda text: parse("2026-05-20 10:56:29" + text + "x"))]


def work_from(first: int) -> None:
    """Say what comes next, then do it. A timer ends the process when it takes too long."""
    for number, (name, work) in enumerate(_works()[first:], start=first):
        for text_name, text in _TEXTS.items():
            print(number, name, text_name, sep="\t", flush=True)
            signal.setitimer(signal.ITIMER_REAL, _LIMIT)
            work(text)
            signal.setitimer(signal.ITIMER_REAL, 0)


def slow_patterns() -> list[str]:
    """No text makes a pattern take time that grows with the square of its length."""
    found = []
    first = 0
    while True:
        # Nothing in this process can stop a slow pattern, so another one runs them.
        code = f"from guardrails.stability import work_from; work_from({first})"
        env = {**os.environ, "PYTHONPATH": os.pathsep.join(sys.path)}
        run = subprocess.run(
            [sys.executable, "-c", code],
            env=env,
            capture_output=True,
            encoding="utf-8",
            timeout=300,
        )
        if run.returncode == 0:
            return found
        if run.returncode != -signal.SIGALRM:
            raise RuntimeError(run.stderr)
        number, name, text_name = run.stdout.splitlines()[-1].split("\t")
        found.append(f"{name} is slow on a long run of {text_name}")
        first = int(number) + 1
