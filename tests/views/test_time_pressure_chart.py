"""Hover popup behavior for the Player Stats time-pressure chart."""

from __future__ import annotations

import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import QEvent, QPoint
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication

from app.config.config_loader import ConfigLoader
from app.services.player_stats_clock_service import ClockBandStats
from app.views.widgets.player_stats_time_pressure_chart_widget import TimePressureChartWidget


class TestTimePressureChartHover(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._app = QApplication.instance() or QApplication([])
        cls._config = ConfigLoader().load()

    def setUp(self) -> None:
        self.chart = TimePressureChartWidget(self._config)
        self.chart.resize(900, self.chart.height())
        self.chart.set_bands(
            [
                ClockBandStats("comfortable", "Comfortable", 10, 92.0, 12.0, 2.0, 88.0),
                ClockBandStats("low", "Low time", 8, 90.0, 20.0, 5.0, 86.0),
                ClockBandStats("critical", "Critical", 4, 88.0, 40.0, 12.0, 84.0),
            ]
        )
        self.chart.show()
        QTest.qWaitForWindowExposed(self.chart)

    def tearDown(self) -> None:
        self.chart.hide_hover_popup()
        self.chart.close()

    def _group_center(self, index: int) -> QPoint:
        layout = self.chart._bar_layout()
        self.assertIsNotNone(layout)
        left, top, _right, bottom, _plot_width, _plot_height, group_width, *_rest = layout
        x = int(left + (index + 0.5) * group_width)
        y = int((top + bottom) / 2.0)
        return QPoint(x, y)

    def test_hover_anchors_themed_popup_to_the_band(self) -> None:
        center = self._group_center(1)
        QTest.mouseMove(self.chart, center)
        delay = self.chart._ensure_hover_popup().hover_delay_ms
        QTest.qWait(delay + 50)
        popup = self.chart._hover_popup
        self.assertIsNotNone(popup)
        self.assertTrue(popup.isVisible())
        self.assertEqual(popup._title.text(), "Low time")
        anchor = self.chart._band_anchor_rect(1)
        anchor_global = self.chart.mapToGlobal(anchor.center())
        self.assertLess(abs(popup.geometry().center().x() - anchor_global.x()), popup.width())

    def test_axis_starts_below_the_worst_visible_accuracy(self) -> None:
        y_min, y_max, ticks = self.chart._y_axis()
        worst = min(
            value
            for band in self.chart._bands
            for value in (band.accuracy, band.opponent_accuracy)
            if value is not None
        )
        buffer = float(self._config["ui"]["panels"]["detail"]["player_stats"]["time_pressure_chart"]["y_axis_buffer"])
        self.assertLessEqual(y_min, worst - buffer)
        self.assertEqual(y_max, 100.0)
        self.assertEqual(ticks[-1], 100.0)
        self.assertGreater(y_min, 0.0)

    def test_leaving_the_chart_hides_the_popup(self) -> None:
        QTest.mouseMove(self.chart, self._group_center(0))
        QTest.qWait(self.chart._ensure_hover_popup().hover_delay_ms + 50)
        self.assertTrue(self.chart._hover_popup.isVisible())
        self.chart.leaveEvent(QEvent(QEvent.Type.Leave))
        self.assertFalse(self.chart._hover_popup.isVisible())
        self.assertIsNone(self.chart._hover_index)
