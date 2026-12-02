"""Coverage for input.detect.detect_platform and rules.registry edge cases.

Both modules are small, but the failure paths (non-dict input, unknown
platform, duplicate check registration, missing check lookup) are exactly
where future regressions hide if they go untested.
"""

from __future__ import annotations

import pytest

from _rule_test_helpers import impl
from sdr_grader.core.exceptions import UnknownPlatformError
from sdr_grader.input.detect import detect_platform
from sdr_grader.rules.engine import _applies_to_platform
from sdr_grader.rules.registry import get_check, register_check
from sdr_grader.rules.rubric import RuleDefinition

# ---------------------------------------------------------------------------
# detect_platform
# ---------------------------------------------------------------------------


def test_detect_rejects_non_dict_input():
    """A bare list / string / int isn't a valid snapshot shape."""
    with pytest.raises(UnknownPlatformError, match="not a JSON object"):
        detect_platform(["not", "a", "dict"])


def test_detect_bare_data_view_key_raises_unparseable_shape():
    """A top-level `data_view` key alone is not enough: the CJA adapter
    requires `metadata`, so this shape can never be parsed. detect_platform
    must raise rather than silently claim "cja" (dropped dead fallback)."""
    with pytest.raises(UnknownPlatformError, match="could not auto-detect"):
        detect_platform({"data_view": {"id": "dv_x"}})
    # camelCase variant is equally unparseable.
    with pytest.raises(UnknownPlatformError, match="could not auto-detect"):
        detect_platform({"dataView": {"id": "dv_x"}})


def test_detect_raises_when_no_platform_marker_found():
    """Snapshot with neither CJA nor AA markers must error out so the
    caller can ask the user to pass --platform explicitly."""
    with pytest.raises(UnknownPlatformError, match="could not auto-detect"):
        detect_platform({"unrelated": "shape"})


def test_detect_ambiguous_snapshot_raises():
    snap = {"metadata": {"Data View ID": "dv1"}, "report_suite": {"rsid": "rs1"}}
    with pytest.raises(UnknownPlatformError, match="both"):
        detect_platform(snap)


def test_detect_bare_data_view_key_is_not_enough():
    # The old fallback said "cja" for a shape the CJA adapter can't parse.
    with pytest.raises(UnknownPlatformError):
        detect_platform({"data_view": {}})


# ---------------------------------------------------------------------------
# registry
# ---------------------------------------------------------------------------


def test_register_check_re_registering_same_function_is_idempotent():
    """Registering the same function object twice under the same name (e.g.
    on module re-import in tests) must no-op rather than raise — modules
    sometimes get reloaded and we don't want that to corrupt the registry."""

    def shared(impl, ctx):
        return []

    decorator = register_check("__test_idempotent_check__")
    decorator(shared)
    # Second registration of the same function object hits the
    # `existing is fn` branch and returns without raising.
    decorator(shared)

    assert get_check("__test_idempotent_check__") is shared


def test_register_check_rejects_distinct_function_under_taken_name():
    """A name collision between two distinct check implementations is a
    bug worth a loud failure — packs would otherwise silently swap behavior."""

    @register_check("__test_collision_check__")
    def first(impl, ctx):
        return []

    with pytest.raises(ValueError, match="already registered"):

        @register_check("__test_collision_check__")
        def second(impl, ctx):
            return []


def test_get_check_unknown_name_raises_with_known_list():
    """KeyError message must include the known-checks list so the caller
    can spot a YAML typo without rereading the registry."""
    with pytest.raises(KeyError, match="no check function registered"):
        get_check("__no_such_check_anywhere__")


def test_platform_agnostic_rule_applies_to_any_implementation():
    rule = RuleDefinition(
        id="TEST-ANY",
        name="Platform agnostic",
        severity="low",
        platforms=[],
        check="unused-in-direct-test",
        category="schema_hygiene",
    )
    assert _applies_to_platform(rule, impl(platform="cja")) is True


@pytest.mark.parametrize("primary", [None, {}, "", []])
def test_detection_reads_the_same_report_suite_key_as_the_adapter(primary):
    # The adapter uses `report_suite` whenever the key is present, so
    # detection must not fall back to `reportSuite` and call it AA.
    snapshot = {
        "report_suite": primary,
        "reportSuite": {"rsid": "rs1", "name": "Main suite"},
        "dimensions": [],
        "metrics": [],
    }

    with pytest.raises(UnknownPlatformError, match="could not auto-detect platform"):
        detect_platform(snapshot)


# ---------------------------------------------------------------------------
# Diff snapshots from the generators are not the grader's input (#206)
# ---------------------------------------------------------------------------

AA_DIFF_SNAPSHOT = {
    "schema": "aa-sdr-snapshot/v4",
    "captured_at": "2026-01-01T00:00:00Z",
    "collected_components": ["dimensions", "metrics"],
    "components": {"dimensions": [], "metrics": []},
    "rsid": "prod_us",
}
CJA_DIFF_SNAPSHOT = {
    "snapshot_version": "2.0",
    "created_at": "2026-01-01T00:00:00Z",
    "data_view_id": "dv_prod_web",
    "data_view_name": "Prod Web",
    "owner": "someone",
    "description": "",
    "metrics": [],
    "dimensions": [],
    "metadata": {"tool_version": "3.14.1", "metrics_count": 0, "dimensions_count": 0},
}
AA_MESSAGE = (
    "this file is an aa_auto_sdr diff snapshot (written with --snapshot), which sdr-grader "
    "does not read; grade the SDR JSON file that aa_auto_sdr writes with --format json"
)
CJA_MESSAGE = AA_MESSAGE.replace("aa_auto_sdr", "cja_auto_sdr")


@pytest.mark.parametrize(
    ("snapshot", "message"),
    [(AA_DIFF_SNAPSHOT, AA_MESSAGE), (CJA_DIFF_SNAPSHOT, CJA_MESSAGE)],
    ids=["aa", "cja"],
)
@pytest.mark.parametrize("platform", [None, "aa", "cja"])
def test_a_diff_snapshot_is_named_and_the_right_file_is_given(snapshot, message, platform):
    from sdr_grader.core.exceptions import InvalidSnapshotError
    from sdr_grader.input.adapt import adapt_snapshot

    with pytest.raises(InvalidSnapshotError) as excinfo:
        adapt_snapshot(dict(snapshot), source="x.json", platform_override=platform)
    assert str(excinfo.value) == message


def test_a_diff_snapshot_message_does_not_echo_the_file(capsys):
    from sdr_grader.core.exceptions import InvalidSnapshotError
    from sdr_grader.input.adapt import adapt_snapshot

    for snapshot in (
        {**AA_DIFF_SNAPSHOT, "schema": "aa-sdr-snapshot/v9\x1b[31m", "rsid": "secret_suite"},
        {**CJA_DIFF_SNAPSHOT, "snapshot_version": "9.9", "data_view_id": "secret_view"},
    ):
        with pytest.raises(InvalidSnapshotError) as excinfo:
            adapt_snapshot(snapshot, source="x.json", platform_override=None)
        assert "secret" not in str(excinfo.value)
        assert "\x1b" not in str(excinfo.value)
        assert "v9" not in str(excinfo.value) and "9.9" not in str(excinfo.value)


@pytest.mark.parametrize(
    "snapshot",
    [
        # A gradeable file keeps its normal path even if it carries a marker key.
        {"schema": "aa-sdr-snapshot/v4", "report_suite": {"rsid": "r"}, "dimensions": [],
         "metrics": []},
        {"snapshot_version": "1.0", "data_view_id": "dv",
         "metadata": {"Data View ID": "dv"}, "dimensions": [], "metrics": []},
    ],
    ids=["aa", "cja"],
)  # fmt: skip
def test_a_gradeable_file_with_a_marker_key_is_still_graded(snapshot):
    from sdr_grader.input.adapt import adapt_snapshot

    assert adapt_snapshot(snapshot, source="x.json", platform_override=None).instance_id


@pytest.mark.parametrize(
    "snapshot",
    [
        {"schema": "something-else/v1"},
        {"schema": 4},
        {"snapshot_version": "1.0"},
        {"data_view_id": "dv"},
        {},
    ],
)
def test_other_unknown_shapes_keep_the_detection_error(snapshot):
    from sdr_grader.input.adapt import adapt_snapshot

    with pytest.raises(UnknownPlatformError, match="could not auto-detect platform"):
        adapt_snapshot(snapshot, source="x.json", platform_override=None)


@pytest.mark.parametrize("extra", [[], ["--platform", "aa"]])
def test_cli_names_a_diff_snapshot(tmp_path, capsys, extra):
    import json

    from sdr_grader.cli.exit_codes import RUNTIME_ERROR
    from sdr_grader.cli.main import main

    path = tmp_path / "prod_us.snapshot.json"
    path.write_text(json.dumps(AA_DIFF_SNAPSHOT), encoding="utf-8")
    html = tmp_path / "grade.html"
    assert main([str(path), "--output", str(html), *extra]) == RUNTIME_ERROR
    assert f"error: {AA_MESSAGE}" in capsys.readouterr().err
    assert not html.exists()


def test_a_non_object_input_is_not_a_diff_snapshot():
    from sdr_grader.input.detect import diff_snapshot_tool

    assert diff_snapshot_tool(["schema", "aa-sdr-snapshot/v4"]) is None
