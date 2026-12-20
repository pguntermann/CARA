"""Material widget for displaying captured pieces and material difference."""

from PyQt6.QtWidgets import QWidget
from PyQt6.QtGui import QPainter, QColor, QFont, QFontMetrics, QFontDatabase
from PyQt6.QtCore import Qt, QRect
from typing import Dict, Any, Optional, List
from collections import Counter
import chess

from app.models.board_model import BoardModel
from app.utils.material_tracker import PIECE_VALUES, calculate_material_balance
from app.utils.font_utils import resolve_font_family, scale_font_size


def _parse_padding_quad(raw: Any) -> Optional[List[int]]:
    """Parse [top, right, bottom, left] padding from config; ints only."""
    if not isinstance(raw, (list, tuple)) or len(raw) < 4:
        return None
    try:
        return [int(raw[0]), int(raw[1]), int(raw[2]), int(raw[3])]
    except (TypeError, ValueError):
        return None


class MaterialWidget(QWidget):
    """Widget displaying captured pieces and material difference."""
    
    # Mapping from chess piece type to letter symbol
    PIECE_LETTERS = {
        chess.PAWN: 'P',
        chess.ROOK: 'R',
        chess.KNIGHT: 'N',
        chess.BISHOP: 'B',
        chess.QUEEN: 'Q',
        chess.KING: 'K',
    }
    
    def __init__(self, config: Dict[str, Any], board_model: Optional[BoardModel] = None) -> None:
        """Initialize the material widget.
        
        Args:
            config: Configuration dictionary.
            board_model: Optional BoardModel to observe.
        """
        super().__init__()
        self.config = config
        self._board_model: Optional[BoardModel] = None
        self._is_flipped = False
        self._attachment_side = "right"
        self._available_along = 0
        self._horizontal_columns = False
        
        # Track captured pieces (pieces that were on board initially but are now gone)
        self._initial_white_pieces: Dict[int, int] = {}  # {piece_type: count}
        self._initial_black_pieces: Dict[int, int] = {}  # {piece_type: count}
        self._captured_by_white: List[int] = []  # List of piece types captured by white
        self._captured_by_black: List[int] = []  # List of piece types captured by black
        
        self._load_config()
        self._setup_ui()
        
        # Connect to model if provided
        if board_model:
            self.set_board_model(board_model)
    
    def _load_config(self) -> None:
        """Load configuration from config dictionary."""
        board_config = self.config.get("ui", {}).get("panels", {}).get("main", {}).get("board", {})
        material_config = board_config.get("material_widget", {})
        pieces_config = board_config.get("pieces", {})
        
        self.widget_width = material_config.get("width", 120)
        self.widget_height = material_config.get("height", 60)
        # Inner insets for painted text [top, right, bottom, left]. ``padding`` is also the board
        # gap (padding[3]) for chessboard_widget; when those are split, use ``inner_padding`` here.
        inner = _parse_padding_quad(material_config.get("inner_padding"))
        if inner is not None:
            self.padding = inner
        else:
            outer = _parse_padding_quad(material_config.get("padding", [10, 10, 10, 10]))
            if outer is None:
                self.padding = [10, 10, 10, 10]
            elif outer[3] > 18:
                # padding[3] is only the board gap (e.g. scholar); never use it as text inset.
                self.padding = [12, 10, 10, 10]
            else:
                self.padding = outer
        self.background_color = QColor(*material_config.get("background_color", [30, 30, 35]))
        self.border_color = QColor(*material_config.get("border_color", [60, 60, 65]))
        self.border_radius = material_config.get("border_radius", 5)
        font_family_raw = material_config.get("font_family", "Helvetica Neue")
        self.font_family = resolve_font_family(font_family_raw)
        self.font_size = int(scale_font_size(material_config.get("font_size", 10)))
        self.white_text_color = QColor(*material_config.get("white_text_color", [240, 240, 240]))
        self.black_text_color = QColor(*material_config.get("black_text_color", [200, 200, 200]))
        self.difference_text_color = QColor(*material_config.get("difference_text_color", [255, 255, 100]))
        self.separator_color = QColor(*material_config.get("separator_color", [100, 100, 105]))
        self.section_spacing = max(0, int(material_config.get("section_spacing", 10)))
        self.text_spacing = max(0, int(material_config.get("text_spacing", 6)))
        self.horizontal_item_spacing = max(0, int(material_config.get("horizontal_item_spacing", 6)))
        self.horizontal_separator_gap = max(0, int(material_config.get("horizontal_separator_gap", 10)))
        self.horizontal_row_spacing = max(0, int(material_config.get("horizontal_row_spacing", 6)))
        
        required_height = self._minimum_widget_height_for_layout()
        self.widget_height = max(self.widget_height, required_height)
        self._vertical_width = int(self.widget_width)
        self._vertical_height = int(self.widget_height)
        self.setFixedSize(self.widget_width, self.widget_height)

    def _minimum_widget_height_for_layout(self) -> int:
        """Minimum height so paintEvent's vertical stack fits; mirrors paintEvent spacing exactly."""
        spacing = self.section_spacing
        text_spacing = self.text_spacing
        rows_per_side = 2
        spacing_unit = spacing // 2
        separator_thickness = 1
        font = QFont(self.font_family, self.font_size)
        fm = QFontMetrics(font)
        line_height = fm.height()
        fixed_side_height = rows_per_side * line_height + (rows_per_side - 1) * text_spacing
        score_line_height = fm.height()
        content_height = (
            2 * fixed_side_height
            + 4 * spacing_unit
            + 2 * separator_thickness
            + score_line_height
        )
        return self.padding[0] + content_height + self.padding[2]
    
    
    def _setup_ui(self) -> None:
        """Setup the widget UI."""
        self.setMinimumSize(self.widget_width, self.widget_height)
        self.setMaximumSize(self.widget_width, self.widget_height)
    
    def set_attachment_side(self, side: str, available_width: Optional[int] = None) -> None:
        """Use a compact row on the top or bottom, and the stacked layout on the sides."""
        side_key = str(side).strip().lower()
        if side_key not in ("left", "right", "top", "bottom"):
            side_key = "right"
        along = self._available_along if available_width is None else max(0, int(available_width))
        if (
            side_key == self._attachment_side
            and along == self._available_along
            and self._size_matches_attachment()
        ):
            return
        self._attachment_side = side_key
        self._available_along = along
        self._apply_attachment_size()
        self.update()

    def _horizontal_attachment(self) -> bool:
        return self._attachment_side in ("top", "bottom")

    def _size_matches_attachment(self) -> bool:
        if self._horizontal_attachment():
            width, height = self._horizontal_size()
            return self.width() == width and self.height() == height
        return self.width() == self._vertical_width and self.height() == self._vertical_height

    def _apply_attachment_size(self) -> None:
        self.setMinimumSize(0, 0)
        self.setMaximumSize(16777215, 16777215)
        if self._horizontal_attachment():
            width, height = self._horizontal_size()
            self.widget_width = width
            self.widget_height = height
        else:
            self.widget_width = self._vertical_width
            self.widget_height = self._vertical_height
        self.setFixedSize(self.widget_width, self.widget_height)

    def _piece_slot_width(self, fm: QFontMetrics, piece_type: int) -> int:
        letter = self.PIECE_LETTERS.get(piece_type, "?")
        return max(
            fm.horizontalAdvance(f"{letter}:0"),
            fm.horizontalAdvance(f"{letter}:8"),
        )

    def _row_width(self, fm: QFontMetrics, order: List[int]) -> int:
        spacing = self.horizontal_item_spacing
        if not order:
            return 0
        return sum(self._piece_slot_width(fm, piece_type) for piece_type in order) + spacing * (len(order) - 1)

    def _capture_group_width(self, fm: QFontMetrics) -> int:
        return self._row_width(fm, [chess.PAWN, chess.BISHOP, chess.KNIGHT, chess.ROOK, chess.QUEEN])

    def _capture_column_width(self, fm: QFontMetrics) -> int:
        return max(
            self._row_width(fm, [chess.PAWN, chess.BISHOP, chess.KNIGHT]),
            self._row_width(fm, [chess.ROOK, chess.QUEEN]),
        )

    def _one_row_width(self, fm: QFontMetrics) -> int:
        group = self._capture_group_width(fm)
        score = fm.horizontalAdvance("Δ: +00.0")
        separator_gap = self.horizontal_separator_gap
        return self.padding[3] + group + separator_gap + group + separator_gap + score + self.padding[1]

    def _column_width(self, fm: QFontMetrics) -> int:
        column = self._capture_column_width(fm)
        score = fm.horizontalAdvance("Δ: +00.0")
        gap = self.horizontal_separator_gap
        return self.padding[3] + column + gap + column + gap + score + self.padding[1]

    def _horizontal_size(self) -> tuple[int, int]:
        font = QFont(self.font_family, self.font_size)
        fm = QFontMetrics(font)
        one_row = self._one_row_width(fm)
        if self._available_along > 0 and one_row > self._available_along:
            self._horizontal_columns = True
            width = self._column_width(fm)
            height = self.padding[0] + fm.height() * 2 + self.horizontal_row_spacing + self.padding[2]
        else:
            self._horizontal_columns = False
            width = one_row
            height = self.padding[0] + fm.height() + self.padding[2]
        return max(1, width), max(1, height)

    def set_board_model(self, model: BoardModel) -> None:
        """Set the board model to observe.
        
        Args:
            model: BoardModel instance.
        """
        if self._board_model:
            # Disconnect from old model
            try:
                self._board_model.position_changed.disconnect(self._on_position_changed)
                self._board_model.flip_state_changed.disconnect(self._on_flip_changed)
            except TypeError:
                # Signal was not connected, ignore
                pass
        
        self._board_model = model
        
        if self._board_model:
            # Connect to new model
            self._board_model.position_changed.connect(self._on_position_changed)
            self._board_model.flip_state_changed.connect(self._on_flip_changed)
            # Initialize with current position
            self._on_position_changed()
            self._on_flip_changed(self._board_model.is_flipped)
    
    def set_flipped(self, is_flipped: bool) -> None:
        """Set board flip state.
        
        Args:
            is_flipped: True if board is flipped, False otherwise.
        """
        if self._is_flipped != is_flipped:
            self._is_flipped = is_flipped
            self.update()
    
    def _on_flip_changed(self, is_flipped: bool) -> None:
        """Handle board flip state change from model.
        
        Args:
            is_flipped: True if board is flipped, False otherwise.
        """
        self.set_flipped(is_flipped)
    
    def _on_position_changed(self) -> None:
        """Handle position change from model."""
        if not self._board_model:
            return
        
        # Update captured pieces based on current board state
        self._update_captured_pieces()
        self.update()
    
    def force_update(self) -> None:
        """Force update of the material widget based on current board position.
        
        This method can be called to ensure the widget updates even if the
        position_changed signal wasn't emitted or the connection was broken.
        """
        if not self._board_model:
            return
        
        # Ensure initial pieces are set (fallback if not set yet)
        if not self._initial_white_pieces and not self._initial_black_pieces:
            # Try to get starting FEN from board model if available
            # This is a fallback - ideally initial pieces should be set when game is loaded
            board = self._board_model.board
            self._initial_white_pieces = {}
            self._initial_black_pieces = {}
            for piece_type in [chess.PAWN, chess.KNIGHT, chess.BISHOP, chess.ROOK, chess.QUEEN]:
                self._initial_white_pieces[piece_type] = len(chess.Board().pieces(piece_type, chess.WHITE))
                self._initial_black_pieces[piece_type] = len(chess.Board().pieces(piece_type, chess.BLACK))
        
        # Update captured pieces based on current board state
        self._update_captured_pieces()
        self.update()
    
    def set_at_starting_position(self, is_at_start: bool) -> None:
        """Set whether we're at the starting position.
        
        Args:
            is_at_start: True if at starting position, False otherwise.
        """
        if is_at_start and self._board_model:
            # Only reset initial pieces if they haven't been set yet
            # This prevents overwriting correct initial pieces when navigating to ply 0
            # after the board has already been moved from the starting position
            if not self._initial_white_pieces and not self._initial_black_pieces:
                # Reset initial pieces when at starting position (only if not already set)
                board = self._board_model.board
                self._initial_white_pieces = {}
                self._initial_black_pieces = {}
                for piece_type in [chess.PAWN, chess.KNIGHT, chess.BISHOP, chess.ROOK, chess.QUEEN]:
                    self._initial_white_pieces[piece_type] = len(board.pieces(piece_type, chess.WHITE))
                    self._initial_black_pieces[piece_type] = len(board.pieces(piece_type, chess.BLACK))
                # Update captured pieces after resetting initial pieces
                self._update_captured_pieces()
                self.update()
            else:
                # Still update captured pieces based on current position
                self._update_captured_pieces()
                self.update()
    
    def set_initial_pieces_from_fen(self, fen: str) -> None:
        """Set initial pieces from a FEN string.
        
        This method allows setting the initial piece counts from a custom starting position,
        which is useful when a game has a custom FEN starting position.
        
        Args:
            fen: FEN string representing the starting position.
        """
        try:
            starting_board = chess.Board(fen)
            self._initial_white_pieces = {}
            self._initial_black_pieces = {}
            for piece_type in [chess.PAWN, chess.KNIGHT, chess.BISHOP, chess.ROOK, chess.QUEEN]:
                self._initial_white_pieces[piece_type] = len(starting_board.pieces(piece_type, chess.WHITE))
                self._initial_black_pieces[piece_type] = len(starting_board.pieces(piece_type, chess.BLACK))
            # Update captured pieces after setting initial pieces
            if self._board_model:
                self._update_captured_pieces()
                self.update()
        except Exception:
            # If FEN parsing fails, fall back to standard starting position
            starting_board = chess.Board()
            self._initial_white_pieces = {}
            self._initial_black_pieces = {}
            for piece_type in [chess.PAWN, chess.KNIGHT, chess.BISHOP, chess.ROOK, chess.QUEEN]:
                self._initial_white_pieces[piece_type] = len(starting_board.pieces(piece_type, chess.WHITE))
                self._initial_black_pieces[piece_type] = len(starting_board.pieces(piece_type, chess.BLACK))
    
    def _update_captured_pieces(self) -> None:
        """Update the list of captured pieces based on current board state."""
        if not self._board_model:
            return
        
        board = self._board_model.board
        
        # Note: We don't check move_stack here because set_fen() creates a new board
        # with empty move_stack. Instead, we rely on set_at_starting_position() being
        # called when we're at the starting position (ply_index == 0)
        
        # Initialize starting position pieces if not already done (fallback for edge cases)
        # Note: This fallback assumes standard starting position, which may be incorrect
        # if the game has a custom FEN. The proper fix is to call set_initial_pieces_from_fen()
        # when a game is loaded, which should happen in _on_active_game_changed().
        # IMPORTANT: Only initialize if BOTH dictionaries are empty (not just one)
        # This ensures we don't reset initial pieces when jumping directly to a move
        # if they were already set when the game was loaded
        if not self._initial_white_pieces and not self._initial_black_pieces:
            # Fallback: assume standard starting position
            # This is a last resort - ideally initial pieces should be set when game is loaded
            try:
                starting_board = chess.Board()
                for piece_type in [chess.PAWN, chess.KNIGHT, chess.BISHOP, chess.ROOK, chess.QUEEN]:
                    self._initial_white_pieces[piece_type] = len(starting_board.pieces(piece_type, chess.WHITE))
                    self._initial_black_pieces[piece_type] = len(starting_board.pieces(piece_type, chess.BLACK))
            except Exception:
                # Final fallback to standard starting position
                for piece_type in [chess.PAWN, chess.KNIGHT, chess.BISHOP, chess.ROOK, chess.QUEEN]:
                    self._initial_white_pieces[piece_type] = len(chess.Board().pieces(piece_type, chess.WHITE))
                    self._initial_black_pieces[piece_type] = len(chess.Board().pieces(piece_type, chess.BLACK))
        
        # Calculate current piece counts
        current_white_pieces: Dict[int, int] = {}
        current_black_pieces: Dict[int, int] = {}
        
        for piece_type in [chess.PAWN, chess.KNIGHT, chess.BISHOP, chess.ROOK, chess.QUEEN]:
            current_white_pieces[piece_type] = len(board.pieces(piece_type, chess.WHITE))
            current_black_pieces[piece_type] = len(board.pieces(piece_type, chess.BLACK))
        
        # Calculate captured pieces
        self._captured_by_white = []
        self._captured_by_black = []
        
        for piece_type in [chess.PAWN, chess.KNIGHT, chess.BISHOP, chess.ROOK, chess.QUEEN]:
            # Pieces captured by white (black pieces that are missing)
            initial_black = self._initial_black_pieces.get(piece_type, 0)
            current_black = current_black_pieces.get(piece_type, 0)
            captured_count = initial_black - current_black
            for _ in range(captured_count):
                self._captured_by_white.append(piece_type)
            
            # Pieces captured by black (white pieces that are missing)
            initial_white = self._initial_white_pieces.get(piece_type, 0)
            current_white = current_white_pieces.get(piece_type, 0)
            captured_count = initial_white - current_white
            for _ in range(captured_count):
                self._captured_by_black.append(piece_type)
    
    def _calculate_material_difference(self) -> float:
        """Calculate material difference in pawns (positive = white advantage).
        
        Returns:
            Material difference in pawns.
        """
        if not self._board_model:
            return 0.0
        
        # Calculate material balance (in centipawns)
        balance = calculate_material_balance(self._board_model.board)
        
        # Convert to pawns (divide by 100)
        return balance / 100.0
    
    def _difference_text(self) -> str:
        material_diff = self._calculate_material_difference()
        if abs(material_diff) < 0.01:
            return "Δ: 0.0"
        if material_diff > 0:
            return f"Δ: +{material_diff:.1f}"
        return f"Δ: {material_diff:.1f}"

    def _paint_horizontal(self, painter: QPainter) -> None:
        """Draw both capture groups and the material difference on one row."""
        width = self.width()
        height = self.height()
        painter.setBrush(QColor(self.background_color))
        painter.setPen(QColor(self.border_color))
        painter.drawRoundedRect(0, 0, width, height, self.border_radius, self.border_radius)

        font = QFont(self.font_family, self.font_size)
        painter.setFont(font)
        fm = QFontMetrics(font)
        line_height = fm.height()
        text_y = self.padding[0]
        x = self.padding[3]
        order = [chess.PAWN, chess.BISHOP, chess.KNIGHT, chess.ROOK, chess.QUEEN]
        spacing = self.horizontal_item_spacing
        separator_inset = self.horizontal_separator_gap // 2

        def draw_group(
            pieces: List[int],
            color: str,
            start_x: int,
            row_y: int,
            row_order: Optional[List[int]] = None,
        ) -> int:
            counts = Counter(pieces)
            painter.setFont(font)
            painter.setPen(self.white_text_color if color == "b" else self.black_text_color)
            cursor = start_x
            for piece_type in row_order or order:
                count = counts.get(piece_type, 0)
                letter = self.PIECE_LETTERS.get(piece_type, "?")
                text = f"{letter}:" if count == 0 else f"{letter}:{count}"
                slot = self._piece_slot_width(fm, piece_type)
                painter.drawText(
                    QRect(cursor, row_y, slot, line_height),
                    Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                    text,
                )
                cursor += slot + spacing
            return cursor - spacing

        if self._horizontal_columns:
            second_y = text_y + line_height + self.horizontal_row_spacing
            draw_group(self._captured_by_white, "b", x, text_y, [chess.PAWN, chess.BISHOP, chess.KNIGHT])
            draw_group(self._captured_by_white, "b", x, second_y, [chess.ROOK, chess.QUEEN])
            column = self._capture_column_width(fm)
            separator1 = x + column + separator_inset
            painter.setPen(self.separator_color)
            painter.drawLine(separator1, self.padding[0], separator1, height - self.padding[2])
            black_x = separator1 + separator_inset
            draw_group(self._captured_by_black, "w", black_x, text_y, [chess.PAWN, chess.BISHOP, chess.KNIGHT])
            draw_group(self._captured_by_black, "w", black_x, second_y, [chess.ROOK, chess.QUEEN])
            separator2 = black_x + column + separator_inset
            painter.setPen(self.separator_color)
            painter.drawLine(separator2, self.padding[0], separator2, height - self.padding[2])
            score_x = separator2 + separator_inset
            painter.setPen(self.difference_text_color)
            painter.drawText(
                QRect(
                    score_x,
                    text_y,
                    max(1, width - score_x - self.padding[1]),
                    line_height * 2 + self.horizontal_row_spacing,
                ),
                Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                self._difference_text(),
            )
            return

        white_end = draw_group(self._captured_by_white, "b", x, text_y)
        separator1 = white_end + separator_inset
        painter.setPen(self.separator_color)
        painter.drawLine(separator1, self.padding[0], separator1, height - self.padding[2])
        black_start = separator1 + separator_inset
        black_end = draw_group(self._captured_by_black, "w", black_start, text_y)
        separator2 = black_end + separator_inset
        painter.setPen(self.separator_color)
        painter.drawLine(separator2, self.padding[0], separator2, height - self.padding[2])
        score_x = separator2 + separator_inset
        painter.setPen(self.difference_text_color)
        painter.drawText(
            QRect(score_x, text_y, max(1, width - score_x - self.padding[1]), line_height),
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            self._difference_text(),
        )

    def paintEvent(self, event) -> None:
        """Paint the material widget."""
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        if self._horizontal_attachment():
            self._paint_horizontal(painter)
            return
        
        width = self.widget_width
        height = self.widget_height
        
        # Draw background with border
        painter.setBrush(QColor(self.background_color))
        painter.setPen(QColor(self.border_color))
        painter.drawRoundedRect(0, 0, width, height, self.border_radius, self.border_radius)
        
        # Setup font for material difference text only
        font = QFont(self.font_family, self.font_size)
        painter.setFont(font)
        fm = QFontMetrics(font)
        line_height = fm.height()  # Define line_height here for use throughout
        
        # Calculate text area (inside padding)
        text_area_x = self.padding[3]  # left padding
        text_area_y = self.padding[0]  # top padding
        text_area_width = width - self.padding[3] - self.padding[1]  # left + right padding
        text_area_height = height - self.padding[0] - self.padding[2]  # top + bottom padding
        
        # Calculate spacing
        spacing = self.section_spacing
        text_spacing = self.text_spacing
        
        # Fixed height for each side: 2 rows of text
        rows_per_side = 2
        fixed_side_height = rows_per_side * line_height + (rows_per_side - 1) * text_spacing
        
        # Consistent spacing unit for all gaps (between elements and separators)
        spacing_unit = spacing // 2
        separator_thickness = 1  # 1 pixel line thickness
        
        def draw_pieces_in_rows(pieces: List[int], y_start: int, color: str, fixed_height: int) -> int:
            """Draw pieces in rows with smart layout.
            
            Args:
                pieces: List of piece types to draw
                y_start: Starting Y position
                color: 'w' or 'b' for piece color
                fixed_height: Fixed height to reserve for this side (2 rows)
            
            Returns:
                Total height used (always fixed_height to maintain consistent layout)
            """
            # Count pieces by type
            piece_counts = Counter(pieces)
            
            # Fixed piece order: First row: P, B, N | Second row: R, Q (King excluded - game ends when king is taken)
            first_row_order = [chess.PAWN, chess.BISHOP, chess.KNIGHT]
            second_row_order = [chess.ROOK, chess.QUEEN]
            
            # Set font and color
            painter.setFont(font)
            if color == 'b':
                painter.setPen(self.white_text_color)  # White text for black pieces
            else:
                painter.setPen(self.black_text_color)  # Black text for white pieces
            
            current_y = y_start
            current_x = text_area_x
            
            # First row: P, B, N (always show, even if count is 0)
            for piece_type in first_row_order:
                count = piece_counts.get(piece_type, 0)
                piece_letter = self.PIECE_LETTERS.get(piece_type, '?')
                # Show only letter and colon if count is 0, otherwise show count
                piece_text = f"{piece_letter}:" if count == 0 else f"{piece_letter}:{count}"
                # Calculate width as if "0" was always there to keep letters aligned
                text_width_with_zero = fm.horizontalAdvance(f"{piece_letter}:0")
                
                text_rect = QRect(current_x, current_y, text_width_with_zero, line_height)
                painter.drawText(text_rect, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop, piece_text)
                current_x += text_width_with_zero + text_spacing
            
            # Second row: R, Q (always show, even if count is 0)
            current_x = text_area_x
            current_y += line_height + text_spacing
            
            for piece_type in second_row_order:
                count = piece_counts.get(piece_type, 0)
                piece_letter = self.PIECE_LETTERS.get(piece_type, '?')
                # Show only letter and colon if count is 0, otherwise show count
                piece_text = f"{piece_letter}:" if count == 0 else f"{piece_letter}:{count}"
                # Calculate width as if "0" was always there to keep letters aligned
                text_width_with_zero = fm.horizontalAdvance(f"{piece_letter}:0")
                
                text_rect = QRect(current_x, current_y, text_width_with_zero, line_height)
                painter.drawText(text_rect, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop, piece_text)
                current_x += text_width_with_zero + text_spacing
            
            # Always return fixed_height to reserve consistent space (2 rows)
            return fixed_height
        
        # Calculate positions sequentially with consistent spacing
        # White pieces
        white_y = text_area_y
        white_bottom = white_y + fixed_side_height
        
        # First separator (between white and black)
        separator1_y = white_bottom + spacing_unit
        
        # Black pieces
        black_y = separator1_y + separator_thickness + spacing_unit
        black_bottom = black_y + fixed_side_height
        
        # Second separator (between black and score)
        separator2_y = black_bottom + spacing_unit
        
        # Material score
        score_font = QFont(self.font_family, self.font_size)
        painter.setFont(score_font)
        score_fm = QFontMetrics(score_font)
        score_line_height = score_fm.height()
        diff_y = separator2_y + separator_thickness + spacing_unit
        
        # Draw White captured pieces (black pieces captured by white)
        white_pieces_height = draw_pieces_in_rows(self._captured_by_white, white_y, 'b', fixed_side_height)
        
        # Draw first separator line between white and black sections
        painter.setPen(self.separator_color)
        painter.drawLine(text_area_x, separator1_y, text_area_x + text_area_width, separator1_y)
        
        # Draw Black captured pieces (white pieces captured by black)
        black_pieces_height = draw_pieces_in_rows(self._captured_by_black, black_y, 'w', fixed_side_height)
        
        # Draw second separator line between black pieces and material score
        painter.setPen(self.separator_color)
        painter.drawLine(text_area_x, separator2_y, text_area_x + text_area_width, separator2_y)
        
        # Draw material difference score
        painter.setFont(score_font)
        painter.setPen(self.difference_text_color)
        painter.drawText(QRect(text_area_x, diff_y, text_area_width, score_line_height), 
                        Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop, self._difference_text())

