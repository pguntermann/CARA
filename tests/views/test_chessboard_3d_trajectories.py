"""3D board shows the same positional-plan trajectories as the 2D board."""

from __future__ import annotations

import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import chess
from PyQt6.QtWidgets import QApplication

from app.config.config_loader import ConfigLoader
from app.models.board_model import BoardModel
from app.models.evaluation_model import EvaluationModel
from app.services.pv_plan_parser_service import PieceTrajectory
from app.views.widgets.chessboard_widget import ChessBoardWidget


class TestChessBoard3DTrajectories(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])
        cls.config = ConfigLoader().load()

    def _board(self) -> tuple[ChessBoardWidget, BoardModel]:
        model = BoardModel()
        widget = ChessBoardWidget(self.config, model, EvaluationModel())
        widget.set_use_3d_board(True)
        return widget, model

    def test_plan_paths_sync_onto_the_3d_board(self) -> None:
        widget, model = self._board()
        plan = PieceTrajectory(
            piece_type="n",
            piece_color=True,
            squares=[chess.F3, chess.G5, chess.F7],
            ply_indices=[0, 2, 4],
            starting_square=chess.G1,
        )
        model.set_positional_plans([plan])
        widget._sync_3d_trajectories()

        overlays = widget.board_3d_widget._trajectories
        self.assertEqual(len(overlays), 1)
        self.assertEqual(overlays[0]["squares"], [chess.G1, chess.F3, chess.G5, chess.F7])
        self.assertTrue(overlays[0]["has_start"])
        self.assertEqual(tuple(overlays[0]["color_full"]), tuple(widget.trajectory_color_end))
        widget.close()

    def test_path_style_change_rebuilds_straight_or_bezier(self) -> None:
        widget, model = self._board()
        model.set_positional_plans(
            [
                PieceTrajectory(
                    piece_type="n",
                    piece_color=True,
                    squares=[chess.F3, chess.G5],
                    ply_indices=[0, 2],
                    starting_square=chess.G1,
                )
            ]
        )
        widget.trajectory_use_straight_lines = True
        widget._sync_3d_trajectories()
        self.assertTrue(widget.board_3d_widget._trajectories[0]["use_straight"])

        widget.trajectory_use_straight_lines = False
        widget._sync_3d_trajectories()
        self.assertFalse(widget.board_3d_widget._trajectories[0]["use_straight"])
        widget.close()

    def test_clearing_the_plan_removes_3d_trajectories(self) -> None:
        widget, model = self._board()
        model.set_positional_plans(
            [
                PieceTrajectory(
                    piece_type="n",
                    piece_color=True,
                    squares=[chess.F3, chess.G5],
                    ply_indices=[0, 2],
                    starting_square=chess.G1,
                )
            ]
        )
        widget._sync_3d_trajectories()
        self.assertEqual(len(widget.board_3d_widget._trajectories), 1)
        model.set_positional_plans([])
        widget._sync_3d_trajectories()
        self.assertEqual(widget.board_3d_widget._trajectories, [])
        widget.close()


if __name__ == "__main__":
    unittest.main()
