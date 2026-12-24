"""Game tags widget sizes to its chips instead of reserving a large band."""

from __future__ import annotations

import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtWidgets import QApplication

from app.config.config_loader import ConfigLoader
from app.models.board_model import BoardModel
from app.models.evaluation_model import EvaluationModel
from app.views.widgets.chessboard_widget import ChessBoardWidget
from app.views.widgets.game_tags_widget import GameTagsWidget


def _app() -> QApplication:
    return QApplication.instance() or QApplication([])


class TestGameTagsWidgetSize(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = _app()
        cls.config = ConfigLoader().load()

    def test_empty_and_few_tags_stay_near_one_chip_row(self) -> None:
        widget = GameTagsWidget(self.config)
        widget.set_attachment_side("right")
        empty_w, empty_h = widget.measure_flow(widget.widget_width)
        self.assertEqual(empty_h, widget.minimum_content_extent())
        self.assertLess(empty_h, 120)
        self.assertEqual(widget.preferred_along_size("right", 400), 0)
        self.assertEqual(widget.preferred_cross_size("right", 22), 0)
        self.assertEqual(widget.preferred_cross_size("top", 22), 0)

        widget._chips = [
            widget._make_chip("Brilliant", (80, 160, 90), managed=True),
            widget._make_chip("Study", (90, 120, 180), managed=True),
        ]
        for chip in widget._chips:
            chip.show()
        widget.resize(widget.widget_width, 80)
        widget._layout_chips()
        _used_w, used_h = widget.measure_flow(widget.widget_width)
        chip_bottom = max(chip.y() + chip.height() for chip in widget._chips)
        self.assertGreaterEqual(used_h, widget.minimum_content_extent())
        self.assertEqual(used_h, chip_bottom)
        self.assertLess(used_h, chip_bottom + widget.context_menu_padding())
        self.assertEqual(widget.preferred_along_size("right", 400), used_h)

    def test_chips_align_toward_the_board_on_left_and_right(self) -> None:
        widget = GameTagsWidget(self.config)
        widget._chips = [
            widget._make_chip("Win", (80, 160, 90), managed=True),
            widget._make_chip("Study", (90, 120, 180), managed=True),
            widget._make_chip("Theory", (120, 90, 70), managed=True),
        ]
        for chip in widget._chips:
            chip.show()
        widget.resize(widget.widget_width, 160)

        widget.set_attachment_side("right")
        widget._layout_chips()
        right_rows: dict[int, list] = {}
        for chip in widget._chips:
            self.assertLessEqual(chip.width(), widget.width())
            right_rows.setdefault(chip.y(), []).append(chip)
        for row in right_rows.values():
            self.assertEqual(min(chip.x() for chip in row), 0)

        widget.set_attachment_side("left")
        widget._layout_chips()
        left_rows: dict[int, list] = {}
        for chip in widget._chips:
            left_rows.setdefault(chip.y(), []).append(chip)
        for row in left_rows.values():
            right_edge = max(chip.x() + chip.width() for chip in row)
            self.assertLessEqual(abs(widget.width() - right_edge), 1)
            self.assertGreater(min(chip.x() for chip in row), 0)

    def test_board_lets_following_widgets_move_up_when_few_tags_are_shown(self) -> None:
        board = ChessBoardWidget(self.config, BoardModel(), EvaluationModel())
        board.resize(900, 700)
        board.show()
        board.set_evaluation_bar_visible(True)
        board.set_material_widget_visible(True)
        board.set_game_tags_widget_visible(True)
        board.set_castling_rights_widget_visible(True)
        board.game_tags_widget._chips = [
            board.game_tags_widget._make_chip("Brilliant", (80, 160, 90), managed=True)
        ]
        board.game_tags_widget._chips[0].show()
        board._reflow_chrome()
        self.app.processEvents()

        tags_slot = board._chrome_slots["game_tags_widget"][1]
        turn_slot = board._chrome_slots["turn_indicator"][1]
        castling_slot = board._chrome_slots["castling_rights_widget"][1]
        group_bottom = board._board_group_edges()[3]
        chip = board.game_tags_widget._chips[0]
        self.assertLess(tags_slot.height(), 120)
        self.assertGreater(tags_slot.height(), 0)
        self.assertLessEqual(board.game_tags_widget.height() - (chip.y() + chip.height()), 4)
        self.assertLess(tags_slot.height(), chip.height() + 8)
        self.assertGreater(turn_slot.top(), tags_slot.bottom())
        self.assertLessEqual(group_bottom - castling_slot.bottom(), 8)

    def test_top_attachment_does_not_reserve_space_under_the_chips(self) -> None:
        from app.services.board_widget_layout import place_widget

        board = ChessBoardWidget(self.config, BoardModel(), EvaluationModel())
        board.resize(900, 700)
        board.show()
        board.set_game_tags_widget_visible(True)
        board.game_tags_widget._chips = [
            board.game_tags_widget._make_chip("Brilliant", (80, 160, 90), managed=True)
        ]
        board.game_tags_widget._chips[0].show()
        board._board_model.set_widget_layout(
            place_widget(board._board_model.widget_layout, "game_tags_widget", "top", 0, "start")
        )
        board._reflow_chrome()
        self.app.processEvents()

        tags = board.game_tags_widget
        chip = tags._chips[0]
        tags_slot = board._chrome_slots["game_tags_widget"][1]
        self.assertEqual(tags_slot.height(), tags.measure_flow(tags_slot.width())[1])
        self.assertLessEqual(tags.height() - (chip.y() + chip.height()), 4)
        self.assertLessEqual(tags.width() - (chip.x() + chip.width()), 4)
        hit = tags.geometry().bottomLeft()
        hit.setY(hit.y() + 10)
        self.assertTrue(board._game_tags_context_hit(hit))

    def test_moving_wrapped_tags_to_top_keeps_them_above_the_board(self) -> None:
        from PyQt6.QtCore import QRect
        from app.services.board_widget_layout import place_widget

        board = ChessBoardWidget(self.config, BoardModel(), EvaluationModel())
        board.resize(640, 480)
        board.show()
        board.set_evaluation_bar_visible(False)
        board.set_material_widget_visible(True)
        board.set_game_tags_widget_visible(True)
        board.set_castling_rights_widget_visible(True)
        tags = board.game_tags_widget
        names = ["Brilliant", "Study", "Theory", "Tactics", "Endgame", "Attack", "Novelty"]
        tags._chips = [tags._make_chip(name, (80, 160, 90), managed=True) for name in names]
        for chip in tags._chips:
            chip.show()
        board._reflow_chrome()
        board._board_model.set_widget_layout(
            place_widget(board._board_model.widget_layout, "game_tags_widget", "top", 0, "end")
        )
        self.app.processEvents()

        group_left, group_top, group_right, group_bottom = board._board_group_edges()
        board_rect = QRect(group_left, group_top, group_right - group_left, group_bottom - group_top)
        self.assertFalse(tags.geometry().intersects(board_rect))
        self.assertLessEqual(tags.geometry().bottom(), group_top)
        last_chip = tags._chips[-1]
        self.assertLessEqual(last_chip.y() + last_chip.height(), tags.height())

    def test_pressing_a_tag_chip_starts_a_widget_drag(self) -> None:
        from PyQt6.QtCore import QEvent, QPoint, QPointF, Qt
        from PyQt6.QtGui import QMouseEvent

        board = ChessBoardWidget(self.config, BoardModel(), EvaluationModel())
        board.resize(800, 640)
        board.show()
        board.set_game_tags_widget_visible(True)
        tags = board.game_tags_widget
        # Chips created after setup must still be draggable. ChildAdded used to
        # miss them because PyQt reports the new button as a plain QWidget.
        chip = tags._make_chip("Brilliant", (220, 70, 70), managed=True)
        chip.show()
        tags._chips = [chip]
        board._reflow_chrome()
        self.app.processEvents()

        def send(widget, event_type, local, button, buttons) -> None:
            event = QMouseEvent(
                event_type,
                QPointF(local),
                QPointF(widget.mapToGlobal(local)),
                button,
                buttons,
                Qt.KeyboardModifier.NoModifier,
            )
            QApplication.sendEvent(widget, event)

        center = chip.rect().center()
        send(chip, QEvent.Type.MouseButtonPress, center, Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton)
        self.assertEqual(board._chrome_drag_widget_id, "game_tags_widget")
        send(
            chip,
            QEvent.Type.MouseMove,
            center + QPoint(24, 24),
            Qt.MouseButton.NoButton,
            Qt.MouseButton.LeftButton,
        )
        self.assertTrue(board._chrome_dragging)
        board._finish_chrome_drag(commit=False)

    def test_locked_layout_does_not_start_a_widget_drag(self) -> None:
        from PyQt6.QtCore import QEvent, QPointF, Qt
        from PyQt6.QtGui import QMouseEvent

        board = ChessBoardWidget(self.config, BoardModel(), EvaluationModel())
        board.resize(800, 640)
        board.show()
        board.set_game_tags_widget_visible(True)
        tags = board.game_tags_widget
        chip = tags._make_chip("Brilliant", (220, 70, 70), managed=True)
        chip.show()
        tags._chips = [chip]
        board._reflow_chrome()
        board.set_widget_layout_locked(True)
        self.app.processEvents()

        center = chip.rect().center()
        press = QMouseEvent(
            QEvent.Type.MouseButtonPress,
            QPointF(center),
            QPointF(chip.mapToGlobal(center)),
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )
        QApplication.sendEvent(chip, press)
        self.assertIsNone(board._chrome_drag_widget_id)
        move = QMouseEvent(
            QEvent.Type.MouseMove,
            QPointF(center.x() + 24, center.y() + 24),
            QPointF(chip.mapToGlobal(center)),
            Qt.MouseButton.NoButton,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )
        QApplication.sendEvent(chip, move)
        self.assertFalse(board._chrome_dragging)

        model = board._board_model
        model.set_lock_widget_layout(True)
        self.assertTrue(board._widget_layout_locked)
        model.set_lock_widget_layout(False)
        self.assertFalse(board._widget_layout_locked)

    def test_empty_tags_reserve_board_space_only_after_chips_appear(self) -> None:
        from app.services.board_widget_layout import place_widget

        board = ChessBoardWidget(self.config, BoardModel(), EvaluationModel())
        board.resize(900, 700)
        board.show()
        board.set_evaluation_bar_visible(False)
        board.set_material_widget_visible(False)
        board.set_game_tags_widget_visible(False)
        board.set_castling_rights_widget_visible(False)
        board.show_turn_indicator = False
        board._reflow_chrome()
        self.app.processEvents()
        bare_group = board._board_group_edges()
        bare_size = board._calculate_board_dimensions()["board_size"]

        board.set_game_tags_widget_visible(True)
        board.game_tags_widget._chips = []
        for side in ("left", "right", "top", "bottom"):
            layout = place_widget(board._board_model.widget_layout, "game_tags_widget", side, 0, "start")
            board._board_model.set_widget_layout(layout)
            board._reflow_chrome()
            self.app.processEvents()
            self.assertEqual(board._board_group_edges(), bare_group)
            self.assertEqual(board._calculate_board_dimensions()["board_size"], bare_size)
            self.assertEqual(board._chrome_side_reserves()[side], 0)
            hit = board.game_tags_widget.geometry().center()
            self.assertTrue(board._game_tags_context_hit(hit))

        chip = board.game_tags_widget._make_chip("Brilliant", (80, 160, 90), managed=True)
        chip.show()
        board.game_tags_widget._chips = [chip]
        board._board_model.set_widget_layout(
            place_widget(board._board_model.widget_layout, "game_tags_widget", "right", 0, "start")
        )
        board._reflow_chrome()
        self.app.processEvents()
        self.assertGreater(board._chrome_side_reserves()["right"], 0)
        self.assertLess(board._board_group_edges()[2], bare_group[2])
        board.close()

    def test_empty_tags_do_not_shift_a_centered_top_widget(self) -> None:
        from app.services.board_widget_layout import place_widget

        board = ChessBoardWidget(self.config, BoardModel(), EvaluationModel())
        board.resize(1000, 760)
        board.show()
        board.set_material_widget_visible(True)
        board.set_game_tags_widget_visible(True)
        board.set_evaluation_bar_visible(False)
        board.game_tags_widget._chips = []
        layout = place_widget(board._board_model.widget_layout, "game_tags_widget", "top", 0, "center")
        layout = place_widget(layout, "material_widget", "top", 0, "center")
        board._board_model.set_widget_layout(layout)
        board._reflow_chrome()
        self.app.processEvents()

        group_left, _group_top, group_right, _group_bottom = board._board_group_edges()
        material = board.material_widget.geometry()
        material_delta = abs(material.center().x() - (group_left + group_right) / 2)
        self.assertLessEqual(material_delta, 2)
        self.assertFalse(material.intersects(board.game_tags_widget.geometry()))

        layout = place_widget(layout, "material_widget", "top", 1, "center")
        board._board_model.set_widget_layout(layout)
        board._reflow_chrome()
        self.app.processEvents()
        group_left, _group_top, group_right, _group_bottom = board._board_group_edges()
        material = board.material_widget.geometry()
        material_delta = abs(material.center().x() - (group_left + group_right) / 2)
        self.assertLessEqual(material_delta, 2)
        self.assertFalse(material.intersects(board.game_tags_widget.geometry()))

    def test_bottom_widgets_sit_below_the_file_coordinates(self) -> None:
        from PyQt6.QtCore import QRect
        from app.services.board_widget_layout import place_widget

        board = ChessBoardWidget(self.config, BoardModel(), EvaluationModel())
        board.resize(1000, 760)
        board.show()
        board.set_material_widget_visible(True)
        board.set_game_tags_widget_visible(True)
        board.set_evaluation_bar_visible(False)
        board.game_tags_widget._chips = []
        layout = place_widget(board._board_model.widget_layout, "game_tags_widget", "bottom", 0, "center")
        layout = place_widget(layout, "material_widget", "bottom", 1, "center")
        board._board_model.set_widget_layout(layout)
        board._reflow_chrome()
        self.app.processEvents()

        dims = board._calculate_board_dimensions()
        coord_top = int(dims["start_y"]) + int(dims["board_size"]) + int(dims["border_size"])
        coord = QRect(int(dims["start_x"]), coord_top, int(dims["board_size"]), board._coordinate_extent())
        group_bottom = board._board_group_edges()[3]
        self.assertGreater(board._coordinate_extent(), 0)
        self.assertEqual(group_bottom, coord_top + board._coordinate_extent())
        self.assertFalse(board.game_tags_widget.geometry().intersects(coord))
        self.assertFalse(board.material_widget.geometry().intersects(coord))
        self.assertGreaterEqual(board.game_tags_widget.geometry().top(), group_bottom)
        self.assertGreaterEqual(board.material_widget.geometry().top(), group_bottom)

    def test_right_click_on_a_tag_opens_the_tags_menu(self) -> None:
        from PyQt6.QtGui import QContextMenuEvent

        board = ChessBoardWidget(self.config, BoardModel(), EvaluationModel())
        board.resize(800, 640)
        board.show()
        board.set_game_tags_widget_visible(True)
        tags = board.game_tags_widget
        chip = tags._make_chip("Brilliant", (220, 70, 70), managed=True)
        chip.show()
        tags._chips = [chip]
        board._reflow_chrome()
        self.app.processEvents()

        opened = []
        tags._on_context_menu_requested = lambda pos: opened.append(pos)
        local = chip.rect().center()
        event = QContextMenuEvent(
            QContextMenuEvent.Reason.Mouse,
            local,
            chip.mapToGlobal(local),
        )
        QApplication.sendEvent(chip, event)
        self.assertEqual(len(opened), 1)

        below = tags.geometry().bottomLeft()
        below.setY(below.y() + 10)
        self.assertTrue(board._game_tags_context_hit(below))
        board_center = board.rect().center()
        self.assertFalse(board._game_tags_context_hit(board_center))

    def test_drop_outline_matches_the_top_left_landing_slot(self) -> None:
        from PyQt6.QtCore import QPoint
        from app.services.board_widget_layout import place_widget

        board = ChessBoardWidget(self.config, BoardModel(), EvaluationModel())
        board.resize(900, 700)
        board.show()
        board.set_evaluation_bar_visible(True)
        board.set_material_widget_visible(True)
        board.set_game_tags_widget_visible(True)
        board.set_castling_rights_widget_visible(True)
        board._reflow_chrome()
        self.app.processEvents()

        group_left, group_top, _group_right, _group_bottom = board._board_group_edges()
        board._chrome_drag_widget_id = "turn_indicator"
        board._chrome_dragging = True
        side, align, index = board._chrome_drop_target(QPoint(group_left + 8, max(2, group_top - 20)))
        board._chrome_drop_side = side
        board._chrome_drop_align = align
        board._chrome_drop_index = index
        preview = board._chrome_drop_preview_rect()
        self.assertIsNotNone(preview)
        self.assertEqual(side, "top")
        self.assertEqual(align, "start")

        board.set_widget_layout(place_widget(board._widget_layout, "turn_indicator", side, index, align))
        self.app.processEvents()
        landing = board._chrome_slots["turn_indicator"][1]
        self.assertEqual(preview, landing)
        new_group_left = board._board_group_edges()[0]
        self.assertEqual(landing.left(), new_group_left)
