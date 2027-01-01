"""Manual Analysis position label formatting."""

from __future__ import annotations

import unittest

import chess

from app.utils.manual_analysis_position import format_manual_analysis_position_label


class TestManualAnalysisPositionLabel(unittest.TestCase):
    def test_no_game(self) -> None:
        self.assertEqual(
            format_manual_analysis_position_label(has_game=False),
            "Position: No game loaded",
        )

    def test_starting_position_from_board(self) -> None:
        self.assertEqual(
            format_manual_analysis_position_label(
                has_game=True,
                board=chess.Board(),
                path=(),
            ),
            "Position: Starting Position (White to move)",
        )

    def test_after_first_move_uses_board_turn(self) -> None:
        board = chess.Board()
        board.push_san("e4")
        self.assertEqual(
            format_manual_analysis_position_label(
                has_game=True,
                board=board,
                path=(0,),
            ),
            "Position: Move 1 (Black to move)",
        )

    def test_path_fallback_without_board(self) -> None:
        self.assertEqual(
            format_manual_analysis_position_label(has_game=True, path=(0, 0)),
            "Position: Move 2 (White to move)",
        )
