"""Evaluation-graph hover popup with move and clock details."""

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
from app.views.detail_summary_view import DetailSummaryView
from app.views.widgets.evaluation_graph_widget import EvaluationGraphWidget


_PGN = """[TimeControl "300"]

1. e4 {[%clk 0:04:50][%emt 0:00:10]} e5 {[%clk 0:04:40][%emt 0:00:20]}
2. Nf3 {[%clk 0:00:25][%emt 0:04:25]} *
"""


class TestEvaluationGraphHover(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._app = QApplication.instance() or QApplication([])
        cls._config = ConfigLoader().load()

    def test_hover_reports_the_nearest_move_ply(self) -> None:
        graph = EvaluationGraphWidget(self._config)
        graph.resize(420, 220)
        graph.set_evaluation_data([(0, 0.0), (1, 20.0), (2, 15.0), (3, -40.0)])
        seen: list[int | None] = []
        graph.set_hover_callback(lambda ply, _rect: seen.append(ply))
        graph.show()
        QTest.qWaitForWindowExposed(graph)

        left = graph.padding[0]
        right = graph.width() - graph.padding[2]
        top = graph.padding[1]
        bottom = graph.height() - graph.padding[3]
        x = int(left + (right - left) * (3 / graph.max_ply))
        y = int((top + bottom) / 2)
        QTest.mouseMove(graph, QPoint(x, y))
        self.assertTrue(seen)
        self.assertEqual(seen[-1], 3)
        self.assertEqual(graph._hover_ply, 3)
        graph.close()

    def test_popup_includes_move_details_and_clock_rows(self) -> None:
        view = DetailSummaryView(self._config)
        view._latest_moves = [
            MoveData(
                move_number=1,
                white_move="e4",
                black_move="e5",
                assess_white="Best Move",
                cpl_white="12",
                best_white="e4",
                assess_black="Mistake",
                cpl_black="80",
                best_black="c5",
            ),
            MoveData(
                move_number=2,
                white_move="Nf3",
                assess_white="Blunder",
                cpl_white="220",
                best_white="d4",
            ),
        ]
        view._game_model = SimpleNamespace(active_game=SimpleNamespace(pgn=_PGN))

        first = view._evaluation_graph_tip(1)
        self.assertIsNotNone(first)
        assert first is not None
        self.assertEqual(first.title, "1. e4")
        self.assertEqual(first.subtitle, "Best Move")
        self.assertIn(("CPL", "12"), first.details)
        self.assertIn(("Best", "e4"), first.details)
        self.assertIn(("Think time", "0:10.0"), first.details)
        self.assertIn(("Clock before move", "5:00.0"), first.details)

        last = view._evaluation_graph_tip(3)
        self.assertIsNotNone(last)
        assert last is not None
        self.assertEqual(last.title, "2. Nf3")
        self.assertIn(("Think time", "4:25.0"), last.details)
        self.assertIn(("Clock before move", "4:50.0"), last.details)
        self.assertIsNone(view._evaluation_graph_tip(0))
        view.close()

    def test_popup_omits_clock_rows_without_clock_times(self) -> None:
        view = DetailSummaryView(self._config)
        view._latest_moves = [
            MoveData(move_number=1, white_move="e4", assess_white="Good Move", cpl_white="18", best_white="d4")
        ]
        view._game_model = SimpleNamespace(active_game=SimpleNamespace(pgn="1. e4 *"))
        tip = view._evaluation_graph_tip(1)
        self.assertIsNotNone(tip)
        assert tip is not None
        self.assertEqual(tip.title, "1. e4")
        self.assertIn(("CPL", "18"), tip.details)
        self.assertFalse(any(label in ("Think time", "Clock before move") for label, _value in tip.details))
        view.close()
