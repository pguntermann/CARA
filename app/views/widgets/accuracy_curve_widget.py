"""Running-accuracy curve widget for Game Summary."""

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

from app.services.game_summary_service import (
    AccuracyProgressXScale,
    accuracy_legend_prefers_bottom,
    ply_to_fullmove,
)
from app.utils.font_utils import resolve_font_family, scale_font_size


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

