"""Evaluation graph widget for Game Summary."""

from typing import Any, Callable, Dict, List, Optional, Tuple

from PyQt6.QtCore import Qt, QPointF, QRect
from PyQt6.QtGui import (
    QBrush,
    QColor,
    QFont,
    QFontMetrics,
    QMouseEvent,
    QPainter,
    QPen,
)
from PyQt6.QtWidgets import QSizePolicy, QWidget

from app.services.game_summary_service import ply_to_fullmove
from app.utils.font_utils import resolve_font_family, scale_font_size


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

