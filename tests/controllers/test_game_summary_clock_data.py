"""Game Summary controller builds clock series from the active PGN."""

from __future__ import annotations

import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtWidgets import QApplication

from app.controllers.game_summary_controller import GameSummaryController
from app.models.database_model import GameData
from app.models.game_model import GameModel


_CLOCK_PGN = """[TimeControl "300+0"]

1. e4 { [%clk 0:04:50] } e5 { [%clk 0:04:40] } *
"""


class TestGameSummaryClockData(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._app = QApplication.instance() or QApplication([])

    def test_controller_builds_clock_and_remaining_series(self) -> None:
        game_model = GameModel()
        game_model.set_active_game(
            GameData(game_number=1, white="Ada", black="Ben", result="*", pgn=_CLOCK_PGN)
        )
        controller = GameSummaryController({}, game_model)
        clock = controller.get_game_clock()
        series = controller.get_remaining_time_series()
        contexts = controller.get_move_clock_contexts()
        self.assertIsNotNone(clock)
        self.assertIsNotNone(series)
        assert series is not None
        self.assertEqual(series.white[0], (0, 300.0))
        self.assertTrue(contexts)
