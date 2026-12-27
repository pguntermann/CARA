"""The evaluation bar stays idle after its orientation is already applied."""

from __future__ import annotations

import os
import time
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtWidgets import QApplication

from app.config.config_loader import ConfigLoader
from app.models.board_model import BoardModel
from app.models.evaluation_model import EvaluationModel
from app.views.widgets.chessboard_widget import ChessBoardWidget
from app.views.widgets.evaluation_bar_widget import EvaluationBarWidget


class TestEvaluationBarRepaint(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])
        cls.config = ConfigLoader().load()

    def test_repeated_orientation_does_not_request_another_paint(self) -> None:
        bar = EvaluationBarWidget(self.config)
        updates = {"count": 0}
        original_update = bar.update

        def counted_update(*args, **kwargs):
            updates["count"] += 1
            return original_update(*args, **kwargs)

        bar.update = counted_update
        bar.set_orientation("vertical")
        updates["count"] = 0
        bar.set_orientation("vertical")
        bar.set_orientation("vertical")
        self.assertEqual(updates["count"], 0)

        bar.set_orientation("horizontal")
        self.assertEqual(updates["count"], 1)
        self.assertEqual(bar.minimumHeight(), bar.bar_width)
        self.assertEqual(bar.maximumHeight(), bar.bar_width)

    def test_visible_evaluation_bar_does_not_keep_repainting_the_board(self) -> None:
        board = ChessBoardWidget(self.config, BoardModel(), EvaluationModel())
        board.resize(640, 640)
        board.show()
        board.set_evaluation_bar_visible(True)
        self.app.processEvents()

        paints = {"board": 0, "bar": 0}
        original_board_paint = board.paintEvent
        original_bar_paint = board.evaluation_bar.paintEvent

        def board_paint(event) -> None:
            paints["board"] += 1
            original_board_paint(event)

        def bar_paint(event) -> None:
            paints["bar"] += 1
            original_bar_paint(event)

        board.paintEvent = board_paint
        board.evaluation_bar.paintEvent = bar_paint

        end = time.time() + 0.4
        while time.time() < end:
            self.app.processEvents()
            time.sleep(0.01)

        self.assertLess(paints["board"], 5)
        self.assertLess(paints["bar"], 5)
        board.close()
