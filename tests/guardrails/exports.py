"""One small export for each platform, with every key that a real exporter writes."""

from __future__ import annotations

import json
from typing import Any


def _cja_formula() -> dict[str, Any]:
    return {
        "func": "divide",
        "col1": {"func": "metric", "name": "metrics/orders", "allocation-model": {"func": "last"}},
        "col2": {
            "func": "segment",
            "segment_id": "s_app",
            "metric": {"func": "metric", "name": "metrics/visits"},
        },
    }


def _segment_definition() -> dict[str, Any]:
    return {
        "func": "segment",
        "version": [1, 0, 0],
        "container": {
            "func": "container",
            "context": "hits",
            "pred": {
                "func": "streq",
                "str": "home",
                "val": {"func": "attr", "name": "variables/page"},
            },
        },
    }


def cja_export() -> dict[str, Any]:
    row = {
        "description": "Orders that were paid for.",
        "owner": {"id": 1, "name": "A. Person"},
        "tags": '[{"id": 7, "name": "core"}]',
        "created": "2026-01-02T03:04:05Z",
        "modified": "2026-02-03T04:05:06Z",
    }
    setting = '{"enabled": true, "func": "allocation-lastTouch", "lookback": {"numPeriods": 30}}'
    return {
        "metadata": {
            "Data View ID": "dv_1",
            "Data View Name": "Web",
            "Generated Date & timestamp and timezone": "2026-05-20 10:56:29 PDT",
            "Tool Version": "3.18.0",
        },
        "metrics": [
            {
                **row,
                "id": "metrics/orders",
                "name": "Orders",
                "type": "int",
                "polarity": "positive",
                "attributionSetting": setting,
            },
            {**row, "id": "metrics/margin", "name": "Margin", "type": "decimal"},
        ],
        "dimensions": [
            {
                **row,
                "id": "variables/page",
                "name": "Page",
                "type": "string",
                # An exporter that runs with typed JSON writes the object itself.
                "persistenceSetting": {
                    "enabled": True,
                    "allocationModel": {
                        "func": "allocation-lastTouch",
                        "expiration": {
                            "func": "inactivity",
                            "granularity": "day",
                            "numPeriods": 30,
                        },
                    },
                    "lookback": {"granularity": "day", "numPeriods": 30},
                },
            },
            {
                **row,
                "id": "variables/df_1",
                "name": "Channel Group",
                "type": "string",
                "persistenceSetting": setting,
            },
        ],
        "derived_fields": {
            "summary": {"total_derived_fields": 1},
            "fields": [
                {
                    "component_id": "variables/df_1",
                    "component_name": "Channel Group",
                    "component_type": "Dimension",
                    "description": "Groups the channels.",
                    "inferred_output_type": "string",
                    "complexity_score": 3.5,
                    "functions_used": ["match"],
                    "component_references": ["variables/page"],
                    "schema_fields": ["web.page"],
                    "lookup_references": [],
                },
            ],
        },
        "calculated_metrics": {
            "summary": {"total_calculated_metrics": 1},
            "metrics": [
                {
                    **row,
                    "metric_id": "cm_1",
                    "metric_name": "Orders per Visit",
                    "approved": True,
                    "shared_to_count": 0,
                    "complexity_score": 4.0,
                    "formula_summary": "orders / visits",
                    "metric_references": ["orders"],
                    "segment_references": ["s_app"],
                    "dimension_references": ["variables/page"],
                    "definition_json": _cja_formula(),
                },
            ],
        },
        "segments": {
            "summary": {"total_segments": 1},
            "segments": [
                {
                    **row,
                    "segment_id": "s_app",
                    "segment_name": "App Hits",
                    "approved": True,
                    "shared_to_count": 0,
                    "container_type": "hits",
                    "nesting_depth": 2,
                    "dimension_references": ["page"],
                    "metric_references": [],
                    "other_segment_references": [],
                    "definition_json": _segment_definition(),
                },
            ],
        },
    }


def aa_export() -> dict[str, Any]:
    row = {
        "description": "Orders that were paid for.",
        "owner_id": 200,
        "tags": [{"id": 7, "name": "core"}],
        "created": "2026-01-02T03:04:05Z",
        "modified": "2026-02-03T04:05:06Z",
        "extra": {"publishingStatus": {"published": True}, "shares": []},
    }
    formula = {
        "func": "divide",
        "col1": {"func": "metric", "name": "metrics/orders"},
        "col2": {
            "func": "segment",
            "segment_id": "s_app",
            "metric": {"func": "metric", "name": "metrics/visits"},
        },
    }
    return {
        "report_suite": {"rsid": "suite1", "name": "Web", "currency": "USD"},
        "captured_at": "2026-05-20T10:56:29Z",
        "tool_version": "1.29.1",
        "dimensions": [
            {**row, "id": "variables/evar1", "name": "Campaign Code", "type": "string"},
            {**row, "id": "variables/page", "name": "Page", "type": "string"},
        ],
        "metrics": [
            {
                **row,
                "id": "metrics/orders",
                "name": "Orders",
                "type": "int",
                "polarity": "positive",
            },
            {**row, "id": "metrics/visits", "name": "Visits", "type": "int"},
        ],
        "calculated_metrics": [
            {
                **row,
                "id": "cm_1",
                "name": "Orders per Visit",
                "polarity": "positive",
                "attribution": None,
                "allocation": None,
                "complexity_score": 1.0,
                "definition": {"formula": formula, "func": "calc-metric"},
            },
        ],
        "segments": [
            {**row, "id": "s_app", "name": "App Hits", "definition": _segment_definition()},
        ],
        "classifications": [
            {"id": "c_1", "name": "Campaign Name", "parent": "variables/evar1"},
        ],
        "virtual_report_suites": [],
        "fetch_status": {"classifications": "healthy"},
    }


EXPORTS = {"cja": cja_export, "aa": aa_export}


def as_text(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False)


def with_plain_tags(node: Any) -> Any:
    """Write tag objects as names. How they are read is not the subject here."""
    if isinstance(node, dict):
        return {
            key: [tag["name"] if isinstance(tag, dict) else tag for tag in value]
            if key == "tags" and isinstance(value, list)
            else with_plain_tags(value)
            for key, value in node.items()
        }
    return [with_plain_tags(item) for item in node] if isinstance(node, list) else node
