"""Format the Manual Analysis position label from the board or game model."""

from __future__ import annotations

from typing import Optional, Sequence

import chess


def format_manual_analysis_position_label(
    *,
    has_game: bool,
    board: Optional[chess.Board] = None,
    path: Optional[Sequence[int]] = None,
) -> str:
    """Return the position label for the current board or variation path."""
    if not has_game:
        return "Position: No game loaded"

    if board is not None:
        side_to_move = "White" if board.turn == chess.WHITE else "Black"
        path_depth = len(path or ())
        if path_depth == 0 and board.fullmove_number == 1 and board.turn == chess.WHITE:
            return "Position: Starting Position (White to move)"
        return f"Position: Move {board.fullmove_number} ({side_to_move} to move)"

    depth = len(path or ())
    if depth == 0:
        return "Position: Starting Position (White to move)"
    move_number = (depth // 2) + 1
    side_to_move = "White" if (depth % 2 == 0) else "Black"
    return f"Position: Move {move_number} ({side_to_move} to move)"
