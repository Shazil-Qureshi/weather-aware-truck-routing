"""Weather-risk heatmap along the trip corridor, 0-48 h after departure.

All 49 hourly frames are computed server-side in one pass and sent together,
so moving the slider in the browser is a pure repaint: no network calls.
"""
from __future__ import annotations

import math
from typing import Sequence

from .geo import LonLat, bearing_deg, cumulative_miles, destination, point_at_mile
from .providers.weather import SNAP_DEG, ForecastTable, snap
from .risk import assess

HOURS = 49                        # 0..48 inclusive
CORRIDOR_HALF_WIDTH_MI = 40
MAX_POINTS = 300                  # keeps one plan well inside Open-Meteo's free per-minute limit


def corridor_grid(routes: Sequence[Sequence[LonLat]]) -> list[LonLat]:
    """Grid points covering a band around every route, snapped and de-duplicated."""
    longest = max(cumulative_miles(r)[-1] for r in routes)
    spacing = max(10.0, longest / 35)                 # ~35 stations along the longest route
    offsets = [k * CORRIDOR_HALF_WIDTH_MI / 2 for k in (-2, -1, 0, 1, 2)]

    def build(step: float, snap_deg: float) -> list[LonLat]:
        cells: set[LonLat] = set()
        for coords in routes:
            cum = cumulative_miles(coords)
            n = max(1, math.ceil(cum[-1] / step))
            for i in range(n + 1):
                mile = min(cum[-1], i * step)
                here = point_at_mile(coords, cum, mile)
                ahead = point_at_mile(coords, cum, min(cum[-1], mile + 1))
                if ahead == here:
                    ahead = point_at_mile(coords, cum, max(0.0, mile - 1))
                    heading = bearing_deg(ahead, here)
                else:
                    heading = bearing_deg(here, ahead)
                for off in offsets:
                    p = here if off == 0 else destination(here, heading + 90, off)
                    cells.add((round(round(p[0] / snap_deg) * snap_deg, 4),
                               round(round(p[1] / snap_deg) * snap_deg, 4)))
        return sorted(cells)

    snap_deg = 2 * SNAP_DEG
    grid = build(spacing, snap_deg)
    while len(grid) > MAX_POINTS:                      # very long trips: coarsen
        spacing *= 1.3
        snap_deg *= 1.3
        grid = build(spacing, snap_deg)
    return grid


def frames(grid: Sequence[LonLat], table: ForecastTable, start_ts: float,
           load_lb: float, wind_basis: str) -> list[list[float | None]]:
    """frames[h][i] = continuous risk index (0..4) at grid[i], h hours after start."""
    out = []
    for h in range(HOURS):
        ts = start_ts + h * 3600
        row: list[float | None] = []
        for p in grid:
            w = table.at(p, ts)
            row.append(None if w is None else round(assess(w, load_lb, wind_basis).index, 2))
        out.append(row)
    return out


__all__ = ["corridor_grid", "frames", "HOURS", "snap"]
