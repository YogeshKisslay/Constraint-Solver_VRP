#!/usr/bin/env python3
"""
Generate a clean, paper-friendly HTML bar chart comparing Total Distance across solvers.

Inputs (created by running the solvers):
- output/solution.json
- output/vroom_solution.json
- output/pyvrp_solution.json
- output/timefold_solution.json

Output:
- output/solver_distance_bar_chart.html
"""

from __future__ import annotations

import json
import math
import os
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class Artifact:
    name: str
    path: str


ARTIFACTS = [
    Artifact("OR-Tools", "output/solution.json"),
    Artifact("VROOM", "output/vroom_solution.json"),
    Artifact("PyVRP", "output/pyvrp_solution.json"),
    Artifact("Timefold", "output/timefold_solution.json"),
]


def read_total_distance_km(doc: dict[str, Any]) -> float:
    sol = doc.get("solution") or {}
    td = sol.get("total_distance")
    if td is None:
        raise KeyError("Missing solution.total_distance in JSON")
    return float(td)


def nice_axis_max(x: float) -> float:
    """Round up to a nice number for the y-axis."""
    if x <= 0:
        return 1.0
    exp = 10 ** math.floor(math.log10(x))
    for m in (1, 2, 5, 10):
        if m * exp >= x:
            return float(m * exp)
    return float(10 * exp)


def main() -> int:
    rows: list[tuple[str, float]] = []
    for a in ARTIFACTS:
        if not os.path.isfile(a.path):
            raise FileNotFoundError(f"Missing solver output: {a.path}")
        with open(a.path, "r", encoding="utf-8") as f:
            doc = json.load(f)
        rows.append((a.name, read_total_distance_km(doc)))

    max_km = max(d for _, d in rows)
    y_max = nice_axis_max(max_km * 1.10)  # add a bit of headroom
    y_ticks = 5

    # SVG layout (fixed size for consistent screenshots)
    W, H = 1000, 560
    pad_l, pad_r, pad_t, pad_b = 90, 30, 70, 90
    plot_w = W - pad_l - pad_r
    plot_h = H - pad_t - pad_b

    def y_to_px(v: float) -> float:
        return pad_t + (1.0 - (v / y_max)) * plot_h

    # Bar geometry
    n = len(rows)
    gap = 34
    bar_w = (plot_w - gap * (n - 1)) / n

    colors = {
        "OR-Tools": "#4C78A8",
        "VROOM": "#F58518",
        "PyVRP": "#54A24B",
        "Timefold": "#B279A2",
    }

    bars_svg = []
    labels_svg = []

    for i, (name, km) in enumerate(rows):
        x = pad_l + i * (bar_w + gap)
        y = y_to_px(km)
        h = pad_t + plot_h - y
        c = colors.get(name, "#4C78A8")
        bars_svg.append(
            f'<rect x="{x:.2f}" y="{y:.2f}" width="{bar_w:.2f}" height="{h:.2f}" fill="{c}" />'
        )
        # Value label above bar
        bars_svg.append(
            f'<text x="{(x + bar_w/2):.2f}" y="{(y - 10):.2f}" text-anchor="middle" '
            f'font-size="18" font-weight="700" fill="#111">{km:,.1f}</text>'
        )
        # Category label
        labels_svg.append(
            f'<text x="{(x + bar_w/2):.2f}" y="{(pad_t + plot_h + 42):.2f}" text-anchor="middle" '
            f'font-size="20" font-weight="700" fill="#111">{name}</text>'
        )

    # Grid + y-axis ticks
    grid_svg = []
    for t in range(y_ticks + 1):
        v = (y_max / y_ticks) * t
        y = y_to_px(v)
        grid_svg.append(f'<line x1="{pad_l}" y1="{y:.2f}" x2="{pad_l+plot_w}" y2="{y:.2f}" stroke="#E6E6E6" />')
        grid_svg.append(
            f'<text x="{pad_l-12}" y="{y+6:.2f}" text-anchor="end" font-size="16" fill="#333">{v:,.0f}</text>'
        )

    svg = f"""
<svg width="{W}" height="{H}" viewBox="0 0 {W} {H}" role="img" aria-label="Total Distance comparison">
  <!-- Background -->
  <rect x="0" y="0" width="{W}" height="{H}" fill="#ffffff"/>

  <!-- Title -->
  <text x="{pad_l}" y="40" font-size="28" font-weight="800" fill="#111">Total Distance (km) — Solver Comparison</text>
  <text x="{pad_l}" y="62" font-size="16" fill="#555">Data read from latest solver JSON outputs in the output/ folder.</text>

  <!-- Grid and Y-axis labels -->
  {''.join(grid_svg)}

  <!-- Axes -->
  <line x1="{pad_l}" y1="{pad_t}" x2="{pad_l}" y2="{pad_t+plot_h}" stroke="#111" stroke-width="2"/>
  <line x1="{pad_l}" y1="{pad_t+plot_h}" x2="{pad_l+plot_w}" y2="{pad_t+plot_h}" stroke="#111" stroke-width="2"/>

  <!-- Bars -->
  {''.join(bars_svg)}

  <!-- X labels -->
  {''.join(labels_svg)}

  <!-- Axis label -->
  <text x="18" y="{pad_t + plot_h/2:.2f}" font-size="18" fill="#111" transform="rotate(-90 18 {pad_t + plot_h/2:.2f})">Distance (km)</text>
</svg>
""".strip()

    html = f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>Solver Distance Bar Chart</title>
  <style>
    body {{
      margin: 0;
      background: #ffffff;
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif;
    }}
    .wrap {{
      width: {W}px;
      margin: 0 auto;
      padding: 0;
    }}
    .note {{
      width: {W}px;
      margin: 6px auto 16px;
      color: #666;
      font-size: 12px;
      text-align: center;
    }}
  </style>
  <!-- Tip: in Chrome, set zoom to 100–125% and screenshot this page -->
</head>
<body>
  <div class="wrap">
    {svg}
  </div>
  <div class="note">Screenshot-ready figure (white background, large labels). File: output/solver_distance_bar_chart.html</div>
</body>
</html>
"""

    os.makedirs("output", exist_ok=True)
    out_path = "output/solver_distance_bar_chart.html"
    with open(out_path, "w", encoding="utf-8") as f:
        f.write(html)
    print(f"Wrote: {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

