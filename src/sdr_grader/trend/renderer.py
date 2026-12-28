"""Render a TrendReport to a single self-contained HTML file.

Visual register matches the main report: warm off-white
background, publication-serif body, monospace IDs, severity-colored
accents only. Sparklines are server-side SVG; no JS, no CDN.
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

from jinja2 import Environment, FileSystemLoader, StrictUndefined, Template
from markupsafe import Markup

from sdr_grader.core.timeparse import to_utc
from sdr_grader.render.color_packs import ColorPack, resolve_color_pack
from sdr_grader.render.dates import human_date
from sdr_grader.render.distribution import CATEGORY_DISPLAY
from sdr_grader.render.renderer import (
    _renderer_color_value,
    _serialize_renderer_color_css,
)
from sdr_grader.trend.models import TrendPoint, TrendReport

_HERE = Path(__file__).parent
_RENDER_DIR = _HERE.parent / "render"
_TEMPLATES = _HERE / "templates"
_STATIC = _RENDER_DIR / "static"


@lru_cache(maxsize=1)
def _template() -> Template:
    env = Environment(
        loader=FileSystemLoader(str(_TEMPLATES)),
        autoescape=True,
        undefined=StrictUndefined,
        trim_blocks=False,
        lstrip_blocks=False,
    )
    return env.get_template("trend.html.j2")


@lru_cache(maxsize=1)
def _css() -> str:
    # contract: allow SG06 a file of this package
    return (_STATIC / "report.css").read_text(encoding="utf-8") + "\n" + _trend_css()


@dataclass(frozen=True)
class _CategoryTrace:
    name: str
    points: list[int]              # one pct value per snapshot
    latest_pct: int
    delta: int                     # latest - first


def render_trend(trend: TrendReport, color_pack: str = "default") -> str:
    pack = resolve_color_pack(color_pack)
    template = _template()
    css = Markup(_css())  # noqa: S704
    color_pack_css = Markup(_serialize_renderer_color_css(pack))  # noqa: S704
    view = _build_view(trend, pack)
    return template.render(
        trend=view,
        css=css,
        color_pack_code=pack.code,
        color_pack_css=color_pack_css,
    )


# ---------------------------------------------------------------------------
# View assembly
# ---------------------------------------------------------------------------


def _build_view(
    trend: TrendReport,
    color_pack: ColorPack | None = None,
) -> dict[str, Any]:
    pack = color_pack or resolve_color_pack("default")
    if not trend.points:
        raise ValueError(
            "TrendReport has no points; a trend needs at least one graded snapshot"
        )
    points = trend.points
    pct_series = [p.report.overall_pct for p in points]
    overall_first = pct_series[0]
    overall_latest = pct_series[-1]
    overall_delta = overall_latest - overall_first

    category_traces = _category_traces(trend)
    appeared, disappeared = _findings_churn(trend)

    # Rows render in the same union order the table header uses, so a
    # snapshot missing a category yields an empty cell instead of
    # shifting every later value left (spec F26).
    trace_slugs = [trace.name for trace in category_traces]
    rows = []
    for p in points:
        pct_by_slug = _slug_pcts(p.report)
        iso, human = _point_dates(p)
        rows.append(
            {
                "iso": iso,
                "human": human,
                "grade": p.report.grade,
                "overall_pct": p.report.overall_pct,
                "finding_count": len(p.report.findings),
                "categories": [
                    {"pct": pct_by_slug.get(slug)} for slug in trace_slugs
                ],
            }
        )

    return {
        "instance_id": trend.instance_id,
        "instance_name": trend.instance_name,
        "platform": trend.platform.upper(),
        "pack": trend.pack,
        "pack_version": trend.pack_version,
        "first_iso": rows[0]["iso"],
        "latest_iso": rows[-1]["iso"],
        "snapshot_count": len(points),
        "overall_pct_series": pct_series,
        "overall_first": overall_first,
        "overall_latest": overall_latest,
        "overall_delta": overall_delta,
        "overall_latest_grade": trend.latest.report.grade,
        "overall_sparkline": _pack_sparkline_svg(
            pct_series,
            width=480,
            height=80,
            color_pack=pack,
        ),
        "category_traces": [
            {
                "slug": trace.name,
                "display": CATEGORY_DISPLAY.get(trace.name, trace.name),
                "latest_pct": trace.latest_pct,
                "delta": trace.delta,
                "delta_class": _delta_class(trace.delta),
                "sparkline": _pack_sparkline_svg(
                    trace.points,
                    width=180,
                    height=44,
                    color_pack=pack,
                ),
            }
            for trace in category_traces
        ],
        "rows": rows,
        "not_assessed": _not_assessed(trend),
        "appeared_findings": appeared,
        "disappeared_findings": disappeared,
        "delta_class": _delta_class(overall_delta),
    }


def _slug_pcts(report: Any) -> dict[str, int]:
    """Build an insertion-ordered, first-wins slug-to-pct map."""
    out: dict[str, int] = {}
    for category in report.categories:
        out.setdefault(_category_slug(category.name), category.pct)
    return out


def _category_traces(trend: TrendReport) -> list[_CategoryTrace]:
    """Build one trace per category present across the series.

    Each per-snapshot Report.categories may have a subset of the slug
    inventory (depending on rubric weights), so we union across the series
    and pad missing pcts with the previous known value.
    """
    series_categories = [_slug_pcts(p.report) for p in trend.points]

    seen_slugs: list[str] = []
    for slugs in series_categories:
        for slug in slugs:
            if slug not in seen_slugs:
                seen_slugs.append(slug)

    traces: list[_CategoryTrace] = []
    for slug in seen_slugs:
        points: list[int] = []
        for snap in series_categories:
            value = snap.get(slug)
            if value is None and points:
                value = points[-1]
            elif value is None:
                value = 0
            points.append(value)
        traces.append(
            _CategoryTrace(
                name=slug,
                points=points,
                latest_pct=points[-1],
                delta=points[-1] - points[0],
            )
        )
    return traces


def _findings_churn(trend: TrendReport) -> tuple[list[str], list[str]]:
    """Compare first and latest snapshot finding sets.

    appeared = in latest but not in first.
    disappeared = in first but not in latest.

    A finding is left out when the other snapshot could not show it: its rule was
    skipped there, or the export lacked a kind of component that the rule reads.
    """
    first, latest = trend.first.report, trend.latest.report
    in_first = {f.id for f in first.findings}
    in_latest = {f.id for f in latest.findings}
    appeared = sorted(in_latest - in_first - _not_comparable(first, latest))
    disappeared = sorted(in_first - in_latest - _not_comparable(latest, first))
    return appeared, disappeared


def _not_comparable(report: Any, other: Any) -> set[str]:
    skipped = {rule_id for one in report.methodology.skipped for rule_id in one.ids}
    lacking = {
        rule_id
        for rule_id, kinds in report.rule_gaps.items()
        if set(kinds) - set(other.rule_gaps.get(rule_id, ()))
    }
    return skipped | lacking


def _not_assessed(trend: TrendReport) -> list[dict[str, str]]:
    """The rules without evidence, with the snapshots in which that was so."""
    dates: dict[tuple[str, str], list[str]] = {}
    for point in trend.points:
        ids_by_reason: dict[str, list[str]] = {}
        for one in point.report.methodology.skipped:
            if one.reason.startswith("Not assessed"):
                ids_by_reason.setdefault(one.reason, []).extend(one.ids)
        for reason, ids in ids_by_reason.items():
            dates.setdefault((", ".join(sorted(ids)), reason), []).append(_point_dates(point)[0])
    return [
        {
            "ids": ids,
            "reason": reason.removeprefix("Not assessed: "),
            "dates": "every snapshot" if len(when) == len(trend.points) else ", ".join(when),
        }
        for (ids, reason), when in dates.items()
    ]


# ---------------------------------------------------------------------------
# SVG sparkline
# ---------------------------------------------------------------------------


def sparkline_svg(
    values: list[int],
    *,
    width: int,
    height: int,
) -> Markup:
    """Static SVG line over a 0-100 y-domain, suitable for inline embedding."""
    return _sparkline_svg_with_pack(values, width=width, height=height, color_pack=None)


def _sparkline_svg_with_pack(
    values: list[int],
    *,
    width: int,
    height: int,
    color_pack: ColorPack | None,
) -> Markup:
    """Render a sparkline with either legacy literals or validated pack roles."""
    if color_pack is None:
        chart_primary = "#1a1a1a"
        chart_secondary = "#8a8a82"
        chart_grid = "#d8d6cf"
        severity_critical = "#8b2a1f"
        severity_high = "#b8651a"
    else:
        chart_primary = color_pack.roles["chart-primary"]
        chart_secondary = _renderer_color_value(color_pack, "chart-secondary")
        chart_grid = _renderer_color_value(color_pack, "chart-grid")
        severity_critical = _renderer_color_value(color_pack, "severity-critical")
        severity_high = _renderer_color_value(color_pack, "severity-high")

    if not values:
        return Markup(  # noqa: S704 only numbers and our own colors
            f'<svg viewBox="0 0 {width} {height}" '
            'xmlns="http://www.w3.org/2000/svg"></svg>'
        )
    pad_x = 8
    pad_y = 8
    inner_w = max(width - pad_x * 2, 1)
    inner_h = max(height - pad_y * 2, 1)
    last_idx = max(len(values) - 1, 1)

    def project(i: int, v: int) -> tuple[float, float]:
        x = pad_x + (i / last_idx) * inner_w
        y = pad_y + (1 - max(0, min(100, v)) / 100) * inner_h
        return x, y

    points = [project(i, v) for i, v in enumerate(values)]
    polyline = " ".join(f"{x:.1f},{y:.1f}" for x, y in points)
    last_x, last_y = points[-1]
    first_x, first_y = points[0]

    bar_color = chart_primary
    if values[-1] < 60:
        bar_color = severity_critical
    elif values[-1] < 70:
        bar_color = severity_high

    return Markup(  # noqa: S704 only numbers and our own colors
        f'<svg viewBox="0 0 {width} {height}" xmlns="http://www.w3.org/2000/svg" '
        'role="img" aria-label="Trend sparkline">'
        f'<rect x="0" y="0" width="{width}" height="{height}" fill="none"/>'
        f'<line x1="{pad_x}" y1="{height - pad_y}" x2="{width - pad_x}" '
        f'y2="{height - pad_y}" stroke="{chart_grid}"/>'
        f'<polyline fill="none" stroke="{bar_color}" stroke-width="1.6" '
        f'points="{polyline}"/>'
        f'<circle cx="{first_x:.1f}" cy="{first_y:.1f}" r="2" '
        f'fill="{chart_secondary}"/>'
        f'<circle cx="{last_x:.1f}" cy="{last_y:.1f}" r="3" fill="{bar_color}"/>'
        "</svg>"
    )


def _pack_sparkline_svg(
    values: list[int],
    *,
    width: int,
    height: int,
    color_pack: ColorPack,
) -> Markup:
    """Pass resolved semantic colors explicitly into render-only trend SVG."""
    if color_pack.code == "default":
        # Preserve the pre-feature SVG bytes; CSS color spelling is irrelevant
        # visually, but this renderer has an established deterministic contract.
        return sparkline_svg(values, width=width, height=height)
    return _sparkline_svg_with_pack(
        values,
        width=width,
        height=height,
        color_pack=color_pack,
    )


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _category_slug(display_name: str) -> str:
    return display_name.lower().replace(" ", "_")


def _delta_class(delta: int) -> str:
    if delta > 0:
        return "trend-up"
    if delta < 0:
        return "trend-down"
    return "trend-flat"


def _point_dates(point: TrendPoint) -> tuple[str, str]:
    """Return ISO and human dates after converting the raw timestamp once."""
    utc = to_utc(point.timestamp)
    return utc.date().isoformat(), human_date(utc)


# ---------------------------------------------------------------------------
# Trend-only CSS additions (appended to the main report.css)
# ---------------------------------------------------------------------------


def _trend_css() -> str:
    return """
/* --- trend-specific additions --- */
/* Container + header: values mirror report.css (.page, .eyebrow, h1,
   metadata strip) so the trend page shares the main report's register. */
.report { max-width: 880px; margin: 0 auto; padding: 56px 48px 96px; }
@media (max-width: 720px) { .report { padding: 32px 20px 64px; } }
.report-header { margin-bottom: 40px; }
.header-row { display: flex; justify-content: space-between; align-items: flex-start; gap: 24px; }
.kicker { font-family: 'Söhne', 'Inter', system-ui, sans-serif; font-size: 11px; font-weight: 500; letter-spacing: 0.14em; text-transform: uppercase; color: var(--sdr-text-muted); margin: 0 0 12px 0; }
.instance-name { font-family: 'Charter','Iowan Old Style',Georgia,serif; font-weight: 500; font-size: 36px; line-height: 1.15; letter-spacing: -0.01em; margin: 0 0 8px 0; }
.instance-meta { font-family: 'Söhne', 'Inter', system-ui, sans-serif; font-size: 13px; color: var(--sdr-text-muted); margin: 0; }
.grade-block { text-align: right; flex-shrink: 0; }
.grade-letter { font-family: 'Charter','Iowan Old Style',Georgia,serif; font-size: 56px; font-weight: 600; line-height: 1; }
.grade-pct { font-family: 'Söhne', 'Inter', system-ui, sans-serif; font-size: 14px; color: var(--sdr-text-primary); margin-top: 4px; }
.grade-meta { font-family: 'Söhne', 'Inter', system-ui, sans-serif; font-size: 11px; color: var(--sdr-text-muted); margin-top: 4px; }
.delta { font-family: 'Söhne', 'Inter', sans-serif; font-size: 11px; }
.delta.trend-up { color: var(--sdr-report-trend-up); }
.delta.trend-down { color: var(--sdr-report-trend-down); }
.delta.trend-flat { color: var(--sdr-report-trend-flat); }
.trend-grid { display: grid; grid-template-columns: repeat(2, 1fr); gap: 24px; margin: 24px 0; }
.trend-card { padding: 16px 20px; background: var(--sdr-report-trend-card); border-radius: 6px; }
.trend-card h3 { margin: 0 0 4px 0; font-size: 12px; letter-spacing: 0.06em; text-transform: uppercase; color: var(--sdr-text-muted); font-family: 'Söhne', 'Inter', sans-serif; font-weight: 500; }
.trend-card .latest { font-family: 'Charter','Iowan Old Style','Source Serif Pro',Georgia,serif; font-size: 22px; color: var(--sdr-text-primary); font-weight: 600; }
.trend-card .delta { font-family: 'Söhne', 'Inter', sans-serif; font-size: 11px; margin-left: 8px; }
.trend-card .delta.trend-up { color: var(--sdr-report-trend-up); }
.trend-card .delta.trend-down { color: var(--sdr-report-trend-down); }
.trend-card .delta.trend-flat { color: var(--sdr-report-trend-flat); }
.trend-card svg { width: 100%; height: auto; margin-top: 8px; }
.trend-table { width: 100%; border-collapse: collapse; margin: 16px 0; font-family: 'Söhne', 'Inter', sans-serif; font-size: 13px; }
.trend-table th, .trend-table td { padding: 10px 12px; text-align: left; border-bottom: 1px solid var(--sdr-surface-emphasis); }
.trend-table th { color: var(--sdr-text-muted); font-weight: 500; text-transform: uppercase; letter-spacing: 0.06em; font-size: 11px; }
.trend-table td.num { text-align: right; font-variant-numeric: tabular-nums; }
.trend-table td.grade { font-family: 'Charter','Iowan Old Style','Source Serif Pro',Georgia,serif; font-weight: 600; }
.churn { display: grid; grid-template-columns: 1fr 1fr; gap: 24px; margin: 16px 0; }
.churn h3 { font-size: 12px; letter-spacing: 0.06em; text-transform: uppercase; color: var(--sdr-text-muted); font-family: 'Söhne', 'Inter', sans-serif; font-weight: 500; }
.churn ul { padding-left: 20px; margin: 8px 0; }
.churn .empty { color: var(--sdr-text-muted); font-style: italic; font-size: 13px; }
"""
