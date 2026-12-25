"""Iterative structure budgets for untrusted snapshot and definition JSON."""

from __future__ import annotations

import re
from typing import Any

from sdr_grader.core.exceptions import InvalidSnapshotError

MAX_STRUCTURE_DEPTH = 100
MAX_STRUCTURE_NODES = 1_000_000
MAX_DEFINITION_NODES = 10_000
_SURROGATE_RE = re.compile(r"[\ud800-\udfff]")
_PLAIN_SCALARS = frozenset({bool, int, float})


def measure_structure(value: Any) -> tuple[int, int]:
    """Return ``(node_count, maximum_depth)`` without recursive Python calls."""
    nodes = 0
    maximum_depth = 0
    stack: list[tuple[Any, int]] = [(value, 0)]
    while stack:
        node, depth = stack.pop()
        nodes += 1
        maximum_depth = max(maximum_depth, depth)
        if isinstance(node, dict):
            stack.extend((child, depth + 1) for child in node.values())
        elif isinstance(node, list):
            stack.extend((child, depth + 1) for child in node)
    return nodes, maximum_depth


def validate_snapshot_structure(value: Any, *, label: str) -> None:
    """Reject a snapshot that exceeds the public input structure budget."""
    _validate_structure(
        value,
        label=label,
        max_depth=MAX_STRUCTURE_DEPTH,
        max_nodes=MAX_STRUCTURE_NODES,
    )


def validate_decoded_structure(value: Any, *, label: str) -> None:
    """Reject decoded embedded JSON outside the tighter structure budget."""
    _validate_structure(
        value,
        label=label,
        max_depth=MAX_STRUCTURE_DEPTH,
        max_nodes=MAX_DEFINITION_NODES,
    )


def validate_definition_structure(value: Any, *, label: str) -> None:
    """Compatibility wrapper for decoded formula and segment definitions."""
    validate_decoded_structure(value, label=label)


def validate_unicode_scalars(value: Any, *, label: str) -> None:
    """Reject surrogate code points in JSON-like string values and mapping keys.

    This walk intentionally adds no size or depth budget. It is used for
    embedded JSON that has already passed the outer snapshot budget.
    """
    stack = [value]
    while stack:
        node = stack.pop()
        _validate_string(node, label=label)
        if isinstance(node, dict):
            for key in node:
                _validate_string(key, label=label)
            stack.extend(node.values())
        elif isinstance(node, list):
            stack.extend(node)


def _validate_string(value: Any, *, label: str) -> None:
    # Surrogates are never ASCII, and isascii() is O(1) on CPython strings.
    if isinstance(value, str) and not value.isascii() and _SURROGATE_RE.search(value):
        raise InvalidSnapshotError(f"{label} contains a Unicode surrogate code point")


def _validate_structure(
    value: Any,
    *,
    label: str,
    max_depth: int,
    max_nodes: int,
) -> None:
    # Nearly every value is clean, so a cheap pass settles it. The walk below
    # reports the error when there is one, and it alone decides which.
    if _is_plainly_valid(value, max_depth=max_depth, max_nodes=max_nodes):
        return
    nodes = 0
    stack: list[tuple[Any, int]] = [(value, 0)]
    while stack:
        node, depth = stack.pop()
        if depth > max_depth:
            raise InvalidSnapshotError(
                f"{label} exceeds the maximum structure depth of {max_depth}"
            )
        nodes += 1
        if nodes > max_nodes:
            raise InvalidSnapshotError(f"{label} exceeds the maximum of {max_nodes:,} nodes")
        _validate_string(node, label=label)
        if isinstance(node, dict):
            for key in node:
                _validate_string(key, label=label)
            stack.extend((child, depth + 1) for child in node.values())
        elif isinstance(node, list):
            stack.extend((child, depth + 1) for child in node)


def _is_plainly_valid(value: Any, *, max_depth: int, max_nodes: int) -> bool:
    """Return whether plain decoded JSON is certain to pass ``_validate_structure``.

    Walks one depth level at a time, so no depth is stored per node. False means
    "not certain", e.g. for a dict subclass or a non-string key, and the caller
    must run the full walk.
    """
    level = [value]
    # Counted before a container is opened, so a level never outgrows the budget.
    room = max_nodes - 1
    depth = 0
    while level:
        if depth > max_depth or room < 0:
            return False
        children: list[Any] = []
        for node in level:
            kind = type(node)
            if kind is str:
                if not node.isascii() and _SURROGATE_RE.search(node):
                    return False
            elif kind is dict:
                for key in node:
                    if type(key) is not str or (not key.isascii() and _SURROGATE_RE.search(key)):
                        return False
                room -= len(node)
                if room < 0:
                    return False
                children += node.values()
            elif kind is list:
                room -= len(node)
                if room < 0:
                    return False
                children += node
            elif node is not None and kind not in _PLAIN_SCALARS:
                return False
        level = children
        depth += 1
    return True
