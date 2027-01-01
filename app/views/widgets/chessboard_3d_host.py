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

    def _3d_viewport_fills_view(self) -> bool:
        """Focus Mode lets the 3D viewport use the whole board view."""
        model = getattr(self, "_board_model", None)
        return bool(model is not None and getattr(model, "focus_mode", False))

    def _sync_3d_board_state(self) -> None:
        widget = self.board_3d_widget
        if widget is None:
            return
        if self._board_model is not None:
            widget.set_board(self._board_model.board)
            widget.set_flipped(self._board_model.is_flipped)
        widget.set_show_coordinates(self.show_coordinates)
        self._sync_3d_arrows()
        self._sync_3d_trajectories()

    def _sync_3d_board_geometry(self) -> None:
        widget = self.board_3d_widget
        if widget is None:
            return
        dims = self._calculate_board_dimensions()
        border_size = dims.get("border_size", self._effective_border_size())
        board_size = int(dims["board_size"])
        self.board_size = board_size
        if self._3d_viewport_fills_view():
            geometry = self.rect()
        else:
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

    def _sync_3d_arrows(self) -> None:
        widget = self.board_3d_widget
        if widget is None:
            return
        widget.set_arrows(self._visible_3d_arrows())

    def _sync_3d_trajectories(self) -> None:
        widget = self.board_3d_widget
        if widget is None:
            return
        widget.set_trajectories(self._visible_3d_trajectories())

    def _trajectory_style(self, trajectory_index: int) -> tuple:
        if trajectory_index == 0:
            return (
                tuple(self.trajectory_color_end),
                tuple(self.trajectory_color_start),
                float(self.trajectory_line_width_start),
                float(self.trajectory_line_width_end),
                float(self.trajectory_curve_factor),
            )
        if trajectory_index == 1:
            return (
                tuple(self.trajectory_2_color_end),
                tuple(self.trajectory_2_color_start),
                float(self.trajectory_2_line_width_start),
                float(self.trajectory_2_line_width_end),
                float(self.trajectory_2_curve_factor),
            )
        return (
            tuple(self.trajectory_3_color_end),
            tuple(self.trajectory_3_color_start),
            float(self.trajectory_3_line_width_start),
            float(self.trajectory_3_line_width_end),
            float(self.trajectory_3_curve_factor),
        )

    def _resolve_trajectory_start_square(self, trajectory) -> int | None:
        """Find the piece square a plan path starts from, matching the 2D board."""
        current_square = None
        if self._board_model is None:
            return None
        board = self._board_model.board
        piece_type_map = {
            "p": chess.PAWN,
            "r": chess.ROOK,
            "n": chess.KNIGHT,
            "b": chess.BISHOP,
            "q": chess.QUEEN,
            "k": chess.KING,
        }
        chess_piece_type = piece_type_map.get(getattr(trajectory, "piece_type", None))
        chess_color = chess.WHITE if getattr(trajectory, "piece_color", True) else chess.BLACK
        starting_square = getattr(trajectory, "starting_square", None)
        if starting_square is not None and chess_piece_type:
            piece_at_start = board.piece_at(starting_square)
            if (
                piece_at_start
                and piece_at_start.piece_type == chess_piece_type
                and piece_at_start.color == chess_color
            ):
                current_square = starting_square
        if current_square is None and chess_piece_type:
            pieces = list(board.pieces(chess_piece_type, chess_color))
            destinations = list(getattr(trajectory, "squares", []) or [])
            if len(pieces) == 1:
                current_square = pieces[0]
            elif len(pieces) > 1 and destinations:
                best_match = None
                best_match_score = 0
                for piece_square in pieces:
                    test_board = board.copy()
                    test_square = piece_square
                    match_score = 0
                    for dest_square in destinations:
                        try:
                            test_move = chess.Move(test_square, dest_square)
                            if test_move in test_board.legal_moves:
                                test_board.push(test_move)
                                test_square = dest_square
                                match_score += 1
                            else:
                                break
                        except Exception:
                            break
                    if match_score > best_match_score:
                        best_match = piece_square
                        best_match_score = match_score
                if best_match is not None and best_match_score > 0:
                    current_square = best_match
                elif destinations:
                    first_dest = destinations[0]
                    for piece_square in pieces:
                        try:
                            test_move = chess.Move(piece_square, first_dest)
                            if test_move in board.legal_moves:
                                current_square = piece_square
                                break
                        except Exception:
                            continue
        return current_square

    def _visible_3d_trajectories(self) -> list:
        """Return positional-plan paths using the same start-square and style rules as 2D."""
        if (
            self._board_model is None
            or not self._board_model.positional_plans
            or not hasattr(self, "trajectory_color_end")
        ):
            return []
        overlays = []
        for index, trajectory in enumerate(self._board_model.positional_plans):
            if trajectory is None or not trajectory.squares or len(trajectory.squares) < 2:
                continue
            path_squares = []
            start_square = self._resolve_trajectory_start_square(trajectory)
            if start_square is not None:
                path_squares.append(int(start_square))
            path_squares.extend(int(square) for square in trajectory.squares)
            if len(path_squares) < 2:
                continue
            color_full, color_faded, width_start, width_end, curve_factor = self._trajectory_style(index)
            overlays.append(
                {
                    "squares": path_squares,
                    "use_straight": bool(self.trajectory_use_straight_lines),
                    "curve_factor": curve_factor,
                    "color_full": color_full,
                    "color_faded": color_faded,
                    "width_start": width_start,
                    "width_end": width_end,
                    "markers_enabled": bool(self.markers_enabled),
                    "marker_size": float(self.marker_size),
                    "has_start": start_square is not None,
                }
            )
        return overlays

    def _visible_3d_arrows(self) -> list:
        """Return the same analysis arrows the 2D board would draw."""
        hide_other = bool(
            self._board_model
            and self._board_model.active_pv_plan > 0
            and self._board_model.hide_other_arrows_during_plan_exploration
        )
        if hide_other:
            return []
        arrows = []
        if self.show_playedmove_arrow and self._last_move is not None:
            arrows.append(
                (
                    self._last_move.from_square,
                    self._last_move.to_square,
                    tuple(self._effective_playedmove_arrow_color()),
                )
            )
        if self.show_bestnextmove_arrow and self._best_next_move is not None:
            arrows.append(
                (
                    self._best_next_move.from_square,
                    self._best_next_move.to_square,
                    tuple(self.bestnextmove_arrow_color),
                )
            )
        if self.show_pv2_arrow and self._pv2_move is not None:
            arrows.append(
                (
                    self._pv2_move.from_square,
                    self._pv2_move.to_square,
                    tuple(self.pv2_arrow_color),
                )
            )
        if self.show_pv3_arrow and self._pv3_move is not None:
            arrows.append(
                (
                    self._pv3_move.from_square,
                    self._pv3_move.to_square,
                    tuple(self.pv3_arrow_color),
                )
            )
        if self.show_bestalternativemove_arrow and self._best_alternative_move is not None:
            arrows.append(
                (
                    self._best_alternative_move.from_square,
                    self._best_alternative_move.to_square,
                    tuple(self.bestalternativemove_arrow_color),
                )
            )
        return arrows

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
        self._sync_3d_arrows()
        self._sync_3d_trajectories()
