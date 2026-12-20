"""Material widget uses a compact row when attached to the top or bottom."""

from __future__ import annotations

import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtWidgets import QApplication

from app.config.config_loader import ConfigLoader
from app.models.board_model import BoardModel
from app.models.evaluation_model import EvaluationModel
from app.services.board_widget_layout import place_widget
from app.views.widgets.chessboard_widget import ChessBoardWidget
from app.views.widgets.material_widget import MaterialWidget


def _app() -> QApplication:
    return QApplication.instance() or QApplication([])


class TestMaterialWidgetLayout(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = _app()
        cls.config = ConfigLoader().load()

    def test_top_attachment_uses_a_short_wide_row(self) -> None:
        widget = MaterialWidget(self.config)
        side_height = widget.height()
        side_width = widget.width()
        widget.set_attachment_side("top", 640)
        self.assertGreater(widget.width(), side_width)
        self.assertLess(widget.height(), side_height)
        self.assertLessEqual(widget.height(), 48)
        widget.set_attachment_side("top", 280)
        self.assertLess(widget.width(), 588)
        self.assertLess(widget.height(), side_height)
        widget.set_attachment_side("right")
        self.assertEqual(widget.width(), side_width)
        self.assertEqual(widget.height(), side_height)

    def test_board_reserves_less_height_when_material_is_on_top(self) -> None:
        board = ChessBoardWidget(self.config, BoardModel(), EvaluationModel())
        board.resize(900, 700)
        board.show()
        board.set_material_widget_visible(True)
        board.set_evaluation_bar_visible(False)
        board._reflow_chrome()
        self.app.processEvents()
        side_reserve = board._chrome_side_reserves()["right"]

        board._board_model.set_widget_layout(
            place_widget(board._board_model.widget_layout, "material_widget", "top", 0, "start")
        )
        board._reflow_chrome()
        self.app.processEvents()

        material = board.material_widget
        self.assertEqual(board._chrome_slots["material_widget"][0], "top")
        self.assertLess(material.height(), side_reserve)
        self.assertGreater(material.width(), material.height())
        group_top = board._board_group_edges()[1]
        self.assertLessEqual(material.geometry().bottom(), group_top)
