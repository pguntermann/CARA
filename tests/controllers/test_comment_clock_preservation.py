"""Comment editing hides clock tags and keeps the original values."""

from __future__ import annotations

import io
import unittest

import chess
import chess.pgn

from app.config.config_loader import ConfigLoader
from app.controllers.game_controller import (
    GameController,
    _comment_text_for_edit,
    _comment_with_preserved_clock_tags,
)
from app.models.database_model import GameData


_PGN = """[Event "Clock edit"]
[White "White"]
[Black "Black"]
[Result "*"]

1. e4 {Good start [%eval 0.20] [%clk 0:04:58.3] [%emt 0:00:01.7]} e5 {[%clk 0:05:01]} (1... c5 {Sicilian [%clk 0:04:50] [%emt 0:00:11]}) 2. Nf3 *
"""


def _game(pgn: str = _PGN) -> GameData:
    return GameData(1, white="White", black="Black", result="*", pgn=pgn)


class TestCommentClockPreservation(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.controller = GameController(ConfigLoader().load(), board_controller=None)  # type: ignore[arg-type]

    def test_edit_text_hides_clock_tags_and_keeps_other_text(self) -> None:
        text = _comment_text_for_edit(
            "Good start [%eval 0.20] [%clk 0:04:58.3] [%emt 0:00:01.7]"
        )
        self.assertEqual(text, "Good start [%eval 0.20]")
        self.assertNotIn("%clk", text)
        self.assertNotIn("%emt", text)

    def test_preserved_tags_ignore_clock_text_typed_by_the_user(self) -> None:
        saved = _comment_with_preserved_clock_tags(
            "Good start [%clk 0:04:58.3] [%emt 0:00:01.7]",
            "Edited [%clk 0:00:01] [%emt 0:09:09]",
        )
        self.assertEqual(saved, "Edited [%clk 0:04:58.3] [%emt 0:00:01.7]")

    def test_mainline_dialog_text_omits_clocks(self) -> None:
        white_c, black_c, has_black = self.controller.read_mainline_move_comments(_game(), 0)
        self.assertTrue(has_black)
        self.assertEqual(white_c, "Good start [%eval 0.20]")
        self.assertEqual(black_c, "")

    def test_saving_mainline_comments_keeps_original_clocks(self) -> None:
        game = _game()
        ok, err = self.controller.apply_mainline_move_comments(
            game,
            0,
            "Edited start [%clk 1:00:00]",
            "Black reply [%emt 0:00:30]",
        )
        self.assertTrue(ok, err)
        self.assertIn("[%clk 0:04:58.3]", game.pgn)
        self.assertIn("[%emt 0:00:01.7]", game.pgn)
        self.assertIn("[%clk 0:05:01]", game.pgn)
        self.assertNotIn("1:00:00", game.pgn)
        self.assertNotIn("0:00:30", game.pgn)
        self.assertIn("Edited start", game.pgn)
        self.assertIn("Black reply", game.pgn)

        parsed = chess.pgn.read_game(io.StringIO(game.pgn))
        self.assertIsNotNone(parsed)
        white_node = parsed.variation(0)
        black_node = white_node.variation(0)
        self.assertAlmostEqual(white_node.clock(), 4 * 60 + 58.3)
        self.assertAlmostEqual(white_node.emt(), 1.7)
        self.assertAlmostEqual(black_node.clock(), 5 * 60 + 1)

    def test_clearing_a_comment_keeps_its_clock(self) -> None:
        game = _game()
        ok, err = self.controller.apply_mainline_move_comments(game, 0, "", "")
        self.assertTrue(ok, err)
        parsed = chess.pgn.read_game(io.StringIO(game.pgn))
        self.assertIsNotNone(parsed)
        white_node = parsed.variation(0)
        self.assertIn("[%clk 0:04:58.3]", game.pgn)
        self.assertIn("[%emt 0:00:01.7]", game.pgn)
        self.assertAlmostEqual(white_node.clock(), 4 * 60 + 58.3)
        self.assertAlmostEqual(white_node.emt(), 1.7)
        white_c, black_c, _has_black = self.controller.read_mainline_move_comments(game, 0)
        self.assertEqual(white_c, "")
        self.assertEqual(black_c, "")
        self.assertNotIn("[%eval 0.20]", game.pgn)

    def test_sideline_comment_edit_keeps_clocks(self) -> None:
        game = _game()
        read = self.controller.read_comment_at_path(game, (0, 1))
        self.assertIsNotNone(read)
        comment, san, _move_number, is_white = read
        self.assertEqual(san, "c5")
        self.assertFalse(is_white)
        self.assertEqual(comment, "Sicilian")

        ok, err = self.controller.apply_comment_at_path(
            game, (0, 1), "Najdorf [%clk 0:00:02]"
        )
        self.assertTrue(ok, err)
        self.assertIn("[%clk 0:04:50]", game.pgn)
        self.assertIn("[%emt 0:00:11]", game.pgn)
        self.assertNotIn("0:00:02", game.pgn)
        again = self.controller.read_comment_at_path(game, (0, 1))
        self.assertIsNotNone(again)
        self.assertEqual(again[0], "Najdorf")


if __name__ == "__main__":
    unittest.main()
