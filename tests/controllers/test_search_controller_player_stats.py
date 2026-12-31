"""SearchController builds Player Stats search-result models from config limits."""

from __future__ import annotations

import os
import unittest
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtWidgets import QApplication

from app.controllers.search_controller import SearchController
from app.models.database_model import GameData


def _pgn(white: str, black: str) -> str:
    return (
        f'[Event "Test"]\n[White "{white}"]\n[Black "{black}"]\n[Result "1-0"]\n\n'
        "1. e4 e5 1-0\n"
    )


def _game(white: str, black: str) -> GameData:
    return GameData(
        game_number=1,
        white=white,
        black=black,
        result="1-0",
        pgn=_pgn(white, black),
    )


class _Stats:
    def __init__(self) -> None:
        self.best = [(_game("BestWhite", "BestBlack"), "db")]
        self.worst = [(_game("WorstWhite", "WorstBlack"), "db")]
        self.brilliant = [(_game("BrilliantWhite", "BrilliantBlack"), "db", 12)]
        self.asked_best = None
        self.asked_worst = None
        self.asked_brilliant = None

    def get_top_best_games_with_sources(self, max_best: int):
        self.asked_best = max_best
        return self.best

    def get_top_worst_games_with_sources(self, max_worst: int, max_best: int):
        self.asked_worst = (max_worst, max_best)
        return self.worst

    def get_top_brilliant_moves_with_sources_and_ply(self, max_moves: int):
        self.asked_brilliant = max_moves
        return self.brilliant

    def get_pattern_games_with_sources(self, pattern):
        return [(_game("PatternWhite", "PatternBlack"), "db", 8)]

    def get_activity_heatmap_day_games_with_sources(self, day_ordinal: int):
        return [(_game("DayWhite", "DayBlack"), "db")]


class TestSearchControllerPlayerStats(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._app = QApplication.instance() or QApplication([])

    def _controller(self) -> SearchController:
        config = {
            "ui": {
                "panels": {
                    "detail": {
                        "player_stats": {
                            "top_games": {"max_best": 2, "max_worst": 4},
                            "significant_moves": {
                                "brilliant_moves": {"max_moves": 7},
                                "pressure_blunders": {"max_moves": 5},
                            },
                        }
                    }
                }
            }
        }
        return SearchController(config, database_controller=None)

    def test_empty_items_return_no_model(self) -> None:
        controller = self._controller()
        self.assertIsNone(controller.results_model_for_items([]))
        self.assertIsNone(controller.player_stats_results_model(_Stats(), "items", items=[]))

    def test_best_games_use_configured_limit(self) -> None:
        controller = self._controller()
        stats = _Stats()
        model = controller.player_stats_results_model(stats, "best")
        self.assertEqual(stats.asked_best, 2)
        self.assertIsNotNone(model)
        self.assertEqual(model.rowCount(), 1)
        self.assertEqual(model.get_game(0).white, "BestWhite")
        self.assertEqual(model.get_game(0).source_database, "db")

    def test_worst_games_use_configured_limits(self) -> None:
        controller = self._controller()
        stats = _Stats()
        model = controller.player_stats_results_model(stats, "worst")
        self.assertEqual(stats.asked_worst, (4, 2))
        self.assertEqual(model.get_game(0).white, "WorstWhite")

    def test_pattern_without_related_games_returns_none(self) -> None:
        controller = self._controller()
        self.assertIsNone(
            controller.player_stats_results_model(
                _Stats(),
                "pattern",
                pattern=SimpleNamespace(related_games=[]),
            )
        )

    def test_brilliant_moves_use_configured_limit_and_keep_ref_ply(self) -> None:
        controller = self._controller()
        stats = _Stats()
        model = controller.player_stats_results_model(
            stats, "significant_moves", move_type="brilliant"
        )
        self.assertEqual(stats.asked_brilliant, 7)
        self.assertEqual(model.get_game(0).ref_ply, 12)
