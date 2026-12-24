"""Clock habits phase times use a player/opponent table."""

from __future__ import annotations

import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtGui import QColor, QFont
from PyQt6.QtWidgets import QApplication, QLabel

from app.config.config_loader import ConfigLoader
from app.services.player_stats_clock_service import AggregatedClockStats
from app.views.detail_player_stats_view import DetailPlayerStatsView


def _clock_stats() -> AggregatedClockStats:
    return AggregatedClockStats(
        games_with_clock=27,
        games_with_remaining=27,
        median_move_seconds=5.9,
        fast_move_share=42.0,
        long_think_share=0.5,
        phase_move_seconds={"opening": 5.0, "middlegame": 10.7, "endgame": 7.3},
        opponent_phase_move_seconds={"opening": 5.0, "middlegame": 11.6, "endgame": 7.4},
        pressure_bands=[],
        accuracy_by_remaining=[],
        opponent_accuracy_by_remaining=[],
        accuracy_by_time_control=[("Blitz", 87.2, 27)],
        critical_accuracy=None,
        pressure_blunders=0,
        pressure_blunder_refs=[],
    )


class TestClockHabitsPhaseTable(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._app = QApplication.instance() or QApplication([])
        cls._config = ConfigLoader().load()

    def test_phase_times_are_shown_once_under_column_headers(self) -> None:
        view = DetailPlayerStatsView(self._config)
        widgets = self._config["ui"]["panels"]["detail"]["player_stats"]["widgets"]
        widget = view._create_clock_habits_widget(
            _clock_stats(),
            QColor(220, 220, 220),
            QColor(240, 240, 240),
            QFont(),
            QFont(),
            QColor(40, 40, 45),
            QColor(70, 70, 75),
            widgets,
        )
        labels = [label.text() for label in widget.findChildren(QLabel)]
        self.assertEqual(labels.count("Player"), 1)
        self.assertEqual(labels.count("Opponents"), 1)
        self.assertIn("Opening", labels)
        self.assertIn("Middlegame", labels)
        self.assertIn("Endgame", labels)
        self.assertIn("0:10.7", labels)
        self.assertIn("0:11.6", labels)
        self.assertFalse(any("Player " in text and "Opponents" in text for text in labels))
        view.close()
