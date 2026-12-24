"""Dynamic Y axis for the accuracy-under-time-pressure chart."""

from __future__ import annotations

import unittest

from app.services.player_stats_clock_service import ClockBandStats
from app.utils.player_stats_chart_axis import accuracy_axis_fraction, time_pressure_y_axis


class TestTimePressureAxis(unittest.TestCase):
    def test_axis_starts_below_the_worst_accuracy_with_buffer(self) -> None:
        bands = [
            ClockBandStats("comfortable", "Comfortable", 10, 92.0, 12.0, 2.0, 90.0),
            ClockBandStats("low", "Low time", 8, 88.0, 20.0, 5.0, 86.0),
            ClockBandStats("critical", "Critical", 4, 84.0, 40.0, 12.0, 85.0),
        ]
        y_min, y_max, ticks = time_pressure_y_axis(
            bands, y_max=100.0, buffer=5.0, tick_count=5
        )
        self.assertEqual(y_max, 100.0)
        self.assertLessEqual(y_min, 84.0 - 5.0)
        self.assertGreater(y_min, 0.0)
        self.assertEqual(ticks[0], y_min)
        self.assertEqual(ticks[-1], 100.0)
        self.assertGreater(accuracy_axis_fraction(84.0, y_min, y_max), 0.0)
        self.assertLess(accuracy_axis_fraction(84.0, y_min, y_max), accuracy_axis_fraction(92.0, y_min, y_max))

    def test_low_accuracy_keeps_the_axis_at_zero(self) -> None:
        bands = [
            ClockBandStats("critical", "Critical", 4, 70.0, 40.0, 12.0, 4.0),
        ]
        y_min, y_max, ticks = time_pressure_y_axis(
            bands, y_max=100.0, buffer=5.0, tick_count=5
        )
        self.assertEqual(y_min, 0.0)
        self.assertEqual(y_max, 100.0)
        self.assertEqual(ticks[0], 0.0)
        self.assertEqual(ticks[-1], 100.0)

    def test_missing_accuracy_uses_the_full_scale(self) -> None:
        bands = [
            ClockBandStats("comfortable", "Comfortable", 0, None, None, None, None),
        ]
        y_min, y_max, ticks = time_pressure_y_axis(
            bands, y_max=100.0, buffer=5.0, tick_count=5
        )
        self.assertEqual((y_min, y_max), (0.0, 100.0))
        self.assertEqual(ticks[0], 0.0)
        self.assertEqual(ticks[-1], 100.0)
