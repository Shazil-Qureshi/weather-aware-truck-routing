"""Turn a place name (or "lat, lon") into coordinates."""
from __future__ import annotations

import re
from dataclasses import dataclass

import requests

from ..geo import LonLat

_LATLON = re.compile(r"^\s*(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)\s*$")


class GeocodeError(ValueError):
    pass


@dataclass
class Place:
    query: str
    name: str
    position: LonLat


class Geocoder:
    """Mapbox when a token is configured, otherwise OpenStreetMap Nominatim."""

    def __init__(self, mapbox_token: str | None = None, session: requests.Session | None = None,
                 user_agent: str = "weather-aware-truck-routing/1.0", timeout: float = 10):
        self.token = mapbox_token
        self.session = session or requests.Session()
        self.user_agent = user_agent
        self.timeout = timeout
        self._cache: dict[str, Place] = {}

    def geocode(self, query: str) -> Place:
        query = (query or "").strip()
        if not query:
            raise GeocodeError("Location is empty.")
        m = _LATLON.match(query)
        if m:
            lat, lon = float(m.group(1)), float(m.group(2))
            if not (-90 <= lat <= 90 and -180 <= lon <= 180):
                raise GeocodeError(f"'{query}' is not a valid 'lat, lon' pair.")
            return Place(query, f"{lat:.4f}, {lon:.4f}", (lon, lat))
        key = query.lower()
        if key not in self._cache:
            self._cache[key] = self._mapbox(query) if self.token else self._nominatim(query)
        return self._cache[key]

    def _get(self, url: str, params: dict) -> object:
        try:
            resp = self.session.get(url, params=params, timeout=self.timeout,
                                    headers={"User-Agent": self.user_agent})
            resp.raise_for_status()
            return resp.json()
        except (requests.RequestException, ValueError) as exc:
            raise GeocodeError(f"Geocoding service unreachable: {exc}") from exc

    def _mapbox(self, query: str) -> Place:
        url = f"https://api.mapbox.com/geocoding/v5/mapbox.places/{requests.utils.quote(query)}.json"
        data = self._get(url, {"access_token": self.token, "limit": 1})
        feats = data.get("features") or []
        if not feats:
            raise GeocodeError(f"Couldn't find '{query}'.")
        lon, lat = feats[0]["center"]
        return Place(query, feats[0].get("place_name", query), (float(lon), float(lat)))

    def _nominatim(self, query: str) -> Place:
        data = self._get("https://nominatim.openstreetmap.org/search",
                         {"q": query, "format": "json", "limit": 1})
        if not data:
            raise GeocodeError(f"Couldn't find '{query}'.")
        hit = data[0]
        return Place(query, hit.get("display_name", query), (float(hit["lon"]), float(hit["lat"])))
