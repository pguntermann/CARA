"""Gap calculation, mate-gap display, and consumers of M / -M."""

from __future__ import annotations

import os
import sys
import unittest

from PyQt6.QtCore import Qt

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from app.models.moveslist_model import MoveData, MovesListModel
from app.services.best_move_ranking import alternative_gap_2, is_only_move
from app.services.game_highlights.half_move import HalfMoveContext, make_rule_context
from app.services.move_analysis_service import MoveAnalysisService


def _half(*, gap_2: str = "", gap_3: str = "", cpl_2: str = "", cpl_3: str = "") -> HalfMoveContext:
    move = MoveData(move_number=1, white_move="e4")
    context = make_rule_context([move], 0)
    return HalfMoveContext(
        is_white=True,
        move_number=1,
        san="e4",
        fen_before="",
        fen_after="",
        move=move,
        context=context,
        cpl_2=cpl_2,
        cpl_3=cpl_3,
        gap_2=gap_2,
        gap_3=gap_3,
    )


class TestMoveAnalysisGap(unittest.TestCase):
    def test_played_best_move_keeps_cpl_zero_and_stores_gap(self) -> None:
        best = 729.0
        second = 614.0
        third = 600.0
        eval_after = 729.0
        cpl_2, gap_2 = MoveAnalysisService.format_pv_alternative(
            "Qxe5", second, best, eval_after, True
        )
        cpl_3, gap_3 = MoveAnalysisService.format_pv_alternative(
            "Nc3", third, best, eval_after, True
        )
        self.assertEqual(cpl_2, "0")
        self.assertEqual(cpl_3, "0")
        self.assertEqual(gap_2, "115")
        self.assertEqual(gap_3, "129")

    def test_black_gap_uses_black_perspective(self) -> None:
        gap = MoveAnalysisService.calculate_gap(-404.0, -304.0, False)
        self.assertEqual(gap, 100.0)

    def test_missing_alternative_stays_empty(self) -> None:
        self.assertEqual(
            MoveAnalysisService.format_pv_alternative("", 0.0, 30.0, 30.0, True),
            ("", ""),
        )

    def test_zero_score_is_kept_when_the_move_exists(self) -> None:
        cpl, gap = MoveAnalysisService.format_pv_alternative("d4", 0.0, 20.0, 20.0, True)
        self.assertEqual(cpl, "0")
        self.assertEqual(gap, "20")

    def test_mate_scale_gap_formats_as_m_or_minus_m(self) -> None:
        self.assertEqual(MoveAnalysisService.format_gap(10077.0, True), "M")
        self.assertEqual(MoveAnalysisService.format_gap(10401.0, False), "-M")
        self.assertEqual(MoveAnalysisService.format_gap(400.0, True), "400")

    def test_parse_gap_recognizes_m_and_minus_m(self) -> None:
        self.assertEqual(
            MoveAnalysisService.parse_gap("M"),
            MoveAnalysisService.MATE_GAP_VALUE,
        )
        self.assertEqual(
            MoveAnalysisService.parse_gap("-M"),
            MoveAnalysisService.MATE_GAP_VALUE,
        )
        self.assertEqual(MoveAnalysisService.parse_gap("80"), 80.0)
        self.assertIsNone(MoveAnalysisService.parse_gap(""))
        self.assertIsNone(MoveAnalysisService.parse_gap("M3"))

    def test_only_move_and_highlight_helpers_recognize_mate_gaps(self) -> None:
        white = MoveData(move_number=6, white_move="Bxf7+", gap_white_2="M", cpl_white_2="0")
        black = MoveData(move_number=6, black_move="Kh8", gap_black_2="-M", cpl_black_2="0")
        self.assertTrue(is_only_move(white, is_white=True, good_move_max_cpl=50))
        self.assertTrue(is_only_move(black, is_white=False, good_move_max_cpl=50))
        self.assertEqual(alternative_gap_2(white, is_white=True), MoveAnalysisService.MATE_GAP_VALUE)
        self.assertEqual(alternative_gap_2(black, is_white=False), MoveAnalysisService.MATE_GAP_VALUE)

        white_half = _half(gap_2="M", gap_3="M")
        black_half = _half(gap_2="-M", gap_3="-M")
        self.assertTrue(white_half.alt_gaps_above(50))
        self.assertTrue(black_half.alt_gaps_above(50))
        self.assertFalse(white_half.alt_gaps_below(30))
        self.assertFalse(black_half.alt_gaps_below(30))

    def test_moves_list_displays_stored_mate_gaps(self) -> None:
        model = MovesListModel()
        model.add_move(
            MoveData(
                move_number=6,
                white_move="Bxf7+",
                black_move="Kxf7",
                gap_white_2="M",
                gap_white_3="M",
                gap_black_2="-M",
                gap_black_3="-M",
            )
        )
        self.assertEqual(
            model.data(model.index(0, MovesListModel.COL_GAP_WHITE_2), Qt.ItemDataRole.DisplayRole),
            "M",
        )
        self.assertEqual(
            model.data(model.index(0, MovesListModel.COL_GAP_BLACK_2), Qt.ItemDataRole.DisplayRole),
            "-M",
        )


if __name__ == "__main__":
    unittest.main()
