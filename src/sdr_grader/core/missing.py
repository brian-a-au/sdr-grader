"""Say in words which kinds of component an export does not hold."""

from __future__ import annotations

from collections.abc import Iterable, Mapping


def describe_gaps(gaps: Mapping[str, str]) -> list[str]:
    """One clause per reason, e.g., "the export could not fetch the segments"."""

    def named(reason: str) -> list[str]:
        return [_label(family) for family, why in gaps.items() if why == reason]

    clauses = []
    if failed := named("failed"):
        clauses.append(f"the export could not fetch the {joined(failed, 'and')}")
    if left_out := named("left_out"):
        clauses.append(f"the export has no {joined(left_out, 'or')}")
    return clauses


def _label(family: str) -> str:
    # The dimensions and metrics of a CJA export hold its derived fields too. Only
    # the inventory, with what each field refers to, can be missing.
    return "derived field inventory" if family == "derived_fields" else family.replace("_", " ")


def joined(names: Iterable[str], word: str) -> str:
    names = list(names)
    return f" {word} ".join(filter(None, [", ".join(names[:-1]), names[-1]]))
