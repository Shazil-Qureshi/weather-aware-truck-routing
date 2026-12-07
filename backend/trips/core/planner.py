"""Orchestrates one trip plan: geocode -> routes -> checkpoints -> weather -> risk -> rank.

Pure Python (no Django) so it can be unit-tested with fake providers.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from . import heatmap
from .checkpoints import ALLOWED_INTERVALS_MI, build_checkpoints, truck_segment_seconds
from .geo import bbox, downsample
from .recommend import explain, rank, summarize
from .providers.weather import HOURLY_VARS, OpenMeteoClient, WeatherUnavailable, snap
from .risk import WIND_BASIS_GUST, WIND_BASIS_SUSTAINED, assess

ROUTE_NAMES = ("Route A", "Route B", "Route C")
MAX_LOAD_LB = 100_000
MAX_DEPARTURE_AHEAD = timedelta(days=13)


class PlanError(ValueError):
    """Bad user input - reported back as HTTP 400."""


class WeatherNeeded(Exception):
    """Server couldn't fetch forecasts; tells the client exactly what to fetch.

    The client runs the same Open-Meteo query from its own IP and re-posts the
    plan with the results attached. All risk logic still runs here.
    """

    def __init__(self, points, start_date: str, end_date: str, reason: str):
        super().__init__(reason)
        self.payload = {
            "points": [[p[0], p[1]] for p in points],
            "start_date": start_date,
            "end_date": end_date,
            "hourly": HOURLY_VARS,
            "reason": reason,
        }


@dataclass
class TripRequest:
    origin: str
    destination: str
    departure: datetime          # timezone-aware
    load_lb: float
    interval_mi: int = 25
    wind_basis: str = WIND_BASIS_GUST

    def validate(self, now: datetime) -> None:
        if not self.origin.strip() or not self.destination.strip():
            raise PlanError("Origin and destination are required.")
        if self.departure.tzinfo is None:
            raise PlanError("Departure time must include a timezone.")
        if self.departure < now - timedelta(hours=1):
            raise PlanError("Departure time is in the past.")
        if self.departure > now + MAX_DEPARTURE_AHEAD:
            raise PlanError("Departure must be within 13 days - forecasts don't reach further.")
        if not (0 <= self.load_lb <= MAX_LOAD_LB):
            raise PlanError(f"Load weight must be between 0 and {MAX_LOAD_LB:,} lb.")
        if self.interval_mi not in ALLOWED_INTERVALS_MI:
            raise PlanError(f"Sampling interval must be one of {ALLOWED_INTERVALS_MI} miles.")
        if self.wind_basis not in (WIND_BASIS_GUST, WIND_BASIS_SUSTAINED):
            raise PlanError("wind_basis must be 'gust' or 'sustained'.")


def _iso(ts: float) -> str:
    return datetime.fromtimestamp(ts, tz=timezone.utc).isoformat().replace("+00:00", "Z")


def plan_trip(req: TripRequest, geocoder, router, weather, now: datetime | None = None) -> dict:
    now = now or datetime.now(timezone.utc)
    req.validate(now)

    origin = geocoder.geocode(req.origin)
    dest = geocoder.geocode(req.destination)
    if origin.position == dest.position:
        raise PlanError("Origin and destination are the same place.")

    options = router.routes(origin.position, dest.position)
    depart_ts = req.departure.timestamp()

    # Checkpoints + ETAs for every route
    per_route = []
    for opt in options:
        seg_s = truck_segment_seconds(opt.coords, opt.segment_seconds, opt.duration_s)
        cps = build_checkpoints(opt.coords, seg_s, req.interval_mi)
        per_route.append((opt, sum(seg_s), cps))

    # One weather fetch covering checkpoints and the heatmap
    grid = heatmap.corridor_grid([opt.coords for opt, _, _ in per_route])
    heat_start_ts = depart_ts - depart_ts % 3600          # floor to the hour
    last_needed = max(heat_start_ts + (heatmap.HOURS - 1) * 3600,
                      max(depart_ts + total for _, total, _ in per_route))
    points = grid + [cp.position for _, _, cps in per_route for cp in cps]
    window_start = datetime.fromtimestamp(heat_start_ts, timezone.utc)
    window_end = datetime.fromtimestamp(last_needed, timezone.utc)
    try:
        table = weather.forecast(points, window_start, window_end)
    except WeatherUnavailable as exc:
        start_date, end_date = OpenMeteoClient.window(window_start, window_end)
        raise WeatherNeeded(sorted({snap(p) for p in points}), start_date, end_date, str(exc)) from exc

    routes_out, summaries = [], []
    warnings: list[str] = []
    for i, (opt, truck_s, cps) in enumerate(per_route):
        levels, cps_out = [], []
        for cp in cps:
            eta = depart_ts + cp.eta_s
            w = table.at(cp.position, eta)
            a = assess(w, req.load_lb, req.wind_basis) if w else None
            levels.append(a.level if a else None)
            cps_out.append({
                "index": cp.index,
                "mile": round(cp.mile, 1),
                "lon": round(cp.position[0], 5),
                "lat": round(cp.position[1], 5),
                "eta": _iso(eta),
                "hours_from_departure": round(cp.eta_s / 3600, 2),
                "represents_mi": round(cp.represents_mi, 1),
                "weather": None if w is None else {
                    "wind_mph": round(w.wind_mph, 1),
                    "gust_mph": None if w.gust_mph is None else round(w.gust_mph, 1),
                    "rain_in_hr": round(w.rain_in_hr, 3),
                    "snow_in_hr": round(w.snow_in_hr, 3),
                },
                "risk": None if a is None else a.to_dict(),
            })
        summary = summarize(levels, [cp.represents_mi for cp in cps], truck_s, opt.distance_mi)
        summaries.append(summary)
        if summary.unknown_mi:
            warnings.append(f"{ROUTE_NAMES[i]}: {summary.unknown_mi:.0f} mi have no forecast "
                            f"(beyond the forecast horizon) and are excluded from its score.")
        routes_out.append({
            "id": i,
            "name": ROUTE_NAMES[i],
            "source": opt.source,
            "notes": opt.notes,
            "geometry": [[round(x, 5), round(y, 5)] for x, y in downsample(opt.coords, 2500)],
            "router_duration_s": round(opt.duration_s),
            "summary": summary.to_dict(),
            "checkpoints": cps_out,
        })

    order = rank(summaries)
    names = [r["name"] for r in routes_out]
    for position, idx in enumerate(order):
        routes_out[idx]["rank"] = position + 1
        routes_out[idx]["recommended"] = position == 0

    all_coords = [c for opt, _, _ in per_route for c in opt.coords]
    return {
        "request": {
            "origin": {"query": origin.query, "name": origin.name, "lon": origin.position[0], "lat": origin.position[1]},
            "destination": {"query": dest.query, "name": dest.name, "lon": dest.position[0], "lat": dest.position[1]},
            "departure": _iso(depart_ts),
            "load_lb": req.load_lb,
            "interval_mi": req.interval_mi,
            "wind_basis": req.wind_basis,
        },
        "bbox": bbox(all_coords),
        "routes": routes_out,
        "recommendation": {
            "route_id": order[0],
            "explanation": explain(names, summaries, order),
        },
        "heatmap": {
            "start": _iso(heat_start_ts),
            "hours": heatmap.HOURS,
            "points": [[p[0], p[1]] for p in grid],
            "frames": heatmap.frames(grid, table, heat_start_ts, req.load_lb, req.wind_basis),
        },
        "warnings": warnings,
        "providers": {"routing": getattr(router, "provider", "custom"), "weather": "open-meteo"},
    }
