"""HTTP layer. All logic lives in trips.core; this file only parses, calls and serialises."""
from __future__ import annotations

import hashlib
import json
import logging
from datetime import datetime
from functools import lru_cache

from django.conf import settings
from django.core.cache import cache
from django.http import HttpRequest, JsonResponse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET, require_POST

from .core.planner import PlanError, TripRequest, WeatherNeeded, plan_trip
from .core.providers.geocode import GeocodeError, Geocoder
from .core.providers.routing import OsrmCompatibleRouter, RoutingError
from .core.providers.weather import ClientForecasts, OpenMeteoClient, WeatherError

log = logging.getLogger(__name__)


@lru_cache(maxsize=1)
def providers():
    """Long-lived clients so HTTP connections and forecast caches are reused."""
    return (
        Geocoder(mapbox_token=settings.MAPBOX_TOKEN),
        OsrmCompatibleRouter(mapbox_token=settings.MAPBOX_TOKEN, osrm_url=settings.OSRM_URL),
        OpenMeteoClient(),
    )


@require_GET
def health(request: HttpRequest) -> JsonResponse:
    return JsonResponse({"ok": True, "routing": "mapbox" if settings.MAPBOX_TOKEN else "osrm"})


def _parse(body: bytes) -> tuple[TripRequest, dict | None]:
    try:
        data = json.loads(body or b"{}")
        forecasts = data.get("forecasts")
        departure = datetime.fromisoformat(str(data["departure"]).replace("Z", "+00:00"))
        return TripRequest(
            origin=str(data["origin"]),
            destination=str(data["destination"]),
            departure=departure,
            load_lb=float(data["load_lb"]),
            interval_mi=int(data.get("interval_mi", 25)),
            wind_basis=str(data.get("wind_basis", "gust")),
        ), forecasts
    except KeyError as exc:
        raise PlanError(f"Missing field: {exc.args[0]}") from exc
    except (ValueError, TypeError) as exc:
        raise PlanError(f"Invalid request: {exc}") from exc


@csrf_exempt
@require_POST
def plan(request: HttpRequest) -> JsonResponse:
    try:
        trip, forecasts = _parse(request.body)
    except PlanError as exc:
        return JsonResponse({"error": str(exc)}, status=400)

    # Same inputs within 10 minutes -> same answer, instantly.
    key = "plan:" + hashlib.sha256(json.dumps({
        "o": trip.origin.lower().strip(), "d": trip.destination.lower().strip(),
        "t": trip.departure.isoformat(), "w": trip.load_lb, "i": trip.interval_mi, "b": trip.wind_basis,
    }, sort_keys=True).encode()).hexdigest()
    cached = cache.get(key)
    if cached is not None:
        return JsonResponse(cached)

    geocoder, router, weather = providers()
    if forecasts is not None:
        try:
            weather = ClientForecasts(forecasts.get("points"), forecasts.get("items"))
        except (WeatherError, AttributeError) as exc:
            return JsonResponse({"error": str(exc)}, status=400)

    try:
        result = plan_trip(trip, geocoder, router, weather)
    except WeatherNeeded as need:
        # Not an error: the browser fetches these forecasts and re-posts.
        return JsonResponse({"weather_needed": need.payload})
    except (PlanError, GeocodeError) as exc:
        return JsonResponse({"error": str(exc)}, status=400)
    except (RoutingError, WeatherError) as exc:
        log.warning("upstream failure: %s", exc)
        return JsonResponse({"error": str(exc)}, status=502)

    cache.set(key, result)
    return JsonResponse(result)
