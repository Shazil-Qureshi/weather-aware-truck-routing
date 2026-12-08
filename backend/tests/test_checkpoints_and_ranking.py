import pytest

from trips.core.checkpoints import (TRUCK_MAX_MPH, build_checkpoints, checkpoint_miles,
                                    represented_miles, truck_segment_seconds)
from trips.core.geo import cumulative_miles, destination, haversine_mi
from trips.core.recommend import explain, rank, summarize
from trips.core.risk import Risk


def straight_route(miles: float, steps: int = 100):
    start = (-97.0, 35.0)
    return [destination(start, 90, miles * i / steps) for i in range(steps + 1)]


def test_haversine_known_distance():
    # Dallas -> Oklahoma City is ~190 mi great-circle
    assert 185 < haversine_mi((-96.797, 32.777), (-97.516, 35.468)) < 195


@pytest.mark.parametrize("total,interval,expected", [
    (100, 25, [0, 25, 50, 75, 100]),
    (104, 25, [0, 25, 50, 75, 104]),   # mile 100 is within 20% of the end -> dropped
    (110, 25, [0, 25, 50, 75, 100, 110]),
    (8, 10, [0, 8]),
])
def test_checkpoint_miles(total, interval, expected):
    assert checkpoint_miles(total, interval) == pytest.approx(expected)


def test_represented_miles_sum_to_route_length():
    miles = checkpoint_miles(237, 25)
    assert sum(represented_miles(miles)) == pytest.approx(237)


def test_truck_speed_cap_slows_fast_segments():
    coords = straight_route(130)
    seg = truck_segment_seconds(coords, None, total_api_seconds=1.5 * 3600)   # router says 86 mph
    assert sum(seg) == pytest.approx(130 / TRUCK_MAX_MPH * 3600, rel=1e-3)


def test_truck_speed_cap_keeps_slower_router_times():
    coords = straight_route(100)
    seg = truck_segment_seconds(coords, None, total_api_seconds=4 * 3600)     # 25 mph traffic
    assert sum(seg) == pytest.approx(4 * 3600)


def test_checkpoint_eta_matches_constant_speed():
    coords = straight_route(200)
    seg = truck_segment_seconds(coords, None, total_api_seconds=4 * 3600)     # 50 mph
    cps = build_checkpoints(coords, seg, 50)
    assert [round(c.mile) for c in cps] == [0, 50, 100, 150, 200]
    assert [round(c.eta_s / 3600, 2) for c in cps] == [0, 1, 2, 3, 4]
    assert cumulative_miles(coords)[-1] == pytest.approx(200, rel=1e-3)


def _summary(levels, duration_h):
    return summarize(levels, [10] * len(levels), duration_h * 3600, 10 * len(levels))


def test_ranking_follows_spec_order():
    a = _summary([Risk.SEVERE, Risk.LOW], 1)             # 10 severe mi, fastest
    b = _summary([Risk.HIGH, Risk.HIGH], 3)              # 0 severe, 20 high
    c = _summary([Risk.HIGH, Risk.LOW], 5)               # 0 severe, 10 high, slowest
    assert rank([a, b, c]) == [2, 1, 0]


def test_average_risk_then_time_break_ties():
    a = _summary([Risk.MODERATE, Risk.MODERATE], 1)
    b = _summary([Risk.MODERATE, Risk.LOW], 2)
    assert rank([a, b]) == [1, 0]                        # lower average risk beats speed
    c = _summary([Risk.LOW, Risk.LOW], 2)
    d = _summary([Risk.LOW, Risk.LOW], 1)
    assert rank([c, d]) == [1, 0]                        # equal risk -> faster wins


def test_no_travel_route_ranks_last_even_with_zero_severe():
    blocked = _summary([Risk.NO_TRAVEL, Risk.LOW], 1)
    severe = _summary([Risk.SEVERE, Risk.SEVERE], 9)
    assert rank([blocked, severe]) == [1, 0]
    assert blocked.blocked and not severe.blocked


def test_unknown_checkpoints_excluded_from_average():
    s = summarize([Risk.HIGH, None], [10, 10], 3600, 20)
    assert s.avg_risk == 2 and s.unknown_mi == 10


def test_explanation_names_the_deciding_rule():
    a = _summary([Risk.SEVERE, Risk.LOW], 1)
    b = _summary([Risk.HIGH, Risk.LOW], 2)
    order = rank([a, b])
    text = explain(["Route A", "Route B"], [a, b], order)
    assert text.startswith("Route B is recommended because it has 0 Severe miles vs 10")
    assert "slower" in text


def test_tiny_average_risk_difference_lets_time_decide():
    # one brief Moderate checkpoint on the fast route: avg 0.05 vs 0.00
    fast = summarize([Risk.MODERATE] + [Risk.LOW] * 19, [10] * 20, 4 * 3600, 200)
    slow = summarize([Risk.LOW] * 20, [10] * 20, 8 * 3600, 200)
    assert fast.avg_risk == pytest.approx(0.05)
    order = rank([slow, fast])
    assert order == [1, 0]
    text = explain(["Slow", "Fast"], [slow, fast], order)
    assert "about equal" in text and "faster" in text


def test_meaningful_average_risk_difference_still_wins_over_time():
    risky = summarize([Risk.MODERATE] * 10, [10] * 10, 3600, 100)       # avg 1.0
    calm = summarize([Risk.LOW] * 10, [10] * 10, 3 * 3600, 100)        # avg 0.0
    assert rank([risky, calm]) == [1, 0]


def test_backtrack_detection():
    from trips.core.geo import backtracks
    out = straight_route(30, 300)
    lollipop = out + list(reversed(out))[1:] + [destination(out[0], 0, m) for m in range(1, 30)]
    assert backtracks(lollipop)
    assert not backtracks(straight_route(200))
    # a gentle curve is not a backtrack
    curve = [destination((-100, 40), 90 + i * 0.3, i) for i in range(150)]
    assert not backtracks(curve)
