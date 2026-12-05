"""Run from the backend folder:  python -m unittest api.tests -v"""
import unittest
from datetime import datetime, timezone

from .geo import cumulative_miles, point_at_mile
from .risk import (
    Checkpoint,
    Risk,
    assess_checkpoint,
    checkpoint_miles,
    classify_rain,
    classify_snow,
    classify_wind,
    recommend,
    summarize_route,
)

NOW = datetime(2026, 1, 1, tzinfo=timezone.utc)


def cp(mile, risk):
    return Checkpoint(mile, NOW, 0, 0, 0, risk)


class ThresholdTests(unittest.TestCase):
    def test_wind_levels(self):
        self.assertEqual(classify_wind(24.9), Risk.LOW)
        self.assertEqual(classify_wind(25), Risk.MODERATE)
        self.assertEqual(classify_wind(35), Risk.HIGH)
        self.assertEqual(classify_wind(45), Risk.SEVERE)
        self.assertEqual(classify_wind(55), Risk.NO_TRAVEL)

    def test_rain_levels(self):
        self.assertEqual(classify_rain(0.09), Risk.LOW)
        self.assertEqual(classify_rain(0.10), Risk.MODERATE)
        self.assertEqual(classify_rain(0.25), Risk.HIGH)
        self.assertEqual(classify_rain(0.50), Risk.SEVERE)
        self.assertEqual(classify_rain(1.00), Risk.SEVERE)
        self.assertEqual(classify_rain(1.01), Risk.NO_TRAVEL)

    def test_snow_levels(self):
        self.assertEqual(classify_snow(0.4), Risk.LOW)
        self.assertEqual(classify_snow(0.5), Risk.MODERATE)
        self.assertEqual(classify_snow(1.0), Risk.HIGH)
        self.assertEqual(classify_snow(2.0), Risk.SEVERE)
        self.assertEqual(classify_snow(3.0), Risk.SEVERE)
        self.assertEqual(classify_snow(3.1), Risk.NO_TRAVEL)


class LoadRuleTests(unittest.TestCase):
    def test_any_load_stops_at_55(self):
        self.assertEqual(assess_checkpoint(55, 0, 0, 0), Risk.NO_TRAVEL)

    def test_heavy_load_in_45_to_54(self):
        self.assertEqual(assess_checkpoint(50, 0, 0, 30_001), Risk.NO_TRAVEL)
        self.assertEqual(assess_checkpoint(50, 0, 0, 30_000), Risk.SEVERE)

    def test_heavy_load_in_35_to_44(self):
        self.assertEqual(assess_checkpoint(40, 0, 0, 40_001), Risk.SEVERE)
        self.assertEqual(assess_checkpoint(40, 0, 0, 40_000), Risk.HIGH)

    def test_load_rule_never_lowers_risk(self):
        self.assertEqual(assess_checkpoint(40, 1.5, 0, 45_000), Risk.NO_TRAVEL)

    def test_worst_condition_wins(self):
        self.assertEqual(assess_checkpoint(10, 0.3, 0.6, 1_000), Risk.HIGH)


class RouteTests(unittest.TestCase):
    def test_checkpoint_spacing(self):
        self.assertEqual(checkpoint_miles(35), [0, 10, 20, 30, 35])
        self.assertEqual(checkpoint_miles(300)[:3], [0, 25, 50])
        self.assertEqual(checkpoint_miles(1000)[:3], [0, 50, 100])

    def test_miles_add_up_to_route_length(self):
        cps = [cp(0, Risk.LOW), cp(50, Risk.HIGH), cp(100, Risk.SEVERE)]
        s = summarize_route(cps, 100, 2)
        self.assertAlmostEqual(sum(s.miles_by_risk.values()), 100)
        self.assertAlmostEqual(s.miles(Risk.HIGH), 50)

    def test_recommendation_order(self):
        # A: fast but 25 severe miles. B: slower, no severe, a bit of high.
        a = summarize_route([cp(0, Risk.LOW), cp(50, Risk.SEVERE), cp(100, Risk.LOW)], 100, 1.5)
        b = summarize_route([cp(0, Risk.LOW), cp(50, Risk.HIGH), cp(100, Risk.LOW)], 100, 2.5)
        self.assertEqual(recommend([a, b]), 1)

    def test_no_travel_route_loses(self):
        a = summarize_route([cp(0, Risk.NO_TRAVEL), cp(100, Risk.LOW)], 100, 1)
        b = summarize_route([cp(0, Risk.SEVERE), cp(100, Risk.SEVERE)], 100, 3)
        self.assertEqual(recommend([a, b]), 1)

    def test_time_breaks_ties(self):
        a = summarize_route([cp(0, Risk.LOW), cp(100, Risk.LOW)], 100, 3)
        b = summarize_route([cp(0, Risk.LOW), cp(100, Risk.LOW)], 100, 2)
        self.assertEqual(recommend([a, b]), 1)


class GeoTests(unittest.TestCase):
    def test_one_degree_of_longitude_at_equator(self):
        cum = cumulative_miles([(0, 0), (0, 1)])
        self.assertAlmostEqual(cum[-1], 69.09, delta=0.1)

    def test_point_at_mile_midpoint(self):
        coords = [(0, 0), (0, 1)]
        lat, lon = point_at_mile(coords, cumulative_miles(coords), cumulative_miles(coords)[-1] / 2)
        self.assertAlmostEqual(lon, 0.5, places=3)


if __name__ == "__main__":
    unittest.main()
