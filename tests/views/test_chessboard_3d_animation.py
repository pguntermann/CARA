"""3D board piece-move animation follows adjacent ply navigation."""

from __future__ import annotations

import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import chess
from PyQt6.QtWidgets import QApplication

from app.config.config_loader import ConfigLoader
from app.models.board_model import BoardModel
from app.models.evaluation_model import EvaluationModel
from app.views.widgets.chessboard_widget import ChessBoardWidget


class TestChessBoard3DAnimation(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])
        cls.config = ConfigLoader().load()

    def _board(self) -> tuple[ChessBoardWidget, BoardModel]:
        model = BoardModel()
        widget = ChessBoardWidget(self.config, model, EvaluationModel())
        widget.board_animations_user_enabled = True
        widget.piece_move_animation_enabled = True
        widget.piece_move_animation_duration_ms = 160
        widget.set_use_3d_board(True)
        return widget, model

    def test_adjacent_forward_step_slides_the_moved_piece(self) -> None:
        widget, model = self._board()
        board = chess.Board()
        move = chess.Move.from_uci("e2e4")
        board.push(move)
        model.set_fen(board.fen(), last_move=move)

        slides = widget.board_3d_widget._animating_pieces
        self.assertEqual(len(slides), 1)
        piece, from_square, to_square = slides[0]
        self.assertEqual(piece.piece_type, chess.PAWN)
        self.assertEqual(from_square, chess.E2)
        self.assertEqual(to_square, chess.E4)
        self.assertEqual(widget.board_3d_widget._move_anim_progress, 0.0)
        widget.close()

    def test_adjacent_back_step_slides_the_piece_home(self) -> None:
        widget, model = self._board()
        board = chess.Board()
        move = chess.Move.from_uci("e2e4")
        board.push(move)
        model.set_fen(board.fen(), last_move=move)
        widget._stop_piece_move_animation()
        widget._load_position_from_model()
        widget._prev_full_fen = model.get_fen()
        widget._prev_last_move = model.last_move

        model.set_fen(chess.STARTING_FEN, last_move=None)
        slides = widget.board_3d_widget._animating_pieces
        self.assertEqual(len(slides), 1)
        _piece, from_square, to_square = slides[0]
        self.assertEqual(from_square, chess.E4)
        self.assertEqual(to_square, chess.E2)
        widget.close()

    def test_castling_slides_king_and_rook(self) -> None:
        widget, model = self._board()
        start = chess.Board("r3k2r/8/8/8/8/8/8/R3K2R w KQkq - 0 1")
        model.set_fen(start.fen(), last_move=None)
        widget._stop_piece_move_animation()
        widget._load_position_from_model()
        widget._prev_full_fen = model.get_fen()
        widget._prev_last_move = model.last_move

        move = chess.Move.from_uci("e1g1")
        start.push(move)
        model.set_fen(start.fen(), last_move=move)
        slides = widget.board_3d_widget._animating_pieces
        squares = {(from_sq, to_sq) for _piece, from_sq, to_sq in slides}
        self.assertEqual(squares, {(chess.E1, chess.G1), (chess.H1, chess.F1)})
        widget.close()

    def test_disabled_animations_snap_without_sliding(self) -> None:
        widget, model = self._board()
        widget.board_animations_user_enabled = False
        board = chess.Board()
        move = chess.Move.from_uci("e2e4")
        board.push(move)
        model.set_fen(board.fen(), last_move=move)
        self.assertEqual(widget.board_3d_widget._animating_pieces, [])
        widget.close()


if __name__ == "__main__":
    unittest.main()
