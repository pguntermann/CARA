"""Accuracy-versus-progress and accuracy-versus-clock chart for Player Stats."""

import math
from typing import Any, Dict, List, Optional, Tuple

from PyQt6.QtCore import QPointF, QRect, QRectF, Qt
from PyQt6.QtGui import QBrush, QColor, QFont, QFontMetrics, QMouseEvent, QPainter, QPen
from PyQt6.QtWidgets import QSizePolicy, QToolTip, QWidget

from app.utils.font_utils import resolve_font_family, scale_font_size
from app.views.widgets.player_stats_chart_helpers import _draw_bin_data_x_marker


class AccuracyVsProgressChartWidget(QWidget):
    """Line chart: X = game progress 0-100%, Y = running accuracy (0-100%), averaged across games. Styled like evaluation graph; no phase shading."""

    def __init__(
        self,
        config: Dict[str, Any],
        parent: Optional[QWidget] = None,
        chart_config_key: str = "accuracy_vs_progress_chart",
    ) -> None:
        super().__init__(parent)
        self.config = config
        ui_config = config.get('ui', {})
        panel_config = ui_config.get('panels', {}).get('detail', {})
        player_stats_config = panel_config.get('player_stats', {})
        chart_config = player_stats_config[chart_config_key]

        self._height = int(chart_config.get('height', 200))
        self.background_color = QColor(*chart_config.get('background_color', [30, 30, 35]))
        self.grid_color = QColor(*chart_config.get('grid_color', [60, 60, 65]))
        self.line_color = QColor(*chart_config.get('line_color', [120, 190, 255]))
        self.opponent_line_color = QColor(*chart_config.get('opponent_line_color', [200, 130, 130]))
        self._line_style = self._pen_style_from_config(chart_config.get('line_style', 'solid'))
        self._opponent_line_style = self._pen_style_from_config(chart_config.get('opponent_line_style', 'dashed'))
        self.line_width = chart_config.get('line_width', 2)
        self.text_color = QColor(*chart_config.get('text_color', [200, 200, 200]))
        self.axis_color = QColor(*chart_config.get('axis_color', [150, 150, 150]))
        self.padding = chart_config.get('padding', [40, 20, 20, 40])
        self.font_family = resolve_font_family(chart_config.get('font_family', 'Helvetica Neue'))
        self.font_size = int(scale_font_size(chart_config.get('font_size', 10)))
        self.min_font_size = int(scale_font_size(chart_config.get('min_font_size', 8)))
        self.font_size_calculation_divisor = chart_config.get('font_size_calculation_divisor', 20)
        self.min_grid_spacing = chart_config.get('min_grid_spacing', 30)
        self.min_grid_lines = chart_config.get('min_grid_lines', 3)
        self.y_axis_label_spacing = chart_config.get('y_axis_label_spacing', 5)
        self.x_axis_label_spacing = chart_config.get('x_axis_label_spacing', 5)
        self._reverse_x = bool(chart_config["reverse_x"])
        self._x_ticks = [float(value) for value in chart_config["x_ticks"]]
        self._empty_text = str(chart_config["empty_text"])
        self._player_legend_label = str(chart_config["player_legend_label"])
        self._opponent_legend_label = str(chart_config["opponent_legend_label"])
        self._hover_player_template = str(chart_config["hover_player_template"])
        self._hover_opponent_template = str(chart_config["hover_opponent_template"])
        self._hover_single_template = str(chart_config["hover_single_template"])

        self._data: List[Tuple[float, float]] = []  # (progress_pct, accuracy)
        self._data_opponent: List[Tuple[float, float]] = []  # (progress_pct, accuracy) for opponents' average
        self._hover_data: Optional[Tuple[float, float]] = None  # (progress_pct, accuracy) when hovering
        self._hover_data_opponent: Optional[float] = None  # opponent accuracy at hover progress (if available)
        self._hover_pixel: Optional[QPointF] = None  # pixel position for circle
        self._hover_hit_threshold_px = 25
        self._hover_circle_radius = 6
        self._show_bin_data_markers = bool(chart_config.get("show_bin_data_markers", True))
        self._bin_data_marker_radius = float(chart_config.get("bin_data_marker_radius", 3))
        self._y_padding_pct = 0.05  # padding as fraction of range (5%)
        self._y_min_range = 5.0  # minimum Y range when min_acc == max_acc

        # Use the configured height as a fixed height for this chart
        self.setFixedHeight(self._height)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setMouseTracking(True)

    @staticmethod
    def _pen_style_from_config(style: str) -> Qt.PenStyle:
        """Map config string to Qt.PenStyle. 'dashed' -> DashLine, else SolidLine."""
        if (style or "").strip().lower() == "dashed":
            return Qt.PenStyle.DashLine
        return Qt.PenStyle.SolidLine

    def set_data(
        self,
        data: List[Tuple[float, float]],
        opponent_data: Optional[List[Tuple[float, float]]] = None,
    ) -> None:
        """Set chart data: list of (progress_pct, accuracy) sorted by progress_pct.
        opponent_data: optional second series (average opponents' accuracy) for reference line.
        """
        self._data = list(data) if data else []
        self._data_opponent = list(opponent_data) if opponent_data else []
        self.update()

    def _opponent_accuracy_at_progress(self, progress: float) -> Optional[float]:
        """Interpolate opponent accuracy at given progress (0-100). Returns None if no opponent data."""
        if not self._data_opponent:
            return None
        sorted_opp = sorted(self._data_opponent, key=lambda x: x[0])
        if progress <= sorted_opp[0][0]:
            return sorted_opp[0][1]
        if progress >= sorted_opp[-1][0]:
            return sorted_opp[-1][1]
        for i in range(len(sorted_opp) - 1):
            p0, a0 = sorted_opp[i]
            p1, a1 = sorted_opp[i + 1]
            if p0 <= progress <= p1:
                if p1 == p0:
                    return a0
                t = (progress - p0) / (p1 - p0)
                return a0 + t * (a1 - a0)
        return None

    def _accuracy_range(self) -> Tuple[float, float]:
        """Return (min_acc, max_acc) for the Y scale from both series, with padding, clamped to 0-100%. Empty -> (0, 100)."""
        accs: List[float] = [acc for _, acc in self._data]
        accs.extend(acc for _, acc in self._data_opponent)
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
        return (max(0.0, lo - pad), min(100.0, hi + pad))

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        width = self.width()
        height = self.height()
        painter.fillRect(0, 0, width, height, self.background_color)

        if not self._data:
            painter.setPen(self.text_color)
            font = QFont(self.font_family, self.font_size)
            painter.setFont(font)
            painter.drawText(QRect(0, 0, width, height), Qt.AlignmentFlag.AlignCenter, self._empty_text)
            return

        left = self.padding[0]
        top = self.padding[1]
        right = width - self.padding[2]
        bottom = height - self.padding[3]
        graph_width = right - left
        graph_height = bottom - top

        # Y: dynamic scale from data (lowest to highest accuracy + padding)
        min_acc, max_acc = self._accuracy_range()
        acc_range = max_acc - min_acc

        # Grid: horizontal lines at accuracy steps across the dynamic range
        max_grid_lines = max(self.min_grid_lines, int(graph_height / self.min_grid_spacing))
        step = acc_range / max(1, max_grid_lines - 1) if acc_range > 0 else 1.0
        painter.setPen(QPen(self.grid_color, 1))
        for i in range(max_grid_lines + 1):
            acc = min_acc + i * step
            y = bottom - ((acc - min_acc) / acc_range * graph_height) if acc_range > 0 else bottom
            painter.drawLine(int(left), int(y), int(right), int(y))

        # Grid: vertical lines at configured x ticks
        for pct in self._x_ticks:
            x = self._x_for_value(pct, left, graph_width)
            painter.drawLine(int(x), int(top), int(x), int(bottom))

        # Axis labels
        painter.setPen(self.text_color)
        adaptive_font_size = max(self.min_font_size, min(self.font_size, int(graph_height / self.font_size_calculation_divisor)))
        font = QFont(self.font_family, adaptive_font_size)
        painter.setFont(font)
        fm = QFontMetrics(font)

        for i in range(max_grid_lines + 1):
            acc = min_acc + i * step
            y = bottom - ((acc - min_acc) / acc_range * graph_height) if acc_range > 0 else bottom
            label = f"{acc:.1f}%" if acc != int(acc) or acc_range < 20 else f"{acc:.0f}%"
            label_width = fm.horizontalAdvance(label)
            painter.drawText(int(left - label_width - self.y_axis_label_spacing), int(y + fm.height() / 2), label)

        # X-axis labels
        for pct in self._x_ticks:
            x = self._x_for_value(pct, left, graph_width)
            label = f"{pct:.0f}%"
            label_width = fm.horizontalAdvance(label)
            painter.drawText(int(x - label_width / 2), int(bottom + fm.height() + self.x_axis_label_spacing), label)

        # Opponent line (drawn first so player line is on top)
        if self._data_opponent and acc_range > 0:
            sorted_opp = sorted(self._data_opponent, key=lambda x: x[0])
            points_opp: List[QPointF] = []
            for pct, acc in sorted_opp:
                x = self._x_for_value(pct, left, graph_width)
                y = bottom - ((acc - min_acc) / acc_range * graph_height)
                y = max(top, min(bottom, y))
                points_opp.append(QPointF(x, y))
            if len(points_opp) > 1:
                pen_opp = QPen(self.opponent_line_color, self.line_width)
                pen_opp.setStyle(self._opponent_line_style)
                painter.setPen(pen_opp)
                for i in range(len(points_opp) - 1):
                    painter.drawLine(points_opp[i], points_opp[i + 1])
            if self._show_bin_data_markers and points_opp:
                arm = max(2.0, self._bin_data_marker_radius)
                pen_opp_m = QPen(self.opponent_line_color, max(1, self.line_width))
                pen_opp_m.setStyle(self._opponent_line_style)
                for pt in points_opp:
                    _draw_bin_data_x_marker(painter, pt.x(), pt.y(), arm, pen_opp_m)

        # Player line
        sorted_data = sorted(self._data, key=lambda x: x[0])
        points: List[QPointF] = []
        for pct, acc in sorted_data:
            x = self._x_for_value(pct, left, graph_width)
            y = bottom - ((acc - min_acc) / acc_range * graph_height) if acc_range > 0 else bottom
            y = max(top, min(bottom, y))
            points.append(QPointF(x, y))

        if len(points) > 1:
            pen_player = QPen(self.line_color, self.line_width)
            pen_player.setStyle(self._line_style)
            painter.setPen(pen_player)
            for i in range(len(points) - 1):
                painter.drawLine(points[i], points[i + 1])
        if self._show_bin_data_markers and points:
            arm = max(2.0, self._bin_data_marker_radius)
            pen_pl_m = QPen(self.line_color, max(1, self.line_width))
            pen_pl_m.setStyle(self._line_style)
            for pt in points:
                _draw_bin_data_x_marker(painter, pt.x(), pt.y(), arm, pen_pl_m)

        # Legend when both series present
        if self._data and self._data_opponent:
            legend_x = right - 100
            legend_y = top + 6
            pen_leg = QPen(self.line_color, 2)
            pen_leg.setStyle(self._line_style)
            painter.setPen(pen_leg)
            painter.drawLine(int(legend_x), int(legend_y + 4), int(legend_x + 20), int(legend_y + 4))
            painter.setPen(self.text_color)
            painter.drawText(int(legend_x + 24), int(legend_y + fm.height()), self._player_legend_label)
            legend_y += fm.height() + 2
            pen_opp_leg = QPen(self.opponent_line_color, 2)
            pen_opp_leg.setStyle(self._opponent_line_style)
            painter.setPen(pen_opp_leg)
            painter.drawLine(int(legend_x), int(legend_y + 4), int(legend_x + 20), int(legend_y + 4))
            painter.setPen(self.text_color)
            painter.drawText(int(legend_x + 24), int(legend_y + fm.height()), self._opponent_legend_label)

        # Hover indicator: circle and tooltip text are driven by mouseMoveEvent/leaveEvent
        if self._hover_pixel is not None and self._hover_data is not None:
            hover_pen = QPen(self.line_color, 2)
            hover_pen.setStyle(self._line_style)
            painter.setPen(hover_pen)
            painter.setBrush(QBrush(self.background_color))
            painter.drawEllipse(self._hover_pixel, self._hover_circle_radius, self._hover_circle_radius)

    def _x_for_value(self, value: float, left: float, graph_width: float) -> float:
        fraction = float(value) / 100.0
        if self._reverse_x:
            fraction = 1.0 - fraction
        return left + fraction * graph_width

    def _graph_bounds(self) -> Tuple[float, float, float, float, float, float]:
        """Return (left, top, right, bottom, graph_width, graph_height) in widget coordinates."""
        width = self.width()
        height = self.height()
        left = self.padding[0]
        top = self.padding[1]
        right = width - self.padding[2]
        bottom = height - self.padding[3]
        return left, top, right, bottom, right - left, bottom - top

    def _data_to_pixel(self, progress: float, accuracy: float,
                       left: float, bottom: float, graph_width: float, graph_height: float,
                       min_acc: Optional[float] = None, max_acc: Optional[float] = None) -> QPointF:
        if min_acc is None or max_acc is None:
            min_acc, max_acc = self._accuracy_range()
        acc_range = max_acc - min_acc
        x = self._x_for_value(progress, left, graph_width)
        y = bottom - ((accuracy - min_acc) / acc_range * graph_height) if acc_range > 0 else bottom
        return QPointF(x, y)

    def _pixel_to_data(self, x: float, y: float,
                       left: float, bottom: float, graph_width: float, graph_height: float,
                       min_acc: Optional[float] = None, max_acc: Optional[float] = None) -> Tuple[float, float]:
        if min_acc is None or max_acc is None:
            min_acc, max_acc = self._accuracy_range()
        acc_range = max_acc - min_acc
        fraction = (x - left) / graph_width if graph_width > 0 else 0.0
        progress = (1.0 - fraction) * 100.0 if self._reverse_x else fraction * 100.0
        accuracy = (bottom - y) / graph_height * acc_range + min_acc if graph_height > 0 else min_acc
        progress = max(0.0, min(100.0, progress))
        return progress, accuracy

    def _closest_point_on_segment(self, p: QPointF, a: QPointF, b: QPointF) -> Tuple[QPointF, float]:
        """Return (closest_point, distance_squared) on segment a-b to point p."""
        vx = b.x() - a.x()
        vy = b.y() - a.y()
        wx = p.x() - a.x()
        wy = p.y() - a.y()
        c1 = wx * vx + wy * vy
        c2 = vx * vx + vy * vy
        if c2 <= 0:
            cx, cy = a.x(), a.y()
        elif c1 <= 0:
            cx, cy = a.x(), a.y()
        elif c1 >= c2:
            cx, cy = b.x(), b.y()
        else:
            t = c1 / c2
            cx = a.x() + t * vx
            cy = a.y() + t * vy
        dx = p.x() - cx
        dy = p.y() - cy
        return QPointF(cx, cy), dx * dx + dy * dy

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        super().mouseMoveEvent(event)
        if not self._data:
            return
        left, top, right, bottom, graph_width, graph_height = self._graph_bounds()
        if graph_width <= 0 or graph_height <= 0:
            self._hover_data = None
            self._hover_pixel = None
            self.update()
            return
        sorted_data = sorted(self._data, key=lambda x: x[0])
        points: List[QPointF] = []
        for pct, acc in sorted_data:
            pt = self._data_to_pixel(pct, acc, left, bottom, graph_width, graph_height)
            pt.setY(max(top, min(bottom, pt.y())))
            points.append(pt)
        if len(points) < 2:
            self._hover_data = None
            self._hover_pixel = None
            QToolTip.hideText()
            self.update()
            return
        mp = event.position()
        best_dist_sq = float('inf')
        best_pixel: Optional[QPointF] = None
        for i in range(len(points) - 1):
            closest, dist_sq = self._closest_point_on_segment(mp, points[i], points[i + 1])
            if dist_sq < best_dist_sq:
                best_dist_sq = dist_sq
                best_pixel = closest
        threshold_sq = self._hover_hit_threshold_px * self._hover_hit_threshold_px
        if best_dist_sq <= threshold_sq and best_pixel is not None:
            progress, accuracy = self._pixel_to_data(
                best_pixel.x(), best_pixel.y(), left, bottom, graph_width, graph_height
            )
            self._hover_data = (progress, accuracy)
            self._hover_data_opponent = self._opponent_accuracy_at_progress(progress)
            self._hover_pixel = best_pixel
            if self._hover_data_opponent is not None:
                tip = (
                    self._hover_player_template.format(accuracy=f"{accuracy:.1f}", x=f"{progress:.1f}")
                    + "\n"
                    + self._hover_opponent_template.format(accuracy=f"{self._hover_data_opponent:.1f}")
                )
            else:
                tip = self._hover_single_template.format(accuracy=f"{accuracy:.1f}", x=f"{progress:.1f}")
            QToolTip.showText(event.globalPosition().toPoint(), tip, self, QRect(), 3000)
        else:
            self._hover_data = None
            self._hover_data_opponent = None
            self._hover_pixel = None
            QToolTip.hideText()
        self.update()

    def leaveEvent(self, event) -> None:
        super().leaveEvent(event)
        self._hover_data = None
        self._hover_data_opponent = None
        self._hover_pixel = None
        QToolTip.hideText()
        self.update()

