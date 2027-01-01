"""Tests for PGN load parsing: boundaries, hashes, and parse scheduling."""

import io
import unittest

import chess.pgn

from app.config.config_loader import ConfigLoader
from app.services.pgn_service import PgnService
from app.utils.concurrency_utils import (
    get_pgn_parse_batch_size,
    get_pgn_parse_sequential_max_games,
)
from pathlib import Path


TWO_GAMES = """[Event "One"]
[White "A"]
[Black "B"]
[Result "1-0"]

1. e4 e5 2. Nf3 Nc6 1-0

[Event "Two"]
[White "C"]
[Black "D"]
[Result "0-1"]

1. d4 d5 2. c4 e6 0-1
"""

MISSING_SEPARATOR = """[Event "One"]
[White "A"]
[Black "B"]
[Result "1-0"]

1. e4 e5 1-0
[Event "Two"]
[White "C"]
[Black "D"]
[Result "0-1"]

1. d4 d5 0-1
"""

MISSING_RESULT = """[Event "One"]
[White "A"]
[Black "B"]

1. e4 e5 2. Nf3

[Event "Two"]
[White "C"]
[Black "D"]
[Result "1/2-1/2"]

1. d4 d5 1/2-1/2
"""


def _legacy_mainline_hashes(pgn_text: str):
    """Reference implementation of the previous count-then-hash walks."""
    from chess.polyglot import zobrist_hash

    game = chess.pgn.read_game(io.StringIO(pgn_text))
    ply_count = 0
    node = game
    while node.variations:
        node = node.variation(0)
        ply_count += 1

    hashes = []
    hashes_fuzzy = []
    board = game.board()

    def _append(current_board):
        hashes.append(int(zobrist_hash(current_board)))
        cr0 = getattr(current_board, "castling_rights", 0)
        ep0 = getattr(current_board, "ep_square", None)
        try:
            current_board.castling_rights = 0
            current_board.ep_square = None
            hashes_fuzzy.append(int(zobrist_hash(current_board)))
        finally:
            current_board.castling_rights = cr0
            current_board.ep_square = ep0

    _append(board)
    node = game
    while node.variations:
        node = node.variation(0)
        board.push(node.move)
        _append(board)
    return ply_count, hashes, hashes_fuzzy


class TestPgnParseBoundaries(unittest.TestCase):
    def test_normalize_reuses_lines_for_split(self) -> None:
        lines = PgnService._normalize_pgn_text(TWO_GAMES)
        self.assertIsInstance(lines, list)
        boundaries = PgnService._detect_game_boundaries(lines)
        chunks = PgnService._split_into_chunks(lines, boundaries)
        self.assertEqual(len(chunks), 2)
        rejoined = "\n".join(lines)
        self.assertEqual(chunks, PgnService._split_into_chunks(rejoined.split("\n"), boundaries))

    def test_missing_blank_line_between_games(self) -> None:
        result = PgnService.parse_pgn_text(MISSING_SEPARATOR)
        self.assertTrue(result.success, result.error_message)
        self.assertEqual(len(result.games), 2)
        self.assertEqual(result.games[0]["white"], "A")
        self.assertEqual(result.games[1]["white"], "C")

    def test_game_without_result_marker(self) -> None:
        result = PgnService.parse_pgn_text(MISSING_RESULT)
        self.assertTrue(result.success, result.error_message)
        self.assertEqual(len(result.games), 2)
        self.assertEqual(result.games[0]["event"], "One")
        self.assertEqual(result.games[1]["event"], "Two")


class TestPgnParseHashes(unittest.TestCase):
    def test_one_walk_matches_previous_count_and_hashes(self) -> None:
        pgn = TWO_GAMES.split("[Event \"Two\"]")[0]
        game = chess.pgn.read_game(io.StringIO(pgn))
        ply_count, hashes, hashes_fuzzy = PgnService._mainline_plies_and_position_hashes(game)
        expected_plies, expected_hashes, expected_fuzzy = _legacy_mainline_hashes(pgn)
        self.assertEqual(ply_count, expected_plies)
        self.assertEqual(hashes, expected_hashes)
        self.assertEqual(hashes_fuzzy, expected_fuzzy)
        self.assertEqual(len(hashes), ply_count + 1)

    def test_parsed_game_keeps_move_count_and_hashes(self) -> None:
        result = PgnService.parse_pgn_text(TWO_GAMES)
        self.assertTrue(result.success, result.error_message)
        first = result.games[0]
        self.assertEqual(first["moves"], 2)
        self.assertEqual(len(first["position_hashes"]), 5)
        self.assertEqual(len(first["position_hashes_fuzzy"]), 5)


class TestPgnParseScheduling(unittest.TestCase):
    def test_config_exposes_parse_scheduling_keys(self) -> None:
        root = Path(__file__).resolve().parents[2]
        config = ConfigLoader(root / "app/config/config.json").load()
        self.assertEqual(get_pgn_parse_sequential_max_games(config), 24)
        self.assertEqual(get_pgn_parse_batch_size(config), 32)

    def test_small_file_parses_sequentially_and_keeps_order(self) -> None:
        result = PgnService.parse_pgn_text(TWO_GAMES)
        self.assertTrue(result.success, result.error_message)
        self.assertEqual([game["event"] for game in result.games], ["One", "Two"])

    def test_parallel_batches_keep_order_and_hashes(self) -> None:
        games = []
        for index in range(6):
            games.append(
                f'[Event "G{index}"]\n[White "W{index}"]\n[Black "B{index}"]\n'
                f'[Result "1-0"]\n\n1. e4 e5 1-0\n'
            )
        pgn_text = "\n".join(games)
        config = {
            "parallel_processing": {
                "process_pool": {"max_workers_cap": 2, "reserved_cores": 0},
                "pgn_parse": {"sequential_max_games": 0, "batch_size": 2},
            }
        }
        sequential = PgnService.parse_pgn_text(
            pgn_text,
            config={"parallel_processing": {"pgn_parse": {"sequential_max_games": 100}}},
        )
        parallel = PgnService.parse_pgn_text(pgn_text, config=config)
        self.assertTrue(sequential.success, sequential.error_message)
        self.assertTrue(parallel.success, parallel.error_message)
        self.assertEqual(
            [game["event"] for game in parallel.games],
            [game["event"] for game in sequential.games],
        )
        self.assertEqual(
            [game["position_hashes"] for game in parallel.games],
            [game["position_hashes"] for game in sequential.games],
        )


if __name__ == "__main__":
    unittest.main()
