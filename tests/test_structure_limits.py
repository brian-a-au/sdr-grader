"""Exact boundary tests for hostile JSON structure budgets."""

from __future__ import annotations

import tracemalloc
from collections import OrderedDict

import pytest
from hypothesis import given
from hypothesis import strategies as st

from sdr_grader.core import structure_limits
from sdr_grader.core.exceptions import InvalidSnapshotError
from sdr_grader.core.structure_limits import (
    MAX_DEFINITION_NODES,
    MAX_STRUCTURE_DEPTH,
    MAX_STRUCTURE_NODES,
    measure_structure,
    validate_decoded_structure,
    validate_definition_structure,
    validate_snapshot_structure,
    validate_unicode_scalars,
)


def _nested(depth: int):
    node = 0
    for _ in range(depth):
        node = {"child": node}
    return node


def test_measure_structure_counts_mixed_containers_iteratively():
    value = {
        "items": [
            1,
            {"nested": [2, 3]},
        ]
    }

    assert measure_structure(value) == (7, 4)


def test_snapshot_depth_boundary_accepts_100_and_rejects_101():
    validate_snapshot_structure(_nested(MAX_STRUCTURE_DEPTH), label="test snapshot")

    with pytest.raises(InvalidSnapshotError, match=r"test snapshot.*depth.*100"):
        validate_snapshot_structure(_nested(MAX_STRUCTURE_DEPTH + 1), label="test snapshot")


def test_snapshot_node_boundary_accepts_the_limit_and_rejects_next():
    validate_snapshot_structure([0] * (MAX_STRUCTURE_NODES - 1), label="test snapshot")

    with pytest.raises(
        InvalidSnapshotError, match=rf"test snapshot.*{MAX_STRUCTURE_NODES:,} nodes"
    ):
        validate_snapshot_structure([0] * MAX_STRUCTURE_NODES, label="test snapshot")


def test_snapshot_budget_admits_data_views_well_beyond_the_largest_observed():
    # The largest private-corpus snapshot is about 130,000 nodes (3,772
    # components). A data view several times larger must still grade.
    from sdr_grader.adapters.cja import adapt

    snapshot = {
        "metadata": {"Data View ID": "dv_large"},
        "metrics": [{"id": f"metrics/m{i}", "name": f"Metric {i}"} for i in range(150_000)],
        "dimensions": [],
    }
    assert measure_structure(snapshot)[0] > 450_000

    impl = adapt(snapshot, source="large.json")

    assert len(impl.metrics) == 150_000


def test_definition_node_boundary_accepts_10000_and_rejects_next():
    validate_definition_structure([0] * (MAX_DEFINITION_NODES - 1), label="test definition")

    with pytest.raises(InvalidSnapshotError, match=r"test definition.*10,000 nodes"):
        validate_definition_structure([0] * MAX_DEFINITION_NODES, label="test definition")


def test_decoded_structure_node_boundary_accepts_10000_and_rejects_next():
    validate_decoded_structure([0] * (MAX_DEFINITION_NODES - 1), label="test decoded JSON")

    with pytest.raises(InvalidSnapshotError, match=r"test decoded JSON.*10,000 nodes"):
        validate_decoded_structure([0] * MAX_DEFINITION_NODES, label="test decoded JSON")


def test_decoded_structure_depth_boundary_accepts_100_and_rejects_101():
    validate_decoded_structure(_nested(MAX_STRUCTURE_DEPTH), label="test decoded JSON")

    with pytest.raises(InvalidSnapshotError, match=r"test decoded JSON.*depth.*100"):
        validate_decoded_structure(
            _nested(MAX_STRUCTURE_DEPTH + 1),
            label="test decoded JSON",
        )


@pytest.mark.parametrize(
    "value",
    [
        {"value": "\ud800"},
        {"\udfff": "value"},
        ["safe", {"nested": "\udabc"}],
    ],
)
def test_snapshot_structure_rejects_surrogate_code_points_without_echoing_them(value):
    with pytest.raises(InvalidSnapshotError, match=r"test snapshot.*surrogate") as exc_info:
        validate_snapshot_structure(value, label="test snapshot")

    assert not any(0xD800 <= ord(character) <= 0xDFFF for character in str(exc_info.value))


def test_snapshot_structure_accepts_valid_non_bmp_unicode_without_changing_counts():
    value = {"emoji-😀": ["café", "東京", "😀"]}

    validate_snapshot_structure(value, label="test snapshot")

    assert measure_structure(value) == (5, 2)


class _CountingPattern:
    def __init__(self, pattern):
        self.pattern = pattern
        self.searched: list[str] = []

    def search(self, value: str):
        self.searched.append(value)
        return self.pattern.search(value)


@pytest.mark.parametrize(
    "validate",
    [validate_snapshot_structure, validate_decoded_structure, validate_unicode_scalars],
)
def test_surrogate_scan_skips_ascii_strings_and_keys(monkeypatch, validate):
    counting = _CountingPattern(structure_limits._SURROGATE_RE)
    monkeypatch.setattr(structure_limits, "_SURROGATE_RE", counting)

    validate({"ascii-key": ["plain", "café"], "東京": "value"}, label="test snapshot")

    assert sorted(counting.searched) == ["café", "東京"]


_TEXT = st.sampled_from(["a", "b", "é", "😀", "\ud800", "x\udfff"])
_VALUES = st.recursive(
    st.none() | st.booleans() | st.integers() | st.floats() | _TEXT,
    lambda children: (
        st.lists(children, max_size=4)
        | st.dictionaries(_TEXT | st.integers(), children, max_size=4)
        | st.dictionaries(_TEXT, children, max_size=3).map(OrderedDict)
        | st.tuples(children, children)
    ),
    max_leaves=20,
)


def _outcome(value, max_depth, max_nodes):
    try:
        structure_limits._validate_structure(
            value, label="test snapshot", max_depth=max_depth, max_nodes=max_nodes
        )
    except InvalidSnapshotError as exc:
        return str(exc)
    return None


@given(_VALUES, st.integers(0, 6), st.integers(1, 25))
def test_quick_pass_never_changes_the_outcome(value, max_depth, max_nodes):
    actual = _outcome(value, max_depth, max_nodes)
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(structure_limits, "_is_plainly_valid", lambda *_args, **_kwargs: False)
        assert actual == _outcome(value, max_depth, max_nodes)


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        # Two problems at once: the error is the one that the full walk meets first.
        ([[["deep"]], "\ud800"], "contains a Unicode surrogate code point"),
        (["\ud800", [["deep"]]], "exceeds the maximum structure depth of 2"),
    ],
)
def test_first_of_two_problems_is_reported(value, expected):
    assert _outcome(value, 2, 100) == f"test snapshot {expected}"


@pytest.mark.parametrize("value", [OrderedDict(a=1), {1: "a"}, [("a",)]])
def test_values_that_json_cannot_decode_to_get_the_full_walk(value):
    assert not structure_limits._is_plainly_valid(value, max_depth=100, max_nodes=100)


def test_quick_pass_opens_no_container_beyond_the_budget():
    # The shared list would add two billion entries to the next level.
    shared = [0] * 2_000
    wide = [[shared] * 990 for _ in range(1_000)]
    tracemalloc.start()
    try:
        before = tracemalloc.get_traced_memory()[0]
        tracemalloc.reset_peak()
        assert not structure_limits._is_plainly_valid(wide, max_depth=100, max_nodes=1_000_000)
        growth = tracemalloc.get_traced_memory()[1] - before
    finally:
        tracemalloc.stop()

    assert growth < 30_000_000
