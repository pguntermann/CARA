"""PDF layout for Player Stats clock-habit rows."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import QRectF
from PyQt6.QtGui import QFontMetrics, QImage, QPainter, QPdfWriter
from PyQt6.QtWidgets import QApplication

from app.config.config_loader import ConfigLoader
from app.services.player_stats_clock_service import AggregatedClockStats
from app.services.player_stats_pdf_service import PlayerStatsPDFService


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


class TestPlayerStatsPdfClockHabits(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._app = QApplication.instance() or QApplication([])
        cls._config = ConfigLoader().load()

    def test_clock_habit_rows_fit_a_single_pdf_column(self) -> None:
        service = PlayerStatsPDFService(self._config)
        rows = service._clock_habit_summary_rows(_clock_stats()) + service._clock_habit_time_control_rows(_clock_stats())
        with tempfile.TemporaryDirectory() as tmp:
            writer = QPdfWriter(str(Path(tmp) / "width.pdf"))
            content_width = float(service._content_rect(writer).width())
        label_w = content_width * 0.55
        value_w = content_width - label_w
        label_metrics = QFontMetrics(service._font_body)
        value_metrics = QFontMetrics(service._font_body_bold)
        for label, value in rows:
            self.assertLessEqual(label_metrics.horizontalAdvance(label), label_w)
            self.assertLessEqual(value_metrics.horizontalAdvance(value), value_w)

    def test_wrapped_kv_rows_advance_past_the_next_row(self) -> None:
        service = PlayerStatsPDFService(self._config)
        image = QImage(640, 480, QImage.Format.Format_ARGB32)
        image.fill(0xFFFFFFFF)
        painter = QPainter(image)
        with tempfile.TemporaryDirectory() as tmp:
            writer = QPdfWriter(str(Path(tmp) / "kv.pdf"))
            content = QRectF(20.0, 20.0, 280.0, 440.0)
            short_end = service._draw_kv_section(
                painter,
                writer,
                content,
                20.0,
                "Short",
                [("Median move time", "0:05.9"), ("Fast moves", "42.0%")],
            )
            long_end = service._draw_kv_section(
                painter,
                writer,
                content,
                20.0,
                "Long",
                [
                    (
                        "Time use by phase · Middlegame",
                        "Player 0:10.7 · Opponents 0:11.6",
                    ),
                    ("Accuracy by time control · Blitz", "87.2% (27)"),
                ],
            )
        painter.end()
        self.assertGreater(long_end, short_end)

    def test_phase_times_use_player_and_opponent_columns(self) -> None:
        service = PlayerStatsPDFService(self._config)
        rows = service._clock_habit_phase_rows(_clock_stats())
        self.assertEqual(
            rows,
            [
                ("Opening", "0:05.0", "0:05.0"),
                ("Middlegame", "0:10.7", "0:11.6"),
                ("Endgame", "0:07.3", "0:07.4"),
            ],
        )
