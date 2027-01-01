"""Phase-analysis accuracy graph hover popup."""

from __future__ import annotations

import os
import unittest
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import QPoint
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication

from app.config.config_loader import ConfigLoader
from app.models.moveslist_model import MoveData
from app.services.game_summary_service import GameSummary, PhaseStatistics, PlayerStatistics
from app.views.detail_summary_view import DetailSummaryView
from app.views.widgets.accuracy_curve_widget import AccuracyCurveWidget


def _stats() -> PlayerStatistics:
    return PlayerStatistics(
        total_moves=1,
        analyzed_moves=1,
        book_moves=0,
        brilliant_moves=0,
        best_moves=1,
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
        estimated_elo=1500,
        best_move_percentage=100.0,
        top3_move_percentage=100.0,
        blunder_rate=0.0,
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


def _summary() -> GameSummary:
    stats = _stats()
    phase = _phase()
    return GameSummary(
        white_stats=stats,
        black_stats=stats,
        white_opening=phase,
        white_middlegame=phase,
        white_endgame=phase,
        black_opening=phase,
        black_middlegame=phase,
        black_endgame=phase,
        white_top_worst=[],
        white_top_best=[],
        black_top_worst=[],
        black_top_best=[],
        white_missed_tactics=[],
        black_missed_tactics=[],
        evaluation_data=[(0, 20.0), (1, 30.0), (2, 25.0)],
        opening_end=15,
        middlegame_end=40,
        endgame_type=None,
        endgame_type_group=None,
        highlights=[],
        white_accuracy_curve=[(1, 91.5)],
        black_accuracy_curve=[(2, 84.0)],
    )


class TestSummaryAccuracyCurveHover(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._app = QApplication.instance() or QApplication([])
        cls._config = ConfigLoader().load()

    def _series_hover_point(self, chart: AccuracyCurveWidget, ply: int, acc: float) -> QPoint:
        left, top, _right, bottom, graph_width, graph_height = chart._plot_rect()
        min_acc, max_acc = chart._accuracy_range()
        acc_range = max(max_acc - min_acc, 1.0)
        x = int(chart._x_to_pixel(chart._x_scale.plot_x_for_ply(ply), left, graph_width))
        y = int(chart._y_for_accuracy(acc, top, bottom, graph_height, min_acc, acc_range))
        return QPoint(x, y)

    def test_hover_reports_the_nearest_move_ply(self) -> None:
        chart = AccuracyCurveWidget(self._config)
        chart.resize(420, 160)
        chart.set_data([(1, 91.5)], [(2, 84.0)])
        seen: list[int | None] = []
        chart.set_hover_callback(lambda ply, _rect: seen.append(ply))
        chart.show()
        QTest.qWaitForWindowExposed(chart)

        QTest.mouseMove(chart, self._series_hover_point(chart, 1, 91.5))
        self.assertTrue(seen)
        self.assertEqual(seen[-1], 1)

        QTest.mouseMove(chart, self._series_hover_point(chart, 2, 84.0))
        self.assertEqual(seen[-1], 2)
        chart.close()

    def test_hover_tip_includes_move_details_and_running_accuracy(self) -> None:
        view = DetailSummaryView(self._config)
        view.current_summary = _summary()
        view._latest_moves = [
            MoveData(
                move_number=1,
                white_move="e4",
                black_move="e5",
                assess_white="Best Move",
                cpl_white="12",
                best_white="e4",
                assess_black="Good Move",
                cpl_black="18",
                best_black="c5",
            )
        ]
        view._game_model = SimpleNamespace(active_game=SimpleNamespace(pgn="1. e4 e5 *"))

        evaluation_tip = view._evaluation_graph_tip(2)
        self.assertIsNotNone(evaluation_tip)
        assert evaluation_tip is not None
        self.assertFalse(
            any(label in ("White accuracy", "Black accuracy") for label, _value in evaluation_tip.details)
        )

        white_tip = view._accuracy_curve_tip(1)
        self.assertIsNotNone(white_tip)
        assert white_tip is not None
        self.assertEqual(white_tip.title, "1. e4")
        self.assertEqual(white_tip.subtitle, "Best Move")
        self.assertIn(("CPL", "12"), white_tip.details)
        self.assertIn(("White accuracy", "91.5%"), white_tip.details)
        self.assertIn(("Black accuracy", "84.0%"), white_tip.details)

        tip = view._accuracy_curve_tip(2)
        self.assertIsNotNone(tip)
        assert tip is not None
        self.assertEqual(tip.title, "1. ...e5")
        self.assertEqual(tip.subtitle, "Good Move")
        self.assertIn(("CPL", "18"), tip.details)
        self.assertIn(("White accuracy", "91.5%"), tip.details)
        self.assertIn(("Black accuracy", "84.0%"), tip.details)
        view.close()
