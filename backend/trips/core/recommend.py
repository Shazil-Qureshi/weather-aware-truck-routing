"""Summarise each route's risk and pick the recommended one.

Ranking, from the spec:
  1. fewest Severe miles  2. fewest High miles  3. lowest average risk  4. shortest time

Added before rule 1 (the spec doesn't rank "No Travel"): any route that
crosses a No Travel checkpoint sorts after every route that doesn't. Among
blocked routes, fewer No Travel miles wins.

Rule 3 uses a tolerance: average risks within AVG_RISK_TOLERANCE are treated
as equal, so time decides. Without it, a route hours slower would win over a
difference no driver would notice (e.g. 0.00 vs 0.05 on a 0-4 scale - one
brief Moderate checkpoint).
"""
from __future__ import annotations

from dataclasses import dataclass
from functools import cmp_to_key
from typing import Sequence

from .risk import Risk

AVG_RISK_TOLERANCE = 0.25   # a quarter of one risk level, averaged over the route


@dataclass
class RouteSummary:
    miles_by_level: dict[str, float]
    no_travel_mi: float
    severe_mi: float
    high_mi: float
    avg_risk: float           # mileage-weighted, 0 (Low) .. 4 (No Travel)
    max_level: Risk
    unknown_mi: float         # checkpoints with no forecast (beyond horizon)
    duration_s: float
    distance_mi: float

    @property
    def blocked(self) -> bool:
        return self.no_travel_mi > 0

    def sort_key(self) -> tuple:
        return (
            self.blocked,
            round(self.no_travel_mi, 1),
            round(self.severe_mi, 1),
            round(self.high_mi, 1),
            round(self.avg_risk, 2),
            self.duration_s,
        )

    def to_dict(self) -> dict:
        return {
            "miles_by_level": {k: round(v, 1) for k, v in self.miles_by_level.items()},
            "no_travel_mi": round(self.no_travel_mi, 1),
            "severe_mi": round(self.severe_mi, 1),
            "high_mi": round(self.high_mi, 1),
            "avg_risk": round(self.avg_risk, 2),
            "max_level": int(self.max_level),
            "max_label": self.max_level.label,
            "unknown_mi": round(self.unknown_mi, 1),
            "blocked": self.blocked,
            "duration_s": round(self.duration_s),
            "distance_mi": round(self.distance_mi, 1),
        }


def summarize(levels: Sequence[Risk | None], represents_mi: Sequence[float],
              duration_s: float, distance_mi: float) -> RouteSummary:
    by_level = {r.label: 0.0 for r in Risk}
    unknown = 0.0
    weighted = 0.0
    known = 0.0
    max_level = Risk.LOW
    for level, miles in zip(levels, represents_mi):
        if level is None:
            unknown += miles
            continue
        by_level[level.label] += miles
        weighted += int(level) * miles
        known += miles
        max_level = max(max_level, level)
    return RouteSummary(
        miles_by_level=by_level,
        no_travel_mi=by_level[Risk.NO_TRAVEL.label],
        severe_mi=by_level[Risk.SEVERE.label],
        high_mi=by_level[Risk.HIGH.label],
        avg_risk=weighted / known if known else 0.0,
        max_level=max_level,
        unknown_mi=unknown,
        duration_s=duration_s,
        distance_mi=distance_mi,
    )


def _compare(a: RouteSummary, b: RouteSummary) -> int:
    """-1 if `a` should rank above `b`. Exact on miles, tolerant on average risk."""
    ka, kb = a.sort_key()[:4], b.sort_key()[:4]          # blocked, no-travel, severe, high
    if ka != kb:
        return -1 if ka < kb else 1
    if abs(a.avg_risk - b.avg_risk) >= AVG_RISK_TOLERANCE:
        return -1 if a.avg_risk < b.avg_risk else 1
    if a.duration_s != b.duration_s:
        return -1 if a.duration_s < b.duration_s else 1
    return 0


def rank(summaries: Sequence[RouteSummary]) -> list[int]:
    """Indices of `summaries`, best first."""
    return sorted(range(len(summaries)), key=cmp_to_key(lambda i, j: _compare(summaries[i], summaries[j])))


def _hours(seconds: float) -> str:
    h, m = divmod(round(seconds / 60), 60)
    return f"{h}h {m:02d}m"


def explain(names: Sequence[str], summaries: Sequence[RouteSummary], order: Sequence[int]) -> str:
    """One or two plain-English sentences on why the winner won."""
    best = order[0]
    b = summaries[best]
    if len(order) == 1:
        return f"{names[best]} is the only route available."
    runner = order[1]
    r = summaries[runner]

    if b.blocked:
        return (f"Every route crosses No Travel conditions. {names[best]} has the fewest "
                f"No Travel miles ({b.no_travel_mi:.0f} mi) - consider delaying departure.")
    if r.blocked:
        why = f"{names[runner]} crosses {r.no_travel_mi:.0f} mi of No Travel conditions"
    elif b.severe_mi != r.severe_mi:
        why = f"it has {b.severe_mi:.0f} Severe miles vs {r.severe_mi:.0f} on {names[runner]}"
    elif b.high_mi != r.high_mi:
        why = f"it has {b.high_mi:.0f} High-risk miles vs {r.high_mi:.0f} on {names[runner]}"
    elif abs(b.avg_risk - r.avg_risk) >= AVG_RISK_TOLERANCE:
        why = f"its average risk is {b.avg_risk:.2f} vs {r.avg_risk:.2f} on {names[runner]}"
    else:
        same = "equal" if round(b.avg_risk, 2) == round(r.avg_risk, 2) else "about equal"
        why = (f"risk is {same} (average {b.avg_risk:.2f} vs {r.avg_risk:.2f}) and it is faster "
               f"({_hours(b.duration_s)} vs {_hours(r.duration_s)} on {names[runner]})")
    text = f"{names[best]} is recommended because {why}."
    slowdown = b.duration_s - min(s.duration_s for s in summaries)
    if slowdown > 60:
        text += f" It is {_hours(slowdown)} slower than the fastest option - the cost of the safer road."
    return text
