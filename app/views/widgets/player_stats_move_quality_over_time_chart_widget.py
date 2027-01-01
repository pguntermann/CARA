"""Move-quality and phase-ACPL progression charts for Player Stats."""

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
    _bin_ordinal_center_from_iso,
    _build_gap_compressed_time_layout,
    _chart_x_from_bin_labels,
    _draw_bin_data_x_marker,
    _effective_progression_x_axis_mode,
    _format_axis_tick_day_month,
    _format_axis_tick_month_year,
    _mq_bin_sort_key,
    _ordinal_to_chart_x,
    _painter_path_y_at_x,
    _paint_gap_compressed_span_markers,
    _plot_x_uniform_bin_index,
    _short_label_for_bin_dates,
    _smooth_polyline_path,
    _x_axis_week_minors_in_month_mode,
    GapCompressedTimeLayout,
)


class MoveQualityOverTimeChartWidget(QWidget):
    """Multi-series chart over game dates: move-quality progression or phase ACPL (``chart_style``)."""

    def __init__(
        self,
        config: Dict[str, Any],
        parent: Optional[QWidget] = None,
        *,
        chart_style: str = "move_pct",
        player_stats_detail_override: Optional[Dict[str, Any]] = None,
    ) -> None:
        super().__init__(parent)
        self.config = config
        self._chart_style = chart_style if chart_style in ("move_pct", "acpl_phase") else "move_pct"
        ui_config = config.get("ui", {})
        panel_config = ui_config.get("panels", {}).get("detail", {})
        player_stats_config = (
            player_stats_detail_override
            if player_stats_detail_override is not None
            else panel_config.get("player_stats", {})
        )
        if self._chart_style == "acpl_phase":
            chart_key = "acpl_phase_over_time_chart"
        else:
            chart_key = "move_quality_over_time_chart"
        self._own_cfg = dict(player_stats_config.get(chart_key) or {})
        self._chart_cfg = merged_player_stats_time_series_chart_cfg(player_stats_config, chart_key)

        def _rgb(cfg: Dict[str, Any], key: str, fallback: List[int]) -> List[int]:
            v = cfg.get(key)
            if isinstance(v, list) and len(v) >= 3:
                return [int(v[0]), int(v[1]), int(v[2])]
            return fallback

        self._height = int(self._chart_cfg.get("height", 240))
        self._legend_width = int(self._chart_cfg.get("legend_width", 112))
        self.background_color = QColor(*_rgb(self._chart_cfg, "background_color", [30, 30, 35]))
        self.grid_color = QColor(*_rgb(self._chart_cfg, "grid_color", [60, 60, 65]))
        self.text_color = QColor(*_rgb(self._chart_cfg, "text_color", [200, 200, 200]))
        self.axis_color = QColor(*_rgb(self._chart_cfg, "axis_color", [150, 150, 150]))
        self._x_axis_major_color = QColor(*self._chart_cfg.get("x_axis_major_line_color", [88, 88, 95]))
        self._x_axis_minor_color = QColor(*self._chart_cfg.get("x_axis_minor_line_color", [55, 55, 62]))
        self._x_axis_major_width = int(self._chart_cfg.get("x_axis_major_line_width", 1))
        self._x_axis_minor_width = int(self._chart_cfg.get("x_axis_minor_line_width", 1))
        _gcm_mq = self._chart_cfg.get("gap_compression_span_marker_color")
        if isinstance(_gcm_mq, list) and len(_gcm_mq) >= 3:
            self._gap_compression_marker_color = QColor(int(_gcm_mq[0]), int(_gcm_mq[1]), int(_gcm_mq[2]))
        else:
            _mc_mq = self._x_axis_minor_color
            self._gap_compression_marker_color = QColor(_mc_mq.red(), _mc_mq.green(), _mc_mq.blue(), 210)
        self._gap_compression_marker_width = max(1, int(self._chart_cfg.get("gap_compression_span_marker_line_width", 1)))
        self._x_axis_calendar_enabled = bool(self._chart_cfg.get("x_axis_calendar_enabled", True))
        self._x_axis_label_min_spacing_px = int(self._chart_cfg.get("x_axis_label_min_spacing_px", 44))
        self._x_axis_max_labels = int(self._chart_cfg.get("x_axis_max_labels", 12))
        self._x_axis_week_in_month = bool(self._chart_cfg.get("x_axis_week_ticks_in_month_mode", True))
        self.padding = self._chart_cfg.get("padding", [40, 20, 20, 40])
        self.font_family = resolve_font_family(self._chart_cfg.get("font_family", "Helvetica Neue"))
        self.font_size = int(scale_font_size(self._chart_cfg.get("font_size", 10)))
        self.min_font_size = int(scale_font_size(self._chart_cfg.get("min_font_size", 8)))
        self.font_size_calculation_divisor = self._chart_cfg.get("font_size_calculation_divisor", 20)
        self.min_grid_spacing = self._chart_cfg.get("min_grid_spacing", 30)
        self.min_grid_lines = self._chart_cfg.get("min_grid_lines", 5)
        self.y_axis_label_spacing = self._chart_cfg.get("y_axis_label_spacing", 5)
        self.x_axis_label_spacing = self._chart_cfg.get("x_axis_label_spacing", 5)
        self._hover_hit_threshold_px = int(self._chart_cfg.get("hover_hit_threshold_px", 25))
        self._legend_font_size = int(scale_font_size(self._chart_cfg.get("legend_font_size", 8)))
        self._show_bin_data_markers = bool(self._chart_cfg.get("show_bin_data_markers", True))
        self._bin_data_marker_radius = float(self._chart_cfg.get("bin_data_marker_radius", 3))
        self._compress_gap_max_segment_days = max(
            1, int(self._chart_cfg.get("compress_gap_max_segment_days", 50) or 50)
        )
        self._progression_x_mode = _effective_progression_x_axis_mode(self._chart_cfg)
        self._time_axis_layout: Optional[GapCompressedTimeLayout] = None
        _pls_mq = str(self._chart_cfg.get("progression_line_style", "smooth")).strip().lower()
        self._progression_line_smooth = _pls_mq in ("smooth", "bezier", "curve", "curved")
        self._progression_line_smooth_strength = max(
            0.0, min(2.0, float(self._chart_cfg.get("progression_line_smooth_strength", 1.0) or 1.0))
        )
        self._default_pen: Tuple[QColor, Qt.PenStyle, int] = (
            QColor(160, 160, 170),
            Qt.PenStyle.SolidLine,
            2,
        )
        self._style_for_id: Dict[str, Tuple[QColor, Qt.PenStyle, int]] = {}
        for item in self._own_cfg.get("series") or []:
            if not isinstance(item, dict):
                continue
            sid = str(item.get("id", "")).strip()
            if not sid:
                continue
            rgb = item.get("line_color", [160, 160, 170])
            col = (
                QColor(int(rgb[0]), int(rgb[1]), int(rgb[2]))
                if isinstance(rgb, (list, tuple)) and len(rgb) >= 3
                else QColor(160, 160, 170)
            )
            st = AccuracyVsProgressChartWidget._pen_style_from_config(item.get("line_style", "solid"))
            lw = int(item.get("line_width", 2))
            self._style_for_id[sid] = (col, st, lw)

        self._bins: List[Tuple[float, int, str, str, Tuple[float, ...]]] = []
        self._labels: List[str] = []
        self._series_visuals: List[Tuple[QColor, Qt.PenStyle, int]] = []
        self._ordinal_min = 0
        self._ordinal_max = 0
        self._calendar_mode = ""
        self._hover_plot_x: Optional[float] = None
        self._hover_values: Optional[Tuple[float, ...]] = None

        self.setFixedHeight(self._height)
        self.setMinimumWidth(0)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setMouseTracking(True)

    def set_data(
        self,
        bins: List[Tuple[float, int, str, str, Tuple[float, ...]]],
        labels: List[str],
        series_ids: List[str],
        ordinal_min: int,
        ordinal_max: int,
        calendar_mode: str = "",
    ) -> None:
        ordered = sorted(bins, key=_mq_bin_sort_key)
        self._bins = ordered
        self._labels = list(labels)
        self._series_visuals = [self._style_for_id.get(sid, self._default_pen) for sid in series_ids]
        self._ordinal_min = ordinal_min
        self._ordinal_max = ordinal_max
        cm = calendar_mode if calendar_mode in ("day", "week", "month", "year") else ""
        self._calendar_mode = cm
        self._time_axis_layout = None
        if self._progression_x_mode == "gap_compressed":
            centers_m: List[int] = []
            for row in ordered:
                oc = _bin_ordinal_center_from_iso(row[2], row[3])
                if oc is not None:
                    centers_m.append(oc)
            self._time_axis_layout = _build_gap_compressed_time_layout(
                ordinal_min,
                ordinal_max,
                centers_m,
                self._compress_gap_max_segment_days,
            )
        self._hover_plot_x = None
        self._hover_values = None
        self.update()

    def _mq_plot_x(self, bin_index: int, left: float, gw: float) -> float:
        nb = len(self._bins)
        if self._progression_x_mode == "uniform_bins":
            return _plot_x_uniform_bin_index(bin_index, nb, left, gw)
        if bin_index < 0 or bin_index >= nb:
            return left
        t_pct, _c, l0, l1, _meds = self._bins[bin_index]
        layout = self._time_axis_layout if self._progression_x_mode == "gap_compressed" else None
        return _chart_x_from_bin_labels(
            l0, l1, t_pct, left, gw, self._ordinal_min, self._ordinal_max, layout
        )

    def _uniform_bin_axis_ticks_mq(self, left: float, gw: float) -> List[Tuple[float, str]]:
        n = len(self._bins)
        if n == 0:
            return []
        max_l = max(2, min(self._x_axis_max_labels, n))
        if n == 1:
            _tp, _c, l0, l1, _m = self._bins[0]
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
            _tp, _c, l0, l1, _m = self._bins[idx]
            out.append((_plot_x_uniform_bin_index(idx, n, left, gw), _short_label_for_bin_dates(l0, l1)))
        out.sort(key=lambda t: t[0])
        return out

    def _y_axis_range(self) -> Tuple[float, float]:
        if self._chart_style == "acpl_phase":
            vals: List[float] = []
            for row in self._bins:
                for v in row[4]:
                    if math.isfinite(float(v)):
                        vals.append(float(v))
            if not vals:
                return 0.0, 100.0
            cap = float(self._own_cfg.get("y_axis_max_cap", 500.0))
            data_max = min(cap, max(vals))
            y_min = 0.0
            pad = max(3.0, data_max * 0.08)
            y_max = min(cap, data_max + pad)
            if y_max <= y_min + 1e-6:
                y_max = max(10.0, y_min + 10.0)
            return y_min, y_max
        y_min = 0.0
        vals = [float(v) for row in self._bins for v in row[4]]
        if not vals:
            return 0.0, 100.0
        data_max = max(vals)
        pad = max(2.0, data_max * 0.08)
        y_max = min(100.0, data_max + pad)
        if y_max <= y_min + 1e-6:
            y_max = min(100.0, 5.0)
        return y_min, y_max

    @staticmethod
    def _lerp_acpl_hover(va: float, vb: float, frac: float) -> float:
        """Interpolate only when both bin medians are finite (no stretching across missing phases)."""
        if math.isfinite(va) and math.isfinite(vb):
            return va + frac * (vb - va)
        return float("nan")

    def _interpolate_values_at_plot_x(self, mx: float, left: float, graph_width: float) -> Tuple[float, ...]:
        """Linear interpolation between bins using the same X placement as the polylines (ordinal scale)."""
        n = len(self._labels)
        if not self._bins or n == 0:
            return tuple()
        xs: List[float] = []
        for bi in range(len(self._bins)):
            xs.append(self._mq_plot_x(bi, left, graph_width))
        if len(self._bins) == 1:
            meds = self._bins[0][4]
            if self._chart_style == "acpl_phase":
                return tuple(float(meds[j]) if j < len(meds) else float("nan") for j in range(n))
            return tuple(float(meds[j]) if j < len(meds) else 0.0 for j in range(n))

        def _meds_tuple(bidx: int) -> Tuple[float, ...]:
            meds = self._bins[bidx][4]
            if self._chart_style == "acpl_phase":
                return tuple(float(meds[j]) if j < len(meds) else float("nan") for j in range(n))
            return tuple(float(meds[j]) if j < len(meds) else 0.0 for j in range(n))

        if mx <= xs[0]:
            return _meds_tuple(0)
        if mx >= xs[-1]:
            return _meds_tuple(len(self._bins) - 1)
        i = 0
        while i < len(xs) - 1 and mx > xs[i + 1]:
            i += 1
        span_x = xs[i + 1] - xs[i]
        frac = 0.0 if abs(span_x) <= 1e-9 else (mx - xs[i]) / span_x
        ma, mb = self._bins[i][4], self._bins[i + 1][4]
        out: List[float] = []
        for j in range(n):
            if self._chart_style == "acpl_phase":
                va = float(ma[j]) if j < len(ma) else float("nan")
                vb = float(mb[j]) if j < len(mb) else float("nan")
                out.append(self._lerp_acpl_hover(va, vb, frac))
            else:
                va = float(ma[j]) if j < len(ma) else 0.0
                vb = float(mb[j]) if j < len(mb) else 0.0
                out.append(va + frac * (vb - va))
        return tuple(out)

    def _ordinal_at_chart_time_pct(self, time_pct: float) -> int:
        span_o = max(1, self._ordinal_max - self._ordinal_min)
        t = max(0.0, min(100.0, time_pct))
        o = int(round(self._ordinal_min + (t / 100.0) * span_o))
        return max(self._ordinal_min, min(self._ordinal_max, o))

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

    def _graph_bounds(self) -> Tuple[float, float, float, float, float, float]:
        width = self.width()
        height = self.height()
        left = self.padding[0]
        top = self.padding[1]
        right_plot = width - self.padding[2] - self._legend_width
        bottom = height - self.padding[3]
        return left, top, right_plot, bottom, right_plot - left, bottom - top

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        width = self.width()
        height = self.height()
        painter.fillRect(0, 0, width, height, self.background_color)

        if not self._bins or not self._labels:
            painter.setPen(self.text_color)
            font = QFont(self.font_family, self.font_size)
            painter.setFont(font)
            painter.drawText(QRect(0, 0, width, height), Qt.AlignmentFlag.AlignCenter, "No data")
            return

        n_series = len(self._labels)
        if n_series == 0:
            return

        left, top, right_plot, bottom, graph_width, graph_height = self._graph_bounds()
        if graph_width <= 0 or graph_height <= 0:
            return

        min_y, max_y = self._y_axis_range()
        y_range = max_y - min_y

        max_grid_lines = max(self.min_grid_lines, int(graph_height / self.min_grid_spacing))
        step = y_range / max(1, max_grid_lines - 1)
        painter.setPen(QPen(self.grid_color, 1))
        for i in range(max_grid_lines + 1):
            yv = min_y + i * step
            y = bottom - ((yv - min_y) / y_range * graph_height) if y_range > 0 else bottom
            painter.drawLine(int(left), int(y), int(right_plot), int(y))

        tick_list: List[Tuple[int, bool, str]] = []
        uniform_ticks_mq: List[Tuple[float, str]] = []
        if self._x_axis_calendar_enabled:
            if self._progression_x_mode == "uniform_bins":
                uniform_ticks_mq = self._uniform_bin_axis_ticks_mq(left, graph_width)
                for xu, _lbl in uniform_ticks_mq:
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
            yv = min_y + i * step
            y = bottom - ((yv - min_y) / y_range * graph_height) if y_range > 0 else bottom
            if self._chart_style == "acpl_phase":
                yfmt = f"{yv:.0f}" if max_y >= 25.0 else f"{yv:.1f}"
            else:
                yfmt = f"{yv:.1f}%" if max_y < 20.0 else f"{yv:.0f}%"
            label_width = fm.horizontalAdvance(yfmt)
            painter.drawText(int(left - label_width - self.y_axis_label_spacing), int(y + fm.height() / 2), yfmt)

        if self._x_axis_calendar_enabled and self._progression_x_mode == "uniform_bins" and uniform_ticks_mq:
            last_label_x = -1e9
            for xu, lbl in uniform_ticks_mq:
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

        def _flush_run(col: QColor, line_style: Qt.PenStyle, line_width: int, run: List[QPointF]) -> None:
            pen = QPen(col, line_width)
            pen.setStyle(line_style)
            painter.setPen(pen)
            if len(run) > 1:
                if self._progression_line_smooth and line_style == Qt.PenStyle.SolidLine:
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
                r = max(3, line_width + 2)
                painter.drawEllipse(run[0], r, r)
                painter.setBrush(Qt.BrushStyle.NoBrush)

        # Cache the per-series point runs we actually draw, so hover circles can reuse them
        # without rebuilding + re-smoothing every paint call (avoids jerkiness).
        series_runs: List[List[QPointF]] = [[] for _ in range(n_series)]

        if self._chart_style == "acpl_phase":
            # One polyline per phase over all bins that have a finite value (sparse endgame: skip
            # calendar gaps instead of breaking the line into invisible single-point runs).
            for j in range(n_series):
                col, line_style, line_width = (
                    self._series_visuals[j] if j < len(self._series_visuals) else self._default_pen
                )
                run: List[QPointF] = []
                for bi, row in enumerate(self._bins):
                    _t_pct, _c, _l0, _l1, meds = row
                    x = self._mq_plot_x(bi, left, graph_width)
                    if j >= len(meds):
                        continue
                    v = float(meds[j])
                    if not math.isfinite(v):
                        continue
                    py = bottom - ((v - min_y) / y_range * graph_height) if y_range > 0 else bottom
                    py = max(top, min(bottom, py))
                    run.append(QPointF(x, py))
                series_runs[j] = list(run)
                _flush_run(col, line_style, line_width, run)
        else:
            all_points: List[List[QPointF]] = [[] for _ in range(n_series)]
            for bi, row in enumerate(self._bins):
                _t_pct, _c, _l0, _l1, meds = row
                x = self._mq_plot_x(bi, left, graph_width)
                for j in range(n_series):
                    if j >= len(meds):
                        continue
                    acc = meds[j]
                    py = bottom - ((acc - min_y) / y_range * graph_height) if y_range > 0 else bottom
                    py = max(top, min(bottom, py))
                    all_points[j].append(QPointF(x, py))

            for j in range(n_series):
                points = all_points[j]
                series_runs[j] = list(points)
                col, line_style, line_width = (
                    self._series_visuals[j] if j < len(self._series_visuals) else self._default_pen
                )
                _flush_run(col, line_style, line_width, points)

        if self._show_bin_data_markers and n_series > 0:
            arm = max(2.0, self._bin_data_marker_radius)
            for bi, row in enumerate(self._bins):
                _t_pct, _c, _l0, _l1, meds = row
                x = self._mq_plot_x(bi, left, graph_width)
                for j in range(min(n_series, len(meds))):
                    v = float(meds[j])
                    if not math.isfinite(v):
                        continue
                    py = bottom - ((v - min_y) / y_range * graph_height) if y_range > 0 else bottom
                    py = max(top, min(bottom, py))
                    col, line_style, lw = (
                        self._series_visuals[j] if j < len(self._series_visuals) else self._default_pen
                    )
                    mpen = QPen(col, max(1, lw))
                    mpen.setStyle(line_style)
                    _draw_bin_data_x_marker(painter, x, py, arm, mpen)

        if (
            self._hover_plot_x is not None
            and self._hover_values is not None
            and left <= self._hover_plot_x <= right_plot
        ):
            hx = self._hover_plot_x
            dash_pen = QPen(self.axis_color, 1)
            dash_pen.setStyle(Qt.PenStyle.DashLine)
            painter.setPen(dash_pen)
            painter.drawLine(int(hx), int(top), int(hx), int(bottom))
            for j in range(min(n_series, len(self._hover_values))):
                acc = self._hover_values[j]
                if self._chart_style == "acpl_phase" and not math.isfinite(acc):
                    continue
                col, line_style, lw = (
                    self._series_visuals[j] if j < len(self._series_visuals) else self._default_pen
                )
                # When this series is drawn with a smoothed path, place the hover circle on the curve.
                # Otherwise fall back to value-based y (linear interpolation).
                hy: float
                hy_from_curve: Optional[float] = None
                if self._progression_line_smooth and line_style == Qt.PenStyle.SolidLine:
                    run = series_runs[j] if 0 <= j < len(series_runs) else []
                    if len(run) >= 2:
                        spath = _smooth_polyline_path(run, strength=self._progression_line_smooth_strength)
                        if spath is not None:
                            hy_from_curve = _painter_path_y_at_x(spath, hx, n_hint=len(run))
                if hy_from_curve is not None:
                    hy = float(hy_from_curve)
                else:
                    hy = bottom - ((acc - min_y) / y_range * graph_height) if y_range > 0 else bottom
                    hy = max(top, min(bottom, hy))
                hy = max(top, min(bottom, hy))
                hover_pen = QPen(col, max(2, lw))
                hover_pen.setStyle(line_style)
                painter.setPen(hover_pen)
                painter.setBrush(QBrush(self.background_color))
                painter.drawEllipse(QPointF(hx, hy), 5, 5)

        leg_font = QFont(self.font_family, self._legend_font_size)
        painter.setFont(leg_font)
        leg_fm = QFontMetrics(leg_font)
        lx = int(right_plot + 8)
        ly = int(top + 4)
        line_w = 14
        for j in range(n_series):
            col, line_style, lw = self._series_visuals[j] if j < len(self._series_visuals) else self._default_pen
            pen = QPen(col, max(1, lw))
            pen.setStyle(line_style)
            painter.setPen(pen)
            painter.drawLine(lx, ly + leg_fm.height() // 2, lx + line_w, ly + leg_fm.height() // 2)
            painter.setPen(self.text_color)
            painter.drawText(lx + line_w + 6, ly + leg_fm.ascent(), self._labels[j])
            ly += leg_fm.height() + 4

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        super().mouseMoveEvent(event)
        if not self._bins or not self._labels:
            return
        left, top, right_plot, bottom, graph_width, graph_height = self._graph_bounds()
        if graph_width <= 0 or graph_height <= 0:
            self._hover_plot_x = None
            self._hover_values = None
            self.update()
            return

        mp = event.position()
        mx, my = float(mp.x()), float(mp.y())
        if not (left <= mx <= right_plot and top <= my <= bottom):
            self._hover_plot_x = None
            self._hover_values = None
            QToolTip.hideText()
            self.update()
            return

        values = self._interpolate_values_at_plot_x(mx, left, graph_width)
        n_bins = len(self._bins)
        if self._progression_x_mode == "uniform_bins" and n_bins >= 2:
            frac = max(0.0, min(1.0, (mx - left) / graph_width))
            idx_f = frac * (n_bins - 1)
            i0 = int(math.floor(idx_f))
            i1 = min(n_bins - 1, i0 + 1)
            t = idx_f - i0 if i1 > i0 else 0.0
            c0 = _bin_ordinal_center_from_iso(self._bins[i0][2], self._bins[i0][3])
            c1 = _bin_ordinal_center_from_iso(self._bins[i1][2], self._bins[i1][3])
            if c0 is not None and c1 is not None:
                ord_h = int(round(c0 + t * (c1 - c0)))
            else:
                ord_h = self._ordinal_min
        elif self._time_axis_layout is not None:
            lay = self._time_axis_layout
            f0 = lay.ordinal_to_frac(self._ordinal_min)
            f1 = lay.ordinal_to_frac(self._ordinal_max)
            span_f = f1 - f0
            if span_f > 1e-15:
                fp = f0 + (mx - left) / graph_width * span_f
                ord_h = lay.frac_to_ordinal(fp)
            else:
                chart_t = max(0.0, min(100.0, (mx - left) / graph_width * 100.0))
                ord_h = self._ordinal_at_chart_time_pct(chart_t)
        else:
            chart_t = max(0.0, min(100.0, (mx - left) / graph_width * 100.0))
            ord_h = self._ordinal_at_chart_time_pct(chart_t)
        date_str = date.fromordinal(ord_h).isoformat()
        lines = [date_str]
        for j, lab in enumerate(self._labels):
            if j >= len(values):
                continue
            v = values[j]
            if self._chart_style == "acpl_phase":
                if math.isfinite(v):
                    lines.append(f"{lab}: {v:.1f} ACPL")
                else:
                    lines.append(f"{lab}: n/a")
            else:
                lines.append(f"{lab}: {v:.1f}%")
        QToolTip.showText(event.globalPosition().toPoint(), "\n".join(lines), self, QRect(), 4000)
        self._hover_plot_x = mx
        self._hover_values = values
        self.update()

    def leaveEvent(self, event) -> None:
        super().leaveEvent(event)
        self._hover_plot_x = None
        self._hover_values = None
        QToolTip.hideText()
        self.update()

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        self.update()

