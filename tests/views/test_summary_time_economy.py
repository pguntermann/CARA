"""Game Summary Time economy section visibility and remaining-clock chart."""

from __future__ import annotations

import os
import unittest
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import QEvent, QPoint, QPointF, Qt
from PyQt6.QtGui import QMouseEvent
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QLabel

from app.config.config_loader import ConfigLoader
from app.services.game_summary_clock_service import build_remaining_time_series
from app.models.moveslist_model import MoveData
from app.services.game_summary_service import GameSummary, PhaseStatistics, PlayerStatistics
from app.views.detail_summary_view import DetailSummaryView
from app.views.widgets.time_economy_chart_widget import TimeEconomyChartWidget


_CLOCK_PGN = """[TimeControl "300+0"]

1. e4 { [%clk 0:04:50] } e5 { [%clk 0:04:40] } *
"""

_ELAPSED_PGN = """[TimeControl "40/7200"]

1. e4 {[%emt 0:00:04]} e5 {[%emt 0:00:06]} *
"""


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
        white_accuracy_curve=[],
        black_accuracy_curve=[],
    )


class TestSummaryTimeEconomy(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._app = QApplication.instance() or QApplication([])
        cls._config = ConfigLoader().load()

    def _view_for(self, pgn: str) -> DetailSummaryView:
        view = DetailSummaryView(self._config)
        view._game_model = SimpleNamespace(
            active_game=SimpleNamespace(pgn=pgn, white="Ada", black="Ben"),
            get_active_move_ply=lambda: 0,
        )
        view._handle_summary_updated(_summary(), [])
        return view

    def test_section_shows_when_remaining_time_is_available(self) -> None:
        view = self._view_for(_CLOCK_PGN)
        labels = [label.text() for label in view.findChildren(QLabel)]
        self.assertIn("Time economy", labels)
        self.assertIsNotNone(view.time_economy_chart)
        assert view.time_economy_chart is not None
        self.assertEqual(view.time_economy_chart.white_data[0], (0, 300.0))
        view.close()

    def test_section_is_omitted_without_remaining_time(self) -> None:
        view = self._view_for(_ELAPSED_PGN)
        labels = [label.text() for label in view.findChildren(QLabel)]
        self.assertNotIn("Time economy", labels)
        self.assertIsNone(view.time_economy_chart)
        view.close()

    def test_chart_accepts_a_remaining_time_series(self) -> None:
        series = build_remaining_time_series(_CLOCK_PGN)
        self.assertIsNotNone(series)
        assert series is not None
        chart = TimeEconomyChartWidget(self._config)
        chart.resize(420, 170)
        chart.set_series(series)
        chart.set_phase_boundaries(1, 2)
        chart.set_current_ply(1)
        chart.show()
        pixmap = chart.grab()
        self.assertFalse(pixmap.isNull())
        self.assertEqual(chart.max_ply, 2)
        y_min, y_max, ticks = chart._y_axis()
        self.assertEqual(y_max, 300.0)
        self.assertEqual(ticks[-1], 300.0)
        self.assertGreater(y_min, 0.0)
        self.assertEqual(chart.opening_end, 1)
        self.assertEqual(chart.middlegame_end, 2)
        chart.close()

    def test_hover_reports_the_nearest_move_ply(self) -> None:
        series = build_remaining_time_series(_CLOCK_PGN)
        self.assertIsNotNone(series)
        assert series is not None
        chart = TimeEconomyChartWidget(self._config)
        chart.resize(420, 170)
        chart.set_series(series)
        seen: list[int | None] = []
        chart.set_hover_callback(lambda ply, _rect: seen.append(ply))
        chart.show()
        QTest.qWaitForWindowExposed(chart)

        left, top, right, bottom, graph_width, _graph_height = chart._plot_rect()
        x = int(left + graph_width * (2 / chart.max_ply))
        y = int((top + bottom) / 2)
        QTest.mouseMove(chart, QPoint(x, y))
        self.assertTrue(seen)
        self.assertEqual(seen[-1], 2)
        chart.close()

    def test_hover_popup_uses_the_evaluation_graph_move_tip(self) -> None:
        view = self._view_for(_CLOCK_PGN)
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
        tip = view._evaluation_graph_tip(1)
        self.assertIsNotNone(tip)
        assert tip is not None
        self.assertEqual(tip.title, "1. e4")
        self.assertIn(("Think time", "0:10.0"), tip.details)
        self.assertIn(("Clock before move", "5:00.0"), tip.details)
        self.assertFalse(any(label in ("White remaining", "Black remaining") for label, _value in tip.details))

        economy_tip = view._time_economy_tip(1)
        self.assertIsNotNone(economy_tip)
        assert economy_tip is not None
        self.assertEqual(economy_tip.title, "1. e4")
        self.assertIn(("White remaining", "4:50.0"), economy_tip.details)
        self.assertIn(("Black remaining", "5:00.0"), economy_tip.details)

        black_tip = view._time_economy_tip(2)
        self.assertIsNotNone(black_tip)
        assert black_tip is not None
        self.assertEqual(black_tip.title, "1. ...e5")
        self.assertIn(("White remaining", "4:50.0"), black_tip.details)
        self.assertIn(("Black remaining", "4:40.0"), black_tip.details)

        chart = view.time_economy_chart
        self.assertIsNotNone(chart)
        assert chart is not None
        view.resize(700, 900)
        view.show()
        QTest.qWaitForWindowExposed(view)
        left, top, right, bottom, graph_width, _graph_height = chart._plot_rect()
        x = left + graph_width * (1 / chart.max_ply)
        y = (top + bottom) / 2
        local = QPointF(x, y)
        chart.mouseMoveEvent(
            QMouseEvent(
                QEvent.Type.MouseMove,
                local,
                QPointF(chart.mapToGlobal(QPoint(int(x), int(y)))),
                Qt.MouseButton.NoButton,
                Qt.MouseButton.NoButton,
                Qt.KeyboardModifier.NoModifier,
            )
        )
        delay = view._ensure_move_link_popup().hover_delay_ms
        QTest.qWait(delay + 50)
        popup = view._move_link_popup
        self.assertIsNotNone(popup)
        assert popup is not None
        self.assertTrue(popup.isVisible())
        self.assertEqual(popup._anchor, chart)
        view.close()
