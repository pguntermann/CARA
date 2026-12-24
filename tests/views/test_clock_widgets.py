"""Clock widgets appear only when the active game encodes clock times."""

from __future__ import annotations

import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtWidgets import QApplication

from app.config.config_loader import ConfigLoader
from app.models.board_model import BoardModel
from app.models.database_model import GameData
from app.models.evaluation_model import EvaluationModel
from app.models.game_model import GameModel
from app.views.widgets.chessboard_widget import ChessBoardWidget


_CLOCK_PGN = """[Event "Clocks"]

1. e4 { [%clk 0:04:58] [%emt 0:00:02] } e5 { [%clk 0:05:01] } *
"""

_PLAIN_PGN = """[Event "No clocks"]

1. e4 e5 *
"""

_EMT_INCREMENT_PGN = """[Event "Elapsed increment"]
[TimeControl "300+2"]

1. e4 { [%emt 0:00:04] } e5 { [%emt 0:00:06] } *
"""

_CLK_INCREMENT_PGN = """[Event "Remaining increment"]
[TimeControl "300+2"]

1. e4 { [%clk 0:04:58] } e5 { [%clk 0:04:56] } *
"""


def _app() -> QApplication:
    return QApplication.instance() or QApplication([])


class TestClockWidgets(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = _app()
        cls.config = ConfigLoader().load()

    def _board(self) -> ChessBoardWidget:
        board = ChessBoardWidget(self.config)
        board.resize(640, 640)
        model = BoardModel()
        model.set_show_white_clock_widget(True)
        model.set_show_black_clock_widget(True)
        board.set_model(model)
        board.set_evaluation_model(EvaluationModel())
        return board

    def test_clock_widgets_stay_hidden_without_encoded_times(self) -> None:
        board = self._board()
        game_model = GameModel()
        game_model.set_active_game(GameData(1, pgn=_PLAIN_PGN))
        board.set_game_model(game_model)
        board.show()
        self.app.processEvents()
        self.assertFalse(board.white_clock_widget.isVisible())
        self.assertFalse(board.black_clock_widget.isVisible())
        self.assertNotIn("white_clock_widget", board._chrome_slots)
        self.assertNotIn("black_clock_widget", board._chrome_slots)

    def test_clock_widgets_show_both_values_and_can_hide_one_side(self) -> None:
        board = self._board()
        game_model = GameModel()
        game = GameData(1, pgn=_CLOCK_PGN)
        game_model.set_active_game(game)
        game_model.set_active_path((0,))
        board.set_game_model(game_model)
        board.show()
        self.app.processEvents()

        self.assertTrue(board.white_clock_widget.isVisible())
        self.assertTrue(board.black_clock_widget.isVisible())
        self.assertIn("white_clock_widget", board._chrome_slots)
        self.assertIn("black_clock_widget", board._chrome_slots)
        self.assertEqual(board.white_clock_widget._primary_text(), "4:58.0")
        self.assertEqual(board.white_clock_widget._secondary_text(), "0:02.0")
        self.assertEqual(board.white_clock_widget.toolTip(), "")
        self.assertEqual(board.black_clock_widget.toolTip(), "")
        self.assertEqual(
            board.white_clock_widget._captions(),
            [self.config["clock_time"]["remaining_label"], self.config["clock_time"]["elapsed_label"]],
        )
        self.assertEqual(board.black_clock_widget._primary_text(), self.config["clock_time"]["missing_value"])
        self.assertEqual(
            board.black_clock_widget._captions(),
            [self.config["clock_time"]["remaining_label"], self.config["clock_time"]["elapsed_label"]],
        )

        board._board_model.set_show_black_clock_widget(False)
        self.app.processEvents()
        self.assertTrue(board.white_clock_widget.isVisible())
        self.assertFalse(board.black_clock_widget.isVisible())
        self.assertNotIn("black_clock_widget", board._chrome_slots)

    def test_side_clocks_match_the_material_widget_width(self) -> None:
        board = self._board()
        game_model = GameModel()
        game_model.set_active_game(GameData(1, pgn=_CLOCK_PGN))
        board.set_game_model(game_model)
        layout = board._board_model.widget_layout
        layout["white_clock_widget"] = {"side": "right", "align": "start", "order": 2}
        layout["black_clock_widget"] = {"side": "right", "align": "start", "order": 3}
        board._board_model.set_widget_layout(layout)
        board.show()
        self.app.processEvents()

        side_width = int(self.config["ui"]["panels"]["main"]["board"]["material_widget"]["width"])
        self.assertEqual(board.white_clock_widget.width(), side_width)
        self.assertEqual(board.black_clock_widget.width(), side_width)
        self.assertEqual(board.material_widget.width(), side_width)

    def test_clock_widgets_reconstruct_remaining_time_from_elapsed_time(self) -> None:
        board = self._board()
        game_model = GameModel()
        game_model.set_active_game(GameData(1, pgn=_EMT_INCREMENT_PGN))
        game_model.set_active_path((0,))
        board.set_game_model(game_model)
        board.show()
        self.app.processEvents()

        self.assertTrue(board.white_clock_widget.isVisible())
        self.assertEqual(board.white_clock_widget._primary_text(), "4:58.0")
        self.assertEqual(board.white_clock_widget._secondary_text(), "0:04.0")
        self.assertEqual(
            board.white_clock_widget._captions(),
            [self.config["clock_time"]["remaining_label"], self.config["clock_time"]["elapsed_label"]],
        )
        self.assertEqual(board.black_clock_widget._primary_text(), "5:00.0")

    def test_clock_widgets_reconstruct_elapsed_time_from_remaining_time(self) -> None:
        board = self._board()
        game_model = GameModel()
        game_model.set_active_game(GameData(1, pgn=_CLK_INCREMENT_PGN))
        game_model.set_active_path((0,))
        board.set_game_model(game_model)
        board.show()
        self.app.processEvents()

        self.assertTrue(board.white_clock_widget.isVisible())
        self.assertEqual(board.white_clock_widget._primary_text(), "4:58.0")
        self.assertEqual(board.white_clock_widget._secondary_text(), "0:04.0")
        self.assertEqual(
            board.white_clock_widget._captions(),
            [self.config["clock_time"]["remaining_label"], self.config["clock_time"]["elapsed_label"]],
        )
        self.assertEqual(board.black_clock_widget._primary_text(), "5:00.0")
        self.assertEqual(
            board.black_clock_widget._secondary_text(),
            self.config["clock_time"]["missing_value"],
        )

        game_model.set_active_path((0, 0))
        self.app.processEvents()
        self.assertEqual(board.black_clock_widget._primary_text(), "4:56.0")
        self.assertEqual(board.black_clock_widget._secondary_text(), "0:06.0")

    def test_clock_captions_follow_the_encoded_time_kinds(self) -> None:
        board = self._board()
        widget = board.white_clock_widget
        remaining = self.config["clock_time"]["remaining_label"]
        elapsed = self.config["clock_time"]["elapsed_label"]

        widget.set_reading(clk_seconds=90, emt_seconds=None, show_clk=True, show_emt=False, active=False)
        self.assertEqual(widget._captions(), [remaining])

        widget.set_reading(clk_seconds=None, emt_seconds=12, show_clk=False, show_emt=True, active=False)
        self.assertEqual(widget._captions(), [elapsed])

        widget.set_reading(clk_seconds=90, emt_seconds=12, show_clk=True, show_emt=True, active=False)
        self.assertEqual(widget._captions(), [remaining, elapsed])
        remaining_caption_font = widget._readings()[0][4]
        elapsed_caption_font = widget._readings()[1][4]
        self.assertLess(elapsed_caption_font.pointSize(), remaining_caption_font.pointSize())
        self.assertLess(elapsed_caption_font.pointSize(), widget._readings()[1][2].pointSize())


if __name__ == "__main__":
    unittest.main()
