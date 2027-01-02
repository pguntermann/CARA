"""Compact analysis tables and stable AI chat system prompts."""

from __future__ import annotations

import json
import unittest

from app.config.config_loader import ConfigLoader
from app.services.ai_chat_prompt_service import AIChatPromptService


def _move(**overrides):
    move = {
        "move_number": 1,
        "white_move": "e4",
        "black_move": "e5",
        "eval_white": "+0.44",
        "eval_black": "+0.52",
        "cpl_white": "0",
        "cpl_black": "8",
        "cpl_white_2": "0",
        "cpl_white_3": "0",
        "cpl_black_2": "12",
        "cpl_black_3": "20",
        "gap_white_2": "12",
        "gap_white_3": "40",
        "gap_black_2": "18",
        "gap_black_3": "55",
        "assess_white": "Best Move",
        "assess_black": "Good Move",
        "best_white": "e4",
        "best_black": "c5",
        "best_white_2": "Nf3",
        "best_white_3": "e3",
        "best_black_2": "e5",
        "best_black_3": "d6",
    }
    move.update(overrides)
    return move


class TestAIChatPromptService(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._prompts = ConfigLoader().load()["prompts"]["ai_chat"]

    def test_compact_table_includes_black_moves_and_gap_distances(self) -> None:
        table = AIChatPromptService.compact_analysis(
            [_move()],
            self._prompts["analysis_table_header"],
        )
        self.assertEqual(
            table.splitlines(),
            [
                "move|eval|loss|class|alternatives",
                "1.e4|+0.44|0|Best Move|e4 Nf3 (12) e3 (40)",
                "1...e5|+0.52|8|Good Move|c5 e5 (18) d6 (55)",
            ],
        )

    def test_game_ending_after_white_omits_the_empty_black_move(self) -> None:
        table = AIChatPromptService.compact_analysis(
            [_move(black_move="", eval_black="", cpl_black="", assess_black="")],
            self._prompts["analysis_table_header"],
        )
        self.assertEqual(len(table.splitlines()), 2)
        self.assertTrue(table.splitlines()[1].startswith("1.e4|"))

    def test_missing_values_and_older_cpl_fallback(self) -> None:
        table = AIChatPromptService.compact_analysis(
            [_move(
                eval_white="",
                cpl_white="",
                assess_white="",
                gap_white_2="",
                gap_white_3="",
                cpl_white_2="15",
                cpl_white_3="",
                best_white_3="",
            )],
            self._prompts["analysis_table_header"],
        )
        white_row = table.splitlines()[1]
        self.assertEqual(white_row, "1.e4||||e4 Nf3 (15)")

    def test_invalid_analysis_json_returns_empty(self) -> None:
        self.assertEqual(
            AIChatPromptService.compact_analysis_from_json("{", "move|eval|loss|class|alternatives"),
            "",
        )
        self.assertEqual(
            AIChatPromptService.compact_analysis_from_json(json.dumps({"moves": []}), "header"),
            "",
        )

    def test_system_prompt_stays_the_same_when_only_the_position_changes(self) -> None:
        pgn = '[Event "Test"]\n\n1. e4 e5 *'
        played = ["1.e4", "1...e5"]
        analysis = "move|eval|loss|class|alternatives\n1.e4|+0.44|0|Best Move|e4"
        first = AIChatPromptService.build_system_prompt(self._prompts, pgn, played, analysis)
        second = AIChatPromptService.build_system_prompt(self._prompts, pgn, played, analysis)
        self.assertEqual(first, second)
        self.assertNotIn("rnbqkbnr", first)
        self.assertNotIn("[Current position:", first)
        self.assertNotIn("brief analysis", first.lower())
        self.assertIn("two or three short paragraphs", first)
        self.assertIn("Separate paragraphs with a blank line", first)
        self.assertIn("[%move]", first)
        self.assertLess(first.index("Game moves (PGN):"), first.index(analysis))

    def test_prompt_text_accepts_a_string_or_a_list_of_lines(self) -> None:
        self.assertEqual(AIChatPromptService.text("Game (PGN):"), "Game (PGN):")
        self.assertEqual(
            AIChatPromptService.text(["Line one", "Line two"]),
            "Line one\nLine two",
        )


if __name__ == "__main__":
    unittest.main()
