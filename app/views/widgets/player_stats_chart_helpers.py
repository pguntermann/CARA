"""Shared drawing and axis helpers for Player Stats trend charts."""

import bisect
from datetime import date
from typing import Any, Dict, List, Optional, Tuple

from PyQt6.QtCore import QPointF, Qt
from PyQt6.QtGui import QColor, QPainter, QPainterPath, QPen


def _accuracy_over_time_ordinal_to_x(
    o: int, left: float, graph_width: float, omin: int, omax: int
) -> float:
    span = max(1, omax - omin)
    return left + (o - omin) / span * graph_width


# Infer X-axis tick density when ``calendar_mode`` was not set on the series.
_AXIS_FALLBACK_DAY_MAX_SPAN_DAYS = 31
_AXIS_FALLBACK_WEEK_MAX_SPAN_DAYS = 120
_AXIS_FALLBACK_MONTH_MAX_SPAN_DAYS = 960

# strftime("%b") follows the process locale; keep chart labels English regardless of OS language.
_EN_MONTH_ABBREV = (
    "",
    "Jan",
    "Feb",
    "Mar",
    "Apr",
    "May",
    "Jun",
    "Jul",
    "Aug",
    "Sep",
    "Oct",
    "Nov",
    "Dec",
)


def _format_axis_tick_month_year(d: date) -> str:
    return f"{_EN_MONTH_ABBREV[d.month]} '{d.year % 100:02d}"


def _format_axis_tick_day_month(d: date) -> str:
    return f"{d.day} {_EN_MONTH_ABBREV[d.month]}"


_PROGRESSION_X_AXIS_MODES = frozenset({"uniform_bins", "gap_compressed", "calendar_linear"})


def _effective_progression_x_axis_mode(chart_cfg: Dict[str, Any]) -> str:
    """How progression charts map bins to horizontal position (shared accuracy / MQ / ACPL charts)."""
    raw = str(chart_cfg.get("progression_x_axis_mode", "")).strip().lower()
    if raw in _PROGRESSION_X_AXIS_MODES:
        return raw
    return "uniform_bins"


def _plot_x_uniform_bin_index(i: int, n: int, left: float, graph_width: float) -> float:
    if n <= 0:
        return left
    if n == 1:
        return left + graph_width / 2.0
    return left + graph_width * (float(i) / float(n - 1))


def _short_label_for_bin_dates(lab0: str, lab1: str) -> str:
    oc = _bin_ordinal_center_from_iso(lab0, lab1)
    if oc is None:
        s = str(lab0).strip()
        return s[:12] + "…" if len(s) > 12 else s
    return _format_axis_tick_day_month(date.fromordinal(oc))


def _smooth_polyline_path(run: List[QPointF], *, strength: float = 1.0) -> Optional[QPainterPath]:
    """Cubic Bézier chain (Catmull–Rom style) through ``run`` for a flowing line.

    Vertices are preserved as segment endpoints; the curve may bulge slightly past
    straight chords (especially at sharp turns). ``strength`` scales handle tension
    (0 ≈ straight segments, ~1 default, >1 more wavy).
    """
    n = len(run)
    if n < 2:
        return None
    path = QPainterPath(run[0])
    if n == 2:
        path.lineTo(run[1])
        return path
    if strength < 0.05:
        for k in range(n - 1):
            path.lineTo(run[k + 1])
        return path
    k = strength / 6.0

    def _pt(i: int) -> QPointF:
        return run[max(0, min(n - 1, i))]

    for i in range(n - 1):
        p_im1 = _pt(i - 1) if i > 0 else QPointF(2 * run[0].x() - run[1].x(), 2 * run[0].y() - run[1].y())
        p_i = run[i]
        p_ip1 = run[i + 1]
        p_ip2 = (
            run[i + 2]
            if i + 2 < n
            else QPointF(2 * run[n - 1].x() - run[n - 2].x(), 2 * run[n - 1].y() - run[n - 2].y())
        )
        c1 = QPointF(
            p_i.x() + (p_ip1.x() - p_im1.x()) * k,
            p_i.y() + (p_ip1.y() - p_im1.y()) * k,
        )
        c2 = QPointF(
            p_ip1.x() - (p_ip2.x() - p_i.x()) * k,
            p_ip1.y() - (p_ip2.y() - p_i.y()) * k,
        )
        path.cubicTo(c1, c2, p_ip1)
    return path


def _closest_point_on_segment(p: QPointF, a: QPointF, b: QPointF) -> Tuple[QPointF, float]:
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


def _sample_count_for_path(*, n_hint: int, base: int, per_point: int, cap: int) -> int:
    n_hint = max(0, int(n_hint))
    return max(base, min(cap, n_hint * per_point))


def _closest_point_on_painter_path(
    p: QPointF, path: QPainterPath, *, n_hint: int = 0
) -> Tuple[Optional[QPointF], float]:
    """Approximate closest point on a QPainterPath by sampling.

    Qt doesn't provide an exact point-to-path distance API. For our usage (hover indicator),
    the path is short, so sampling is fast and keeps the circle on the rendered curve.
    """
    try:
        n_samples = _sample_count_for_path(n_hint=n_hint, base=80, per_point=18, cap=520)
        best_dist_sq = float("inf")
        best_pt: Optional[QPointF] = None
        prev: Optional[QPointF] = None
        for i in range(n_samples + 1):
            t = float(i) / float(n_samples)
            pt = path.pointAtPercent(t)
            if prev is not None:
                closest, dist_sq = _closest_point_on_segment(p, prev, pt)
                if dist_sq < best_dist_sq:
                    best_dist_sq = dist_sq
                    best_pt = closest
            prev = pt
        return best_pt, best_dist_sq
    except Exception:
        return None, float("inf")


def _painter_path_y_at_x(path: QPainterPath, x: float, *, n_hint: int = 0) -> Optional[float]:
    """Approximate the curve y-value at a given plot x by sampling the path."""
    try:
        n_samples = _sample_count_for_path(n_hint=n_hint, base=80, per_point=22, cap=520)
        best_dx = float("inf")
        best_y: Optional[float] = None
        for i in range(n_samples + 1):
            t = float(i) / float(n_samples)
            pt = path.pointAtPercent(t)
            dx = abs(pt.x() - x)
            if dx < best_dx:
                best_dx = dx
                best_y = float(pt.y())
        return best_y
    except Exception:
        return None


def _x_axis_week_minors_in_month_mode(
    chart_cfg: Dict[str, Any], span_days: int, week_ticks_base_enabled: bool
) -> bool:
    """Weekly verticals in *month* axis mode: useful for short spans, noisy when the range is wide."""
    if not week_ticks_base_enabled:
        return False
    raw = chart_cfg.get("x_axis_week_minor_max_calendar_span_days", 100)
    try:
        limit = int(raw)
    except (TypeError, ValueError):
        limit = 100
    if limit <= 0:
        return False
    return span_days <= limit


def _bin_ordinal_center_from_iso(lab0: str, lab1: str) -> Optional[int]:
    """Midpoint ordinal of inclusive date range from ISO ``YYYY-MM-DD`` labels; None if parse fails."""
    try:
        o0 = date.fromisoformat(str(lab0).strip()).toordinal()
        o1 = date.fromisoformat(str(lab1).strip()).toordinal()
        return (o0 + o1) // 2
    except (ValueError, TypeError, AttributeError):
        return None


class GapCompressedTimeLayout:
    """Non-linear map calendar ordinal → horizontal fraction so long game-free spans use less width."""

    __slots__ = ("_knots", "_cum", "_compressed_bounds")

    def __init__(
        self,
        knots: List[int],
        cum_display: List[float],
        compressed_span_boundary_ordinals: frozenset[int],
    ) -> None:
        self._knots = tuple(knots)
        self._cum = tuple(cum_display)
        self._compressed_bounds = compressed_span_boundary_ordinals

    @property
    def compressed_span_boundary_ordinals(self) -> frozenset[int]:
        """Knot ordinals at ends of segments where calendar span exceeded the cap (visual hint targets)."""
        return self._compressed_bounds

    def ordinal_to_frac(self, o: int) -> float:
        if not self._knots:
            return 0.0
        o = max(self._knots[0], min(self._knots[-1], o))
        for i in range(len(self._knots) - 1):
            lo, hi = self._knots[i], self._knots[i + 1]
            if lo <= o <= hi:
                span = hi - lo
                f0, f1 = self._cum[i], self._cum[i + 1]
                if span <= 0:
                    return f1
                t = (o - lo) / span
                return f0 + t * (f1 - f0)
        return self._cum[-1]

    def frac_to_ordinal(self, frac: float) -> int:
        """Inverse of ``ordinal_to_frac`` for hover / crosshair date hints."""
        if not self._knots:
            return 0
        frac = max(0.0, min(1.0, frac))
        cum = self._cum
        knots = self._knots
        i = bisect.bisect_right(cum, frac) - 1
        i = max(0, min(i, len(cum) - 2))
        f0, f1 = cum[i], cum[i + 1]
        lo, hi = knots[i], knots[i + 1]
        denom = f1 - f0
        if denom <= 1e-15:
            return int(hi)
        t = (frac - f0) / denom
        return int(round(lo + t * (hi - lo)))


def _build_gap_compressed_time_layout(
    omin: int,
    omax: int,
    bin_center_ordinals: List[int],
    max_segment_calendar_days: int,
) -> Optional[GapCompressedTimeLayout]:
    """Layout where each segment's horizontal weight is capped (compresses long gaps with no bins).

    Knots span from ``min(omin, first_bin)`` to ``max(omax, last_bin)`` so large calendar gaps
    between bins are real segments (not lost to axis-only clipping). Callers map ``[omin, omax]``
    to the plot width via :func:`_ordinal_to_chart_x` (renormalized fractions).
    """
    if omax <= omin or max_segment_calendar_days < 1:
        return None
    uniq = sorted({int(c) for c in bin_center_ordinals})
    if len(uniq) < 2:
        return None
    k0 = min(omin, uniq[0])
    kn = max(omax, uniq[-1])
    if kn <= k0:
        return None
    knots: List[int] = [k0]
    for c in uniq:
        if c <= k0:
            continue
        if c >= kn:
            break
        if c > knots[-1]:
            knots.append(c)
    if kn > knots[-1]:
        knots.append(kn)
    fixed: List[int] = [knots[0]]
    for k in knots[1:]:
        if k > fixed[-1]:
            fixed.append(k)
    knots = fixed
    if len(knots) < 2:
        return None
    weights: List[float] = []
    compressed_bounds: set[int] = set()
    for i in range(len(knots) - 1):
        d = knots[i + 1] - knots[i]
        weights.append(max(1.0, float(min(d, max_segment_calendar_days))))
        if d > max_segment_calendar_days:
            compressed_bounds.add(int(knots[i]))
            compressed_bounds.add(int(knots[i + 1]))
    total = sum(weights)
    if total <= 0:
        return None
    cum: List[float] = [0.0]
    for w in weights:
        cum.append(cum[-1] + w / total)
    cum[-1] = 1.0
    return GapCompressedTimeLayout(knots, cum, frozenset(compressed_bounds))


def _ordinal_to_chart_x(
    o: int,
    left: float,
    graph_width: float,
    omin: int,
    omax: int,
    layout: Optional[GapCompressedTimeLayout],
) -> float:
    if layout is not None and omax > omin:
        o = max(omin, min(omax, o))
        f = layout.ordinal_to_frac(o)
        f0 = layout.ordinal_to_frac(omin)
        f1 = layout.ordinal_to_frac(omax)
        span_f = f1 - f0
        if span_f <= 1e-15:
            return _accuracy_over_time_ordinal_to_x(o, left, graph_width, omin, omax)
        return left + (f - f0) / span_f * graph_width
    return _accuracy_over_time_ordinal_to_x(o, left, graph_width, omin, omax)


def _paint_gap_compressed_span_markers(
    painter: QPainter,
    layout: GapCompressedTimeLayout,
    left: float,
    top: float,
    bottom: float,
    graph_width: float,
    omin: int,
    omax: int,
    color: QColor,
    line_width: int,
) -> None:
    """Dashed verticals at knot dates bounding calendar segments that were width-capped."""
    bounds = layout.compressed_span_boundary_ordinals
    if not bounds:
        return
    pen = QPen(color, max(1, line_width))
    pen.setStyle(Qt.PenStyle.DashLine)
    pen.setCapStyle(Qt.PenCapStyle.FlatCap)
    painter.setPen(pen)
    for o_ord in sorted(bounds):
        x = _ordinal_to_chart_x(o_ord, left, graph_width, omin, omax, layout)
        xi = int(round(x))
        painter.drawLine(xi, int(top), xi, int(bottom))


def _chart_x_from_bin_labels(
    lab0: str,
    lab1: str,
    time_pct: float,
    left: float,
    graph_width: float,
    omin: int,
    omax: int,
    time_axis_layout: Optional[GapCompressedTimeLayout] = None,
) -> float:
    """Place a bin on the X axis using calendar position (optionally gap-compressed)."""
    oc = _bin_ordinal_center_from_iso(lab0, lab1)
    if oc is not None and omax > omin:
        oc = max(omin, min(omax, oc))
        return _ordinal_to_chart_x(oc, left, graph_width, omin, omax, time_axis_layout)
    return left + (time_pct / 100.0 * graph_width)


def _accuracy_series_sort_key(row: Tuple[float, float, float, float, int, str, str]) -> Tuple[int, float]:
    oc = _bin_ordinal_center_from_iso(row[5], row[6])
    if oc is not None:
        return (0, float(oc))
    return (1, row[0])


def _mq_bin_sort_key(row: Tuple[float, int, str, str, Tuple[float, ...]]) -> Tuple[int, float]:
    oc = _bin_ordinal_center_from_iso(row[2], row[3])
    if oc is not None:
        return (0, float(oc))
    return (1, row[0])


_BIN_DATA_MARKER_ALPHA = 130
_BIN_DATA_MARKER_LINE_WIDTH = 1


def _draw_bin_data_x_marker(painter: QPainter, cx: float, cy: float, arm: float, pen: QPen) -> None:
    """Draw a light X at (cx, cy); ``arm`` is half-extent along diagonals (hue/style from ``pen``)."""
    c = QColor(pen.color())
    c.setAlpha(_BIN_DATA_MARKER_ALPHA)
    subtle = QPen(c, _BIN_DATA_MARKER_LINE_WIDTH)
    subtle.setStyle(Qt.PenStyle.SolidLine)
    subtle.setCapStyle(Qt.PenCapStyle.FlatCap)
    painter.setPen(subtle)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    xi, yi = int(round(cx)), int(round(cy))
    a = int(max(2, round(arm * 0.88)))
    painter.drawLine(xi - a, yi - a, xi + a, yi + a)
    painter.drawLine(xi - a, yi + a, xi + a, yi - a)

