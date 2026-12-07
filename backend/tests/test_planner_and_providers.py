"""End-to-end planner test with fake providers, plus parsing tests with a fake HTTP session."""
from datetime import datetime, timedelta, timezone

import pytest

from trips.core.geo import destination
from trips.core.planner import PlanError, TripRequest, plan_trip
from trips.core.providers.geocode import Geocoder, Place
from trips.core.providers.routing import OsrmCompatibleRouter, RouteOption
from trips.core.providers.weather import ForecastTable, OpenMeteoClient, parse_series
from trips.core.risk import Weather

NOW = datetime(2026, 12, 8, 6, 0, tzinfo=timezone.utc)
ORIGIN = (-97.0, 35.0)


class FakeGeocoder:
    def geocode(self, q):
        return Place(q, q, ORIGIN if q == "A" else destination(ORIGIN, 90, 200))


def _route(bulge_deg, hours):
    end = destination(ORIGIN, 90, 200)
    pts = []
    for i in range(101):
        t = i / 100
        lon = ORIGIN[0] + (end[0] - ORIGIN[0]) * t
        lat = ORIGIN[1] + bulge_deg * 4 * t * (1 - t)
        pts.append((lon, lat))
    return RouteOption(pts, 200, hours * 3600, None, "router")


class FakeRouter:
    provider = "fake"

    def routes(self, o, d):
        # A: fastest but goes north into a storm. B: middle. C: south, calm, slow.
        return [_route(0.8, 3.5), _route(0.0, 3.6), _route(-0.8, 4.5)]


class FakeWeather:
    """Windy storm north of latitude 35.4, calm elsewhere."""

    def forecast(self, points, start, end):
        return self

    def at(self, point, ts):
        if point[1] > 35.4:
            return Weather(wind_mph=30, gust_mph=48, rain_in_hr=0.3, snow_in_hr=0)
        return Weather(wind_mph=8, gust_mph=12, rain_in_hr=0, snow_in_hr=0)


def request(**kw):
    base = dict(origin="A", destination="B", departure=NOW + timedelta(hours=2),
                load_lb=35_000, interval_mi=10)
    base.update(kw)
    return TripRequest(**base)


def test_plan_avoids_storm_and_explains_why():
    out = plan_trip(request(), FakeGeocoder(), FakeRouter(), FakeWeather(), now=NOW)
    assert len(out["routes"]) == 3
    rec = out["routes"][out["recommendation"]["route_id"]]
    assert rec["name"] == "Route B"                       # calm and faster than C
    north = out["routes"][0]
    assert north["summary"]["blocked"]                    # 48 mph gust + 35k lb = No Travel
    assert north["rank"] == 3
    assert "Route B is recommended" in out["recommendation"]["explanation"]


def test_checkpoints_have_increasing_etas_from_departure():
    out = plan_trip(request(), FakeGeocoder(), FakeRouter(), FakeWeather(), now=NOW)
    cps = out["routes"][1]["checkpoints"]
    assert cps[0]["eta"] == "2026-12-08T08:00:00Z"
    etas = [c["hours_from_departure"] for c in cps]
    assert etas == sorted(etas) and len(cps) == 21        # 0,10,...,200


def test_heatmap_has_49_frames_of_equal_length():
    out = plan_trip(request(), FakeGeocoder(), FakeRouter(), FakeWeather(), now=NOW)
    hm = out["heatmap"]
    assert len(hm["frames"]) == 49
    assert all(len(f) == len(hm["points"]) for f in hm["frames"])
    assert max(v for f in hm["frames"] for v in f) == 4.0


def test_light_load_is_not_blocked_by_same_wind():
    out = plan_trip(request(load_lb=20_000), FakeGeocoder(), FakeRouter(), FakeWeather(), now=NOW)
    assert not out["routes"][0]["summary"]["blocked"]
    assert out["routes"][0]["summary"]["severe_mi"] > 0   # 48 mph gust alone = Severe


@pytest.mark.parametrize("kw,msg", [
    (dict(interval_mi=15), "interval"),
    (dict(load_lb=-1), "Load"),
    (dict(departure=NOW - timedelta(days=1)), "past"),
    (dict(departure=NOW + timedelta(days=20)), "13 days"),
    (dict(origin=" "), "required"),
])
def test_validation(kw, msg):
    with pytest.raises(PlanError, match=msg):
        plan_trip(request(**kw), FakeGeocoder(), FakeRouter(), FakeWeather(), now=NOW)


# ---- providers with a fake HTTP session ------------------------------------

class FakeResp:
    def __init__(self, data, status=200):
        self._data, self.status_code = data, status

    def json(self):
        return self._data

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(self.status_code)


class FakeSession:
    def __init__(self, handler):
        self.handler, self.calls = handler, []

    def get(self, url, params=None, **kw):
        self.calls.append((url, params))
        return FakeResp(self.handler(url, params))


def osrm_route(coords, dist_m, dur_s):
    n = len(coords) - 1
    return {"geometry": {"coordinates": coords}, "distance": dist_m, "duration": dur_s,
            "legs": [{"annotation": {"duration": [dur_s / n] * n}}]}


def test_router_fills_to_three_routes_with_distinct_via_routes():
    o, d = (-97.0, 35.0), (-95.0, 35.0)

    def handler(url, params):
        pts = url.split("/")[-1].split(";")
        if len(pts) == 2:   # direct request: only one route
            return {"code": "Ok", "routes": [osrm_route([[-97, 35], [-96, 35], [-95, 35]], 180_000, 7200)]}
        via = [float(x) for x in pts[1].split(",")]
        return {"code": "Ok", "routes": [osrm_route([[-97, 35], via, [-95, 35]], 200_000, 8000)]}

    session = FakeSession(handler)
    routes = OsrmCompatibleRouter(session=session).routes(o, d)
    assert len(routes) == 3
    assert [r.source for r in routes] == ["router", "via-point", "via-point"]
    assert routes[0].segment_seconds == [3600, 3600]
    assert session.calls[0][1]["alternatives"] == "3"


def test_open_meteo_parsing_converts_units():
    item = {"hourly": {"time": [1765000800, 1765004400], "wind_speed_10m": [10, 20],
                       "wind_gusts_10m": [15, 30], "rain": [2.54, 0], "snowfall": [0, 2.54]}}
    s = parse_series(item)
    w0, w1 = s.at(1765000800), s.at(1765004400 + 600)
    assert w0.rain_in_hr == pytest.approx(0.1) and w0.gust_mph == 15
    assert w1.snow_in_hr == pytest.approx(1.0)
    assert s.at(1765000800 - 7200) is None


def test_open_meteo_batches_and_caches():
    def handler(url, params):
        n = len(params["latitude"].split(","))
        return [{"hourly": {"time": [0], "wind_speed_10m": [5], "wind_gusts_10m": [6],
                            "rain": [0], "snowfall": [0]}}] * n

    session = FakeSession(handler)
    client = OpenMeteoClient(session=session)
    pts = [(-97 + i * 0.01, 35.0) for i in range(300)]          # snaps to ~31 cells
    start = datetime.now(timezone.utc)
    table = client.forecast(pts, start, start + timedelta(hours=48))
    assert isinstance(table, ForecastTable)
    assert len(session.calls) == 1
    client.forecast(pts, start, start + timedelta(hours=48))
    assert len(session.calls) == 1                                # cache hit


def test_geocoder_accepts_lat_lon_without_network():
    g = Geocoder(session=FakeSession(lambda *a: pytest.fail("network used")))
    assert g.geocode("35.5, -97.5").position == (-97.5, 35.5)


# ---- fallback when the server's weather quota is exhausted -----------------

from trips.core.planner import WeatherNeeded  # noqa: E402
from trips.core.providers.weather import ClientForecasts, WeatherUnavailable  # noqa: E402


class BlockedWeather:
    def forecast(self, points, start, end):
        raise WeatherUnavailable("Daily API request limit exceeded")


def test_blocked_server_weather_asks_client_for_exact_points():
    with pytest.raises(WeatherNeeded) as info:
        plan_trip(request(), FakeGeocoder(), FakeRouter(), BlockedWeather(), now=NOW)
    need = info.value.payload
    assert need["hourly"] == "wind_speed_10m,wind_gusts_10m,rain,snowfall"
    assert need["start_date"] <= need["end_date"]
    assert len(need["points"]) == len({tuple(p) for p in need["points"]}) > 20


def test_client_forecasts_produce_the_same_plan_shape():
    with pytest.raises(WeatherNeeded) as info:
        plan_trip(request(), FakeGeocoder(), FakeRouter(), BlockedWeather(), now=NOW)
    pts = info.value.payload["points"]
    start = int(NOW.timestamp())
    hours = 96

    def item(lat):
        windy = lat > 35.4
        return {"hourly": {"time": [start + h * 3600 for h in range(hours)],
                           "wind_speed_10m": [30 if windy else 8] * hours,
                           "wind_gusts_10m": [48 if windy else 12] * hours,
                           "rain": [7.6 if windy else 0] * hours,
                           "snowfall": [0] * hours}}

    client = ClientForecasts(pts, [item(p[1]) for p in pts])
    out = plan_trip(request(), FakeGeocoder(), FakeRouter(), client, now=NOW)
    assert out["routes"][out["recommendation"]["route_id"]]["name"] == "Route B"
    assert out["routes"][0]["summary"]["blocked"]
    assert all(c["weather"] for r in out["routes"] for c in r["checkpoints"])


def test_client_forecasts_validate_shape():
    with pytest.raises(Exception):
        ClientForecasts([[0, 0]], [])
    with pytest.raises(Exception):
        ClientForecasts([[0, 0]], [{"nope": 1}])


def test_daily_limit_blocks_server_fetch_without_retrying():
    calls = []

    class LimitedSession:
        def get(self, url, params=None, **kw):
            calls.append(1)
            return FakeResp({"error": True, "reason": "Daily API request limit exceeded. Please try again tomorrow."}, 429)

    client = OpenMeteoClient(session=LimitedSession())
    start = datetime.now(timezone.utc)
    with pytest.raises(WeatherUnavailable):
        client.forecast([(-97, 35)], start, start + timedelta(hours=5))
    with pytest.raises(WeatherUnavailable):                      # circuit open: no second HTTP call
        client.forecast([(-97, 35)], start, start + timedelta(hours=5))
    assert len(calls) == 1
