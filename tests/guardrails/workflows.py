"""Rules for every GitHub workflow of the repository."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import yaml

STATUS = re.compile(r"\b(?:always|cancelled|failure)\(\)")


# Jobs that are meant to be skipped together with a job before them.
MEANT_TO_SKIP = {
    ("release-soak.yml", "config"): "no release is under observation",
    ("release.yml", "check-dist"): "a recovery run checks the pair that it recovers",
}


def _jobs(root: Path) -> dict[str, dict[str, Any]]:
    return {
        path.name: yaml.safe_load(path.read_text(encoding="utf-8")).get("jobs") or {}
        for path in sorted((root / ".github" / "workflows").glob("*.yml"))
    }


def _needs(job: dict[str, Any]) -> list[str]:
    needs = job.get("needs") or []
    return [needs] if isinstance(needs, str) else list(needs)


def skipped_ancestors(root: Path) -> list[str]:
    """GitHub skips a job when any job before it was skipped, however far back."""
    found = []
    for name, jobs in _jobs(root).items():

        def ancestors(job: str, jobs: dict[str, Any] = jobs) -> set[str]:
            direct = set(_needs(jobs[job]))
            return direct.union(*(ancestors(parent) for parent in direct)) if direct else set()

        for job, body in jobs.items():
            conditional = {a for a in ancestors(job) if jobs[a].get("if") is not None}
            conditional -= {a for a in conditional if (name, a) in MEANT_TO_SKIP}
            if (name, job) in MEANT_TO_SKIP or ancestors(job) & {
                parent for file, parent in MEANT_TO_SKIP if file == name
            }:
                continue
            if conditional and not STATUS.search(str(body.get("if") or "")):
                found.append(
                    f"{name}: {job} is skipped without a word when {sorted(conditional)} are"
                )
    return found


def badges(root: Path) -> list[str]:
    """A badge names a workflow that exists and has a name in lower case, as all badges do."""
    readme = (root / "README.md").read_text(encoding="utf-8")
    names = {
        path.name: yaml.safe_load(path.read_text(encoding="utf-8")).get("name")
        for path in (root / ".github" / "workflows").glob("*.yml")
    }
    found = []
    for file in re.findall(r"actions/workflows/([\w.-]+)/badge\.svg", readme):
        name = names.get(file)
        if name is None:
            found.append(f"README has a badge for {file}, which does not exist")
        elif name != str(name).lower():
            found.append(f"the badge for {file} says {name!r}")
    return found


def frozen_versions(root: Path) -> list[str]:
    """A script that serves every release does not name one of them."""
    text = (root / "src" / "sdr_grader" / "__init__.py").read_text(encoding="utf-8")
    version = re.search(r'__version__ = "([\d.]+)', text)[1]
    major = version.split(".")[0]
    found = []
    for folder in (root / ".github" / "scripts", root / ".github" / "actions"):
        for path in sorted(folder.rglob("*")):
            if path.suffix not in {".py", ".yml", ".sh"}:
                continue
            for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
                if re.search(rf"sdr[-_]grader[-_ ]v?{major}\.\d+\.\d+", line):
                    found.append(f"{path.relative_to(root)}:{number} names one release")
    return found


# What a command or an action needs from the token of its job.
GRANTS = {
    "code-scanning/alerts": ("security-events", "read"),
    "dependabot/alerts": ("vulnerability-alerts", "read"),
    "gh attestation verify": ("attestations", "read"),
    "gh release edit": ("contents", "write"),
    "gh release create": ("contents", "write"),
    "/actions/runs": ("actions", "read"),
    "/actions/workflows": ("actions", "read"),
    "actions/attest-build-provenance": ("attestations", "write"),
    "pypa/gh-action-pypi-publish": ("id-token", "write"),
}


def _text(value: Any) -> str:
    return yaml.safe_dump(value, width=1_000_000)


def _ancestors(jobs: dict[str, Any], job: str) -> set[str]:
    direct = set(_needs(jobs[job]))
    return direct.union(*(_ancestors(jobs, parent) for parent in direct))


def permissions(root: Path) -> list[str]:
    """A job has each permission that its commands need, also those in local actions."""
    found = []
    for path in sorted((root / ".github" / "workflows").glob("*.yml")):
        workflow = yaml.safe_load(path.read_text(encoding="utf-8"))
        for job, body in (workflow.get("jobs") or {}).items():
            granted = body.get("permissions", workflow.get("permissions")) or {}
            if isinstance(granted, str):
                continue
            text = _text(body)
            for action in sorted(set(re.findall(r"uses: \./(\S+)", text))):
                text += (root / action / "action.yml").read_text(encoding="utf-8")
            for command, (scope, level) in GRANTS.items():
                if command in text and granted.get(scope) not in {level, "write"}:
                    found.append(f"{path.name}: {job} uses {command} without {scope}: {level}")
    return found


def announced_last(root: Path) -> list[str]:
    """A release is made public only after a job has checked what PyPI serves."""
    found = []
    for name, jobs in _jobs(root).items():
        texts = {job: _text(body) for job, body in jobs.items()}
        uploads = {job for job, text in texts.items() if "pypa/gh-action-pypi-publish" in text}
        for job, text in texts.items():
            before = _ancestors(jobs, job)
            if "--draft=false" in text and not any(
                uploads & _ancestors(jobs, middle) for middle in before
            ):
                found.append(f"{name}: {job} announces a release that no job has checked")
    return found


def interpreters(root: Path) -> list[str]:
    """The interpreter of a virtual environment is a link that leads out of it."""
    return [
        f"{path.relative_to(root)} resolves sys.executable; use sys.prefix"
        for folder in (root / ".github", root / "scripts")
        for path in sorted(folder.rglob("*"))
        if path.suffix in {".py", ".yml", ".sh"}
        and "sys.executable).resolve()" in path.read_text(encoding="utf-8")
    ]


RULES = (skipped_ancestors, badges, frozen_versions, permissions, announced_last, interpreters)
