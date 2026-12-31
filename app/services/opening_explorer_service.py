"""Build a ready Opening Explorer snapshot from the current game or board."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, List, Optional, Sequence

import chess

from app.services.opening_service import (
    OPENING_STARTING,
    OpeningContinuation,
    OpeningDisplay,
    OpeningPathStep,
    OpeningService,
)


def format_san_line(sans: Sequence[str]) -> str:
    """Format SAN plies as a compact move list (1.e4 e5 2.Nf3 …)."""
    if not sans:
        return "Start"
    parts: List[str] = []
    for i, san in enumerate(sans):
        if i % 2 == 0:
            parts.append(f"{(i // 2) + 1}.{san}")
        else:
            parts.append(san)
    return " ".join(parts)


@dataclass
class OpeningExplorerSnapshot:
    """Ready explorer model for one ply: path, book state, continuations, summary."""

    has_content: bool
    ply: int = 0
    path: List[OpeningPathStep] = field(default_factory=list)
    in_book: bool = False
    current_fen: str = ""
    current_display: Optional[OpeningDisplay] = None
    summary: str = ""
    next_uci: Optional[str] = None
    next_san: Optional[str] = None
    continuations: List[OpeningContinuation] = field(default_factory=list)
    is_flipped: bool = False
    game_id: Any = None


def build_opening_explorer_snapshot(
    opening_service: Optional[OpeningService],
    *,
    pgn: str = "",
    ply: int = 0,
    board_fen: Optional[str] = None,
    has_game: bool = False,
    is_flipped: bool = False,
    game_id: Any = None,
) -> OpeningExplorerSnapshot:
    """Assemble path, book membership, continuations, and the summary line."""
    if opening_service is None:
        return OpeningExplorerSnapshot(has_content=False, is_flipped=is_flipped, game_id=game_id)

    ply = int(ply or 0)
    if has_game:
        fens, sans, ucis = opening_service.replay_mainline_to_ply(pgn or "", ply)
    else:
        fen = board_fen or chess.Board().fen()
        fens, sans, ucis = [fen], [], []
        pgn = ""

    path = opening_service.build_path_from_replay(fens, sans, ucis)
    current_fen = fens[-1] if fens else chess.Board().fen()
    current_display = opening_service.lookup_opening_display(current_fen)
    if current_display is None and OpeningService.is_standard_start_fen(current_fen):
        current_display = OPENING_STARTING
    if current_display is None and path:
        current_display = path[-1].display

    in_book = OpeningService.is_standard_start_fen(current_fen) or opening_service.is_book_position(
        current_fen
    )
    next_uci: Optional[str] = None
    next_san: Optional[str] = None
    if has_game and in_book:
        _fens_n, sans_n, ucis_n = opening_service.replay_mainline_to_ply(pgn, ply + 1)
        if len(ucis_n) > len(ucis):
            next_uci = ucis_n[-1]
            next_san = sans_n[-1] if sans_n else None

    if in_book:
        summary_moves = format_san_line(sans)
        summary = summary_moves
    else:
        book_end = opening_service.last_in_book_index(fens)
        summary_moves = format_san_line(sans[:book_end])
        if summary_moves:
            summary = f"{summary_moves}  ·  Out of book"
        else:
            summary = "Out of book"

    continuations: List[OpeningContinuation] = []
    if in_book:
        continuations = list(
            opening_service.continuations(current_fen, fallback_display=current_display) or []
        )

    return OpeningExplorerSnapshot(
        has_content=True,
        ply=ply,
        path=path,
        in_book=in_book,
        current_fen=current_fen,
        current_display=current_display,
        summary=summary,
        next_uci=next_uci,
        next_san=next_san,
        continuations=continuations,
        is_flipped=is_flipped,
        game_id=game_id,
    )
