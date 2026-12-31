"""Game controller for managing active game operations."""

from typing import Dict, Any, Optional, List, Tuple, Sequence
from dataclasses import dataclass
import re

import chess
import chess.pgn
import io

from app.models.game_model import GameModel
from app.models.database_model import GameData
from app.models.moveslist_model import MoveData, MovesListModel
from app.utils.material_tracker import get_captured_piece_letter, calculate_material_count, count_pieces
from app.utils.pgn_variation_path import (
    Path,
    forward_choices,
    is_mainline_path,
    mainline_path_for_ply,
    mainline_rejoin_path,
    node_at_path,
    parent_path,
    remap_path_after_sideline_remove,
)
from app.controllers.board_controller import BoardController
from app.services.opening_service import OpeningService
from app.services.logging_service import LoggingService
from app.services.pgn_service import PgnService
from app.services.pgn_variation_tree_service import (
    VariationTreeError,
    insert_san_prefix,
    remove_variation_at_path as delete_sideline_at_path,
)


def _normalize_pgn_comment_text(text: str) -> str:
    """Collapse whitespace for safe PGN comment storage."""
    return " ".join((text or "").replace("\r\n", " ").replace("\n", " ").split())


STANDARD_STARTING_FEN = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1"


def starting_fen_from_pgn(pgn: Optional[str]) -> str:
    """Return the starting FEN from PGN headers, or the standard start position.

    Uses header-only parsing so material widgets can initialize without reading movetext.
    """
    if not pgn:
        return STANDARD_STARTING_FEN
    try:
        headers = chess.pgn.read_headers(io.StringIO(pgn))
    except Exception:
        return STANDARD_STARTING_FEN
    if headers and headers.get("SetUp") == "1" and headers.get("FEN"):
        return str(headers.get("FEN"))
    return STANDARD_STARTING_FEN


_NON_STANDARD_INLINE_TAG_RE = re.compile(r"\[%[^\]]+\]")
_VARIATION_ARROW_IN_COMMENT_RE = re.compile(r"\(\s*->\s*[^)]+\)")
# Machine clock tags. ``\b`` keeps names such as ``[%clock]`` out of the match.
_CLOCK_TIME_TAG_RE = re.compile(r"\[%\s*(?:clk|emt)\b[^\]]*\]", re.IGNORECASE)


def _pgn_child_node_raw_comment(node: chess.pgn.ChildNode) -> str:
    """Full brace text for one half-move: pre-move + post-move comment from the parsed tree.

    python-chess 1.x uses ``ChildNode.comment`` (str) and ``starting_comment``; older builds
    used a ``comments`` list. Both are supported so the moves list and edit dialog stay in sync.
    """
    parts: List[str] = []
    sc = (getattr(node, "starting_comment", None) or "").strip()
    if sc:
        parts.append(sc)
    c = (getattr(node, "comment", None) or "").strip()
    if c:
        parts.append(c)
    if not parts:
        legacy = getattr(node, "comments", None)
        if legacy:
            parts.extend(str(p).strip() for p in legacy if str(p).strip())
    return " ".join(parts)


def _comment_text_for_moves_list_display(raw: str) -> str:
    """Strip machine-only ``[%...]`` tags (e.g. ``[%clk]``) for the Comment column."""
    if not (raw or "").strip():
        return ""
    t = raw.strip()
    if (t.startswith("'") and t.endswith("'")) or (t.startswith('"') and t.endswith('"')):
        t = t[1:-1].strip()
    t = _NON_STANDARD_INLINE_TAG_RE.sub("", t)
    t = _VARIATION_ARROW_IN_COMMENT_RE.sub("", t)
    t = re.sub(r"\s+", " ", t).strip().strip(";").strip()
    return t


def _clock_time_tags(raw: str) -> List[str]:
    """Return ``[%clk]`` and ``[%emt]`` tags from a comment, in their original order."""
    return [match.group(0) for match in _CLOCK_TIME_TAG_RE.finditer(raw or "")]


def _comment_text_for_edit(raw: str) -> str:
    """Human comment text for the edit dialog, without clock-time tags.

    PGN export may wrap long ``{ ... }`` comments across lines at the configured width; those
    newlines are not meaningful for editing. Collapse whitespace the same way as when applying
    from the dialog (``_normalize_pgn_comment_text``) so reopen shows one line per field.
    """
    return _normalize_pgn_comment_text(_CLOCK_TIME_TAG_RE.sub(" ", raw or ""))


def _comment_with_preserved_clock_tags(original_raw: str, edited: str) -> str:
    """Keep the original clock tags and drop any clock tags typed into the edited text."""
    body = _comment_text_for_edit(edited)
    tags = _clock_time_tags(original_raw)
    if not tags:
        return body
    preserved = " ".join(tags)
    if body:
        return f"{body} {preserved}"
    return preserved


def _set_pgn_child_node_comment(node: chess.pgn.ChildNode, text: str) -> None:
    norm = _normalize_pgn_comment_text(text)
    node.comment = norm
    node.starting_comment = ""
    legacy = getattr(node, "comments", None)
    if isinstance(legacy, list):
        legacy.clear()
        if norm:
            legacy.append(norm)


def _mainline_white_child_for_row(
    chess_game: chess.pgn.Game, row_index: int
) -> Optional[Tuple[chess.pgn.ChildNode, bool]]:
    """Locate the main-line child node after White's move for the given row (0-based full-move index).

    Returns:
        (node_after_white_move, has_black_reply) or None if row is out of range.
    """
    node: chess.pgn.GameNode = chess_game
    move_number = 0
    while node.variations:
        next_node = node.variation(0)
        board_before = node.board()
        if board_before.turn == chess.WHITE:
            move_number += 1
            if move_number - 1 == row_index:
                has_black = bool(next_node.variations)
                return (next_node, has_black)
        node = next_node
    return None


@dataclass
class GameInfo:
    """Processed game information for display."""
    white_name: str
    black_name: str
    white_elo: int
    black_elo: int
    result: str
    eco: str
    opening_name: str
    opening_fen: Optional[str] = None


class GameController:
    """Controller for managing active game operations.
    
    This controller orchestrates game-related operations and manages
    the game model.
    """
    
    def __init__(self, config: Dict[str, Any], board_controller: BoardController) -> None:
        """Initialize the game controller.
        
        Args:
            config: Configuration dictionary.
            board_controller: BoardController instance for updating board position.
        """
        self.config = config
        self.board_controller = board_controller
        
        # Initialize opening service
        self.opening_service = OpeningService.get_instance(config)
        self.opening_service.load()
        
        # Get opening repeat indicator from config
        self.opening_repeat_indicator = config.get('resources', {}).get('opening_repeat_indicator', '*')
        
        # Initialize game model
        self.game_model = GameModel()
        self._navigate_variations_enabled: bool = True
        # After reaching the end of a sideline, the first Right is a no-op that
        # arms rejoining; the next Right jumps to the mainline move at the fork.
        self._rejoin_mainline_armed: bool = False

    def _clear_rejoin_mainline_arm(self) -> None:
        self._rejoin_mainline_armed = False

    def set_navigate_variations_enabled(self, enabled: bool) -> None:
        """Enable/disable keyboard/path navigation into PGN variations."""
        self._navigate_variations_enabled = bool(enabled)
        if not self._navigate_variations_enabled and not is_mainline_path(
            self.game_model.get_active_path()
        ):
            self.return_to_mainline_ancestor()
        if not self._navigate_variations_enabled:
            self._clear_rejoin_mainline_arm()

    def is_navigate_variations_enabled(self) -> bool:
        return self._navigate_variations_enabled

    def get_game_model(self) -> GameModel:
        """Get the game model.
        
        Returns:
            The GameModel instance for observing active game state.
        """
        return self.game_model

    def set_active_game(self, game: GameData) -> None:
        """Set a game as active and load its starting position to the board.
        
        Args:
            game: GameData instance to set as active.
        """
        # Set the active game in the model
        self.game_model.set_active_game(game)
        self._clear_rejoin_mainline_arm()
        
        # Reset active move to starting position
        self.game_model.set_active_move_ply(0)
        
        # Check if game has stored analysis data and set flag accordingly
        # Only set flag if data loads successfully (checksum validates)
        from app.services.analysis_data_storage_service import AnalysisDataStorageService
        try:
            stored_moves = AnalysisDataStorageService.load_analysis_data(game)
            if stored_moves is not None:
                # Game has stored analysis data that loaded successfully (checksum validated)
                # Set flag to enable game summary
                self.game_model.set_is_game_analyzed(True)
        except ValueError as e:
            # Decompression error - show warning message
            from app.services.progress_service import ProgressService
            progress_service = ProgressService.get_instance()
            progress_service.set_status("Warning: Analysis data could not be restored (corrupted or invalid)")
        
        # Load the game's starting position to the board
        self._load_game_to_board(game)
    
    def refresh_active_game_analysis_state(self, moves_list_model: Optional[MovesListModel] = None) -> None:
        """Refresh the active game's analysis state after bulk analysis or external storage update.
        
        If the active game now has analysis data in storage, loads it into the moves list
        and sets is_game_analyzed so the Game Summary tab becomes available.
        
        Args:
            moves_list_model: Optional MovesListModel to populate with loaded analysis.
                             If None, only the is_game_analyzed flag is updated.
        """
        active_game = self.game_model.active_game
        if active_game is None:
            return
        from app.services.analysis_data_storage_service import AnalysisDataStorageService
        if not AnalysisDataStorageService.has_analysis_data(active_game):
            return
        try:
            stored_moves = AnalysisDataStorageService.load_analysis_data(active_game)
        except ValueError:
            return
        if not stored_moves:
            return
        if moves_list_model is not None:
            current_ply = self.game_model.get_active_move_ply()
            merged_moves = self.extract_moves_from_game(active_game)
            moves_list_model.clear()
            for move in merged_moves:
                moves_list_model.add_move(move)
            moves_list_model.set_active_move_ply(current_ply)
        self.game_model.set_is_game_analyzed(True)
    
    def _load_game_to_board(self, game: GameData) -> None:
        """Load a game's starting position to the board.
        
        Args:
            game: GameData instance containing the game to load.
        """
        try:
            # Parse the PGN to get the game
            pgn_io = io.StringIO(game.pgn)
            chess_game = chess.pgn.read_game(pgn_io)
            
            if chess_game is None:
                # Invalid PGN, reset to starting position
                self.board_controller.reset_board()
                return
            
            # Get the starting position from the game
            # If there's a FEN header, use it; otherwise use standard starting position
            headers = chess_game.headers
            
            # Check for FEN header (SetUp "1" indicates custom position)
            if headers.get("SetUp") == "1" and "FEN" in headers:
                fen = headers.get("FEN")
                # Load the custom starting position
                self.board_controller.set_fen_with_validation(fen)
            else:
                # Standard starting position - reset the board
                self.board_controller.reset_board()
            
        except Exception:
            # If parsing fails, reset to starting position
            self.board_controller.reset_board()
    
    def clear_active_game(self) -> None:
        """Clear the active game."""
        self.game_model.clear_active_game()
        self._clear_rejoin_mainline_arm()
        # Active move is already reset in clear_active_game()
    
    def navigate_to_next_move(self) -> bool:
        """Navigate one ply forward along the active path (mainline when disabled).
        
        At the end of a sideline, the first call arms a rejoin (no movement); the
        next call jumps to the mainline move at the divergence point.
        
        Returns:
            True if navigation was successful, False if already at last move or no game.
        """
        game = self.game_model.active_game
        if game is None:
            return False
        
        try:
            chess_game = self._parse_active_chess_game()
            if chess_game is None:
                return False

            path = self.game_model.get_active_path()
            if not self._navigate_variations_enabled:
                path = mainline_path_for_ply(self.game_model.get_active_move_ply())

            choices = forward_choices(chess_game, path)
            if choices:
                self._clear_rejoin_mainline_arm()
                if self._navigate_variations_enabled and len(choices) > 1:
                    # Caller (PGN view) should show the branch overlay instead of auto-advancing.
                    return False
                return self.navigate_to_path(choices[0][0])

            # End of the current line.
            if self._navigate_variations_enabled and not is_mainline_path(path):
                if not self._rejoin_mainline_armed:
                    self._rejoin_mainline_armed = True
                    return False
                self._clear_rejoin_mainline_arm()
                rejoin = mainline_rejoin_path(path)
                if rejoin is None or node_at_path(chess_game, rejoin) is None:
                    return False
                return self.navigate_to_path(rejoin)

            self._clear_rejoin_mainline_arm()
            return False
            
        except Exception:
            return False

    def get_forward_branch_choices(self) -> List[Tuple[Path, str]]:
        """Return forward move choices from the active path (empty if none / disabled)."""
        if not self._navigate_variations_enabled:
            return []
        chess_game = self._parse_active_chess_game()
        if chess_game is None:
            return []
        return forward_choices(chess_game, self.game_model.get_active_path())
    
    def navigate_to_previous_move(self) -> bool:
        """Navigate one ply backward along the active path.
        
        Returns:
            True if navigation was successful, False if already at first move or no game.
        """
        game = self.game_model.active_game
        if game is None:
            return False
        
        try:
            chess_game = self._parse_active_chess_game()
            if chess_game is None:
                return False

            path = self.game_model.get_active_path()
            if not self._navigate_variations_enabled:
                path = mainline_path_for_ply(self.game_model.get_active_move_ply())

            if not path:
                return False

            self._clear_rejoin_mainline_arm()
            return self.navigate_to_path(parent_path(path))
            
        except Exception:
            return False

    def navigate_to_start(self) -> bool:
        """Navigate to the starting position of the active game (mainline ply 0)."""
        self._clear_rejoin_mainline_arm()
        return self.navigate_to_ply(0)

    def navigate_to_first_move(self) -> bool:
        """Navigate to after the first mainline move (ply 1), if present."""
        self._clear_rejoin_mainline_arm()
        return self.navigate_to_ply(1)

    def navigate_to_end(self) -> bool:
        """Navigate to the last mainline ply of the active game."""
        game = self.game_model.active_game
        if game is None:
            return False
        try:
            chess_game = self._parse_active_chess_game()
            if chess_game is None:
                return False
            last_ply = sum(1 for _ in chess_game.mainline_moves())
            self._clear_rejoin_mainline_arm()
            return self.navigate_to_ply(last_ply)
        except Exception:
            return False

    def navigate_to_next_assessment(
        self,
        moveslist_model: MovesListModel,
        labels: frozenset[str] | set[str],
    ) -> bool:
        """Jump to the next mainline ply with an assessment in ``labels``.

        Requires analyzed move assessments on ``moveslist_model``. No wrap.
        """
        if self.game_model.active_game is None:
            return False
        next_ply = moveslist_model.find_next_ply_with_assessment(
            self.game_model.get_active_move_ply(),
            labels,
        )
        if next_ply is None:
            return False
        self._clear_rejoin_mainline_arm()
        return self.navigate_to_ply(next_ply)
    
    def navigate_to_ply(self, ply_index: int) -> bool:
        """Navigate to a specific mainline ply index in the active game.
        
        Args:
            ply_index: Ply index (0 = starting position, 1 = after first move, etc.).
            
        Returns:
            True if navigation was successful, False if no game or invalid ply.
        """
        return self.navigate_to_path(mainline_path_for_ply(ply_index))

    def navigate_to_path(self, path: Sequence[int]) -> bool:
        """Navigate to a variation path and update the board."""
        game = self.game_model.active_game
        if game is None:
            return False
        try:
            chess_game = self._parse_active_chess_game()
            if chess_game is None:
                return False
            target = tuple(int(i) for i in path)
            if node_at_path(chess_game, target) is None:
                return False
            if not self._navigate_variations_enabled and not is_mainline_path(target):
                return False
            if target != self.game_model.get_active_path():
                self._clear_rejoin_mainline_arm()
            self.game_model.set_active_path(target)
            self._update_board_to_path(chess_game, target)
            return True
        except Exception:
            return False

    def return_to_mainline_ancestor(self) -> bool:
        """Snap back to the mainline ancestor of the current path (or stay if already there)."""
        path = self.game_model.get_active_path()
        if is_mainline_path(path):
            return self.navigate_to_path(path)
        ancestor = mainline_path_for_ply(self.game_model.get_active_move_ply())
        return self.navigate_to_path(ancestor)

    def _parse_active_chess_game(self) -> Optional[chess.pgn.Game]:
        game = self.game_model.active_game
        if game is None or not game.pgn:
            return None
        try:
            return chess.pgn.read_game(io.StringIO(game.pgn))
        except Exception:
            return None

    def get_move_notation_to_ply_map(self) -> Dict[str, int]:
        """Build a map of move notation string -> ply index for the active game (for move linking).
        Notation format: '1.e4' for white, '13...Rb7' for black (no space after number/dots).
        """
        result: Dict[str, int] = {}
        game = self.game_model.active_game
        if not game or not game.pgn:
            return result
        try:
            pgn_io = io.StringIO(game.pgn)
            parsed = chess.pgn.read_game(pgn_io)
            if not parsed:
                return result
            board = parsed.board()
            ply = 0
            for move in parsed.mainline_moves():
                is_white = board.turn == chess.WHITE
                move_number = board.fullmove_number
                san = board.san(move)
                ply += 1
                notation = f"{move_number}.{san}" if is_white else f"{move_number}...{san}"
                result[notation] = ply
                # Also allow with space after dot(s) for matching in text
                notation_spaced = f"{move_number}. {san}" if is_white else f"{move_number}... {san}"
                result[notation_spaced] = ply
                board.push(move)
        except Exception:
            pass
        return result

    def validate_and_clamp_active_move_ply(self) -> bool:
        """Validate and clamp the active path to the current game tree.
        
        This should be called after the PGN is permanently modified to ensure
        the active path is still valid. If it's out of bounds, it will be
        clamped toward the longest valid prefix / mainline end.
        
        Returns:
            True if validation/clamping was successful, False if no game or parsing failed.
        """
        game = self.game_model.active_game
        if game is None:
            return False
        
        try:
            chess_game = self._parse_active_chess_game()
            if chess_game is None:
                return False

            path = self.game_model.get_active_path()
            if not self._navigate_variations_enabled:
                path = mainline_path_for_ply(self.game_model.get_active_move_ply())

            # Shrink path until valid.
            while path and node_at_path(chess_game, path) is None:
                path = parent_path(path)

            if not self._navigate_variations_enabled:
                # Stay on mainline end if needed.
                total = 0
                node = chess_game
                while node.variations:
                    node = node.variation(0)
                    total += 1
                ply = min(len(path), total)
                path = mainline_path_for_ply(ply)

            self.game_model.set_active_path(path)
            self._update_board_to_path(chess_game, path)
            return True
            
        except Exception:
            return False
    
    def _update_board_to_ply(self, chess_game: chess.pgn.Game, ply_index: int) -> None:
        """Update board position to a mainline ply index."""
        self._update_board_to_path(chess_game, mainline_path_for_ply(ply_index))

    def _update_board_to_path(self, chess_game: chess.pgn.Game, path: Sequence[int]) -> None:
        """Update board position to a variation path."""
        try:
            target = tuple(int(i) for i in path)
            if not target:
                headers = chess_game.headers
                if headers.get("SetUp") == "1" and "FEN" in headers:
                    fen = headers.get("FEN")
                    self.board_controller.set_fen_with_validation(fen, last_move=None)
                else:
                    self.board_controller.reset_board()
                return

            node: chess.pgn.GameNode = chess_game
            last_move = None
            for idx in target:
                if idx < 0 or idx >= len(node.variations):
                    break
                move_played = node.variation(idx).move
                node = node.variation(idx)
                last_move = move_played

            fen = node.board().fen()
            self.board_controller.set_fen_with_validation(fen, last_move=last_move)
        except Exception:
            self.board_controller.reset_board()
    
    def _navigate_to_ply_in_game(self, chess_game: chess.pgn.Game, ply_index: int) -> Optional[chess.pgn.GameNode]:
        """Navigate to a specific mainline ply index in a chess game.
        
        Args:
            chess_game: The parsed chess game.
            ply_index: Ply index (0 = starting position, 1 = after first move, etc.).
            
        Returns:
            The game node at the specified ply index, or None if invalid.
        """
        return node_at_path(chess_game, mainline_path_for_ply(ply_index))
    
    def _parse_move_from_san_at_position(self, board: chess.Board, san_string: str) -> Optional[chess.Move]:
        """Parse a move from SAN notation at a specific board position.
        
        Args:
            board: The chess board at the position to parse from.
            san_string: Move in SAN notation (e.g., "e4", "Nf3").
            
        Returns:
            The parsed Move object, or None if invalid.
        """
        if not san_string or not san_string.strip():
            return None
        
        try:
            return board.parse_san(san_string.strip())
        except (ValueError, chess.InvalidMoveError):
            return None
    
    def _is_white_turn_at_ply(self, ply_index: int) -> bool:
        """Determine if it's White's turn at a specific ply index.
        
        Args:
            ply_index: Ply index (0 = starting position, 1 = after first move, etc.).
            
        Returns:
            True if it's White's turn, False if Black's turn.
        """
        # If ply_index is odd (1, 3, 5...), it's after a white move, so white is to move next
        # If ply_index is even (2, 4, 6...), it's after a black move, so black is to move next
        return (ply_index % 2 == 1)
    
    def _calculate_row_from_ply(self, ply_index: int) -> int:
        """Calculate the movelist row index from a ply index.
        
        Args:
            ply_index: Ply index (0 = starting position, 1 = after first move, etc.).
            
        Returns:
            Row index in the movelist (0-based).
        """
        # ply_index 1 -> row 0 (after white's first move)
        # ply_index 2 -> row 0 (after black's first move)
        # ply_index 3 -> row 1 (after white's second move)
        # ply_index 4 -> row 1 (after black's second move)
        return (ply_index - 1) // 2
    
    def update_best_alternative_move(self, ply_index: int, moveslist_model) -> None:
        """Update best alternative move from movelist based on current position.
        
        This method calculates the best alternative move for the current position
        by looking up the move data in the movelist and parsing the best move
        from the position before the current move.
        
        Args:
            ply_index: Ply index of the current position (0 = starting position).
            moveslist_model: MovesListModel instance containing move data.
        """
        board_model = self.board_controller.get_board_model()

        # Analysis best-alternatives are mainline-only; omit the arrow on sidelines.
        if not is_mainline_path(self.game_model.get_active_path()):
            board_model.set_best_alternative_move(None)
            return
        
        # If at starting position (ply_index = 0), clear the best alternative move
        if ply_index == 0:
            board_model.set_best_alternative_move(None)
            return
        
        # Calculate row index in movelist
        row = self._calculate_row_from_ply(ply_index)
        
        # Validate row index
        if row < 0 or row >= moveslist_model.rowCount():
            board_model.set_best_alternative_move(None)
            return
        
        # Get move data for this row
        move_data = moveslist_model.get_move(row)
        if not move_data:
            board_model.set_best_alternative_move(None)
            return
        
        # Determine whose turn it is and get the appropriate best move
        is_white_turn = self._is_white_turn_at_ply(ply_index)
        best_move_san = move_data.best_white if is_white_turn else move_data.best_black
        
        # If no best move is available, clear it
        if not best_move_san or not best_move_san.strip():
            board_model.set_best_alternative_move(None)
            return
        
        # Get the active game
        active_game = self.game_model.active_game
        if not active_game:
            board_model.set_best_alternative_move(None)
            return
        
        # Parse the game to get the position before the move
        try:
            pgn_io = io.StringIO(active_game.pgn)
            chess_game = chess.pgn.read_game(pgn_io)
            
            if not chess_game:
                board_model.set_best_alternative_move(None)
                return
            
            # Navigate to the position BEFORE the move (ply_index - 1)
            # This is the position from which the best alternative move should be parsed
            node_before = self._navigate_to_ply_in_game(chess_game, ply_index - 1)
            if node_before is None:
                board_model.set_best_alternative_move(None)
                return
            
            # Get the board position before the move
            board_before = node_before.board()
            
            # Parse the best move from the position before the move
            best_move = self._parse_move_from_san_at_position(board_before, best_move_san)
            if best_move is None:
                board_model.set_best_alternative_move(None)
                return
            
            # Set the best alternative move
            board_model.set_best_alternative_move(best_move)
            
        except Exception:
            # If parsing fails, clear the best alternative move
            board_model.set_best_alternative_move(None)
    
    def check_best_alternative_move_matches_played(self, last_move: Optional[chess.Move]) -> None:
        """Check if best alternative move matches the played move and clear if it does.
        
        This is called after the board position is updated, so we can properly compare
        the best alternative move with the played move.
        
        Args:
            last_move: The last move that was played, or None.
        """
        board_model = self.board_controller.get_board_model()
        best_alternative_move = board_model.best_alternative_move
        
        # If there's no best alternative move, nothing to check
        if best_alternative_move is None:
            return
        
        # If there's no last move, keep the best alternative move
        if last_move is None:
            return
        
        # Compare moves - if they match, clear the best alternative move
        # Both moves should be from the same position (before the move), so they're comparable
        if best_alternative_move == last_move:
            board_model.set_best_alternative_move(None)
    
    def format_active_game_status_message(self, game: GameData) -> str:
        """Format status message for when a game becomes active.
        
        Args:
            game: GameData instance that became active.
            
        Returns:
            Formatted status message string.
        """
        white = game.white if game.white else "Unknown"
        black = game.black if game.black else "Unknown"
        return f"Active game: {white} vs {black}"
    
    def get_game_info(self, game: Optional[GameData]) -> Optional[GameInfo]:
        """Extract processed game information from GameData.
        
        This method extracts and processes game information including player names,
        ELOs, ECO codes, and opening names. It handles default values and extracts
        additional data from PGN headers when necessary.
        
        Args:
            game: GameData instance to process, or None to get default values.
            
        Returns:
            GameInfo instance with processed game information, or None if game is None.
        """
        # Default values
        DEFAULT_WHITE_NAME = "White"
        DEFAULT_BLACK_NAME = "Black"
        DEFAULT_WHITE_ELO = 1500
        DEFAULT_BLACK_ELO = 1500
        DEFAULT_RESULT = "*"
        DEFAULT_ECO = "A00"
        DEFAULT_OPENING_NAME = "Unknown Opening"
        
        if game is None:
            return GameInfo(
                white_name=DEFAULT_WHITE_NAME,
                black_name=DEFAULT_BLACK_NAME,
                white_elo=DEFAULT_WHITE_ELO,
                black_elo=DEFAULT_BLACK_ELO,
                result=DEFAULT_RESULT,
                eco=DEFAULT_ECO,
                opening_name=DEFAULT_OPENING_NAME
            )
        
        # Use GameData fields as base (these are already extracted from PGN)
        white_name = game.white if game.white else DEFAULT_WHITE_NAME
        black_name = game.black if game.black else DEFAULT_BLACK_NAME
        result = game.result if game.result else DEFAULT_RESULT
        eco = game.eco if game.eco else DEFAULT_ECO
        
        # Try to extract ELOs from PGN headers (not stored in GameData currently)
        white_elo = DEFAULT_WHITE_ELO
        black_elo = DEFAULT_BLACK_ELO
        
        try:
            # Parse PGN to extract ELO headers
            pgn_io = io.StringIO(game.pgn)
            chess_game = chess.pgn.read_game(pgn_io)
            
            if chess_game:
                headers = chess_game.headers
                
                # Extract ELOs from headers
                white_elo_str = headers.get("WhiteElo", "")
                black_elo_str = headers.get("BlackElo", "")
                
                try:
                    if white_elo_str and white_elo_str.isdigit():
                        white_elo = int(white_elo_str)
                except (ValueError, AttributeError):
                    pass
                
                try:
                    if black_elo_str and black_elo_str.isdigit():
                        black_elo = int(black_elo_str)
                except (ValueError, AttributeError):
                    pass
        except Exception:
            # On any error, use defaults
            pass
        
        # Game-level opening: same OpeningService rule as bulk ECO update / bulk analysis.
        opening_name = DEFAULT_OPENING_NAME
        opening_fen: Optional[str] = None
        if game and game.pgn:
            last_hit = self.opening_service.last_named_opening_for_pgn(game.pgn)
            if last_hit:
                last_opening, opening_fen = last_hit
                eco = last_opening.eco
                opening_name = last_opening.name
        
        return GameInfo(
            white_name=white_name,
            black_name=black_name,
            white_elo=white_elo,
            black_elo=black_elo,
            result=result,
            eco=eco,
            opening_name=opening_name,
            opening_fen=opening_fen,
        )
    
    def extract_moves_from_game(self, game: Optional[GameData]) -> List[MoveData]:
        """Extract moves from PGN main line; merge engine fields from CARAAnalysisData when present.
        
        Move text, comments, ECO/opening, material, and FEN always come from PGN parsing.
        Eval/CPL/assessment/best-move/depth fields are overlaid from the analysis tag when valid.
        """
        if game is None:
            return []

        base_moves = self._extract_moves_from_pgn_only(game)

        from app.services.analysis_data_storage_service import (
            AnalysisDataStorageService,
            merge_cara_analysis_overlay_onto_base,
        )

        stored_moves: Optional[List[MoveData]] = None
        try:
            stored_moves = AnalysisDataStorageService.load_analysis_data(game)
        except ValueError:
            from app.services.progress_service import ProgressService
            ProgressService.get_instance().set_status(
                "Warning: Analysis data could not be restored (corrupted or invalid)"
            )
            stored_moves = None

        if base_moves and stored_moves:
            merge_cara_analysis_overlay_onto_base(base_moves, stored_moves)

        return base_moves

    def read_mainline_move_comments(
        self, game: GameData, row_index: int
    ) -> Optional[Tuple[str, str, bool]]:
        """Read comments on the main line after White's and Black's half-moves for one row.

        Args:
            game: Active game (PGN source).
            row_index: 0-based full-move row (same as moves list row).

        Returns:
            (white_comment, black_comment, has_black_half_move) or None if unavailable.
        """
        if row_index < 0 or not game or not (game.pgn or "").strip():
            return None
        try:
            chess_game = chess.pgn.read_game(io.StringIO(game.pgn))
            if chess_game is None:
                return None
            loc = _mainline_white_child_for_row(chess_game, row_index)
            if loc is None:
                return None
            wnode, has_black = loc
            white_c = _comment_text_for_edit(_pgn_child_node_raw_comment(wnode))
            black_c = ""
            if has_black:
                black_c = _comment_text_for_edit(
                    _pgn_child_node_raw_comment(wnode.variation(0))
                )
            return (white_c, black_c, has_black)
        except Exception as e:
            LoggingService.get_instance().error(
                f"read_mainline_move_comments: {e}", exc_info=e
            )
            return None

    def apply_mainline_move_comments(
        self, game: GameData, row_index: int, white_comment: str, black_comment: str
    ) -> Tuple[bool, str]:
        """Set main-line comments for one row; rewrite ``game.pgn`` and refresh CARAAnalysisData if present.

        Black's comment is applied only when a black half-move exists on the main line.
        """
        if row_index < 0 or not game or not (game.pgn or "").strip():
            return False, "No PGN to edit."
        try:
            chess_game = chess.pgn.read_game(io.StringIO(game.pgn))
            if chess_game is None:
                return False, "Could not parse PGN."
            loc = _mainline_white_child_for_row(chess_game, row_index)
            if loc is None:
                return False, "Move row is out of range."
            wnode, has_black = loc
            _set_pgn_child_node_comment(
                wnode,
                _comment_with_preserved_clock_tags(
                    _pgn_child_node_raw_comment(wnode), white_comment
                ),
            )
            if has_black:
                black_node = wnode.variation(0)
                _set_pgn_child_node_comment(
                    black_node,
                    _comment_with_preserved_clock_tags(
                        _pgn_child_node_raw_comment(black_node), black_comment
                    ),
                )
            game.pgn = PgnService.export_game_to_pgn(chess_game)

            from app.services.analysis_data_storage_service import AnalysisDataStorageService

            if AnalysisDataStorageService.has_analysis_data(game):
                moves = self.extract_moves_from_game(game)
                if moves:
                    AnalysisDataStorageService.store_analysis_data(
                        game, moves, self.config
                    )
            return True, ""
        except Exception as e:
            LoggingService.get_instance().error(
                f"apply_mainline_move_comments: {e}", exc_info=e
            )
            return False, str(e) if str(e) else "Failed to update comments."

    def read_comment_at_path(
        self, game: GameData, path: Sequence[int]
    ) -> Optional[Tuple[str, str, int, bool]]:
        """Read the comment on the half-move at ``path``.

        Returns ``(comment, san, move_number, is_white)`` or ``None``.
        """
        if not path or not game or not (game.pgn or "").strip():
            return None
        try:
            chess_game = chess.pgn.read_game(io.StringIO(game.pgn))
            if chess_game is None:
                return None
            node = node_at_path(chess_game, path)
            if node is None or not isinstance(node, chess.pgn.ChildNode):
                return None
            board_before = node.parent.board()
            san = board_before.san(node.move)
            is_white = board_before.turn == chess.WHITE
            move_number = int(board_before.fullmove_number)
            comment = _comment_text_for_edit(_pgn_child_node_raw_comment(node))
            return (comment, san, move_number, is_white)
        except Exception as e:
            LoggingService.get_instance().error(
                f"read_comment_at_path: {e}", exc_info=e
            )
            return None

    def apply_comment_at_path(
        self, game: GameData, path: Sequence[int], text: str
    ) -> Tuple[bool, str]:
        """Set the comment on the half-move at ``path`` and rewrite ``game.pgn``."""
        if not path or not game or not (game.pgn or "").strip():
            return False, "No PGN to edit."
        try:
            chess_game = chess.pgn.read_game(io.StringIO(game.pgn))
            if chess_game is None:
                return False, "Could not parse PGN."
            node = node_at_path(chess_game, path)
            if node is None or not isinstance(node, chess.pgn.ChildNode):
                return False, "Current position is not in the game."
            _set_pgn_child_node_comment(
                node,
                _comment_with_preserved_clock_tags(
                    _pgn_child_node_raw_comment(node), text
                ),
            )
            game.pgn = PgnService.export_game_to_pgn(chess_game)
            return True, ""
        except Exception as e:
            LoggingService.get_instance().error(
                f"apply_comment_at_path: {e}", exc_info=e
            )
            return False, str(e) if str(e) else "Failed to update comment."

    def add_variation_from_sans(
        self, game: GameData, path: Sequence[int], tokens: Sequence[str]
    ) -> Tuple[bool, str, int]:
        """Merge SAN/UCI tokens into the PGN tree at ``path``.

        Follows existing children; appends only the unmatched tail. Rewrites
        ``game.pgn`` only when at least one move is added. Returns
        ``(ok, error_message, added_count)``.
        """
        if not game or not (game.pgn or "").strip():
            return False, "No PGN to edit.", 0
        if not tokens:
            return False, "No moves to add.", 0
        try:
            chess_game = chess.pgn.read_game(io.StringIO(game.pgn))
            if chess_game is None:
                return False, "Could not parse PGN.", 0

            result = insert_san_prefix(chess_game, path, tokens)
            if result.added == 0:
                return True, "", 0
            game.pgn = PgnService.export_game_to_pgn(chess_game)
            plies = 0
            node: chess.pgn.GameNode = chess_game
            while node.variations:
                node = node.variation(0)
                plies += 1
            game.moves = (plies + 1) // 2
            return True, "", result.added
        except VariationTreeError as e:
            return False, str(e), 0
        except Exception as e:
            LoggingService.get_instance().error(
                f"add_variation_from_sans: {e}", exc_info=e
            )
            return False, str(e) if str(e) else "Failed to add variation.", 0

    def remove_variation_at_path(self, path: Sequence[int]) -> Tuple[bool, str]:
        """Delete the innermost sideline containing ``path`` from the active game.

        Rewrites ``game.pgn``. If the active path was on the deleted branch it
        snaps to the fork; later sibling indices are remapped. Does not enter
        another line.
        """
        game = self.game_model.active_game
        if not game or not (game.pgn or "").strip():
            return False, "No PGN to edit."
        try:
            chess_game = chess.pgn.read_game(io.StringIO(game.pgn))
            if chess_game is None:
                return False, "Could not parse PGN."
            result = delete_sideline_at_path(chess_game, path)
            game.pgn = PgnService.export_game_to_pgn(chess_game)
            new_active = remap_path_after_sideline_remove(
                self.game_model.get_active_path(),
                result.fork_path,
                result.removed_index,
            )
            if new_active != self.game_model.get_active_path():
                self._clear_rejoin_mainline_arm()
            self.game_model.set_active_path(new_active)
            self._update_board_to_path(chess_game, new_active)
            self.game_model.metadata_updated.emit()
            return True, ""
        except VariationTreeError as e:
            return False, str(e)
        except Exception as e:
            LoggingService.get_instance().error(
                f"remove_variation_at_path: {e}", exc_info=e
            )
            return False, str(e) if str(e) else "Failed to remove variation."

    def _extract_moves_from_pgn_only(self, game: GameData) -> List[MoveData]:
        """Build MoveData rows from game.pgn main line only (no CARAAnalysisData)."""
        moves: List[MoveData] = []
        
        try:
            # Parse the PGN
            pgn_io = io.StringIO(game.pgn)
            chess_game = chess.pgn.read_game(pgn_io)
            
            if chess_game is None:
                return []
            
            # Traverse the game tree to extract moves and map comments
            node = chess_game
            move_number = 0
            current_move_data: Optional[MoveData] = None
            ply_count = 0
            last_known_eco = None  # Track last known ECO (for positions not in database)
            last_known_opening_name = None  # Track last known opening name (for positions not in database)
            previous_row_eco = None  # Track previous full-move row ECO (after black move, or last white if game ended)
            previous_row_opening_name = None  # Track previous full-move row opening name
            pending_row_eco = ""  # Latest known opening for the current row (updated on each ply)
            pending_row_opening_name = ""  # Latest known opening name for the current row (updated on each ply)
            
            # Iterate through the main line variations
            while node.variations:
                # Get the main line variation (first variation)
                next_node = node.variation(0)
                ply_count += 1
                
                raw_comment = _pgn_child_node_raw_comment(next_node)
                node_comment = _comment_text_for_moves_list_display(raw_comment)
                
                # Get the board position after the move (for opening lookup)
                board_after = next_node.board()
                fen_after = board_after.fen()
                
                # Look up opening for this position (after the move)
                eco, opening_name = self.opening_service.get_opening_info(fen_after)
                
                # If we found an opening, update our tracking variables
                if eco:
                    last_known_eco = eco
                if opening_name:
                    last_known_opening_name = opening_name
                
                # Determine the latest known opening at this ply (fallback to last known).
                actual_eco = eco if eco else (last_known_eco if last_known_eco else "")
                actual_opening_name = opening_name if opening_name else (last_known_opening_name if last_known_opening_name else "")
                if actual_eco and actual_opening_name:
                    pending_row_eco = actual_eco
                    pending_row_opening_name = actual_opening_name
                
                # Get the board position before the move
                board_before = node.board()
                
                # Determine if this is white or black move
                is_white_move = board_before.turn == chess.WHITE
                
                # node_comment was already extracted above when we got next_node
                
                # Check whose turn it is (determines if this is white or black move)
                if is_white_move:
                    move_number += 1
                    # White's move - start a new move entry
                    move_san = board_before.san(next_node.move)
                    
                    # Calculate capture and material for white's move
                    # Material should be calculated for BOTH sides after white's move
                    white_capture = get_captured_piece_letter(board_before, next_node.move)
                    white_material = calculate_material_count(board_after, is_white=True)
                    black_material = calculate_material_count(board_after, is_white=False)
                    
                    # Count pieces for both sides after white's move
                    white_pieces = count_pieces(board_after, is_white=True)
                    black_pieces = count_pieces(board_after, is_white=False)
                    
                    # Create move data for this move pair with opening info from position after white's move
                    current_move_data = MoveData(
                        move_number=move_number,
                        white_move=move_san,
                        black_move="",
                        eval_white="",
                        eval_black="",
                        cpl_white="",
                        cpl_black="",
                        cpl_white_2="",
                        cpl_white_3="",
                        cpl_black_2="",
                        cpl_black_3="",
                        assess_white="",
                        assess_black="",
                        best_white="",
                        best_black="",
                        eco="",  # Set when the row is finalized (after black move, or last white move if no reply)
                        opening_name="",
                        comment=node_comment,
                        white_capture=white_capture,
                        black_capture="",
                        white_material=white_material,
                        black_material=black_material,
                        white_queens=white_pieces[chess.QUEEN],
                        white_rooks=white_pieces[chess.ROOK],
                        white_bishops=white_pieces[chess.BISHOP],
                        white_knights=white_pieces[chess.KNIGHT],
                        white_pawns=white_pieces[chess.PAWN],
                        black_queens=black_pieces[chess.QUEEN],
                        black_rooks=black_pieces[chess.ROOK],
                        black_bishops=black_pieces[chess.BISHOP],
                        black_knights=black_pieces[chess.KNIGHT],
                        black_pawns=black_pieces[chess.PAWN],
                        fen_white=board_after.fen(),
                        fen_black=""
                    )
                    moves.append(current_move_data)
                else:
                    # Black's move - update the current move entry
                    if current_move_data is not None:
                        move_san = board_before.san(next_node.move)
                        current_move_data.black_move = move_san
                        
                        # Calculate capture and material for black's move
                        # Material should be calculated for BOTH sides after black's move
                        current_move_data.black_capture = get_captured_piece_letter(board_before, next_node.move)
                        current_move_data.white_material = calculate_material_count(board_after, is_white=True)
                        current_move_data.black_material = calculate_material_count(board_after, is_white=False)
                        
                        # Count pieces for both sides after black's move
                        white_pieces = count_pieces(board_after, is_white=True)
                        black_pieces = count_pieces(board_after, is_white=False)
                        current_move_data.white_queens = white_pieces[chess.QUEEN]
                        current_move_data.white_rooks = white_pieces[chess.ROOK]
                        current_move_data.white_bishops = white_pieces[chess.BISHOP]
                        current_move_data.white_knights = white_pieces[chess.KNIGHT]
                        current_move_data.white_pawns = white_pieces[chess.PAWN]
                        current_move_data.black_queens = black_pieces[chess.QUEEN]
                        current_move_data.black_rooks = black_pieces[chess.ROOK]
                        current_move_data.black_bishops = black_pieces[chess.BISHOP]
                        current_move_data.black_knights = black_pieces[chess.KNIGHT]
                        current_move_data.black_pawns = black_pieces[chess.PAWN]
                        # Capture FEN after black's move
                        current_move_data.fen_black = board_after.fen()
                        
                        # Finalize row opening info based on the latest known opening after the full move.
                        if pending_row_eco and pending_row_opening_name:
                            row_eco = pending_row_eco
                            row_opening_name = pending_row_opening_name
                        else:
                            row_eco = ""
                            row_opening_name = ""

                        if (
                            row_eco
                            and row_opening_name
                            and previous_row_eco
                            and previous_row_opening_name
                            and row_eco == previous_row_eco
                            and row_opening_name == previous_row_opening_name
                        ):
                            current_move_data.eco = self.opening_repeat_indicator
                            current_move_data.opening_name = self.opening_repeat_indicator
                        else:
                            current_move_data.eco = row_eco
                            current_move_data.opening_name = row_opening_name

                        previous_row_eco = row_eco if row_eco else None
                        previous_row_opening_name = row_opening_name if row_opening_name else None
                        
                        # Combine comments if both white and black have comments
                        if current_move_data.comment and node_comment:
                            current_move_data.comment = f"{current_move_data.comment}; {node_comment}"
                        elif node_comment:
                            current_move_data.comment = node_comment
                
                # Move to next node
                node = next_node

            # If the game ends on white's move, finalize the last row's opening based on that last ply.
            if current_move_data is not None and not current_move_data.black_move:
                if pending_row_eco and pending_row_opening_name:
                    row_eco = pending_row_eco
                    row_opening_name = pending_row_opening_name
                else:
                    row_eco = ""
                    row_opening_name = ""

                if (
                    row_eco
                    and row_opening_name
                    and previous_row_eco
                    and previous_row_opening_name
                    and row_eco == previous_row_eco
                    and row_opening_name == previous_row_opening_name
                ):
                    current_move_data.eco = self.opening_repeat_indicator
                    current_move_data.opening_name = self.opening_repeat_indicator
                else:
                    current_move_data.eco = row_eco
                    current_move_data.opening_name = row_opening_name
        
        except Exception as e:
            # On any error, return empty list
            # Log error for debugging
            logging_service = LoggingService.get_instance()
            logging_service.error(f"Error extracting moves from game: {e}", exc_info=e)
            return []
        
        return moves

