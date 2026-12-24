"""Dynamic Y axis for the Game Summary remaining-time chart."""

from __future__ import annotations

import unittest

from app.utils.time_economy_chart_axis import remaining_time_axis_fraction, remaining_time_y_axis


_STEPS = [1, 2, 5, 10, 15, 30, 60, 120, 300, 600, 900, 1800, 3600]


class TestTimeEconomyAxis(unittest.TestCase):
    def test_axis_follows_the_remaining_times_with_buffer(self) -> None:
        y_min, y_max, ticks = remaining_time_y_axis(
            [300.0, 280.0, 250.0, 240.0],
            buffer_fraction=0.1,
            min_buffer_seconds=5,
            tick_count=5,
            step_seconds=_STEPS,
        )
        self.assertGreater(y_min, 0.0)
        self.assertLessEqual(y_min, 240.0 - 5.0)
        self.assertEqual(y_max, 300.0)
        self.assertEqual(ticks[0], y_min)
        self.assertEqual(ticks[-1], 300.0)
        self.assertGreater(remaining_time_axis_fraction(250.0, y_min, y_max), 0.0)
        self.assertLess(
            remaining_time_axis_fraction(250.0, y_min, y_max),
            remaining_time_axis_fraction(280.0, y_min, y_max),
        )

    def test_low_remaining_time_keeps_the_floor_at_zero(self) -> None:
        y_min, y_max, ticks = remaining_time_y_axis(
            [180.0, 40.0, 8.0, 0.0],
            buffer_fraction=0.1,
            min_buffer_seconds=5,
            tick_count=5,
            step_seconds=_STEPS,
        )
        self.assertEqual(y_min, 0.0)
        self.assertEqual(y_max, 180.0)
        self.assertEqual(ticks[0], 0.0)
        self.assertEqual(ticks[-1], 180.0)
