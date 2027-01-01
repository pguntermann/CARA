"""Player Stats tree, endgame filter, and significant-move construction."""

from __future__ import annotations

import unittest
from types import SimpleNamespace

from app.models.database_model import GameData
from app.models.moveslist_model import MoveData
from app.services.player_stats_clock_service import PressureBlunderRef
from app.services.player_stats_tree_service import (
    build_opening_tree,
    games_for_endgame_filter,
    games_for_opening_path,
    pressure_blunder_report_rows,
    significant_move_report_rows,
    top_moves_by_assessment,
)


def _game(white: str, black: str, *, analyzed: bool = True) -> GameData:
    return GameData(
        game_number=1,
        white=white,
        black=black,
        result="1-0",
        date="2026.01.01",
        analyzed=analyzed,
        pgn="1. e4 e5 1-0\n",
    )


def _summary(accuracy: float = 80.0, opening: float = 70.0, *, endgame_type="Rook", group="Rook", middlegame_end=20):
    stats = SimpleNamespace(accuracy=accuracy)
    phase = SimpleNamespace(accuracy=opening)
    return SimpleNamespace(
        white_stats=stats,
        black_stats=stats,
        white_opening=phase,
        black_opening=phase,
        endgame_type=endgame_type,
        endgame_type_group=group,
        middlegame_end=middlegame_end,
    )


class TestPlayerStatsTreeService(unittest.TestCase):
    def test_opening_tree_counts_and_prunes(self) -> None:
        games = [_game("Ada", "Ben"), _game("Ada", "Cara")]
        summaries = [_summary(), _summary()]
        moves = {
            0: [MoveData(1, white_move="e4", black_move="e5", fen_white="fen-e4", fen_black="fen-e5")],
            1: [MoveData(1, white_move="e4", black_move="c5", fen_white="fen-e4", fen_black="fen-c5")],
        }

        tree = build_opening_tree(
            player="Ada",
            name_is_regex=False,
            analyzed_games=games,
            summaries=summaries,
            moves_for_index=lambda gi, _game: moves[gi],
            opening_lookup=lambda fen: ("C20", "King's Pawn") if fen == "fen-e4" else ("", ""),
            max_depth=4,
            min_games=2,
        )

        self.assertEqual(tree["games"], 2)
        self.assertEqual(tree["white_games"], 2)
        self.assertIn("e4", tree["children"])
        self.assertEqual(tree["children"]["e4"]["games"], 2)
        self.assertEqual(tree["children"]["e4"]["eco"], "C20")
        self.assertEqual(tree["children"]["e4"]["children"], {})

    def test_opening_path_and_endgame_filter(self) -> None:
        games = [_game("Ada", "Ben"), _game("Ada", "Cara")]
        moves = {
            0: [MoveData(1, white_move="e4", black_move="e5")],
            1: [MoveData(1, white_move="d4", black_move="d5")],
        }
        path_matches = games_for_opening_path(
            player="Ada",
            analyzed_games=games,
            moves_for_index=lambda gi, _game: moves[gi],
            san_path=["e4", "e5"],
        )
        self.assertEqual(len(path_matches), 1)
        self.assertIs(path_matches[0][0], games[0])
        self.assertEqual(path_matches[0][1], 2)

        endgame_matches = games_for_endgame_filter(
            analyzed_games=games,
            summaries=[_summary(endgame_type="Rook", group="Rook", middlegame_end=18), _summary(endgame_type="Pawn", group="Pawn")],
            group_key="Rook",
        )
        self.assertEqual(len(endgame_matches), 1)
        self.assertEqual(endgame_matches[0][1], 36)

    def test_significant_moves_and_pressure_rows(self) -> None:
        game = _game("Ada", "Ben")
        moves = [
            MoveData(
                1,
                white_move="e4",
                black_move="e5",
                cpl_white="12",
                assess_white="Brilliant",
                fen_white="after-e4",
                fen_black="after-e5",
            ),
            MoveData(
                2,
                white_move="Qh5",
                cpl_white="180",
                assess_white="Blunder",
                fen_white="after-qh5",
            ),
        ]
        top = top_moves_by_assessment(
            player="Ada",
            name_is_regex=False,
            analyzed_games=[game],
            moves_for_index=lambda _gi, _game: moves,
            assessment_match="Brilliant",
            match_startswith=True,
            max_moves=5,
            sort_cpl_ascending=True,
        )
        self.assertEqual(top, [(game, 1)])

        rows = significant_move_report_rows(
            player="Ada",
            name_is_regex=False,
            analyzed_games=[game],
            moves_for_index=lambda _gi, _game: moves,
            assessment_match="Blunder",
            match_startswith=False,
            max_moves=5,
            sort_cpl_ascending=False,
        )
        self.assertEqual(rows[0]["san"], "Qh5")
        self.assertEqual(rows[0]["fen_before"], "after-e5")

        pressure = pressure_blunder_report_rows(
            player="Ada",
            name_is_regex=False,
            analyzed_games=[game],
            moves_for_index=lambda _gi, _game: moves,
            refs=[PressureBlunderRef(game_index=0, ply=3, cpl=180.0)],
            max_moves=5,
        )
        self.assertEqual(pressure[0]["move"], "2. Qh5")
