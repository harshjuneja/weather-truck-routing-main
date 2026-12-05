"""
Weather risk + route recommendation engine (pure Python, no Django imports,
so it is trivial to unit test).

Units expected: wind in mph, rain/snow in inches per hour, weight in lb,
distances in miles.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import IntEnum
from typing import Sequence


class Risk(IntEnum):
    LOW = 0
    MODERATE = 1
    HIGH = 2
    SEVERE = 3
    NO_TRAVEL = 4


# (moderate, high, severe, no_travel) cut-offs
WIND_CUTS = (25, 35, 45, 55)          # >= ; No Travel is >= 55
RAIN_CUTS = (0.10, 0.25, 0.50, 1.00)  # >= ; No Travel is  > 1.00
SNOW_CUTS = (0.5, 1.0, 2.0, 3.0)      # >= ; No Travel is  > 3.0


def _classify(value: float, cuts: Sequence[float], nt_strict: bool) -> Risk:
    moderate, high, severe, no_travel = cuts
    if (value > no_travel) if nt_strict else (value >= no_travel):
        return Risk.NO_TRAVEL
    if value >= severe:
        return Risk.SEVERE
    if value >= high:
        return Risk.HIGH
    if value >= moderate:
        return Risk.MODERATE
    return Risk.LOW


def classify_wind(mph: float) -> Risk:
    return _classify(mph, WIND_CUTS, nt_strict=False)


def classify_rain(in_per_hr: float) -> Risk:
    return _classify(in_per_hr, RAIN_CUTS, nt_strict=True)


def classify_snow(in_per_hr: float) -> Risk:
    return _classify(in_per_hr, SNOW_CUTS, nt_strict=True)


def apply_load_rules(wind_mph: float, load_lb: float, base: Risk) -> Risk:
    """Load rules can only escalate risk, never reduce it."""
    if wind_mph >= 55:
        return Risk.NO_TRAVEL
    if 45 <= wind_mph < 55 and load_lb > 30_000:
        return Risk.NO_TRAVEL
    if 35 <= wind_mph < 45 and load_lb > 40_000:
        return max(base, Risk.SEVERE)
    return base


def assess_checkpoint(wind_mph: float, rain: float, snow: float, load_lb: float) -> Risk:
    """Overall risk = worst of the individual conditions, then load rules."""
    base = max(classify_wind(wind_mph), classify_rain(rain), classify_snow(snow))
    return apply_load_rules(wind_mph, load_lb, base)


def checkpoint_interval_miles(total_miles: float) -> int:
    """Assumption (document it in the README): the brief says 10 / 25 / 50
    miles, so use denser sampling on short trips and sparser on long ones."""
    if total_miles <= 150:
        return 10
    if total_miles <= 500:
        return 25
    return 50


def checkpoint_miles(total_miles: float) -> list[float]:
    step = checkpoint_interval_miles(total_miles)
    pts = [float(m) for m in range(0, int(total_miles), step)]
    pts.append(total_miles)  # always include the destination
    return pts


@dataclass
class Checkpoint:
    mile: float
    eta: datetime
    wind_mph: float
    rain_in_hr: float
    snow_in_hr: float
    risk: Risk


@dataclass
class RouteSummary:
    total_miles: float
    duration_hours: float
    miles_by_risk: dict[Risk, float] = field(default_factory=dict)
    avg_risk: float = 0.0

    def miles(self, r: Risk) -> float:
        return self.miles_by_risk.get(r, 0.0)


def summarize_route(checkpoints: Sequence[Checkpoint], total_miles: float,
                    duration_hours: float) -> RouteSummary:
    """Each checkpoint 'owns' the stretch of road halfway to its neighbours,
    so mile totals per risk level add up to the real route length."""
    miles = [c.mile for c in checkpoints]
    edges = [0.0] + [(a + b) / 2 for a, b in zip(miles, miles[1:])] + [total_miles]

    by_risk: dict[Risk, float] = {r: 0.0 for r in Risk}
    weighted = 0.0
    for i, cp in enumerate(checkpoints):
        seg = max(edges[i + 1] - edges[i], 0.0)
        by_risk[cp.risk] += seg
        weighted += seg * int(cp.risk)

    avg = weighted / total_miles if total_miles else 0.0
    return RouteSummary(total_miles, duration_hours, by_risk, avg)


def ranking_key(s: RouteSummary) -> tuple:
    """Lexicographic: (no-travel mi, severe mi, high mi, avg risk, duration).
    No-Travel miles come first because a route you can't legally/safely drive
    must never beat one you can. Values are rounded so tiny float differences
    don't decide the winner over a meaningful later criterion."""
    return (
        round(s.miles(Risk.NO_TRAVEL), 1),
        round(s.miles(Risk.SEVERE), 1),
        round(s.miles(Risk.HIGH), 1),
        round(s.avg_risk, 2),
        round(s.duration_hours, 2),
    )


def recommend(summaries: Sequence[RouteSummary]) -> int:
    """Return the index of the best route."""
    return min(range(len(summaries)), key=lambda i: ranking_key(summaries[i]))


if __name__ == "__main__":
    # quick sanity checks
    assert assess_checkpoint(20, 0, 0, 20_000) == Risk.LOW
    assert assess_checkpoint(40, 0, 0, 45_000) == Risk.SEVERE   # load rule
    assert assess_checkpoint(40, 0, 0, 35_000) == Risk.HIGH
    assert assess_checkpoint(50, 0, 0, 35_000) == Risk.NO_TRAVEL  # load rule
    assert assess_checkpoint(50, 0, 0, 25_000) == Risk.SEVERE
    assert assess_checkpoint(56, 0, 0, 1_000) == Risk.NO_TRAVEL
    assert assess_checkpoint(0, 1.00, 0, 1_000) == Risk.SEVERE
    assert assess_checkpoint(0, 1.01, 0, 1_000) == Risk.NO_TRAVEL
    print("ok")
