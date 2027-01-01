"""Remaining-clock chart widget for Game Summary."""

import math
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

from app.services.clock_time_service import format_clock_time
from app.services.game_summary_clock_service import RemainingTimeSeries
from app.services.game_summary_service import ply_to_fullmove
from app.utils.font_utils import resolve_font_family, scale_font_size
from app.utils.time_economy_chart_axis import remaining_time_axis_fraction, remaining_time_y_axis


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

