"""Player Stats clock aggregation from encoded PGN clock times."""

from __future__ import annotations

import unittest

from app.config.config_loader import ConfigLoader
from app.models.moveslist_model import MoveData
from app.services.game_summary_service import GameSummaryService
from app.services.player_stats_clock_service import (
    aggregate_clock_stats,
    build_game_clock_stats,
    empty_clock_stats,
)
from app.views.detail_player_stats_view import PLAYER_STATS_MENU_SECTIONS


_PGN = """[Event "Clock stats"]
[White "Ada"]
[Black "Ben"]
[TimeControl "300+0"]
[Result "*"]

1. e4 { [%clk 0:04:58] } e5 { [%clk 0:00:25] } 2. Nf3 { [%clk 0:04:40] } Nc6 { [%clk 0:00:10] } *
"""


def _moves() -> list[MoveData]:
    return [
        MoveData(
            1,
            white_move="e4",
            black_move="e5",
            cpl_white="10",
            cpl_black="20",
            assess_white="Good Move",
            assess_black="Inaccuracy",
        ),
        MoveData(
            2,
            white_move="Nf3",
            black_move="Nc6",
            cpl_white="15",
            cpl_black="180",
            assess_white="Good Move",
            assess_black="Blunder",
        ),
    ]


class TestPlayerStatsClockService(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.config = ConfigLoader().load()
        cls.summary = GameSummaryService(cls.config)

    def test_menu_includes_clock_sections(self) -> None:
        ids = [section_id for section_id, _label in PLAYER_STATS_MENU_SECTIONS]
        self.assertIn("clock_habits", ids)
        self.assertIn("time_pressure", ids)
        self.assertIn("accuracy_vs_clock", ids)

    def test_game_without_clocks_is_ignored(self) -> None:
        stats = build_game_clock_stats(
            pgn='[Event "No clocks"]\n\n1. e4 e5 *\n',
            moves=_moves(),
            player_is_white=True,
            config=self.config,
            summary_service=self.summary,
            game_index=0,
        )
        self.assertIsNone(stats)

    def test_parsed_game_matches_pgn_parse(self) -> None:
        import io

        import chess.pgn

        parsed = chess.pgn.read_game(io.StringIO(_PGN))
        from_pgn = build_game_clock_stats(
            pgn=_PGN,
            moves=_moves(),
            player_is_white=True,
            config=self.config,
            summary_service=self.summary,
            game_index=0,
        )
        from_parsed = build_game_clock_stats(
            pgn=_PGN,
            moves=_moves(),
            player_is_white=True,
            config=self.config,
            summary_service=self.summary,
            game_index=0,
            parsed_game=parsed,
        )
        self.assertIsNotNone(from_pgn)
        self.assertIsNotNone(from_parsed)
        assert from_pgn is not None and from_parsed is not None
        self.assertEqual(len(from_pgn.player_samples), len(from_parsed.player_samples))
        self.assertAlmostEqual(
            from_pgn.player_samples[0].emt_seconds or 0.0,
            from_parsed.player_samples[0].emt_seconds or 0.0,
        )

    def test_builds_remaining_fractions_and_derived_move_times(self) -> None:
        game = build_game_clock_stats(
            pgn=_PGN,
            moves=_moves(),
            player_is_white=True,
            config=self.config,
            summary_service=self.summary,
            game_index=0,
        )
        self.assertIsNotNone(game)
        assert game is not None
        self.assertTrue(game.has_remaining)
        self.assertTrue(game.has_elapsed)
        first = game.player_samples[0]
        self.assertAlmostEqual(first.remaining_before or 0.0, 300.0)
        self.assertAlmostEqual(first.emt_seconds or 0.0, 2.0)
        self.assertAlmostEqual(first.remaining_fraction or 0.0, 1.0)

    def test_aggregates_pressure_and_flags_critical_blunders(self) -> None:
        game = build_game_clock_stats(
            pgn=_PGN,
            moves=_moves(),
            player_is_white=False,
            config=self.config,
            summary_service=self.summary,
            game_index=3,
        )
        self.assertIsNotNone(game)
        assert game is not None
        aggregated = aggregate_clock_stats([game], self.config)
        self.assertEqual(aggregated.games_with_clock, 1)
        self.assertEqual(aggregated.pressure_blunders, 1)
        self.assertEqual(aggregated.pressure_blunder_refs[0].game_index, 3)
        self.assertEqual(aggregated.pressure_blunder_refs[0].ply, 4)
        self.assertTrue(aggregated.accuracy_by_remaining)
        self.assertEqual(empty_clock_stats().games_with_clock, 0)


if __name__ == "__main__":
    unittest.main()
