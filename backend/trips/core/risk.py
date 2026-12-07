"""Weather risk classification for a single checkpoint.

Thresholds and load rules come straight from the Spotter assessment spec.

Boundary decision: the spec's bands share edge values (rain 0.25 in/hr sits in
both "Moderate" and "High"). An edge value always resolves to the HIGHER band -
when the table is ambiguous, the safer call for a loaded truck wins.
"""
from __future__ import annotations

from bisect import bisect_right
from dataclasses import dataclass, field
from enum import IntEnum


class Risk(IntEnum):
    LOW = 0
    MODERATE = 1
    HIGH = 2
    SEVERE = 3
    NO_TRAVEL = 4

    @property
    def label(self) -> str:
        return _LABELS[self]


_LABELS = {
    Risk.LOW: "Low",
    Risk.MODERATE: "Moderate",
    Risk.HIGH: "High",
    Risk.SEVERE: "Severe",
    Risk.NO_TRAVEL: "No Travel",
}

# Band edges. A value equal to an edge falls in the band ABOVE it.
# Wind:  <25 | 25-34 | 35-44 | 45-54 | >=55 (No Travel)
WIND_EDGES_MPH = (25.0, 35.0, 45.0, 55.0)
# Rain:  <0.10 | 0.10-0.25 | 0.25-0.50 | 0.50-1.00 | >1.00 (No Travel)
RAIN_EDGES_IN_HR = (0.10, 0.25, 0.50)
RAIN_NO_TRAVEL_ABOVE = 1.00
# Snow:  <0.5 | 0.5-1.0 | 1.0-2.0 | 2.0-3.0 | >3.0 (No Travel)
SNOW_EDGES_IN_HR = (0.5, 1.0, 2.0)
SNOW_NO_TRAVEL_ABOVE = 3.0

# Load rules (wind only)
HEAVY_LOAD_NO_TRAVEL_LB = 30_000   # 45-54 mph + >30,000 lb -> No Travel
HEAVY_LOAD_SEVERE_LB = 40_000      # 35-44 mph + >40,000 lb -> Severe

WIND_BASIS_GUST = "gust"
WIND_BASIS_SUSTAINED = "sustained"


@dataclass(frozen=True)
class Weather:
    """Hourly conditions at one point. Precipitation is the hourly rate."""

    wind_mph: float
    gust_mph: float | None
    rain_in_hr: float
    snow_in_hr: float


@dataclass
class Assessment:
    level: Risk
    wind_level: Risk
    rain_level: Risk
    snow_level: Risk
    wind_used_mph: float
    index: float                      # continuous 0..4, used for the heatmap
    reasons: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "level": int(self.level),
            "label": self.level.label,
            "wind_level": self.wind_level.label,
            "rain_level": self.rain_level.label,
            "snow_level": self.snow_level.label,
            "wind_used_mph": round(self.wind_used_mph, 1),
            "index": round(self.index, 2),
            "reasons": self.reasons,
        }


def classify_wind(mph: float) -> Risk:
    return Risk(bisect_right(WIND_EDGES_MPH, mph))


def classify_rain(in_hr: float) -> Risk:
    if in_hr > RAIN_NO_TRAVEL_ABOVE:
        return Risk.NO_TRAVEL
    return Risk(bisect_right(RAIN_EDGES_IN_HR, in_hr))


def classify_snow(in_hr: float) -> Risk:
    if in_hr > SNOW_NO_TRAVEL_ABOVE:
        return Risk.NO_TRAVEL
    return Risk(bisect_right(SNOW_EDGES_IN_HR, in_hr))


def apply_load_rules(wind_level: Risk, wind_mph: float, load_lb: float) -> Risk:
    """Escalate the wind level for heavy loads. Never lowers a level."""
    if wind_mph >= WIND_EDGES_MPH[3]:
        return Risk.NO_TRAVEL
    if wind_mph >= WIND_EDGES_MPH[2] and load_lb > HEAVY_LOAD_NO_TRAVEL_LB:
        return Risk.NO_TRAVEL
    if wind_mph >= WIND_EDGES_MPH[1] and load_lb > HEAVY_LOAD_SEVERE_LB:
        return max(wind_level, Risk.SEVERE)
    return wind_level


def _position(value: float, edges: tuple[float, ...], level: Risk) -> float:
    """Where `value` sits inside its band, as level + fraction (0..4).

    Gives the heatmap a smooth gradient that still agrees with the discrete
    level (floor(index) == level for every non-load-escalated value).
    """
    if level == Risk.NO_TRAVEL:
        return 4.0
    bounds = (0.0, *edges)
    lo = bounds[level]
    hi = bounds[level + 1] if level + 1 < len(bounds) else None
    if hi is None or hi <= lo:
        return float(level)
    frac = (value - lo) / (hi - lo)
    return level + min(max(frac, 0.0), 0.99)


def pick_wind(weather: Weather, basis: str) -> float:
    if basis == WIND_BASIS_GUST and weather.gust_mph is not None:
        return max(weather.gust_mph, weather.wind_mph)
    return weather.wind_mph


def assess(weather: Weather, load_lb: float, wind_basis: str = WIND_BASIS_GUST) -> Assessment:
    wind_mph = pick_wind(weather, wind_basis)
    base_wind = classify_wind(wind_mph)
    wind_level = apply_load_rules(base_wind, wind_mph, load_lb)
    rain_level = classify_rain(weather.rain_in_hr)
    snow_level = classify_snow(weather.snow_in_hr)
    level = max(wind_level, rain_level, snow_level)

    index = max(
        _position(wind_mph, WIND_EDGES_MPH, base_wind),
        _position(weather.rain_in_hr, RAIN_EDGES_IN_HR + (RAIN_NO_TRAVEL_ABOVE,), rain_level),
        _position(weather.snow_in_hr, SNOW_EDGES_IN_HR + (SNOW_NO_TRAVEL_ABOVE,), snow_level),
        float(level),
    )

    reasons: list[str] = []
    if level > Risk.LOW:
        wind_name = "gusts" if wind_basis == WIND_BASIS_GUST else "wind"
        if wind_level == level:
            msg = f"Wind {wind_name} {wind_mph:.0f} mph"
            if wind_level > base_wind:
                msg += f" with {load_lb:,.0f} lb load (load rule: {base_wind.label} -> {wind_level.label})"
            reasons.append(msg)
        if rain_level == level:
            reasons.append(f"Rain {weather.rain_in_hr:.2f} in/hr")
        if snow_level == level:
            reasons.append(f"Snow {weather.snow_in_hr:.2f} in/hr")

    return Assessment(
        level=level,
        wind_level=wind_level,
        rain_level=rain_level,
        snow_level=snow_level,
        wind_used_mph=wind_mph,
        index=min(index, 4.0),
        reasons=reasons,
    )
