"""Center-over-board game info may extend past the board edges."""

from __future__ import annotations

import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import QPoint
from PyQt6.QtWidgets import QApplication

from app.config.config_loader import ConfigLoader
from app.models.board_model import BoardModel
from app.views.main_panel import GAME_INFO_CENTER_IN_VIEW, GAME_INFO_CENTER_OVER_BOARD, MainPanel


class TestGameInfoCenterOverBoard(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._app = QApplication.instance() or QApplication([])
        cls._config = ConfigLoader().load()

    def setUp(self) -> None:
        self.panel = MainPanel(self._config, BoardModel())
        self.panel.resize(720, 640)
        self.panel.show()
        self._app.processEvents()
        self.panel.game_info_view.set_white_player("Carlsen", 2830)
        self.panel.game_info_view.set_black_player("Caruana", 2805)
        self.panel.game_info_view.set_result("1-0")
        self.panel.set_game_info_center_mode(GAME_INFO_CENTER_OVER_BOARD)
        self.panel._update_game_info_center_margins()
        self._app.processEvents()

    def tearDown(self) -> None:
        self.panel.close()

    def _board_span(self) -> tuple[int, int, float]:
        chessboard = self.panel.chessboard_view.chessboard
        dims = chessboard._calculate_board_dimensions()
        board_left_cb = int(dims["board_border_start"])
        coord_gutter_w = board_left_cb - int(dims["board_group_start_x"])
        board_w = int(dims["total_board_width"]) - coord_gutter_w
        board_left = int(chessboard.mapTo(self.panel, QPoint(board_left_cb, 0)).x())
        return board_left, board_w, board_left + board_w / 2.0

    def _content_span(self) -> tuple[int, int]:
        margins = self.panel.game_info_view._outer_layout.contentsMargins()
        return margins.left(), self.panel.width() - margins.right()

    def test_header_can_extend_past_the_board_and_stays_centered(self) -> None:
        board_left, board_w, board_center = self._board_span()
        content_left, content_right = self._content_span()
        content_w = content_right - content_left
        self.assertGreater(content_w, board_w)
        self.assertLess(content_left, board_left)
        self.assertGreater(content_right, board_left + board_w)
        self.assertLess(abs(((content_left + content_right) / 2.0) - board_center), 1.5)

        row_hint = 32 + sum(
            getattr(self.panel.game_info_view, name).sizeHint().width()
            for name in (
                "white_name_label",
                "white_elo_label",
                "result_label",
                "black_name_label",
                "black_elo_label",
            )
        )
        self.assertGreater(row_hint, board_w)
        self.assertLessEqual(row_hint, content_w)
        for name in ("white_name_label", "black_name_label", "result_label"):
            label = getattr(self.panel.game_info_view, name)
            self.assertGreaterEqual(label.width(), label.sizeHint().width())

    def test_center_in_view_uses_the_panel_padding_only(self) -> None:
        self.panel.set_game_info_center_mode(GAME_INFO_CENTER_IN_VIEW)
        self._app.processEvents()
        margins = self.panel.game_info_view._outer_layout.contentsMargins()
        base = self.panel.game_info_view._margin_base_ltrb
        self.assertEqual((margins.left(), margins.right()), (base[0], base[2]))
