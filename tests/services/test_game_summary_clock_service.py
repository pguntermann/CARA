"""Game Summary per-side clock figures."""

from __future__ import annotations

import unittest

from app.services.game_summary_clock_service import (
    build_game_summary_clock,
    build_remaining_time_series,
)


_PGN = """[Event "Clock summary"]
[White "Ada"]
[Black "Ben"]
[TimeControl "300+0"]
[Result "*"]

1. e4 { [%clk 0:04:50][%emt 0:00:10] } e5 { [%clk 0:04:40][%emt 0:00:20] }
2. Nf3 { [%clk 0:04:20][%emt 0:00:30] } Nc6 { [%clk 0:04:30][%emt 0:00:10] } *
"""


class TestGameSummaryClockService(unittest.TestCase):
    def test_builds_side_figures(self) -> None:
        clock = build_game_summary_clock(_PGN)
        self.assertIsNotNone(clock)
        assert clock is not None
        self.assertEqual(clock.white.median_move_seconds, 20.0)
        self.assertEqual(clock.white.longest_think_seconds, 30.0)
        self.assertEqual(clock.white.longest_think_ply, 3)
        self.assertEqual(clock.white.longest_think_san, "Nf3")
        self.assertEqual(clock.white.remaining_at_end, 260.0)
        self.assertEqual(clock.black.median_move_seconds, 15.0)
        self.assertEqual(clock.black.longest_think_seconds, 20.0)
        self.assertEqual(clock.black.longest_think_ply, 2)
        self.assertEqual(clock.black.longest_think_san, "e5")
        self.assertEqual(clock.black.remaining_at_end, 270.0)

    def test_returns_none_without_clock_annotations(self) -> None:
        self.assertIsNone(build_game_summary_clock("1. e4 e5 *"))

    def test_reconstructs_remaining_time_from_simple_time_control(self) -> None:
        pgn = """[TimeControl "300+2"]

1. e4 {[%emt 0:00:04]} e5 {[%emt 0:00:06]} *
"""
        clock = build_game_summary_clock(pgn)
        self.assertIsNotNone(clock)
        assert clock is not None
        self.assertEqual(clock.white.remaining_at_end, 298.0)
        self.assertEqual(clock.black.remaining_at_end, 296.0)
        self.assertEqual(clock.white.median_move_seconds, 4.0)
        self.assertEqual(clock.black.longest_think_seconds, 6.0)
        self.assertEqual(clock.black.longest_think_san, "e5")

    def test_elapsed_only_classical_game_has_no_remaining_clock(self) -> None:
        pgn = """[TimeControl "40/7200"]

1. e4 {[%emt 0:00:04]} e5 {[%emt 0:00:06]} *
"""
        clock = build_game_summary_clock(pgn)
        self.assertIsNotNone(clock)
        assert clock is not None
        self.assertIsNone(clock.white.remaining_at_end)
        self.assertIsNone(clock.black.remaining_at_end)
        self.assertEqual(clock.white.median_move_seconds, 4.0)
        self.assertEqual(clock.black.median_move_seconds, 6.0)

    def test_carries_remaining_time_through_later_moves_without_clock_tags(self) -> None:
        pgn = """[TimeControl "300"]

1. e4 {[%clk 0:04:50]} e5 2. Nf3 *
"""
        clock = build_game_summary_clock(pgn)
        self.assertIsNotNone(clock)
        assert clock is not None
        self.assertEqual(clock.white.remaining_at_end, 290.0)
        self.assertEqual(clock.white.median_move_seconds, 10.0)

    def test_longest_think_keeps_the_first_tied_move(self) -> None:
        pgn = """[TimeControl "300+0"]

1. e4 {[%emt 0:00:12]} e5 {[%emt 0:00:04]} 2. Nf3 {[%emt 0:00:12]} *
"""
        clock = build_game_summary_clock(pgn)
        self.assertIsNotNone(clock)
        assert clock is not None
        self.assertEqual(clock.white.longest_think_seconds, 12.0)
        self.assertEqual(clock.white.longest_think_ply, 1)
        self.assertEqual(clock.white.longest_think_san, "e4")

    def test_remaining_time_series_tracks_both_clocks(self) -> None:
        series = build_remaining_time_series(_PGN)
        self.assertIsNotNone(series)
        assert series is not None
        self.assertEqual(series.white[0], (0, 300.0))
        self.assertEqual(series.black[0], (0, 300.0))
        self.assertEqual(dict(series.white)[1], 290.0)
        self.assertEqual(dict(series.black)[1], 300.0)
        self.assertEqual(dict(series.white)[4], 260.0)
        self.assertEqual(dict(series.black)[4], 270.0)

    def test_remaining_time_series_reconstructs_from_elapsed_time(self) -> None:
        pgn = """[TimeControl "300+2"]

1. e4 {[%emt 0:00:04]} e5 {[%emt 0:00:06]} *
"""
        series = build_remaining_time_series(pgn)
        self.assertIsNotNone(series)
        assert series is not None
        self.assertEqual(dict(series.white)[1], 298.0)
        self.assertEqual(dict(series.black)[2], 296.0)

    def test_remaining_time_series_is_absent_for_classical_elapsed_time(self) -> None:
        pgn = """[TimeControl "40/7200"]

1. e4 {[%emt 0:00:04]} e5 {[%emt 0:00:06]} *
"""
        self.assertIsNone(build_remaining_time_series(pgn))
        self.assertIsNone(build_remaining_time_series("1. e4 e5 *"))
