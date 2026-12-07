"""Place weather checkpoints along a route and give each one an ETA."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Sequence

from .geo import LonLat, cumulative_miles, interpolate, point_at_mile

# Routing APIs return car speeds. A loaded truck is governed / limited far
# lower, so no segment may be driven faster than this.
TRUCK_MAX_MPH = 65.0
ALLOWED_INTERVALS_MI = (10, 25, 50)


@dataclass
class Checkpoint:
    index: int
    mile: float
    position: LonLat
    eta_s: float          # seconds after departure
    represents_mi: float  # share of the route this checkpoint stands for


def truck_segment_seconds(coords: Sequence[LonLat], api_seconds: Sequence[float] | None,
                          total_api_seconds: float) -> list[float]:
    """Per-segment driving time, capped at TRUCK_MAX_MPH.

    Uses the router's per-segment durations when they line up with the
    geometry; otherwise spreads the total duration proportionally to distance.
    """
    cum = cumulative_miles(coords)
    seg_miles = [b - a for a, b in zip(cum, cum[1:])]
    total_mi = cum[-1] or 1.0
    if api_seconds is None or len(api_seconds) != len(seg_miles):
        api_seconds = [total_api_seconds * m / total_mi for m in seg_miles]
    min_seconds = [m / TRUCK_MAX_MPH * 3600 for m in seg_miles]
    return [max(a, b) for a, b in zip(api_seconds, min_seconds)]


def checkpoint_miles(total_mi: float, interval_mi: float) -> list[float]:
    """0, N, 2N, ... and the destination. Drops a sample < 20% of N from the end."""
    if interval_mi <= 0:
        raise ValueError("interval must be positive")
    miles = []
    m = 0.0
    while m < total_mi - 0.2 * interval_mi:
        miles.append(m)
        m += interval_mi
    miles.append(total_mi)
    return miles


def represented_miles(miles: Sequence[float]) -> list[float]:
    """Each checkpoint covers half the gap to each neighbour; sums to route length."""
    if len(miles) == 1:
        return [0.0]
    out = []
    for i, m in enumerate(miles):
        left = (m - miles[i - 1]) / 2 if i > 0 else 0.0
        right = (miles[i + 1] - m) / 2 if i < len(miles) - 1 else 0.0
        out.append(left + right)
    return out


def build_checkpoints(coords: Sequence[LonLat], segment_seconds: Sequence[float],
                      interval_mi: float) -> list[Checkpoint]:
    cum_mi = cumulative_miles(coords)
    cum_s = [0.0]
    for s in segment_seconds:
        cum_s.append(cum_s[-1] + s)

    miles = checkpoint_miles(cum_mi[-1], interval_mi)
    shares = represented_miles(miles)
    return [
        Checkpoint(
            index=i,
            mile=mile,
            position=point_at_mile(coords, cum_mi, mile),
            eta_s=interpolate(cum_s, cum_mi, mile),
            represents_mi=share,
        )
        for i, (mile, share) in enumerate(zip(miles, shares))
    ]
