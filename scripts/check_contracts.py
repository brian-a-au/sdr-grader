#!/usr/bin/env python3
"""Lint rules of this repository that Ruff and mypy cannot express.

Each rule stands for a kind of bug that was fixed here more than once, or that
is hard to see in a review. `docs/GUARDRAILS.md` lists the bugs. A line that is
right all the same says why: ``# contract: allow SG05 a folder of our own``.

Usage: python3 scripts/check_contracts.py [PATH ...]
"""

from __future__ import annotations

import ast
import re
import sys
from collections.abc import Iterator
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TARGETS = ("src", "skills")

RULES = {
    "SG01": "json.load(s) keeps the last of two equal keys; pass object_pairs_hook",
    "SG02": "a child process needs a timeout, and an encoding when it is read as text",
    "SG03": "a whole percentage hides the real share; use the percentage helper",
    "SG04": "this date format follows the language of the machine; use render.dates",
    "SG05": "glob() reads a folder without permission as an empty one; use iterdir()",
    "SG06": "a file that a person made may start with a byte order mark; read it as utf-8-sig",
    "SG07": "this layer may not import that one (AGENTS.md, architectural rules)",
    "SG08": "a template may mark only its own style sheet as safe",
    "SG09": "a template uses a CSS class that no style sheet defines",
    "SG10": (
        "for a path out of reach this raises before Python 3.14 and says no after; use "
        "os.path to say no, or core.paths to raise"
    ),
}
_ALLOW = re.compile(r"#\s*contract:\s*allow\s+(SG\d\d)\s+\S")
_LOCALE_DIRECTIVE = re.compile(r"%[-#]?[aAbBcxXpZ]")
_PATH_TESTS = {"exists", "is_dir", "is_file", "is_symlink"}
_WHOLE_PERCENT = re.compile(r"\.0?%$")

# What each layer may import of the package. Every layer has to be here.
_LAYERS: dict[str, set[str]] = {
    "core": {"core", "render", "rules", "input"},
    "input": {"input", "core", "adapters"},
    "adapters": {"adapters", "core"},
    "rules": {"rules", "core", "render"},
    "render": {"render", "core"},
    "trend": {"trend", "core", "input", "render", "rules"},
    "cli": {"cli", "core", "input", "adapters", "render", "rules", "trend"},
}
# Modules that must stay free of the engine, though their neighbors use it.
_PRESENTATION = ("render/", "trend/renderer.py", "trend/models.py")
_ENGINE = ("sdr_grader.rules", "sdr_grader.core.grader", "sdr_grader.trend.runner")
# One module of the input layer that needs nothing else, so every layer may use it.
_SHARED = "sdr_grader.input.json_io"

Problem = tuple[int, str, str]


def _name(node: ast.AST) -> str:
    if isinstance(node, ast.Attribute):
        return f"{_name(node.value)}.{node.attr}"
    return node.id if isinstance(node, ast.Name) else "?"


def _constant(node: ast.AST | None) -> object:
    return node.value if isinstance(node, ast.Constant) else None


def _calls(tree: ast.AST) -> Iterator[Problem]:
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        name = _name(node.func)
        method = name.rsplit(".", 1)[-1]
        given = {keyword.arg: keyword.value for keyword in node.keywords}
        if name.lstrip("_") in {"json.loads", "json.load"} and "object_pairs_hook" not in given:
            yield node.lineno, "SG01", name
        if name in {"subprocess.run", "subprocess.check_output", "subprocess.check_call"}:
            as_text = _constant(given.get("text")) or _constant(given.get("universal_newlines"))
            if "timeout" not in given or (as_text and "encoding" not in given):
                yield node.lineno, "SG02", name
        if method in {"strftime", "strptime"}:
            formats = [value for arg in node.args if isinstance(value := _constant(arg), str)]
            if any(_LOCALE_DIRECTIVE.search(text) for text in formats):
                yield node.lineno, "SG04", method
        if method in {"glob", "rglob"} and isinstance(node.func, ast.Attribute):
            yield node.lineno, "SG05", method
        if method in _PATH_TESTS and "." in name and name != "os.path.exists":
            yield node.lineno, "SG10", method
        if method in {"read_text", "open", "decode"}:
            named = _constant(given.get("encoding"))
            first = _constant(node.args[0]) if node.args else None
            mode = first if method == "open" else None
            encoding = named or (first if method in {"read_text", "decode"} else None)
            writes = isinstance(mode, str) and set(mode) & set("wax")
            if encoding in {"utf-8", "utf8"} and not writes:
                yield node.lineno, "SG06", method


def _formats(tree: ast.AST) -> Iterator[Problem]:
    for node in ast.walk(tree):
        if isinstance(node, ast.FormattedValue) and isinstance(node.format_spec, ast.JoinedStr):
            spec = "".join(str(_constant(part) or "") for part in node.format_spec.values)
            if _WHOLE_PERCENT.search(spec):
                yield node.lineno, "SG03", spec
            elif _LOCALE_DIRECTIVE.search(spec):
                yield node.lineno, "SG04", spec


def _imports(tree: ast.AST, path: Path, *, whole_tree: ast.AST) -> Iterator[Problem]:
    parts = path.parts
    if "sdr_grader" not in parts:
        return
    inside = path.relative_to(Path(*parts[: parts.index("sdr_grader") + 1])).as_posix()
    if "/" not in inside:
        return
    layer = inside.split("/")[0]
    for node in ast.walk(whole_tree):
        modules = (
            [node.module or ""]
            if isinstance(node, ast.ImportFrom)
            else [alias.name for alias in node.names]
            if isinstance(node, ast.Import)
            else []
        )
        for module in modules:
            if not module.startswith("sdr_grader.") or module == _SHARED:
                continue
            target = module.split(".")[1]
            if layer not in _LAYERS:
                yield node.lineno, "SG07", f"{layer} is a new layer; add it to _LAYERS"
            elif target in _LAYERS and target not in _LAYERS[layer]:
                yield node.lineno, "SG07", f"{layer} imports {module}"
            elif inside.startswith(_PRESENTATION) and module.startswith(_ENGINE):
                yield node.lineno, "SG07", f"{inside} imports {module}"


def python_problems(path: Path, text: str) -> list[Problem]:
    tree = ast.parse(text, filename=str(path))
    allowed = {
        (number, match.group(1))
        for number, line in enumerate(text.splitlines(), start=1)
        for match in _ALLOW.finditer(line)
    }
    found = [*_calls(tree), *_formats(tree), *_imports(tree, path, whole_tree=tree)]
    # A reason may stand at the end of the line or on the line above.
    return sorted(
        p for p in found if (p[0], p[1]) not in allowed and (p[0] - 1, p[1]) not in allowed
    )


_SAFE = re.compile(r"\|\s*safe\b")
_SAFE_STYLE = re.compile(r"\{\{\s*\w*css\w*\s*\|\s*safe\s*\}\}")
_CLASS = re.compile(r'class="([^"]*)"')
# Classes that have no style on purpose: they only name a part for a reader of the page.
_BARE_CLASSES = {"sep"}
_EXPRESSION = re.compile(r"\{[{%].*?[%}]\}", re.DOTALL)


def template_problems(path: Path, text: str, styles: str) -> list[Problem]:
    found = []
    defined = _BARE_CLASSES | set(re.findall(r"\.(-?[A-Za-z_][\w-]*)", styles))
    for number, line in enumerate(text.splitlines(), start=1):
        if _SAFE.search(_SAFE_STYLE.sub("", line)):
            found.append((number, "SG08", line.strip()[:60]))
        for value in _CLASS.findall(line):
            # `sev-{{ level }}` leaves the fixed part `sev-`, which some class starts with.
            for name in _EXPRESSION.sub("\0", value).split():
                fixed = name.split("\0")[0]
                known = (
                    any(d.startswith(fixed) for d in defined) if "\0" in name else fixed in defined
                )
                if fixed and not known:
                    found.append((number, "SG09", name.replace("\0", "*")))
    return found


def check(root: Path = ROOT, targets: tuple[str, ...] = TARGETS) -> list[str]:
    """Return every problem as ``path:line: code message (detail)``."""
    found = []
    folders = [root / target for target in targets if (root / target).exists()]
    for folder in folders:
        for path in sorted(folder.rglob("*.py")):
            for line, code, detail in python_problems(path, path.read_text(encoding="utf-8")):
                found.append(f"{path.relative_to(root)}:{line}: {code} {RULES[code]} ({detail})")
        styles = "\n".join(
            path.read_text(encoding="utf-8")
            for pattern in ("*.css", "renderer.py")
            for path in sorted(folder.rglob(pattern))
        )
        for path in sorted(folder.rglob("*.j2")):
            for line, code, detail in template_problems(
                path, path.read_text(encoding="utf-8"), styles
            ):
                found.append(f"{path.relative_to(root)}:{line}: {code} {RULES[code]} ({detail})")
    return found


def main(argv: list[str]) -> int:
    found = check(ROOT, tuple(argv) or TARGETS)
    for problem in found:
        print(problem)
    print(f"{len(found)} contract problems" if found else "contracts hold")
    return 1 if found else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
