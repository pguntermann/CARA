"""Board model 3D view flag."""

from __future__ import annotations

import unittest

from PyQt6.QtWidgets import QApplication

from app.models.board_model import BoardModel


class TestBoardModel3D(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._app = QApplication.instance() or QApplication([])

    def test_toggle_use_3d_board_emits_signal(self) -> None:
        model = BoardModel()
        seen = []
        model.use_3d_board_changed.connect(seen.append)
        self.assertFalse(model.use_3d_board)
        model.toggle_use_3d_board()
        self.assertTrue(model.use_3d_board)
        self.assertEqual(seen, [True])
        model.set_use_3d_board(True)
        self.assertEqual(seen, [True])
        model.set_use_3d_board(False)
        self.assertFalse(model.use_3d_board)
        self.assertEqual(seen, [True, False])
