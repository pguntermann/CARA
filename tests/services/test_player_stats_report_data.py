"""Shared Player Stats report data for view, PDF, and text export."""

from __future__ import annotations

import unittest
from types import SimpleNamespace

from app.services.player_stats_report_data import (
    build_player_stats_report_data,
    opening_node_label,
    opening_tree_summary_lines,
    opening_tree_table_rows,
)
from app.utils.player_stats_text_formatter import PlayerStatsTextFormatter


def _tree() -> dict:
    return {
        "children": {
            "e4": {
                "games": 10,
                "white_games": 6,
                "black_games": 4,
                "game_accuracy_sum": 800.0,
                "game_accuracy_count": 10,
                "opening_accuracy_sum": 700.0,
                "opening_accuracy_count": 10,
                "eco": "C20",
                "opening_name": "King's Pawn",
                "children": {
                    "e5": {
                        "games": 7,
                        "white_games": 4,
                        "black_games": 3,
                        "game_accuracy_sum": 560.0,
                        "game_accuracy_count": 7,
                        "opening_accuracy_sum": 490.0,
                        "opening_accuracy_count": 7,
                        "eco": "C40",
                        "opening_name": "Open Game",
                    }
                },
            }
        }
    }


class _FakeController:
    def get_current_player(self) -> str:
        return "Ada"

    def get_opening_tree(self, max_depth: int, min_games: int) -> dict:
        return _tree()

    def get_top_best_games_summary(self, max_best: int):
        return (2, 91.0, 95.0)

    def get_top_worst_games_summary(self, max_worst: int, max_best: int):
        return (2, 40.0, 55.0)

    def get_games_by_performance_for_report(self, max_best: int, max_worst: int):
        return {"best": [{"n": 1}], "worst": [{"n": 2}]}

    def get_significant_moves_for_report(self, **kwargs):
        return {"brilliant": [], "misses": [], "blunders": [], "pressure_blunders": []}

    def get_player_stats_active_profile(self) -> str:
        return "Default"


class TestPlayerStatsReportData(unittest.TestCase):
    def test_opening_tree_summary_and_table_rows(self) -> None:
        tree = _tree()
        lines = opening_tree_summary_lines(tree)
        self.assertTrue(lines[0].startswith("1. e4 — 10 games"))
        self.assertIn("King's Pawn (C20)", lines[0])
        self.assertTrue(any(line.startswith("  ... e5") for line in lines))

        rows = opening_tree_table_rows(tree, max_tree_rows=80)
        self.assertEqual(rows[0][0], 0)
        self.assertTrue(rows[0][1])
        self.assertEqual(
            rows[0][2],
            (
                opening_node_label("e4", tree["children"]["e4"]),
                "10",
                "6",
                "4",
                "80.0%",
                "70.0%",
            ),
        )
        self.assertEqual(rows[1][0], 1)
        self.assertFalse(rows[1][1])
        self.assertEqual(rows[1][2][0], opening_node_label("e5", tree["children"]["e4"]["children"]["e5"]))

    def test_builder_collects_controller_sections(self) -> None:
        stats = SimpleNamespace(name="stats")
        report = build_player_stats_report_data(
            config={"ui": {"panels": {"detail": {"player_stats": {}}}}},
            stats=stats,
            patterns=["p"],
            repeated_position_patterns=["r"],
            stats_controller=_FakeController(),
            section_visibility={"overview": True},
        )
        self.assertEqual(report.player_name, "Ada")
        self.assertEqual(report.patterns, ["p"])
        self.assertEqual(report.repeated_position_patterns, ["r"])
        self.assertEqual(report.profile_name, "Default")
        self.assertEqual(report.top_games_summary, (2, 91.0, 95.0, 2, 40.0, 55.0))
        self.assertEqual(report.games_by_performance, {"best": [{"n": 1}], "worst": [{"n": 2}]})
        self.assertTrue(report.opening_tree_summary_lines)
        self.assertIs(report.stats, stats)

    def test_text_formatter_uses_public_export_helpers(self) -> None:
        self.assertTrue(
            PlayerStatsTextFormatter.is_section_visible_for_export("overview", None)
        )
        self.assertTrue(PlayerStatsTextFormatter.format_top_games(1, 90.0, 91.0, 1, 40.0, 41.0))
