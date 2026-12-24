"""Clock rows and low-time marks on Game Summary critical moves."""

from __future__ import annotations

import unittest

from app.config.config_loader import ConfigLoader
from app.services.game_summary_clock_service import (
    annotate_summary_clock,
    move_clock_contexts,
)
from app.services.game_summary_service import CriticalMove, GameSummary, PhaseStatistics, PlayerStatistics
from app.utils.summary_text_formatter import SummaryTextFormatter


_PRESSURE_PGN = """[TimeControl "300"]

1. e4 {[%clk 0:00:25][%emt 0:04:35]} e5 {[%clk 0:04:50][%emt 0:00:10]}
2. Nf3 {[%clk 0:00:10][%emt 0:00:15]} *
"""

_CLASSICAL_PGN = """[TimeControl "40/7200"]

1. e4 {[%emt 0:00:04]} e5 {[%emt 0:00:06]} *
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


def _summary(worst: CriticalMove, best: CriticalMove) -> GameSummary:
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


class TestGameSummaryCriticalClock(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._config = ConfigLoader().load()

    def test_remaining_before_uses_the_clock_at_the_start_of_the_move(self) -> None:
        contexts = move_clock_contexts(_PRESSURE_PGN)
        self.assertEqual(contexts[1].remaining_before, 300.0)
        self.assertEqual(contexts[1].think_seconds, 275.0)
        self.assertEqual(contexts[3].remaining_before, 25.0)
        self.assertEqual(contexts[3].think_seconds, 15.0)
        self.assertLess(contexts[3].remaining_fraction, 0.10)

    def test_popup_rows_and_low_time_mark(self) -> None:
        worst = CriticalMove(
            2, "2. Nf3", 200.0, "Blunder", "-2.00", best_move="d4", tip_details=(("CPL", "200"),)
        )
        best = CriticalMove(
            1, "1. e4", 0.0, "Best Move", "+0.30", tip_details=(("CP gain", "+30"),)
        )
        annotated = annotate_summary_clock(_summary(worst, best), _PRESSURE_PGN, self._config)
        marked = annotated.white_top_worst[0]
        unmarked_best = annotated.white_top_best[0]
        self.assertTrue(marked.under_time_pressure)
        self.assertFalse(unmarked_best.under_time_pressure)
        self.assertIn(("Think time", "0:15.0"), marked.tip_details)
        self.assertIn(("Clock before move", "0:25.0"), marked.tip_details)
        self.assertEqual(marked.tip_details[0], ("CPL", "200"))
        self.assertIn(("Think time", "4:35.0"), unmarked_best.tip_details)
        self.assertIn(("Clock before move", "5:00.0"), unmarked_best.tip_details)

        text = "\n".join(
            SummaryTextFormatter.format_critical_moments(
                annotated, "Ada", "Ben", self._config
            )
        )
        self.assertIn("2. Nf3 (Blunder, CPL: 200, low time)", text)
        self.assertNotIn("1. e4 (Best Move, CP gain: +30, low time)", text)

    def test_elapsed_only_classical_game_shows_think_time_without_remaining(self) -> None:
        worst = CriticalMove(1, "1. e4", 40.0, "Mistake", "0.00", tip_details=(("CPL", "40"),))
        best = CriticalMove(1, "1. e4", 0.0, "Best Move", "+0.20")
        annotated = annotate_summary_clock(_summary(worst, best), _CLASSICAL_PGN, self._config)
        marked = annotated.white_top_worst[0]
        self.assertFalse(marked.under_time_pressure)
        self.assertIn(("Think time", "0:04.0"), marked.tip_details)
        self.assertFalse(any(label == "Clock before move" for label, _value in marked.tip_details))

    def test_games_without_clock_times_stay_unchanged(self) -> None:
        worst = CriticalMove(1, "1. e4", 40.0, "Mistake", "0.00", tip_details=(("CPL", "40"),))
        best = CriticalMove(1, "1. e4", 0.0, "Best Move", "+0.20")
        summary = _summary(worst, best)
        annotated = annotate_summary_clock(summary, "1. e4 e5 *", self._config)
        self.assertIs(annotated, summary)
        self.assertEqual(annotated.white_top_worst[0].tip_details, (("CPL", "40"),))
        self.assertFalse(annotated.white_top_worst[0].under_time_pressure)
