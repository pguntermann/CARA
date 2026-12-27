"""Game Summary view for detail panel."""

from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QScrollArea, QFrame,
    QGridLayout, QSizePolicy, QSplitter, QMenu, QApplication, QToolButton, QButtonGroup,
    QFileDialog, QMessageBox, QToolTip,
)
from PyQt6.QtCore import Qt, QEvent, QRect, QRectF, QPointF, QPoint, QTimer, QVariantAnimation, QEasingCurve
from PyQt6.QtGui import (
    QPainter,
    QColor,
    QPen,
    QFont,
    QFontMetrics,
    QMouseEvent,
    QContextMenuEvent,
    QPainterPath,
    QBrush,
)
from dataclasses import replace
from typing import Dict, Any, Optional, List, Tuple, TYPE_CHECKING, Callable
import math
import chess

from app.models.game_model import GameModel
from app.models.moveslist_model import MoveData
from app.services.game_summary_service import (
    GameSummary,
    GameHighlight,
    AccuracyProgressXScale,
    accuracy_legend_prefers_bottom,
    critical_moments_display_counts,
    format_best_move_stat,
    format_missed_tactic_line,
    ply_to_fullmove,
)
from app.controllers.game_controller import GameController
from app.utils.font_utils import resolve_font_family, scale_font_size
from app.utils.time_economy_chart_axis import remaining_time_axis_fraction, remaining_time_y_axis
from app.utils.tooltip_utils import wrap_tooltip_text
from app.views.style.tooltip import load_tooltip_style, tooltip_qss_block
from app.views.widgets.mini_chessboard_widget import MiniChessBoardWidget
from app.views.widgets.half_move_link import (
    build_half_move_link_tip,
    fen_and_played_uci,
    fen_before_half_move,
    half_move_from_ply,
)
from app.views.widgets.move_link_popup import (
    MoveLinkPopup,
    MoveLinkTip,
    position_board_arrows,
    uci_from_san,
)
from app.views.widgets.kpi_explain_popup import (
    HoverableKpiValueLabel,
    KpiExplainPopup,
    build_kpi_tip,
)
from app.services.clock_time_service import format_clock_time
from app.services.game_summary_clock_service import (
    GameSummaryClock,
    RemainingTimeSeries,
    SideClockSummary,
    build_game_summary_clock,
    build_remaining_time_series,
    clock_popup_rows,
    critical_time_pressure_mark,
    longest_think_move_label,
    move_clock_contexts,
)

if TYPE_CHECKING:
    from app.controllers.game_summary_controller import GameSummaryController


_HIGHLIGHTS_MODE_ORDER = ("list", "cards")
_HIGHLIGHTS_MODE_LABELS = (("list", "List"), ("cards", "Cards"))


class ClickableMoveLabel(QLabel):
    """A clickable QLabel that navigates to a specific move when clicked."""
    
    def __init__(self, text: str, move_number: int, is_white: bool, 
                 game_controller: Optional[GameController] = None) -> None:
        """Initialize the clickable move label.
        
        Args:
            text: Label text to display.
            move_number: Move number (1-indexed).
            is_white: True if this is a white move, False if black.
            game_controller: Optional GameController for navigation.
        """
        super().__init__(text)
        self.move_number = move_number
        self.is_white = is_white
        self.game_controller = game_controller
        self._link_tip: Optional[MoveLinkTip] = None
        self._link_popup: Optional[MoveLinkPopup] = None
        self._flip_provider: Optional[Callable[[], bool]] = None
        self._hover_timer: Optional[QTimer] = None
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def attach_link_tip(
        self,
        tip: MoveLinkTip,
        popup: MoveLinkPopup,
        flip_provider: Callable[[], bool],
    ) -> None:
        """Show ``tip`` in ``popup`` while the pointer is over this move."""
        self._link_tip = tip
        self._link_popup = popup
        self._flip_provider = flip_provider
        if self._hover_timer is None:
            timer = QTimer(self)
            timer.setSingleShot(True)
            timer.timeout.connect(self._show_link_tip)
            self._hover_timer = timer

    def enterEvent(self, event) -> None:  # noqa: N802
        super().enterEvent(event)
        tip = self._link_tip
        popup = self._link_popup
        timer = self._hover_timer
        if tip is None or popup is None or timer is None:
            return
        delay = popup.hover_delay_ms
        if delay <= 0:
            self._show_link_tip()
        else:
            timer.start(delay)

    def leaveEvent(self, event) -> None:  # noqa: N802
        if self._hover_timer is not None:
            self._hover_timer.stop()
        if self._link_popup is not None:
            self._link_popup.hide_for(self)
        super().leaveEvent(event)

    def _show_link_tip(self) -> None:
        tip = self._link_tip
        popup = self._link_popup
        if tip is None or popup is None or not self.underMouse():
            return
        flipped = bool(self._flip_provider()) if self._flip_provider is not None else False
        popup.present(self, tip, is_flipped=flipped)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        """Handle mouse click to navigate to the move.
        
        Args:
            event: Mouse event.
        """
        if self._hover_timer is not None:
            self._hover_timer.stop()
        if self._link_popup is not None:
            self._link_popup.hide_for(self)
        if event.button() == Qt.MouseButton.LeftButton and self.game_controller:
            try:
                # Calculate ply_index from move_number and is_white
                # For move_number N:
                #   White move: ply_index = N * 2 - 1 (after white's move)
                #   Black move: ply_index = N * 2 (after black's move)
                if self.is_white:
                    ply_index = self.move_number * 2 - 1
                else:
                    ply_index = self.move_number * 2
                
                # Navigate to this ply - defensive check for valid ply_index
                if ply_index >= 0:
                    self.game_controller.navigate_to_ply(ply_index)
                event.accept()
                return
            except (AttributeError, RuntimeError):
                # Game controller or widget deleted, ignore
                pass
        
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        """Accept left-button release so parent card handlers do not override navigation."""
        if event.button() == Qt.MouseButton.LeftButton:
            event.accept()
            return
        super().mouseReleaseEvent(event)


class EvaluationGraphWidget(QWidget):
    """Widget for displaying evaluation graph."""
    
    def __init__(self, config: Dict[str, Any], parent: Optional[QWidget] = None) -> None:
        """Initialize the evaluation graph widget.
        
        Args:
            config: Configuration dictionary.
            parent: Parent widget.
        """
        super().__init__(parent)
        self.config = config
        
        # Get graph config
        ui_config = config.get('ui', {})
        panel_config = ui_config.get('panels', {}).get('detail', {})
        summary_config = panel_config.get('summary', {})
        graph_config = summary_config.get('evaluation_graph', {})
        
        self.graph_height = graph_config.get('height', 200)
        self.minimum_height = graph_config.get('minimum_height', 100)
        self.background_color = QColor(*graph_config.get('background_color', [30, 30, 35]))
        self.grid_color = QColor(*graph_config.get('grid_color', [60, 60, 65]))
        self.white_line_color = QColor(*graph_config.get('white_line_color', [255, 255, 255]))
        self.black_line_color = QColor(*graph_config.get('black_line_color', [0, 0, 0]))
        self.current_move_line_color = QColor(*graph_config.get('current_move_line_color', [255, 255, 0]))
        self.current_move_line_width = graph_config.get('current_move_line_width', 2)
        self.line_width = graph_config.get('line_width', 2)
        self.text_color = QColor(*graph_config.get('text_color', [200, 200, 200]))
        self.axis_color = QColor(*graph_config.get('axis_color', [150, 150, 150]))
        self.padding = graph_config.get('padding', [40, 20, 20, 40])  # [left, top, right, bottom]
        
        self.font_family = resolve_font_family(graph_config.get('font_family', 'Helvetica Neue'))
        self.font_size = int(scale_font_size(graph_config.get('font_size', 10)))
        
        # Graph configuration values
        self.scale_cap_cp = graph_config.get('scale_cap_cp', 1000.0)
        self.normalized_mode_small_range_threshold = graph_config.get('normalized_mode_small_range_threshold', 50)
        self.zero_based_mode_small_range_threshold = graph_config.get('zero_based_mode_small_range_threshold', 100)
        self.zero_based_mode_padding = graph_config.get('zero_based_mode_padding', 50)
        self.min_grid_spacing = graph_config.get('min_grid_spacing', 30)
        self.min_grid_lines = graph_config.get('min_grid_lines', 3)
        self.show_all_labels_height_threshold = graph_config.get('show_all_labels_height_threshold', 150)
        self.min_font_size = int(scale_font_size(graph_config.get('min_font_size', 8)))
        self.font_size_calculation_divisor = graph_config.get('font_size_calculation_divisor', 20)
        self.label_skip_divisor = graph_config.get('label_skip_divisor', 3)
        self.y_axis_label_spacing = graph_config.get('y_axis_label_spacing', 5)
        self.min_label_spacing = graph_config.get('min_label_spacing', 40)
        self.min_move_labels = graph_config.get('min_move_labels', 3)
        self.x_axis_label_spacing = graph_config.get('x_axis_label_spacing', 5)
        
        # Data
        self.evaluation_data: List[Tuple[int, float]] = []  # (ply_index, evaluation_centipawns)
        self._available_plys: List[int] = []  # Sorted unique ply indices present in evaluation_data
        self.current_ply: int = 0
        self.max_ply: int = 0
        self._navigate_to_ply_callback: Optional[Callable[[int], None]] = None
        self._hover_callback: Optional[Callable[[Optional[int], QRect], None]] = None
        self._hover_ply: Optional[int] = None
        self._hover_circle_radius = int(graph_config["hover_circle_radius"])
        
        # Graph mode: False = zero-based (0.00 at bottom), True = normalized (0.00 in middle)
        self.normalized_mode: bool = False
        
        # Phase transition line configuration
        self.phase_transition_line_color = QColor(*graph_config.get('phase_transition_line_color', [100, 150, 255]))
        self.phase_transition_line_width = graph_config.get('phase_transition_line_width', 2)
        phase_line_style_str = graph_config.get('phase_transition_line_style', 'dashed')
        if phase_line_style_str == 'dashed':
            self.phase_transition_line_style = Qt.PenStyle.DashLine
        elif phase_line_style_str == 'dotted':
            self.phase_transition_line_style = Qt.PenStyle.DotLine
        elif phase_line_style_str == 'dash_dot':
            self.phase_transition_line_style = Qt.PenStyle.DashDotLine
        else:
            self.phase_transition_line_style = Qt.PenStyle.SolidLine
        
        # Phase boundaries (move numbers where phases transition)
        self.opening_end: int = 0  # Move number where opening ends
        self.middlegame_end: int = 0  # Move number where middlegame ends
        
        # Critical moment line configuration
        self.critical_moment_worst_line_color = QColor(*graph_config.get('critical_moment_worst_line_color', [255, 150, 150]))
        self.critical_moment_best_line_color = QColor(*graph_config.get('critical_moment_best_line_color', [150, 255, 150]))
        self.critical_moment_line_width = graph_config.get('critical_moment_line_width', 1)
        critical_moment_line_style_str = graph_config.get('critical_moment_line_style', 'dotted')
        if critical_moment_line_style_str == 'dashed':
            self.critical_moment_line_style = Qt.PenStyle.DashLine
        elif critical_moment_line_style_str == 'dotted':
            self.critical_moment_line_style = Qt.PenStyle.DotLine
        elif critical_moment_line_style_str == 'dash_dot':
            self.critical_moment_line_style = Qt.PenStyle.DashDotLine
        else:
            self.critical_moment_line_style = Qt.PenStyle.SolidLine
        
        # Critical moments (separate lists for worst and best moves)
        self.critical_moments_worst: List[int] = []  # List of ply indices for worst moves
        self.critical_moments_best: List[int] = []  # List of ply indices for best moves
        
        # Set minimum height (will be resizable via splitter)
        self.setMinimumHeight(self.minimum_height)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self.setMouseTracking(True)
    
    def set_normalized_mode(self, normalized: bool) -> None:
        """Set normalized mode for the evaluation graph.
        
        Args:
            normalized: True for normalized mode (0.00 in middle), False for zero-based mode (0.00 at bottom).
        """
        if self.normalized_mode != normalized:
            self.normalized_mode = normalized
            self.update()  # Redraw graph with new mode
    
    def set_evaluation_data(self, evaluation_data: List[Tuple[int, float]]) -> None:
        """Set evaluation data for the graph.
        
        Args:
            evaluation_data: List of (ply_index, evaluation_centipawns) tuples.
        """
        self.evaluation_data = evaluation_data
        self._available_plys = sorted({ply for ply, _ in evaluation_data})
        if evaluation_data:
            self.max_ply = max(ply for ply, _ in evaluation_data)
        else:
            self.max_ply = 0
        self.update()
    
    def set_navigation_callback(self, callback: Optional[Callable[[int], None]]) -> None:
        """Set callback invoked with target ply when graph is clicked."""
        self._navigate_to_ply_callback = callback

    def set_hover_callback(
        self,
        callback: Optional[Callable[[Optional[int], QRect], None]],
    ) -> None:
        """Set callback invoked with the hovered ply and a global anchor rect."""
        self._hover_callback = callback

    def set_current_ply(self, ply: int) -> None:
        """Set current move ply index for vertical line indicator.
        
        Args:
            ply: Current ply index.
        """
        if self.current_ply != ply:
            self.current_ply = ply
            self.update()
    
    def set_phase_boundaries(self, opening_end: int, middlegame_end: int) -> None:
        """Set phase boundaries for phase transition indicators.
        
        Args:
            opening_end: Move number where opening phase ends.
            middlegame_end: Move number where middlegame phase ends.
        """
        if self.opening_end != opening_end or self.middlegame_end != middlegame_end:
            self.opening_end = opening_end
            self.middlegame_end = middlegame_end
            self.update()
    
    def mousePressEvent(self, event: QMouseEvent) -> None:
        """Handle click-to-navigate on the graph plot area."""
        if not self._navigate_to_ply_callback:
            super().mousePressEvent(event)
            return

        # No data -> nothing to navigate.
        if not self.evaluation_data or self.max_ply <= 0:
            super().mousePressEvent(event)
            return

        # Recompute the plot rect exactly like paintEvent.
        width = self.width()
        height = self.height()
        left = float(self.padding[0])
        top = float(self.padding[1])
        right = float(width - self.padding[2])
        bottom = float(height - self.padding[3])
        graph_width = right - left

        if graph_width <= 0:
            super().mousePressEvent(event)
            return

        x = float(event.position().x())
        y = float(event.position().y())

        # Only react to clicks inside the actual plot area.
        if x < left or x > right or y < top or y > bottom:
            super().mousePressEvent(event)
            return

        # Map click x-position to an estimated ply index.
        relative = (x - left) / graph_width
        ply_est = int(round(relative * self.max_ply))
        ply_est = max(0, min(self.max_ply, ply_est))

        # Snap to closest ply that exists in evaluation_data for better UX.
        if self._available_plys:
            ply = min(self._available_plys, key=lambda p: abs(p - ply_est))
        else:
            ply = ply_est

        self._navigate_to_ply_callback(ply)
        event.accept()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        super().mouseMoveEvent(event)
        ply = self._ply_at_event(event)
        if ply != self._hover_ply:
            self._hover_ply = ply
            self.update()
        if self._hover_callback is None:
            return
        if ply is None or ply <= 0:
            self._hover_callback(None, QRect())
            return
        point = event.globalPosition().toPoint()
        self._hover_callback(ply, QRect(point.x(), point.y(), 1, 1))

    def leaveEvent(self, event) -> None:
        super().leaveEvent(event)
        if self._hover_ply is not None:
            self._hover_ply = None
            self.update()
        if self._hover_callback is not None:
            self._hover_callback(None, QRect())

    def _ply_at_event(self, event: QMouseEvent) -> Optional[int]:
        if not self.evaluation_data or self.max_ply <= 0:
            return None
        left = float(self.padding[0])
        top = float(self.padding[1])
        right = float(self.width() - self.padding[2])
        bottom = float(self.height() - self.padding[3])
        graph_width = right - left
        if graph_width <= 0:
            return None
        x = float(event.position().x())
        y = float(event.position().y())
        if x < left or x > right or y < top or y > bottom:
            return None
        ply_est = int(round(((x - left) / graph_width) * self.max_ply))
        ply_est = max(0, min(self.max_ply, ply_est))
        if self._available_plys:
            return min(self._available_plys, key=lambda ply: abs(ply - ply_est))
        return ply_est
    
    def set_critical_moments(self, white_top_worst: List, white_top_best: List, 
                             black_top_worst: List, black_top_best: List) -> None:
        """Set critical moments for critical moment indicators.
        
        Args:
            white_top_worst: List of CriticalMove instances for white's worst moves.
            white_top_best: List of CriticalMove instances for white's best moves.
            black_top_worst: List of CriticalMove instances for black's worst moves.
            black_top_best: List of CriticalMove instances for black's best moves.
        """
        # Collect worst and best moves separately and convert to ply indices
        worst_moments_ply: List[int] = []
        best_moments_ply: List[int] = []
        
        # Process white worst moves
        for move in white_top_worst:
            if move and hasattr(move, 'move_number') and move.move_number and move.move_number > 0:
                # White move: ply_index = move_number * 2 - 1 (after white's move)
                ply_index = move.move_number * 2 - 1
                worst_moments_ply.append(ply_index)
        
        # Process black worst moves
        for move in black_top_worst:
            if move and hasattr(move, 'move_number') and move.move_number and move.move_number > 0:
                # Black move: ply_index = move_number * 2 (after black's move)
                ply_index = move.move_number * 2
                worst_moments_ply.append(ply_index)
        
        # Process white best moves
        for move in white_top_best:
            if move and hasattr(move, 'move_number') and move.move_number and move.move_number > 0:
                # White move: ply_index = move_number * 2 - 1 (after white's move)
                ply_index = move.move_number * 2 - 1
                best_moments_ply.append(ply_index)
        
        # Process black best moves
        for move in black_top_best:
            if move and hasattr(move, 'move_number') and move.move_number and move.move_number > 0:
                # Black move: ply_index = move_number * 2 (after black's move)
                ply_index = move.move_number * 2
                best_moments_ply.append(ply_index)
        
        # Remove duplicates and sort
        self.critical_moments_worst = sorted(set(worst_moments_ply))
        self.critical_moments_best = sorted(set(best_moments_ply))
        self.update()
    
    def paintEvent(self, event) -> None:
        """Paint the evaluation graph."""
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        
        width = self.width()
        height = self.height()
        
        # Draw background
        painter.fillRect(0, 0, width, height, self.background_color)
        
        if not self.evaluation_data or self.max_ply == 0:
            # No data - draw placeholder
            painter.setPen(self.text_color)
            font = QFont(self.font_family, self.font_size)
            painter.setFont(font)
            painter.drawText(QRect(0, 0, width, height), Qt.AlignmentFlag.AlignCenter, "No evaluation data")
            return
        
        # Calculate drawing area
        left = self.padding[0]
        top = self.padding[1]
        right = width - self.padding[2]
        bottom = height - self.padding[3]
        graph_width = right - left
        graph_height = bottom - top
        
        # Find evaluation range (for scaling)
        all_evals = [eval_cp for _, eval_cp in self.evaluation_data]
        min_eval = min(all_evals)
        max_eval = max(all_evals)
        
        # Cap the scale at ±10 pawns (±1000 centipawns) for readability
        # Mate positions will still be plotted but shown at the edges
        min_eval = max(min_eval, -self.scale_cap_cp)
        max_eval = min(max_eval, self.scale_cap_cp)
        
        # Store max_abs_eval for normalized mode calculations (calculate before modifying min/max)
        max_abs_eval = max(abs(min_eval), abs(max_eval)) if min_eval != max_eval else 1.0
        
        if self.normalized_mode:
            # Normalized mode: 0.00 is in the middle, scale is symmetric
            # Find the maximum absolute value and use symmetric range
            if max_abs_eval < self.normalized_mode_small_range_threshold:
                max_abs_eval = self.normalized_mode_small_range_threshold
            min_eval = -max_abs_eval
            max_eval = max_abs_eval
        else:
            # Zero-based mode: add padding to range
            eval_range = max_eval - min_eval
            if eval_range < self.zero_based_mode_small_range_threshold:
                min_eval -= self.zero_based_mode_padding
                max_eval += self.zero_based_mode_padding
                # Re-apply cap after padding
                min_eval = max(min_eval, -self.scale_cap_cp)
                max_eval = min(max_eval, self.scale_cap_cp)
        
        eval_range = max_eval - min_eval
        
        # Recalculate max_abs_eval after range adjustments for normalized mode
        if self.normalized_mode:
            max_abs_eval = max(abs(min_eval), abs(max_eval))
        
        # Calculate adaptive grid spacing based on available height
        # Minimum spacing between grid lines (in pixels) to avoid clutter
        max_grid_lines = max(self.min_grid_lines, int(graph_height / self.min_grid_spacing))
        
        # Determine pawn range to show based on evaluation range and available space
        min_pawns = int(min_eval / 100) - 1
        max_pawns = int(max_eval / 100) + 1
        pawn_range = max_pawns - min_pawns
        
        # Calculate grid line interval (show every Nth pawn)
        if pawn_range <= max_grid_lines:
            # Enough space - show all grid lines
            grid_interval = 1
            show_all_labels = True
        else:
            # Not enough space - skip some grid lines
            grid_interval = max(1, (pawn_range + max_grid_lines - 1) // max_grid_lines)
            show_all_labels = graph_height > self.show_all_labels_height_threshold
        
        # Draw grid lines (horizontal lines at 0, ±1, ±2, etc. pawns)
        painter.setPen(QPen(self.grid_color, 1))
        
        # Always draw zero line
        if self.normalized_mode:
            # In normalized mode, zero is always in the middle
            zero_y = top + graph_height / 2
        else:
            # In zero-based mode, zero is at the calculated position
            zero_y = bottom - ((0 - min_eval) / eval_range * graph_height) if eval_range > 0 else bottom - graph_height / 2
        painter.drawLine(int(left), int(zero_y), int(right), int(zero_y))
        
        # Draw horizontal grid lines at adaptive intervals
        grid_pawns = []
        for pawns in range(min_pawns, max_pawns + 1, grid_interval):
            eval_cp = pawns * 100
            if min_eval <= eval_cp <= max_eval and pawns != 0:  # Skip zero (already drawn)
                if self.normalized_mode:
                    # In normalized mode, calculate y position from center
                    center_y = top + graph_height / 2
                    y = center_y - (eval_cp / max_abs_eval * (graph_height / 2)) if max_abs_eval > 0 else center_y
                else:
                    # In zero-based mode, calculate y position from bottom
                    y = bottom - ((eval_cp - min_eval) / eval_range * graph_height) if eval_range > 0 else bottom
                painter.drawLine(int(left), int(y), int(right), int(y))
                grid_pawns.append(pawns)
        
        # Draw axes labels
        painter.setPen(self.text_color)
        
        # Adjust font size based on height (smaller font for smaller graphs)
        adaptive_font_size = max(self.min_font_size, min(self.font_size, int(graph_height / self.font_size_calculation_divisor)))
        font = QFont(self.font_family, adaptive_font_size)
        painter.setFont(font)
        fm = QFontMetrics(font)
        
        # Y-axis labels (evaluation) - show labels for grid lines
        label_pawns = [0]  # Always show zero
        if show_all_labels:
            # Show all grid line labels
            label_pawns.extend(grid_pawns)
        else:
            # Show fewer labels (every other grid line or just key values)
            label_skip = max(1, len(grid_pawns) // self.label_skip_divisor)
            for i in range(0, len(grid_pawns), label_skip):
                label_pawns.append(grid_pawns[i])
        
        for pawns in sorted(set(label_pawns)):
            eval_cp = pawns * 100
            if min_eval <= eval_cp <= max_eval:
                if self.normalized_mode:
                    # In normalized mode, calculate y position from center
                    center_y = top + graph_height / 2
                    y = center_y - (eval_cp / max_abs_eval * (graph_height / 2)) if max_abs_eval > 0 else center_y
                else:
                    # In zero-based mode, calculate y position from bottom
                    y = bottom - ((eval_cp - min_eval) / eval_range * graph_height) if eval_range > 0 else bottom
                label = f"{pawns:+.1f}" if pawns != 0 else "0.0"
                label_width = fm.horizontalAdvance(label)
                painter.drawText(int(left - label_width - self.y_axis_label_spacing), int(y + fm.height() / 2), label)
        
        # X-axis labels (move numbers) - also adaptive
        if self.max_ply > 0:
            # Calculate how many move labels can fit based on width
            max_move_labels = max(self.min_move_labels, int(graph_width / self.min_label_spacing))
            label_interval = max(1, self.max_ply // max_move_labels)
            
            for ply in range(0, self.max_ply + 1, label_interval):
                x = left + (ply / self.max_ply * graph_width) if self.max_ply > 0 else left
                move_num = (ply + 1) // 2  # Convert ply to move number
                label = str(move_num)
                label_width = fm.horizontalAdvance(label)
                painter.drawText(int(x - label_width / 2), int(bottom + fm.height() + self.x_axis_label_spacing), label)
        
        # Draw evaluation line (single continuous line)
        point_by_ply: Dict[int, QPointF] = {}
        if len(self.evaluation_data) > 1:
            # Sort by ply index to ensure correct order
            sorted_data = sorted(self.evaluation_data, key=lambda x: x[0])
            points: List[QPointF] = []
            for ply, eval_cp in sorted_data:
                x = left + (ply / self.max_ply * graph_width) if self.max_ply > 0 else left
                # Clamp evaluation to scale cap for plotting (mate positions shown at edges)
                clamped_eval = max(min_eval, min(max_eval, eval_cp))
                
                if self.normalized_mode:
                    # Normalized mode: 0.00 is in the middle
                    # Positive values go up from center, negative values go down from center
                    center_y = top + graph_height / 2
                    if eval_range > 0:
                        # Map evaluation to y position: 0 = center, +max = top, -max = bottom
                        y = center_y - (clamped_eval / max_abs_eval * (graph_height / 2)) if max_abs_eval > 0 else center_y
                    else:
                        y = center_y
                else:
                    # Zero-based mode: 0.00 is at bottom, positive values go up
                    y = bottom - ((clamped_eval - min_eval) / eval_range * graph_height) if eval_range > 0 else bottom
                
                # Clamp y to graph bounds to ensure mate positions are visible at edges
                y = max(top, min(bottom, y))
                point = QPointF(x, y)
                points.append(point)
                point_by_ply[int(ply)] = point
            
            # Draw line connecting all points
            if len(points) > 1:
                painter.setPen(QPen(self.white_line_color, self.line_width))
                for i in range(len(points) - 1):
                    painter.drawLine(points[i], points[i + 1])
        
        # Draw critical moment indicators (vertical lines) - draw after evaluation line, before phase transition lines
        # Draw worst moves in red, best moves in green
        if self.max_ply > 0:
            # Draw worst moves (light red)
            if self.critical_moments_worst:
                painter.setPen(QPen(self.critical_moment_worst_line_color, self.critical_moment_line_width, self.critical_moment_line_style))
                for ply_index in self.critical_moments_worst:
                    if 0 <= ply_index <= self.max_ply:
                        x = left + (ply_index / self.max_ply * graph_width) if self.max_ply > 0 else left
                        painter.drawLine(int(x), int(top), int(x), int(bottom))
            
            # Draw best moves (green)
            if self.critical_moments_best:
                painter.setPen(QPen(self.critical_moment_best_line_color, self.critical_moment_line_width, self.critical_moment_line_style))
                for ply_index in self.critical_moments_best:
                    if 0 <= ply_index <= self.max_ply:
                        x = left + (ply_index / self.max_ply * graph_width) if self.max_ply > 0 else left
                        painter.drawLine(int(x), int(top), int(x), int(bottom))
        
        # Draw phase transition indicators (vertical lines) - draw after critical moment lines, before current move indicator
        # Note: Phase transition lines are drawn before current move line so current move line renders on top
        if self.max_ply > 0:
            last_move = ply_to_fullmove(self.max_ply)
            # Draw opening-to-middlegame transition line
            if self.opening_end > 0 and self.opening_end < last_move:
                # Convert move number to ply index (opening_end is move number, need to find the ply after that move)
                # Opening ends at move N, so transition is after move N (ply = N * 2)
                opening_end_ply = self.opening_end * 2
                if opening_end_ply <= self.max_ply:
                    x = left + (opening_end_ply / self.max_ply * graph_width) if self.max_ply > 0 else left
                    painter.setPen(QPen(self.phase_transition_line_color, self.phase_transition_line_width, self.phase_transition_line_style))
                    painter.drawLine(int(x), int(top), int(x), int(bottom))
            
            # Draw middlegame-to-endgame transition line (omit when it is the last move)
            if self.middlegame_end > 0 and self.middlegame_end < last_move:
                # Convert move number to ply index (middlegame_end is move number, need to find the ply after that move)
                # Middlegame ends at move N, so transition is after move N (ply = N * 2)
                middlegame_end_ply = self.middlegame_end * 2
                if middlegame_end_ply <= self.max_ply:
                    x = left + (middlegame_end_ply / self.max_ply * graph_width) if self.max_ply > 0 else left
                    painter.setPen(QPen(self.phase_transition_line_color, self.phase_transition_line_width, self.phase_transition_line_style))
                    painter.drawLine(int(x), int(top), int(x), int(bottom))
        
        # Draw current move indicator (vertical line) - draw LAST so it always renders on top of phase transition lines
        if self.current_ply >= 0 and self.max_ply > 0:
            x = left + (self.current_ply / self.max_ply * graph_width) if self.max_ply > 0 else left
            painter.setPen(QPen(self.current_move_line_color, self.current_move_line_width))
            painter.drawLine(int(x), int(top), int(x), int(bottom))

        if self._hover_ply is not None:
            hover_point = point_by_ply.get(int(self._hover_ply))
            if hover_point is not None:
                radius = float(self._hover_circle_radius)
                painter.setPen(QPen(self.white_line_color, max(2, self.line_width)))
                painter.setBrush(QBrush(self.background_color))
                painter.drawEllipse(hover_point, radius, radius)
                painter.setBrush(Qt.BrushStyle.NoBrush)


class TimeEconomyChartWidget(QWidget):
    """Remaining clock for White and Black over plies."""

    def __init__(self, config: Dict[str, Any], parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.config = config
        summary = config["ui"]["panels"]["detail"]["summary"]
        chart = summary["time_economy_chart"]
        labels = summary["time_economy"]
        self._clock_cfg = config["clock_time"]
        self._white_label = str(labels["white_legend_label"])
        self._black_label = str(labels["black_legend_label"])
        self._y_tick_count = int(labels["y_tick_count"])
        self._y_axis_buffer_fraction = float(labels["y_axis_buffer_fraction"])
        self._y_axis_min_buffer_seconds = float(labels["y_axis_min_buffer_seconds"])
        self._y_axis_steps_seconds = [float(step) for step in labels["y_axis_steps_seconds"]]
        self._height = int(chart["height"])
        self.background_color = QColor(*chart["background_color"])
        self.grid_color = QColor(*chart["grid_color"])
        self.white_line_color = QColor(*chart["white_line_color"])
        self.black_line_color = QColor(*chart["black_line_color"])
        self.line_width = int(chart["line_width"])
        self.text_color = QColor(*chart["text_color"])
        self.axis_color = QColor(*chart["axis_color"])
        self.padding = [int(value) for value in chart["padding"]]
        self.font_family = resolve_font_family(str(chart["font_family"]))
        self.font_size = int(scale_font_size(chart["font_size"]))
        self.min_font_size = int(scale_font_size(chart["min_font_size"]))
        self.y_axis_label_spacing = int(chart["y_axis_label_spacing"])
        self.x_axis_label_spacing = int(chart["x_axis_label_spacing"])
        self.min_label_spacing = int(chart["min_label_spacing"])
        self.min_move_labels = int(chart["min_move_labels"])
        self.show_legend = bool(chart["show_legend"])
        self.legend_swatch = int(chart["legend_swatch"])
        self.legend_gap = int(chart["legend_gap"])
        self.legend_pad = int(chart["legend_pad"])
        self.current_move_line_color = QColor(*chart["current_move_line_color"])
        self.current_move_line_width = int(chart["current_move_line_width"])
        self._hover_circle_radius = int(chart["hover_circle_radius"])
        self.phase_transition_line_color = QColor(*chart["phase_transition_line_color"])
        self.phase_transition_line_width = int(chart["phase_transition_line_width"])
        self.phase_transition_line_style = self._pen_style(str(chart["phase_transition_line_style"]))
        self.white_data: List[Tuple[int, float]] = []
        self.black_data: List[Tuple[int, float]] = []
        self._available_plys: List[int] = []
        self.max_ply = 0
        self.current_ply = 0
        self.opening_end = 0
        self.middlegame_end = 0
        self._navigate_to_ply_callback: Optional[Callable[[int], None]] = None
        self._hover_callback: Optional[Callable[[Optional[int], QRect], None]] = None
        self._hover_ply: Optional[int] = None
        self.setFixedHeight(self._height)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMouseTracking(True)

    def set_navigation_callback(self, callback: Optional[Callable[[int], None]]) -> None:
        self._navigate_to_ply_callback = callback

    def set_hover_callback(
        self,
        callback: Optional[Callable[[Optional[int], QRect], None]],
    ) -> None:
        """Set callback invoked with the hovered ply and a global anchor rect."""
        self._hover_callback = callback

    @staticmethod
    def _pen_style(style: str) -> Qt.PenStyle:
        name = style.strip().lower()
        if name == "dotted":
            return Qt.PenStyle.DotLine
        if name == "dash_dot":
            return Qt.PenStyle.DashDotLine
        if name == "solid":
            return Qt.PenStyle.SolidLine
        return Qt.PenStyle.DashLine

    def set_phase_boundaries(self, opening_end: int, middlegame_end: int) -> None:
        if self.opening_end != opening_end or self.middlegame_end != middlegame_end:
            self.opening_end = int(opening_end)
            self.middlegame_end = int(middlegame_end)
            self.update()

    def set_series(self, series: RemainingTimeSeries) -> None:
        self.white_data = list(series.white)
        self.black_data = list(series.black)
        plys = {ply for ply, _ in self.white_data}
        plys.update(ply for ply, _ in self.black_data)
        self._available_plys = sorted(plys)
        self.max_ply = max(self._available_plys) if self._available_plys else 0
        self._hover_ply = None
        self.update()

    def set_current_ply(self, ply: int) -> None:
        if self.current_ply != ply:
            self.current_ply = ply
            self.update()

    def _axis_font(self) -> QFont:
        return QFont(self.font_family, self.font_size)

    def _plot_rect(self) -> Tuple[float, float, float, float, float, float]:
        font = self._axis_font()
        fm = QFontMetrics(font)
        widest = 0
        _y_min, _y_max, ticks = self._y_axis()
        for value in ticks:
            widest = max(widest, fm.horizontalAdvance(format_clock_time(value, self._clock_cfg)))
        left = float(max(self.padding[0], widest + self.y_axis_label_spacing))
        top = float(self.padding[1])
        if self.show_legend:
            top += float(fm.height() + self.legend_pad)
        right = float(self.width() - self.padding[2])
        bottom = float(self.height() - self.padding[3])
        return left, top, right, bottom, max(0.0, right - left), max(0.0, bottom - top)

    def _x_to_pixel(self, ply: int, left: float, graph_width: float) -> float:
        if self.max_ply <= 0:
            return left
        return left + (float(ply) / float(self.max_ply)) * graph_width

    def _y_axis(self) -> Tuple[float, float, List[float]]:
        values = [seconds for _ply, seconds in self.white_data]
        values.extend(seconds for _ply, seconds in self.black_data)
        return remaining_time_y_axis(
            values,
            buffer_fraction=self._y_axis_buffer_fraction,
            min_buffer_seconds=self._y_axis_min_buffer_seconds,
            tick_count=self._y_tick_count,
            step_seconds=self._y_axis_steps_seconds,
        )

    def _snap_ply_at_x(self, x: float, left: float, graph_width: float) -> Optional[int]:
        if not self._available_plys:
            return None
        best: Optional[int] = None
        best_dist = float("inf")
        for ply in self._available_plys:
            dist = abs(self._x_to_pixel(ply, left, graph_width) - x)
            if best is None or dist < best_dist - 1e-6 or (
                abs(dist - best_dist) <= 1e-6 and ply > best
            ):
                best = ply
                best_dist = dist
        return best

    def _clear_hover(self) -> None:
        had = self._hover_ply is not None
        self._hover_ply = None
        if self._hover_callback is not None:
            self._hover_callback(None, QRect())
        if had:
            self.update()

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if not self._navigate_to_ply_callback or not self._available_plys:
            super().mousePressEvent(event)
            return
        left, top, right, bottom, graph_width, _graph_height = self._plot_rect()
        if graph_width <= 0:
            super().mousePressEvent(event)
            return
        x = float(event.position().x())
        y = float(event.position().y())
        if x < left or x > right or y < top or y > bottom:
            super().mousePressEvent(event)
            return
        ply = self._snap_ply_at_x(x, left, graph_width)
        if ply is None:
            super().mousePressEvent(event)
            return
        self._navigate_to_ply_callback(ply)
        event.accept()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        super().mouseMoveEvent(event)
        if not self._available_plys:
            self._clear_hover()
            return
        left, top, right, bottom, graph_width, _graph_height = self._plot_rect()
        if graph_width <= 0:
            self._clear_hover()
            return
        x = float(event.position().x())
        y = float(event.position().y())
        if x < left or x > right or y < top or y > bottom:
            self._clear_hover()
            return
        ply = self._snap_ply_at_x(x, left, graph_width)
        if ply is None:
            self._clear_hover()
            return
        ply_changed = ply != self._hover_ply
        self._hover_ply = ply
        if self._hover_callback is not None:
            if ply <= 0:
                self._hover_callback(None, QRect())
            else:
                point = event.globalPosition().toPoint()
                self._hover_callback(ply, QRect(point.x(), point.y(), 1, 1))
        if ply_changed:
            self.update()

    def leaveEvent(self, event) -> None:
        super().leaveEvent(event)
        self._clear_hover()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.fillRect(0, 0, self.width(), self.height(), self.background_color)
        if not self._available_plys:
            return

        left, top, right, bottom, graph_width, graph_height = self._plot_rect()
        if graph_width <= 0 or graph_height <= 0:
            return

        y_min, y_max, ticks = self._y_axis()
        font = self._axis_font()
        painter.setFont(font)
        fm = QFontMetrics(font)

        painter.setPen(QPen(self.axis_color, 1))
        painter.drawLine(int(left), int(top), int(left), int(bottom))
        painter.drawLine(int(left), int(bottom), int(right), int(bottom))

        for value in ticks:
            y = bottom - remaining_time_axis_fraction(value, y_min, y_max) * graph_height
            painter.setPen(QPen(self.grid_color, 1, Qt.PenStyle.DotLine))
            painter.drawLine(int(left), int(y), int(right), int(y))
            painter.setPen(self.text_color)
            label = format_clock_time(value, self._clock_cfg)
            painter.drawText(
                int(left - fm.horizontalAdvance(label) - self.y_axis_label_spacing),
                int(y + fm.ascent() / 2),
                label,
            )

        scored_moves = sorted({ply_to_fullmove(ply) for ply in self._available_plys if ply > 0})
        desired = max(self.min_move_labels, int(graph_width / max(1, self.min_label_spacing)))
        step = max(1, int(math.ceil(len(scored_moves) / float(desired)))) if scored_moves else 1
        last_label_x: Optional[float] = None
        for move in scored_moves[::step]:
            ply = min(self.max_ply, move * 2)
            x = self._x_to_pixel(ply, left, graph_width)
            label = str(move)
            if last_label_x is not None and abs(x - last_label_x) < self.min_label_spacing:
                continue
            painter.setPen(self.text_color)
            painter.drawText(
                int(x - fm.horizontalAdvance(label) / 2),
                int(bottom + fm.height() + self.x_axis_label_spacing),
                label,
            )
            last_label_x = x

        def y_for(seconds: float) -> float:
            return bottom - remaining_time_axis_fraction(seconds, y_min, y_max) * graph_height

        def draw_series(data: List[Tuple[int, float]], color: QColor) -> List[QPointF]:
            points: List[QPointF] = []
            for ply, seconds in data:
                points.append(QPointF(self._x_to_pixel(ply, left, graph_width), y_for(float(seconds))))
            if len(points) == 1:
                painter.setPen(QPen(color, self.line_width))
                painter.setBrush(QBrush(color))
                painter.drawEllipse(points[0], float(self.line_width), float(self.line_width))
                painter.setBrush(Qt.BrushStyle.NoBrush)
                return points
            painter.setPen(QPen(color, self.line_width))
            for index in range(len(points) - 1):
                painter.drawLine(points[index], points[index + 1])
            return points

        black_points = draw_series(self.black_data, self.black_line_color)
        white_points = draw_series(self.white_data, self.white_line_color)

        last_move = max(
            (ply_to_fullmove(ply) for ply in self._available_plys if ply > 0),
            default=0,
        )
        for move_end in (self.opening_end, self.middlegame_end):
            if not move_end or move_end <= 0 or (last_move > 0 and move_end >= last_move):
                continue
            x = self._x_to_pixel(min(self.max_ply, int(move_end) * 2), left, graph_width)
            if left - 1 <= x <= right + 1:
                painter.setPen(
                    QPen(
                        self.phase_transition_line_color,
                        self.phase_transition_line_width,
                        self.phase_transition_line_style,
                    )
                )
                painter.drawLine(int(x), int(top), int(x), int(bottom))

        if self.current_ply >= 0 and self.max_ply >= 0:
            x = self._x_to_pixel(self.current_ply, left, graph_width)
            if left - 1 <= x <= right + 1:
                painter.setPen(QPen(self.current_move_line_color, self.current_move_line_width))
                painter.drawLine(int(x), int(top), int(x), int(bottom))

        if self._hover_ply is not None:
            hx = self._x_to_pixel(self._hover_ply, left, graph_width)
            radius = float(self._hover_circle_radius)
            for points, color in (
                (black_points, self.black_line_color),
                (white_points, self.white_line_color),
            ):
                hy = self._y_on_polyline(points, hx)
                if hy is None:
                    continue
                painter.setPen(QPen(color, self.line_width))
                painter.setBrush(QBrush(self.background_color))
                painter.drawEllipse(QPointF(hx, hy), radius, radius)
            painter.setBrush(Qt.BrushStyle.NoBrush)

        if self.show_legend:
            legend_font = QFont(self.font_family, self.font_size)
            painter.setFont(legend_font)
            lfm = QFontMetrics(legend_font)
            legend_w = (
                self.legend_swatch
                + self.legend_gap
                + lfm.horizontalAdvance(self._white_label)
                + self.legend_gap
                + self.legend_swatch
                + self.legend_gap
                + lfm.horizontalAdvance(self._black_label)
            )
            lx = int(right - legend_w)
            ly = int(self.legend_pad + lfm.ascent())
            painter.setPen(QPen(self.white_line_color, self.line_width))
            painter.drawLine(lx, ly - self.line_width, lx + self.legend_swatch, ly - self.line_width)
            painter.setPen(self.text_color)
            painter.drawText(lx + self.legend_swatch + self.legend_gap, ly, self._white_label)
            bx = lx + self.legend_swatch + self.legend_gap + lfm.horizontalAdvance(self._white_label) + self.legend_gap
            painter.setPen(QPen(self.black_line_color, self.line_width))
            painter.drawLine(bx, ly - self.line_width, bx + self.legend_swatch, ly - self.line_width)
            painter.setPen(self.text_color)
            painter.drawText(bx + self.legend_swatch + self.legend_gap, ly, self._black_label)

    @staticmethod
    def _y_on_polyline(points: List[QPointF], x: float) -> Optional[float]:
        if not points:
            return None
        if len(points) == 1 or x <= points[0].x():
            return float(points[0].y())
        for index in range(len(points) - 1):
            x0 = float(points[index].x())
            x1 = float(points[index + 1].x())
            y0 = float(points[index].y())
            y1 = float(points[index + 1].y())
            if x0 <= x <= x1 or x1 <= x <= x0:
                if abs(x1 - x0) <= 1e-6:
                    return y1
                t = (x - x0) / (x1 - x0)
                return y0 + t * (y1 - y0)
        return float(points[-1].y())


class AccuracyCurveWidget(QWidget):
    """Running accuracy for White and Black over plies, with phase demarcation lines."""

    def __init__(self, config: Dict[str, Any], parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.config = config
        ui_config = config.get("ui", {})
        panel_config = ui_config.get("panels", {}).get("detail", {})
        summary_config = panel_config.get("summary", {})
        chart_config = summary_config.get("accuracy_curve", {})
        eval_config = summary_config.get("evaluation_graph", {})

        self._height = int(chart_config.get("height", 160))
        self.background_color = QColor(*chart_config.get("background_color", [30, 30, 35]))
        self.grid_color = QColor(*chart_config.get("grid_color", [60, 60, 65]))
        self.white_line_color = QColor(*chart_config.get("white_line_color", [255, 255, 255]))
        self.black_line_color = QColor(*chart_config.get("black_line_color", [200, 130, 130]))
        self.line_width = int(chart_config.get("line_width", 2))
        self.text_color = QColor(*chart_config.get("text_color", [200, 200, 200]))
        self.axis_color = QColor(*chart_config.get("axis_color", [150, 150, 150]))
        self.padding = chart_config.get("padding", [40, 16, 20, 36])
        self.font_family = resolve_font_family(chart_config.get("font_family", "Helvetica Neue"))
        self.font_size = int(scale_font_size(chart_config.get("font_size", 10)))
        self.min_font_size = int(scale_font_size(chart_config.get("min_font_size", 8)))
        self.min_grid_spacing = int(chart_config.get("min_grid_spacing", 30))
        self.min_grid_lines = int(chart_config.get("min_grid_lines", 3))
        self.y_axis_label_spacing = int(chart_config.get("y_axis_label_spacing", 5))
        self.x_axis_label_spacing = int(chart_config.get("x_axis_label_spacing", 5))
        self.min_label_spacing = int(chart_config.get("min_label_spacing", 40))
        self.min_move_labels = int(chart_config.get("min_move_labels", 3))
        self._y_padding_pct = float(chart_config.get("y_padding_pct", 0.05))
        self._y_min_range = float(chart_config.get("y_min_range", 5.0))
        self.show_legend = bool(chart_config.get("show_legend", True))
        self._x_scale = AccuracyProgressXScale.from_move_numbers([], enabled=True)
        self._x_domain: Tuple[float, float] = (0.0, 1.0)

        def _pen_style(style: str, default: Qt.PenStyle = Qt.PenStyle.DashLine) -> Qt.PenStyle:
            s = (style or "").strip().lower()
            if s == "dotted":
                return Qt.PenStyle.DotLine
            if s == "dash_dot":
                return Qt.PenStyle.DashDotLine
            if s == "solid":
                return Qt.PenStyle.SolidLine
            if s == "dashed":
                return Qt.PenStyle.DashLine
            return default

        # Prefer accuracy_curve phase line keys; fall back to evaluation_graph.
        phase_color = chart_config.get(
            "phase_transition_line_color",
            eval_config.get("phase_transition_line_color", [100, 150, 255]),
        )
        self.phase_transition_line_color = QColor(*phase_color)
        self.phase_transition_line_width = int(
            chart_config.get(
                "phase_transition_line_width",
                eval_config.get("phase_transition_line_width", 2),
            )
        )
        self.phase_transition_line_style = _pen_style(
            str(
                chart_config.get(
                    "phase_transition_line_style",
                    eval_config.get("phase_transition_line_style", "dashed"),
                )
            )
        )

        # Vertical marker at the end of the compressed opening strip.
        compression_color = chart_config.get(
            "compression_end_line_color",
            chart_config.get("text_color", [150, 150, 150]),
        )
        self.compression_end_line_color = QColor(*compression_color)
        self.compression_end_line_width = int(
            chart_config.get("compression_end_line_width", 1)
        )
        self.compression_end_line_style = _pen_style(
            str(chart_config.get("compression_end_line_style", "dashed"))
        )

        current_color = chart_config.get(
            "current_move_line_color",
            eval_config.get("current_move_line_color", [255, 255, 0]),
        )
        self.current_move_line_color = QColor(*current_color)
        self.current_move_line_width = int(
            chart_config.get(
                "current_move_line_width",
                eval_config.get("current_move_line_width", 2),
            )
        )
        self._hover_circle_radius = int(chart_config.get("hover_circle_radius", 6))

        self.white_data: List[Tuple[int, float]] = []
        self.black_data: List[Tuple[int, float]] = []
        self._available_plys: List[int] = []
        self.max_ply: int = 0
        self.current_ply: int = 0
        self.opening_end: int = 0
        self.middlegame_end: int = 0
        self._navigate_to_ply_callback: Optional[Callable[[int], None]] = None
        self._hover_callback: Optional[Callable[[Optional[int], QRect], None]] = None
        self._hover_ply: Optional[int] = None

        self.setFixedHeight(self._height)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMouseTracking(True)

    def set_navigation_callback(self, callback: Optional[Callable[[int], None]]) -> None:
        self._navigate_to_ply_callback = callback

    def set_hover_callback(
        self,
        callback: Optional[Callable[[Optional[int], QRect], None]],
    ) -> None:
        """Set callback invoked with the hovered ply and a global anchor rect."""
        self._hover_callback = callback

    def set_data(
        self,
        white_data: List[Tuple[int, float]],
        black_data: List[Tuple[int, float]],
    ) -> None:
        self.white_data = list(white_data or [])
        self.black_data = list(black_data or [])
        plys = {ply for ply, _ in self.white_data}
        plys.update(ply for ply, _ in self.black_data)
        self._available_plys = sorted(plys)
        self.max_ply = max(self._available_plys) if self._available_plys else 0
        self._x_scale = AccuracyProgressXScale.from_curve_points(
            self.white_data, self.black_data, config=self.config
        )
        max_move = max((ply_to_fullmove(p) for p in self._available_plys), default=1)
        self._x_domain = self._x_scale.domain(max_move)
        self._hover_ply = None
        self.update()

    def set_phase_boundaries(self, opening_end: int, middlegame_end: int) -> None:
        if self.opening_end != opening_end or self.middlegame_end != middlegame_end:
            self.opening_end = opening_end
            self.middlegame_end = middlegame_end
            self.update()

    def set_current_ply(self, ply: int) -> None:
        if self.current_ply != ply:
            self.current_ply = ply
            self.update()

    def _accuracy_range(self) -> Tuple[float, float]:
        accs = [acc for _, acc in self.white_data]
        accs.extend(acc for _, acc in self.black_data)
        if not accs:
            return 0.0, 100.0
        lo, hi = min(accs), max(accs)
        r = hi - lo
        if r < self._y_min_range:
            mid = (lo + hi) / 2.0
            half = self._y_min_range / 2.0
            lo, hi = mid - half, mid + half
            r = self._y_min_range
        pad = max(2.0, r * self._y_padding_pct)
        return max(0.0, lo - pad), min(100.0, hi + pad)

    def _plot_rect(self) -> Tuple[float, float, float, float, float, float]:
        width = self.width()
        height = self.height()
        left = float(self.padding[0])
        top = float(self.padding[1])
        right = float(width - self.padding[2])
        bottom = float(height - self.padding[3])
        return left, top, right, bottom, right - left, bottom - top

    def _x_to_pixel(self, plot_x: float, left: float, graph_width: float) -> float:
        x0, x1 = self._x_domain
        span = max(1e-6, x1 - x0)
        return left + ((plot_x - x0) / span) * graph_width

    def _legend_y_samples(
        self,
        *,
        left: float,
        top: float,
        bottom: float,
        graph_width: float,
        graph_height: float,
        min_acc: float,
        acc_range: float,
        zone_left: float,
    ) -> List[float]:
        """Y pixel samples of series points/segments that enter the legend's right-hand zone."""

        def y_for(acc: float) -> float:
            y = bottom - ((float(acc) - min_acc) / acc_range * graph_height)
            return max(top, min(bottom, y))

        samples: List[float] = []
        for data in (self.white_data, self.black_data):
            if not data:
                continue
            sorted_data = sorted(data, key=lambda item: item[0])
            prev_xy: Optional[Tuple[float, float]] = None
            for ply, acc in sorted_data:
                x = self._x_to_pixel(self._x_scale.plot_x_for_ply(ply), left, graph_width)
                y = y_for(acc)
                if x >= zone_left:
                    samples.append(y)
                if prev_xy is not None:
                    x0, y0 = prev_xy
                    # Segment crosses into the legend zone — sample at the boundary.
                    if x0 < zone_left <= x and abs(x - x0) > 1e-6:
                        t = (zone_left - x0) / (x - x0)
                        samples.append(y0 + t * (y - y0))
                prev_xy = (x, y)
        return samples

    @staticmethod
    def _legend_prefers_bottom(
        samples: List[float],
        *,
        top: float,
        bottom: float,
        legend_band_height: float,
    ) -> bool:
        """True when the top-right is busier than the bottom-right."""
        return accuracy_legend_prefers_bottom(
            samples,
            top=top,
            bottom=bottom,
            legend_band_height=legend_band_height,
        )

    def _y_for_accuracy(
        self,
        acc: float,
        top: float,
        bottom: float,
        graph_height: float,
        min_acc: float,
        acc_range: float,
    ) -> float:
        y = bottom - ((float(acc) - min_acc) / acc_range * graph_height)
        return max(top, min(bottom, y))

    @staticmethod
    def _series_point_at_move(
        data: List[Tuple[int, float]], move: int
    ) -> Optional[Tuple[int, float]]:
        for ply, acc in data:
            if ply_to_fullmove(int(ply)) == int(move):
                return int(ply), float(acc)
        return None

    def _snap_ply_at(
        self,
        x: float,
        y: float,
        left: float,
        top: float,
        bottom: float,
        graph_width: float,
        graph_height: float,
    ) -> Optional[int]:
        """Snap to the nearest full-move, then to the nearer White or Black line."""
        if not self._available_plys or graph_width <= 0 or graph_height <= 0:
            return None
        best_move: Optional[int] = None
        best_x_dist = float("inf")
        for ply in self._available_plys:
            dist = abs(
                self._x_to_pixel(self._x_scale.plot_x_for_ply(ply), left, graph_width) - x
            )
            if dist < best_x_dist - 1e-6:
                best_x_dist = dist
                best_move = ply_to_fullmove(ply)
        if best_move is None:
            return None

        min_acc, max_acc = self._accuracy_range()
        acc_range = max(max_acc - min_acc, 1.0)
        candidates: List[Tuple[float, int]] = []
        for data in (self.white_data, self.black_data):
            point = self._series_point_at_move(data, best_move)
            if point is None:
                continue
            ply, acc = point
            series_y = self._y_for_accuracy(
                acc, top, bottom, graph_height, min_acc, acc_range
            )
            candidates.append((abs(series_y - y), ply))
        if not candidates:
            return None
        candidates.sort(key=lambda item: (item[0], -item[1]))
        return candidates[0][1]

    @staticmethod
    def _accuracy_at_move(
        data: List[Tuple[int, float]], move: int
    ) -> Optional[float]:
        exact: Optional[float] = None
        before: Optional[float] = None
        before_move = -1
        for point_ply, acc in data:
            point_move = ply_to_fullmove(int(point_ply))
            if point_move == move:
                exact = float(acc)
            elif point_move < move and point_move >= before_move:
                before_move = point_move
                before = float(acc)
        return exact if exact is not None else before

    def _series_pixel_points(
        self,
        data: List[Tuple[int, float]],
        left: float,
        graph_width: float,
        y_for_acc: Callable[[float], float],
    ) -> List[QPointF]:
        points: List[QPointF] = []
        for ply, acc in sorted(data, key=lambda item: item[0]):
            x = self._x_to_pixel(self._x_scale.plot_x_for_ply(ply), left, graph_width)
            points.append(QPointF(x, y_for_acc(float(acc))))
        return points

    @staticmethod
    def _y_on_polyline(points: List[QPointF], x: float) -> Optional[float]:
        if not points:
            return None
        if len(points) == 1 or x <= points[0].x():
            return float(points[0].y())
        for i in range(len(points) - 1):
            x0 = float(points[i].x())
            x1 = float(points[i + 1].x())
            y0 = float(points[i].y())
            y1 = float(points[i + 1].y())
            if x0 <= x <= x1 or x1 <= x <= x0:
                if abs(x1 - x0) <= 1e-6:
                    return y1
                t = (x - x0) / (x1 - x0)
                return y0 + t * (y1 - y0)
        return float(points[-1].y())

    def _clear_hover(self) -> None:
        had = self._hover_ply is not None
        self._hover_ply = None
        if self._hover_callback is not None:
            self._hover_callback(None, QRect())
        if had:
            self.update()

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if not self._navigate_to_ply_callback or not self._available_plys:
            super().mousePressEvent(event)
            return
        left, top, right, bottom, graph_width, graph_height = self._plot_rect()
        if graph_width <= 0 or graph_height <= 0:
            super().mousePressEvent(event)
            return
        x = float(event.position().x())
        y = float(event.position().y())
        if x < left or x > right or y < top or y > bottom:
            super().mousePressEvent(event)
            return
        ply = self._snap_ply_at(x, y, left, top, bottom, graph_width, graph_height)
        if ply is None:
            super().mousePressEvent(event)
            return
        self._navigate_to_ply_callback(ply)
        event.accept()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        super().mouseMoveEvent(event)
        if not self._available_plys:
            self._clear_hover()
            return
        left, top, right, bottom, graph_width, graph_height = self._plot_rect()
        if graph_width <= 0 or graph_height <= 0:
            self._clear_hover()
            return
        x = float(event.position().x())
        y = float(event.position().y())
        if x < left or x > right or y < top or y > bottom:
            self._clear_hover()
            return
        ply = self._snap_ply_at(x, y, left, top, bottom, graph_width, graph_height)
        if ply is None:
            self._clear_hover()
            return
        ply_changed = ply != self._hover_ply
        self._hover_ply = ply
        if self._hover_callback is not None:
            if ply <= 0:
                self._hover_callback(None, QRect())
            else:
                point = event.globalPosition().toPoint()
                self._hover_callback(ply, QRect(point.x(), point.y(), 1, 1))
        if ply_changed:
            self.update()

    def leaveEvent(self, event) -> None:
        super().leaveEvent(event)
        self._clear_hover()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        width = self.width()
        height = self.height()
        painter.fillRect(0, 0, width, height, self.background_color)

        if not self._available_plys or (not self.white_data and not self.black_data):
            painter.setPen(self.text_color)
            painter.setFont(QFont(self.font_family, self.font_size))
            painter.drawText(
                QRect(0, 0, width, height),
                Qt.AlignmentFlag.AlignCenter,
                "No accuracy data",
            )
            return

        left, top, right, bottom, graph_width, graph_height = self._plot_rect()
        if graph_width <= 0 or graph_height <= 0:
            return

        min_acc, max_acc = self._accuracy_range()
        acc_range = max_acc - min_acc
        if acc_range <= 0:
            acc_range = 1.0

        font = QFont(self.font_family, self.font_size)
        painter.setFont(font)
        fm = QFontMetrics(font)

        # Axes
        painter.setPen(QPen(self.axis_color, 1))
        painter.drawLine(int(left), int(top), int(left), int(bottom))
        painter.drawLine(int(left), int(bottom), int(right), int(bottom))

        # Horizontal grid + Y labels
        painter.setPen(self.text_color)
        approx_lines = max(self.min_grid_lines, int(graph_height / max(1, self.min_grid_spacing)))
        step_candidates = (1, 2, 5, 10, 20, 25)
        step = 10
        for candidate in step_candidates:
            if (acc_range / candidate) <= approx_lines + 1:
                step = candidate
                break
        y_start = int(math.floor(min_acc / step) * step)
        y_end = int(math.ceil(max_acc / step) * step)
        for value in range(y_start, y_end + 1, step):
            if value < min_acc - 0.01 or value > max_acc + 0.01:
                continue
            y = bottom - ((value - min_acc) / acc_range * graph_height)
            painter.setPen(QPen(self.grid_color, 1, Qt.PenStyle.DotLine))
            painter.drawLine(int(left), int(y), int(right), int(y))
            painter.setPen(self.text_color)
            label = f"{value}%"
            painter.drawText(
                int(left - fm.horizontalAdvance(label) - self.y_axis_label_spacing),
                int(y + fm.height() / 2 - 2),
                label,
            )

        # X-axis marks (compressed opening label + sampled move numbers)
        scored_moves = sorted(
            {ply_to_fullmove(p) for p in self._available_plys if ply_to_fullmove(p) > 0}
        )
        desired = max(self.min_move_labels, int(graph_width / max(1, self.min_label_spacing)))
        axis_marks = AccuracyProgressXScale.filter_overlapping_axis_marks(
            self._x_scale.axis_marks(scored_moves, desired_count=desired),
            x_to_pixel=lambda plot_x: self._x_to_pixel(plot_x, left, graph_width),
            text_width=lambda label: float(fm.horizontalAdvance(label)),
            min_gap_px=6.0,
        )
        for plot_x, label in axis_marks:
            x = self._x_to_pixel(plot_x, left, graph_width)
            painter.setPen(self.text_color)
            painter.drawText(
                int(x - fm.horizontalAdvance(label) / 2),
                int(bottom + fm.height() + self.x_axis_label_spacing),
                label,
            )

        def _y_for_acc(acc: float) -> float:
            y = bottom - ((acc - min_acc) / acc_range * graph_height)
            return max(top, min(bottom, y))

        def _draw_series(data: List[Tuple[int, float]], color: QColor) -> None:
            if len(data) < 1:
                return
            sorted_data = sorted(data, key=lambda item: item[0])
            points: List[QPointF] = []
            for ply, acc in sorted_data:
                x = self._x_to_pixel(self._x_scale.plot_x_for_ply(ply), left, graph_width)
                y = _y_for_acc(float(acc))
                points.append(QPointF(x, y))
            if len(points) == 1:
                painter.setPen(QPen(color, self.line_width))
                painter.drawEllipse(points[0], 2.5, 2.5)
                return
            painter.setPen(QPen(color, self.line_width))
            for i in range(len(points) - 1):
                painter.drawLine(points[i], points[i + 1])

        # Series start at first scored (non-book) move; compressed strip stays empty.
        _draw_series(self.black_data, self.black_line_color)
        _draw_series(self.white_data, self.white_line_color)

        # Vertical dashed marker where the compressed opening strip ends.
        if self._x_scale.is_compressed:
            x = self._x_to_pixel(float(self._x_scale.compressed_units), left, graph_width)
            if left - 1 <= x <= right + 1:
                painter.setPen(
                    QPen(
                        self.compression_end_line_color,
                        self.compression_end_line_width,
                        self.compression_end_line_style,
                    )
                )
                painter.drawLine(int(x), int(top), int(x), int(bottom))

        # Phase transition lines in compressed plot space.
        # Skip boundaries that sit on/after the last scored move (redundant at chart edge).
        last_move = max(
            (ply_to_fullmove(p) for p in self._available_plys if ply_to_fullmove(p) > 0),
            default=0,
        )
        for move_end in (self.opening_end, self.middlegame_end):
            if not move_end or move_end <= 0 or (last_move > 0 and move_end >= last_move):
                continue
            x = self._x_to_pixel(self._x_scale.plot_x(move_end), left, graph_width)
            if left - 1 <= x <= right + 1:
                painter.setPen(
                    QPen(
                        self.phase_transition_line_color,
                        self.phase_transition_line_width,
                        self.phase_transition_line_style,
                    )
                )
                painter.drawLine(int(x), int(top), int(x), int(bottom))

        if self.current_ply >= 0:
            x = self._x_to_pixel(
                self._x_scale.plot_x_for_ply(self.current_ply), left, graph_width
            )
            if left - 1 <= x <= right + 1:
                painter.setPen(QPen(self.current_move_line_color, self.current_move_line_width))
                painter.drawLine(int(x), int(top), int(x), int(bottom))

        if self._hover_ply is not None:
            hx = self._x_to_pixel(
                self._x_scale.plot_x_for_ply(self._hover_ply), left, graph_width
            )
            if left - 1 <= hx <= right + 1:
                radius = float(max(2, self._hover_circle_radius))
                hover_is_white = int(self._hover_ply) % 2 == 1
                data = self.white_data if hover_is_white else self.black_data
                color = self.white_line_color if hover_is_white else self.black_line_color
                hy = self._y_on_polyline(
                    self._series_pixel_points(data, left, graph_width, _y_for_acc),
                    hx,
                )
                if hy is not None:
                    painter.setPen(QPen(color, max(2, self.line_width)))
                    painter.setBrush(QBrush(self.background_color))
                    painter.drawEllipse(QPointF(hx, hy), radius, radius)
                painter.setBrush(Qt.BrushStyle.NoBrush)

        if self.show_legend:
            legend_font = QFont(self.font_family, max(self.min_font_size, self.font_size - 1))
            painter.setFont(legend_font)
            lfm = QFontMetrics(legend_font)
            gap = 10
            swatch = 12
            pad = 6
            white_label = "White"
            black_label = "Black"
            legend_w = (
                swatch
                + 4
                + lfm.horizontalAdvance(white_label)
                + gap
                + swatch
                + 4
                + lfm.horizontalAdvance(black_label)
            )
            legend_h = lfm.height()
            band_h = legend_h + 2 * pad
            lx = int(right - legend_w - pad)
            zone_left = right - legend_w - 2 * pad
            samples = self._legend_y_samples(
                left=left,
                top=top,
                bottom=bottom,
                graph_width=graph_width,
                graph_height=graph_height,
                min_acc=min_acc,
                acc_range=acc_range,
                zone_left=zone_left,
            )
            prefer_bottom = self._legend_prefers_bottom(
                samples, top=top, bottom=bottom, legend_band_height=band_h
            )
            if prefer_bottom:
                rect_top = int(bottom - band_h)
                ly = int(rect_top + pad + lfm.ascent() - 2)
            else:
                rect_top = int(top + 2)
                ly = int(top + lfm.ascent() + pad)
            # Solid backdrop so series lines cannot cross the labels.
            bg = QColor(self.background_color)
            bg.setAlpha(235)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(bg)
            painter.drawRoundedRect(
                int(lx - pad),
                rect_top,
                int(legend_w + 2 * pad),
                int(band_h - 2),
                4,
                4,
            )
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(self.white_line_color, self.line_width))
            painter.drawLine(lx, ly - 3, lx + swatch, ly - 3)
            painter.setPen(self.text_color)
            painter.drawText(lx + swatch + 4, ly, white_label)
            bx = lx + swatch + 4 + lfm.horizontalAdvance(white_label) + gap
            painter.setPen(QPen(self.black_line_color, self.line_width))
            painter.drawLine(bx, ly - 3, bx + swatch, ly - 3)
            painter.setPen(self.text_color)
            painter.drawText(bx + swatch + 4, ly, black_label)


PIE_CLASSIFICATION_CATEGORY_ORDER: Tuple[str, ...] = (
    "Book Move",
    "Brilliant",
    "Best Move",
    "Good Move",
    "Inaccuracy",
    "Mistake",
    "Miss",
    "Blunder",
)

PHASE_ACCURACY_BAR_ORDER: Tuple[str, ...] = ("Opening", "Middlegame", "Endgame")


class PhaseAccuracyBarChartWidget(QWidget):
    """Dual-ring phase meters: Opening / Middlegame / Endgame with White (outer) & Black (inner)."""

    def __init__(self, config: Dict[str, Any], parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.config = config
        ui_config = config.get("ui", {})
        panel_config = ui_config.get("panels", {}).get("detail", {})
        summary_config = panel_config.get("summary", {})
        chart_config = summary_config.get("phase_accuracy_bar_chart", {})
        curve_config = summary_config.get("accuracy_curve", {})

        self._height = int(chart_config.get("height", 176))
        self.background_color = QColor(
            *chart_config.get(
                "background_color",
                curve_config.get("background_color", [30, 30, 35]),
            )
        )
        self.grid_color = QColor(
            *chart_config.get("grid_color", curve_config.get("grid_color", [60, 60, 65]))
        )
        self.text_color = QColor(
            *chart_config.get("text_color", curve_config.get("text_color", [200, 200, 200]))
        )
        self.white_ring_color = QColor(
            *chart_config.get(
                "white_bar_color",
                curve_config.get("white_line_color", [255, 255, 255]),
            )
        )
        self.black_ring_color = QColor(
            *chart_config.get(
                "black_bar_color",
                curve_config.get("black_line_color", [200, 130, 130]),
            )
        )
        self.padding = chart_config.get("padding", [16, 8, 16, 8])
        self.meter_spacing = int(chart_config.get("meter_spacing", 14))
        self.ring_stroke = float(chart_config.get("ring_stroke", 7.0))
        self.ring_gap = float(chart_config.get("ring_gap", 5.0))
        self.track_alpha = float(chart_config.get("track_alpha", 0.2))
        self.track_alpha = max(0.05, min(0.5, self.track_alpha))
        self.show_legend = bool(chart_config.get("show_legend", False))
        self.show_value_labels = bool(chart_config.get("show_value_labels", True))
        self.font_family = resolve_font_family(
            chart_config.get("font_family", curve_config.get("font_family", "Helvetica Neue"))
        )
        self.font_size = int(
            scale_font_size(chart_config.get("font_size", curve_config.get("font_size", 10)))
        )
        self.min_font_size = int(
            scale_font_size(chart_config.get("min_font_size", curve_config.get("min_font_size", 8)))
        )
        self._delta_font_size = int(
            scale_font_size(chart_config.get("delta_font_size", self.font_size + 3))
        )
        self._white_label = str(chart_config.get("white_legend_label", "White"))
        self._black_label = str(chart_config.get("black_legend_label", "Black"))

        self._white: Dict[str, float] = {}
        self._black: Dict[str, float] = {}
        self._meter_hits: List[Dict[str, Any]] = []
        self._hover_phase: Optional[str] = None

        self.setMinimumHeight(self._height)
        self.setFixedHeight(self._height)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setMouseTracking(True)

    def set_data(self, white: Dict[str, float], black: Dict[str, float]) -> None:
        self._white = {k: float(v) for k, v in (white or {}).items()}
        self._black = {k: float(v) for k, v in (black or {}).items()}
        self.update()

    def _hover_tooltip_text(self, phase: str) -> str:
        wa = float(self._white.get(phase, 0.0))
        ba = float(self._black.get(phase, 0.0))
        delta = wa - ba
        sign = "+" if delta >= 0 else ""
        return (
            f"{phase}\n"
            f"{self._white_label}: {wa:.1f}%\n"
            f"{self._black_label}: {ba:.1f}%\n"
            f"Difference: {sign}{delta:.1f} pp"
        )

    def _phase_at(self, px: float, py: float) -> Optional[str]:
        for hit in self._meter_hits:
            dx = px - float(hit["cx"])
            dy = py - float(hit["cy"])
            if math.hypot(dx, dy) <= float(hit["radius"]):
                return str(hit["phase"])
        return None

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        phase = self._phase_at(event.position().x(), event.position().y())
        changed = phase != self._hover_phase
        self._hover_phase = phase
        if phase:
            QToolTip.showText(
                event.globalPosition().toPoint(),
                self._hover_tooltip_text(phase),
                self,
                QRect(),
                4000,
            )
        else:
            QToolTip.hideText()
        if changed:
            self.update()
        super().mouseMoveEvent(event)

    def leaveEvent(self, event: QEvent) -> None:
        self._hover_phase = None
        QToolTip.hideText()
        self.update()
        super().leaveEvent(event)

    @staticmethod
    def _draw_ring_arc(
        painter: QPainter,
        cx: float,
        cy: float,
        radius: float,
        stroke: float,
        color: QColor,
        accuracy: float,
        track_color: QColor,
    ) -> None:
        rect = QRectF(cx - radius, cy - radius, 2.0 * radius, 2.0 * radius)
        track_pen = QPen(track_color, stroke)
        track_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(track_pen)
        painter.drawEllipse(rect)

        span = max(0.0, min(100.0, accuracy)) / 100.0 * 360.0
        if span <= 0.05:
            return
        arc_pen = QPen(color, stroke)
        arc_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(arc_pen)
        # Qt: 0° at 3 o'clock, positive counter-clockwise. Start at 12 o'clock, sweep clockwise.
        painter.drawArc(rect, 90 * 16, int(-span * 16))

    def paintEvent(self, event) -> None:  # noqa: ARG002
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        width = self.width()
        height = self.height()
        painter.fillRect(0, 0, width, height, self.background_color)

        phases = [p for p in PHASE_ACCURACY_BAR_ORDER if p in self._white or p in self._black]
        if not phases:
            painter.setPen(self.text_color)
            painter.setFont(QFont(self.font_family, self.font_size))
            painter.drawText(QRectF(0, 0, width, height), Qt.AlignmentFlag.AlignCenter, "No data")
            return

        pad_l = float(self.padding[0] if len(self.padding) > 0 else 16)
        pad_t = float(self.padding[1] if len(self.padding) > 1 else 8)
        pad_r = float(self.padding[2] if len(self.padding) > 2 else 16)
        pad_b = float(self.padding[3] if len(self.padding) > 3 else 8)

        font = QFont(self.font_family, self.font_size)
        small = QFont(self.font_family, self.min_font_size)
        delta_font = QFont(self.font_family, self._delta_font_size)
        delta_font.setBold(True)
        fm = QFontMetrics(font)
        sfm = QFontMetrics(small)

        legend_h = float(self.font_size + 12) if self.show_legend else 0.0
        caption_h = float(fm.height() + sfm.height() + 10)
        body_top = pad_t + legend_h
        body_h = max(40.0, height - body_top - pad_b - caption_h)
        body_w = max(1.0, width - pad_l - pad_r)
        n = len(phases)
        cell_w = (body_w - self.meter_spacing * max(0, n - 1)) / max(1, n)
        self._meter_hits = []

        if self.show_legend:
            painter.setFont(font)
            lx = pad_l
            ly = pad_t + 2
            for label, color in (
                (f"{self._white_label} (outer)", self.white_ring_color),
                (f"{self._black_label} (inner)", self.black_ring_color),
            ):
                painter.setPen(QPen(color, 3, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
                painter.drawLine(QPointF(lx, ly + 7), QPointF(lx + 14, ly + 7))
                painter.setPen(self.text_color)
                painter.drawText(int(lx + 18), int(ly + 11), label)
                lx += 18 + fm.horizontalAdvance(label) + 18

        for i, phase in enumerate(phases):
            cell_x = pad_l + i * (cell_w + self.meter_spacing)
            hovered = self._hover_phase == phase
            dimmed = self._hover_phase is not None and not hovered

            cx = cell_x + cell_w / 2.0
            cy = body_top + body_h / 2.0
            max_r = min(cell_w, body_h) / 2.0 - 2.0
            stroke = self.ring_stroke
            outer_r = max_r - stroke / 2.0
            inner_r = outer_r - stroke - self.ring_gap
            if inner_r < stroke:
                inner_r = max(stroke, outer_r * 0.62)
                stroke = min(stroke, (outer_r - inner_r) * 0.45)
            # Hit only the ring disc (not gaps/captions between meters).
            self._meter_hits.append(
                {
                    "phase": phase,
                    "cx": cx,
                    "cy": cy,
                    "radius": outer_r + stroke / 2.0,
                }
            )
            if hovered:
                outer_r *= 1.04
                inner_r *= 1.04

            wa = max(0.0, min(100.0, float(self._white.get(phase, 0.0))))
            ba = max(0.0, min(100.0, float(self._black.get(phase, 0.0))))
            delta = wa - ba

            white_c = QColor(self.white_ring_color)
            black_c = QColor(self.black_ring_color)
            if dimmed:
                white_c.setAlpha(90)
                black_c.setAlpha(90)

            track = QColor(self.grid_color)
            track.setAlphaF(self.track_alpha * (0.45 if dimmed else 1.0))

            self._draw_ring_arc(painter, cx, cy, outer_r, stroke, white_c, wa, track)
            self._draw_ring_arc(painter, cx, cy, inner_r, stroke, black_c, ba, track)

            # Center delta
            sign = "+" if delta >= 0 else ""
            delta_text = f"{sign}{delta:.0f}"
            dcolor = QColor(self.white_ring_color if delta >= 0 else self.black_ring_color)
            if dimmed:
                dcolor.setAlpha(110)
            painter.setFont(delta_font)
            painter.setPen(dcolor)
            dfm = QFontMetrics(delta_font)
            painter.drawText(
                QRectF(cx - 40, cy - dfm.height() / 2.0 - 2, 80, dfm.height() + 4),
                int(Qt.AlignmentFlag.AlignCenter),
                delta_text,
            )
            painter.setFont(small)
            muted = QColor(self.text_color)
            muted.setAlpha(160 if not dimmed else 90)
            painter.setPen(muted)
            painter.drawText(
                QRectF(cx - 40, cy + dfm.height() / 2.0 - 2, 80, sfm.height() + 2),
                int(Qt.AlignmentFlag.AlignCenter),
                "pp",
            )

            # Captions under meter
            label_color = QColor(self.text_color)
            if dimmed:
                label_color.setAlpha(120)
            caption_y = body_top + body_h + 2
            painter.setFont(font)
            painter.setPen(label_color)
            painter.drawText(
                QRectF(cell_x, caption_y, cell_w, fm.height()),
                int(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop),
                phase,
            )
            if self.show_value_labels:
                painter.setFont(small)
                painter.setPen(muted)
                painter.drawText(
                    QRectF(cell_x, caption_y + fm.height(), cell_w, sfm.height() + 2),
                    int(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop),
                    f"{self._white_label[0]} {wa:.0f}%  ·  {self._black_label[0]} {ba:.0f}%",
                )


class PieChartWidget(QWidget):
    """Widget for displaying a pie chart."""

    def __init__(
        self,
        config: Dict[str, Any],
        parent: Optional[QWidget] = None,
        *,
        classification_pie_options: Optional[Dict[str, Any]] = None,
    ) -> None:
        """Initialize the pie chart widget.

        Args:
            config: Configuration dictionary.
            parent: Parent widget.
            classification_pie_options: Optional ``move_classification_pie`` overlay block
                (Player Stats or Game Summary). When unset, behavior matches the legacy single pie.
        """
        super().__init__(parent)
        self.config = config

        ui_config = config.get("ui", {})
        panel_config = ui_config.get("panels", {}).get("detail", {})
        summary_config = panel_config.get("summary", {})
        colors_config = summary_config.get("colors", {})
        pie_chart_config = dict(summary_config.get("pie_chart", {}))

        mcp = classification_pie_options if classification_pie_options is not None else {}
        if "margin" in mcp:
            pie_chart_config["margin"] = mcp["margin"]
        if "minimum_size" in mcp:
            pie_chart_config["minimum_size"] = mcp["minimum_size"]

        self.colors = {
            "book_move": QColor(*colors_config.get("book_move", [150, 150, 150])),
            "brilliant": QColor(*colors_config.get("brilliant", [255, 215, 0])),
            "best_move": QColor(*colors_config.get("best_move", [100, 255, 100])),
            "good_move": QColor(*colors_config.get("good_move", [150, 255, 150])),
            "inaccuracy": QColor(*colors_config.get("inaccuracy", [255, 255, 100])),
            "mistake": QColor(*colors_config.get("mistake", [255, 200, 100])),
            "miss": QColor(*colors_config.get("miss", [200, 100, 255])),
            "blunder": QColor(*colors_config.get("blunder", [255, 100, 100])),
        }

        # Config uses ui.panels.detail.summary.colors.text. Keep backward compatibility
        # with older configs that used "text_color".
        self.text_color = QColor(*colors_config.get("text", colors_config.get("text_color", [220, 220, 220])))
        self.font_family = resolve_font_family(
            summary_config.get("fonts", {}).get("label_font_family", "Helvetica Neue")
        )
        self.font_size = int(scale_font_size(summary_config.get("fonts", {}).get("label_font_size", 11)))

        minimum_size = pie_chart_config.get("minimum_size", [200, 200])
        self.margin = pie_chart_config.get("margin", 20)

        self._slice_border_width = int(pie_chart_config.get("slice_border_width", 1) or 0)
        self._slice_border_width = max(0, min(6, self._slice_border_width))
        self._slice_border_darken = int(pie_chart_config.get("slice_border_darken", 120) or 120)
        self._slice_border_darken = max(100, min(200, self._slice_border_darken))
        self._slice_border_color: Optional[QColor] = None
        _sbc = pie_chart_config.get("slice_border_color")
        if isinstance(_sbc, (list, tuple)) and len(_sbc) >= 3:
            try:
                self._slice_border_color = QColor(int(_sbc[0]), int(_sbc[1]), int(_sbc[2]))
            except (TypeError, ValueError):
                self._slice_border_color = None
        self._opponent_ring_border_width = int(pie_chart_config.get("opponent_ring_border_width", 1) or 0)
        self._opponent_ring_border_width = max(0, min(6, self._opponent_ring_border_width))

        self.data: Dict[str, int] = {}
        self.total: int = 0
        self._opponent_data: Optional[Dict[str, int]] = None

        self._is_player_stats_pie = classification_pie_options is not None
        self._mcp_enabled = bool(mcp.get("enabled", True))
        self._show_opponent_overlay = bool(mcp.get("show_opponent_overlay", True)) and self._mcp_enabled
        self._ring_fraction = float(mcp.get("opponent_ring_width_fraction", 0.22))
        self._ring_fraction = max(0.06, min(0.45, self._ring_fraction))
        self._opp_alpha = float(mcp.get("opponent_overlay_alpha", 0.55))
        self._opp_alpha = max(0.15, min(1.0, self._opp_alpha))
        self._opp_saturation = float(mcp.get("opponent_overlay_saturation", 0.72))
        self._opp_saturation = max(0.0, min(1.0, self._opp_saturation))
        self._min_size_for_overlay = int(mcp.get("min_size_for_overlay", 130))
        self._player_label = str(mcp.get("player_legend_label", "Player"))
        self._opponent_label = str(mcp.get("opponent_legend_label", "Opponents"))
        self._hover_anim_ms = int(mcp.get("hover_overlay_animation_ms", 150))
        self._hover_anim_ms = max(0, min(600, self._hover_anim_ms))
        self._opp_value_factor = float(mcp.get("opponent_overlay_value_factor", 0.58))
        self._opp_value_factor = max(0.2, min(1.0, self._opp_value_factor))
        self._opp_darken = int(mcp.get("opponent_ring_darken", 135))
        self._opp_darken = max(100, min(250, self._opp_darken))

        self._hover_category: Optional[str] = None
        # Category used to draw the opponent ring (kept during shrink-out animation after hover ends).
        self._opponent_ring_category: Optional[str] = None
        self._hover_ring_span_deg: float = 0.0
        self._ring_span_anim = QVariantAnimation(self)
        self._ring_span_anim.setDuration(self._hover_anim_ms)
        self._ring_span_anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._ring_span_anim.valueChanged.connect(self._on_ring_span_anim_value)
        self._ring_span_anim.finished.connect(self._on_ring_span_anim_finished)

        self.setMinimumSize(minimum_size[0], minimum_size[1])
        self.setMouseTracking(False)
        self._sync_mouse_tracking()

    def _on_ring_span_anim_value(self, value: object) -> None:
        try:
            self._hover_ring_span_deg = float(value)
        except (TypeError, ValueError):
            self._hover_ring_span_deg = 0.0
        self.update()

    def _on_ring_span_anim_finished(self) -> None:
        ev = self._ring_span_anim.endValue()
        try:
            end = float(ev)
        except (TypeError, ValueError):
            end = 0.0
        if end <= 0.001:
            self._opponent_ring_category = None
        self.update()

    def _opp_total(self) -> int:
        if not self._opponent_data:
            return 0
        return int(sum(self._opponent_data.values()))

    def _interaction_active(self) -> bool:
        return (
            self._is_player_stats_pie
            and self._mcp_enabled
            and self._show_opponent_overlay
            and self._opponent_data is not None
            and self._opp_total() > 0
        )

    def _sync_mouse_tracking(self) -> None:
        self.setMouseTracking(self._interaction_active())

    def _pie_layout(self) -> Tuple[float, float, float, float, float]:
        w, h = self.width(), self.height()
        size = float(min(w, h) - self.margin)
        x = (w - size) / 2.0
        y = (h - size) / 2.0
        cx = x + size / 2.0
        cy = y + size / 2.0
        return x, y, size, cx, cy

    def _can_hover_slice(self) -> bool:
        _, _, size, _, _ = self._pie_layout()
        return self._interaction_active() and size >= float(self._min_size_for_overlay)

    def set_data(self, data: Dict[str, int]) -> None:
        self.data = dict(data)
        self.total = sum(data.values())
        self.update()

    def set_opponent_data(self, data: Optional[Dict[str, int]]) -> None:
        """Comparison move-classification counts for the hover overlay. Pass None to clear."""
        if data:
            self._opponent_data = {k: int(v) for k, v in data.items()}
        else:
            self._opponent_data = None
        self._sync_mouse_tracking()
        self.update()

    def set_comparison_labels(self, player_label: str, opponent_label: str) -> None:
        """Set hover tooltip labels for this pie vs the comparison pie."""
        self._player_label = str(player_label) if player_label else "Player"
        self._opponent_label = str(opponent_label) if opponent_label else "Opponent"

    def _category_color(self, category: str) -> QColor:
        key = category.lower().replace(" ", "_")
        return self.colors.get(key, self.text_color)

    def _opponent_tint(self, base: QColor) -> QColor:
        c = QColor(base)
        h, s, v, _a = c.getHsv()
        s = int(s * self._opp_saturation)
        v = int(v * self._opp_value_factor)
        c.setHsv(h, min(255, s), min(255, max(25, v)))
        c = c.darker(self._opp_darken)
        c.setAlpha(int(round(255 * self._opp_alpha)))
        return c

    def _hover_tooltip_text(self, cat: str) -> str:
        pc = int(self.data.get(cat, 0))
        oc = int(self._opponent_data.get(cat, 0)) if self._opponent_data else 0
        pt = self.total
        ot = self._opp_total()
        pp = (pc / pt * 100.0) if pt else 0.0
        op = (oc / ot * 100.0) if ot else 0.0
        return f"{cat}\n{self._player_label}: {pp:.1f}%\n{self._opponent_label}: {op:.1f}%"

    def _player_slice_mid_deg(self, category: str) -> Optional[float]:
        sp = self._player_slice_span_16(category)
        if not sp:
            return None
        start_16, span_16 = sp
        return (start_16 + span_16 / 2.0) / 16.0

    def _opponent_span_deg_for_category(self, cat: str) -> float:
        ot = self._opp_total()
        if ot <= 0 or not self._opponent_data:
            return 0.0
        oc = int(self._opponent_data.get(cat, 0))
        return (oc / float(ot)) * 360.0

    def _player_slice_span_16(self, category: str) -> Optional[Tuple[int, int]]:
        if self.total <= 0:
            return None
        pos = 0
        for cat in PIE_CLASSIFICATION_CATEGORY_ORDER:
            c = int(self.data.get(cat, 0))
            if c == 0:
                continue
            span = int(round((c / self.total) * 360 * 16))
            if cat == category:
                return (pos, span)
            pos += span
        return None

    def _category_at_point(self, px: float, py: float) -> Optional[str]:
        if self.total <= 0 or not self._can_hover_slice():
            return None
        _, _, size, cx, cy = self._pie_layout()
        if size < 1:
            return None
        dx = px - cx
        dy = py - cy
        r = math.hypot(dx, dy)
        if r > size / 2.0 + 1.5:
            return None
        t16 = (math.degrees(math.atan2(-dy, dx)) % 360.0) * 16.0
        t16 = min(t16, 5760.0 - 1e-6)
        spans: List[Tuple[float, float, str]] = []
        pos = 0.0
        for cat in PIE_CLASSIFICATION_CATEGORY_ORDER:
            c = int(self.data.get(cat, 0))
            if c == 0:
                continue
            span = (c / self.total) * 360 * 16
            spans.append((pos, pos + span, cat))
            pos += span
        for i, (a, b, cat) in enumerate(spans):
            last = i == len(spans) - 1
            if last:
                if t16 >= a:
                    return cat
            elif a <= t16 < b:
                return cat
        return None

    @staticmethod
    def _annulus_wedge_path(
        cx: float, cy: float, r_in: float, r_out: float, start_deg: float, span_deg: float
    ) -> QPainterPath:
        rect_out = QRectF(cx - r_out, cy - r_out, 2 * r_out, 2 * r_out)
        rect_in = QRectF(cx - r_in, cy - r_in, 2 * r_in, 2 * r_in)
        path = QPainterPath()
        path.arcMoveTo(rect_out, start_deg)
        path.arcTo(rect_out, start_deg, span_deg)
        path.arcTo(rect_in, start_deg + span_deg, -span_deg)
        path.closeSubpath()
        return path

    def _draw_opponent_hover_ring(
        self,
        painter: QPainter,
        cx: float,
        cy: float,
        r_in: float,
        r_out: float,
        mid_deg: float,
        span_deg: float,
        category: str,
    ) -> None:
        if span_deg <= 0.05:
            return
        base = self._category_color(category)
        fill = self._opponent_tint(base)
        painter.setBrush(fill)
        edge = QColor(fill)
        edge.setAlpha(min(255, int(fill.alpha() * 1.1)))
        if self._opponent_ring_border_width <= 0:
            painter.setPen(Qt.PenStyle.NoPen)
        else:
            painter.setPen(QPen(edge, self._opponent_ring_border_width))

        if span_deg >= 359.5:
            outer = QPainterPath()
            outer.addEllipse(QRectF(cx - r_out, cy - r_out, 2 * r_out, 2 * r_out))
            inner = QPainterPath()
            inner.addEllipse(QRectF(cx - r_in, cy - r_in, 2 * r_in, 2 * r_in))
            painter.drawPath(outer.subtracted(inner))
            return

        s = (mid_deg - span_deg / 2.0) % 360.0
        e = s + span_deg
        if e <= 360.0 + 1e-6:
            painter.drawPath(self._annulus_wedge_path(cx, cy, r_in, r_out, s, span_deg))
        else:
            p1 = 360.0 - s
            p2 = span_deg - p1
            painter.drawPath(self._annulus_wedge_path(cx, cy, r_in, r_out, s, p1))
            painter.drawPath(self._annulus_wedge_path(cx, cy, r_in, r_out, 0.0, p2))

    def _start_ring_span_anim(self, target_deg: float) -> None:
        t = max(0.0, min(360.0, float(target_deg)))
        if self._hover_anim_ms <= 0:
            self._hover_ring_span_deg = t
            if t <= 0.001:
                self._opponent_ring_category = None
            self.update()
            return
        self._ring_span_anim.stop()
        self._ring_span_anim.setStartValue(self._hover_ring_span_deg)
        self._ring_span_anim.setEndValue(t)
        self._ring_span_anim.start()

    def _update_hover_from_pos(self, px: float, py: float, global_pos: Optional[QPoint] = None) -> None:
        if not self._can_hover_slice():
            QToolTip.hideText()
            self.unsetCursor()
            return
        cat = self._category_at_point(px, py)
        if cat != self._hover_category:
            self._hover_category = cat
            oc = int(self._opponent_data.get(cat, 0)) if cat and self._opponent_data else 0
            if cat:
                self._opponent_ring_category = cat
                target = self._opponent_span_deg_for_category(cat) if oc > 0 else 0.0
                self._start_ring_span_anim(target)
            else:
                QToolTip.hideText()
                self.unsetCursor()
                self._start_ring_span_anim(0.0)
        if cat and global_pos is not None:
            QToolTip.showText(
                global_pos,
                self._hover_tooltip_text(cat),
                self,
                QRect(),
                4000,
            )
        elif not cat:
            QToolTip.hideText()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self._interaction_active():
            p = event.position()
            self._update_hover_from_pos(
                p.x(), p.y(), event.globalPosition().toPoint()
            )
        super().mouseMoveEvent(event)

    def leaveEvent(self, event: QEvent) -> None:
        self._hover_category = None
        self._start_ring_span_anim(0.0)
        QToolTip.hideText()
        self.unsetCursor()
        super().leaveEvent(event)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        width = self.width()
        height = self.height()
        size = min(width, height) - self.margin
        if size < 1:
            return

        x = (width - size) / 2
        y = (height - size) / 2
        outer_rect = QRect(int(x), int(y), int(size), int(size))
        cx = x + size / 2.0
        cy = y + size / 2.0
        r_out = size / 2.0

        if self.total == 0:
            painter.setPen(self.text_color)
            font = QFont(self.font_family, self.font_size)
            painter.setFont(font)
            painter.drawText(outer_rect, Qt.AlignmentFlag.AlignCenter, "No data")
            return

        use_player_order = self._is_player_stats_pie

        def draw_player_pie_full() -> None:
            start_angle = 0
            order = PIE_CLASSIFICATION_CATEGORY_ORDER if use_player_order else tuple(self.data.keys())
            if use_player_order:
                for category in order:
                    count = int(self.data.get(category, 0))
                    if count == 0:
                        continue
                    angle = int(round((count / self.total) * 360 * 16))
                    color = self._category_color(category)
                    painter.setBrush(color)
                    if self._slice_border_width <= 0:
                        painter.setPen(Qt.PenStyle.NoPen)
                    else:
                        edge = self._slice_border_color if self._slice_border_color is not None else color.darker(self._slice_border_darken)
                        painter.setPen(QPen(edge, self._slice_border_width))
                    painter.drawPie(outer_rect, int(start_angle), int(angle))
                    start_angle += angle
            else:
                for category, count in self.data.items():
                    if count == 0:
                        continue
                    angle = int(round((count / self.total) * 360 * 16))
                    color = self._category_color(category)
                    painter.setBrush(color)
                    if self._slice_border_width <= 0:
                        painter.setPen(Qt.PenStyle.NoPen)
                    else:
                        edge = self._slice_border_color if self._slice_border_color is not None else color.darker(self._slice_border_darken)
                        painter.setPen(QPen(edge, self._slice_border_width))
                    painter.drawPie(outer_rect, int(start_angle), int(angle))
                    start_angle += angle

        draw_player_pie_full()

        if (
            self._interaction_active()
            and self._opponent_ring_category
            and self._hover_ring_span_deg > 0.05
            and size >= self._min_size_for_overlay
        ):
            cat = self._opponent_ring_category
            mid = self._player_slice_mid_deg(cat)
            if mid is not None:
                band = max(3.0, r_out * self._ring_fraction)
                r_in_ring = max(r_out - band, r_out * 0.55)
                self._draw_opponent_hover_ring(
                    painter,
                    cx,
                    cy,
                    r_in_ring,
                    r_out,
                    mid,
                    self._hover_ring_span_deg,
                    cat,
                )


class DetailSummaryView(QWidget):
    """Game summary view displaying game information."""
    
    def __init__(self, config: Dict[str, Any], 
                 game_model: Optional[GameModel] = None,
                 game_controller: Optional[GameController] = None,
                 summary_controller: Optional["GameSummaryController"] = None) -> None:
        """Initialize the game summary view.
        
        Args:
            config: Configuration dictionary.
            game_model: Optional GameModel instance to observe.
            game_controller: Optional GameController for navigating to specific moves.
            summary_controller: Optional GameSummaryController for providing summary data.
        """
        super().__init__()
        self.config = config
        self._game_model: Optional[GameModel] = None
        self._game_controller: Optional[GameController] = None
        self._summary_controller: Optional["GameSummaryController"] = None
        self._latest_moves: List[MoveData] = []
        self.current_summary: Optional[GameSummary] = None
        self._last_unavailable_reason: str = "not_analyzed"
        self._highlight_mini_boards: List[MiniChessBoardWidget] = []
        self._highlights_mode_buttons: Dict[str, QToolButton] = {}
        self._move_link_popup: Optional[MoveLinkPopup] = None
        self._kpi_explain_popup: Optional[KpiExplainPopup] = None
        highlights_cfg = (
            self.config.get("ui", {})
            .get("panels", {})
            .get("detail", {})
            .get("summary", {})
            .get("highlights", {})
        )
        default_mode = str(highlights_cfg.get("view_mode", {}).get("default", "list")).lower()
        self._highlights_mode = default_mode if default_mode in _HIGHLIGHTS_MODE_ORDER else "list"
        
        # Get summary config
        ui_config = self.config.get('ui', {})
        panel_config = ui_config.get('panels', {}).get('detail', {})
        summary_config = panel_config.get('summary', {})
        self.placeholder_text_not_analyzed = summary_config.get(
            'placeholder_text_not_analyzed',
            'Run Game Analysis to view Game Summary'
        )
        self.placeholder_text_to_be_implemented = summary_config.get(
            'placeholder_text_to_be_implemented',
            "This game's analysis can't be read. Please re-analyze the game to view the Game Summary.",
        )
        
        self._clock_cache_pgn: Optional[str] = None
        self._clock_cache: Optional[GameSummaryClock] = None
        self._remaining_series_cache: Optional[RemainingTimeSeries] = None
        self._clock_context_pgn: Optional[str] = None
        self._clock_contexts: Dict[int, Any] = {}
        self._graph_hover_ply: Optional[int] = None
        self._graph_hover_rect = QRect()
        self._graph_hover_owner: Optional[QWidget] = None
        self._graph_hover_timer: Optional[QTimer] = None
        self._setup_ui()
        self._set_disabled_placeholder_visible(True, self.placeholder_text_not_analyzed)
        
        # Connect to models if provided
        if game_model:
            self.set_game_model(game_model)
        
        if game_controller:
            self.set_game_controller(game_controller)
        
        if summary_controller:
            self.set_summary_controller(summary_controller)
    
    def _setup_ui(self) -> None:
        """Setup the game summary UI."""
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        
        # Get config for splitter
        ui_config = self.config.get('ui', {})
        panel_config = ui_config.get('panels', {}).get('detail', {})
        summary_config = panel_config.get('summary', {})
        splitter_config = summary_config.get('splitter', {})
        
        # Create vertical splitter for resizable evaluation graph
        splitter = QSplitter(Qt.Orientation.Vertical)
        layout.addWidget(splitter)
        
        # Evaluation graph (top, resizable)
        self.evaluation_graph = EvaluationGraphWidget(self.config)
        self.evaluation_graph.set_hover_callback(self._on_evaluation_graph_hover)
        self.accuracy_curve: Optional[AccuracyCurveWidget] = None
        self.time_economy_chart: Optional[TimeEconomyChartWidget] = None
        splitter.addWidget(self.evaluation_graph)
        
        # Scrollable content area (bottom, resizable)
        scroll_area = QScrollArea()
        scroll_area.setWidgetResizable(True)
        scroll_area.setFrameShape(QFrame.Shape.NoFrame)
        
        # Get background color for scroll area - use pane_background from tabs config or summary background
        tabs_config = panel_config.get('tabs', {})
        pane_bg = tabs_config.get('pane_background', [40, 40, 45])
        # Apply scrollbar styling using StyleManager
        from app.views.style import StyleManager
        border_color = [min(255, pane_bg[0] + 20), min(255, pane_bg[1] + 20), min(255, pane_bg[2] + 20)]
        StyleManager.style_scroll_area(
            scroll_area,
            self.config,
            pane_bg,
            border_color,
            0  # No border radius
        )
        
        # Content widget
        self.content_widget = QWidget()
        self.content_layout = QVBoxLayout(self.content_widget)
        
        # Get layout config
        layout_config = summary_config.get('layout', {})
        margins = layout_config.get('margins', [10, 10, 10, 10])
        spacing = layout_config.get('spacing', 15)
        
        self.content_layout.setContentsMargins(margins[0], margins[1], margins[2], margins[3])
        self.content_layout.setSpacing(spacing)
        
        # Placeholder label (will be replaced with actual content when analyzed)
        self.placeholder_label = QLabel()
        self.placeholder_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.content_layout.addWidget(self.placeholder_label)
        
        scroll_area.setWidget(self.content_widget)
        scroll_area.verticalScrollBar().valueChanged.connect(self._hide_move_link_popup)
        scroll_area.horizontalScrollBar().valueChanged.connect(self._hide_move_link_popup)
        scroll_area.verticalScrollBar().valueChanged.connect(self._hide_kpi_explain_popup)
        scroll_area.horizontalScrollBar().valueChanged.connect(self._hide_kpi_explain_popup)
        splitter.addWidget(scroll_area)
        
        # Configure splitter sizes and stretch factors from config
        graph_height = splitter_config.get('graph_height', 200)
        content_height = splitter_config.get('content_height', 400)
        graph_stretch = splitter_config.get('graph_stretch_factor', 1)
        content_stretch = splitter_config.get('content_stretch_factor', 3)
        
        splitter.setSizes([graph_height, content_height])
        splitter.setStretchFactor(0, graph_stretch)
        splitter.setStretchFactor(1, content_stretch)
        
        # Fix cursor on splitter handle for macOS compatibility
        # Vertical splitter needs horizontal resize cursor
        for i in range(splitter.count() - 1):
            handle = splitter.handle(i)
            if handle:
                handle.setCursor(Qt.CursorShape.SizeVerCursor)
        
        # Apply splitter styling to prevent macOS theme override
        ui_config = self.config.get('ui', {})
        splitter_config = ui_config.get('splitter', {})
        handle_color = splitter_config.get('handle_color', [30, 30, 30])
        splitter.setStyleSheet(f"""
            QSplitter::handle {{
                background-color: rgb({handle_color[0]}, {handle_color[1]}, {handle_color[2]});
            }}
            QSplitter::handle:vertical {{
                background-color: rgb({handle_color[0]}, {handle_color[1]}, {handle_color[2]});
            }}
        """)
        
        # Store splitter reference for potential future use
        self.splitter = splitter
        
        # Disabled state placeholder (uses config values with DPI scaling)
        placeholder_config = summary_config.get('placeholder', {})
        placeholder_text_color = placeholder_config.get('text_color', [150, 150, 150])
        placeholder_font_size = int(scale_font_size(placeholder_config.get('font_size', 14)))
        placeholder_padding = placeholder_config.get('padding', 20)
        
        self.disabled_placeholder = QLabel(self.placeholder_text_not_analyzed)
        self.disabled_placeholder.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.disabled_placeholder.setWordWrap(True)
        self.disabled_placeholder.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.disabled_placeholder.setStyleSheet(f"""
            QLabel {{
                color: rgb({placeholder_text_color[0]}, {placeholder_text_color[1]}, {placeholder_text_color[2]});
                font-size: {placeholder_font_size}pt;
                padding: {placeholder_padding}px;
            }}
        """)
        self.disabled_placeholder.hide()
        layout.addWidget(self.disabled_placeholder)
        
        # Default to disabled placeholder until summary data arrives
        self._set_disabled_placeholder_visible(True, self.placeholder_text_not_analyzed)
    
    def set_game_model(self, game_model: GameModel) -> None:
        """Set the game model to observe."""
        if self._game_model:
            try:
                self._game_model.active_move_changed.disconnect(self._on_active_move_changed)
            except (RuntimeError, TypeError):
                pass
        
        self._game_model = game_model
        self._game_model.active_move_changed.connect(self._on_active_move_changed)
    
    def set_game_controller(self, game_controller: GameController) -> None:
        """Set the game controller for navigating to moves.
        
        Args:
            game_controller: The GameController instance.
        """
        self._disconnect_board_flip()
        self._game_controller = game_controller
        if hasattr(self, 'evaluation_graph') and self.evaluation_graph:
            self.evaluation_graph.set_navigation_callback(self._navigate_to_ply_from_graph)
        if hasattr(self, 'accuracy_curve') and self.accuracy_curve:
            self.accuracy_curve.set_navigation_callback(self._navigate_to_ply_from_graph)
            self.accuracy_curve.set_hover_callback(self._on_accuracy_curve_hover)
        if hasattr(self, 'time_economy_chart') and self.time_economy_chart:
            self.time_economy_chart.set_navigation_callback(self._navigate_to_ply_from_graph)
            self.time_economy_chart.set_hover_callback(self._on_time_economy_hover)
        self._connect_board_flip()

    def _board_model(self):
        if self._game_controller is None:
            return None
        board_controller = getattr(self._game_controller, "board_controller", None)
        if board_controller is None:
            return None
        return board_controller.get_board_model()

    def _connect_board_flip(self) -> None:
        board_model = self._board_model()
        if board_model is None:
            return
        try:
            board_model.flip_state_changed.connect(self._on_board_flip_changed)
        except TypeError:
            pass

    def _disconnect_board_flip(self) -> None:
        board_model = self._board_model()
        if board_model is None:
            return
        try:
            board_model.flip_state_changed.disconnect(self._on_board_flip_changed)
        except TypeError:
            pass

    def _on_board_flip_changed(self, *_args) -> None:
        is_flipped = False
        board_model = self._board_model()
        if board_model is not None:
            is_flipped = bool(board_model.is_flipped)
        for board in self._highlight_mini_boards:
            try:
                board.set_flipped(is_flipped)
            except Exception:
                pass

    def _is_board_flipped(self) -> bool:
        board_model = self._board_model()
        return bool(board_model.is_flipped) if board_model is not None else False

    def _navigate_to_ply_from_graph(self, ply: int) -> None:
        """Navigate to the ply selected by clicking the evaluation graph."""
        if not self._game_controller:
            return
        self._game_controller.navigate_to_ply(ply)
    
    def set_summary_controller(self, summary_controller: "GameSummaryController") -> None:
        """Attach the summary controller supplying data for this view."""
        if self._summary_controller:
            try:
                self._summary_controller.summary_updated.disconnect(self._handle_summary_updated)
                self._summary_controller.summary_unavailable.disconnect(self._handle_summary_unavailable)
            except (RuntimeError, TypeError):
                pass
        
        self._summary_controller = summary_controller
        
        if self._summary_controller:
            self._summary_controller.summary_updated.connect(self._handle_summary_updated)
            self._summary_controller.summary_unavailable.connect(self._handle_summary_unavailable)
            
            if self._summary_controller.get_current_summary():
                self._handle_summary_updated(
                    self._summary_controller.get_current_summary(),
                    self._summary_controller.get_latest_moves()
                )
            else:
                self._handle_summary_unavailable(self._summary_controller.get_last_unavailable_reason())
    
    def _on_active_move_changed(self, ply_index: int) -> None:
        """Handle active move change.
        
        Args:
            ply_index: Current ply index.
        """
        # Early return if widget is being destroyed or doesn't have required attributes
        if not hasattr(self, 'evaluation_graph') or not self.evaluation_graph:
            return
        
        # Update evaluation graph current move indicator
        try:
            self.evaluation_graph.set_current_ply(ply_index)
        except RuntimeError:
            # Widget was deleted, ignore
            pass
        if hasattr(self, 'accuracy_curve') and self.accuracy_curve:
            try:
                self.accuracy_curve.set_current_ply(ply_index)
            except RuntimeError:
                pass
        if hasattr(self, 'time_economy_chart') and self.time_economy_chart:
            try:
                self.time_economy_chart.set_current_ply(ply_index)
            except RuntimeError:
                pass
    
    def _handle_summary_updated(self, summary: GameSummary, moves: List[MoveData]) -> None:
        """Render the summary content when new data is available."""
        self.current_summary = summary
        self._latest_moves = moves or []
        self._last_unavailable_reason = ""
        
        self._set_disabled_placeholder_visible(False)
        try:
            if hasattr(self, 'placeholder_label') and self.placeholder_label:
                self.placeholder_label.hide()
        except RuntimeError:
            pass
        
        self._clear_content()
        self._build_summary_content(total_moves=len(self._latest_moves), moves=self._latest_moves)
        
        try:
            if hasattr(self, 'evaluation_graph') and self.evaluation_graph:
                self.evaluation_graph.set_evaluation_data(self.current_summary.evaluation_data)
                self.evaluation_graph.set_phase_boundaries(
                    self.current_summary.opening_end,
                    self.current_summary.middlegame_end
                )
                self.evaluation_graph.set_critical_moments(
                    self.current_summary.white_top_worst or [],
                    self.current_summary.white_top_best or [],
                    self.current_summary.black_top_worst or [],
                    self.current_summary.black_top_best or []
                )
                if self._game_model:
                    current_ply = self._game_model.get_active_move_ply()
                    self.evaluation_graph.set_current_ply(current_ply)
        except RuntimeError:
            pass
    
    def _handle_summary_unavailable(self, reason: str) -> None:
        """Show appropriate placeholder when summary data is unavailable."""
        self.current_summary = None
        self._latest_moves = []
        self._last_unavailable_reason = reason or "not_analyzed"
        
        self._clear_content()
        
        placeholder_text = self.placeholder_text_to_be_implemented
        if reason == "not_analyzed":
            placeholder_text = self.placeholder_text_not_analyzed
            self._set_disabled_placeholder_visible(True, placeholder_text)
        else:
            self._set_disabled_placeholder_visible(False)
            try:
                if hasattr(self, 'placeholder_label') and self.placeholder_label:
                    self.placeholder_label.setText(placeholder_text)
                    self.placeholder_label.show()
            except RuntimeError:
                pass
        
        try:
            if hasattr(self, 'evaluation_graph') and self.evaluation_graph:
                self.evaluation_graph.set_evaluation_data([])
        except RuntimeError:
            pass
    
    def _set_disabled_placeholder_visible(self, visible: bool, text: Optional[str] = None) -> None:
        """Show or hide the disabled placeholder and splitter."""
        if not hasattr(self, 'disabled_placeholder') or not self.disabled_placeholder:
            return
        
        try:
            if visible:
                if text:
                    self.disabled_placeholder.setText(text)
                self.disabled_placeholder.show()
                if hasattr(self, 'splitter') and self.splitter:
                    self.splitter.hide()
                if hasattr(self, 'placeholder_label') and self.placeholder_label:
                    self.placeholder_label.hide()
            else:
                self.disabled_placeholder.hide()
                if hasattr(self, 'splitter') and self.splitter:
                    self.splitter.show()
        except RuntimeError:
            # Widget was deleted, ignore
            pass
    
    def hideEvent(self, event) -> None:  # noqa: N802
        self._hide_move_link_popup()
        self._hide_kpi_explain_popup()
        super().hideEvent(event)

    def _ensure_move_link_popup(self) -> MoveLinkPopup:
        popup = self._move_link_popup
        if popup is None:
            popup = MoveLinkPopup(self.config, self)
            self._move_link_popup = popup
        return popup

    def _hide_move_link_popup(self, *_args) -> None:
        popup = self._move_link_popup
        if popup is not None:
            popup.hide()

    def _ensure_kpi_explain_popup(self) -> KpiExplainPopup:
        popup = self._kpi_explain_popup
        if popup is None:
            popup = KpiExplainPopup(self.config, self)
            self._kpi_explain_popup = popup
        return popup

    def _hide_kpi_explain_popup(self, *_args) -> None:
        popup = self._kpi_explain_popup
        if popup is not None:
            popup.hide()

    def _critical_move_link_tip(self, move, is_white: bool) -> MoveLinkTip:
        move_number = int(getattr(move, "move_number", 1) or 1)
        fen, uci = self._fen_and_played_move(move_number, is_white)
        raw_details = getattr(move, "tip_details", ()) or ()
        details = tuple((str(label), str(value)) for label, value in raw_details)
        return MoveLinkTip(
            title=str(getattr(move, "move_notation", "") or ""),
            subtitle=str(getattr(move, "tip_subtitle", "") or ""),
            details=details,
            fen=fen,
            arrow_uci=uci,
            alternative_uci=uci_from_san(
                self._fen_before_half_move(move_number, is_white),
                str(getattr(move, "best_move", "") or ""),
            ),
        )

    def _attach_critical_move_tip(self, label: ClickableMoveLabel, move, is_white: bool) -> None:
        label.attach_link_tip(
            self._critical_move_link_tip(move, is_white),
            self._ensure_move_link_popup(),
            self._is_board_flipped,
        )

    def _attach_half_move_tip(
        self,
        label: ClickableMoveLabel,
        move_number: int,
        is_white: bool,
        *,
        description: str = "",
    ) -> None:
        """Hover popup for a linked half-move outside the critical-moments lists."""
        label.attach_link_tip(
            self._half_move_link_tip(move_number, is_white, description=description),
            self._ensure_move_link_popup(),
            self._is_board_flipped,
        )

    def _on_evaluation_graph_hover(self, ply: Optional[int], global_rect: QRect) -> None:
        self._on_summary_chart_hover(ply, global_rect, self.evaluation_graph)

    def _on_accuracy_curve_hover(self, ply: Optional[int], global_rect: QRect) -> None:
        owner = self.accuracy_curve
        if owner is None:
            self._clear_evaluation_graph_hover()
            return
        self._on_summary_chart_hover(ply, global_rect, owner)

    def _on_time_economy_hover(self, ply: Optional[int], global_rect: QRect) -> None:
        owner = self.time_economy_chart
        if owner is None:
            self._clear_evaluation_graph_hover()
            return
        self._on_summary_chart_hover(ply, global_rect, owner)

    def _on_summary_chart_hover(
        self,
        ply: Optional[int],
        global_rect: QRect,
        owner: QWidget,
    ) -> None:
        if ply is None or global_rect.isEmpty():
            self._clear_evaluation_graph_hover()
            return
        popup = self._ensure_move_link_popup()
        if ply == self._graph_hover_ply and owner is self._graph_hover_owner:
            self._graph_hover_rect = global_rect
            return
        self._graph_hover_ply = ply
        self._graph_hover_rect = global_rect
        self._graph_hover_owner = owner
        if popup.isVisible():
            self._show_evaluation_graph_tip()
            return
        if self._graph_hover_timer is None:
            timer = QTimer(self)
            timer.setSingleShot(True)
            timer.timeout.connect(self._show_evaluation_graph_tip)
            self._graph_hover_timer = timer
        delay = popup.hover_delay_ms
        if delay <= 0:
            self._show_evaluation_graph_tip()
        else:
            self._graph_hover_timer.start(delay)

    def _show_evaluation_graph_tip(self) -> None:
        ply = self._graph_hover_ply
        owner = self._graph_hover_owner
        if ply is None or owner is None or self._graph_hover_rect.isEmpty():
            return
        if owner is self.time_economy_chart:
            tip = self._time_economy_tip(ply)
        elif owner is self.accuracy_curve:
            tip = self._accuracy_curve_tip(ply)
        else:
            tip = self._evaluation_graph_tip(ply)
        if tip is None:
            self._clear_evaluation_graph_hover()
            return
        self._ensure_move_link_popup().present_at(
            self._graph_hover_rect,
            tip,
            is_flipped=self._is_board_flipped(),
            owner=owner,
        )

    def _clear_evaluation_graph_hover(self) -> None:
        if self._graph_hover_timer is not None:
            self._graph_hover_timer.stop()
        owner = self._graph_hover_owner
        self._graph_hover_ply = None
        self._graph_hover_rect = QRect()
        self._graph_hover_owner = None
        popup = self._move_link_popup
        if popup is not None and owner is not None:
            popup.hide_for(owner)

    def _evaluation_graph_tip(self, ply: int) -> Optional[MoveLinkTip]:
        if ply <= 0 or not self._latest_moves:
            return None
        move_number, is_white = half_move_from_ply(ply)
        tip = self._half_move_link_tip(move_number, is_white)
        rows = clock_popup_rows(ply, self._move_clock_contexts(), self.config)
        if not rows:
            return tip
        return replace(tip, details=tip.details + rows)

    def _accuracy_curve_tip(self, ply: int) -> Optional[MoveLinkTip]:
        tip = self._evaluation_graph_tip(ply)
        if tip is None or self.current_summary is None:
            return tip
        labels = self.config["ui"]["panels"]["detail"]["summary"]["accuracy_curve"]
        move = ply_to_fullmove(ply)
        white_acc = AccuracyCurveWidget._accuracy_at_move(
            list(self.current_summary.white_accuracy_curve or []), move
        )
        black_acc = AccuracyCurveWidget._accuracy_at_move(
            list(self.current_summary.black_accuracy_curve or []), move
        )
        rows = (
            (str(labels["white_accuracy_label"]), self._format_curve_accuracy(white_acc, labels)),
            (str(labels["black_accuracy_label"]), self._format_curve_accuracy(black_acc, labels)),
        )
        return replace(tip, details=tip.details + rows)

    @staticmethod
    def _format_curve_accuracy(accuracy: Optional[float], labels: Dict[str, Any]) -> str:
        if accuracy is None:
            return str(labels["accuracy_missing"])
        decimals = int(labels["accuracy_decimals"])
        return f"{float(accuracy):.{decimals}f}%"

    def _time_economy_tip(self, ply: int) -> Optional[MoveLinkTip]:
        tip = self._evaluation_graph_tip(ply)
        series = self._remaining_time_series()
        if tip is None or series is None:
            return tip
        labels = self.config["ui"]["panels"]["detail"]["summary"]["time_economy"]
        clock_cfg = self.config["clock_time"]
        rows = (
            (
                str(labels["white_remaining_label"]),
                format_clock_time(self._remaining_at(series.white, ply), clock_cfg),
            ),
            (
                str(labels["black_remaining_label"]),
                format_clock_time(self._remaining_at(series.black, ply), clock_cfg),
            ),
        )
        return replace(tip, details=tip.details + rows)

    @staticmethod
    def _remaining_at(points: tuple[tuple[int, float], ...], ply: int) -> Optional[float]:
        value: Optional[float] = None
        for point_ply, seconds in points:
            if point_ply > ply:
                break
            value = float(seconds)
        return value

    def _move_clock_contexts(self) -> Dict[int, Any]:
        pgn = self._active_game_pgn()
        if pgn != self._clock_context_pgn:
            self._clock_context_pgn = pgn
            self._clock_contexts = move_clock_contexts(pgn)
        return self._clock_contexts

    def _half_move_link_tip(
        self,
        move_number: int,
        is_white: bool,
        *,
        description: str = "",
    ) -> MoveLinkTip:
        return build_half_move_link_tip(
            self._latest_moves,
            move_number,
            is_white,
            description=description,
        )

    def _clear_content(self) -> None:
        """Clear all content widgets except placeholder."""
        self._hide_move_link_popup()
        self._hide_kpi_explain_popup()
        self.accuracy_curve = None
        self.time_economy_chart = None
        # Clear widgets safely to prevent accessing deleted widgets
        while self.content_layout.count() > 1:  # Keep placeholder
            item = self.content_layout.takeAt(0)
            if item:
                widget = item.widget()
                if widget:
                    # Disconnect any signals before deletion to prevent accessing deleted widget
                    try:
                        # Do not detach the widget from its parent. Detaching a visible widget
                        # turns it into a transient top-level window until deleteLater() runs,
                        # which can show up as "random windows" during nested event loops.
                        widget.hide()
                        widget.deleteLater()
                    except RuntimeError:
                        # Widget already deleted, ignore
                        pass
                # Delete the layout item itself
                del item
    
    def _build_summary_content(self, total_moves: int = 0, moves: Optional[List[MoveData]] = None) -> None:
        """Build the summary content widgets.
        
        Args:
            total_moves: Total number of moves in the game.
        """
        if not self.current_summary:
            return
        
        moves = moves or []
        
        # Get config
        ui_config = self.config.get('ui', {})
        panel_config = ui_config.get('panels', {}).get('detail', {})
        summary_config = panel_config.get('summary', {})
        colors_config = summary_config.get('colors', {})
        fonts_config = summary_config.get('fonts', {})
        layout_config = summary_config.get('layout', {})
        widgets_config = summary_config.get('widgets', {})
        
        # Config uses ui.panels.detail.summary.colors.text. Keep backward compatibility
        # with older configs that used "text_color".
        text_color = QColor(*colors_config.get('text', colors_config.get('text_color', [220, 220, 220])))
        secondary_text_color = QColor(*colors_config.get(
            'secondary_text', colors_config.get('text_secondary', [150, 150, 150])
        ))
        header_text_color = QColor(*colors_config.get('header_text', [240, 240, 240]))
        background_color = QColor(*colors_config.get('background', [40, 40, 45]))
        section_bg_color = QColor(*colors_config.get('section_background', [35, 35, 40]))
        border_color = QColor(*colors_config.get('border', [60, 60, 65]))
        
        # Widget styling configuration
        border_radius = widgets_config.get('border_radius', 5)
        section_margins = widgets_config.get('section_margins', [10, 10, 10, 10])
        section_spacing = widgets_config.get('section_spacing', 8)
        grid_spacing = widgets_config.get('grid_spacing', 5)
        classification_widget_spacing = widgets_config.get('classification_widget_spacing', 10)
        counts_layout_spacing = widgets_config.get('counts_layout_spacing', 3)
        row_spacing = widgets_config.get('row_spacing', 5)
        color_indicator_size = widgets_config.get('color_indicator_size', [12, 12])
        color_indicator_border_width = int(widgets_config.get("color_indicator_border_width", 1) or 0)
        color_indicator_border_width = max(0, min(4, color_indicator_border_width))
        critical_moments_list_spacing = widgets_config.get('critical_moments_list_spacing', 3)
        critical_moments_section_spacing = widgets_config.get('critical_moments_section_spacing', 10)
        phase_spacing = widgets_config.get('phase_spacing', 1)
        
        header_font = QFont(fonts_config.get('header_font_family', 'Helvetica Neue'),
                           int(scale_font_size(fonts_config.get('header_font_size', 14))))
        header_font.setBold(fonts_config.get('header_font_weight', 'bold') == 'bold')
        label_font = QFont(fonts_config.get('label_font_family', 'Helvetica Neue'),
                          int(scale_font_size(fonts_config.get('label_font_size', 11))))
        value_font = QFont(fonts_config.get('value_font_family', 'Helvetica Neue'),
                          int(scale_font_size(fonts_config.get('value_font_size', 11))))
        
        section_spacing = layout_config.get('section_spacing', 20)
        player_spacing = layout_config.get('player_section_spacing', 10)
        
        # Get player names from game model and add sides
        # Defensive check: ensure we have valid game data
        if self._game_model and self._game_model.active_game:
            game = self._game_model.active_game
            # Safe access with fallbacks for None/empty values
            white_name_str = game.white if (game.white and game.white.strip()) else 'White'
            black_name_str = game.black if (game.black and game.black.strip()) else 'Black'
            white_name = f"{white_name_str} (White)"
            black_name = f"{black_name_str} (Black)"
        else:
            white_name = "White (White)"
            black_name = "Black (Black)"
        
        # Key Statistics Section
        self._add_section_header("Key Statistics", header_font, header_text_color)
        stats_layout = QHBoxLayout()
        stats_layout.setSpacing(player_spacing)
        
        # White statistics - defensive check for None stats
        if self.current_summary and self.current_summary.white_stats:
            white_stats_widget = self._create_player_stats_widget(
                white_name, self.current_summary.white_stats, 
                text_color, label_font, value_font, section_bg_color, border_color,
                is_white=True,
                clock_side=self._clock_side(True),
            )
            stats_layout.addWidget(white_stats_widget, 1)
        
        # Black statistics - defensive check for None stats
        if self.current_summary and self.current_summary.black_stats:
            black_stats_widget = self._create_player_stats_widget(
                black_name, self.current_summary.black_stats,
                text_color, label_font, value_font, section_bg_color, border_color,
                is_white=False,
                clock_side=self._clock_side(False),
            )
            stats_layout.addWidget(black_stats_widget, 1)
        
        stats_container = QWidget()
        stats_container.setLayout(stats_layout)
        stats_container.setProperty("section_name", "Key Statistics")
        self.content_layout.addWidget(stats_container)
        
        self.content_layout.addSpacing(section_spacing)
        
        # Move Classification Section
        self._add_section_header("Move Classification", header_font, header_text_color)
        classification_layout = QHBoxLayout()
        classification_layout.setSpacing(player_spacing)

        white_pie_data: Optional[Dict[str, int]] = None
        black_pie_data: Optional[Dict[str, int]] = None
        if self.current_summary and self.current_summary.white_stats:
            white_pie_data = {
                'Book Move': self.current_summary.white_stats.book_moves or 0,
                'Brilliant': self.current_summary.white_stats.brilliant_moves or 0,
                'Best Move': self.current_summary.white_stats.best_moves or 0,
                'Good Move': self.current_summary.white_stats.good_moves or 0,
                'Inaccuracy': self.current_summary.white_stats.inaccuracies or 0,
                'Mistake': self.current_summary.white_stats.mistakes or 0,
                'Miss': self.current_summary.white_stats.misses or 0,
                'Blunder': self.current_summary.white_stats.blunders or 0,
            }
        if self.current_summary and self.current_summary.black_stats:
            black_pie_data = {
                'Book Move': self.current_summary.black_stats.book_moves or 0,
                'Brilliant': self.current_summary.black_stats.brilliant_moves or 0,
                'Best Move': self.current_summary.black_stats.best_moves or 0,
                'Good Move': self.current_summary.black_stats.good_moves or 0,
                'Inaccuracy': self.current_summary.black_stats.inaccuracies or 0,
                'Mistake': self.current_summary.black_stats.mistakes or 0,
                'Miss': self.current_summary.black_stats.misses or 0,
                'Blunder': self.current_summary.black_stats.blunders or 0,
            }

        # White pie chart - defensive check for None stats
        if white_pie_data is not None and self.current_summary and self.current_summary.white_stats:
            white_pie_widget = self._create_classification_widget(
                white_name, white_pie_data, self.current_summary.white_stats,
                text_color, label_font, section_bg_color, border_color,
                is_white=True,
                opponent_pie_data=black_pie_data,
                player_legend_label="White",
                opponent_legend_label="Black",
            )
            classification_layout.addWidget(white_pie_widget, 1)

        # Black pie chart - defensive check for None stats
        if black_pie_data is not None and self.current_summary and self.current_summary.black_stats:
            black_pie_widget = self._create_classification_widget(
                black_name, black_pie_data, self.current_summary.black_stats,
                text_color, label_font, section_bg_color, border_color,
                is_white=False,
                opponent_pie_data=white_pie_data,
                player_legend_label="Black",
                opponent_legend_label="White",
            )
            classification_layout.addWidget(black_pie_widget, 1)
        
        classification_container = QWidget()
        classification_container.setLayout(classification_layout)
        classification_container.setProperty("section_name", "Move Classification")
        self.content_layout.addWidget(classification_container)
        
        self.content_layout.addSpacing(section_spacing)
        
        # Phase Analysis Section
        self._add_section_header("Phase Analysis", header_font, header_text_color)

        # Full-width running accuracy chart (both players) above phase cards
        if self.current_summary and (
            getattr(self.current_summary, "white_accuracy_curve", None)
            or getattr(self.current_summary, "black_accuracy_curve", None)
        ):
            accuracy_curve = AccuracyCurveWidget(self.config)
            accuracy_curve.set_data(
                getattr(self.current_summary, "white_accuracy_curve", None) or [],
                getattr(self.current_summary, "black_accuracy_curve", None) or [],
            )
            accuracy_curve.set_phase_boundaries(
                self.current_summary.opening_end,
                self.current_summary.middlegame_end,
            )
            accuracy_curve.set_navigation_callback(self._navigate_to_ply_from_graph)
            accuracy_curve.set_hover_callback(self._on_accuracy_curve_hover)
            if self._game_model:
                try:
                    accuracy_curve.set_current_ply(self._game_model.get_active_move_ply())
                except Exception:
                    pass
            self.accuracy_curve = accuracy_curve
            self.content_layout.addWidget(accuracy_curve)
            self.content_layout.addSpacing(max(6, int(player_spacing)))
        else:
            self.accuracy_curve = None

        # Grouped White/Black accuracy bars by phase (between curve and tables)
        bar_cfg = summary_config.get("phase_accuracy_bar_chart", {})
        can_show_phase_bars = (
            bool(bar_cfg.get("enabled", True))
            and self.current_summary is not None
            and self.current_summary.white_opening
            and self.current_summary.white_middlegame
            and self.current_summary.white_endgame
            and self.current_summary.black_opening
            and self.current_summary.black_middlegame
            and self.current_summary.black_endgame
        )
        if can_show_phase_bars:
            phase_bars = PhaseAccuracyBarChartWidget(self.config)
            phase_bars.set_data(
                {
                    "Opening": float(self.current_summary.white_opening.accuracy or 0.0),
                    "Middlegame": float(self.current_summary.white_middlegame.accuracy or 0.0),
                    "Endgame": float(self.current_summary.white_endgame.accuracy or 0.0),
                },
                {
                    "Opening": float(self.current_summary.black_opening.accuracy or 0.0),
                    "Middlegame": float(self.current_summary.black_middlegame.accuracy or 0.0),
                    "Endgame": float(self.current_summary.black_endgame.accuracy or 0.0),
                },
            )
            self.content_layout.addWidget(phase_bars)
            self.content_layout.addSpacing(max(6, int(player_spacing)))

        phase_layout = QHBoxLayout()
        phase_layout.setSpacing(player_spacing)
        
        # White phase analysis - defensive check for None phase stats
        if (self.current_summary and 
            self.current_summary.white_opening and 
            self.current_summary.white_middlegame and 
            self.current_summary.white_endgame):
            white_phase_widget = self._create_phase_analysis_widget(
                white_name, 
                self.current_summary.white_opening,
                self.current_summary.white_middlegame,
                self.current_summary.white_endgame,
                text_color, label_font, value_font, section_bg_color, border_color,
                is_white=True,
                endgame_type=self.current_summary.endgame_type if self.current_summary else None,
                opening_end=self.current_summary.opening_end if self.current_summary else 0,
                middlegame_end=self.current_summary.middlegame_end if self.current_summary else 0,
                game_controller=self._game_controller,
                total_moves=total_moves,
                moves=moves
            )
            phase_layout.addWidget(white_phase_widget, 1)
        
        # Black phase analysis - defensive check for None phase stats
        if (self.current_summary and 
            self.current_summary.black_opening and 
            self.current_summary.black_middlegame and 
            self.current_summary.black_endgame):
            black_phase_widget = self._create_phase_analysis_widget(
                black_name,
                self.current_summary.black_opening,
                self.current_summary.black_middlegame,
                self.current_summary.black_endgame,
                text_color, label_font, value_font, section_bg_color, border_color,
                is_white=False,
                endgame_type=self.current_summary.endgame_type if self.current_summary else None,
                opening_end=self.current_summary.opening_end if self.current_summary else 0,
                middlegame_end=self.current_summary.middlegame_end if self.current_summary else 0,
                game_controller=self._game_controller,
                total_moves=total_moves,
                moves=moves
            )
            phase_layout.addWidget(black_phase_widget, 1)
        
        phase_container = QWidget()
        phase_container.setLayout(phase_layout)
        phase_container.setProperty("section_name", "Phase Analysis")
        self.content_layout.addWidget(phase_container)
        
        self.content_layout.addSpacing(section_spacing)

        time_series = self._remaining_time_series()
        if time_series is not None:
            labels = self.config["ui"]["panels"]["detail"]["summary"]["time_economy"]
            title = str(labels["title"])
            self._add_section_header(title, header_font, header_text_color)
            time_chart = TimeEconomyChartWidget(self.config)
            time_chart.set_series(time_series)
            if self.current_summary is not None:
                time_chart.set_phase_boundaries(
                    self.current_summary.opening_end,
                    self.current_summary.middlegame_end,
                )
            time_chart.set_navigation_callback(self._navigate_to_ply_from_graph)
            time_chart.set_hover_callback(self._on_time_economy_hover)
            if self._game_model:
                time_chart.set_current_ply(self._game_model.get_active_move_ply())
            self.time_economy_chart = time_chart
            time_container = QWidget()
            time_layout = QVBoxLayout(time_container)
            time_layout.setContentsMargins(0, 0, 0, 0)
            time_layout.addWidget(time_chart)
            time_container.setProperty("section_name", title)
            self.content_layout.addWidget(time_container)
            self.content_layout.addSpacing(section_spacing)
        else:
            self.time_economy_chart = None
        
        # Game Highlights Section
        if self.current_summary and self.current_summary.highlights:
            self._highlight_mini_boards = []
            # Same left/right inset as the committed highlights layout so the
            # bordered box lines up with the 2-column sections above/below.
            pad_l = int(section_margins[0]) if len(section_margins) > 0 else 10
            pad_r = int(section_margins[2]) if len(section_margins) > 2 else pad_l

            highlights_header = self._create_highlights_header(
                header_font, header_text_color, left_margin=0, right_margin=pad_r
            )
            self.content_layout.addWidget(highlights_header)

            highlights_widget = self._create_highlights_widget(
                self.current_summary.highlights,
                self.current_summary.opening_end,
                self.current_summary.middlegame_end,
                text_color, label_font, value_font, section_bg_color, border_color
            )
            highlights_widget.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
            highlights_widget.setMinimumWidth(0)

            highlights_container = QWidget()
            highlights_container_layout = QVBoxLayout(highlights_container)
            highlights_container_layout.setContentsMargins(pad_l, 0, pad_r, 0)
            highlights_container_layout.setSpacing(0)
            highlights_container_layout.addWidget(highlights_widget)
            highlights_container.setProperty("section_name", "Game Highlights")

            self.content_layout.addWidget(highlights_container)
            self.content_layout.addSpacing(section_spacing)
        
        # Critical Moments Section
        self._add_section_header("Critical Moments", header_font, header_text_color)
        critical_layout = QHBoxLayout()
        critical_layout.setSpacing(player_spacing)
        
        # White critical moments - defensive check for None lists
        if (self.current_summary and 
            self.current_summary.white_top_worst is not None and 
            self.current_summary.white_top_best is not None):
            white_critical_widget = self._create_critical_moments_widget(
                white_name,
                self.current_summary.white_top_worst or [],
                self.current_summary.white_top_best or [],
                text_color, label_font, value_font, section_bg_color, border_color,
                is_white=True,
                missed_tactics=getattr(self.current_summary, "white_missed_tactics", None) or [],
                secondary_text_color=secondary_text_color,
            )
            critical_layout.addWidget(white_critical_widget, 1)
        
        # Black critical moments - defensive check for None lists
        if (self.current_summary and 
            self.current_summary.black_top_worst is not None and 
            self.current_summary.black_top_best is not None):
            black_critical_widget = self._create_critical_moments_widget(
                black_name,
                self.current_summary.black_top_worst or [],
                self.current_summary.black_top_best or [],
                text_color, label_font, value_font, section_bg_color, border_color,
                is_white=False,
                missed_tactics=getattr(self.current_summary, "black_missed_tactics", None) or [],
                secondary_text_color=secondary_text_color,
            )
            critical_layout.addWidget(black_critical_widget, 1)
        
        critical_container = QWidget()
        critical_container.setLayout(critical_layout)
        critical_container.setProperty("section_name", "Critical Moments")
        self.content_layout.addWidget(critical_container)
        
        self.content_layout.addSpacing(section_spacing)
        
        # Add stretch at end
        self.content_layout.addStretch()
    
    def _add_section_header(self, text: str, font: QFont, color: QColor) -> None:
        """Add a section header label.
        
        Args:
            text: Header text.
            font: Font to use.
            color: Text color.
        """
        header = QLabel(text)
        header.setFont(font)
        header.setStyleSheet(f"color: rgb({color.red()}, {color.green()}, {color.blue()}); border: none;")
        self.content_layout.addWidget(header)
    
    def _active_game_pgn(self) -> str:
        if self._game_model and self._game_model.active_game:
            return str(self._game_model.active_game.pgn or "")
        return ""

    def _game_clock(self) -> Optional[GameSummaryClock]:
        pgn = self._active_game_pgn()
        if pgn != self._clock_cache_pgn:
            self._clock_cache_pgn = pgn
            self._clock_cache = build_game_summary_clock(pgn)
            self._remaining_series_cache = build_remaining_time_series(pgn)
        return self._clock_cache

    def _remaining_time_series(self) -> Optional[RemainingTimeSeries]:
        self._game_clock()
        return self._remaining_series_cache

    def _clock_side(self, is_white: bool) -> Optional[SideClockSummary]:
        clock = self._game_clock()
        if clock is None:
            return None
        return clock.white if is_white else clock.black

    def _create_player_stats_widget(self, player_name: str, stats,
                                    text_color: QColor, label_font: QFont, value_font: QFont,
                                    bg_color: QColor, border_color: QColor,
                                    is_white: bool = True,
                                    clock_side: Optional[SideClockSummary] = None) -> QWidget:
        """Create a widget displaying player statistics.
        
        Args:
            player_name: Player name.
            stats: PlayerStatistics instance.
            text_color: Text color.
            label_font: Font for labels.
            value_font: Font for values.
            bg_color: Background color.
            border_color: Border color.
            
        Returns:
            QWidget with player statistics.
        """
        # Get widget config
        ui_config = self.config.get('ui', {})
        panel_config = ui_config.get('panels', {}).get('detail', {})
        summary_config = panel_config.get('summary', {})
        widgets_config = summary_config.get('widgets', {})
        
        border_radius = widgets_config.get('border_radius', 5)
        section_margins = widgets_config.get('section_margins', [10, 10, 10, 10])
        section_spacing = widgets_config.get('section_spacing', 8)
        grid_spacing = widgets_config.get('grid_spacing', 5)
        
        # Get player name label styling
        player_name_config = widgets_config.get('player_name_label', {})
        side_config = player_name_config.get('white' if is_white else 'black', {})
        player_label_bg = QColor(*side_config.get('background_color', [240, 240, 240] if is_white else [30, 30, 30]))
        player_label_text = QColor(*side_config.get('text_color', [30, 30, 30] if is_white else [240, 240, 240]))
        player_label_border_radius = side_config.get('border_radius', 3)
        player_label_padding = side_config.get('padding', [6, 4, 6, 4])
        player_label_font_weight = side_config.get('font_weight', 'bold')
        player_label_border_width = int(side_config.get('border_width', 1))
        
        widget = QWidget()
        widget.setStyleSheet(f"""
            QWidget {{
                background-color: rgb({bg_color.red()}, {bg_color.green()}, {bg_color.blue()});
                border: 1px solid rgb({border_color.red()}, {border_color.green()}, {border_color.blue()});
                border-radius: {border_radius}px;
            }}
        """)
        
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(section_margins[0], section_margins[1], section_margins[2], section_margins[3])
        layout.setSpacing(section_spacing)
        
        # Player name header with side-specific styling
        name_label = QLabel(player_name)
        name_label.setFont(label_font)
        border_css = (
            f"border: {max(0, player_label_border_width)}px solid rgb({border_color.red()}, {border_color.green()}, {border_color.blue()});"
            if int(player_label_border_width) > 0
            else "border: none;"
        )
        name_label.setStyleSheet(f"""
            QLabel {{
                background-color: rgb({player_label_bg.red()}, {player_label_bg.green()}, {player_label_bg.blue()});
                color: rgb({player_label_text.red()}, {player_label_text.green()}, {player_label_text.blue()});
                font-weight: {player_label_font_weight};
                {border_css}
                border-radius: {player_label_border_radius}px;
                padding: {player_label_padding[0]}px {player_label_padding[1]}px {player_label_padding[2]}px {player_label_padding[3]}px;
            }}
        """)
        layout.addWidget(name_label)
        
        # Statistics grid
        grid = QGridLayout()
        grid.setSpacing(grid_spacing)
        grid.setColumnStretch(1, 1)
        key_stats_cfg = summary_config.get("key_statistics", {})
        elo_separator_cfg = key_stats_cfg.get("elo_separator", {})
        
        # ACPL - defensive check for None/invalid values
        avg_cpl = stats.average_cpl if stats.average_cpl is not None else 0.0
        self._add_stat_row(
            grid, 0, "Average CPL:", f"{avg_cpl:.1f}", label_font, value_font, text_color,
            value_alignment=Qt.AlignmentFlag.AlignRight,
            kpi_id="average_cpl", kpi_value=float(avg_cpl),
        )
        # Accuracy - defensive check for None/invalid values
        accuracy = stats.accuracy if stats.accuracy is not None else 0.0
        self._add_stat_row(
            grid, 1, "Accuracy:", f"{accuracy:.1f}%", label_font, value_font, text_color,
            value_alignment=Qt.AlignmentFlag.AlignRight,
            kpi_id="accuracy", kpi_value=float(accuracy),
        )
        # Estimated Elo - defensive check for None/invalid values
        est_elo = stats.estimated_elo if stats.estimated_elo is not None else 0
        self._add_stat_row(
            grid, 2, "Est. Elo:", str(est_elo), label_font, value_font, text_color,
            value_alignment=Qt.AlignmentFlag.AlignRight,
            kpi_id="estimated_elo", kpi_value=float(est_elo),
        )
        self._add_stat_separator(grid, 3, elo_separator_cfg, border_color)
        # Total Moves - defensive check for None/invalid values
        total_moves = stats.total_moves if stats.total_moves is not None else 0
        self._add_stat_row(grid, 4, "Total Moves:", str(total_moves), label_font, value_font, text_color,
                           value_alignment=Qt.AlignmentFlag.AlignRight)
        # Best Move % - defensive check for None/invalid values
        best_move_pct = stats.best_move_percentage if stats.best_move_percentage is not None else 0.0
        self._add_stat_row(grid, 5, "Best Move %:", f"{best_move_pct:.1f}%", label_font, value_font, text_color,
                           value_alignment=Qt.AlignmentFlag.AlignRight)
        # Top3-Move Accuracy - defensive check for None/invalid values
        top3_move_pct = stats.top3_move_percentage if stats.top3_move_percentage is not None else 0.0
        self._add_stat_row(grid, 6, "Top3-Move Accuracy:", f"{top3_move_pct:.1f}%", label_font, value_font, text_color,
                           value_alignment=Qt.AlignmentFlag.AlignRight)
        # Blunder Rate - defensive check for None/invalid values
        blunder_rate = stats.blunder_rate if stats.blunder_rate is not None else 0.0
        self._add_stat_row(
            grid, 7, "Blunder Rate:", f"{blunder_rate:.1f}%", label_font, value_font, text_color,
            value_alignment=Qt.AlignmentFlag.AlignRight,
            kpi_id="blunder_rate", kpi_value=float(blunder_rate),
        )
        if clock_side is not None:
            labels = summary_config["clock_statistics"]
            clock_cfg = self.config["clock_time"]
            clock_rows = []
            if clock_side.median_move_seconds is not None:
                clock_rows.append((str(labels["median_move_time"]), clock_side.median_move_seconds))
            row = 9
            has_clock_rows = (
                clock_side.median_move_seconds is not None
                or clock_side.longest_think_seconds is not None
                or clock_side.remaining_at_end is not None
            )
            if has_clock_rows:
                self._add_stat_separator(grid, 8, elo_separator_cfg, border_color)
            if clock_side.median_move_seconds is not None:
                self._add_stat_row(
                    grid, row, str(labels["median_move_time"]),
                    format_clock_time(clock_side.median_move_seconds, clock_cfg),
                    label_font, value_font, text_color,
                    value_alignment=Qt.AlignmentFlag.AlignRight,
                )
                row += 1
            if clock_side.longest_think_seconds is not None:
                self._add_longest_think_row(
                    grid, row, str(labels["longest_think"]), clock_side,
                    label_font, value_font, text_color, grid_spacing,
                )
                row += 1
            if clock_side.remaining_at_end is not None:
                self._add_stat_row(
                    grid, row, str(labels["remaining_at_end"]),
                    format_clock_time(clock_side.remaining_at_end, clock_cfg),
                    label_font, value_font, text_color,
                    value_alignment=Qt.AlignmentFlag.AlignRight,
                )
        
        layout.addLayout(grid)
        layout.addStretch()
        
        return widget
    
    def _add_stat_separator(
        self,
        grid: QGridLayout,
        row: int,
        separator_cfg: Dict[str, Any],
        fallback_color: QColor,
    ) -> None:
        """Add a horizontal separator row spanning the statistics grid."""
        if isinstance(separator_cfg, dict) and separator_cfg.get("enabled", True) is False:
            return

        color_rgb = separator_cfg.get("color") if isinstance(separator_cfg, dict) else None
        if isinstance(color_rgb, list) and len(color_rgb) >= 3:
            sep_color = QColor(int(color_rgb[0]), int(color_rgb[1]), int(color_rgb[2]))
        else:
            sep_color = fallback_color

        height = 1
        margins = [6, 4]
        if isinstance(separator_cfg, dict):
            height = max(1, int(separator_cfg.get("height", 1) or 1))
            raw_margins = separator_cfg.get("margins", [6, 4])
            if isinstance(raw_margins, list) and len(raw_margins) >= 2:
                margins = [int(raw_margins[0]), int(raw_margins[1])]

        line = QFrame()
        line.setFrameShape(QFrame.Shape.HLine)
        line.setFrameShadow(QFrame.Shadow.Plain)
        line.setFixedHeight(height)
        line.setStyleSheet(
            f"""
            QFrame {{
                background-color: rgb({sep_color.red()}, {sep_color.green()}, {sep_color.blue()});
                border: none;
                max-height: {height}px;
                min-height: {height}px;
            }}
            """
        )

        wrap = QWidget()
        wrap.setStyleSheet("background: transparent; border: none;")
        wrap_layout = QVBoxLayout(wrap)
        wrap_layout.setContentsMargins(0, margins[0], 0, margins[1])
        wrap_layout.setSpacing(0)
        wrap_layout.addWidget(line)
        grid.addWidget(wrap, row, 0, 1, 2)

    def _add_stat_row(
        self,
        grid: QGridLayout,
        row: int,
        label_text: str,
        value_text: str,
        label_font: QFont,
        value_font: QFont,
        text_color: QColor,
        value_alignment: Qt.AlignmentFlag = Qt.AlignmentFlag.AlignLeft,
        *,
        kpi_id: Optional[str] = None,
        kpi_value: Optional[float] = None,
    ) -> None:
        """Add a statistics row to a grid.
        
        Args:
            grid: QGridLayout to add to.
            row: Row index.
            label_text: Label text.
            value_text: Value text.
            label_font: Font for label.
            value_font: Font for value.
            text_color: Text color.
            value_alignment: Horizontal alignment for the value label.
            kpi_id: Optional KPI tip id for hover explanation popup.
            kpi_value: Numeric value for the KPI scale marker.
        """
        label = QLabel(label_text)
        label.setFont(label_font)
        label.setStyleSheet(f"color: rgb({text_color.red()}, {text_color.green()}, {text_color.blue()}); border: none;")
        grid.addWidget(label, row, 0)

        tip = None
        if kpi_id is not None and kpi_value is not None:
            tip = build_kpi_tip(kpi_id, float(kpi_value), value_text, self.config)
        if tip is not None:
            value: QLabel = HoverableKpiValueLabel(value_text)
            value.attach_kpi_tip(tip, self._ensure_kpi_explain_popup())
        else:
            value = QLabel(value_text)
        value.setFont(value_font)
        value.setAlignment(value_alignment | Qt.AlignmentFlag.AlignVCenter)
        value.setStyleSheet(f"color: rgb({text_color.red()}, {text_color.green()}, {text_color.blue()}); border: none;")
        grid.addWidget(value, row, 1)

    def _add_longest_think_row(
        self,
        grid: QGridLayout,
        row: int,
        label_text: str,
        clock_side: SideClockSummary,
        label_font: QFont,
        value_font: QFont,
        text_color: QColor,
        spacing: int,
    ) -> None:
        label = QLabel(label_text)
        label.setFont(label_font)
        label.setStyleSheet(
            f"color: rgb({text_color.red()}, {text_color.green()}, {text_color.blue()}); border: none;"
        )
        grid.addWidget(label, row, 0)

        value_host = QWidget()
        value_host.setStyleSheet("background: transparent; border: none;")
        value_layout = QHBoxLayout(value_host)
        value_layout.setContentsMargins(0, 0, 0, 0)
        value_layout.setSpacing(spacing)
        value_layout.addStretch()
        time_text = format_clock_time(clock_side.longest_think_seconds, self.config["clock_time"])
        time_label = QLabel(time_text)
        time_label.setFont(value_font)
        time_label.setStyleSheet(
            f"color: rgb({text_color.red()}, {text_color.green()}, {text_color.blue()}); border: none;"
        )
        value_layout.addWidget(time_label)
        move_text = longest_think_move_label(clock_side)
        if move_text and clock_side.longest_think_ply is not None:
            ply = int(clock_side.longest_think_ply)
            move_number = (ply + 1) // 2
            is_white = ply % 2 == 1
            move_label = ClickableMoveLabel(
                move_text, move_number, is_white, self._game_controller
            )
            move_label.setFont(value_font)
            move_label.setFrameShape(QLabel.Shape.NoFrame)
            move_label.setStyleSheet(
                f"QLabel {{ color: rgb({text_color.red()}, {text_color.green()}, {text_color.blue()}); "
                f"border: none; background: transparent; padding: 0px; margin: 0px; "
                f"text-decoration: underline; }}"
            )
            tip = str(
                self.config["ui"]["panels"]["detail"]["summary"]["clock_statistics"]["longest_think_tip"]
            ).format(time=time_text)
            self._attach_half_move_tip(move_label, move_number, is_white, description=tip)
            value_layout.addWidget(move_label)
        grid.addWidget(value_host, row, 1)
    
    def _create_classification_widget(
        self,
        player_name: str,
        pie_data: Dict[str, int],
        stats,
        text_color: QColor,
        label_font: QFont,
        bg_color: QColor,
        border_color: QColor,
        is_white: bool = True,
        opponent_pie_data: Optional[Dict[str, int]] = None,
        player_legend_label: str = "White",
        opponent_legend_label: str = "Black",
    ) -> QWidget:
        """Create a widget with pie chart and move counts.
        
        Args:
            player_name: Player name.
            pie_data: Dictionary mapping categories to counts.
            stats: PlayerStatistics instance.
            text_color: Text color.
            label_font: Font for labels.
            bg_color: Background color.
            border_color: Border color.
            opponent_pie_data: Other side's classification counts for hover comparison.
            player_legend_label: Hover tooltip label for this pie.
            opponent_legend_label: Hover tooltip label for the comparison pie.
            
        Returns:
            QWidget with pie chart and counts.
        """
        # Get widget config
        ui_config = self.config.get('ui', {})
        panel_config = ui_config.get('panels', {}).get('detail', {})
        summary_config = panel_config.get('summary', {})
        widgets_config = summary_config.get('widgets', {})
        
        border_radius = widgets_config.get('border_radius', 5)
        section_margins = widgets_config.get('section_margins', [10, 10, 10, 10])
        classification_widget_spacing = widgets_config.get('classification_widget_spacing', 10)
        counts_layout_spacing = widgets_config.get('counts_layout_spacing', 3)
        row_spacing = widgets_config.get('row_spacing', 5)
        color_indicator_size = widgets_config.get('color_indicator_size', [12, 12])
        color_indicator_border_width = int(widgets_config.get("color_indicator_border_width", 1) or 0)
        color_indicator_border_width = max(0, min(4, color_indicator_border_width))
        
        # Get player name label styling
        player_name_config = widgets_config.get('player_name_label', {})
        side_config = player_name_config.get('white' if is_white else 'black', {})
        player_label_bg = QColor(*side_config.get('background_color', [240, 240, 240] if is_white else [30, 30, 30]))
        player_label_text = QColor(*side_config.get('text_color', [30, 30, 30] if is_white else [240, 240, 240]))
        player_label_border_radius = side_config.get('border_radius', 3)
        player_label_padding = side_config.get('padding', [6, 4, 6, 4])
        player_label_font_weight = side_config.get('font_weight', 'bold')
        player_label_border_width = int(side_config.get('border_width', 1))
        
        widget = QWidget()
        widget.setStyleSheet(f"""
            QWidget {{
                background-color: rgb({bg_color.red()}, {bg_color.green()}, {bg_color.blue()});
                border: 1px solid rgb({border_color.red()}, {border_color.green()}, {border_color.blue()});
                border-radius: {border_radius}px;
            }}
        """)
        
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(section_margins[0], section_margins[1], section_margins[2], section_margins[3])
        layout.setSpacing(classification_widget_spacing)
        
        # Player name header with side-specific styling
        name_label = QLabel(player_name)
        name_label.setFont(label_font)
        border_css = (
            f"border: {max(0, player_label_border_width)}px solid rgb({border_color.red()}, {border_color.green()}, {border_color.blue()});"
            if int(player_label_border_width) > 0
            else "border: none;"
        )
        name_label.setStyleSheet(f"""
            QLabel {{
                background-color: rgb({player_label_bg.red()}, {player_label_bg.green()}, {player_label_bg.blue()});
                color: rgb({player_label_text.red()}, {player_label_text.green()}, {player_label_text.blue()});
                font-weight: {player_label_font_weight};
                {border_css}
                border-radius: {player_label_border_radius}px;
                padding: {player_label_padding[0]}px {player_label_padding[1]}px {player_label_padding[2]}px {player_label_padding[3]}px;
            }}
        """)
        layout.addWidget(name_label)
        
        # Pie chart (optional White/Black comparison hover overlay)
        mcp_opts = summary_config.get('move_classification_pie')
        pie_chart = PieChartWidget(
            self.config,
            classification_pie_options=mcp_opts if isinstance(mcp_opts, dict) else None,
        )
        pie_chart.set_data(pie_data)
        if isinstance(mcp_opts, dict):
            pie_chart.set_comparison_labels(player_legend_label, opponent_legend_label)
            pie_chart.set_opponent_data(opponent_pie_data)
        layout.addWidget(pie_chart)
        
        # Move counts list
        counts_layout = QVBoxLayout()
        counts_layout.setSpacing(counts_layout_spacing)
        
        # Get colors from config
        colors_config = summary_config.get('colors', {})
        
        categories = [
            ('Book Move', stats.book_moves, colors_config.get('book_move', [150, 150, 150])),
            ('Brilliant', stats.brilliant_moves, colors_config.get('brilliant', [255, 215, 0])),
            ('Best Move', stats.best_moves, colors_config.get('best_move', [100, 255, 100])),
            ('Good Move', stats.good_moves, colors_config.get('good_move', [150, 255, 150])),
            ('Inaccuracy', stats.inaccuracies, colors_config.get('inaccuracy', [255, 255, 100])),
            ('Mistake', stats.mistakes, colors_config.get('mistake', [255, 200, 100])),
            ('Miss', stats.misses, colors_config.get('miss', [200, 100, 255])),
            ('Blunder', stats.blunders, colors_config.get('blunder', [255, 100, 100])),
        ]
        
        for category, count, color in categories:
            # Defensive check: ensure count is valid and > 0
            count_val = count if count is not None else 0
            if count_val > 0:
                row = QHBoxLayout()
                row.setSpacing(row_spacing)
                
                # Color indicator - defensive check for color tuple
                color_widget = QWidget()
                color_widget.setFixedSize(color_indicator_size[0], color_indicator_size[1])
                # Ensure color is a valid tuple/list with 3 elements
                color_r = color[0] if isinstance(color, (list, tuple)) and len(color) >= 1 else 150
                color_g = color[1] if isinstance(color, (list, tuple)) and len(color) >= 2 else 150
                color_b = color[2] if isinstance(color, (list, tuple)) and len(color) >= 3 else 150
                if color_indicator_border_width <= 0:
                    color_widget.setStyleSheet(
                        f"QWidget {{ background-color: rgb({color_r}, {color_g}, {color_b}); border: none; }}"
                    )
                else:
                    color_widget.setStyleSheet(
                        f"QWidget {{ background-color: rgb({color_r}, {color_g}, {color_b}); "
                        f"border: {color_indicator_border_width}px solid rgb({border_color.red()}, "
                        f"{border_color.green()}, {border_color.blue()}); }}"
                    )
                row.addWidget(color_widget)
                
                # Label
                label = QLabel(f"{category}: {count_val}")
                label.setFont(label_font)
                label.setStyleSheet(f"color: rgb({text_color.red()}, {text_color.green()}, {text_color.blue()}); border: none;")
                row.addWidget(label)
                
                row.addStretch()
                counts_layout.addLayout(row)
        
        layout.addLayout(counts_layout)
        layout.addStretch()
        
        return widget
    
    def _create_phase_analysis_widget(self, player_name: str, opening, middlegame, endgame,
                                     text_color: QColor, label_font: QFont, value_font: QFont,
                                     bg_color: QColor, border_color: QColor,
                                     is_white: bool = True, endgame_type: Optional[str] = None,
                                     opening_end: int = 0, middlegame_end: int = 0,
                                     game_controller: Optional[GameController] = None,
                                     total_moves: int = 0, moves: List = None) -> QWidget:
        """Create a widget displaying phase analysis.
        
        Args:
            player_name: Player name.
            opening: PhaseStatistics for opening.
            middlegame: PhaseStatistics for middlegame.
            endgame: PhaseStatistics for endgame.
            text_color: Text color.
            label_font: Font for labels.
            value_font: Font for values.
            bg_color: Background color.
            border_color: Border color.
            
        Returns:
            QWidget with phase analysis.
        """
        # Get widget config
        ui_config = self.config.get('ui', {})
        panel_config = ui_config.get('panels', {}).get('detail', {})
        summary_config = panel_config.get('summary', {})
        widgets_config = summary_config.get('widgets', {})
        
        border_radius = widgets_config.get('border_radius', 5)
        section_margins = widgets_config.get('section_margins', [10, 10, 10, 10])
        section_spacing = widgets_config.get('section_spacing', 8)
        grid_spacing = widgets_config.get('grid_spacing', 5)
        phase_spacing = widgets_config.get('phase_spacing', 1)
        
        # Get player name label styling
        player_name_config = widgets_config.get('player_name_label', {})
        side_config = player_name_config.get('white' if is_white else 'black', {})
        player_label_bg = QColor(*side_config.get('background_color', [240, 240, 240] if is_white else [30, 30, 30]))
        player_label_text = QColor(*side_config.get('text_color', [30, 30, 30] if is_white else [240, 240, 240]))
        player_label_border_radius = side_config.get('border_radius', 3)
        player_label_padding = side_config.get('padding', [6, 4, 6, 4])
        player_label_font_weight = side_config.get('font_weight', 'bold')
        player_label_border_width = int(side_config.get('border_width', 1))
        
        widget = QWidget()
        widget.setStyleSheet(f"""
            QWidget {{
                background-color: rgb({bg_color.red()}, {bg_color.green()}, {bg_color.blue()});
                border: 1px solid rgb({border_color.red()}, {border_color.green()}, {border_color.blue()});
                border-radius: {border_radius}px;
            }}
        """)
        
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(section_margins[0], section_margins[1], section_margins[2], section_margins[3])
        layout.setSpacing(section_spacing)
        
        # Player name header with side-specific styling
        name_label = QLabel(player_name)
        name_label.setFont(label_font)
        border_css = (
            f"border: {max(0, player_label_border_width)}px solid rgb({border_color.red()}, {border_color.green()}, {border_color.blue()});"
            if int(player_label_border_width) > 0
            else "border: none;"
        )
        name_label.setStyleSheet(f"""
            QLabel {{
                background-color: rgb({player_label_bg.red()}, {player_label_bg.green()}, {player_label_bg.blue()});
                color: rgb({player_label_text.red()}, {player_label_text.green()}, {player_label_text.blue()});
                font-weight: {player_label_font_weight};
                {border_css}
                border-radius: {player_label_border_radius}px;
                padding: {player_label_padding[0]}px {player_label_padding[1]}px {player_label_padding[2]}px {player_label_padding[3]}px;
            }}
        """)
        layout.addWidget(name_label)
        
        # Phase statistics grid
        grid = QGridLayout()
        grid.setSpacing(grid_spacing)
        grid.setColumnStretch(1, 1)
        
        row = 0
        for phase_name, phase_stats in [("Opening", opening), ("Middlegame", middlegame), ("Endgame", endgame)]:
            # Calculate move range for this phase (only for Opening and Middlegame)
            # Also store the actual move number to use for navigation
            actual_move_number = 0
            if phase_name == "Opening":
                move_range = f"(.. move {opening_end})" if opening_end > 0 else ""
                actual_move_number = opening_end
            elif phase_name == "Middlegame":
                # If middlegame_end > total_moves, it means there's no endgame, so show the actual last move
                display_move = min(middlegame_end, total_moves) if total_moves > 0 else middlegame_end
                move_range = f"(.. move {display_move})" if display_move > 0 else ""
                # Store display_move for use in clickable label (use displayed move, not middlegame_end)
                actual_move_number = display_move
            else:  # Endgame - no move count
                move_range = ""
            
            # Phase header with move count
            if phase_name == "Endgame":
                # For endgame, show type on a separate line (no move count)
                if endgame_type:
                    if endgame_type == "Endgame":
                        # Catch-all: show "(undefined)"
                        phase_label_text = "Endgame\n(undefined)"
                    else:
                        # Specific type: show type name without "Endgame" suffix
                        phase_label_text = f"Endgame\n({endgame_type})"
                else:
                    phase_label_text = "Endgame"
                
                phase_label = QLabel(phase_label_text)
                phase_label.setFont(label_font)
                phase_label.setStyleSheet(f"color: rgb({text_color.red()}, {text_color.green()}, {text_color.blue()}); font-weight: bold; border: none;")
                grid.addWidget(phase_label, row, 0, 1, 2)
                row += 1
            else:
                # Opening and Middlegame: show phase name and clickable move count
                phase_header_layout = QHBoxLayout()
                phase_header_layout.setContentsMargins(0, 0, 0, 0)
                phase_header_layout.setSpacing(0)
                
                # Phase name label
                phase_name_label = QLabel(phase_name)
                phase_name_label.setFont(label_font)
                phase_name_label.setStyleSheet(f"color: rgb({text_color.red()}, {text_color.green()}, {text_color.blue()}); font-weight: bold; border: none;")
                phase_header_layout.addWidget(phase_name_label)
                
                # Clickable move count (if available)
                if move_range and game_controller:
                    # Use the actual_move_number (which is the displayed move number)
                    move_number = actual_move_number
                    
                    # Determine which side made the move at the phase boundary
                    # Default to Black's move (most common case - phase boundaries typically end after Black's move)
                    is_white_move = False
                    if moves and move_number > 0 and move_number <= len(moves):
                        # Check the move at this move number (1-indexed, so subtract 1 for list index)
                        move_data = moves[move_number - 1]
                        # If the game ends at this move and only white_move exists, it's White's move
                        # This happens when the game ends on White's move (e.g., checkmate by White)
                        if move_number == total_moves and move_data.white_move and not move_data.black_move:
                            is_white_move = True
                        # Otherwise, phase boundaries typically end with Black's move
                        # (since a full move = white move + black move)
                    
                    # Move count is clickable - use ClickableMoveLabel
                    move_count_label = ClickableMoveLabel(
                        f" {move_range}",  # Include space before parentheses
                        move_number,
                        is_white_move,  # Determine based on actual move data
                        game_controller
                    )
                    move_count_label.setFont(label_font)
                    move_count_label.setFrameShape(QLabel.Shape.NoFrame)
                    move_count_label.setStyleSheet(f"color: rgb({text_color.red()}, {text_color.green()}, {text_color.blue()}); font-weight: bold; border: none; background: transparent; padding: 0px; margin: 0px; text-decoration: underline;")
                    self._attach_half_move_tip(move_count_label, move_number, is_white_move)
                    phase_header_layout.addWidget(move_count_label)
                elif move_range:
                    # Move count not clickable (no game controller)
                    move_count_label = QLabel(f" {move_range}")
                    move_count_label.setFont(label_font)
                    move_count_label.setStyleSheet(f"color: rgb({text_color.red()}, {text_color.green()}, {text_color.blue()}); font-weight: bold; border: none;")
                    phase_header_layout.addWidget(move_count_label)
                
                phase_header_layout.addStretch()
                
                # Container widget for the header layout
                phase_header_widget = QWidget()
                phase_header_widget.setLayout(phase_header_layout)
                phase_header_widget.setStyleSheet("border: none; background: transparent;")
                grid.addWidget(phase_header_widget, row, 0, 1, 2)
                row += 1
            
            # Accuracy - show "-" if phase has no moves, otherwise show percentage
            if phase_stats.moves == 0:
                accuracy_str = "-"
            else:
                phase_accuracy = phase_stats.accuracy if phase_stats.accuracy is not None else 0.0
                accuracy_str = f"{phase_accuracy:.1f}%"
            self._add_stat_row(
                grid, row, "  Accuracy:", accuracy_str, label_font, value_font, text_color,
                value_alignment=Qt.AlignmentFlag.AlignRight,
            )
            row += 1
            # ACPL - defensive check for None/invalid values
            phase_acpl = phase_stats.average_cpl if phase_stats.average_cpl is not None else 0.0
            self._add_stat_row(
                grid, row, "  ACPL:", f"{phase_acpl:.1f}", label_font, value_font, text_color,
                value_alignment=Qt.AlignmentFlag.AlignRight,
            )
            row += 1
            
            # Add spacing after ACPL (before next phase header) - but not after the last phase
            if phase_name != "Endgame":
                # Add an empty spacer row to create visual spacing (no border)
                spacer_label = QLabel("")
                spacer_label.setFixedHeight(8)  # Fixed 8 pixel spacing
                spacer_label.setStyleSheet("border: none;")  # Ensure spacer has no border
                grid.addWidget(spacer_label, row, 0, 1, 2)
                row += 1
        
        layout.addLayout(grid)
        layout.addStretch()
        
        return widget
    
    def _create_critical_moments_widget(self, player_name: str, top_worst: List, top_best: List,
                                        text_color: QColor, label_font: QFont, value_font: QFont,
                                        bg_color: QColor, border_color: QColor,
                                        is_white: bool = True,
                                        missed_tactics: Optional[List] = None,
                                        secondary_text_color: Optional[QColor] = None) -> QWidget:
        """Create a widget displaying critical moments.
        
        Args:
            player_name: Player name.
            top_worst: List of CriticalMove instances (top 3 worst).
            top_best: List of CriticalMove instances (top 3 best).
            text_color: Text color.
            label_font: Font for labels.
            value_font: Font for values.
            bg_color: Background color.
            border_color: Border color.
            is_white: True for White's column.
            missed_tactics: Optional list of CriticalMove instances (missed tactics).
            secondary_text_color: Color for Best:/Missed: sublines under played moves.
            
        Returns:
            QWidget with critical moments.
        """
        if secondary_text_color is None:
            secondary_text_color = text_color
        alt_r, alt_g, alt_b = (
            secondary_text_color.red(),
            secondary_text_color.green(),
            secondary_text_color.blue(),
        )
        secondary_label_qss = (
            f"color: rgb({alt_r}, {alt_g}, {alt_b}); border: none;"
        )
        secondary_label_scoped_qss = (
            f"QLabel {{ color: rgb({alt_r}, {alt_g}, {alt_b}); border: none; "
            f"background: transparent; padding: 0px; margin: 0px; }}"
        )
        prefix_metrics = QFontMetrics(value_font)

        def _aligned_subline(prefix_text: str, text: str, *, scoped: bool = False) -> Tuple[QWidget, QLabel]:
            """Subline indented to match move text after the list prefix (e.g. '1. ')."""
            row = QWidget()
            row.setStyleSheet("border: none; background: transparent;")
            row_layout = QHBoxLayout(row)
            row_layout.setContentsMargins(0, 0, 0, 0)
            row_layout.setSpacing(0)
            spacer = QWidget()
            spacer.setFixedWidth(prefix_metrics.horizontalAdvance(prefix_text))
            spacer.setStyleSheet("border: none; background: transparent;")
            row_layout.addWidget(spacer)
            label = QLabel(text)
            label.setFont(value_font)
            label.setStyleSheet(secondary_label_scoped_qss if scoped else secondary_label_qss)
            row_layout.addWidget(label)
            row_layout.addStretch()
            return row, label

        # Get widget config
        ui_config = self.config.get('ui', {})
        panel_config = ui_config.get('panels', {}).get('detail', {})
        summary_config = panel_config.get('summary', {})
        widgets_config = summary_config.get('widgets', {})
        
        border_radius = widgets_config.get('border_radius', 5)
        section_margins = widgets_config.get('section_margins', [10, 10, 10, 10])
        section_spacing = widgets_config.get('section_spacing', 8)
        critical_moments_list_spacing = widgets_config.get('critical_moments_list_spacing', 3)
        critical_moments_section_spacing = widgets_config.get('critical_moments_section_spacing', 10)
        worst_n, best_n, missed_n = critical_moments_display_counts(self.config)
        
        # Get player name label styling
        player_name_config = widgets_config.get('player_name_label', {})
        side_config = player_name_config.get('white' if is_white else 'black', {})
        player_label_bg = QColor(*side_config.get('background_color', [240, 240, 240] if is_white else [30, 30, 30]))
        player_label_text = QColor(*side_config.get('text_color', [30, 30, 30] if is_white else [240, 240, 240]))
        player_label_border_radius = side_config.get('border_radius', 3)
        player_label_padding = side_config.get('padding', [6, 4, 6, 4])
        player_label_font_weight = side_config.get('font_weight', 'bold')
        player_label_border_width = int(side_config.get('border_width', 1))
        
        widget = QWidget()
        widget.setStyleSheet(f"""
            QWidget {{
                background-color: rgb({bg_color.red()}, {bg_color.green()}, {bg_color.blue()});
                border: 1px solid rgb({border_color.red()}, {border_color.green()}, {border_color.blue()});
                border-radius: {border_radius}px;
            }}
        """)
        
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(section_margins[0], section_margins[1], section_margins[2], section_margins[3])
        layout.setSpacing(section_spacing)
        
        # Player name header with side-specific styling
        name_label = QLabel(player_name)
        name_label.setFont(label_font)
        border_css = (
            f"border: {max(0, player_label_border_width)}px solid rgb({border_color.red()}, {border_color.green()}, {border_color.blue()});"
            if int(player_label_border_width) > 0
            else "border: none;"
        )
        name_label.setStyleSheet(f"""
            QLabel {{
                background-color: rgb({player_label_bg.red()}, {player_label_bg.green()}, {player_label_bg.blue()});
                color: rgb({player_label_text.red()}, {player_label_text.green()}, {player_label_text.blue()});
                font-weight: {player_label_font_weight};
                {border_css}
                border-radius: {player_label_border_radius}px;
                padding: {player_label_padding[0]}px {player_label_padding[1]}px {player_label_padding[2]}px {player_label_padding[3]}px;
            }}
        """)
        layout.addWidget(name_label)
        
        # Top 3 Worst Moves
        worst_label = QLabel(f"Top {worst_n} Worst Moves")
        worst_label.setFont(label_font)
        worst_label.setStyleSheet(f"color: rgb({text_color.red()}, {text_color.green()}, {text_color.blue()}); font-weight: bold; border: none;")
        layout.addWidget(worst_label)
        
        worst_layout = QVBoxLayout()
        worst_layout.setSpacing(critical_moments_list_spacing)
        r, g, b = text_color.red(), text_color.green(), text_color.blue()
        label_qss = (
            f"QLabel {{ color: rgb({r}, {g}, {b}); border: none; "
            f"background: transparent; padding: 0px; margin: 0px; }}"
        )
        clickable_qss = (
            f"QLabel {{ color: rgb({r}, {g}, {b}); border: none; "
            f"background: transparent; padding: 0px; margin: 0px; "
            f"text-decoration: underline; }}"
        )
        row_qss = "QWidget { border: none; background: transparent; }"
        for i, move in enumerate(top_worst[:worst_n], 1):
            # Defensive checks for None/missing values in CriticalMove
            if not move:
                continue
            
            # Safe access to move attributes with fallbacks
            move_notation = move.move_notation if hasattr(move, 'move_notation') and move.move_notation else "N/A"
            assessment = move.assessment if hasattr(move, 'assessment') and move.assessment else "N/A"
            cpl = move.cpl if hasattr(move, 'cpl') and move.cpl is not None else 0.0
            move_number = move.move_number if hasattr(move, 'move_number') and move.move_number is not None else 1
            best_move = move.best_move if hasattr(move, 'best_move') and move.best_move else ""
            
            # Create a container widget with horizontal layout for the move line
            move_container = QWidget()
            move_container.setStyleSheet(row_qss)
            move_line_layout = QHBoxLayout(move_container)
            move_line_layout.setContentsMargins(0, 0, 0, 0)
            move_line_layout.setSpacing(0)
            
            # Prefix (e.g., "1. ")
            prefix_text = f"{i}. "
            prefix_label = QLabel(prefix_text)
            prefix_label.setFont(value_font)
            prefix_label.setStyleSheet(label_qss)
            move_line_layout.addWidget(prefix_label)
            
            # Clickable move notation (e.g., "28. Rxd7")
            move_clickable = ClickableMoveLabel(move_notation, move_number, is_white, self._game_controller)
            move_clickable.setFont(value_font)
            move_clickable.setFrameShape(QLabel.Shape.NoFrame)
            move_clickable.setStyleSheet(clickable_qss)
            self._attach_critical_move_tip(move_clickable, move, is_white)
            move_line_layout.addWidget(move_clickable)
            
            # Assessment part (e.g., " (Blunder, CPL: 9463)")
            assessment_text = f" ({assessment}, CPL: {cpl:.0f})"
            pressure_mark = critical_time_pressure_mark(move, self.config)
            if pressure_mark:
                assessment_text = f" ({assessment}, CPL: {cpl:.0f}, {pressure_mark})"
            assessment_label = QLabel(assessment_text)
            assessment_label.setFont(value_font)
            assessment_label.setStyleSheet(label_qss)
            move_line_layout.addWidget(assessment_label)
            
            move_line_layout.addStretch()
            
            # Create container for the full move entry (move line + best move line if available)
            full_move_container = QWidget()
            full_move_container.setStyleSheet(row_qss)
            full_move_layout = QVBoxLayout(full_move_container)
            full_move_layout.setContentsMargins(0, 0, 0, 0)
            full_move_layout.setSpacing(0)
            full_move_layout.addWidget(move_container)
            
            # Best move line if available — align with move notation (after list prefix)
            if best_move:
                best_row, _best_label = _aligned_subline(prefix_text, f"Best: {best_move}")
                full_move_layout.addWidget(best_row)
            
            worst_layout.addWidget(full_move_container)
        layout.addLayout(worst_layout)
        
        layout.addSpacing(critical_moments_section_spacing)
        
        # Top 3 Best Moves
        best_label = QLabel(f"Top {best_n} Best Moves")
        best_label.setFont(label_font)
        best_label.setStyleSheet(f"color: rgb({text_color.red()}, {text_color.green()}, {text_color.blue()}); font-weight: bold; border: none;")
        layout.addWidget(best_label)
        
        best_layout = QVBoxLayout()
        best_layout.setSpacing(critical_moments_list_spacing)
        for i, move in enumerate(top_best[:best_n], 1):
            # Defensive checks for None/missing values in CriticalMove
            if not move:
                continue
            
            # Safe access to move attributes with fallbacks
            move_notation = move.move_notation if hasattr(move, 'move_notation') and move.move_notation else "N/A"
            assessment = move.assessment if hasattr(move, 'assessment') and move.assessment else "N/A"
            move_number = move.move_number if hasattr(move, 'move_number') and move.move_number is not None else 1
            
            # Create a container widget with horizontal layout for the move line
            move_container = QWidget()
            move_container.setStyleSheet(row_qss)
            move_line_layout = QHBoxLayout(move_container)
            move_line_layout.setContentsMargins(0, 0, 0, 0)
            move_line_layout.setSpacing(0)
            
            # Prefix (e.g., "1. ")
            prefix_label = QLabel(f"{i}. ")
            prefix_label.setFont(value_font)
            prefix_label.setStyleSheet(label_qss)
            move_line_layout.addWidget(prefix_label)
            
            # Clickable move notation (e.g., "5. d5")
            move_clickable = ClickableMoveLabel(move_notation, move_number, is_white, self._game_controller)
            move_clickable.setFont(value_font)
            move_clickable.setFrameShape(QLabel.Shape.NoFrame)
            move_clickable.setStyleSheet(clickable_qss)
            self._attach_critical_move_tip(move_clickable, move, is_white)
            move_line_layout.addWidget(move_clickable)
            
            # Assessment part (e.g., " (Best Move, CP gain: +130)")
            assessment_text = f" ({assessment}, {format_best_move_stat(move)})"
            assessment_label = QLabel(assessment_text)
            assessment_label.setFont(value_font)
            assessment_label.setStyleSheet(label_qss)
            move_line_layout.addWidget(assessment_label)
            
            move_line_layout.addStretch()
            best_layout.addWidget(move_container)
        layout.addLayout(best_layout)

        missed_list = [m for m in (missed_tactics or []) if m][:missed_n]
        if missed_list:
            layout.addSpacing(critical_moments_section_spacing)
            missed_label = QLabel("Missed Tactics")
            missed_label.setFont(label_font)
            missed_label.setStyleSheet(
                f"color: rgb({r}, {g}, {b}); font-weight: bold; border: none;"
            )
            layout.addWidget(missed_label)

            missed_layout = QVBoxLayout()
            missed_layout.setSpacing(critical_moments_list_spacing)
            for i, move in enumerate(missed_list, 1):
                move_notation = (
                    move.move_notation
                    if hasattr(move, "move_notation") and move.move_notation
                    else "N/A"
                )
                assessment = (
                    move.assessment
                    if hasattr(move, "assessment") and move.assessment
                    else "N/A"
                )
                move_number = (
                    move.move_number
                    if hasattr(move, "move_number") and move.move_number is not None
                    else 1
                )
                missed_line = format_missed_tactic_line(move)

                full_move_container = QWidget()
                full_move_container.setStyleSheet(row_qss)
                full_move_layout = QVBoxLayout(full_move_container)
                full_move_layout.setContentsMargins(0, 0, 0, 0)
                full_move_layout.setSpacing(0)

                move_container = QWidget()
                move_container.setStyleSheet(row_qss)
                move_line_layout = QHBoxLayout(move_container)
                move_line_layout.setContentsMargins(0, 0, 0, 0)
                move_line_layout.setSpacing(0)

                prefix_text = f"{i}. "
                prefix_label = QLabel(prefix_text)
                prefix_label.setFont(value_font)
                prefix_label.setStyleSheet(label_qss)
                move_line_layout.addWidget(prefix_label)

                move_clickable = ClickableMoveLabel(
                    move_notation, move_number, is_white, self._game_controller
                )
                move_clickable.setFont(value_font)
                move_clickable.setFrameShape(QLabel.Shape.NoFrame)
                move_clickable.setStyleSheet(clickable_qss)
                self._attach_critical_move_tip(move_clickable, move, is_white)
                move_line_layout.addWidget(move_clickable)

                assessment_label = QLabel(f" ({assessment})")
                assessment_label.setFont(value_font)
                assessment_label.setStyleSheet(label_qss)
                move_line_layout.addWidget(assessment_label)
                move_line_layout.addStretch()
                full_move_layout.addWidget(move_container)

                if missed_line:
                    missed_row, missed_sub = _aligned_subline(
                        prefix_text, missed_line, scoped=True
                    )
                    missed_sub.setStyleSheet(secondary_label_scoped_qss)
                    full_move_layout.addWidget(missed_row)

                missed_layout.addWidget(full_move_container)
            layout.addLayout(missed_layout)
        
        layout.addStretch()
        
        return widget
    
    def _create_highlights_header(
        self,
        header_font: QFont,
        color: QColor,
        left_margin: int = 0,
        right_margin: int = 0,
    ) -> QWidget:
        """Header row for Game Highlights with List | Cards switch."""
        row = QWidget()
        row.setStyleSheet("background: transparent; border: none;")
        layout = QHBoxLayout(row)
        # Match the highlights box inset so List|Cards lines up with its border.
        layout.setContentsMargins(max(0, int(left_margin)), 0, max(0, int(right_margin)), 0)
        layout.setSpacing(8)

        header = QLabel("Game Highlights")
        header.setFont(header_font)
        header.setStyleSheet(f"color: rgb({color.red()}, {color.green()}, {color.blue()}); border: none;")
        layout.addWidget(header, 1)

        switch = QWidget()
        switch_layout = QHBoxLayout(switch)
        switch_layout.setContentsMargins(0, 0, 0, 0)
        switch_layout.setSpacing(0)
        group = QButtonGroup(row)
        group.setExclusive(True)
        self._highlights_mode_buttons = {}

        summary_cfg = self.config.get("ui", {}).get("panels", {}).get("detail", {}).get("summary", {})
        view_mode_cfg = summary_cfg.get("highlights", {}).get("view_mode", {})
        colors_cfg = summary_cfg.get("colors", {})

        def _rgb(value, fallback: List[int]) -> List[int]:
            if isinstance(value, list) and len(value) >= 3:
                return [int(value[0]), int(value[1]), int(value[2])]
            return list(fallback)

        text_rgb = _rgb(view_mode_cfg.get("text"), _rgb(colors_cfg.get("text"), [200, 200, 200]))
        muted = _rgb(view_mode_cfg.get("muted"), [max(0, c - 40) for c in text_rgb])
        border = _rgb(view_mode_cfg.get("border"), _rgb(colors_cfg.get("border"), [60, 60, 65]))
        inactive_bg = _rgb(
            view_mode_cfg.get("inactive_background"),
            _rgb(colors_cfg.get("section_background"), [45, 45, 50]),
        )
        active_bg = _rgb(view_mode_cfg.get("active_background"), [70, 90, 130])
        active_tc = _rgb(
            view_mode_cfg.get("active_text"),
            _rgb(colors_cfg.get("header_text"), [240, 240, 240]),
        )
        font_pt = max(8, int(scale_font_size(view_mode_cfg.get("font_size", 10))))
        # Widget stylesheets override the application QToolTip theme.
        tooltip_ss = tooltip_qss_block(self.config)

        for i, (mode, label) in enumerate(_HIGHLIGHTS_MODE_LABELS):
            btn = QToolButton()
            btn.setText(label)
            btn.setCheckable(True)
            btn.setAutoRaise(False)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setToolTip(wrap_tooltip_text(f"Highlights layout: {label}"))
            group.addButton(btn)
            self._highlights_mode_buttons[mode] = btn
            switch_layout.addWidget(btn)
            btn.clicked.connect(lambda checked=False, m=mode: self._on_highlights_mode_selected(m))

            radius_left = "4px" if i == 0 else "0px"
            radius_right = "4px" if i == len(_HIGHLIGHTS_MODE_LABELS) - 1 else "0px"
            margin_left = "-1px" if i > 0 else "0px"
            btn.setStyleSheet(
                f"""
                QToolButton {{
                    color: rgb({muted[0]}, {muted[1]}, {muted[2]});
                    background-color: rgb({inactive_bg[0]}, {inactive_bg[1]}, {inactive_bg[2]});
                    border: 1px solid rgb({border[0]}, {border[1]}, {border[2]});
                    border-top-left-radius: {radius_left};
                    border-bottom-left-radius: {radius_left};
                    border-top-right-radius: {radius_right};
                    border-bottom-right-radius: {radius_right};
                    margin-left: {margin_left};
                    padding: 3px 10px;
                    font-size: {font_pt}pt;
                }}
                QToolButton:hover {{
                    color: rgb({text_rgb[0]}, {text_rgb[1]}, {text_rgb[2]});
                }}
                QToolButton:checked {{
                    color: rgb({active_tc[0]}, {active_tc[1]}, {active_tc[2]});
                    background-color: rgb({active_bg[0]}, {active_bg[1]}, {active_bg[2]});
                    border-color: rgb({active_bg[0]}, {active_bg[1]}, {active_bg[2]});
                    font-weight: bold;
                }}
                {tooltip_ss}
                """
            )

        self._update_highlights_mode_switch()
        layout.addWidget(switch, 0, Qt.AlignmentFlag.AlignVCenter)
        return row

    def _update_highlights_mode_switch(self) -> None:
        for mode, btn in self._highlights_mode_buttons.items():
            btn.blockSignals(True)
            btn.setChecked(mode == self._highlights_mode)
            btn.blockSignals(False)

    def _on_highlights_mode_selected(self, mode: str) -> None:
        if mode not in _HIGHLIGHTS_MODE_ORDER or mode == self._highlights_mode:
            self._update_highlights_mode_switch()
            return
        self._highlights_mode = mode
        self._update_highlights_mode_switch()
        if self.current_summary is not None:
            self._clear_content()
            self._build_summary_content(
                total_moves=len(self._latest_moves),
                moves=self._latest_moves,
            )

    def _create_highlights_widget(self, highlights: List, opening_end: int, middlegame_end: int,
                                 text_color: QColor, label_font: QFont, value_font: QFont,
                                 bg_color: QColor, border_color: QColor) -> QWidget:
        """Create a widget displaying game highlights.
        
        Args:
            highlights: List of GameHighlight instances.
            opening_end: Move number where opening phase ends.
            middlegame_end: Move number where middlegame phase ends.
            text_color: Text color.
            label_font: Font for labels.
            value_font: Font for values.
            bg_color: Background color.
            border_color: Border color.
            
        Returns:
            QWidget with game highlights.
        """
        # Get widget config
        ui_config = self.config.get('ui', {})
        panel_config = ui_config.get('panels', {}).get('detail', {})
        summary_config = panel_config.get('summary', {})
        widgets_config = summary_config.get('widgets', {})
        
        border_radius = widgets_config.get('border_radius', 5)
        section_margins = widgets_config.get('section_margins', [10, 10, 10, 10])
        section_spacing = widgets_config.get('section_spacing', 8)
        
        widget = QWidget()
        widget.setStyleSheet(f"""
            QWidget {{
                background-color: rgb({bg_color.red()}, {bg_color.green()}, {bg_color.blue()});
                border: 1px solid rgb({border_color.red()}, {border_color.green()}, {border_color.blue()});
                border-radius: {border_radius}px;
            }}
        """)
        
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(section_margins[0], section_margins[1], section_margins[2], section_margins[3])
        layout.setSpacing(section_spacing)
        
        # Group highlights by phase
        if self._summary_controller:
            opening_highlights, middlegame_highlights, endgame_highlights = self._summary_controller.partition_highlights_by_phase(
                highlights, opening_end, middlegame_end
            )
        else:
            opening_highlights = [h for h in highlights if h.move_number <= opening_end]
            middlegame_highlights = [h for h in highlights if opening_end < h.move_number < middlegame_end]
            endgame_highlights = [h for h in highlights if h.move_number >= middlegame_end]

        phases = (
            ("Opening Phase", opening_highlights),
            ("Middlegame Phase", middlegame_highlights),
            ("Endgame Phase", endgame_highlights),
        )
        cards_mode = self._highlights_mode == "cards"
        font_metrics = QFontMetrics(value_font)
        sample_text = "99. O-O-O ... O-O-O"
        min_move_width = font_metrics.horizontalAdvance(sample_text) + 8

        for phase_idx, (phase_name, phase_highlights) in enumerate(phases):
            if not phase_highlights:
                continue
            if phase_idx > 0 and any(phases[i][1] for i in range(phase_idx)):
                layout.addSpacing(section_spacing)

            phase_header = QLabel(phase_name)
            phase_header.setFont(label_font)
            phase_header.setStyleSheet(
                f"color: rgb({text_color.red()}, {text_color.green()}, {text_color.blue()}); "
                "font-weight: bold; border: none; background: transparent;"
            )
            layout.addWidget(phase_header)

            if cards_mode:
                cards_col = QVBoxLayout()
                cards_col.setSpacing(8)
                is_flipped = self._is_board_flipped()
                highlights_cfg = (
                    self.config.get("ui", {})
                    .get("panels", {})
                    .get("detail", {})
                    .get("summary", {})
                    .get("highlights", {})
                )
                cards_cfg = highlights_cfg.get("cards", {}) if isinstance(highlights_cfg, dict) else {}
                from app.views.widgets.mini_chessboard_widget import mini_board_base_size

                mini_size = mini_board_base_size(self.config)
                from app.utils.miniature_board_scales import GAME_SUMMARY_HIGHLIGHTS
                from app.services.user_settings_service import UserSettingsService

                scale_factor = float(
                    UserSettingsService.get_instance()
                    .get_miniature_boards()
                    .get(GAME_SUMMARY_HIGHLIGHTS, 1.0)
                )
                from app.utils.miniature_board_arrows import (
                    GAME_SUMMARY_BEST_ALTERNATIVE,
                    GAME_SUMMARY_PLAYED,
                )

                show_played = bool(cards_cfg.get("show_move_arrows", True)) if isinstance(cards_cfg, dict) else True
                show_alternative = show_played
                try:
                    arrow_prefs = UserSettingsService.get_instance().get_miniature_board_arrows()
                    show_played = bool(arrow_prefs.get(GAME_SUMMARY_PLAYED, show_played))
                    show_alternative = bool(
                        arrow_prefs.get(GAME_SUMMARY_BEST_ALTERNATIVE, show_alternative)
                    )
                except Exception:
                    pass
                for highlight in phase_highlights:
                    cards_col.addWidget(
                        self._create_highlight_card(
                            highlight,
                            text_color=text_color,
                            value_font=value_font,
                            bg_color=bg_color,
                            border_color=border_color,
                            mini_size=mini_size,
                            scale_factor=scale_factor,
                            show_played_arrow=show_played,
                            show_alternative_arrow=show_alternative,
                            is_flipped=is_flipped,
                        )
                    )
                layout.addLayout(cards_col)
            else:
                phase_layout = QVBoxLayout()
                phase_layout.setSpacing(5)
                for highlight in phase_highlights:
                    phase_layout.addWidget(
                        self._create_highlight_item(highlight, text_color, value_font, min_move_width)
                    )
                layout.addLayout(phase_layout)

        layout.addStretch()
        return widget

    def _move_data_for_number(self, move_number: int) -> Optional[MoveData]:
        for move in self._latest_moves:
            if int(getattr(move, "move_number", -1)) == int(move_number):
                return move
        return None

    def _fen_before_half_move(self, move_number: int, is_white: bool) -> str:
        """FEN of the position the half-move was played from."""
        return fen_before_half_move(self._latest_moves, move_number, is_white)

    def _fen_and_played_move(self, move_number: int, is_white: bool) -> Tuple[str, str]:
        """FEN after the half-move, and UCI of the move that was played."""
        return fen_and_played_uci(self._latest_moves, move_number, is_white)

    def _half_move_arrows(
        self,
        move_number: int,
        is_white: bool,
        *,
        show_played: bool = True,
        show_alternative: bool = True,
    ) -> List[Tuple[chess.Move, List[int]]]:
        """Played-move and best-alternative arrows in the tooltip theme colors."""
        style = load_tooltip_style(self.config)
        _fen, played_uci = self._fen_and_played_move(move_number, is_white)
        best = ""
        md = self._move_data_for_number(move_number)
        if md is not None:
            best = (md.best_white if is_white else md.best_black) or ""
        return position_board_arrows(
            played_uci=played_uci,
            alternative_uci=uci_from_san(self._fen_before_half_move(move_number, is_white), best),
            played_color=style.played_move_arrow_color,
            alternative_color=style.best_alternative_arrow_color,
            show_alternative=bool(show_alternative) and bool(style.show_best_alternative_arrow),
            show_played=bool(show_played),
        )

    def set_highlight_mini_board_scale(self, scale_factor: float) -> None:
        """Rebuild Game Summary content so highlight cards pick up a new mini-board scale."""
        if self.current_summary is None:
            return
        self._clear_content()
        self._build_summary_content(
            total_moves=len(self._latest_moves),
            moves=self._latest_moves,
        )

    def set_highlight_mini_board_arrows(self, show: bool) -> None:
        """Rebuild Game Summary highlight cards when move-arrow visibility changes."""
        self.set_highlight_mini_board_scale(1.0)

    def _create_highlight_card(
        self,
        highlight,
        *,
        text_color: QColor,
        value_font: QFont,
        bg_color: QColor,
        border_color: QColor,
        mini_size: int,
        show_played_arrow: bool,
        show_alternative_arrow: bool,
        is_flipped: bool,
        scale_factor: float = 1.0,
    ) -> QWidget:
        """Horizontal card: mini board on the left, move + wrapping description on the right."""
        card = QFrame()
        card.setCursor(Qt.CursorShape.PointingHandCursor)
        # Expanding fills the section width; min width 0 so long descriptions
        # cannot inflate the whole Game Summary pane wider than siblings.
        card.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        card.setMinimumWidth(0)
        card.setStyleSheet(
            f"""
            QFrame {{
                background-color: rgb({bg_color.red()}, {bg_color.green()}, {bg_color.blue()});
                border: 1px solid rgb({border_color.red()}, {border_color.green()}, {border_color.blue()});
                border-radius: 4px;
            }}
            """
        )
        layout = QHBoxLayout(card)
        layout.setContentsMargins(8, 8, 10, 8)
        layout.setSpacing(10)

        fen, _played_uci = self._fen_and_played_move(highlight.move_number, highlight.is_white)
        if fen:
            board = MiniChessBoardWidget(
                self.config,
                fen,
                is_flipped=is_flipped,
                embedded=True,
                size_override=mini_size,
                scale_factor=scale_factor,
            )
            if show_played_arrow or show_alternative_arrow:
                board.set_arrows(
                    self._half_move_arrows(
                        highlight.move_number,
                        highlight.is_white,
                        show_played=show_played_arrow,
                        show_alternative=show_alternative_arrow,
                    )
                )
            self._highlight_mini_boards.append(board)
            layout.addWidget(board, 0, Qt.AlignmentFlag.AlignTop)
        else:
            placeholder = QLabel("No board")
            placeholder.setAlignment(Qt.AlignmentFlag.AlignCenter)
            placeholder_size = max(8, int(round(mini_size * float(scale_factor))))
            placeholder.setFixedSize(placeholder_size, placeholder_size)
            placeholder.setStyleSheet(
                f"color: rgb({text_color.red()}, {text_color.green()}, {text_color.blue()}); "
                "border: none; background: transparent;"
            )
            layout.addWidget(placeholder, 0, Qt.AlignmentFlag.AlignTop)

        text_col = QVBoxLayout()
        text_col.setContentsMargins(0, 0, 0, 0)
        text_col.setSpacing(4)
        move_row = self._create_highlight_move_row(highlight, text_color, value_font, 10_000)
        move_row.setMinimumWidth(0)
        text_col.addWidget(move_row, 0, Qt.AlignmentFlag.AlignTop)

        description_label = QLabel(highlight.description)
        description_label.setFont(value_font)
        description_label.setWordWrap(True)
        description_label.setStyleSheet(
            f"color: rgb({text_color.red()}, {text_color.green()}, {text_color.blue()}); "
            "border: none; background: transparent;"
        )
        # Ignored: take width from the layout and wrap; do not push parents wider.
        description_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        description_label.setMinimumWidth(0)
        text_col.addWidget(description_label, 1)
        text_col.addStretch(0)
        layout.addLayout(text_col, 1)

        def _activate(_event=None, h=highlight) -> None:
            if self._game_controller is None:
                return
            ply = h.move_number * 2 - 1 if h.is_white else h.move_number * 2
            try:
                if ply >= 0:
                    self._game_controller.navigate_to_ply(ply)
            except Exception:
                pass

        def _on_card_release(event, card_widget=card, activate=_activate) -> None:
            if event.button() != Qt.MouseButton.LeftButton:
                return
            # Prefer explicit move links (e.g. second ply in "Xa ... Yb") over the
            # card's primary-ply shortcut — list view has no card-level handler.
            pos = event.position().toPoint() if hasattr(event, "position") else event.pos()
            child = card_widget.childAt(pos)
            widget = child
            while widget is not None and widget is not card_widget:
                if isinstance(widget, ClickableMoveLabel):
                    return
                widget = widget.parentWidget()
            activate()

        card.mouseReleaseEvent = _on_card_release  # type: ignore[method-assign]
        return card

    def _create_highlight_move_row(
        self, highlight, text_color: QColor, value_font: QFont, max_width: int
    ) -> QWidget:
        move_container = QWidget()
        move_container.setStyleSheet("border: none; background: transparent;")
        move_layout = QHBoxLayout(move_container)
        move_layout.setContentsMargins(0, 0, 0, 0)
        move_layout.setSpacing(4)
        move_container.setMaximumWidth(max_width)

        def _add_move_label(text: str, move_number: int, is_white: bool) -> None:
            label = ClickableMoveLabel(text, move_number, is_white, self._game_controller)
            label.setFont(value_font)
            label.setFrameShape(QLabel.Shape.NoFrame)
            label.setStyleSheet(
                f"color: rgb({text_color.red()}, {text_color.green()}, {text_color.blue()}); "
                "border: none; background: transparent; padding: 0px; margin: 0px; text-decoration: underline;"
            )
            self._attach_half_move_tip(
                label,
                move_number,
                is_white,
                description=str(getattr(highlight, "description", "") or ""),
            )
            move_layout.addWidget(label)

        if " ... " in highlight.move_notation:
            parts = highlight.move_notation.split(" ... ")
            if len(parts) == 2:
                _add_move_label(parts[0], highlight.move_number, highlight.is_white)
                separator = QLabel("...")
                separator.setFont(value_font)
                separator.setStyleSheet(
                    f"color: rgb({text_color.red()}, {text_color.green()}, {text_color.blue()}); "
                    "border: none; background: transparent;"
                )
                move_layout.addWidget(separator)
                _add_move_label(parts[1], highlight.move_number, not highlight.is_white)
            else:
                _add_move_label(highlight.move_notation, highlight.move_number, highlight.is_white)
        else:
            _add_move_label(highlight.move_notation, highlight.move_number, highlight.is_white)

        move_layout.addStretch(1)
        return move_container

    def _create_highlight_item(self, highlight, text_color: QColor, value_font: QFont, min_move_width: int) -> QWidget:
        """Create a single highlight item widget.
        
        Args:
            highlight: GameHighlight instance.
            text_color: Text color.
            value_font: Font for text.
            min_move_width: Minimum width for move column to ensure alignment.
            
        Returns:
            QWidget with highlight item.
        """
        container = QWidget()
        container.setStyleSheet("border: none; background: transparent;")
        
        layout = QGridLayout(container)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setHorizontalSpacing(8)
        layout.setVerticalSpacing(2)
        
        # Bullet point
        bullet = QLabel("•")
        bullet.setFont(value_font)
        bullet.setStyleSheet(f"color: rgb({text_color.red()}, {text_color.green()}, {text_color.blue()}); border: none;")
        layout.addWidget(bullet, 0, 0, Qt.AlignmentFlag.AlignTop)
        
        move_container = self._create_highlight_move_row(
            highlight, text_color, value_font, max(min_move_width, 80)
        )
        move_container.setMinimumWidth(min_move_width)
        move_container.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Preferred)
        layout.addWidget(move_container, 0, 1, Qt.AlignmentFlag.AlignTop)
        
        # Description text (non-clickable) with word wrap
        description_label = QLabel(highlight.description)
        description_label.setFont(value_font)
        description_label.setWordWrap(True)
        description_label.setStyleSheet(f"color: rgb({text_color.red()}, {text_color.green()}, {text_color.blue()}); border: none;")
        description_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        description_label.setMinimumWidth(0)
        layout.addWidget(description_label, 0, 2, Qt.AlignmentFlag.AlignTop)
        layout.setColumnStretch(2, 1)
        
        return container
    
    def contextMenuEvent(self, event: QContextMenuEvent) -> None:
        """Handle context menu event for copying sections or full summary.
        
        Args:
            event: Context menu event.
        """
        if not self.current_summary:
            return
        
        # Find which section was clicked by checking widget geometries
        section_name = None
        
        try:
            if hasattr(self, 'content_widget') and self.content_widget:
                # Get global position
                global_pos = event.globalPos()
                
                # Check all section containers to see if click is within their bounds
                for i in range(self.content_layout.count()):
                    item = self.content_layout.itemAt(i)
                    if item and item.widget():
                        widget = item.widget()
                        section = widget.property("section_name")
                        if section:
                            # Get widget's global geometry
                            widget_global_rect = widget.geometry()
                            widget_global_pos = widget.mapToGlobal(QPoint(0, 0))
                            widget_global_rect.moveTopLeft(widget_global_pos)
                            
                            # Check if click is within this widget's bounds
                            if widget_global_rect.contains(global_pos):
                                section_name = section
                                break
        except (RuntimeError, AttributeError, TypeError):
            # If detection fails, just show full summary option
            pass
        
        # Create context menu
        menu = QMenu(self)

        from app.views.style import StyleManager

        StyleManager.style_context_menu(menu, self.config)
        
        # Add actions
        if section_name:
            copy_section_action = menu.addAction("Copy section to clipboard")
            copy_section_action.triggered.connect(lambda checked=False, name=section_name: self._copy_section_to_clipboard(name))
        
        copy_full_action = menu.addAction("Copy summary to clipboard")
        copy_full_action.triggered.connect(self._copy_full_summary_to_clipboard)

        menu.addSeparator()
        export_pdf_action = menu.addAction("Export PDF Report")
        export_pdf_action.triggered.connect(self._export_pdf_report)

        from app.views.style.context_menu import try_wire_context_menu_shared_action_icons

        try_wire_context_menu_shared_action_icons(menu)
        menu.exec(event.globalPos())
    
    def _copy_section_to_clipboard(self, section_name: str) -> None:
        """Copy a specific section to clipboard.
        
        Args:
            section_name: Name of the section to copy.
        """
        if not self.current_summary:
            return
        
        # Get player names
        if self._game_model and self._game_model.active_game:
            game = self._game_model.active_game
            white_name = game.white if (game.white and game.white.strip()) else 'White'
            black_name = game.black if (game.black and game.black.strip()) else 'Black'
        else:
            white_name = "White"
            black_name = "Black"
        
        from app.utils.summary_text_formatter import SummaryTextFormatter
        text = SummaryTextFormatter.format_section(
            self.current_summary,
            section_name,
            white_name,
            black_name,
            self.config,
            self._game_clock(),
            self._remaining_time_series(),
        )
        
        if text:
            clipboard = QApplication.clipboard()
            clipboard.setText(text)
            
            # Update status bar
            from app.services.progress_service import ProgressService
            progress_service = ProgressService.get_instance()
            progress_service.set_status(f"Copied '{section_name}' section to clipboard")
    
    def _copy_full_summary_to_clipboard(self) -> None:
        """Copy the full summary to clipboard."""
        if not self.current_summary:
            return
        
        # Get player names
        if self._game_model and self._game_model.active_game:
            game = self._game_model.active_game
            white_name = game.white if (game.white and game.white.strip()) else 'White'
            black_name = game.black if (game.black and game.black.strip()) else 'Black'
        else:
            white_name = "White"
            black_name = "Black"
        
        from app.utils.summary_text_formatter import SummaryTextFormatter
        text = SummaryTextFormatter.format_full_summary(
            self.current_summary,
            white_name,
            black_name,
            self.config,
            self._game_clock(),
            self._remaining_time_series(),
        )
        
        if text:
            clipboard = QApplication.clipboard()
            clipboard.setText(text)
            
            # Update status bar
            from app.services.progress_service import ProgressService
            progress_service = ProgressService.get_instance()
            progress_service.set_status("Copied game summary to clipboard")

    def _export_pdf_report(self) -> None:
        """Export a printable PDF report for the current analyzed game."""
        if not self.current_summary:
            return

        game = self._game_model.active_game if self._game_model else None
        from app.services.game_report_pdf_service import GameReportPDFService, default_pdf_filename

        suggested = default_pdf_filename(game)
        path, _ = QFileDialog.getSaveFileName(
            self,
            "Export PDF Report",
            suggested,
            "PDF Files (*.pdf);;All Files (*)",
        )
        if not path:
            return

        try:
            service = GameReportPDFService(self.config)
            out = service.export(
                path,
                summary=self.current_summary,
                moves=self._latest_moves,
                game=game,
            )
        except Exception as exc:
            QMessageBox.warning(
                self,
                "Export PDF Report",
                f"Could not create the PDF report.\n\n{exc}",
            )
            return

        from app.services.progress_service import ProgressService

        ProgressService.get_instance().set_status(f"Exported PDF report: {out.name}")

