"""Opening Explorer snapshot assembly."""

from __future__ import annotations

import unittest

import chess

from app.services.opening_explorer_service import build_opening_explorer_snapshot
from app.services.opening_service import OpeningService


_PGN = """[Event "Test"]
[White "Ada"]
[Black "Ben"]
[Result "*"]

1. e4 e5 2. Nf3 *
"""


class TestOpeningExplorerService(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._service = OpeningService.get_instance({})
        cls._service.load()

    def test_start_position_is_in_book_with_continuations(self) -> None:
        snapshot = build_opening_explorer_snapshot(
            self._service,
            pgn=_PGN,
            ply=0,
            has_game=True,
        )
        self.assertTrue(snapshot.has_content)
        self.assertTrue(snapshot.in_book)
        self.assertEqual(snapshot.summary, "Start")
        self.assertTrue(snapshot.continuations)
        self.assertEqual(snapshot.next_uci, "e2e4")

    def test_board_only_uses_supplied_fen(self) -> None:
        fen = chess.Board().fen()
        snapshot = build_opening_explorer_snapshot(
            self._service,
            has_game=False,
            board_fen=fen,
        )
        self.assertTrue(snapshot.has_content)
        self.assertEqual(snapshot.current_fen, fen)
        self.assertTrue(snapshot.in_book)

    def test_missing_service_returns_empty_snapshot(self) -> None:
        snapshot = build_opening_explorer_snapshot(None, has_game=True, pgn=_PGN)
        self.assertFalse(snapshot.has_content)
