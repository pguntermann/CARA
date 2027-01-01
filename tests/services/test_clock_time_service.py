"""PGN clock parsing, snapshots, and display formatting."""

from __future__ import annotations

import unittest

from app.config.config_loader import ConfigLoader
from app.services.clock_time_service import (
    BoardClockCache,
    clock_snapshot_from_pgn,
    format_clock_time,
    parse_game_clocks,
)


_BOTH = """[Event "Clocks"]

1. e4 { [%clk 0:04:58.3] [%emt 0:00:01.7] } e5 { [%clk 0:05:01] [%emt 0:00:04] } 2. Nf3 *
"""

_SPLIT = """[Event "Broadcast"]

1. d4 {[%clk 1:59:00]} {[%emt 0:00:58]} d5 {[%emt 0:00:11]} *
"""

_EMT_ONLY = """[Event "Elapsed"]

1. e4 {[%emt 0:00:04]} e5 {[%emt 0:00:06]} *
"""

_EMT_WITH_INCREMENT = """[Event "Elapsed increment"]
[TimeControl "300+2"]

1. e4 {[%emt 0:00:04]} e5 {[%emt 0:00:06]} 2. Nf3 {[%emt 0:00:03]} *
"""

_EMT_WITH_CLASSICAL = """[Event "Elapsed classical"]
[TimeControl "40/7200"]

1. e4 {[%emt 0:00:04]} e5 {[%emt 0:00:06]} *
"""

_CLK_WITH_INCREMENT = """[Event "Remaining increment"]
[TimeControl "300+2"]

1. e4 {[%clk 0:04:58]} e5 {[%clk 0:04:56]} 2. Nf3 {[%clk 0:04:57]} *
"""

_CLK_WITH_CLASSICAL = """[Event "Remaining classical"]
[TimeControl "40/7200"]

1. e4 {[%clk 1:59:50]} e5 {[%clk 1:59:40]} *
"""

_CLK_AND_EMT_WITH_INCREMENT = """[Event "Both increment"]
[TimeControl "300+2"]

1. e4 {[%clk 0:04:58] [%emt 0:00:01.7]} *
"""

_CLK_NEGATIVE_ELAPSED = """[Event "Clock added"]
[TimeControl "300"]

1. e4 {[%clk 0:05:10]} *
"""


class TestClockTimeService(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.format_config = ConfigLoader().load()["clock_time"]

    def test_parses_clk_and_emt_on_the_same_move(self) -> None:
        data = parse_game_clocks(_BOTH)
        self.assertTrue(data.has_clk)
        self.assertTrue(data.has_emt)
        first = data.mainline_moves()[0]
        self.assertEqual(first.san, "e4")
        self.assertTrue(first.is_white)
        self.assertAlmostEqual(first.clk_seconds, 4 * 60 + 58.3)
        self.assertAlmostEqual(first.emt_seconds, 1.7)

    def test_parses_split_clock_comments_and_emt_only_moves(self) -> None:
        data = parse_game_clocks(_SPLIT)
        moves = data.mainline_moves()
        self.assertAlmostEqual(moves[0].clk_seconds, 1 * 3600 + 59 * 60)
        self.assertAlmostEqual(moves[0].emt_seconds, 58)
        self.assertIsNone(moves[1].clk_seconds)
        self.assertAlmostEqual(moves[1].emt_seconds, 11)

    def test_emt_only_game_has_clock_data(self) -> None:
        data = parse_game_clocks(_EMT_ONLY)
        self.assertFalse(data.has_clk)
        self.assertTrue(data.has_emt)
        self.assertFalse(data.can_reconstruct_remaining)
        self.assertTrue(data.has_clock_data())
        self.assertFalse(data.shows_remaining())
        self.assertTrue(data.shows_elapsed())

    def test_reconstructs_remaining_time_from_simple_time_control(self) -> None:
        data = parse_game_clocks(_EMT_WITH_INCREMENT)
        self.assertFalse(data.has_clk)
        self.assertTrue(data.can_reconstruct_remaining)
        self.assertTrue(data.shows_remaining())
        start = clock_snapshot_from_pgn(_EMT_WITH_INCREMENT, ())
        after_white = clock_snapshot_from_pgn(_EMT_WITH_INCREMENT, (0,))
        after_black = clock_snapshot_from_pgn(_EMT_WITH_INCREMENT, (0, 0))
        after_white_again = clock_snapshot_from_pgn(_EMT_WITH_INCREMENT, (0, 0, 0))
        self.assertAlmostEqual(start.white_clk, 300)
        self.assertAlmostEqual(start.black_clk, 300)
        self.assertAlmostEqual(after_white.white_clk, 300 - 4 + 2)
        self.assertAlmostEqual(after_white.black_clk, 300)
        self.assertAlmostEqual(after_black.black_clk, 300 - 6 + 2)
        self.assertAlmostEqual(after_white_again.white_clk, 300 - 4 + 2 - 3 + 2)
        self.assertAlmostEqual(data.mainline_moves()[0].clk_seconds, 298)

    def test_reconstructs_elapsed_time_from_remaining_time(self) -> None:
        data = parse_game_clocks(_CLK_WITH_INCREMENT)
        self.assertTrue(data.has_clk)
        self.assertFalse(data.has_emt)
        self.assertTrue(data.can_reconstruct_elapsed)
        self.assertTrue(data.shows_elapsed())
        moves = data.mainline_moves()
        self.assertAlmostEqual(moves[0].emt_seconds, 300 - 298 + 2)
        self.assertAlmostEqual(moves[1].emt_seconds, 300 - 296 + 2)
        self.assertAlmostEqual(moves[2].emt_seconds, 298 - 297 + 2)
        start = clock_snapshot_from_pgn(_CLK_WITH_INCREMENT, ())
        after_white = clock_snapshot_from_pgn(_CLK_WITH_INCREMENT, (0,))
        after_black = clock_snapshot_from_pgn(_CLK_WITH_INCREMENT, (0, 0))
        after_white_again = clock_snapshot_from_pgn(_CLK_WITH_INCREMENT, (0, 0, 0))
        self.assertIsNone(start.white_emt)
        self.assertAlmostEqual(after_white.white_emt, 4)
        self.assertIsNone(after_white.black_emt)
        self.assertAlmostEqual(after_black.black_emt, 6)
        self.assertAlmostEqual(after_white_again.white_emt, 3)

    def test_prefers_encoded_elapsed_time_over_the_derived_value(self) -> None:
        data = parse_game_clocks(_CLK_AND_EMT_WITH_INCREMENT)
        self.assertAlmostEqual(data.mainline_moves()[0].emt_seconds, 1.7)

    def test_does_not_reconstruct_elapsed_time_for_classical_controls(self) -> None:
        data = parse_game_clocks(_CLK_WITH_CLASSICAL)
        snapshot = clock_snapshot_from_pgn(_CLK_WITH_CLASSICAL, (0,))
        self.assertFalse(data.can_reconstruct_elapsed)
        self.assertFalse(data.shows_elapsed())
        self.assertIsNone(snapshot.white_emt)
        self.assertAlmostEqual(snapshot.white_clk, 1 * 3600 + 59 * 60 + 50)

    def test_does_not_reconstruct_negative_elapsed_time(self) -> None:
        data = parse_game_clocks(_CLK_NEGATIVE_ELAPSED)
        snapshot = clock_snapshot_from_pgn(_CLK_NEGATIVE_ELAPSED, (0,))
        self.assertTrue(data.can_reconstruct_elapsed)
        self.assertIsNone(data.mainline_moves()[0].emt_seconds)
        self.assertIsNone(snapshot.white_emt)

    def test_does_not_reconstruct_remaining_time_for_classical_controls(self) -> None:
        data = parse_game_clocks(_EMT_WITH_CLASSICAL)
        snapshot = clock_snapshot_from_pgn(_EMT_WITH_CLASSICAL, (0,))
        self.assertFalse(data.can_reconstruct_remaining)
        self.assertFalse(data.shows_remaining())
        self.assertIsNone(snapshot.white_clk)
        self.assertAlmostEqual(snapshot.white_emt, 4)

    def test_game_without_clock_tags_has_no_clock_data(self) -> None:
        data = parse_game_clocks("1. e4 e5 *")
        self.assertFalse(data.has_clock_data())

    def test_snapshot_keeps_the_last_value_for_each_side(self) -> None:
        start = clock_snapshot_from_pgn(_BOTH, ())
        after_white = clock_snapshot_from_pgn(_BOTH, (0,))
        after_black = clock_snapshot_from_pgn(_BOTH, (0, 0))
        self.assertIsNotNone(start)
        self.assertIsNone(start.white_clk)
        self.assertTrue(start.white_to_move)
        self.assertAlmostEqual(after_white.white_clk, 4 * 60 + 58.3)
        self.assertIsNone(after_white.black_clk)
        self.assertFalse(after_white.white_to_move)
        self.assertAlmostEqual(after_black.white_clk, 4 * 60 + 58.3)
        self.assertAlmostEqual(after_black.black_clk, 5 * 60 + 1)
        self.assertAlmostEqual(after_black.black_emt, 4)

    def test_missing_later_clock_keeps_the_previous_side_value(self) -> None:
        snapshot = clock_snapshot_from_pgn(_SPLIT, (0, 0))
        self.assertIsNotNone(snapshot)
        self.assertAlmostEqual(snapshot.white_clk, 1 * 3600 + 59 * 60)
        self.assertIsNone(snapshot.black_clk)
        self.assertAlmostEqual(snapshot.black_emt, 11)

    def test_board_clock_cache_reuses_parsed_game_for_path_changes(self) -> None:
        cache = BoardClockCache()
        start = cache.display_for(_BOTH, ())
        after_white = cache.display_for(_BOTH, (0,))
        self.assertTrue(start.has_data)
        self.assertTrue(start.show_clk)
        self.assertTrue(start.show_emt)
        self.assertIsNotNone(start.snapshot)
        self.assertTrue(start.snapshot.white_to_move)
        self.assertAlmostEqual(after_white.snapshot.white_clk, 4 * 60 + 58.3)
        self.assertFalse(after_white.snapshot.white_to_move)

        plain = cache.display_for("1. e4 e5 *", ())
        self.assertFalse(plain.has_data)
        self.assertIsNone(plain.snapshot)

    def test_format_uses_config_rules(self) -> None:
        self.assertEqual(format_clock_time(None, self.format_config), self.format_config["missing_value"])
        self.assertEqual(format_clock_time(5 * 60 + 1, self.format_config), "5:01.0")
        self.assertEqual(format_clock_time(4 * 60 + 58.3, self.format_config), "4:58.3")
        self.assertEqual(format_clock_time(3600 + 4 * 60 + 5, self.format_config), "1:04:05.0")


if __name__ == "__main__":
    unittest.main()
