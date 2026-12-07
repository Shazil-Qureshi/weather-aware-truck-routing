"""Hourly forecasts from Open-Meteo (free, no API key).

Efficiency choices:
* Points are snapped to a 0.1 degree grid (~7 mi). Open-Meteo's models are
  no finer than that, so nearby checkpoints and heatmap cells share one
  forecast and one lookup.
* Up to 100 locations go in one HTTP request; chunks run in parallel.
* Results are cached in-process for 30 minutes.

Units: rain is requested in mm and snowfall in cm (Open-Meteo's defaults)
and converted to inches here, so there's no doubt about what unit arrives.
Both are the amount in the preceding hour, i.e. an hourly rate.
"""
from __future__ import annotations

import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Iterable

import requests

from ..geo import LonLat
from ..risk import Weather

API_URL = "https://api.open-meteo.com/v1/forecast"
HOURLY_VARS = "wind_speed_10m,wind_gusts_10m,rain,snowfall"
SNAP_DEG = 0.1
CHUNK = 100
MAX_FORECAST_DAYS = 16
RETRY_WAITS_S = (1.5, 4.0)


class WeatherError(RuntimeError):
    pass


class WeatherUnavailable(WeatherError):
    """The server can't reach Open-Meteo right now (rate limit or network).

    Free hosts share outbound IPs, so Open-Meteo's per-IP free quota can be
    used up by other tenants. The planner turns this into a request for the
    browser to fetch the same forecasts itself (see planner.WeatherNeeded).
    """


BLOCK_AFTER_LIMIT_S = 600


def snap(p: LonLat) -> LonLat:
    return (round(round(p[0] / SNAP_DEG) * SNAP_DEG, 4), round(round(p[1] / SNAP_DEG) * SNAP_DEG, 4))


@dataclass
class Series:
    start_ts: int                     # unix seconds of the first hour
    wind: list[float | None]
    gust: list[float | None]
    rain_mm: list[float | None]
    snow_cm: list[float | None]

    def at(self, ts: float) -> Weather | None:
        i = round((ts - self.start_ts) / 3600)
        if i < 0 or i >= len(self.wind):
            return None
        wind, gust, rain, snow = self.wind[i], self.gust[i], self.rain_mm[i], self.snow_cm[i]
        if wind is None:
            return None
        return Weather(
            wind_mph=float(wind),
            gust_mph=float(gust) if gust is not None else None,
            rain_in_hr=float(rain or 0.0) / 25.4,
            snow_in_hr=float(snow or 0.0) / 2.54,
        )


class ForecastTable:
    """Lookup of forecasts by (snapped) point and time."""

    def __init__(self, series: dict[LonLat, Series]):
        self.series = series

    def at(self, point: LonLat, ts: float) -> Weather | None:
        s = self.series.get(snap(point))
        return s.at(ts) if s else None


class OpenMeteoClient:
    def __init__(self, session: requests.Session | None = None, timeout: float = 25,
                 cache_ttl_s: int = 1800, workers: int = 4):
        self.session = session or requests.Session()
        self.timeout = timeout
        self.cache_ttl_s = cache_ttl_s
        self.workers = workers
        self._cache: dict[tuple, tuple[float, Series]] = {}
        self._blocked_until = 0.0

    @staticmethod
    def window(start: datetime, end: datetime) -> tuple[str, str]:
        """UTC date range covering [start, end], clipped to the forecast horizon."""
        today = datetime.now(timezone.utc).date()
        first = max(start.astimezone(timezone.utc).date(), today)
        last = min(end.astimezone(timezone.utc).date(), today + timedelta(days=MAX_FORECAST_DAYS - 1))
        if last < first:
            last = first
        return first.isoformat(), last.isoformat()

    def forecast(self, points: Iterable[LonLat], start: datetime, end: datetime) -> ForecastTable:
        start_date, end_date = self.window(start, end)
        now = time.time()
        if now < self._blocked_until:
            raise WeatherUnavailable("Server-side weather quota is exhausted; using client fetch.")
        wanted = sorted({snap(p) for p in points})
        out: dict[LonLat, Series] = {}
        missing = []
        for p in wanted:
            hit = self._cache.get((p, start_date, end_date))
            if hit and hit[0] > now:
                out[p] = hit[1]
            else:
                missing.append(p)

        chunks = [missing[i:i + CHUNK] for i in range(0, len(missing), CHUNK)]
        with ThreadPoolExecutor(max_workers=self.workers) as pool:
            for chunk, results in zip(chunks, pool.map(lambda c: self._fetch(c, start_date, end_date), chunks)):
                for p, s in zip(chunk, results):
                    out[p] = s
                    self._cache[(p, start_date, end_date)] = (now + self.cache_ttl_s, s)
        return ForecastTable(out)

    def _fetch(self, points: list[LonLat], start_date: str, end_date: str) -> list[Series]:
        params = {
            "latitude": ",".join(f"{p[1]:.4f}" for p in points),
            "longitude": ",".join(f"{p[0]:.4f}" for p in points),
            "hourly": HOURLY_VARS,
            "wind_speed_unit": "mph",
            "timeformat": "unixtime",
            "timezone": "GMT",
            "start_date": start_date,
            "end_date": end_date,
        }
        for wait_s in RETRY_WAITS_S + (None,):
            try:
                resp = self.session.get(API_URL, params=params, timeout=self.timeout)
                data = resp.json()
            except (requests.RequestException, ValueError) as exc:
                if wait_s is None:
                    raise WeatherUnavailable(f"Weather service unreachable: {exc}") from exc
                time.sleep(wait_s)
                continue
            if resp.status_code == 429:
                reason = (data.get("reason") if isinstance(data, dict) else None) or "Rate limited"
                if wait_s is None or "minutely" not in reason.lower():
                    # daily/hourly limits won't clear by waiting a few seconds
                    self._blocked_until = time.time() + BLOCK_AFTER_LIMIT_S
                    raise WeatherUnavailable(reason)
                time.sleep(wait_s)
                continue
            break
        if resp.status_code != 200:
            reason = data.get("reason") if isinstance(data, dict) else None
            if reason and "limit" in reason.lower():
                self._blocked_until = time.time() + BLOCK_AFTER_LIMIT_S
                raise WeatherUnavailable(reason)
            raise WeatherError(reason or f"Weather request failed ({resp.status_code})")
        items = data if isinstance(data, list) else [data]
        if len(items) != len(points):
            raise WeatherError("Weather service returned an unexpected number of locations.")
        return [parse_series(item) for item in items]


class ClientForecasts:
    """Forecasts the browser fetched from Open-Meteo with the exact same query.

    `points[i]` pairs with `items[i]` (Open-Meteo's per-location response).
    Only the transport differs; parsing, units and risk logic are shared.
    """

    def __init__(self, points: list, items: list):
        if not isinstance(points, list) or not isinstance(items, list) or len(points) != len(items):
            raise WeatherError("Client forecasts: points and items must be lists of equal length.")
        try:
            series = {snap((float(p[0]), float(p[1]))): parse_series(item) for p, item in zip(points, items)}
        except (KeyError, TypeError, ValueError, IndexError) as exc:
            raise WeatherError(f"Client forecasts are malformed: {exc}") from exc
        self.table = ForecastTable(series)

    def forecast(self, points, start, end) -> ForecastTable:
        return self.table


def parse_series(item: dict) -> Series:
    h = item["hourly"]
    times = h["time"]
    return Series(
        start_ts=int(times[0]) if times else 0,
        wind=h.get("wind_speed_10m", []),
        gust=h.get("wind_gusts_10m", [None] * len(times)),
        rain_mm=h.get("rain", [0.0] * len(times)),
        snow_cm=h.get("snowfall", [0.0] * len(times)),
    )
