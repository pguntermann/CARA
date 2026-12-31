"""Longest-think move link in Game Summary key statistics."""

from __future__ import annotations

import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtGui import QColor, QFont
from PyQt6.QtWidgets import QApplication

from app.config.config_loader import ConfigLoader
from app.services.game_summary_clock_service import build_game_summary_clock
from app.services.game_summary_service import PlayerStatistics
from app.views.detail_summary_view import DetailSummaryView
from app.views.widgets.clickable_move_label import ClickableMoveLabel


_PGN = """[TimeControl "300+0"]

1. e4 { [%clk 0:04:50][%emt 0:00:10] } e5 { [%clk 0:04:40][%emt 0:00:20] }
2. Nf3 { [%clk 0:04:20][%emt 0:00:30] } Nc6 { [%clk 0:04:30][%emt 0:00:10] } *
"""


def _stats() -> PlayerStatistics:
    return PlayerStatistics(
        total_moves=2,
        analyzed_moves=2,
        book_moves=0,
        brilliant_moves=0,
        best_moves=2,
        good_moves=0,
        inaccuracies=0,
        mistakes=0,
        misses=0,
        blunders=0,
        average_cpl=10.0,
        median_cpl=10.0,
        min_cpl=10.0,
        max_cpl=10.0,
        accuracy=90.0,
        estimated_elo=1800,
        best_move_percentage=100.0,
        top3_move_percentage=100.0,
        blunder_rate=0.0,
    )


class TestSummaryLongestThinkLink(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._app = QApplication.instance() or QApplication([])
        cls._config = ConfigLoader().load()

    def test_longest_think_row_links_the_move(self) -> None:
        clock = build_game_summary_clock(_PGN)
        self.assertIsNotNone(clock)
        assert clock is not None
        view = DetailSummaryView(self._config)
        widget = view._create_player_stats_widget(
            "Ada",
            _stats(),
            QColor(220, 220, 220),
            QFont(),
            QFont(),
            QColor(40, 40, 45),
            QColor(70, 70, 75),
            is_white=True,
            clock_side=clock.white,
        )
        links = widget.findChildren(ClickableMoveLabel)
        self.assertEqual(len(links), 1)
        self.assertEqual(links[0].text(), "2. Nf3")
        self.assertEqual(links[0].move_number, 2)
        self.assertTrue(links[0].is_white)
        self.assertIsNotNone(links[0]._link_tip)
        view.close()
