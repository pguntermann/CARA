"""Game Summary clock figures in clipboard text and the PDF report."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtWidgets import QApplication

from app.config.config_loader import ConfigLoader
from app.models.database_model import GameData
from app.services.game_report_pdf_service import GameReportPDFService
from app.services.game_summary_clock_service import (
    build_game_summary_clock,
    build_remaining_time_series,
)
from app.services.game_summary_service import GameSummary, PhaseStatistics, PlayerStatistics
from app.utils.summary_text_formatter import SummaryTextFormatter


_PGN = """[Event "Clock summary"]
[White "Ada"]
[Black "Ben"]
[TimeControl "300+0"]
[Result "*"]

1. e4 { [%clk 0:04:50][%emt 0:00:10] } e5 { [%clk 0:04:40][%emt 0:00:20] } *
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
        estimated_elo=1800,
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
        white_accuracy_curve=[(1, 90.0)],
        black_accuracy_curve=[(1, 90.0)],
    )


class TestGameSummaryClockExport(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._app = QApplication.instance() or QApplication([])
        cls._config = ConfigLoader().load()

    def test_clipboard_text_includes_clock_figures(self) -> None:
        clock = build_game_summary_clock(_PGN)
        text = SummaryTextFormatter.format_full_summary(
            _summary(),
            "Ada",
            "Ben",
            self._config,
            clock,
            build_remaining_time_series(_PGN),
        )
        self.assertIn("Median move time:", text)
        self.assertIn("Longest think:", text)
        self.assertIn("1. e4", text)
        self.assertIn("1. ...e5", text)
        self.assertIn("Clock at end:", text)
        self.assertIn("Time economy", text)
        self.assertIn("4:50.0", text)
        self.assertIn("4:40.0", text)

    def test_clipboard_text_omits_time_economy_without_remaining_clock(self) -> None:
        pgn = """[TimeControl "40/7200"]

1. e4 {[%emt 0:00:04]} e5 {[%emt 0:00:06]} *
"""
        text = SummaryTextFormatter.format_full_summary(
            _summary(),
            "Ada",
            "Ben",
            self._config,
            build_game_summary_clock(pgn),
            build_remaining_time_series(pgn),
        )
        self.assertNotIn("Time economy", text)

    def test_pdf_report_writes_when_clock_data_is_present(self) -> None:
        game = GameData(1, white="Ada", black="Ben", result="*", pgn=_PGN)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "clock-summary.pdf"
            GameReportPDFService(self._config).export(
                path,
                summary=_summary(),
                moves=[],
                game=game,
            )
            self.assertTrue(path.exists())
            self.assertGreater(path.stat().st_size, 0)
