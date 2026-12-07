import pytest

from trips.core.risk import (Risk, Weather, apply_load_rules, assess, classify_rain,
                             classify_snow, classify_wind)


@pytest.mark.parametrize("mph,expected", [
    (0, Risk.LOW), (24.9, Risk.LOW),
    (25, Risk.MODERATE), (34, Risk.MODERATE), (34.9, Risk.MODERATE),
    (35, Risk.HIGH), (44, Risk.HIGH),
    (45, Risk.SEVERE), (54, Risk.SEVERE), (54.9, Risk.SEVERE),
    (55, Risk.NO_TRAVEL), (80, Risk.NO_TRAVEL),
])
def test_wind_bands(mph, expected):
    assert classify_wind(mph) == expected


@pytest.mark.parametrize("rate,expected", [
    (0, Risk.LOW), (0.099, Risk.LOW),
    (0.10, Risk.MODERATE), (0.2, Risk.MODERATE),
    (0.25, Risk.HIGH),            # shared edge -> higher band
    (0.49, Risk.HIGH),
    (0.50, Risk.SEVERE), (1.00, Risk.SEVERE),
    (1.01, Risk.NO_TRAVEL),
])
def test_rain_bands(rate, expected):
    assert classify_rain(rate) == expected


@pytest.mark.parametrize("rate,expected", [
    (0, Risk.LOW), (0.49, Risk.LOW),
    (0.5, Risk.MODERATE), (1.0, Risk.HIGH), (1.99, Risk.HIGH),
    (2.0, Risk.SEVERE), (3.0, Risk.SEVERE), (3.01, Risk.NO_TRAVEL),
])
def test_snow_bands(rate, expected):
    assert classify_snow(rate) == expected


@pytest.mark.parametrize("mph,load,expected", [
    (60, 0, Risk.NO_TRAVEL),           # >=55 no travel for any load
    (50, 30_000, Risk.SEVERE),         # exactly 30,000 is not ">30,000"
    (50, 30_001, Risk.NO_TRAVEL),
    (40, 40_000, Risk.HIGH),
    (40, 40_001, Risk.SEVERE),
    (30, 80_000, Risk.MODERATE),       # load rules don't touch moderate wind
])
def test_load_rules(mph, load, expected):
    assert apply_load_rules(classify_wind(mph), mph, load) == expected


def test_overall_is_worst_component():
    w = Weather(wind_mph=10, gust_mph=12, rain_in_hr=0.3, snow_in_hr=0.6)
    a = assess(w, load_lb=10_000)
    assert a.level == Risk.HIGH
    assert a.rain_level == Risk.HIGH and a.snow_level == Risk.MODERATE
    assert any("Rain" in r for r in a.reasons)


def test_gust_basis_uses_gusts_and_sustained_does_not():
    w = Weather(wind_mph=20, gust_mph=47, rain_in_hr=0, snow_in_hr=0)
    assert assess(w, 35_000, "gust").level == Risk.NO_TRAVEL      # 47 mph gust + >30k lb
    assert assess(w, 35_000, "sustained").level == Risk.LOW


def test_load_rule_reason_is_explained():
    w = Weather(wind_mph=40, gust_mph=None, rain_in_hr=0, snow_in_hr=0)
    a = assess(w, 45_000, "gust")                                   # no gust -> falls back to sustained
    assert a.level == Risk.SEVERE
    assert "load rule" in a.reasons[0]


def test_index_is_continuous_and_consistent_with_level():
    for mph in [0, 10, 24, 25, 30, 40, 50, 54.9]:
        a = assess(Weather(mph, None, 0, 0), 0, "sustained")
        assert int(a.index) == int(a.level)
    assert assess(Weather(20, None, 0, 0), 0).index < assess(Weather(24, None, 0, 0), 0).index
    assert assess(Weather(60, None, 0, 0), 0).index == 4.0
