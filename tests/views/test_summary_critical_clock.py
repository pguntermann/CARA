"""Critical-moment clock popup rows and low-time marks."""

from __future__ import annotations

import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtGui import QColor, QFont
from PyQt6.QtWidgets import QApplication, QLabel

from app.config.config_loader import ConfigLoader
from app.services.game_summary_clock_service import annotate_summary_clock
from app.services.game_summary_service import CriticalMove, GameSummary, PhaseStatistics, PlayerStatistics
from app.views.detail_summary_view import DetailSummaryView
from app.views.widgets.clickable_move_label import ClickableMoveLabel


_PGN = """[TimeControl "300"]

1. e4 {[%clk 0:00:25][%emt 0:04:35]} e5 {[%clk 0:04:50][%emt 0:00:10]}
2. Nf3 {[%clk 0:00:10][%emt 0:00:15]} *
"""


def _stats() -> PlayerStatistics:
    return PlayerStatistics(
        total_moves=2,
        analyzed_moves=2,
        book_moves=0,
        brilliant_moves=0,
        best_moves=1,
        good_moves=0,
        inaccuracies=0,
        mistakes=0,
        misses=0,
        blunders=1,
        average_cpl=100.0,
        median_cpl=100.0,
        min_cpl=0.0,
        max_cpl=200.0,
        accuracy=50.0,
        estimated_elo=1200,
        best_move_percentage=50.0,
        top3_move_percentage=50.0,
        blunder_rate=50.0,
    )


def _phase() -> PhaseStatistics:
    return PhaseStatistics(
        moves=1,
        average_cpl=10.0,
        accuracy=90.0,
        book_moves=0,
        brilliant_moves=0,
        best_moves=1,
        good_moves=0,
        inaccuracies=0,
        mistakes=0,
        misses=0,
        blunders=0,
    )


class TestSummaryCriticalClock(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._app = QApplication.instance() or QApplication([])
        cls._config = ConfigLoader().load()

    def test_worst_move_row_marks_low_time_and_popup_shows_clock(self) -> None:
        stats = _stats()
        phase = _phase()
        worst = CriticalMove(
            2, "2. Nf3", 200.0, "Blunder", "-2.00", best_move="d4", tip_details=(("CPL", "200"),)
        )
        best = CriticalMove(1, "1. e4", 0.0, "Best Move", "+0.30")
        summary = GameSummary(
            white_stats=stats,
            black_stats=stats,
            white_opening=phase,
            white_middlegame=phase,
            white_endgame=phase,
            black_opening=phase,
            black_middlegame=phase,
            black_endgame=phase,
            white_top_worst=[worst],
            white_top_best=[best],
            black_top_worst=[],
            black_top_best=[],
            white_missed_tactics=[],
            black_missed_tactics=[],
            evaluation_data=[],
            opening_end=15,
            middlegame_end=40,
            endgame_type=None,
            endgame_type_group=None,
            highlights=[],
            white_accuracy_curve=[],
            black_accuracy_curve=[],
        )
        annotated = annotate_summary_clock(summary, _PGN, self._config)
        view = DetailSummaryView(self._config)
        widget = view._create_critical_moments_widget(
            "Ada",
            annotated.white_top_worst,
            annotated.white_top_best,
            QColor(220, 220, 220),
            QFont(),
            QFont(),
            QColor(40, 40, 45),
            QColor(70, 70, 75),
            is_white=True,
        )
        labels = [label.text() for label in widget.findChildren(QLabel)]
        self.assertTrue(any("low time" in text for text in labels))
        self.assertFalse(
            any("Best Move" in text and "low time" in text for text in labels)
        )
        links = widget.findChildren(ClickableMoveLabel)
        worst_link = next(link for link in links if link.text() == "2. Nf3")
        self.assertIn(("Think time", "0:15.0"), worst_link._link_tip.details)
        self.assertIn(("Clock before move", "0:25.0"), worst_link._link_tip.details)
        best_link = next(link for link in links if link.text() == "1. e4")
        self.assertIn(("Think time", "4:35.0"), best_link._link_tip.details)
        view.close()
