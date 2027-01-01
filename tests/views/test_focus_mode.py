"""Focus Mode hides board chrome and the game-info header without changing preferences."""

from __future__ import annotations

import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtWidgets import QApplication

from app.config.config_loader import ConfigLoader
from app.models.board_model import BoardModel
from app.models.evaluation_model import EvaluationModel
from app.views.main_panel import MainPanel
from app.views.widgets.chessboard_widget import ChessBoardWidget


class TestFocusMode(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])
        cls.config = ConfigLoader().load()

    def test_model_toggle_keeps_widget_preferences(self) -> None:
        model = BoardModel()
        model.set_show_game_info(True)
        model.set_show_material_widget(True)
        seen = []
        model.focus_mode_changed.connect(seen.append)

        model.toggle_focus_mode()
        self.assertTrue(model.focus_mode)
        self.assertTrue(model.show_game_info)
        self.assertTrue(model.show_material_widget)
        self.assertFalse(model.chrome_visible(True))
        self.assertEqual(seen, [True])

        model.toggle_focus_mode()
        self.assertFalse(model.focus_mode)
        self.assertTrue(model.chrome_visible(model.show_material_widget))
        self.assertEqual(seen, [True, False])

    def test_board_widgets_hide_and_restore(self) -> None:
        model = BoardModel()
        model.set_show_evaluation_bar(True)
        model.set_show_material_widget(True)
        model.set_show_game_tags_widget(True)
        model.set_show_turn_indicator(True)
        model.set_show_castling_rights_widget(True)
        widget = ChessBoardWidget(self.config, model, EvaluationModel())
        widget.resize(640, 900)
        widget.show()
        self.app.processEvents()

        self.assertTrue(widget.evaluation_bar.isVisible())
        self.assertTrue(widget.material_widget.isVisible())
        self.assertTrue(widget.game_tags_widget.isVisible())
        self.assertTrue(widget.show_turn_indicator)
        chrome_board_size = widget.board_size
        chrome_reserves = widget._chrome_side_reserves()
        self.assertGreater(chrome_reserves["left"] + chrome_reserves["right"], 0)

        model.set_focus_mode(True)
        self.app.processEvents()
        self.assertFalse(widget.evaluation_bar.isVisible())
        self.assertFalse(widget.material_widget.isVisible())
        self.assertFalse(widget.game_tags_widget.isVisible())
        self.assertFalse(widget.show_turn_indicator)
        self.assertTrue(model.show_evaluation_bar)
        self.assertTrue(model.show_material_widget)
        focus_reserves = widget._chrome_side_reserves()
        self.assertEqual(focus_reserves["left"] + focus_reserves["right"], 0)
        self.assertGreater(widget.board_size, chrome_board_size)

        model.set_focus_mode(False)
        self.app.processEvents()
        self.assertTrue(widget.evaluation_bar.isVisible())
        self.assertTrue(widget.material_widget.isVisible())
        self.assertTrue(widget.game_tags_widget.isVisible())
        self.assertTrue(widget.show_turn_indicator)
        widget.close()

    def test_game_info_header_hides_and_restores(self) -> None:
        model = BoardModel()
        model.set_show_game_info(True)
        panel = MainPanel(self.config, model, evaluation_model=EvaluationModel())
        panel.resize(900, 700)
        panel.show()
        self.app.processEvents()
        self.assertTrue(panel.game_info_view.isVisible())
        chrome_board_height = panel.chessboard_view.height()

        model.set_focus_mode(True)
        self.app.processEvents()
        self.assertFalse(panel.game_info_view.isVisible())
        self.assertTrue(model.show_game_info)
        self.assertGreater(panel.chessboard_view.height(), chrome_board_height)

        model.set_focus_mode(False)
        self.app.processEvents()
        self.assertTrue(panel.game_info_view.isVisible())
        panel.close()

    def test_3d_viewport_fills_view_in_focus_mode(self) -> None:
        model = BoardModel()
        model.set_show_evaluation_bar(True)
        model.set_show_material_widget(True)
        widget = ChessBoardWidget(self.config, model, EvaluationModel())
        widget.resize(640, 900)
        widget.show()
        widget.set_use_3d_board(True)
        self.app.processEvents()
        widget._sync_3d_board_geometry()
        square = widget.board_3d_widget.geometry()
        self.assertEqual(square.width(), square.height())
        self.assertLess(square.height(), widget.height())

        model.set_focus_mode(True)
        self.app.processEvents()
        widget._sync_3d_board_geometry()
        filled = widget.board_3d_widget.geometry()
        self.assertEqual(filled, widget.rect())
        self.assertGreater(filled.height(), filled.width())

        model.set_focus_mode(False)
        self.app.processEvents()
        widget._sync_3d_board_geometry()
        restored = widget.board_3d_widget.geometry()
        self.assertEqual(restored.width(), restored.height())
        self.assertLess(restored.height(), widget.height())
        widget.close()


if __name__ == "__main__":
    unittest.main()
