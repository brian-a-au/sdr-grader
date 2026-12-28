"""Charts, pages and the exporters that the grader starts."""

from __future__ import annotations

import contextlib
import dataclasses
import importlib
import inspect
import os
import pkgutil
import re
import signal
import stat
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import yaml

from guardrails.cli import run, workspace
from guardrails.encodings import WRONG
from guardrails.exports import as_text, cja_export, with_plain_tags
from guardrails.hostile import HOSTILE, MARKUP

# ---------------------------------------------------------------------------
# Charts
# ---------------------------------------------------------------------------


def _outside(svg: str) -> list[str]:
    """Shapes that have a negative size or lie outside of the picture."""
    width = float(re.search(r'viewBox="0 0 (\d+)', svg)[1])
    found = [
        f"a {key} of {value}" for key, value in re.findall(r'\b(width|height)="(-[\d.]+)"', svg)
    ]
    for key, value in re.findall(r'\b(x|x1|x2|cx)="(-?[\d.]+)"', svg):
        if not 0 <= float(value) <= width:
            found.append(f"{key} = {value}")
    for attributes, text in re.findall(r"<text ([^>]*)>([^<]*)<", svg):
        x = re.search(r'\bx="(-?[\d.]+)"', attributes)[1]
        anchor = (re.search(r'text-anchor="(\w+)"', attributes) or [None, "start"])[1]
        # A letter of these charts is at least five units wide.
        half = len(text) * 5 / 2
        left = float(x) - {"middle": half, "end": 2 * half}.get(anchor, 0)
        if left < 0 or left + 2 * half > width + 20:
            found.append(f"the label {text!r} at {x} is cut off")
    return found


def charts() -> list[str]:
    svg = importlib.import_module("sdr_grader.render.svg")
    found = []
    for score in (0, 1, 50, 99, 100):
        for median, p25, p75 in (
            (50, 25, 75),
            (0, 0, 0),
            (100, 100, 100),
            (50, 80, 20),
            (120, -5, 130),
        ):
            for problem in _outside(str(svg.histogram_chart(score, median, p25, p75))):
                found.append(f"histogram {score}/{median}/{p25}/{p75}: {problem}")
            for problem in _outside(
                str(svg.category_comparison_chart([("Naming", score, median)]))
            ):
                found.append(f"categories {score}/{median}: {problem}")
    return found


def _luminance(color: str) -> float:
    levels = [int(color[i : i + 2], 16) / 255 for i in (1, 3, 5)]
    red, green, blue = (v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4 for v in levels)
    return 0.2126 * red + 0.7152 * green + 0.0722 * blue


def _contrast(one: str, other: str) -> float:
    low, high = sorted((_luminance(one), _luminance(other)))
    return (high + 0.05) / (low + 0.05)


def contrast() -> list[str]:
    """Every color of text on a page can be read, in every color pack (WCAG AA)."""
    packs = importlib.import_module("sdr_grader.render.color_packs")
    found = []
    with workspace() as root:
        for code in packs.COLOR_PACK_CODES:
            for mode, argv in (("report", ["{r}/one.json"]), ("trend", ["{r}/history", "--trend"])):
                parts = [part.format(r=root) for part in argv]
                seen = run([*parts, "--color-pack", code], root / "work")
                page = "".join(text for name, text in seen.files.items() if name.endswith(".html"))
                css = "\n".join(re.findall(r"<style[^>]*>(.*?)</style>", page, flags=re.S))
                css = re.sub(r"/\*.*?\*/|@media print\s*\{.*?\n\}", "", css, flags=re.S)
                values = dict(re.findall(r"(--[\w-]+):\s*(#[0-9a-fA-F]{6})\b", css))

                def color(body: str, key: str, known: dict[str, str] = values) -> str | None:
                    match = re.search(
                        rf"(?:^|[;{{\s]){key}:\s*(?:var\((--[\w-]+)\)|(#\w{{6}}))", body
                    )
                    return match and (known.get(match[1]) if match[1] else match[2])

                panel = values.get("--sdr-surface-panel", "#FFFFFF")
                for selector, body in re.findall(r"([^{}]+)\{([^{}]*)\}", css):
                    text = color(body, "color")
                    behind = color(body, "background") or color(body, "background-color") or panel
                    if text and _contrast(text, behind) < 4.5:
                        found.append(f"{code} {mode}: {' '.join(selector.split())} is hard to read")
    return found


def distribution_values() -> list[str]:
    """A percentile that is no percentage stops the run."""
    found = []
    wrong = [
        v
        for k, v in HOSTILE.items()
        if k in {"true", "nan", "infinity", "huge", "object", "list", "empty"}
    ]
    for value in [*wrong, -1, 101, "50"]:
        for key in ("p25", "p75", "median"):
            data = as_text({"overall": {"p25": 20, "median": 50, "p75": 80, key: value}})
            with workspace() as root:
                (root / "d.json").write_text(data, encoding="utf-8")
                argv = [str(root / "one.json"), "--distribution-data", str(root / "d.json")]
                seen = run(argv, root / "work")
            if seen.code != 1:
                found.append(f"overall.{key} = {str(value)[:20]}: {seen.code}")
    return found


# ---------------------------------------------------------------------------
# Markup
# ---------------------------------------------------------------------------


def page_markup() -> list[str]:
    """Text of an export or a pack is text on every page."""
    packs = Path(importlib.import_module("sdr_grader.rules.rubric").__file__).parent / "packs"
    found = []
    with workspace() as root:
        export = cja_export()
        export["metadata"]["Data View Name"] = f"Web {MARKUP}"
        export["metadata"]["Tool Version"] = MARKUP
        for path in (root / "one.json", *(root / "history").iterdir()):
            path.write_text(as_text(export), encoding="utf-8")
        for mode, argv in (("report", ["{r}/one.json"]), ("trend", ["{r}/history", "--trend"])):
            seen = run([part.format(r=root) for part in argv], root / "work")
            pages = "".join(text for name, text in seen.files.items() if name.endswith(".html"))
            if MARKUP in pages:
                found.append(f"the {mode} page has unescaped text of the export")
    with workspace() as root:
        pack = root / "pack"
        pack.mkdir()
        for path in (packs / "strict").glob("*.yaml"):
            data = yaml.safe_load(path.read_text(encoding="utf-8"))
            if path.name == "_meta.yaml":
                weights = data["category_weights"]
                weights[MARKUP] = weights.pop("naming_consistency")
            elif data["category"] == "naming_consistency":
                data["category"] = MARKUP
                for rule in data["rules"]:
                    rule["remediation"] = rule["rationale"] = MARKUP
            (pack / path.name).write_text(
                yaml.safe_dump(data, allow_unicode=True), encoding="utf-8"
            )
        for mode, argv in (
            ("report", ["{r}/one.json", "--distribution-data", "bundled"]),
            ("trend", ["{r}/history", "--trend"]),
        ):
            seen = run(
                [*(part.format(r=root) for part in argv), "--rubric", str(pack)], root / "work"
            )
            pages = "".join(text for name, text in seen.files.items() if name.endswith(".html"))
            if MARKUP in pages:
                found.append(f"the {mode} page has unescaped text of the pack")
    return found


def trend_shapes() -> list[str]:
    """A trend can be empty, short, or have other categories in each snapshot."""
    trend = importlib.import_module("sdr_grader.trend")
    runner = importlib.import_module("sdr_grader.trend.runner")
    rubrics = importlib.import_module("sdr_grader.rules.rubric")
    pack = Path(rubrics.__file__).parent / "packs" / "strict"
    found = []
    with workspace() as root:
        report = runner.build_trend_report(root / "history", rubrics.load_rubric(pack))
    empty = dataclasses.replace(report, points=[])
    for label, read in (
        ("the page", trend.render_trend),
        ("first", lambda t: t.first),
        ("latest", lambda t: t.latest),
    ):
        try:
            read(empty)
            found.append(f"{label} of an empty trend is no error")
        except ValueError:
            pass
        except Exception as exc:
            found.append(f"{label} of an empty trend ends in {type(exc).__name__}")
    points = list(report.points)
    first = points[0]
    fewer = dataclasses.replace(first.report, categories=first.report.categories[2:])
    points[0] = dataclasses.replace(first, report=fewer)
    page = str(trend.render_trend(dataclasses.replace(report, points=points)))
    for table in re.findall(r"<table.*?</table>", page, flags=re.S):
        columns = len(re.findall(r"<th\b", table))
        for row in re.findall(r"<tr.*?</tr>", table, flags=re.S):
            cells = len(re.findall(r"<td\b", row))
            if cells and cells != columns:
                found.append(f"a row has {cells} cells below {columns} headings")
    return found


def exported_names() -> list[str]:
    """What a package lists in __all__ is there, and dir() shows it."""
    package = importlib.import_module("sdr_grader")
    found = []
    for info in pkgutil.walk_packages(package.__path__, "sdr_grader."):
        if info.name.endswith("__main__"):
            continue
        module = importlib.import_module(info.name)
        for name in getattr(module, "__all__", []):
            if not hasattr(module, name) or name not in dir(module):
                found.append(f"{info.name} does not show {name}")
    return found


# ---------------------------------------------------------------------------
# Live exports
# ---------------------------------------------------------------------------

_EXPORTER = """#!{python}
import pathlib, sys
arguments = sys.argv[1:]
pathlib.Path({log!r}).write_text("\\n".join(arguments))
data = pathlib.Path({data!r}).read_bytes()
for flag in ("--output-dir", "--output"):
    if flag in arguments:
        target = arguments[arguments.index(flag) + 1]
        if target != "-":
            place = pathlib.Path(target)
            (place / "export.json" if place.is_dir() else place).write_bytes(data)
            break
else:
    sys.stdout.buffer.write(data)
if "--quiet" not in arguments and "cja" in sys.argv[0]:
    sys.stdout.write("Exporting one data view\\n")
sys.stderr.write("client_secret=TOPSECRET\\n")
sys.stderr.write("Notice [credential-change]: read the notes\\nnotice: read the notes\\n")
sys.exit({code})
"""


def live_exports() -> list[str]:
    """Whatever an exporter writes, the run ends in order and shows no secret."""
    found = []
    good = as_text(cja_export()).encode()
    cases = {
        "a good export": (good, 0),
        "a failure": (good, 3),
        **{name: (data, 0) for name, data in WRONG.items()},
        "bytes that are no text": (b"\xff\xfe\x00{", 0),
    }
    old_path = os.environ["PATH"]
    with workspace() as root:
        tools = root / "tools"
        tools.mkdir()
        log, data = root / "arguments", root / "data"
        os.environ["PATH"] = f"{tools}{os.pathsep}{old_path}"
        try:
            for name, (content, code) in cases.items():
                data.write_bytes(content)
                for tool in ("cja_auto_sdr", "aa_auto_sdr"):
                    script = tools / tool
                    script.write_text(
                        _EXPORTER.format(
                            python=sys.executable, log=str(log), data=str(data), code=code
                        ),
                        encoding="utf-8",
                    )
                    script.chmod(script.stat().st_mode | stat.S_IXUSR)
                seen = run(["--dataview", "dv_1"], root / "work")
                if seen.crashed:
                    found.append(f"{name}: {seen.code}")
                elif (seen.code == 0) != (name == "a good export"):
                    found.append(f"{name} ends with {seen.code} | {seen.out[:200]}")
                # A cja_auto_sdr run with all inventories writes to a folder only.
                sent = log.read_text(encoding="utf-8") if log.exists() else ""
                if name == "a good export" and "--output-dir" not in sent:
                    found.append(f"{name}: cja_auto_sdr is not told where to write the file")
                if "read the notes" not in seen.out and name == "a good export":
                    found.append(f"{name}: a notice of the exporter is not shown")
                if "TOPSECRET" in seen.out:
                    found.append(f"{name}: the output of the exporter is shown")
            data.write_bytes(good)
            for flag in ("--dataview", "--rsid"):
                log.unlink(missing_ok=True)
                run([f"{flag}=--help"], root / "work")
                if log.exists():
                    found.append(f"{flag}=--help reaches the exporter as an option")
        finally:
            os.environ["PATH"] = old_path
    return found


_SLOW_EXPORTER = """#!{python}
import os, pathlib, sys, time
if "--output-dir" in sys.argv:
    place = pathlib.Path(sys.argv[sys.argv.index("--output-dir") + 1])
    for number in range(400):
        (place / f"part{{number}}").write_text("x")
pid = pathlib.Path({home!r}) / "pid"
pid.with_suffix(".new").write_text(str(os.getpid()))
pid.with_suffix(".new").rename(pid)
time.sleep(30)
"""


def _stopped_run(number: int, times: int) -> list[str]:
    label = f"{signal.Signals(number).name} sent {times} times"
    with tempfile.TemporaryDirectory() as temporary:
        root = Path(temporary).resolve()
        (root / "tmp").mkdir()
        for tool in ("cja_auto_sdr", "aa_auto_sdr"):
            script = root / tool
            script.write_text(
                _SLOW_EXPORTER.format(python=sys.executable, home=str(root)), encoding="utf-8"
            )
            script.chmod(0o755)
        source = Path(importlib.import_module("sdr_grader").__file__).parent.parent
        run = subprocess.Popen(
            [sys.executable, "-m", "sdr_grader", "--dataview", "dv_1"],
            cwd=root,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            env={
                **os.environ,
                "PATH": f"{root}{os.pathsep}{os.environ['PATH']}",
                "TMPDIR": str(root / "tmp"),
                "PYTHONPATH": str(source),
            },
        )
        child = None
        try:
            deadline = time.monotonic() + 15
            while not (root / "pid").exists():
                if time.monotonic() > deadline or run.poll() is not None:
                    return [f"{label}: the exporter did not start"]
                time.sleep(0.02)
            child = int((root / "pid").read_text(encoding="utf-8"))
            for _ in range(times):
                run.send_signal(number)
                time.sleep(0.004)
            with contextlib.suppress(subprocess.TimeoutExpired):
                run.wait(timeout=10)
            found = [] if run.poll() is not None else [f"{label}: the run goes on"]
            if any((root / "tmp").iterdir()):
                found.append(f"{label}: a folder is left behind")
            try:
                os.kill(child, 0)
                found.append(f"{label}: the exporter goes on")
            except ProcessLookupError:
                child = None
            return found
        finally:
            run.kill()
            run.wait()
            if child is not None:
                with contextlib.suppress(ProcessLookupError):
                    os.kill(child, signal.SIGKILL)


def stopped_runs() -> list[str]:
    """A run that is stopped leaves no process and no folder, however it is stopped."""
    if os.name != "posix":
        return []
    cases = [(number, times) for number in (signal.SIGTERM, signal.SIGHUP) for times in (1, 6)]
    with ThreadPoolExecutor(len(cases)) as pool:
        return [
            problem for found in pool.map(lambda c: _stopped_run(*c), cases) for problem in found
        ]


# ---------------------------------------------------------------------------
# Folders
# ---------------------------------------------------------------------------


def odd_folders() -> list[str]:
    """The newest snapshot is graded, whatever else is in the folder."""
    found = []
    day = 86_400
    newest = 1_777_200_000  # 2026-04-26
    names = {"a dated name": "dv_2026-04-26.json", "no date in the name": "fresh.json"}
    others = {"a dated name": "dv_2026-04-20.json", "no date in the name": "stale.json"}
    for new, name in names.items():
        for old, other in others.items():
            with tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary).resolve()
                (root / "work").mkdir()
                folder = root / "history"
                folder.mkdir()
                for file, title, moment in (
                    (other, "Old", newest - 6 * day),
                    (name, "New", newest),
                ):
                    export = cja_export()
                    export["metadata"]["Data View Name"] = f"{title} View"
                    (folder / file).write_text(as_text(export), encoding="utf-8")
                    # A copied folder keeps no useful time for files with a date.
                    dated = "2026" in file
                    os.utime(folder / file, (newest - 300 * day,) * 2 if dated else (moment,) * 2)
                (folder / "folder.json").mkdir()
                (folder / "gone.json").symlink_to(root / "nothing")
                (folder / ".hidden").write_text("x", encoding="utf-8")
                seen = run([str(folder)], root / "work")
                pages = "".join(seen.files.values())
                if seen.code != 0:
                    found.append(f"{new} and {old}: {seen.code} {seen.out[:150]}")
                elif "New View" not in pages:
                    found.append(f"{new} loses against an older file with {old}")
    return found


# ---------------------------------------------------------------------------
# Every check, with every extra input
# ---------------------------------------------------------------------------


def extra_inputs() -> list[str]:
    """A check that reads an extra input survives any content of it."""
    registry = importlib.import_module("sdr_grader.rules.registry")
    engine = importlib.import_module("sdr_grader.rules.engine")
    errors = importlib.import_module("sdr_grader.core.exceptions")
    adapter = importlib.import_module("sdr_grader.adapters.cja")
    payloads: dict[str, Any] = {
        "launch": {"property": {"name": "Site"}, "data_elements": [{"name": "x", "id": "DE1"}]},
        "cardinality": {"variables/page": 5},
        "sdr": {"last_updated_at": "2026-01-01"},
    }
    found = []
    registry._import_all_checks()
    source = inspect.getsource(importlib.import_module("sdr_grader.rules.checks.supplementary"))
    for name in registry.registered_names() if hasattr(registry, "registered_names") else []:
        if f'"{name}"' not in source and name != "doc_drift":
            continue
        for key, payload in payloads.items():
            for slot in ("", *payload):
                for kind, value in HOSTILE.items():
                    if slot and kind.startswith("json"):
                        continue
                    impl = adapter.adapt(cja_export(), source="guard")
                    if value is ...:
                        content: Any = payload
                    else:
                        content = {**payload, slot: value} if slot else value
                    impl.supplementary_data = {key: content}
                    context = engine.RuleContext(
                        "X-1",
                        "A rule",
                        "low",
                        "governance_posture",
                        [],
                        params={"required": ["page", "x"]},
                    )
                    try:
                        findings = registry.get_check(name)(impl, context)
                    except (errors.InvalidSnapshotError, errors.RubricValidationError):
                        continue
                    except Exception as exc:
                        found.append(f"{name}: {key}.{slot} = {kind}: {type(exc).__name__}")
                        continue
                    for finding in findings:
                        empty = [
                            block
                            for block in finding.body
                            if not str(block.html or block.body_html or block.text or "").strip()
                            and not block.items
                        ]
                        if empty:
                            found.append(f"{name}: a block without content")
    return sorted(set(found))


def foreign_rules() -> list[str]:
    """A rule for the other platform counts neither for nor against a grade."""
    calc = importlib.import_module("sdr_grader.core.grader")
    rubrics = importlib.import_module("sdr_grader.rules.rubric")
    exports = importlib.import_module("guardrails.exports").EXPORTS
    rubric = rubrics.load_rubric(Path(rubrics.__file__).parent / "packs" / "strict")
    found = []
    for platform, build in exports.items():
        adapter = importlib.import_module(f"sdr_grader.adapters.{platform}")
        export = with_plain_tags(build())
        for family in ("metrics", "dimensions"):
            for row in export[family]:
                row["description"] = "-"  # A perfect grade has nothing to divide.
        own = [r for r in rubric.rules if not r.platforms or platform in r.platforms]
        seen = []
        for rules in (rubric.rules, own):
            chosen = dataclasses.replace(rubric, rules=type(rubric.rules)(rules))
            report = calc.grade(adapter.adapt(export, source="guard"), chosen)
            seen.append((report.overall_pct, [(c.name, c.pct) for c in report.categories]))
        if seen[0] != seen[1]:
            found.append(f"{platform}: the rules of the other platform change the grade")
    return found
