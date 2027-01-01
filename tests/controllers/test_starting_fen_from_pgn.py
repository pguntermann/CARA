"""Header-only starting FEN extraction for material widgets."""

from __future__ import annotations

import unittest

from app.controllers.game_controller import STANDARD_STARTING_FEN, starting_fen_from_pgn


class TestStartingFenFromPgn(unittest.TestCase):
    def test_standard_game_uses_starting_position(self) -> None:
        pgn = '[Event "Test"]\n[White "A"]\n[Black "B"]\n[Result "*"]\n\n1. e4 *\n'
        self.assertEqual(starting_fen_from_pgn(pgn), STANDARD_STARTING_FEN)

    def test_custom_setup_uses_fen_header(self) -> None:
        fen = "8/8/8/8/8/8/8/4K2k w - - 0 1"
        pgn = (
            '[Event "Test"]\n[SetUp "1"]\n'
            f'[FEN "{fen}"]\n[White "A"]\n[Black "B"]\n[Result "*"]\n\n*\n'
        )
        self.assertEqual(starting_fen_from_pgn(pgn), fen)

    def test_empty_pgn_uses_starting_position(self) -> None:
        self.assertEqual(starting_fen_from_pgn(""), STANDARD_STARTING_FEN)
        self.assertEqual(starting_fen_from_pgn(None), STANDARD_STARTING_FEN)
