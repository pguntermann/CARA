"""Clipboard text for Player Stats clock habits."""

from __future__ import annotations

import unittest

from app.config.config_loader import ConfigLoader
from app.services.player_stats_clock_service import AggregatedClockStats
from app.utils.player_stats_text_formatter import PlayerStatsTextFormatter


class TestPlayerStatsClockHabitsText(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._config = ConfigLoader().load()

    def test_phase_times_are_a_player_opponent_table(self) -> None:
        clock_stats = AggregatedClockStats(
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
        text = "\n".join(
            PlayerStatsTextFormatter._format_clock_habits(
                clock_stats, self._config["clock_time"]
            )
        )
        self.assertIn("Time use by phase", text)
        self.assertIn("\tPlayer\tOpponents", text)
        self.assertIn("Middlegame\t0:10.7\t0:11.6", text)
        self.assertNotIn("Player 0:10.7 · Opponents 0:11.6", text)
