"""Openings summary links in Player Stats."""

from __future__ import annotations

import os
import unittest
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtGui import QColor, QFont
from PyQt6.QtWidgets import QApplication

from app.config.config_loader import ConfigLoader
from app.controllers.player_stats_controller import PlayerStatsController
from app.views.detail_player_stats_view import DetailPlayerStatsView
from app.views.widgets.player_stats_openings_link import _OpeningGamesLink


class _Game:
    def __init__(self, name: str) -> None:
        self.name = name


class TestOpeningSummaryGames(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._config = ConfigLoader().load()

    def test_controller_returns_games_for_the_opening_row(self) -> None:
        controller = PlayerStatsController.__new__(PlayerStatsController)
        first = _Game("first")
        second = _Game("second")
        controller.current_stats = SimpleNamespace(
            opening_games={("B40", "Sicilian Defense: French Variation"): [1, 0]}
        )
        controller._current_analyzed_games = [first, second]
        controller._map_games_to_sources = lambda games: [(game, "db") for game in games]
        games = controller.get_opening_summary_games_with_sources(
            "B40", "Sicilian Defense: French Variation"
        )
        self.assertEqual([game.name for game, _source in games], ["second", "first"])


class TestOpeningsWidgetLinks(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._app = QApplication.instance() or QApplication([])
        cls._config = ConfigLoader().load()

    def test_game_count_is_a_clickable_link(self) -> None:
        view = DetailPlayerStatsView(self._config)
        stats = SimpleNamespace(
            top_openings=[("B40", "Sicilian Defense: French Variation", 11)],
            worst_accuracy_openings=[],
            best_accuracy_openings=[],
        )
        widget = view._create_openings_widget(
            stats,
            QColor(220, 220, 220),
            QFont(),
            QFont(),
            QColor(40, 40, 40),
            QColor(80, 80, 80),
            {},
        )
        links = widget.findChildren(_OpeningGamesLink)
        self.assertEqual(len(links), 1)
        self.assertEqual(links[0].text(), "11 games")
        clicked = []
        links[0].clicked.connect(lambda: clicked.append(True))
        links[0].clicked.emit()
        self.assertEqual(clicked, [True])
        view.close()
