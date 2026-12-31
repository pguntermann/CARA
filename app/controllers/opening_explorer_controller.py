"""Controller that supplies a ready Opening Explorer snapshot."""

from __future__ import annotations

from typing import Any, Optional

from app.models.game_model import GameModel
from app.services.opening_explorer_service import (
    OpeningExplorerSnapshot,
    build_opening_explorer_snapshot,
)
from app.services.opening_service import OpeningService


class OpeningExplorerController:
    """Orchestrates Opening Explorer data from the game, board, and opening service."""

    def __init__(
        self,
        config: dict,
        game_model: Optional[GameModel] = None,
        game_controller: Any = None,
        opening_service: Optional[OpeningService] = None,
    ) -> None:
        self.config = config
        self._game_model = game_model
        self._game_controller = game_controller
        self._opening_service = opening_service
        if self._opening_service is None and game_controller is not None:
            self._opening_service = getattr(game_controller, "opening_service", None)

    def set_game_model(self, game_model: Optional[GameModel]) -> None:
        self._game_model = game_model

    def set_game_controller(self, game_controller: Any) -> None:
        self._game_controller = game_controller
        if game_controller is not None and self._opening_service is None:
            self._opening_service = getattr(game_controller, "opening_service", None)

    def set_opening_service(self, opening_service: Optional[OpeningService]) -> None:
        self._opening_service = opening_service

    def opening_service(self) -> Optional[OpeningService]:
        return self._opening_service

    def _board_model(self):
        if self._game_controller is None:
            return None
        board_controller = getattr(self._game_controller, "board_controller", None)
        if board_controller is None:
            return None
        return board_controller.get_board_model()

    def build_snapshot(self) -> OpeningExplorerSnapshot:
        """Return path, book state, continuations, and summary for the current ply."""
        game_model = self._game_model
        game = game_model.active_game if game_model is not None else None
        ply = 0
        if game is not None and game_model is not None:
            ply = int(game_model.get_active_move_ply() or 0)

        board_model = self._board_model()
        is_flipped = bool(board_model.is_flipped) if board_model is not None else False
        board_fen = None
        if board_model is not None:
            try:
                board_fen = board_model.get_fen()
            except Exception:
                board_fen = None

        return build_opening_explorer_snapshot(
            self._opening_service,
            pgn=(game.pgn or "") if game is not None else "",
            ply=ply,
            board_fen=board_fen,
            has_game=game is not None,
            is_flipped=is_flipped,
            game_id=id(game) if game is not None else None,
        )

    def lichess_url_for_fen(self, fen: str) -> Optional[str]:
        if self._opening_service is None:
            return None
        return self._opening_service.lichess_url_for_fen(fen)
