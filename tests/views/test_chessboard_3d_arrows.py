"""3D board shows the same analysis arrows as the 2D board."""

from __future__ import annotations

import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import chess
from PyQt6.QtWidgets import QApplication

from app.config.config_loader import ConfigLoader
from app.models.board_model import BoardModel
from app.models.evaluation_model import EvaluationModel
from app.views.widgets.chessboard_widget import ChessBoardWidget


class TestChessBoard3DArrows(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])
        cls.config = ConfigLoader().load()

    def test_visible_arrows_follow_board_toggles(self) -> None:
        model = BoardModel()
        widget = ChessBoardWidget(self.config, model, EvaluationModel())
        widget.set_use_3d_board(True)
        model.set_fen(chess.STARTING_FEN, last_move=chess.Move.from_uci("e2e4"))
        model.set_best_next_move(chess.Move.from_uci("e7e5"))
        model.set_pv2_move(chess.Move.from_uci("c7c5"))
        model.set_pv3_move(chess.Move.from_uci("e7e6"))
        model.set_best_alternative_move(chess.Move.from_uci("d2d4"))
        widget._sync_3d_arrows()

        arrows = widget.board_3d_widget._arrows
        squares = {(item[0], item[1]) for item in arrows}
        self.assertEqual(
            squares,
            {
                (chess.E2, chess.E4),
                (chess.E7, chess.E5),
                (chess.C7, chess.C5),
                (chess.E7, chess.E6),
                (chess.D2, chess.D4),
            },
        )

        widget.show_pv2_arrow = False
        widget._sync_3d_arrows()
        squares = {(item[0], item[1]) for item in widget.board_3d_widget._arrows}
        self.assertNotIn((chess.C7, chess.C5), squares)
        widget.close()

    def test_plan_exploration_hides_analysis_arrows(self) -> None:
        model = BoardModel()
        widget = ChessBoardWidget(self.config, model, EvaluationModel())
        widget.set_use_3d_board(True)
        model.set_best_next_move(chess.Move.from_uci("e2e4"))
        model.set_hide_other_arrows_during_plan_exploration(True)
        model.set_active_pv_plan(1)
        widget._sync_3d_arrows()
        self.assertEqual(widget.board_3d_widget._arrows, [])
        widget.close()


if __name__ == "__main__":
    unittest.main()
