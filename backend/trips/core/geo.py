"""Small geometry helpers. Coordinates are always (lon, lat), as in GeoJSON."""
from __future__ import annotations

import math
from bisect import bisect_left
from typing import Sequence

LonLat = tuple[float, float]

EARTH_RADIUS_MI = 3958.7613
METERS_PER_MILE = 1609.344


def haversine_mi(a: LonLat, b: LonLat) -> float:
    lon1, lat1 = map(math.radians, a)
    lon2, lat2 = map(math.radians, b)
    dlat, dlon = lat2 - lat1, lon2 - lon1
    h = math.sin(dlat / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(dlon / 2) ** 2
    return 2 * EARTH_RADIUS_MI * math.asin(min(1.0, math.sqrt(h)))


def cumulative_miles(coords: Sequence[LonLat]) -> list[float]:
    out = [0.0]
    for prev, cur in zip(coords, coords[1:]):
        out.append(out[-1] + haversine_mi(prev, cur))
    return out


def interpolate(values: Sequence[float], positions: Sequence[float], at: float) -> float:
    """Linear interpolation of `values` (aligned with increasing `positions`)."""
    if at <= positions[0]:
        return values[0]
    if at >= positions[-1]:
        return values[-1]
    i = bisect_left(positions, at)
    p0, p1 = positions[i - 1], positions[i]
    if p1 == p0:
        return values[i]
    t = (at - p0) / (p1 - p0)
    return values[i - 1] + t * (values[i] - values[i - 1])


def point_at_mile(coords: Sequence[LonLat], cum: Sequence[float], mile: float) -> LonLat:
    """Position `mile` miles along the line. O(log n): safe on 20k-vertex routes."""
    if mile <= cum[0]:
        return tuple(coords[0])
    if mile >= cum[-1]:
        return tuple(coords[-1])
    i = bisect_left(cum, mile)
    span = cum[i] - cum[i - 1]
    t = 0.0 if span == 0 else (mile - cum[i - 1]) / span
    (x0, y0), (x1, y1) = coords[i - 1], coords[i]
    return (x0 + t * (x1 - x0), y0 + t * (y1 - y0))


def bearing_deg(a: LonLat, b: LonLat) -> float:
    lon1, lat1 = map(math.radians, a)
    lon2, lat2 = map(math.radians, b)
    y = math.sin(lon2 - lon1) * math.cos(lat2)
    x = math.cos(lat1) * math.sin(lat2) - math.sin(lat1) * math.cos(lat2) * math.cos(lon2 - lon1)
    return (math.degrees(math.atan2(y, x)) + 360) % 360


def destination(origin: LonLat, bearing: float, dist_mi: float) -> LonLat:
    lon1, lat1 = map(math.radians, origin)
    brng = math.radians(bearing)
    d = dist_mi / EARTH_RADIUS_MI
    lat2 = math.asin(math.sin(lat1) * math.cos(d) + math.cos(lat1) * math.sin(d) * math.cos(brng))
    lon2 = lon1 + math.atan2(
        math.sin(brng) * math.sin(d) * math.cos(lat1),
        math.cos(d) - math.sin(lat1) * math.sin(lat2),
    )
    return (((math.degrees(lon2) + 540) % 360) - 180, math.degrees(lat2))


def downsample(coords: Sequence[LonLat], max_points: int) -> list[LonLat]:
    """Keep every k-th vertex (always keeping both ends) to bound payload size."""
    if len(coords) <= max_points:
        return list(coords)
    step = math.ceil(len(coords) / max_points)
    out = list(coords[::step])
    if out[-1] != coords[-1]:
        out.append(coords[-1])
    return out


def overlap_ratio(candidate: Sequence[LonLat], existing: Sequence[LonLat], tolerance_mi: float = 2.0) -> float:
    """Share of candidate sample points lying within `tolerance_mi` of `existing`."""
    samples = downsample(candidate, 40)
    ref = downsample(existing, 600)
    close = sum(1 for p in samples if min(haversine_mi(p, q) for q in ref) <= tolerance_mi)
    return close / len(samples)


def bbox(coords: Sequence[LonLat]) -> tuple[float, float, float, float]:
    lons = [c[0] for c in coords]
    lats = [c[1] for c in coords]
    return (min(lons), min(lats), max(lons), max(lats))


def backtracks(coords: Sequence[LonLat], gap_mi: float = 4.0, near_mi: float = 0.4) -> bool:
    """True if the line comes back within `near_mi` of a point it passed at
    least `gap_mi` of road earlier - i.e. it drives out and doubles back.

    Routing through a forced waypoint that sits on a side road produces
    exactly this "lollipop" shape; real alternatives never do.
    """
    pts = downsample(coords, 400)
    cum = cumulative_miles(pts)
    j_start = 0
    for j in range(len(pts)):
        while j_start < j and cum[j] - cum[j_start] > gap_mi:
            j_start += 1
        # compare point j with every point at least gap_mi of road behind it
        for i in range(0, j_start):
            if haversine_mi(pts[i], pts[j]) < near_mi:
                return True
    return False
