"""Accuracy progression chart for Player Stats."""

import math
from datetime import date, timedelta
from typing import Any, Dict, List, Optional, Tuple

from PyQt6.QtCore import QPointF, QRect, QRectF, Qt
from PyQt6.QtGui import (
    QBrush,
    QColor,
    QFont,
    QFontMetrics,
    QMouseEvent,
    QPainter,
    QPen,
    QResizeEvent,
)
from PyQt6.QtWidgets import QSizePolicy, QToolTip, QWidget

from app.services.player_stats_service import merged_player_stats_time_series_chart_cfg
from app.utils.font_utils import resolve_font_family, scale_font_size
from app.views.widgets.player_stats_accuracy_vs_progress_chart_widget import (
    AccuracyVsProgressChartWidget,
)
from app.views.widgets.player_stats_chart_helpers import (
    _accuracy_series_sort_key,
    _bin_ordinal_center_from_iso,
    _build_gap_compressed_time_layout,
    _chart_x_from_bin_labels,
    _closest_point_on_painter_path,
    _draw_bin_data_x_marker,
    _effective_progression_x_axis_mode,
    _format_axis_tick_day_month,
    _format_axis_tick_month_year,
    _ordinal_to_chart_x,
    _paint_gap_compressed_span_markers,
    _plot_x_uniform_bin_index,
    _short_label_for_bin_dates,
    _smooth_polyline_path,
    _x_axis_week_minors_in_month_mode,
    GapCompressedTimeLayout,
)


class AccuracyOverTimeChartWidget(QWidget):
    """Line chart: X = position along game-date range (0–100%), Y = median accuracy per time bin."""

    def __init__(
        self,
        config: Dict[str, Any],
        parent: Optional[QWidget] = None,
        *,
        player_stats_detail_override: Optional[Dict[str, Any]] = None,
    ) -> None:
        super().__init__(parent)
        self.config = config
        ui_config = config.get("ui", {})
        panel_config = ui_config.get("panels", {}).get("detail", {})
        player_stats_config = (
            player_stats_detail_override
            if player_stats_detail_override is not None
            else panel_config.get("player_stats", {})
        )
        chart_config = merged_player_stats_time_series_chart_cfg(
            player_stats_config, "accuracy_over_time_chart"
        )
        self._chart_cfg = chart_config

        self._height = int(chart_config.get("height", 220))
        self.background_color = QColor(*chart_config.get("background_color", [30, 30, 35]))
        self.grid_color = QColor(*chart_config.get("grid_color", [60, 60, 65]))
        self.line_color = QColor(*chart_config.get("line_color", [120, 190, 255]))
        self._white_line_color = QColor(*chart_config.get("white_line_color", [238, 236, 230]))
        self._black_line_color = QColor(*chart_config.get("black_line_color", [72, 82, 98]))
        self._line_style = AccuracyVsProgressChartWidget._pen_style_from_config(chart_config.get("line_style", "solid"))
        self.line_width = chart_config.get("line_width", 2)
        self._show_by_color = bool(chart_config.get("show_accuracy_by_color_lines", True))
        self._legend_width = int(chart_config.get("legend_width", 100)) if self._show_by_color else 0
        self._legend_font_size = int(scale_font_size(chart_config.get("legend_font_size", 9)))
        self._label_combined = str(chart_config.get("combined_series_label", "Combined"))
        self._label_white = str(chart_config.get("white_series_label", "As White"))
        self._label_black = str(chart_config.get("black_series_label", "As Black"))
        self.text_color = QColor(*chart_config.get("text_color", [200, 200, 200]))
        self.axis_color = QColor(*chart_config.get("axis_color", [150, 150, 150]))
        self._x_axis_major_color = QColor(*chart_config.get("x_axis_major_line_color", [88, 88, 95]))
        self._x_axis_minor_color = QColor(*chart_config.get("x_axis_minor_line_color", [55, 55, 62]))
        self._x_axis_major_width = int(chart_config.get("x_axis_major_line_width", 1))
        self._x_axis_minor_width = int(chart_config.get("x_axis_minor_line_width", 1))
        _gcm = chart_config.get("gap_compression_span_marker_color")
        if isinstance(_gcm, list) and len(_gcm) >= 3:
            self._gap_compression_marker_color = QColor(int(_gcm[0]), int(_gcm[1]), int(_gcm[2]))
        else:
            _mc = self._x_axis_minor_color
            self._gap_compression_marker_color = QColor(_mc.red(), _mc.green(), _mc.blue(), 210)
        self._gap_compression_marker_width = max(1, int(chart_config.get("gap_compression_span_marker_line_width", 1)))
        self._x_axis_calendar_enabled = bool(chart_config.get("x_axis_calendar_enabled", True))
        self._x_axis_label_min_spacing_px = int(chart_config.get("x_axis_label_min_spacing_px", 44))
        self._x_axis_max_labels = int(chart_config.get("x_axis_max_labels", 12))
        self._x_axis_week_in_month = bool(chart_config.get("x_axis_week_ticks_in_month_mode", True))
        self.padding = chart_config.get("padding", [40, 20, 20, 40])
        self.font_family = resolve_font_family(chart_config.get("font_family", "Helvetica Neue"))
        self.font_size = int(scale_font_size(chart_config.get("font_size", 10)))
        self.min_font_size = int(scale_font_size(chart_config.get("min_font_size", 8)))
        self.font_size_calculation_divisor = chart_config.get("font_size_calculation_divisor", 20)
        self.min_grid_spacing = chart_config.get("min_grid_spacing", 30)
        self.min_grid_lines = chart_config.get("min_grid_lines", 3)
        self.y_axis_label_spacing = chart_config.get("y_axis_label_spacing", 5)
        self.x_axis_label_spacing = chart_config.get("x_axis_label_spacing", 5)
        self._hover_hit_threshold_px = int(chart_config.get("hover_hit_threshold_px", 25))
        self._hover_circle_radius = int(chart_config.get("hover_circle_radius", 6))
        self._show_bin_data_markers = bool(chart_config.get("show_bin_data_markers", True))
        self._bin_data_marker_radius = float(chart_config.get("bin_data_marker_radius", 3))
        self._compress_gap_max_segment_days = max(
            1, int(chart_config.get("compress_gap_max_segment_days", 50) or 50)
        )
        self._progression_x_mode = _effective_progression_x_axis_mode(chart_config)
        self._time_axis_layout: Optional[GapCompressedTimeLayout] = None
        _pls = str(chart_config.get("progression_line_style", "smooth")).strip().lower()
        self._progression_line_smooth = _pls in ("smooth", "bezier", "curve", "curved")
        self._progression_line_smooth_strength = max(
            0.0, min(2.0, float(chart_config.get("progression_line_smooth_strength", 1.0) or 1.0))
        )
        self._y_padding_pct = 0.05
        self._y_min_range = 5.0

        self._data: List[Tuple[float, float]] = []
        self._acc_white: List[float] = []
        self._acc_black: List[float] = []
        self._vertex_meta: List[Tuple[int, str, str, float, float, float]] = []
        self._ordinal_min = 0
        self._ordinal_max = 0
        self._calendar_mode = ""
        self._hover_pixel: Optional[QPointF] = None
        self._hover_vertex_index: Optional[int] = None

        self.setFixedHeight(self._height)
        self.setMinimumWidth(0)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setMouseTracking(True)

    def set_data(
        self,
        series: List[Tuple[float, float, float, float, int, str, str]],
        ordinal_min: int,
        ordinal_max: int,
        calendar_mode: str = "",
    ) -> None:
        """Set binned time series from AggregatedPlayerStats.accuracy_over_time."""
        ordered = sorted(series, key=_accuracy_series_sort_key)
        self._data = [(row[0], row[1]) for row in ordered]
        self._acc_white = [row[2] for row in ordered]
        self._acc_black = [row[3] for row in ordered]
        self._vertex_meta = [(row[4], row[5], row[6], row[1], row[2], row[3]) for row in ordered]
        self._ordinal_min = ordinal_min
        self._ordinal_max = ordinal_max
        self._calendar_mode = calendar_mode if calendar_mode in ("day", "week", "month", "year") else ""
        self._time_axis_layout = None
        if self._progression_x_mode == "gap_compressed":
            centers: List[int] = []
            for row in ordered:
                oc = _bin_ordinal_center_from_iso(row[5], row[6])
                if oc is not None:
                    centers.append(oc)
            self._time_axis_layout = _build_gap_compressed_time_layout(
                ordinal_min,
                ordinal_max,
                centers,
                self._compress_gap_max_segment_days,
            )
        self._hover_pixel = None
        self._hover_vertex_index = None
        self.update()

    def _accuracy_plot_x(self, bin_index: int, left: float, gw: float) -> float:
        n = len(self._data)
        if self._progression_x_mode == "uniform_bins":
            return _plot_x_uniform_bin_index(bin_index, n, left, gw)
        if bin_index < 0 or bin_index >= n:
            return left
        pct, _ = self._data[bin_index]
        _cnt, lab0, lab1, *__ = self._vertex_meta[bin_index]
        layout = self._time_axis_layout if self._progression_x_mode == "gap_compressed" else None
        return _chart_x_from_bin_labels(
            lab0, lab1, pct, left, gw, self._ordinal_min, self._ordinal_max, layout
        )

    def _uniform_bin_axis_ticks_accuracy(self, left: float, gw: float) -> List[Tuple[float, str]]:
        n = len(self._data)
        if n == 0:
            return []
        max_l = max(2, min(self._x_axis_max_labels, n))
        if n == 1:
            _c, l0, l1, *__ = self._vertex_meta[0]
            return [(_plot_x_uniform_bin_index(0, n, left, gw), _short_label_for_bin_dates(l0, l1))]
        indices: List[int] = []
        seen: set = set()
        for j in range(max_l):
            idx = int(round(j * (n - 1) / max(1, max_l - 1)))
            if idx not in seen:
                seen.add(idx)
                indices.append(idx)
        out: List[Tuple[float, str]] = []
        for idx in indices:
            _c, l0, l1, *__ = self._vertex_meta[idx]
            out.append((_plot_x_uniform_bin_index(idx, n, left, gw), _short_label_for_bin_dates(l0, l1)))
        out.sort(key=lambda t: t[0])
        return out

    def _effective_calendar_mode(self) -> str:
        if self._calendar_mode:
            return self._calendar_mode
        span = max(0, self._ordinal_max - self._ordinal_min)
        if span <= _AXIS_FALLBACK_DAY_MAX_SPAN_DAYS:
            return "day"
        if span <= _AXIS_FALLBACK_WEEK_MAX_SPAN_DAYS:
            return "week"
        if span <= _AXIS_FALLBACK_MONTH_MAX_SPAN_DAYS:
            return "month"
        return "year"

    def _week_start_monday_ordinal(self, ord_val: int) -> int:
        d = date.fromordinal(ord_val)
        return (d - timedelta(days=d.weekday())).toordinal()

    def _calendar_axis_ticks(self) -> List[Tuple[int, bool, str]]:
        """(ordinal, is_major, label) — label empty for tick without text."""
        omin, omax = self._ordinal_min, self._ordinal_max
        if omax <= omin:
            return []
        mode = self._effective_calendar_mode()
        max_l = max(4, self._x_axis_max_labels)
        ticks: List[Tuple[int, bool, str]] = []
        majors: set = set()

        if mode == "year":
            y0 = date.fromordinal(omin).year
            y1 = date.fromordinal(omax).year
            for y in range(y0, y1 + 1):
                o = date(y, 1, 1).toordinal()
                if omin <= o <= omax:
                    ticks.append((o, True, str(y)))
                    majors.add(o)
            if self._chart_cfg.get("x_axis_month_ticks_in_year_mode", True) and (y1 - y0) <= 3:
                cur = date(y0, 1, 1)
                end_d = date(y1, 12, 1)
                while cur <= end_d:
                    o = cur.toordinal()
                    if omin <= o <= omax and o not in majors:
                        ticks.append((o, False, ""))
                    if cur.month == 12:
                        cur = date(cur.year + 1, 1, 1)
                    else:
                        cur = date(cur.year, cur.month + 1, 1)

        elif mode == "month":
            d0 = date.fromordinal(omin)
            d1 = date.fromordinal(omax)
            cur = date(d0.year, d0.month, 1)
            end_m = date(d1.year, d1.month, 1)
            while cur <= end_m:
                o = cur.toordinal()
                if omin <= o <= omax:
                    ticks.append((o, True, _format_axis_tick_month_year(cur)))
                    majors.add(o)
                if cur.month == 12:
                    cur = date(cur.year + 1, 1, 1)
                else:
                    cur = date(cur.year, cur.month + 1, 1)
            span_days = max(0, omax - omin)
            if _x_axis_week_minors_in_month_mode(self._chart_cfg, span_days, self._x_axis_week_in_month):
                w = self._week_start_monday_ordinal(omin)
                while w < omin:
                    w += 7
                while w <= omax:
                    if w not in majors:
                        ticks.append((w, False, ""))
                    w += 7

        elif mode == "week":
            w = self._week_start_monday_ordinal(omin)
            while w < omin:
                w += 7
            idx = 0
            label_every = max(1, int(max(1, (omax - omin) // 7) // max_l) + 1)
            while w <= omax:
                lbl = _format_axis_tick_day_month(date.fromordinal(w)) if idx % label_every == 0 else ""
                ticks.append((w, True, lbl))
                idx += 1
                w += 7

        else:
            span_days = omax - omin
            step = max(1, (span_days + max_l - 1) // max_l)
            o = omin
            while o <= omax:
                ticks.append((o, True, _format_axis_tick_day_month(date.fromordinal(o))))
                o += step
            if ticks and ticks[-1][0] < omax:
                ticks.append((omax, True, _format_axis_tick_day_month(date.fromordinal(omax))))

        ticks.sort(key=lambda t: t[0])
        return ticks

    def _accuracy_range(self) -> Tuple[float, float]:
        accs: List[float] = [acc for _, acc in self._data]
        if self._show_by_color:
            accs.extend(v for v in self._acc_white if math.isfinite(v))
            accs.extend(v for v in self._acc_black if math.isfinite(v))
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
            painter.drawText(QRect(0, 0, width, height), Qt.AlignmentFlag.AlignCenter, "No data")
            return

        left, top, right_plot, bottom, graph_width, graph_height = self._graph_bounds()
        if graph_width <= 0 or graph_height <= 0:
            return

        min_acc, max_acc = self._accuracy_range()
        acc_range = max_acc - min_acc

        max_grid_lines = max(self.min_grid_lines, int(graph_height / self.min_grid_spacing))
        step = acc_range / max(1, max_grid_lines - 1) if acc_range > 0 else 1.0
        painter.setPen(QPen(self.grid_color, 1))
        for i in range(max_grid_lines + 1):
            acc = min_acc + i * step
            y = bottom - ((acc - min_acc) / acc_range * graph_height) if acc_range > 0 else bottom
            painter.drawLine(int(left), int(y), int(right_plot), int(y))

        tick_list: List[Tuple[int, bool, str]] = []
        uniform_ticks: List[Tuple[float, str]] = []
        if self._x_axis_calendar_enabled:
            if self._progression_x_mode == "uniform_bins":
                uniform_ticks = self._uniform_bin_axis_ticks_accuracy(left, graph_width)
                for xu, _lbl in uniform_ticks:
                    painter.setPen(QPen(self._x_axis_major_color, self._x_axis_major_width))
                    painter.drawLine(int(xu), int(top), int(xu), int(bottom))
            else:
                tick_list = self._calendar_axis_ticks()
                for o_ord, is_major, _lbl in tick_list:
                    x = _ordinal_to_chart_x(
                        o_ord,
                        left,
                        graph_width,
                        self._ordinal_min,
                        self._ordinal_max,
                        self._time_axis_layout,
                    )
                    if is_major:
                        painter.setPen(QPen(self._x_axis_major_color, self._x_axis_major_width))
                    else:
                        painter.setPen(QPen(self._x_axis_minor_color, self._x_axis_minor_width))
                    painter.drawLine(int(x), int(top), int(x), int(bottom))
        else:
            for pct in [0, 25, 50, 75, 100]:
                x = left + (pct / 100.0 * graph_width)
                painter.setPen(QPen(self.grid_color, 1))
                painter.drawLine(int(x), int(top), int(x), int(bottom))

        if (
            self._progression_x_mode == "gap_compressed"
            and self._time_axis_layout is not None
            and self._x_axis_calendar_enabled
        ):
            _paint_gap_compressed_span_markers(
                painter,
                self._time_axis_layout,
                left,
                top,
                bottom,
                graph_width,
                self._ordinal_min,
                self._ordinal_max,
                self._gap_compression_marker_color,
                self._gap_compression_marker_width,
            )

        painter.setPen(self.text_color)
        adaptive_font_size = max(
            self.min_font_size, min(self.font_size, int(graph_height / self.font_size_calculation_divisor))
        )
        font = QFont(self.font_family, adaptive_font_size)
        painter.setFont(font)
        fm = QFontMetrics(font)

        for i in range(max_grid_lines + 1):
            acc = min_acc + i * step
            y = bottom - ((acc - min_acc) / acc_range * graph_height) if acc_range > 0 else bottom
            label = f"{acc:.1f}%" if acc != int(acc) or acc_range < 20 else f"{acc:.0f}%"
            label_width = fm.horizontalAdvance(label)
            painter.drawText(int(left - label_width - self.y_axis_label_spacing), int(y + fm.height() / 2), label)

        if self._x_axis_calendar_enabled and self._progression_x_mode == "uniform_bins" and uniform_ticks:
            last_label_x = -1e9
            for xu, lbl in uniform_ticks:
                if not lbl:
                    continue
                if xu - last_label_x < self._x_axis_label_min_spacing_px:
                    continue
                label_width = fm.horizontalAdvance(lbl)
                painter.drawText(
                    int(xu - label_width / 2),
                    int(bottom + fm.height() + self.x_axis_label_spacing),
                    lbl,
                )
                last_label_x = xu
        elif self._x_axis_calendar_enabled and tick_list:
            last_label_x = -1e9
            for o_ord, is_major, lbl in tick_list:
                if not lbl or not is_major:
                    continue
                x = _ordinal_to_chart_x(
                    o_ord,
                    left,
                    graph_width,
                    self._ordinal_min,
                    self._ordinal_max,
                    self._time_axis_layout,
                )
                if x - last_label_x < self._x_axis_label_min_spacing_px:
                    continue
                label_width = fm.horizontalAdvance(lbl)
                painter.drawText(
                    int(x - label_width / 2),
                    int(bottom + fm.height() + self.x_axis_label_spacing),
                    lbl,
                )
                last_label_x = x
        else:
            for pct in [0, 25, 50, 75, 100]:
                x = left + (pct / 100.0 * graph_width)
                span_o = max(1, self._ordinal_max - self._ordinal_min)
                o = int(round(self._ordinal_min + span_o * pct / 100.0))
                o = max(self._ordinal_min, min(self._ordinal_max, o))
                label = date.fromordinal(o).isoformat()
                label_width = fm.horizontalAdvance(label)
                painter.drawText(int(x - label_width / 2), int(bottom + fm.height() + self.x_axis_label_spacing), label)

        def _flush_run_line(col: QColor, lw: int, run: List[QPointF]) -> None:
            pen_ln = QPen(col, lw)
            pen_ln.setStyle(self._line_style)
            painter.setPen(pen_ln)
            if len(run) > 1:
                if self._progression_line_smooth and self._line_style == Qt.PenStyle.SolidLine:
                    spath = _smooth_polyline_path(run, strength=self._progression_line_smooth_strength)
                    if spath is not None:
                        painter.drawPath(spath)
                    else:
                        for k in range(len(run) - 1):
                            painter.drawLine(run[k], run[k + 1])
                else:
                    for k in range(len(run) - 1):
                        painter.drawLine(run[k], run[k + 1])
            elif len(run) == 1 and not self._show_bin_data_markers:
                painter.setBrush(QBrush(col))
                r = max(3, lw + 2)
                painter.drawEllipse(run[0], r, r)
                painter.setBrush(Qt.BrushStyle.NoBrush)

        def _optional_y_points(accs: List[float]) -> List[Optional[QPointF]]:
            out_pts: List[Optional[QPointF]] = []
            for i, (pct, _) in enumerate(self._data):
                av = accs[i]
                if not math.isfinite(av):
                    out_pts.append(None)
                    continue
                x = self._accuracy_plot_x(i, left, graph_width)
                y = bottom - ((av - min_acc) / acc_range * graph_height) if acc_range > 0 else bottom
                y = max(top, min(bottom, y))
                out_pts.append(QPointF(x, y))
            return out_pts

        def _runs_from_optional(pts: List[Optional[QPointF]]) -> List[List[QPointF]]:
            runs_acc: List[List[QPointF]] = []
            cur: List[QPointF] = []
            for p in pts:
                if p is None:
                    if cur:
                        runs_acc.append(cur)
                        cur = []
                    continue
                cur.append(p)
            if cur:
                runs_acc.append(cur)
            return runs_acc

        points: List[QPointF] = []
        for i, (pct, acc) in enumerate(self._data):
            x = self._accuracy_plot_x(i, left, graph_width)
            y = bottom - ((acc - min_acc) / acc_range * graph_height) if acc_range > 0 else bottom
            y = max(top, min(bottom, y))
            points.append(QPointF(x, y))

        lw = int(self.line_width)
        lw_main = int(self._chart_cfg.get("combined_line_width", lw + 2 if self._show_by_color else lw))
        lw_ref = int(self._chart_cfg.get("by_color_line_width", max(1, lw - 1) if self._show_by_color else lw))
        lw_main = max(1, lw_main)
        lw_ref = max(1, lw_ref)
        if self._show_by_color:
            for run in _runs_from_optional(_optional_y_points(self._acc_black)):
                _flush_run_line(self._black_line_color, lw_ref, run)
            for run in _runs_from_optional(_optional_y_points(self._acc_white)):
                _flush_run_line(self._white_line_color, lw_ref, run)
        _flush_run_line(self.line_color, lw_main, points)

        if self._show_bin_data_markers and points:
            arm = max(2.0, self._bin_data_marker_radius)
            mpen = QPen(self.line_color, max(1, lw_main))
            mpen.setStyle(self._line_style)
            for pt in points:
                _draw_bin_data_x_marker(painter, pt.x(), pt.y(), arm, mpen)
            if self._show_by_color:
                m_w = QPen(self._white_line_color, max(1, lw_ref))
                m_w.setStyle(self._line_style)
                for p in _optional_y_points(self._acc_white):
                    if p is not None:
                        _draw_bin_data_x_marker(painter, p.x(), p.y(), arm, m_w)
                m_b = QPen(self._black_line_color, max(1, lw_ref))
                m_b.setStyle(self._line_style)
                for p in _optional_y_points(self._acc_black):
                    if p is not None:
                        _draw_bin_data_x_marker(painter, p.x(), p.y(), arm, m_b)

        if self._hover_pixel is not None and self._hover_vertex_index is not None:
            hover_pen = QPen(self.line_color, 2)
            hover_pen.setStyle(self._line_style)
            painter.setPen(hover_pen)
            painter.setBrush(QBrush(self.background_color))
            painter.drawEllipse(self._hover_pixel, self._hover_circle_radius, self._hover_circle_radius)

        if self._show_by_color and self._legend_width > 0:
            leg_font = QFont(self.font_family, self._legend_font_size)
            painter.setFont(leg_font)
            leg_fm = QFontMetrics(leg_font)
            lx = int(right_plot + 8)
            ly = int(top + 4)
            line_seg_w = 14
            legend_rows = [
                (self.line_color, self._label_combined),
                (self._white_line_color, self._label_white),
                (self._black_line_color, self._label_black),
            ]
            for i_row, (col, lbl) in enumerate(legend_rows):
                leg_lw = lw_main if i_row == 0 else lw_ref
                pen = QPen(col, max(1, leg_lw))
                pen.setStyle(self._line_style)
                painter.setPen(pen)
                painter.drawLine(lx, ly + leg_fm.height() // 2, lx + line_seg_w, ly + leg_fm.height() // 2)
                painter.setPen(self.text_color)
                painter.drawText(lx + line_seg_w + 6, ly + leg_fm.ascent(), lbl)
                ly += leg_fm.height() + 4

    def _graph_bounds(self) -> Tuple[float, float, float, float, float, float]:
        width = self.width()
        height = self.height()
        left = self.padding[0]
        top = self.padding[1]
        right_plot = width - self.padding[2] - self._legend_width
        bottom = height - self.padding[3]
        return left, top, right_plot, bottom, right_plot - left, bottom - top

    def _data_to_pixel(
        self,
        progress: float,
        accuracy: float,
        left: float,
        bottom: float,
        graph_width: float,
        graph_height: float,
        min_acc: Optional[float] = None,
        max_acc: Optional[float] = None,
        *,
        lab0: Optional[str] = None,
        lab1: Optional[str] = None,
        bin_index: Optional[int] = None,
    ) -> QPointF:
        if min_acc is None or max_acc is None:
            min_acc, max_acc = self._accuracy_range()
        acc_range = max_acc - min_acc
        if bin_index is not None and 0 <= bin_index < len(self._data):
            x = self._accuracy_plot_x(bin_index, left, graph_width)
        elif lab0 is not None and lab1 is not None:
            layout = self._time_axis_layout if self._progression_x_mode == "gap_compressed" else None
            x = _chart_x_from_bin_labels(
                lab0,
                lab1,
                progress,
                left,
                graph_width,
                self._ordinal_min,
                self._ordinal_max,
                layout,
            )
        else:
            x = left + (progress / 100.0 * graph_width)
        y = bottom - ((accuracy - min_acc) / acc_range * graph_height) if acc_range > 0 else bottom
        return QPointF(x, y)

    def _closest_point_on_segment(
        self, p: QPointF, a: QPointF, b: QPointF
    ) -> Tuple[QPointF, float]:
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

    def _accuracy_hover_tooltip(self, vertex_index: int) -> str:
        cnt, lab0, lab1, p_all, p_w, p_b = self._vertex_meta[vertex_index]
        gw = "game" if cnt == 1 else "games"
        parts = [f"{lab0} – {lab1}", f"{self._label_combined}: {p_all:.1f}%"]
        if self._show_by_color:
            parts.append(
                f"{self._label_white}: {p_w:.1f}%" if math.isfinite(p_w) else f"{self._label_white}: n/a"
            )
            parts.append(
                f"{self._label_black}: {p_b:.1f}%" if math.isfinite(p_b) else f"{self._label_black}: n/a"
            )
        parts.append(f"{cnt} {gw}")
        return "\n".join(parts)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        super().mouseMoveEvent(event)
        if not self._data:
            return
        left, top, right, bottom, graph_width, graph_height = self._graph_bounds()
        if graph_width <= 0 or graph_height <= 0:
            self._hover_pixel = None
            self._hover_vertex_index = None
            self.update()
            return
        min_acc, max_acc = self._accuracy_range()
        points: List[QPointF] = []
        for i, (pct, acc) in enumerate(self._data):
            _c, lab0, lab1, *_acc_wb = self._vertex_meta[i]
            pt = self._data_to_pixel(
                pct,
                acc,
                left,
                bottom,
                graph_width,
                graph_height,
                min_acc,
                max_acc,
                lab0=lab0,
                lab1=lab1,
                bin_index=i,
            )
            pt.setY(max(top, min(bottom, pt.y())))
            points.append(pt)
        if len(points) == 0:
            self._hover_pixel = None
            self._hover_vertex_index = None
            QToolTip.hideText()
            self.update()
            return
        mp = event.position()
        mx, my = float(mp.x()), float(mp.y())
        if not (left <= mx <= right and top <= my <= bottom):
            self._hover_pixel = None
            self._hover_vertex_index = None
            QToolTip.hideText()
            self.update()
            return
        threshold_sq = self._hover_hit_threshold_px * self._hover_hit_threshold_px
        if len(points) == 1:
            d0 = (mp.x() - points[0].x()) ** 2 + (mp.y() - points[0].y()) ** 2
            if d0 <= threshold_sq:
                self._hover_pixel = points[0]
                self._hover_vertex_index = 0
                tip = self._accuracy_hover_tooltip(0)
                QToolTip.showText(event.globalPosition().toPoint(), tip, self, QRect(), 4000)
            else:
                self._hover_pixel = None
                self._hover_vertex_index = None
                QToolTip.hideText()
            self.update()
            return
        best_dist_sq = float("inf")
        best_pixel: Optional[QPointF] = None
        best_vertex: Optional[int] = None

        # If we draw a smoothed curve, hit-test against that curve so the circle stays on the line.
        if self._progression_line_smooth and self._line_style == Qt.PenStyle.SolidLine:
            spath = _smooth_polyline_path(points, strength=self._progression_line_smooth_strength)
            if spath is not None:
                best_pixel, best_dist_sq = _closest_point_on_painter_path(mp, spath, n_hint=len(points))
                if best_pixel is not None:
                    # Tooltip stays bin-based; pick the nearest vertex to the closest point.
                    best_vertex = min(
                        range(len(points)),
                        key=lambda i: (best_pixel.x() - points[i].x()) ** 2 + (best_pixel.y() - points[i].y()) ** 2,
                    )
        if best_pixel is None:
            for i in range(len(points) - 1):
                closest, dist_sq = self._closest_point_on_segment(mp, points[i], points[i + 1])
                if dist_sq < best_dist_sq:
                    best_dist_sq = dist_sq
                    best_pixel = closest
                    d_i = (closest.x() - points[i].x()) ** 2 + (closest.y() - points[i].y()) ** 2
                    d_j = (closest.x() - points[i + 1].x()) ** 2 + (closest.y() - points[i + 1].y()) ** 2
                    best_vertex = i if d_i <= d_j else i + 1
        if best_dist_sq <= threshold_sq and best_pixel is not None and best_vertex is not None:
            self._hover_pixel = best_pixel
            self._hover_vertex_index = best_vertex
            tip = self._accuracy_hover_tooltip(best_vertex)
            QToolTip.showText(event.globalPosition().toPoint(), tip, self, QRect(), 4000)
        else:
            self._hover_pixel = None
            self._hover_vertex_index = None
            QToolTip.hideText()
        self.update()

    def leaveEvent(self, event) -> None:
        super().leaveEvent(event)
        self._hover_pixel = None
        self._hover_vertex_index = None
        QToolTip.hideText()
        self.update()

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        self.update()

