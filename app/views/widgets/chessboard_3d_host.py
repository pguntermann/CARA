"""Host helpers that attach the OpenGL 3D board to the 2D chessboard widget."""

from __future__ import annotations

import chess
from PyQt6.QtCore import QRect


class ChessBoard3DHostMixin:
    """Create, sync, and place the lazy 3D board surface."""

    def _ensure_3d_board_widget(self):
        """Create the OpenGL 3D board on first use."""
        if self.board_3d_widget is not None:
            return self.board_3d_widget
        from app.views.widgets.chessboard_3d_widget import ChessBoard3DWidget

        widget = ChessBoard3DWidget(self.config, self)
        widget.setVisible(False)
        self.board_3d_widget = widget
        return widget

    def set_use_3d_board(self, use_3d: bool) -> None:
        """Show or hide the 3D board surface."""
        if use_3d:
            widget = self._ensure_3d_board_widget()
        else:
            widget = self.board_3d_widget
            if widget is None:
                self._use_3d_board = False
                return
        widget.setVisible(bool(use_3d))
        self._use_3d_board = bool(use_3d)
        self._invalidate_cache()
        self._sync_3d_board_state()
        if self._animating_pieces:
            self._sync_3d_move_animation()
        self._sync_3d_board_geometry()
        overlay = getattr(self, "positional_heatmap_overlay", None)
        if overlay is not None:
            if use_3d:
                overlay.hide()
            elif overlay.model is not None and overlay.model.is_visible:
                overlay.show()
        if use_3d:
            self._stack_chrome_above_3d_board()
        self.update()

    def _on_heatmap_visibility_changed_for_3d(self, visible: bool) -> None:
        overlay = getattr(self, "positional_heatmap_overlay", None)
        widget = self.board_3d_widget
        if overlay is None or widget is None or not widget.isVisible():
            return
        overlay.hide()
        self._stack_chrome_above_3d_board()

    def zoom_3d_board(self, steps: float) -> None:
        """Zoom the 3D board camera. Positive steps zoom in."""
        widget = self.board_3d_widget
        if widget is None or not widget.isVisible():
            return
        widget.zoom_steps(steps)

    def _on_use_3d_board_changed(self, use_3d: bool) -> None:
        self.set_use_3d_board(use_3d)

    def _3d_board_visible(self) -> bool:
        widget = self.board_3d_widget
        return widget is not None and widget.isVisible()

    def _sync_3d_board_state(self) -> None:
        widget = self.board_3d_widget
        if widget is None:
            return
        if self._board_model is not None:
            widget.set_board(self._board_model.board)
            widget.set_flipped(self._board_model.is_flipped)
        widget.set_show_coordinates(self.show_coordinates)

    def _sync_3d_board_geometry(self) -> None:
        widget = self.board_3d_widget
        if widget is None:
            return
        dims = self._calculate_board_dimensions()
        border_size = dims.get("border_size", self._effective_border_size())
        board_size = int(dims["board_size"])
        self.board_size = board_size
        geometry = QRect(
            int(dims["board_border_start"]),
            int(dims["start_y"] - border_size),
            board_size + int(border_size) * 2,
            board_size + int(border_size) * 2,
        )
        if widget.geometry() != geometry:
            widget.setGeometry(geometry)
        if widget.isVisible():
            self._stack_chrome_above_3d_board()

    def _stack_chrome_above_3d_board(self) -> None:
        """Keep chrome widgets and the drag overlay above the 3D board."""
        widget = self.board_3d_widget
        if widget is None or widget.isHidden():
            return
        widget.raise_()
        for chrome in self._chrome_drag_widgets():
            if chrome.isVisible():
                chrome.raise_()
        self._raise_chrome_drop_overlay()
        self._raise_3d_drag_hints()

    def _piece_from_animation_key(self, color: str, piece_type: str) -> chess.Piece:
        type_map = {
            "p": chess.PAWN,
            "n": chess.KNIGHT,
            "b": chess.BISHOP,
            "r": chess.ROOK,
            "q": chess.QUEEN,
            "k": chess.KING,
        }
        return chess.Piece(type_map.get(piece_type, chess.PAWN), color == "w")

    def _sync_3d_move_animation(self) -> None:
        widget = self.board_3d_widget
        if widget is None:
            return
        slides = [
            (
                self._piece_from_animation_key(anim.color, anim.piece_type),
                anim.from_square,
                anim.to_square,
            )
            for anim in self._animating_pieces
        ]
        widget.set_move_animation(slides, self._move_anim_progress)

    def _clear_3d_move_animation(self) -> None:
        widget = self.board_3d_widget
        if widget is not None:
            widget.clear_move_animation()

    def _sync_3d_coordinates_visibility(self, show: bool) -> None:
        widget = self.board_3d_widget
        if widget is not None:
            widget.set_show_coordinates(show)

    def _reload_3d_board_config(self) -> None:
        widget = self.board_3d_widget
        if widget is None:
            return
        widget.config = self.config
        widget.reload_config()
