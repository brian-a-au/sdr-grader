"""Static SVG generators for distribution charts.

The renderer is server-side and offline; charts are emitted as static SVG
markup so the resulting HTML has no JS runtime, no CDN, and no Chart.js / D3
dependencies. Inputs are plain numbers; outputs are strings the template
inlines verbatim.
"""

from __future__ import annotations

import html

from markupsafe import Markup


def histogram_chart(
    your_score: int, median: int | None, p25: int | None, p75: int | None
) -> Markup:
    """Distribution band with median marker and 'you are here' marker.

    A percentile that is None is unknown and is not drawn.
    """

    def x(pct: int) -> int:
        return max(0, min(100, pct)) * 4  # clamp to the 0-100 axis, 400px wide

    def anchor(pct: int) -> str:
        # A centered label at either end of the axis would be cut off.
        return "start" if pct < 10 else "end" if pct > 90 else "middle"

    marks = ""
    if p25 is not None and p75 is not None:
        band_lo, band_hi = min(p25, p75), max(p25, p75)
        width = x(band_hi) - x(band_lo)
        marks += (
            f'<rect x="{x(band_lo)}" y="30" width="{width}" height="20" fill="#ece9e0"/>\n  '
        )
    if median is not None:
        marks += (
            f'<line x1="{x(median)}" y1="26" x2="{x(median)}" y2="54" stroke="#6b6b66" '
            f'stroke-width="1.5"/>\n  <text x="{x(median)}" y="22" font-size="9" '
            f'text-anchor="{anchor(median)}" fill="#6b6b66">median {median}</text>\n  '
        )

    return Markup(f'''<svg viewBox="0 0 400 60" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="Distribution">
  <g font-family="Söhne, Inter, sans-serif">
  <line x1="0" y1="40" x2="400" y2="40" stroke="#d8d6cf" stroke-width="1"/>
  <line x1="0" y1="38" x2="0" y2="42" stroke="#8a8a82"/>
  <line x1="100" y1="38" x2="100" y2="42" stroke="#8a8a82"/>
  <line x1="200" y1="38" x2="200" y2="42" stroke="#8a8a82"/>
  <line x1="300" y1="38" x2="300" y2="42" stroke="#8a8a82"/>
  <line x1="400" y1="38" x2="400" y2="42" stroke="#8a8a82"/>
  <text x="0" y="55" font-size="9" fill="#8a8a82">0</text>
  <text x="100" y="55" font-size="9" fill="#8a8a82">25</text>
  <text x="200" y="55" font-size="9" fill="#8a8a82">50</text>
  <text x="300" y="55" font-size="9" fill="#8a8a82">75</text>
  <text x="396" y="55" font-size="9" text-anchor="end" fill="#8a8a82">100</text>
  {marks}<line x1="{x(your_score)}" y1="20" x2="{x(your_score)}" y2="50" stroke="#1a1a1a" stroke-width="2"/>
  <circle cx="{x(your_score)}" cy="40" r="4" fill="#1a1a1a"/>
  <text x="{x(your_score)}" y="14" font-size="10" font-weight="600" text-anchor="{anchor(your_score)}" fill="#1a1a1a">you · {your_score}</text>
  </g>
</svg>''')


def category_comparison_chart(rows: list[tuple[str, int, int | None]]) -> Markup:
    """Per-category horizontal bars vs median tick. Each row: (label, your_pct, median_pct).

    A median that is None is unknown and gets no tick.
    """
    line_height = 20
    label_x = 0
    bar_start = 140
    bar_max = 380
    bar_width = bar_max - bar_start
    height = line_height * len(rows) + 30
    body = []
    for i, (label, you, med) in enumerate(rows):
        y = (i + 1) * line_height - 7
        you_pct = max(0, min(100, you))
        you_x = bar_start + (you_pct / 100) * bar_width
        bar_color = "#1a1a1a"
        if you < 60:
            bar_color = "#8b2a1f"
        elif you < 70:
            bar_color = "#b8651a"
        body.append(f'<text x="{label_x}" y="{y + 3}">{html.escape(label)}</text>')
        body.append(f'<line x1="{bar_start}" y1="{y}" x2="{bar_max}" y2="{y}" stroke="#ece9e0"/>')
        body.append(f'<line x1="{bar_start}" y1="{y}" x2="{you_x}" y2="{y}" stroke="{bar_color}" stroke-width="3"/>')
        body.append(f'<circle cx="{you_x}" cy="{y}" r="3" fill="{bar_color}"/>')
        if med is not None:
            med_x = bar_start + (max(0, min(100, med)) / 100) * bar_width
            tick = f'<line x1="{med_x}" y1="{y - 4}" x2="{med_x}" y2="{y + 4}" stroke="#8a8a82"/>'
            body.append(tick)
    body_str = "\n  ".join(body)
    legend = ""
    if any(med is not None for _label, _you, med in rows):
        legend = (
            f'\n  <text x="{bar_max}" y="9" font-size="9" text-anchor="end" '
            'fill="#8a8a82">▌ median</text>'
        )
    return Markup(f'''<svg viewBox="0 0 400 {height}" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="Category comparison">
  <g font-family="Söhne, Inter, sans-serif">
  <g font-size="10" fill="#2a2a2a">
  {body_str}
  </g>
  <text x="{bar_start}" y="{height - 5}" font-size="9" fill="#8a8a82">0</text>
  <text x="{bar_max - 2}" y="{height - 5}" font-size="9" text-anchor="end" fill="#8a8a82">100</text>{legend}
  </g>
</svg>''')
