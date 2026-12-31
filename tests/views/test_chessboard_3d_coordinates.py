"""3D board coordinates stay inside the frame and do not reserve a 2D margin."""

from __future__ import annotations

import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtWidgets import QApplication

from app.config.config_loader import ConfigLoader
from app.models.board_model import BoardModel
from app.models.evaluation_model import EvaluationModel
from app.views.widgets.chessboard_widget import ChessBoardWidget


class TestChessBoard3DCoordinates(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])
        cls.config = ConfigLoader().load()

    def test_3d_widget_is_created_only_when_enabled(self) -> None:
        board = ChessBoardWidget(self.config, BoardModel(), EvaluationModel())
        self.assertIsNone(board.board_3d_widget)
        board.set_use_3d_board(False)
        self.assertIsNone(board.board_3d_widget)
        board.set_use_3d_board(True)
        self.assertIsNotNone(board.board_3d_widget)
        self.assertFalse(board.board_3d_widget.isHidden())
        board.set_use_3d_board(False)
        self.assertIsNotNone(board.board_3d_widget)
        self.assertTrue(board.board_3d_widget.isHidden())
        board.close()

    def test_3d_coordinate_toggle_keeps_board_size(self) -> None:
        board = ChessBoardWidget(self.config, BoardModel(), EvaluationModel())
        board.resize(800, 700)
        board.show()
        board.show_coordinates = True
        board.set_use_3d_board(True)
        self.app.processEvents()
        shown = board._calculate_board_dimensions()["board_size"]
        shown_extent = board._coordinate_extent()

        board.show_coordinates = False
        board._invalidate_cache()
        hidden = board._calculate_board_dimensions()["board_size"]

        self.assertEqual(shown_extent, 0)
        self.assertEqual(shown, hidden)

        board.set_use_3d_board(False)
        board.show_coordinates = True
        board._invalidate_cache()
        two_d_shown = board._calculate_board_dimensions()["board_size"]
        board.show_coordinates = False
        board._invalidate_cache()
        two_d_hidden = board._calculate_board_dimensions()["board_size"]
        self.assertGreater(two_d_hidden, two_d_shown)
        board.close()
