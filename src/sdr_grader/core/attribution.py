"""Read the attribution setting that CJA stores on each metric of a formula."""

from __future__ import annotations

from typing import Any


def allocation_model(node: Any) -> tuple[str | None, str | None]:
    """Return the model and its scope, e.g. ``("lastTouch", "visitors, 30 day lookback")``.

    CJA writes ``{"func": "metric", "name": ..., "allocation-model": {"func":
    "allocation-lastTouch", "expiration": {"context": "visitors"}, ...}}``.
    """
    model = node.get("allocation-model") if isinstance(node, dict) else None
    if not isinstance(model, dict) or not _text(model.get("func")):
        return None, None
    expiration = model.get("expiration")
    context = _text(model.get("context")) or (
        _text(expiration.get("context")) if isinstance(expiration, dict) else None
    )
    lookback = model.get("lookbackExpiration")
    period = None
    if isinstance(lookback, dict):
        count, unit = lookback.get("numPeriods"), _text(lookback.get("granularity"))
        if type(count) is int and unit:
            period = f"{count} {unit} lookback"
    scope = ", ".join(part for part in (context, period) if part)
    return model["func"].removeprefix("allocation-"), scope or None


def allocation_models(formula: Any) -> tuple[str | None, str | None]:
    """Return every distinct model and scope in a formula, in reading order.

    The caller has already limited the depth of the formula.
    """
    models: dict[str, None] = {}
    scopes: dict[str, None] = {}

    def visit(node: Any) -> None:
        if isinstance(node, dict):
            model, scope = allocation_model(node)
            if model:
                models[model] = None
            if scope:
                scopes[scope] = None
            for value in node.values():
                visit(value)
        elif isinstance(node, list):
            for item in node:
                visit(item)

    visit(formula)
    return "; ".join(models) or None, "; ".join(scopes) or None


def _text(value: Any) -> str | None:
    return value if isinstance(value, str) and value else None
