"""Player Statistics view for detail panel."""

import bisect
import math
from datetime import date, timedelta

from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QScrollArea, QFrame,
    QGridLayout, QSizePolicy, QComboBox, QPushButton, QApplication,
    QGraphicsOpacityEffect, QMenu, QTreeWidget, QTreeWidgetItem, QToolButton, QToolTip,
    QSlider,
    QCheckBox,
)
from PyQt6.QtCore import (
    Qt,
    QRect,
    QRectF,
    QEvent,
    QPropertyAnimation,
    QEasingCurve,
    QParallelAnimationGroup,
    QAbstractAnimation,
    QTimer,
    QSize,
    QPoint,
    QPointF,
    QVariantAnimation,
    pyqtSignal,
)
from PyQt6.QtGui import (
    QPainter,
    QPainterPath,
    QColor,
    QPen,
    QFont,
    QBrush,
    QFontMetrics,
    QContextMenuEvent,
    QMouseEvent,
    QResizeEvent,
    QAction,
)
from app.controllers.regex_editor_controller import RegexEditorController
from app.services.database_search_service import DatabaseSearchService
from app.utils.themed_icon import (
    themed_icon_from_svg,
    SVG_REGEX,
    SVG_ZOOM_IN,
    SVG_ZOOM_OUT,
    SVG_MENU_INFO,
)
from app.services.opening_encyclopedia_service import OpeningEncyclopediaService
from app.views.dialogs.opening_encyclopedia_dialog import OpeningEncyclopediaDialog
from app.views.widgets.caret_hover_tips import CaretHoverTips
from app.views.dialogs.regex_editor_dialog import edit_regex
from app.views.style.line_edit import generate_line_edit_stylesheet
from app.views.widgets.regex_syntax import RegexPatternLine, regex_token_colors
from app.utils.player_stats_chart_axis import accuracy_axis_fraction, time_pressure_y_axis
from app.views.detail_summary_view import PieChartWidget
from typing import Callable, Dict, Any, Optional, List, Sequence, Tuple, TYPE_CHECKING
from app.models.database_model import DatabaseModel

from app.models.game_model import GameModel
from app.controllers.game_controller import GameController
from app.utils.font_utils import resolve_font_family, scale_font_size
from app.services.player_stats_service import merged_player_stats_time_series_chart_cfg
from app.views.widgets.hover_detail_popup import HoverDetailPopup, HoverDetailTip


class _OpeningGamesLink(QLabel):
    """Clickable game count that opens the matching games in Search Results."""

    clicked = pyqtSignal()

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()
        super().mousePressEvent(event)
from app.views.widgets.kpi_explain_popup import (
    HoverableKpiValueLabel,
    KpiExplainPopup,
    build_kpi_tip,
)

if TYPE_CHECKING:
    from app.controllers.player_stats_controller import PlayerStatsController
    from app.views.widgets.accuracy_distribution_chart_widget import (
        AccuracyDistributionChartWidget,
    )
    from app.views.widgets.player_activity_heatmap_widget import PlayerActivityHeatmapWidget
    from app.views.menus.player_stats_accuracy_distribution_menu import (
        PlayerStatsAccuracyDistributionMenuController,
    )
    from app.views.menus.player_stats_activity_heatmap_menu import (
        PlayerStatsActivityHeatmapMenuController,
    )
    from app.views.menus.player_stats_time_series_menu import PlayerStatsTimeSeriesMenuController
    from app.controllers.database_controller import DatabaseController
    from app.services.player_stats_service import AggregatedPlayerStats
    from app.services.error_pattern_service import ErrorPattern


# Section id -> menu label (Player Stats menu). Order is the default display order.
PLAYER_STATS_MENU_SECTIONS: List[Tuple[str, str]] = [
    ("overview", "Overview"),
    ("activity_heatmap", "Activity heatmap"),
    ("accuracy_distribution", "Accuracy distribution"),
    ("move_accuracy", "Move accuracy"),
    ("performance_by_phase", "Performance by phase"),
    ("accuracy_vs_progress", "Avg. accuracy over game duration"),
    ("clock_habits", "Clock habits"),
    ("time_pressure", "Accuracy under time pressure"),
    ("accuracy_vs_clock", "Accuracy over remaining clock"),
    ("accuracy_progression", "Accuracy progression"),
    ("move_quality_progression", "Move quality progression"),
    ("acpl_phase_progression", "ACPL progression by phase"),
    ("openings", "Openings"),
    ("opening_tree", "Opening tree"),
    ("endgame_tree", "Endgame tree"),
    ("games_by_performance", "Games by performance"),
    ("significant_moves", "Significant moves"),
    ("repeated_position_errors", "Repeated position errors"),
    ("error_patterns", "Error patterns"),
]

# TEMPORARY: horizontal scrollbar / min-width diagnosis. Set False to silence stderr output.
_DEBUG_PLAYER_STATS_HORIZONTAL_SCROLL = False


def _configure_player_stats_trend_subcaption_label(label: QLabel) -> None:
    """Word-wrapped QLabels often report a huge minimum width; that widens QScrollArea content so the
    viewport shows only the left slice of the chart while polylines use the full widget width — calendar
    ticks line up with the left edge but the series appears shifted right. Ignored horizontal policy
    lets the label take the viewport width and wrap instead."""
    label.setWordWrap(True)
    label.setMinimumWidth(0)
    label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Maximum)


def _player_stats_section_title_label(title: str, header_font: QFont, header_text_color: QColor) -> QLabel:
    """Bold section header matching ``_add_player_stats_section`` (short line; no Ignored width policy)."""
    h = QLabel(title)
    h.setFont(header_font)
    h.setStyleSheet(
        f"color: rgb({header_text_color.red()}, {header_text_color.green()}, {header_text_color.blue()}); border: none;"
    )
    h.setMinimumWidth(0)
    h.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
    return h


def _qcolor_from_rgb(value: Any, fallback: QColor) -> QColor:
    """Build a QColor from a config RGB list; return ``fallback`` if the value is unusable."""
    if isinstance(value, (list, tuple)) and len(value) >= 3:
        try:
            return QColor(int(value[0]), int(value[1]), int(value[2]))
        except (TypeError, ValueError):
            pass
    return QColor(fallback)


PHASE_BAR_PHASE_ORDER: Tuple[str, ...] = ("Opening", "Middlegame", "Endgame")


class PhaseBarChartWidget(QWidget):
    """Horizontal bar chart for phase accuracy; hover shows animated opponent comparison overlay."""

    def __init__(
        self,
        config: Dict[str, Any],
        text_color: QColor,
        label_font: QFont,
        value_font: QFont,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.config = config
        self.text_color = text_color
        self.label_font = label_font
        self.value_font = value_font

        ui_config = config.get("ui", {})
        panel_config = ui_config.get("panels", {}).get("detail", {})
        player_stats_config = panel_config.get("player_stats", {})
        colors_config = player_stats_config.get("colors", {})
        pbc = player_stats_config.get("phase_bar_chart", {})

        self.phase_colors = {
            "Opening": QColor(*colors_config.get("phase_opening_color", [100, 150, 255])),
            "Middlegame": QColor(*colors_config.get("phase_middlegame_color", [150, 255, 100])),
            "Endgame": QColor(*colors_config.get("phase_endgame_color", [255, 200, 100])),
        }

        self.bar_height = int(pbc.get("bar_height", 30))
        self.bar_spacing = int(pbc.get("bar_spacing", 10))
        self.bar_padding = int(pbc.get("bar_padding", 10))
        self.label_width = int(pbc.get("label_width", 100))
        self.value_width = int(pbc.get("value_width", 60))
        self.min_chart_width = int(pbc.get("min_chart_width", 200))
        self.bar_border_radius = int(pbc.get("bar_border_radius", 3))
        self.bar_pen_width = int(pbc.get("bar_pen_width", 1))
        self.bar_value_spacing = int(pbc.get("bar_value_spacing", 5))

        self._show_opp_hover = bool(pbc.get("show_opponent_hover_overlay", True))
        self._hover_anim_ms = int(pbc.get("hover_overlay_animation_ms", 150))
        self._hover_anim_ms = max(0, min(600, self._hover_anim_ms))
        self._player_label = str(pbc.get("player_legend_label", "Player"))
        self._opponent_label = str(pbc.get("opponent_legend_label", "Opponents"))
        self._opp_overlay_alpha = float(pbc.get("opponent_overlay_alpha", 0.55))
        self._opp_overlay_alpha = max(0.15, min(1.0, self._opp_overlay_alpha))
        self._opp_value_factor = float(pbc.get("opponent_overlay_value_factor", 0.58))
        self._opp_value_factor = max(0.2, min(1.0, self._opp_value_factor))
        self._opp_darken = int(pbc.get("opponent_overlay_darken", 135))
        self._opp_darken = max(100, min(250, self._opp_darken))
        self._min_width_for_hover = int(pbc.get("min_width_for_hover_overlay", 180))

        self.data: Dict[str, float] = {}
        self._opponent_data: Optional[Dict[str, float]] = None

        self._hover_phase: Optional[str] = None
        self._opp_paint_phase: Optional[str] = None
        self._hover_opp_acc_anim: float = 0.0
        self._ring_span_anim = QVariantAnimation(self)
        self._ring_span_anim.setDuration(self._hover_anim_ms)
        self._ring_span_anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._ring_span_anim.valueChanged.connect(self._on_opp_bar_anim_value)
        self._ring_span_anim.finished.connect(self._on_opp_bar_anim_finished)

        n = len(PHASE_BAR_PHASE_ORDER)
        min_height = self.bar_padding + (self.bar_height * n) + (self.bar_spacing * max(0, n - 1))
        self.setMinimumHeight(min_height)
        self.setMinimumWidth(0)
        self.setMouseTracking(False)
        self._sync_mouse_tracking()

    def _on_opp_bar_anim_value(self, value: object) -> None:
        try:
            self._hover_opp_acc_anim = float(value)
        except (TypeError, ValueError):
            self._hover_opp_acc_anim = 0.0
        self.update()

    def _on_opp_bar_anim_finished(self) -> None:
        try:
            end = float(self._ring_span_anim.endValue())
        except (TypeError, ValueError):
            end = 0.0
        if end <= 0.001:
            self._opp_paint_phase = None
        self.update()

    def _interaction_active(self) -> bool:
        return self._show_opp_hover and self._opponent_data is not None

    def _sync_mouse_tracking(self) -> None:
        self.setMouseTracking(self._interaction_active())

    def set_data(self, data: Dict[str, float]) -> None:
        self.data = dict(data)
        self.update()

    def set_opponent_data(self, data: Optional[Dict[str, float]]) -> None:
        if data:
            self._opponent_data = {k: float(v) for k, v in data.items()}
        else:
            self._opponent_data = None
        self._sync_mouse_tracking()
        self.update()

    def _opponent_target_accuracy(self, phase: str) -> float:
        if not self._opponent_data:
            return 0.0
        return max(0.0, min(100.0, float(self._opponent_data.get(phase, 0.0))))

    def _opp_overlay_color(self, phase: str) -> QColor:
        base = self.phase_colors.get(phase, self.text_color)
        c = QColor(base)
        h, s, v, _a = c.getHsv()
        v = int(v * self._opp_value_factor)
        c.setHsv(h, s, min(255, max(25, v)))
        c = c.darker(self._opp_darken)
        c.setAlpha(int(round(255 * self._opp_overlay_alpha)))
        return c

    def _layout_rows(self, width: int) -> Tuple[float, List[Dict[str, Any]]]:
        available_width = float(width - self.label_width - self.value_width - (self.bar_padding * 2))
        bar_x = float(self.bar_padding + self.label_width)
        rows: List[Dict[str, Any]] = []
        y_pos = float(self.bar_padding)
        for phase in PHASE_BAR_PHASE_ORDER:
            if phase not in self.data:
                continue
            rows.append(
                {
                    "phase": phase,
                    "y": y_pos,
                    "bar_x": bar_x,
                    "accuracy": float(self.data[phase]),
                }
            )
            y_pos += self.bar_height + self.bar_spacing
        return max(0.0, available_width), rows

    def _phase_at_point(self, px: float, py: float) -> Optional[str]:
        if not self._interaction_active() or self.width() < self._min_width_for_hover:
            return None
        aw, rows = self._layout_rows(self.width())
        if aw <= 0:
            return None
        for row in rows:
            y0 = row["y"]
            if y0 <= py <= y0 + self.bar_height and self.bar_padding <= px < self.width() - self.bar_padding:
                return str(row["phase"])
        return None

    def _hover_tooltip_text(self, phase: str) -> str:
        pa = float(self.data.get(phase, 0.0))
        oa = self._opponent_target_accuracy(phase)
        return f"{phase}\n{self._player_label}: {pa:.1f}%\n{self._opponent_label}: {oa:.1f}%"

    def _start_opp_bar_anim(self, target_acc: float) -> None:
        t = max(0.0, min(100.0, float(target_acc)))
        if self._hover_anim_ms <= 0:
            self._hover_opp_acc_anim = t
            if t <= 0.001:
                self._opp_paint_phase = None
            self.update()
            return
        self._ring_span_anim.stop()
        self._ring_span_anim.setStartValue(self._hover_opp_acc_anim)
        self._ring_span_anim.setEndValue(t)
        self._ring_span_anim.start()

    def _update_hover_from_pos(self, px: float, py: float) -> None:
        if not self._interaction_active() or self.width() < self._min_width_for_hover:
            self.setToolTip("")
            if self._hover_phase is not None:
                self._hover_phase = None
                self._start_opp_bar_anim(0.0)
            return
        ph = self._phase_at_point(px, py)
        if ph != self._hover_phase:
            self._hover_phase = ph
            if ph:
                self._opp_paint_phase = ph
                self.setToolTip(self._hover_tooltip_text(ph))
                self._start_opp_bar_anim(self._opponent_target_accuracy(ph))
            else:
                self.setToolTip("")
                self._start_opp_bar_anim(0.0)
        elif ph:
            self.setToolTip(self._hover_tooltip_text(ph))

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self._interaction_active():
            self._update_hover_from_pos(event.position().x(), event.position().y())
        super().mouseMoveEvent(event)

    def leaveEvent(self, event: QEvent) -> None:
        self._hover_phase = None
        self._start_opp_bar_anim(0.0)
        self.setToolTip("")
        super().leaveEvent(event)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        width = self.width()
        height = self.height()

        if not self.data:
            painter.setPen(self.text_color)
            painter.setFont(self.label_font)
            painter.drawText(QRectF(0, 0, width, height), Qt.AlignmentFlag.AlignCenter, "No data")
            return

        max_accuracy = 100.0
        available_width, rows = self._layout_rows(width)
        if available_width <= 0:
            return

        for row in rows:
            phase = str(row["phase"])
            y_pos = row["y"]
            accuracy = row["accuracy"]
            bar_x = row["bar_x"]

            painter.setPen(self.text_color)
            painter.setFont(self.label_font)
            label_rect = QRectF(self.bar_padding, y_pos, self.label_width, self.bar_height)
            painter.drawText(
                label_rect,
                int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
                phase,
            )

            bar_w = (accuracy / max_accuracy) * available_width if max_accuracy > 0 else 0.0
            bar_rect = QRectF(bar_x, y_pos, bar_w, self.bar_height)
            color = self.phase_colors.get(phase, self.text_color)
            painter.setBrush(QBrush(color))
            painter.setPen(QPen(color, self.bar_pen_width))
            painter.drawRoundedRect(bar_rect, self.bar_border_radius, self.bar_border_radius)

            if (
                self._interaction_active()
                and self._opp_paint_phase == phase
                and self._hover_opp_acc_anim > 0.05
                and width >= self._min_width_for_hover
            ):
                ow = (self._hover_opp_acc_anim / max_accuracy) * available_width
                if ow > 0.5:
                    opp_rect = QRectF(bar_x, y_pos, ow, self.bar_height)
                    oc = self._opp_overlay_color(phase)
                    painter.setBrush(QBrush(oc))
                    painter.setPen(QPen(oc, self.bar_pen_width))
                    painter.drawRoundedRect(opp_rect, self.bar_border_radius, self.bar_border_radius)

            painter.setPen(self.text_color)
            painter.setFont(self.value_font)
            value_rect = QRectF(
                bar_x + available_width + self.bar_value_spacing,
                y_pos,
                self.value_width,
                self.bar_height,
            )
            painter.drawText(
                value_rect,
                int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
                f"{accuracy:.1f}%",
            )


class TimePressureChartWidget(QWidget):
    """Grouped bar chart of player and opponent accuracy across remaining-clock bands."""

    def __init__(self, config: Dict[str, Any], parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.config = config
        chart_config = config["ui"]["panels"]["detail"]["player_stats"]["time_pressure_chart"]
        self._height = int(chart_config["height"])
        self.background_color = QColor(*chart_config["background_color"])
        self.grid_color = QColor(*chart_config["grid_color"])
        self.axis_color = QColor(*chart_config["axis_color"])
        self.text_color = QColor(*chart_config["text_color"])
        self.player_bar_color = QColor(*chart_config["player_bar_color"])
        self.opponent_bar_color = QColor(*chart_config["opponent_bar_color"])
        self.padding = chart_config["padding"]
        self.font_family = resolve_font_family(chart_config["font_family"])
        self.font_size = int(scale_font_size(chart_config["font_size"]))
        self.min_font_size = int(scale_font_size(chart_config["min_font_size"]))
        self.font_size_calculation_divisor = chart_config["font_size_calculation_divisor"]
        self.y_axis_label_spacing = chart_config["y_axis_label_spacing"]
        self.x_axis_label_spacing = chart_config["x_axis_label_spacing"]
        self._bar_corner_radius = float(chart_config["bar_corner_radius"])
        self._group_gap_ratio = float(chart_config["group_gap_ratio"])
        self._bar_pair_gap_ratio = float(chart_config["bar_pair_gap_ratio"])
        self._legend_swatch = float(chart_config["legend_swatch"])
        self._legend_gap = float(chart_config["legend_gap"])
        self._hover_dim_alpha = int(chart_config["hover_dim_alpha"])
        self._y_max = float(chart_config["y_max"])
        self._y_axis_buffer = float(chart_config["y_axis_buffer"])
        self._y_tick_count = int(chart_config["y_tick_count"])
        self._empty_text = str(chart_config["empty_text"])
        self._player_legend_label = str(chart_config["player_legend_label"])
        self._opponent_legend_label = str(chart_config["opponent_legend_label"])
        self._bands: List[Any] = []
        self._hover_index: Optional[int] = None
        self._hover_popup: Optional[HoverDetailPopup] = None
        self._pending_hover_index: Optional[int] = None
        self._hover_timer = QTimer(self)
        self._hover_timer.setSingleShot(True)
        self._hover_timer.timeout.connect(self._show_pending_hover_popup)
        self.setFixedHeight(self._height)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setMouseTracking(True)

    def set_bands(self, bands: Sequence[Any]) -> None:
        self._bands = list(bands)
        self._hover_index = None
        self.hide_hover_popup()
        self.update()

    def _y_axis(self) -> Tuple[float, float, List[float]]:
        return time_pressure_y_axis(
            self._bands,
            y_max=self._y_max,
            buffer=self._y_axis_buffer,
            tick_count=self._y_tick_count,
        )

    def _bar_height(self, accuracy: float, plot_height: float, y_min: float, y_max: float) -> float:
        return accuracy_axis_fraction(accuracy, y_min, y_max) * plot_height

    def _legend_band_height(self, metrics: QFontMetrics) -> float:
        return (metrics.height() * 2) + (self._legend_gap * 3)

    def _plot_rect(self, legend_band: float = 0.0) -> Tuple[float, float, float, float]:
        left = float(self.padding[0])
        top = float(self.padding[1]) + legend_band
        right = float(self.width() - self.padding[2])
        bottom = float(self.height() - self.padding[3])
        return left, top, right, bottom

    def _band_index_at(self, x: float) -> Optional[int]:
        layout = self._bar_layout()
        if layout is None:
            return None
        left, _top, right, _bottom, _plot_width, _plot_height, group_width, *_rest = layout
        if x < left or x > right or group_width <= 0:
            return None
        index = int((x - left) / group_width)
        if 0 <= index < len(self._bands):
            return index
        return None

    def _format_metric(self, value: Optional[float], suffix: str) -> str:
        missing = str(self.config["clock_time"]["missing_value"])
        if value is None:
            return missing
        return f"{value:.1f}{suffix}"

    def _hover_tip(self, band: Any) -> HoverDetailTip:
        labels = self.config["ui"]["panels"]["detail"]["player_stats"]["clock_stats"]["labels"]
        return HoverDetailTip(
            title=str(band.label),
            details=(
                (self._player_legend_label, self._format_metric(band.accuracy, "%")),
                (self._opponent_legend_label, self._format_metric(band.opponent_accuracy, "%")),
                (str(labels["moves"]), str(band.moves)),
                (str(labels["average_cpl"]), self._format_metric(band.average_cpl, "")),
                (str(labels["blunder_rate"]), self._format_metric(band.blunder_rate, "%")),
            ),
        )

    def _ensure_hover_popup(self) -> HoverDetailPopup:
        popup = self._hover_popup
        if popup is None:
            popup = HoverDetailPopup(self.config, self)
            self._hover_popup = popup
        return popup

    def hide_hover_popup(self) -> None:
        self._hover_timer.stop()
        self._pending_hover_index = None
        popup = self._hover_popup
        if popup is not None:
            popup.hide_for(self)

    def _show_pending_hover_popup(self) -> None:
        index = self._pending_hover_index
        if index is None or index != self._hover_index or not self.underMouse():
            return
        self._present_hover_popup(index)

    def _present_hover_popup(self, index: int) -> None:
        if index < 0 or index >= len(self._bands):
            return
        anchor = self._band_anchor_rect(index)
        if anchor.isEmpty():
            return
        top_left = self.mapToGlobal(anchor.topLeft())
        self._ensure_hover_popup().present_at(
            QRect(top_left, anchor.size()),
            self._hover_tip(self._bands[index]),
            owner=self,
        )

    def _band_anchor_rect(self, index: int) -> QRect:
        layout = self._bar_layout()
        if layout is None or index < 0 or index >= len(self._bands):
            return QRect()
        left, top, _right, bottom, _plot_width, plot_height, group_width, group_gap, usable, _pair_gap, _bar_width = layout
        band = self._bands[index]
        y_min, y_max, _ticks = self._y_axis()
        group_left = left + index * group_width + group_gap / 2.0
        tops = []
        for accuracy in (band.accuracy, band.opponent_accuracy):
            if accuracy is None:
                continue
            height = self._bar_height(float(accuracy), plot_height, y_min, y_max)
            tops.append(bottom - height)
        anchor_top = min(tops) if tops else top
        return QRect(
            int(round(group_left)),
            int(round(anchor_top)),
            max(1, int(round(usable))),
            max(1, int(round(bottom - anchor_top))),
        )

    def _bar_layout(
        self,
    ) -> Optional[Tuple[float, float, float, float, float, float, float, float, float, float, float]]:
        if not self._bands:
            return None
        metrics = QFontMetrics(QFont(self.font_family, self.font_size))
        left, top, right, bottom = self._plot_rect(self._legend_band_height(metrics))
        plot_width = right - left
        plot_height = bottom - top
        if plot_width <= 0 or plot_height <= 0:
            return None
        group_width = plot_width / len(self._bands)
        group_gap = group_width * self._group_gap_ratio
        usable = max(0.0, group_width - group_gap)
        pair_gap = usable * self._bar_pair_gap_ratio
        bar_width = max(0.0, (usable - pair_gap) / 2.0)
        return left, top, right, bottom, plot_width, plot_height, group_width, group_gap, usable, pair_gap, bar_width

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        super().mouseMoveEvent(event)
        index = self._band_index_at(event.position().x())
        changed = index != self._hover_index
        self._hover_index = index
        if index is None:
            self.hide_hover_popup()
        elif changed:
            popup = self._hover_popup
            if popup is not None and popup.owns(self):
                self._hover_timer.stop()
                self._pending_hover_index = None
                self._present_hover_popup(index)
            else:
                self._pending_hover_index = index
                delay = self._ensure_hover_popup().hover_delay_ms
                if delay <= 0:
                    self._show_pending_hover_popup()
                else:
                    self._hover_timer.start(delay)
        if changed:
            self.update()

    def leaveEvent(self, event: QEvent) -> None:
        self._hover_index = None
        self.hide_hover_popup()
        self.update()
        super().leaveEvent(event)

    def hideEvent(self, event: QEvent) -> None:
        self.hide_hover_popup()
        super().hideEvent(event)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.fillRect(self.rect(), self.background_color)
        if not self._bands:
            painter.setPen(self.text_color)
            painter.setFont(QFont(self.font_family, self.font_size))
            painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, self._empty_text)
            return

        layout = self._bar_layout()
        if layout is None:
            return
        left, top, right, bottom, plot_width, plot_height, group_width, group_gap, usable, pair_gap, bar_width = layout
        adaptive = max(
            self.min_font_size,
            min(self.font_size, int(plot_height / self.font_size_calculation_divisor)),
        )
        font = QFont(self.font_family, adaptive)
        painter.setFont(font)
        metrics = QFontMetrics(font)

        y_min, y_max, y_ticks = self._y_axis()
        painter.setPen(QPen(self.grid_color, 1))
        for tick in y_ticks:
            y = bottom - accuracy_axis_fraction(tick, y_min, y_max) * plot_height
            painter.drawLine(int(left), int(y), int(right), int(y))
            label = f"{tick:.0f}%"
            painter.setPen(self.text_color)
            painter.drawText(
                int(left - metrics.horizontalAdvance(label) - self.y_axis_label_spacing),
                int(y + metrics.height() / 2),
                label,
            )
            painter.setPen(QPen(self.grid_color, 1))

        painter.setPen(self.axis_color)
        painter.drawLine(int(left), int(top), int(left), int(bottom))
        painter.drawLine(int(left), int(bottom), int(right), int(bottom))

        for index, band in enumerate(self._bands):
            group_left = left + index * group_width + group_gap / 2.0
            player_x = group_left
            opponent_x = group_left + bar_width + pair_gap
            dimmed = self._hover_index is not None and self._hover_index != index
            player_color = QColor(self.player_bar_color)
            opponent_color = QColor(self.opponent_bar_color)
            label_color = QColor(self.text_color)
            if dimmed:
                player_color.setAlpha(self._hover_dim_alpha)
                opponent_color.setAlpha(self._hover_dim_alpha)
                label_color.setAlpha(self._hover_dim_alpha)
            self._draw_bar(painter, player_x, bar_width, band.accuracy, bottom, plot_height, player_color, y_min, y_max)
            self._draw_bar(
                painter,
                opponent_x,
                bar_width,
                band.opponent_accuracy,
                bottom,
                plot_height,
                opponent_color,
                y_min,
                y_max,
            )
            painter.setPen(label_color)
            label = str(band.label)
            label_width = metrics.horizontalAdvance(label)
            painter.drawText(
                int(group_left + usable / 2.0 - label_width / 2.0),
                int(bottom + metrics.height() + self.x_axis_label_spacing),
                label,
            )

        legend_right = right
        legend_y = float(self.padding[1])
        self._draw_legend_item(painter, legend_right, legend_y, self.player_bar_color, self._player_legend_label, metrics)
        self._draw_legend_item(
            painter,
            legend_right,
            legend_y + metrics.height() + self._legend_gap,
            self.opponent_bar_color,
            self._opponent_legend_label,
            metrics,
        )

    def _draw_bar(
        self,
        painter: QPainter,
        x: float,
        width: float,
        accuracy: Optional[float],
        bottom: float,
        plot_height: float,
        color: QColor,
        y_min: float,
        y_max: float,
    ) -> None:
        if accuracy is None or width <= 0:
            return
        height = self._bar_height(float(accuracy), plot_height, y_min, y_max)
        rect = QRectF(x, bottom - height, width, height)
        painter.setPen(QPen(color, 1))
        painter.setBrush(QBrush(color))
        painter.drawRoundedRect(rect, self._bar_corner_radius, self._bar_corner_radius)

    def _draw_legend_item(
        self,
        painter: QPainter,
        right: float,
        y: float,
        color: QColor,
        label: str,
        metrics: QFontMetrics,
    ) -> None:
        label_width = metrics.horizontalAdvance(label)
        x = right - label_width - self._legend_swatch - self._legend_gap
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QBrush(color))
        painter.drawRect(QRectF(x, y, self._legend_swatch, self._legend_swatch))
        painter.setPen(self.text_color)
        painter.drawText(int(x + self._legend_swatch + self._legend_gap), int(y + metrics.ascent()), label)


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


class NoWheelSlider(QSlider):
    """Slider that ignores mouse wheel so the outer scroll area handles scrolling."""

    def wheelEvent(self, event) -> None:
        event.ignore()


class NoWheelTreeWidget(QTreeWidget):
    """Tree widget that ignores mouse wheel events so the outer scroll area handles scrolling,
    and uses double-click only for custom handlers (no auto expand/collapse)."""

    def wheelEvent(self, event) -> None:
        event.ignore()

    def mouseDoubleClickEvent(self, event) -> None:
        # Emit itemDoubleClicked without the default expand/collapse behavior.
        item = self.itemAt(event.position().toPoint())
        if item is not None:
            # Use column 0 by default; handlers can ignore the column if not needed.
            self.itemDoubleClicked.emit(item, 0)
        event.accept()


class OpeningTreeItem(QTreeWidgetItem):
    """Tree item with numeric-aware sorting for opening tree columns."""

    def __lt__(self, other: "QTreeWidgetItem") -> bool:  # type: ignore[override]
        tree = self.treeWidget()
        if not tree:
            return super().__lt__(other)
        column = tree.sortColumn()

        # Numeric columns:
        # 1 = Total, 2 = White, 3 = Black,
        # 4 = Game accuracy (%), 5 = Opening-phase accuracy (%)
        if column in (1, 2, 3, 4, 5):
            try:
                left_val = self.data(column, Qt.ItemDataRole.UserRole)
                right_val = other.data(column, Qt.ItemDataRole.UserRole)
                if left_val is not None and right_val is not None:
                    return float(left_val) < float(right_val)
            except Exception:
                pass

        # Fallback to default string-based comparison
        return super().__lt__(other)


class EndgameTreeItem(QTreeWidgetItem):
    """Tree item with numeric-aware sorting for endgame tree.

    Numeric columns:
      1 = Total
      2 = White
      3 = Black
      4 = Game accuracy (%)
      5 = Endgame-phase accuracy (%)
    """

    def __lt__(self, other: "QTreeWidgetItem") -> bool:  # type: ignore[override]
        tree = self.treeWidget()
        if not tree:
            return super().__lt__(other)
        column = tree.sortColumn()
        if column in (1, 2, 3, 4, 5):
            try:
                left_val = self.data(column, Qt.ItemDataRole.UserRole)
                right_val = other.data(column, Qt.ItemDataRole.UserRole)
                if left_val is not None and right_val is not None:
                    return float(left_val) < float(right_val)
            except Exception:
                pass
        return super().__lt__(other)


class DetailPlayerStatsView(QWidget):
    """Player statistics view displaying aggregated player performance."""
    
    def __init__(self, config: Dict[str, Any],
                 database_controller: Optional["DatabaseController"] = None,
                 game_model: Optional[GameModel] = None,
                 game_controller: Optional[GameController] = None,
                 stats_controller: Optional["PlayerStatsController"] = None,
                 database_panel = None) -> None:
        """Initialize the player stats view.
        
        Args:
            config: Configuration dictionary.
            database_controller: Optional DatabaseController for accessing databases.
            game_model: Optional GameModel instance to observe.
            game_controller: Optional GameController for navigation.
            stats_controller: Optional PlayerStatsController for providing statistics data.
            database_panel: Optional DatabasePanel instance for highlighting games.
        """
        super().__init__()
        self.config = config
        self._database_controller = database_controller
        self._game_model: Optional[GameModel] = None
        self._game_controller = game_controller
        self._stats_controller: Optional["PlayerStatsController"] = None
        self._database_panel = database_panel  # For highlighting games in database panel
        self._on_open_pattern_games_in_search_results: Optional[Callable[["ErrorPattern"], None]] = None
        self._on_open_activity_heatmap_day_in_search_results: Optional[Callable[[int], None]] = None
        self._on_open_best_games_in_search_results: Optional[Callable[[], None]] = None
        self._on_open_worst_games_in_search_results: Optional[Callable[[], None]] = None
        self._on_open_brilliant_moves_in_search_results: Optional[Callable[[], None]] = None
        self._on_open_misses_in_search_results: Optional[Callable[[], None]] = None
        self._on_open_blunders_in_search_results: Optional[Callable[[], None]] = None
        self._on_open_pressure_blunders_in_search_results: Optional[Callable[[], None]] = None

        self.current_stats: Optional["AggregatedPlayerStats"] = None
        self.current_patterns: List["ErrorPattern"] = []
        self.current_repeated_position_patterns: List["ErrorPattern"] = []
        
        # Get player stats config
        ui_config = self.config.get('ui', {})
        panel_config = ui_config.get('panels', {}).get('detail', {})
        self.player_stats_config = panel_config.get('player_stats', {})
        self.placeholder_text_no_player = self.player_stats_config.get(
            'placeholder_text_no_player',
            'Select a player to view statistics'
        )
        self.placeholder_text_no_analyzed = self.player_stats_config.get(
            'placeholder_text_no_analyzed',
            'No analyzed games found for this player'
        )
        self.placeholder_text_no_source = self.player_stats_config.get(
            'placeholder_text_no_source',
            'Select a data source above to view player statistics.'
        )
        self.placeholder_text_all_sections_hidden = self.player_stats_config.get(
            'placeholder_text_all_sections_hidden',
            'All player statistics sections are hidden. Use the Player Stats menu to show them again.',
        )
        self.placeholder_text_calculating_stats = self.player_stats_config.get(
            'placeholder_text_calculating_stats',
            'Calculating statistics…',
        )
        self.placeholder_text_bulk_analysis_stats_disabled = self.player_stats_config.get(
            'placeholder_text_bulk_analysis_stats_disabled',
            'Disabled during bulk analysis.',
        )
        self._bulk_analysis_blocks_stats_ui = False
        self._stats_recalculation_ui_pending = False
        self._regex_validation_error = ""

        self._player_stats_section_wrappers: Dict[str, QWidget] = {}
        # Body-only sections add a separate QSpacerItem for bottom spacing; keep a handle so
        # we can collapse that space when the section is hidden (otherwise large gaps remain).
        self._player_stats_section_spacers: Dict[str, Tuple[Any, int]] = {}
        self._bottom_stretch_item: Optional[Any] = None
        self._section_visibility_prefs: Dict[str, bool] = {}
        self._player_stats_menu_actions: Optional[Dict[str, Any]] = None
        self._player_stats_visibility_hint_label: Optional[QLabel] = None
        self._section_visibility_hint_static_text: str = ""
        self._reload_player_stats_section_visibility_prefs()

        self._setup_ui()
        
        # Always create player selection section immediately (not just when stats are available)
        self._create_player_selection_section()
        
        # Initially show placeholder message (but keep player selection visible)
        # Default to "None" source, so show "no source" placeholder
        self._set_disabled_placeholder_visible(True, self.placeholder_text_no_source)
        
        # Connect to models/controllers if provided
        if game_model:
            self.set_game_model(game_model)
        
        if stats_controller:
            self.set_stats_controller(stats_controller)
        
        # Responsive width handling
        self._move_accuracy_widget: Optional[QWidget] = None
        self._pie_chart_widget: Optional[QWidget] = None
        self._move_classification_legend_widget: Optional[QWidget] = None
        self._move_classification_opacity_effect: Optional[QGraphicsOpacityEffect] = None
        self._move_classification_animation: Optional[QParallelAnimationGroup] = None
        self._move_classification_width_animation: Optional[QPropertyAnimation] = None
        self._move_classification_visible: bool = True
        self._move_classification_visibility_pending: bool = False
        self._move_classification_full_width: int = 0
        
        # Error patterns responsive handling
        self._error_patterns_widget: Optional[QWidget] = None
        self._error_pattern_items: List[Dict[str, Any]] = []  # List of {item, button, desc_label, full_text}
        self._repeated_position_errors_widget: Optional[QWidget] = None
        self._repeated_position_error_items: List[Dict[str, Any]] = []
        self._error_pattern_coverage_slider: Optional[QSlider] = None
        self._error_pattern_coverage_value_label: Optional[QLabel] = None
        self._error_pattern_empty_label: Optional[QLabel] = None
        self._error_pattern_cutoff_applying: bool = False
        self._error_pattern_cutoff_pending: Optional[float] = None
        self._error_pattern_cutoff_debounce_ms: int = 150
        self._error_pattern_cutoff_debounce_timer = QTimer(self)
        self._error_pattern_cutoff_debounce_timer.setSingleShot(True)
        self._error_pattern_cutoff_debounce_timer.timeout.connect(
            self._on_error_pattern_coverage_debounce_timeout
        )
        # Top games responsive handling (shares behavior with error patterns buttons)
        self._top_games_widget: Optional[QWidget] = None
        self._top_games_items: List[Dict[str, Any]] = []  # List of {button}
        
        # Openings responsive handling
        self._openings_widget: Optional[QWidget] = None
        # List of per-opening row dicts:
        # {eco_label, name_label, games_label, cpl_label (optional), full_name}
        self._openings_items: List[Dict[str, Any]] = []
        self._openings_grids: List[QGridLayout] = []
        self._openings_eco_col_min: int = 150
        self._openings_name_col_min: int = 100
        self._opening_tree_widget: Optional[QTreeWidget] = None
        self._opening_tree_header_compact: str = "Move / Opening"
        self._opening_tree_header_with_hint: str = "Move / Opening (double-click row to open games)"
        self._endgame_tree_header_compact: str = "Endgame type"
        self._endgame_tree_header_with_hint: str = "Endgame type (double-click row to open games)"
        self._opening_tree_current_height: int = 0
        self._opening_tree_min_height: int = 0
        self._opening_tree_max_height: int = 0
        self._opening_tree_height_step: int = 0
        self._opening_tree_decrease_button: Optional[QToolButton] = None
        self._opening_tree_increase_button: Optional[QToolButton] = None
        self._endgame_tree_widget: Optional[QTreeWidget] = None
        self._endgame_tree_current_height: int = 0
        self._endgame_tree_min_height: int = 0
        self._endgame_tree_max_height: int = 0
        self._endgame_tree_height_step: int = 0
        self._endgame_tree_decrease_button: Optional[QToolButton] = None
        self._endgame_tree_increase_button: Optional[QToolButton] = None
        
        # Get responsive config
        responsive_config = self.player_stats_config.get('responsive', {})
        self.move_classification_collapse_threshold = responsive_config.get('move_classification_collapse_threshold', 500)
        self.error_patterns_collapse_threshold = responsive_config.get('error_patterns_collapse_threshold', 300)
        self.openings_collapse_threshold = responsive_config.get('openings_collapse_threshold', 350)
        self.animation_duration = responsive_config.get('animation_duration_ms', 200)
        # Debounce resize-driven visibility updates to avoid stack overflow (0xc00000fd) when
        # many resizes occur (e.g. during bulk analysis + stats refresh)
        self._resize_debounce_timer = QTimer(self)
        self._resize_debounce_timer.setSingleShot(True)
        self._resize_debounce_timer.timeout.connect(self._on_resize_debounce_timeout)
        self._resize_debounce_ms = 80
        self._updating_visibility = False  # Re-entrancy guard for visibility updates
        self._building_content = False  # True while building stats content (skip resize-driven updates)
        self._pending_stats_content_rebuild = False  # Coalesce rebuilds if re-entered via processEvents while building
        self._ps_ts_context_menu_controller: Optional["PlayerStatsTimeSeriesMenuController"] = None
        self._ps_ah_context_menu_controller: Optional["PlayerStatsActivityHeatmapMenuController"] = None
        self._activity_heatmap_widget: Optional["PlayerActivityHeatmapWidget"] = None
        self._activity_heatmap_subcaption_label: Optional[QLabel] = None
        self._accuracy_distribution_widget: Optional["AccuracyDistributionChartWidget"] = None
        self._ps_ad_context_menu_controller: Optional["PlayerStatsAccuracyDistributionMenuController"] = None

        from app.services.user_settings_service import UserSettingsService

        UserSettingsService.get_instance().get_model().player_stats_time_series_changed.connect(
            self._on_player_stats_time_series_settings_changed
        )
        UserSettingsService.get_instance().get_model().player_stats_activity_heatmap_changed.connect(
            self._on_player_stats_activity_heatmap_settings_changed
        )
        UserSettingsService.get_instance().get_model().player_stats_accuracy_distribution_changed.connect(
            self._on_player_stats_accuracy_distribution_settings_changed
        )
        UserSettingsService.get_instance().get_model().player_stats_error_patterns_changed.connect(
            self._on_player_stats_error_patterns_settings_changed
        )

        # Event filter will be installed on scroll_area in _setup_ui

    def _on_player_stats_time_series_settings_changed(self) -> None:
        if not self.current_stats:
            return
        from app.services.player_stats_service import apply_player_stats_time_series_binning
        from app.services.user_settings_service import UserSettingsService

        usr = UserSettingsService.get_instance().get_model().get_player_stats_time_series()
        apply_player_stats_time_series_binning(self.current_stats, self.config, usr)
        if self._ps_ts_context_menu_controller is not None:
            self._ps_ts_context_menu_controller.sync_from_settings()
        QTimer.singleShot(0, self._deferred_build_stats_content)

    def _on_player_stats_activity_heatmap_settings_changed(self) -> None:
        if self._ps_ah_context_menu_controller is not None:
            self._ps_ah_context_menu_controller.sync_from_settings()
        if self._activity_heatmap_widget is not None:
            self._activity_heatmap_widget.refresh_from_settings()
            lbl = self._activity_heatmap_subcaption_label
            if lbl is not None:
                cap = self._activity_heatmap_widget.subcaption_text()
                if not cap:
                    cap = (
                        "No games with usable dates for this view. "
                        "Include partial PGN dates (stand-ins) in settings, or add full Date tags."
                    )
                lbl.setText(cap)
        else:
            QTimer.singleShot(0, self._deferred_build_stats_content)

    def _on_activity_heatmap_day_double_clicked(self, day_ordinal: int) -> None:
        if self._on_open_activity_heatmap_day_in_search_results:
            self._on_open_activity_heatmap_day_in_search_results(day_ordinal)

    def _on_player_stats_accuracy_distribution_settings_changed(self) -> None:
        if self._ps_ad_context_menu_controller is not None:
            self._ps_ad_context_menu_controller.sync_from_settings()
        if self._accuracy_distribution_widget is not None:
            self._accuracy_distribution_widget.refresh_from_settings()
        else:
            QTimer.singleShot(0, self._deferred_build_stats_content)

    def _on_player_stats_error_patterns_settings_changed(self) -> None:
        if not self._error_patterns_widget:
            return
        self._cancel_error_pattern_coverage_debounce()
        cutoff = self._error_pattern_coverage_cutoff()
        slider = getattr(self, "_error_pattern_coverage_slider", None)
        if slider is not None:
            rounded = int(round(cutoff))
            if slider.value() != rounded:
                self._error_pattern_cutoff_applying = True
                try:
                    slider.setValue(rounded)
                finally:
                    self._error_pattern_cutoff_applying = False
        self._apply_error_pattern_coverage_filter(cutoff)

    def _error_pattern_coverage_cutoff(self) -> float:
        from app.services.error_pattern_service import (
            clamp_coverage_cutoff,
            coverage_cutoff_range,
        )
        from app.services.user_settings_service import UserSettingsService

        min_pct, max_pct, default = coverage_cutoff_range(self.config)
        try:
            raw = (
                UserSettingsService.get_instance()
                .get_model()
                .get_player_stats_error_patterns()
                .get("coverage_cutoff", default)
            )
        except Exception:
            raw = default
        return clamp_coverage_cutoff(
            raw, min_pct=min_pct, max_pct=max_pct, default=default
        )

    def _visible_error_patterns(self) -> List["ErrorPattern"]:
        from app.services.error_pattern_service import filter_patterns_by_coverage

        return filter_patterns_by_coverage(
            self.current_patterns, self._error_pattern_coverage_cutoff()
        )

    def cleanup(self) -> None:
        """Clean up resources when view is being destroyed."""
        # Controller handles worker cleanup
        pass
    
    def _setup_ui(self) -> None:
        """Setup the player stats UI."""
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        
        # Get layout config
        ui_config = self.config.get('ui', {})
        panel_config = ui_config.get('panels', {}).get('detail', {})
        player_stats_config = panel_config.get('player_stats', {})
        layout_config = player_stats_config.get('layout', {})
        margins = layout_config.get('margins', [10, 10, 10, 10])
        spacing = layout_config.get('spacing', 15)
        
        # Scrollable content area
        self.scroll_area = QScrollArea()
        self.scroll_area.setWidgetResizable(True)
        self.scroll_area.setFrameShape(QFrame.Shape.NoFrame)
        # NOTE: On macOS, applying a new stylesheet during theme switching can reset the
        # scroll-area alignment briefly; we re-assert it again after styling below.
        self.scroll_area.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        
        # Get background color for scroll area - use pane_background from tabs config
        tabs_config = panel_config.get('tabs', {})
        pane_bg = tabs_config.get('pane_background', [40, 40, 45])
        # Apply scrollbar styling using StyleManager
        from app.views.style import StyleManager
        # Get border color offset from config
        scroll_area_config = player_stats_config.get('scroll_area', {})
        border_color_offset = scroll_area_config.get('border_color_offset', 20)
        border_color = [min(255, pane_bg[0] + border_color_offset), min(255, pane_bg[1] + border_color_offset), min(255, pane_bg[2] + border_color_offset)]
        StyleManager.style_scroll_area(
            self.scroll_area,
            self.config,
            pane_bg,
            border_color,
            0  # No border radius
        )
        # Re-assert alignment after styling (macOS can reset it on repolish).
        try:
            self.scroll_area.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        except Exception:
            pass
        
        # Content widget
        self.content_widget = QWidget()
        # Set minimum width to 0 to allow proper shrinking
        self.content_widget.setMinimumWidth(0)
        # Important: keep the widget vertically expanding so that when only the selection header is
        # present (e.g. during recalculation), the content stays anchored at the top of the viewport
        # instead of the whole widget being vertically centered (observed on macOS).
        self.content_widget.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.content_layout = QVBoxLayout(self.content_widget)
        self.content_layout.setContentsMargins(margins[0], margins[1], margins[2], margins[3])
        self.content_layout.setSpacing(spacing)
        try:
            self.content_layout.setAlignment(Qt.AlignmentFlag.AlignTop)
        except Exception:
            pass
        self._ensure_bottom_stretch()
        
        self.scroll_area.setWidget(self.content_widget)
        layout.addWidget(self.scroll_area)
        self._kpi_explain_popup: Optional[KpiExplainPopup] = None
        self._time_pressure_chart: Optional[TimePressureChartWidget] = None
        self.scroll_area.verticalScrollBar().valueChanged.connect(self._hide_hover_popups)
        self.scroll_area.horizontalScrollBar().valueChanged.connect(self._hide_hover_popups)
        
        # Install event filter on scroll area to monitor width changes
        self.scroll_area.installEventFilter(self)
        
        # Disabled state placeholder (matches summary view style)
        # This will be shown when no player is selected, inside the content layout
        placeholder_config = player_stats_config.get('placeholder', {})
        placeholder_text_color = placeholder_config.get('text_color', [150, 150, 150])
        placeholder_font_size = int(scale_font_size(placeholder_config.get('font_size', 14)))
        placeholder_padding = placeholder_config.get('padding', 20)
        
        self.disabled_placeholder = QLabel(self.placeholder_text_no_player)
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
        # Don't add to main layout - will be added to content_layout after player selection section
    
    def set_game_model(self, game_model: GameModel) -> None:
        """Set the game model to observe."""
        if self._game_model:
            try:
                self._game_model.active_game_changed.disconnect(self._on_active_game_changed)
            except (RuntimeError, TypeError):
                pass
        
        self._game_model = game_model
        if self._game_model:
            self._game_model.active_game_changed.connect(self._on_active_game_changed)
            # Auto-select player from active game if available
            if self._game_model.active_game:
                self._on_active_game_changed(self._game_model.active_game)
    
    def set_stats_controller(self, stats_controller: "PlayerStatsController") -> None:
        """Attach the stats controller supplying data for this view."""
        if self._stats_controller:
            try:
                self._stats_controller.stats_updated.disconnect(self._handle_stats_updated)
                self._stats_controller.stats_unavailable.disconnect(self._handle_stats_unavailable)
                self._stats_controller.stats_recalculation_started.disconnect(
                    self._handle_stats_recalculation_started
                )
                self._stats_controller.bulk_analysis_blocks_stats_recalculation.disconnect(
                    self._handle_bulk_analysis_blocks_stats_changed
                )
                self._stats_controller.players_ready.disconnect(self._on_players_ready)
                self._stats_controller.player_selection_cleared.disconnect(self._on_player_selection_cleared)
                self._stats_controller.source_selection_changed.disconnect(self._on_source_selection_changed)
            except (RuntimeError, TypeError):
                pass
        
        self._stats_controller = stats_controller
        
        if self._stats_controller:
            # Connect to controller signals
            self._stats_controller.stats_updated.connect(self._handle_stats_updated)
            self._stats_controller.stats_unavailable.connect(self._handle_stats_unavailable)
            self._stats_controller.stats_recalculation_started.connect(self._handle_stats_recalculation_started)
            self._stats_controller.bulk_analysis_blocks_stats_recalculation.connect(
                self._handle_bulk_analysis_blocks_stats_changed
            )
            self._stats_controller.players_ready.connect(self._on_players_ready)
            self._stats_controller.player_selection_cleared.connect(self._on_player_selection_cleared)
            self._stats_controller.source_selection_changed.connect(self._on_source_selection_changed)
            
            # Update database controller reference if available
            if not self._database_controller and hasattr(self._stats_controller, '_database_controller'):
                self._database_controller = self._stats_controller._database_controller
            
            # Initialize source selection from controller.
            # The controller often already has this source, so it does not emit
            # source_selection_changed. The combo change still has to unlock Regex.
            source_index = stats_controller.get_source_selection()
            if hasattr(self, 'source_combo'):
                if source_index != self.source_combo.currentIndex():
                    self.source_combo.setCurrentIndex(source_index)
            self._sync_player_regex_enabled()
            
            # Populate player dropdown if selection section already exists and source is not None
            if source_index != 0:
                has_combo_attr = hasattr(self, 'player_combo')
                if has_combo_attr:
                    combo_value = getattr(self, 'player_combo', None)
                    if combo_value is not None:
                        QTimer.singleShot(100, lambda: stats_controller._schedule_dropdown_update())
            if stats_controller.is_bulk_blocking_player_stats():
                self._handle_bulk_analysis_blocks_stats_changed(True)
    
    def _sync_player_stats_activity_label(self) -> None:
        """Small status line under player selection: bulk pause or calculating (no overlay)."""
        lbl = getattr(self, '_player_stats_activity_label', None)
        if lbl is None:
            return
        try:
            src = self.source_combo.currentIndex()
        except RuntimeError:
            return
        if src == 0:
            lbl.hide()
            return
        if self._bulk_analysis_blocks_stats_ui:
            lbl.setText(self.placeholder_text_bulk_analysis_stats_disabled)
            lbl.show()
            return
        if self._stats_recalculation_ui_pending:
            lbl.setText(self.placeholder_text_calculating_stats)
            lbl.show()
            return
        regex_error = getattr(self, "_regex_validation_error", "")
        if regex_error:
            lbl.setText(regex_error)
            lbl.show()
            return
        lbl.hide()

    def _handle_stats_recalculation_started(self) -> None:
        self._regex_validation_error = ""
        self._stats_recalculation_ui_pending = True
        self._sync_player_stats_activity_label()
        # During theme switches the view can briefly show only the header + activity label.
        # Ensure scroll alignment and clamping are applied in that transient state too.
        try:
            QTimer.singleShot(0, self._sync_bottom_stretch)
        except Exception:
            pass

    def _handle_bulk_analysis_blocks_stats_changed(self, blocking: bool) -> None:
        self._bulk_analysis_blocks_stats_ui = bool(blocking)
        if blocking:
            self._stats_recalculation_ui_pending = False
        self._sync_player_stats_activity_label()

    def _on_active_game_changed(self, game) -> None:
        """Handle active game change - auto-select player if available."""
        if not game or self._player_regex_mode():
            return
        
        # Try to auto-select player from active game
        if self._stats_controller and hasattr(self, 'player_combo'):
            # Check if player is in dropdown
            player_name = game.white or game.black
            if player_name:
                # Find and select in combo box
                for i in range(self.player_combo.count()):
                    item_text = self.player_combo.itemText(i)
                    if item_text.startswith(player_name):
                        self.player_combo.setCurrentIndex(i)
                        self._on_player_selected()
                        break
    
    def _handle_stats_updated(self, stats: "AggregatedPlayerStats", 
                              patterns: List["ErrorPattern"],
                              game_summaries: List,
                              repeated_position_patterns: Optional[List["ErrorPattern"]] = None) -> None:
        """Render the stats content when new data is available."""
        self.current_stats = stats
        self.current_patterns = patterns
        self.current_repeated_position_patterns = list(repeated_position_patterns or [])
        self._last_unavailable_reason = ""
        
        self._set_disabled_placeholder_visible(False)
        
        # Defer heavy build to next event-loop tick to avoid deep call stack and stack overflow
        # (0xc00000fd) when updating live during bulk analysis. Signal handler returns immediately.
        QTimer.singleShot(0, self._deferred_build_stats_content)
    
    def _deferred_build_stats_content(self) -> None:
        """Run build on a fresh stack; avoids stack overflow during live updates."""
        if getattr(self, "_building_content", False):
            # A nested event loop (e.g. QApplication.processEvents) can deliver this slot while
            # a build is still running; dropping the second run leaves charts on stale/wrong data.
            self._pending_stats_content_rebuild = True
            return
        self._building_content = True
        try:
            self._build_stats_content()
            self.apply_player_stats_section_visibility_after_build()
            self._sync_player_stats_content_widget_width_to_viewport()
        finally:
            self._building_content = False
        if self._pending_stats_content_rebuild:
            self._pending_stats_content_rebuild = False
            QTimer.singleShot(0, self._deferred_build_stats_content)
        else:
            self._stats_recalculation_ui_pending = False
            self._sync_player_stats_activity_label()
            self._schedule_trend_charts_geometry_refresh()

    def _schedule_trend_charts_geometry_refresh(self) -> None:
        """After a full stats rebuild, nudge layout so time-series charts repaint at final width."""
        sa = getattr(self, "scroll_area", None)
        if sa is None:
            return
        w = sa.widget()
        if w is None:
            return
        try:
            w.updateGeometry()
            w.update()
        except RuntimeError:
            pass
    
    def _handle_stats_unavailable(self, reason: str) -> None:
        """Show appropriate placeholder when stats data is unavailable."""
        if reason == "calculation_cancelled" and not self._stats_recalculation_ui_pending:
            # e.g. player cleared first via player_selection_cleared; avoid clobbering placeholder text.
            self._sync_player_stats_activity_label()
            return

        self._stats_recalculation_ui_pending = False
        self._sync_player_stats_activity_label()
        self.current_stats = None
        self.current_patterns = []
        self.current_repeated_position_patterns = []
        self._last_unavailable_reason = reason or "no_player"
        
        self._clear_content()
        
        placeholder_text = self.placeholder_text_no_player
        if reason == "no_analyzed_games":
            placeholder_text = self.placeholder_text_no_analyzed
        elif reason == "player_not_found":
            placeholder_text = "Player not found in selected database(s)"
        elif reason == "no_database":
            placeholder_text = "No database available"
        elif reason == "calculation_cancelled":
            # Worker was cancelled before a result; keep a neutral message (player/source may already be cleared).
            placeholder_text = self.placeholder_text_no_player
        
        self._set_disabled_placeholder_visible(True, placeholder_text)
    
    def _set_disabled_placeholder_visible(self, visible: bool, text: Optional[str] = None) -> None:
        """Show or hide the disabled placeholder.
        
        Note: This only hides/shows the placeholder label, not the entire content widget.
        The player selection section should always be visible.
        """
        if not hasattr(self, 'disabled_placeholder') or not self.disabled_placeholder:
            return
        
        try:
            if visible:
                if text:
                    self.disabled_placeholder.setText(text)
                # When visible, use Expanding to fill available space
                self.disabled_placeholder.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
                self.disabled_placeholder.show()
            else:
                # When hidden, use Minimum to not reserve space
                self.disabled_placeholder.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Minimum)
                self.disabled_placeholder.hide()
        except RuntimeError:
            pass

    def _reload_player_stats_section_visibility_prefs(self) -> None:
        try:
            from app.services.user_settings_service import UserSettingsService

            self._section_visibility_prefs = UserSettingsService.get_instance().get_model().get_player_stats_section_visibility()
        except Exception:
            self._section_visibility_prefs = {}

    def reload_player_stats_section_prefs_from_settings(self) -> None:
        """Reload visibility map from disk (e.g. after app settings load)."""
        self._reload_player_stats_section_visibility_prefs()
        self.apply_player_stats_section_visibility_after_build()
        self._on_player_stats_error_patterns_settings_changed()

    def _player_stats_section_pref_visible(self, section_id: str) -> bool:
        return bool(self._section_visibility_prefs.get(section_id, True))

    def set_player_stats_section_menu_actions(self, actions: Optional[Dict[str, Any]]) -> None:
        """Register menu QAction map (section id -> action) for check-state sync."""
        self._player_stats_menu_actions = actions
        self._sync_player_stats_menu_actions()

    def _sync_player_stats_menu_actions(self) -> None:
        if not self._player_stats_menu_actions:
            return
        for sid, act in self._player_stats_menu_actions.items():
            try:
                act.blockSignals(True)
                act.setChecked(self._player_stats_section_pref_visible(sid))
                act.blockSignals(False)
            except (RuntimeError, TypeError, AttributeError):
                pass

    def set_player_stats_section_visible_from_menu(self, section_id: str, visible: bool) -> None:
        """Menu bar toggle: persist and apply visibility to the current section widget if present."""
        from app.services.user_settings_service import UserSettingsService

        self._section_visibility_prefs[str(section_id)] = bool(visible)
        UserSettingsService.get_instance().update_player_stats_section_visibility(str(section_id), bool(visible))
        w = self._player_stats_section_wrappers.get(str(section_id))
        if w:
            w.setVisible(bool(visible))
        self._update_all_sections_hidden_placeholder()

    def set_all_player_stats_sections_visible_from_menu(self, visible: bool) -> None:
        """Set every Player Stats menu section on/off, persist once, refresh wrappers and menu checks."""
        from app.services.user_settings_service import UserSettingsService

        svc = UserSettingsService.get_instance()
        cur = dict(svc.get_model().get_player_stats_section_visibility())
        v = bool(visible)
        for sid, _ in PLAYER_STATS_MENU_SECTIONS:
            cur[str(sid)] = v
            self._section_visibility_prefs[str(sid)] = v
        svc.set_player_stats_section_visibility_map(cur)
        for _sid, w in list(self._player_stats_section_wrappers.items()):
            try:
                w.setVisible(self._player_stats_section_pref_visible(_sid))
            except RuntimeError:
                pass
        self._update_all_sections_hidden_placeholder()
        self._sync_player_stats_menu_actions()

    def _add_player_stats_section(
        self,
        section_id: str,
        title: str,
        header_font: QFont,
        header_text_color: QColor,
        body: QWidget,
        bottom_spacing_px: int,
    ) -> None:
        """Add header + body in one wrapper for menu-driven show/hide."""
        wrap = QWidget()
        wrap.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        wrap.setProperty("player_stats_section_id", section_id)
        vl = QVBoxLayout(wrap)
        vl.setContentsMargins(0, 0, 0, bottom_spacing_px)
        vl.setSpacing(6)
        header = QLabel(title)
        header.setFont(header_font)
        header.setStyleSheet(
            f"color: rgb({header_text_color.red()}, {header_text_color.green()}, {header_text_color.blue()}); border: none;"
        )
        vl.addWidget(header)
        vl.addWidget(body)
        body_section = body.property("section_name")
        if body_section:
            wrap.setProperty("section_name", body_section)
        self.content_layout.addWidget(wrap)
        self._player_stats_section_wrappers[str(section_id)] = wrap

    def _add_player_stats_section_body_only(
        self,
        section_id: str,
        body: QWidget,
        bottom_spacing_px: int,
    ) -> None:
        """Register for menu visibility and add ``body`` directly (no extra wrapper QWidget).

        Trend blocks include an in-layout section title, subcaption, and chart. Using
        ``_add_player_stats_section`` adds another outer wrapper; that broke width propagation
        for time-series charts in ``QScrollArea``. Titles live inside ``body`` via
        ``_player_stats_section_title_label``.
        """
        body.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        body.setProperty("player_stats_section_id", section_id)
        self.content_layout.addWidget(body)
        # Use an explicit spacer item so we can collapse it when hidden.
        from PyQt6.QtWidgets import QSpacerItem

        h = int(bottom_spacing_px)
        spacer = QSpacerItem(0, h, QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Fixed)
        self.content_layout.addItem(spacer)
        self._player_stats_section_spacers[str(section_id)] = (spacer, h)
        self._player_stats_section_wrappers[str(section_id)] = body

    def apply_player_stats_section_visibility_after_build(self) -> None:
        """Apply saved visibility to wrappers built in this session."""
        for sid, w in list(self._player_stats_section_wrappers.items()):
            try:
                vis = bool(self._player_stats_section_pref_visible(sid))
                try:
                    # Only clamp height when hiding.
                    #
                    # Rationale: Several Player Stats sections (notably the Activity heatmap) have
                    # height-for-width dependent layouts. Their `sizeHint()` can change after the
                    # scroll-area viewport width stabilizes (or after theme/font changes). Clamping
                    # the visible section to an early `sizeHint().height()` can permanently truncate
                    # the content until a later action forces a rebuild.
                    w.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
                    if vis:
                        w.setMaximumHeight(16777215)
                    else:
                        w.setMaximumHeight(0)
                except Exception:
                    pass
                w.setVisible(vis)
                sp = self._player_stats_section_spacers.get(str(sid))
                if sp:
                    spacer, h = sp
                    try:
                        spacer.changeSize(0, h if vis else 0, QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Fixed)
                    except Exception:
                        pass
            except RuntimeError:
                pass
        try:
            self.content_layout.invalidate()
            if hasattr(self, "content_widget") and self.content_widget:
                self.content_widget.updateGeometry()
        except Exception:
            pass
        self._update_all_sections_hidden_placeholder()
        self._sync_player_stats_menu_actions()
        self._ensure_bottom_stretch()
        try:
            self._sync_bottom_stretch()
        except Exception:
            pass

    def _ensure_bottom_stretch(self) -> None:
        """Ensure a bottom spacer exists and is sized appropriately.

        We want top-aligned content when the stats are short (consume slack at bottom),
        but we *do not* want a scrollable blank gap when content is taller than the viewport.
        """
        try:
            from PyQt6.QtWidgets import QSpacerItem

            lay = getattr(self, "content_layout", None)
            if lay is None:
                return

            spacer = getattr(self, "_bottom_stretch_item", None)
            if spacer is None:
                spacer = QSpacerItem(0, 0, QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Expanding)
                lay.addItem(spacer)
                self._bottom_stretch_item = spacer

            self._sync_bottom_stretch()
        except Exception:
            pass

    def _sync_bottom_stretch(self) -> None:
        """Toggle bottom spacer expansion based on content vs viewport height."""
        spacer = getattr(self, "_bottom_stretch_item", None)
        lay = getattr(self, "content_layout", None)
        sa = getattr(self, "scroll_area", None)
        if spacer is None or lay is None or sa is None:
            return
        # Be defensive: during theme switches / restyling some platform styles can reset scroll-area
        # alignment; keep short content pinned to the top when we clamp the content widget height.
        try:
            sa.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        except Exception:
            pass
        # When the disabled placeholder is visible, it should be able to expand and
        # center itself within the viewport. Do not consume slack with the bottom spacer.
        try:
            ph = getattr(self, "disabled_placeholder", None)
            if ph is not None and hasattr(ph, "isVisible") and ph.isVisible():
                expand = False
                spacer.changeSize(0, 0, QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Fixed)
                lay.invalidate()
                if hasattr(self, "content_widget") and self.content_widget:
                    # Allow the content widget to fill the viewport so the placeholder can center.
                    try:
                        self.content_widget.setMinimumHeight(0)
                        self.content_widget.setMaximumHeight(16777215)
                    except Exception:
                        pass
                    self.content_widget.updateGeometry()
                return
        except Exception:
            pass
        try:
            viewport_h = int(sa.viewport().height()) if sa.viewport() else 0
        except Exception:
            viewport_h = 0
        try:
            content_h = int(lay.sizeHint().height())
        except Exception:
            content_h = 0

        # If content is taller than viewport, do not add any scrollable blank gap.
        expand = bool(viewport_h > 0 and content_h > 0 and content_h < viewport_h)
        try:
            spacer.changeSize(
                0,
                0,
                QSizePolicy.Policy.Minimum,
                QSizePolicy.Policy.Expanding if expand else QSizePolicy.Policy.Fixed,
            )
            # With setWidgetResizable(True) Qt will stretch the content widget to viewport height.
            # When content is shorter, we *want* the content widget to fill the viewport so the
            # top section stays pinned at the top even if some platform/style temporarily resets
            # QScrollArea alignment (observed on macOS during theme hot-switching).
            #
            # Extra space is consumed by the bottom spacer, so we still avoid gaps between items.
            if hasattr(self, "content_widget") and self.content_widget:
                try:
                    if expand and content_h > 0:
                        # Fill the viewport; leave maximum unconstrained.
                        self.content_widget.setMinimumHeight(max(0, viewport_h))
                        self.content_widget.setMaximumHeight(16777215)
                    else:
                        self.content_widget.setMinimumHeight(0)
                        self.content_widget.setMaximumHeight(16777215)
                except Exception:
                    pass
            lay.invalidate()
            if hasattr(self, "content_widget") and self.content_widget:
                self.content_widget.updateGeometry()
        except Exception:
            pass

    def _some_player_stats_section_hidden_in_prefs(self) -> bool:
        return any(not self._player_stats_section_pref_visible(sid) for sid, _ in PLAYER_STATS_MENU_SECTIONS)

    def _any_player_stats_section_wrapper_visible(self) -> bool:
        for w in self._player_stats_section_wrappers.values():
            try:
                if w.isVisible():
                    return True
            except RuntimeError:
                continue
        return False

    def _activity_heatmap_has_paint_model(self, stats: "AggregatedPlayerStats") -> bool:
        """True when current heatmap user prefs produce a drawable model (at least one usable date)."""
        from app.services.player_stats_activity_heatmap_layout import (
            build_activity_heatmap_paint_model,
        )
        from app.services.user_settings_service import UserSettingsService

        pairs = list(getattr(stats, "activity_heatmap_per_game_ordinals", None) or [])
        usr = UserSettingsService.get_instance().get_model().get_player_stats_activity_heatmap()
        return (
            build_activity_heatmap_paint_model(pairs, usr, date.today().toordinal())
            is not None
        )

    def _should_show_clock_unavailability_hint(self, stats: "AggregatedPlayerStats") -> bool:
        """True when a clock section is enabled but the selected games have no usable clock data."""
        if not stats or not getattr(stats, "analyzed_games", 0):
            return False
        clock_stats = getattr(stats, "clock_stats", None)
        min_games = int(self.player_stats_config["clock_stats"]["min_games_with_clock"])
        if clock_stats is not None and clock_stats.games_with_clock >= min_games:
            return False
        from app.services.user_settings_service import UserSettingsService

        visibility = UserSettingsService.get_instance().get_model().get_player_stats_section_visibility()
        for section_id in ("clock_habits", "time_pressure", "accuracy_vs_clock"):
            if visibility.get(section_id, True):
                return True
        return False

    def _should_show_time_trends_unavailability_hint(self, stats: "AggregatedPlayerStats") -> bool:
        """True when analyzed games exist but a date-based section is enabled yet has nothing to show."""
        if not stats or not getattr(stats, "analyzed_games", 0):
            return False
        if not self.player_stats_config.get("show_time_trends_unavailability_hint", True):
            return False
        acc = self.player_stats_config.get("accuracy_over_time_chart", {})
        if acc.get("enabled", True) and not (getattr(stats, "accuracy_over_time", None) or []):
            return True
        mq = self.player_stats_config.get("move_quality_over_time_chart", {})
        if mq.get("enabled", True) and not (getattr(stats, "move_quality_over_time", None) or []):
            return True
        ap = self.player_stats_config.get("acpl_phase_over_time_chart", {})
        if ap.get("enabled", True) and not (getattr(stats, "acpl_phase_over_time", None) or []):
            return True
        ah = self.player_stats_config.get("activity_heatmap", {})
        if ah.get("enabled", True) and not self._activity_heatmap_has_paint_model(stats):
            return True
        return False

    def _full_player_stats_hint_text(self) -> str:
        """Section menu hint plus optional time-trends unavailability note."""
        parts: List[str] = []
        section_txt = (getattr(self, "_section_visibility_hint_static_text", None) or "").strip()
        if (
            section_txt
            and self._some_player_stats_section_hidden_in_prefs()
            and self._any_player_stats_section_wrapper_visible()
        ):
            parts.append(section_txt)
        if self.current_stats and self._should_show_clock_unavailability_hint(self.current_stats):
            msg = str(self.player_stats_config["clock_stats"]["unavailable_message"]).strip()
            if msg:
                parts.append(msg)
        if self.current_stats and self._should_show_time_trends_unavailability_hint(self.current_stats):
            msg = self.player_stats_config.get(
                "time_trends_unavailability_message",
                "Some sections are not available for the given data source, as they require games with "
                "move valid Date (tag) information.",
            )
            msg = str(msg).strip()
            if msg:
                parts.append(msg)
        return "\n\n".join(parts)

    def _update_player_stats_visibility_hint(self) -> None:
        """Show hints for hidden sections and/or missing time-based charts (dated games threshold)."""
        lbl = self._player_stats_visibility_hint_label
        if lbl is None:
            return
        if not self.current_stats:
            lbl.hide()
            return
        full = self._full_player_stats_hint_text().strip()
        if not full:
            lbl.hide()
            return
        lbl.setText(full)
        # Ensure the hint label sizes to its wrapped text (no giant empty band).
        # We must base this on the current available width; otherwise QLabel can report a
        # very large height depending on when sizeHint() is queried.
        try:
            lbl.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
            lbl.setMinimumHeight(0)
            lbl.setMaximumHeight(16777215)
            # Compute available width from the scroll area's viewport minus layout margins.
            avail_w = 0
            sa = getattr(self, "scroll_area", None)
            lay = getattr(self, "content_layout", None)
            try:
                if sa is not None and sa.viewport() is not None:
                    avail_w = int(sa.viewport().width())
            except Exception:
                avail_w = 0
            try:
                if avail_w and lay is not None:
                    m = lay.contentsMargins()
                    avail_w = int(avail_w - m.left() - m.right())
            except Exception:
                pass
            if avail_w > 0:
                lbl.setFixedWidth(avail_w)
                # For word-wrapped QLabel the correct height depends on width.
                # `heightForWidth()` is more reliable than `sizeHint()` here.
                try:
                    h = int(lbl.heightForWidth(avail_w))
                except Exception:
                    h = 0
                if h <= 0:
                    lbl.adjustSize()
                    h = int(lbl.sizeHint().height())
                if h > 0:
                    lbl.setFixedHeight(h)
        except Exception:
            pass
        lbl.setVisible(True)

    def _update_all_sections_hidden_placeholder(self) -> None:
        if not self.current_stats:
            return
        if not hasattr(self, "player_combo") or self.player_combo is None:
            return
        if self.player_combo.currentIndex() < 0:
            return
        wrappers = list(self._player_stats_section_wrappers.values())
        if not wrappers:
            return
        if all(not w.isVisible() for w in wrappers):
            self._set_disabled_placeholder_visible(True, self.placeholder_text_all_sections_hidden)
        else:
            self._set_disabled_placeholder_visible(False)
        self._update_player_stats_visibility_hint()

    def _clear_content(self) -> None:
        """Remove calculated sections and leave the player selection in place."""
        self._clear_stats_sections()
    
    def _clear_stats_sections(self) -> None:
        """Clear only the stats sections (coverage banner, overview, phases, patterns).
        
        Keeps the player selection section visible.
        Also removes spacing items to prevent accumulation.
        """
        self._hide_hover_popups()
        self._time_pressure_chart = None
        self._player_stats_section_wrappers.clear()
        self._player_stats_section_spacers.clear()
        self._player_stats_visibility_hint_label = None
        # Clear stored widget references first to prevent access to deleted widgets
        self._move_accuracy_widget = None
        self._pie_chart_widget = None
        self._move_classification_legend_widget = None
        self._openings_widget = None
        self._openings_grids = []
        self._error_patterns_widget = None
        self._error_pattern_items = []
        self._repeated_position_errors_widget = None
        self._repeated_position_error_items = []
        self._error_pattern_coverage_slider = None
        self._error_pattern_coverage_value_label = None
        self._error_pattern_empty_label = None
        self._cancel_error_pattern_coverage_debounce()
        self._activity_heatmap_widget = None
        self._activity_heatmap_subcaption_label = None
        self._accuracy_distribution_widget = None
        self._endgame_tree_widget = None
        self._endgame_tree_decrease_button = None
        self._endgame_tree_increase_button = None

        # Keep bottom stretch item; it is not part of section wrappers.
        
        # Find player selection widget index
        player_selection_index = -1
        for i in range(self.content_layout.count()):
            item = self.content_layout.itemAt(i)
            if item and item.widget():
                widget = item.widget()
                # Check if this is the player selection widget (has player_combo attribute)
                if hasattr(widget, 'player_combo') or (hasattr(self, 'player_selection_widget') and widget == self.player_selection_widget):
                    player_selection_index = i
                    break
        
        # Remove all items (widgets AND spacing) after player selection
        # Keep placeholder (last item) and player selection
        items_to_remove = []
        for i in range(self.content_layout.count() - 1, -1, -1):  # Iterate backwards
            if i <= player_selection_index:
                continue  # Keep player selection and everything before it
            item = self.content_layout.itemAt(i)
            if item:
                widget = item.widget()
                if widget and widget != self.disabled_placeholder:
                    items_to_remove.append(i)
                elif not widget:  # This is a spacing item (QSpacerItem)
                    items_to_remove.append(i)
        
        for i in items_to_remove:
            item = self.content_layout.takeAt(i)
            if item:
                widget = item.widget()
                if widget:
                    try:
                        # Disconnect any signals before deletion to prevent callbacks on deleted widgets
                        # Note: Most widgets don't have signals, but buttons might
                        if hasattr(widget, 'clicked'):
                            try:
                                widget.clicked.disconnect()
                            except (RuntimeError, TypeError):
                                pass
                        # Do not detach the widget from its parent. Detaching a visible widget
                        # turns it into a transient top-level window until deleteLater() runs,
                        # which can show up as "random windows" during nested event loops.
                        widget.hide()
                        widget.deleteLater()
                    except RuntimeError:
                        pass
                del item
    
    
    def _build_stats_content(self) -> None:
        """Build the player statistics content widgets."""
        stats = self.current_stats
        patterns = self.current_patterns
        if not stats:
            return
        
        # Clear existing stats content (but keep player selection section)
        # Find and remove stats sections (everything after player selection)
        # This also clears all stored widget references
        self._clear_stats_sections()

        # The disabled placeholder was originally added right after the player row with stretch
        # factor 1. If it stays there, the layout order is [player, placeholder, …sections…], which
        # breaks QScrollArea width propagation to the stats blocks (trend charts mis-draw X). Keep
        # placeholder at the bottom (after sections) instead.
        if hasattr(self, "disabled_placeholder") and self.disabled_placeholder:
            self.content_layout.removeWidget(self.disabled_placeholder)
        
        # Ensure all widget references are None before creating new widgets
        self._move_accuracy_widget = None
        self._pie_chart_widget = None
        self._move_classification_legend_widget = None
        self._openings_widget = None
        self._openings_grids = []
        self._error_patterns_widget = None
        self._error_pattern_items = []
        self._repeated_position_errors_widget = None
        self._repeated_position_error_items = []
        self._error_pattern_coverage_slider = None
        self._error_pattern_coverage_value_label = None
        self._error_pattern_empty_label = None
        self._cancel_error_pattern_coverage_debounce()
        self._activity_heatmap_widget = None
        self._activity_heatmap_subcaption_label = None
        self._accuracy_distribution_widget = None
        
        # Get config
        ui_config = self.config.get('ui', {})
        panel_config = ui_config.get('panels', {}).get('detail', {})
        player_stats_config = panel_config.get('player_stats', {})
        from app.services.player_stats_time_series_user import player_stats_block_with_time_series_overrides
        from app.services.user_settings_service import UserSettingsService

        effective_player_stats = player_stats_block_with_time_series_overrides(
            player_stats_config,
            UserSettingsService.get_instance().get_model().get_player_stats_time_series(),
        )
        colors_config = player_stats_config.get('colors', {})
        fonts_config = player_stats_config.get('fonts', {})
        layout_config = player_stats_config.get('layout', {})
        widgets_config = player_stats_config.get('widgets', {})
        
        text_color = QColor(*colors_config.get('text_color', [220, 220, 220]))
        header_text_color = QColor(*colors_config.get('header_text', [240, 240, 240]))
        background_color = QColor(*colors_config.get('background', [40, 40, 45]))
        section_bg_color = QColor(*colors_config.get('section_background', [35, 35, 40]))
        border_color = QColor(*colors_config.get('border', [60, 60, 65]))
        
        # Widget styling configuration
        border_radius = widgets_config.get('border_radius', 5)
        section_margins = widgets_config.get('section_margins', [10, 10, 10, 10])
        section_spacing = widgets_config.get('section_spacing', 8)
        grid_spacing = widgets_config.get('grid_spacing', 5)
        row_spacing = widgets_config.get('row_spacing', 5)
        
        header_font = QFont(resolve_font_family(fonts_config.get('header_font_family', 'Helvetica Neue')),
                           int(scale_font_size(fonts_config.get('header_font_size', 14))))
        header_font.setBold(fonts_config.get('header_font_weight', 'bold') == 'bold')
        label_font = QFont(resolve_font_family(fonts_config.get('label_font_family', 'Helvetica Neue')),
                          int(scale_font_size(fonts_config.get('label_font_size', 11))))
        value_font = QFont(resolve_font_family(fonts_config.get('value_font_family', 'Helvetica Neue')),
                          int(scale_font_size(fonts_config.get('value_font_size', 11))))
        
        section_spacing_val = layout_config.get('section_spacing', 20)

        self._player_stats_visibility_hint_label = None
        self._section_visibility_hint_static_text = ""
        hint_cfg = player_stats_config.get("section_visibility_hint")
        placeholder_cfg = player_stats_config.get("placeholder", {})
        show_trends_unavailability_hint = bool(
            player_stats_config.get("show_time_trends_unavailability_hint", True)
        )
        hint_text = ""
        if isinstance(hint_cfg, dict):
            hint_text = str(hint_cfg.get("text", "")).strip()
        self._section_visibility_hint_static_text = hint_text

        hint_color = None
        if isinstance(hint_cfg, dict):
            hint_color = hint_cfg.get("text_color")
        if not isinstance(hint_color, (list, tuple)) or len(hint_color) < 3:
            hint_color = placeholder_cfg.get("text_color", [150, 150, 150])
        hr, hg, hb = int(hint_color[0]), int(hint_color[1]), int(hint_color[2])

        fam = str(fonts_config.get("label_font_family", "Helvetica Neue"))
        hint_fs = int(scale_font_size(fonts_config.get("label_font_size", 11)))
        if isinstance(hint_cfg, dict):
            fam_raw = hint_cfg.get("font_family")
            if isinstance(fam_raw, str) and fam_raw.strip():
                fam = str(fam_raw).strip()
            fs_raw = hint_cfg.get("font_size")
            if fs_raw is not None:
                hint_fs = int(scale_font_size(fs_raw))

        if hint_text or show_trends_unavailability_hint:
            hint_label = QLabel("")
            hint_label.setWordWrap(True)
            hint_label.setMinimumWidth(0)
            # Do not let the hint label soak up vertical slack in the scroll area.
            hint_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
            hint_label.setFont(QFont(resolve_font_family(fam), hint_fs))
            hint_label.setStyleSheet(
                f"color: rgb({hr}, {hg}, {hb}); background: transparent; border: none;"
            )
            self._player_stats_visibility_hint_label = hint_label
            hint_label.hide()
            self.content_layout.addWidget(hint_label)
        
        # Analysis Coverage Banner removed - redundant with "Total Games" in Overview
        
        # Overview Section
        overview_widget = self._create_overview_widget(
            stats, text_color, label_font, value_font,
            section_bg_color, border_color, widgets_config
        )
        overview_widget.setProperty("section_name", "Overview")
        self._add_player_stats_section(
            "overview", "Overview", header_font, header_text_color, overview_widget, section_spacing_val
        )

        ah_cfg = player_stats_config.get("activity_heatmap", {})
        if (
            stats
            and ah_cfg.get("enabled", True)
            and self._activity_heatmap_has_paint_model(stats)
        ):
            from app.views.widgets.player_activity_heatmap_widget import (
                PlayerActivityHeatmapWidget,
            )

            pairs = list(getattr(stats, "activity_heatmap_per_game_ordinals", None) or [])
            ah_wrap = QWidget()
            ah_wrap.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
            ah_layout = QVBoxLayout(ah_wrap)
            ah_layout.setContentsMargins(0, 0, 0, 0)
            ah_layout.setSpacing(6)
            ah_layout.addWidget(
                _player_stats_section_title_label("Activity heatmap", header_font, header_text_color)
            )
            hm = PlayerActivityHeatmapWidget(self.config)
            hm.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
            hm.set_per_game_ordinals(pairs)
            hm.activity_day_double_clicked.connect(self._on_activity_heatmap_day_double_clicked)
            self._activity_heatmap_widget = hm
            cap = hm.subcaption_text() or ""
            ah_sub = QLabel(cap)
            ah_sub_fs = scale_font_size(int(ah_cfg.get("label_font_size", 8)) + 1)
            ah_sub_font = QFont(
                resolve_font_family(player_stats_config.get("fonts", {}).get("label_font_family", "Helvetica Neue")),
                int(ah_sub_fs),
            )
            ah_sub.setFont(ah_sub_font)
            ah_sub.setStyleSheet(
                f"color: rgb({text_color.red()}, {text_color.green()}, {text_color.blue()}); background: transparent;"
            )
            _configure_player_stats_trend_subcaption_label(ah_sub)
            ah_layout.addWidget(ah_sub)
            ah_hint = QLabel("Double-click cell to open games")
            ah_hint_fs = scale_font_size(int(ah_cfg.get("label_font_size", 8)))
            ah_hint_font = QFont(
                resolve_font_family(player_stats_config.get("fonts", {}).get("label_font_family", "Helvetica Neue")),
                int(ah_hint_fs),
            )
            ah_hint.setFont(ah_hint_font)
            tr, tg, tb = text_color.red(), text_color.green(), text_color.blue()
            ah_hint.setStyleSheet(
                f"color: rgba({tr}, {tg}, {tb}, 0.72); background: transparent;"
            )
            _configure_player_stats_trend_subcaption_label(ah_hint)
            ah_layout.addWidget(ah_hint)
            ah_layout.addWidget(hm, stretch=0, alignment=Qt.AlignmentFlag.AlignTop)
            self._activity_heatmap_subcaption_label = ah_sub
            ah_wrap.setProperty("section_name", "Activity heatmap")
            self._add_player_stats_section_body_only(
                "activity_heatmap",
                ah_wrap,
                section_spacing_val,
            )

        # Accuracy Distribution Section (optional)
        accuracy_dist_config = player_stats_config.get('accuracy_distribution', {})
        if accuracy_dist_config.get('enabled', True) and getattr(stats, "accuracy_values", None):
            dist_widget = self._create_accuracy_distribution_widget(stats, text_color)
            dist_widget.setProperty("section_name", "Accuracy Distribution")
            self._add_player_stats_section(
                "accuracy_distribution",
                "Accuracy Distribution",
                header_font,
                header_text_color,
                dist_widget,
                section_spacing_val,
            )

        # Move Accuracy Section
        move_accuracy_widget = self._create_move_accuracy_widget(
            stats, text_color, label_font, value_font,
            section_bg_color, border_color, widgets_config
        )
        self._move_accuracy_widget = move_accuracy_widget
        move_accuracy_widget.setProperty("section_name", "Move Accuracy")
        self._add_player_stats_section(
            "move_accuracy", "Move Accuracy", header_font, header_text_color, move_accuracy_widget, section_spacing_val
        )

        # Performance by Phase Section
        phase_widget = self._create_phase_performance_widget(
            stats, text_color, label_font, value_font,
            section_bg_color, border_color, widgets_config
        )
        phase_widget.setProperty("section_name", "Performance by Phase")
        self._add_player_stats_section(
            "performance_by_phase",
            "Performance by Phase",
            header_font,
            header_text_color,
            phase_widget,
            section_spacing_val,
        )
        
        # Avg. Accuracy over game duration Section (line chart)
        progress_chart_config = player_stats_config.get('accuracy_vs_progress_chart', {})
        if progress_chart_config.get('enabled', True) and getattr(stats, 'accuracy_by_progress', None):
            progress_chart = AccuracyVsProgressChartWidget(self.config)
            opponent_progress = getattr(stats, 'opponent_accuracy_by_progress', None) or []
            progress_chart.set_data(stats.accuracy_by_progress, opponent_data=opponent_progress)
            progress_chart.setProperty("section_name", "Avg. Accuracy over game duration")
            self._add_player_stats_section(
                "accuracy_vs_progress",
                "Avg. Accuracy over game duration",
                header_font,
                header_text_color,
                progress_chart,
                section_spacing_val,
            )

        clock_stats = getattr(stats, "clock_stats", None)
        clock_cfg = player_stats_config["clock_stats"]
        min_clock_games = int(clock_cfg["min_games_with_clock"])
        if clock_stats is not None and clock_stats.games_with_clock >= min_clock_games:
            habits_widget = self._create_clock_habits_widget(
                clock_stats, text_color, header_text_color, label_font, value_font,
                section_bg_color, border_color, widgets_config,
            )
            habits_widget.setProperty("section_name", "Clock habits")
            self._add_player_stats_section(
                "clock_habits", "Clock habits", header_font, header_text_color, habits_widget, section_spacing_val
            )
            pressure_chart_cfg = player_stats_config["time_pressure_chart"]
            if (
                pressure_chart_cfg["enabled"]
                and clock_stats.games_with_remaining >= min_clock_games
                and clock_stats.pressure_bands
            ):
                pressure_widget = TimePressureChartWidget(self.config)
                pressure_widget.set_bands(clock_stats.pressure_bands)
                pressure_widget.setProperty("section_name", "Accuracy under time pressure")
                self._time_pressure_chart = pressure_widget
                self._add_player_stats_section(
                    "time_pressure",
                    "Accuracy under time pressure",
                    header_font,
                    header_text_color,
                    pressure_widget,
                    section_spacing_val,
                )
            clock_chart_cfg = player_stats_config["accuracy_vs_clock_chart"]
            if clock_chart_cfg["enabled"] and clock_stats.accuracy_by_remaining:
                clock_chart = AccuracyVsProgressChartWidget(
                    self.config, chart_config_key="accuracy_vs_clock_chart"
                )
                clock_chart.set_data(
                    clock_stats.accuracy_by_remaining,
                    opponent_data=clock_stats.opponent_accuracy_by_remaining,
                )
                clock_chart.setProperty("section_name", "Accuracy over remaining clock")
                self._add_player_stats_section(
                    "accuracy_vs_clock",
                    "Accuracy over remaining clock",
                    header_font,
                    header_text_color,
                    clock_chart,
                    section_spacing_val,
                )

        over_time_cfg = player_stats_config.get("accuracy_over_time_chart", {})
        over_time_merged = merged_player_stats_time_series_chart_cfg(
            effective_player_stats, "accuracy_over_time_chart"
        )
        over_time_series = getattr(stats, "accuracy_over_time", None) or []
        if (
            over_time_cfg.get("enabled", True)
            and over_time_series
            and getattr(stats, "trends_ordinal_max", 0) > 0
        ):
            ot_wrap = QWidget()
            ot_layout = QVBoxLayout(ot_wrap)
            ot_layout.setContentsMargins(0, 0, 0, 0)
            ot_layout.setSpacing(6)
            ot_layout.addWidget(_player_stats_section_title_label("Accuracy progression", header_font, header_text_color))
            sub = QLabel(getattr(stats, "trends_subcaption", "") or "")
            sub_cap_fs = scale_font_size(over_time_merged.get("subcaption_font_size", 9))
            sub_font = QFont(resolve_font_family(player_stats_config.get("fonts", {}).get("label_font_family", "Helvetica Neue")), int(sub_cap_fs))
            sub.setFont(sub_font)
            sub.setStyleSheet(
                f"color: rgb({text_color.red()}, {text_color.green()}, {text_color.blue()}); background: transparent;"
            )
            _configure_player_stats_trend_subcaption_label(sub)
            ot_layout.addWidget(sub)
            ot_chart = AccuracyOverTimeChartWidget(
                self.config, player_stats_detail_override=effective_player_stats
            )
            ot_chart.set_data(
                list(over_time_series),
                int(getattr(stats, "trends_ordinal_min", 0)),
                int(getattr(stats, "trends_ordinal_max", 0)),
                getattr(stats, "trends_calendar_mode", "") or "",
            )
            ot_layout.addWidget(ot_chart)
            ot_wrap.setProperty("section_name", "Accuracy progression")
            self._add_player_stats_section_body_only(
                "accuracy_progression",
                ot_wrap,
                section_spacing_val,
            )

        mq_cfg = player_stats_config.get("move_quality_over_time_chart", {})
        mq_merged = merged_player_stats_time_series_chart_cfg(
            effective_player_stats, "move_quality_over_time_chart"
        )
        mq_bins = getattr(stats, "move_quality_over_time", None) or []
        mq_ids = getattr(stats, "move_quality_series_ids", None) or []
        if (
            mq_cfg.get("enabled", True)
            and mq_bins
            and mq_ids
            and int(getattr(stats, "move_quality_ordinal_max", 0)) > 0
        ):
            mq_wrap = QWidget()
            mq_layout = QVBoxLayout(mq_wrap)
            mq_layout.setContentsMargins(0, 0, 0, 0)
            mq_layout.setSpacing(6)
            mq_layout.addWidget(_player_stats_section_title_label("Move quality progression", header_font, header_text_color))
            mq_sub = QLabel(getattr(stats, "move_quality_subcaption", "") or "")
            mq_sub_fs = scale_font_size(mq_merged.get("subcaption_font_size", 9))
            mq_sub_font = QFont(
                resolve_font_family(player_stats_config.get("fonts", {}).get("label_font_family", "Helvetica Neue")),
                int(mq_sub_fs),
            )
            mq_sub.setFont(mq_sub_font)
            mq_sub.setStyleSheet(
                f"color: rgb({text_color.red()}, {text_color.green()}, {text_color.blue()}); background: transparent;"
            )
            _configure_player_stats_trend_subcaption_label(mq_sub)
            mq_layout.addWidget(mq_sub)
            mq_chart = MoveQualityOverTimeChartWidget(
                self.config, player_stats_detail_override=effective_player_stats
            )
            mq_chart.set_data(
                list(mq_bins),
                list(getattr(stats, "move_quality_series_labels", None) or []),
                list(mq_ids),
                int(getattr(stats, "move_quality_ordinal_min", 0)),
                int(getattr(stats, "move_quality_ordinal_max", 0)),
                getattr(stats, "move_quality_calendar_mode", "") or "",
            )
            mq_layout.addWidget(mq_chart)
            mq_wrap.setProperty("section_name", "Move quality progression")
            self._add_player_stats_section_body_only(
                "move_quality_progression",
                mq_wrap,
                section_spacing_val,
            )

        ap_cfg = player_stats_config.get("acpl_phase_over_time_chart", {})
        ap_merged = merged_player_stats_time_series_chart_cfg(
            effective_player_stats, "acpl_phase_over_time_chart"
        )
        ap_bins = getattr(stats, "acpl_phase_over_time", None) or []
        ap_ids = getattr(stats, "acpl_phase_series_ids", None) or []
        if (
            ap_cfg.get("enabled", True)
            and ap_bins
            and ap_ids
            and int(getattr(stats, "acpl_phase_ordinal_max", 0)) > 0
        ):
            ap_wrap = QWidget()
            ap_layout = QVBoxLayout(ap_wrap)
            ap_layout.setContentsMargins(0, 0, 0, 0)
            ap_layout.setSpacing(6)
            ap_layout.addWidget(
                _player_stats_section_title_label("ACPL progression by phase", header_font, header_text_color)
            )
            ap_sub = QLabel(getattr(stats, "acpl_phase_subcaption", "") or "")
            ap_sub_fs = scale_font_size(ap_merged.get("subcaption_font_size", 9))
            ap_sub_font = QFont(
                resolve_font_family(player_stats_config.get("fonts", {}).get("label_font_family", "Helvetica Neue")),
                int(ap_sub_fs),
            )
            ap_sub.setFont(ap_sub_font)
            ap_sub.setStyleSheet(
                f"color: rgb({text_color.red()}, {text_color.green()}, {text_color.blue()}); background: transparent;"
            )
            _configure_player_stats_trend_subcaption_label(ap_sub)
            ap_layout.addWidget(ap_sub)
            ap_chart = MoveQualityOverTimeChartWidget(
                self.config,
                chart_style="acpl_phase",
                player_stats_detail_override=effective_player_stats,
            )
            ap_chart.set_data(
                list(ap_bins),
                list(getattr(stats, "acpl_phase_series_labels", None) or []),
                list(ap_ids),
                int(getattr(stats, "acpl_phase_ordinal_min", 0)),
                int(getattr(stats, "acpl_phase_ordinal_max", 0)),
                getattr(stats, "acpl_phase_calendar_mode", "") or "",
            )
            ap_layout.addWidget(ap_chart)
            ap_wrap.setProperty("section_name", "ACPL progression by phase")
            self._add_player_stats_section_body_only(
                "acpl_phase_progression",
                ap_wrap,
                section_spacing_val,
            )

        # Openings Section (Most Played, Worst/Best accuracy grids only)
        if stats and (stats.top_openings or 
                                    stats.worst_accuracy_openings or 
                                    stats.best_accuracy_openings):
            openings_widget = self._create_openings_widget(
                stats, text_color, label_font, value_font,
                section_bg_color, border_color, widgets_config
            )
            openings_widget.setProperty("section_name", "Openings")
            self._add_player_stats_section(
                "openings", "Openings", header_font, header_text_color, openings_widget, section_spacing_val
            )

        # Opening tree Section (separate section, same style as endgame tree)
        if self._stats_controller:
            tree_config = player_stats_config.get('opening_tree', {})
            max_depth = int(tree_config.get('max_depth', 12))
            min_games = int(tree_config.get('min_games', 1))
            opening_tree = self._stats_controller.get_opening_tree(max_depth=max_depth, min_games=min_games)
            if opening_tree.get("children"):
                opening_tree_widget = self._create_opening_tree_section_widget(
                    text_color,
                    label_font,
                    value_font,
                    section_bg_color,
                    border_color,
                    widgets_config,
                    opening_tree_data=opening_tree,
                )
                if opening_tree_widget:
                    opening_tree_widget.setProperty("section_name", "Opening tree")
                    self._add_player_stats_section(
                        "opening_tree",
                        "Opening tree",
                        header_font,
                        header_text_color,
                        opening_tree_widget,
                        section_spacing_val,
                    )

        # Endgame tree Section (below opening tree; grouped, expand to see types)
        accuracy_by_endgame_grouped = getattr(stats, 'accuracy_by_endgame_type_grouped', None)
        if accuracy_by_endgame_grouped:
            endgame_type_widget = self._create_endgame_type_performance_widget(
                stats, text_color, label_font, value_font,
                section_bg_color, border_color, widgets_config
            )
            endgame_type_widget.setProperty("section_name", "Endgame tree")
            self._add_player_stats_section(
                "endgame_tree",
                "Endgame tree",
                header_font,
                header_text_color,
                endgame_type_widget,
                section_spacing_val,
            )

        # Top Games Section (Best/Worst games for this player)
        top_games_widget = self._create_top_games_widget(
            stats, text_color, label_font, value_font,
            section_bg_color, border_color, widgets_config
        )
        top_games_widget.setProperty("section_name", "Top Games")
        self._add_player_stats_section(
            "games_by_performance",
            "Games by Performance",
            header_font,
            header_text_color,
            top_games_widget,
            section_spacing_val,
        )

        # Significant Moves Section (Brilliant, Misses, Blunders)
        significant_widget = self._create_significant_moves_widget(
            stats, text_color, label_font, value_font,
            section_bg_color, border_color, widgets_config
        )
        significant_widget.setProperty("section_name", "Significant Moves")
        self._add_player_stats_section(
            "significant_moves",
            "Significant Moves",
            header_font,
            header_text_color,
            significant_widget,
            section_spacing_val,
        )

        # Repeated Position Errors (not gated by Error Patterns coverage slider)
        repeated_patterns = getattr(self, "current_repeated_position_patterns", None) or []
        if repeated_patterns:
            repeated_widget = self._create_repeated_position_errors_widget(
                repeated_patterns, text_color, label_font, value_font,
                section_bg_color, border_color, widgets_config
            )
            repeated_widget.setProperty("section_name", "Repeated Position Errors")
            self._add_player_stats_section(
                "repeated_position_errors",
                "Repeated Position Errors",
                header_font,
                header_text_color,
                repeated_widget,
                section_spacing_val,
            )

        # Error Patterns Section
        if patterns:
            patterns_widget = self._create_error_patterns_widget(
                patterns, text_color, label_font, value_font,
                section_bg_color, border_color, widgets_config
            )
            patterns_widget.setProperty("section_name", "Error Patterns")
            self._add_player_stats_section(
                "error_patterns",
                "Error Patterns",
                header_font,
                header_text_color,
                patterns_widget,
                section_spacing_val,
            )
        
        if hasattr(self, "disabled_placeholder") and self.disabled_placeholder:
            # Stretch 0: with setWidgetResizable(True) the content widget is at least viewport tall; a
            # trailing stretch or stretch on a hidden placeholder would consume that space as a gap.
            # When visible (no stats / all sections hidden), Expanding size policy lets the label fill.
            self.content_layout.addWidget(self.disabled_placeholder, 0)

        # Ensure excess height is always consumed at the bottom.
        self._ensure_bottom_stretch()
        try:
            self._sync_bottom_stretch()
        except Exception:
            pass
    
    def _create_player_selection_section(self) -> None:
        """Create the player selection section."""
        # Avoid creating duplicate if already exists
        if hasattr(self, 'player_selection_widget') and self.player_selection_widget:
            return
        
        # Get config
        ui_config = self.config.get('ui', {})
        panel_config = ui_config.get('panels', {}).get('detail', {})
        player_stats_config = panel_config.get('player_stats', {})
        selection_config = player_stats_config.get('player_selection', {})
        
        colors_config = player_stats_config.get('colors', {})
        section_bg_color = QColor(*colors_config.get('section_background', [35, 35, 40]))
        border_color = QColor(*colors_config.get('border', [60, 60, 65]))
        text_color = QColor(*colors_config.get('text_color', [220, 220, 220]))
        
        fonts_config = player_stats_config.get('fonts', {})
        label_font = QFont(resolve_font_family(fonts_config.get('label_font_family', 'Helvetica Neue')),
                          int(scale_font_size(fonts_config.get('label_font_size', 11))))
        
        widgets_config = player_stats_config.get('widgets', {})
        border_radius = widgets_config.get('border_radius', 5)
        section_margins = widgets_config.get('section_margins', [10, 10, 10, 10])
        section_spacing = widgets_config.get('section_spacing', 8)
        
        # Create container
        container = QFrame()
        container.setStyleSheet(f"""
            QFrame {{
                background-color: rgb({section_bg_color.red()}, {section_bg_color.green()}, {section_bg_color.blue()});
                border: 1px solid rgb({border_color.red()}, {border_color.green()}, {border_color.blue()});
                border-radius: {border_radius}px;
            }}
        """)
        # Prevent the selection header from soaking up extra vertical space when
        # only a small number of sections are visible.
        container.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        container.setMinimumHeight(0)
        
        layout = QVBoxLayout(container)
        layout.setContentsMargins(section_margins[0], section_margins[1], section_margins[2], section_margins[3])
        layout.setSpacing(section_spacing)
        
        # Get styling configuration first (needed for both comboboxes)
        button_config = player_stats_config.get('button', {})
        font_config = player_stats_config.get('fonts', {})
        
        # Get colors - use text color from view config, input colors from input_widgets config
        combo_text = list(colors_config.get('text_color', [220, 220, 220]))
        input_widgets_config = player_stats_config.get('input_widgets', {})
        combo_bg = input_widgets_config.get('background_color', [30, 30, 35])
        combo_border = input_widgets_config.get('border_color', [60, 60, 65])
        combo_focus = input_widgets_config.get('focus_border_color', [70, 90, 130])
        
        # Get fonts from view config
        font_family = resolve_font_family(font_config.get('label_font_family', 'Helvetica Neue'))
        font_size = scale_font_size(font_config.get('label_font_size', 11))
        
        # Get button height to match button styling
        button_height = button_config.get('height', 28)
        
        # Selection colors from input_widgets config
        selection_bg = input_widgets_config.get('selection_background_color', [70, 90, 130])
        selection_text = input_widgets_config.get('selection_text_color', [240, 240, 240])
        
        from app.views.style import StyleManager
        
        # Calculate label width to ensure alignment
        # Use the longer label text to determine minimum width
        label_font_metrics = QFontMetrics(label_font)
        source_label_text = "Data Source:"
        player_label_text = "Player:"
        # Get label padding from selection config if available
        label_padding = selection_config.get('label_padding', 10)
        label_width = max(
            label_font_metrics.horizontalAdvance(source_label_text),
            label_font_metrics.horizontalAdvance(player_label_text)
        ) + label_padding
        
        selection_row_spacing = selection_config.get('row_spacing', 8)
        
        # Data source combobox (replacing radio buttons for better styling consistency) - MOVED TO TOP
        source_row = QHBoxLayout()
        source_row.setSpacing(selection_row_spacing)
        
        source_label = QLabel("Data Source:")
        source_label.setFont(label_font)
        source_label.setStyleSheet(f"color: rgb({text_color.red()}, {text_color.green()}, {text_color.blue()}); border: none;")
        source_label.setMinimumWidth(label_width)
        source_label.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        source_row.addWidget(source_label)
        
        # Create combobox for data source selection
        self.source_combo = QComboBox()
        self.source_combo.addItem("None")
        self.source_combo.addItem("Active Database")
        self.source_combo.addItem("All Open Databases")
        self.source_combo.addItem("Selected games (Active Database)")
        self.source_combo.addItem("Selected games (All Open Databases)")
        self.source_combo.setCurrentIndex(0)  # Default to "None"
        
        self.source_combo.currentIndexChanged.connect(self._on_source_changed)
        
        # Apply combobox styling using StyleManager (same as player_combo)
        StyleManager.style_comboboxes(
            [self.source_combo],
            self.config,
            combo_text,
            font_family,
            font_size,
            combo_bg,
            combo_border,
            combo_focus,
            selection_bg,
            selection_text,
            border_width=1,
            border_radius=3,
            editable=False
        )
        
        # Set button height to match player combo
        self.source_combo.setMinimumHeight(button_height)
        self.source_combo.setMaximumHeight(button_height)
        
        source_row.addWidget(self.source_combo, 1)  # Use stretch factor like player combo
        source_row.addStretch()
        
        layout.addLayout(source_row)
        
        # Player dropdown row
        player_row = QHBoxLayout()
        player_row.setSpacing(selection_row_spacing)
        
        player_label = QLabel("Player:")
        player_label.setFont(label_font)
        player_label.setStyleSheet(f"color: rgb({text_color.red()}, {text_color.green()}, {text_color.blue()}); border: none;")
        player_label.setMinimumWidth(label_width)
        player_label.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        player_row.addWidget(player_label)
        
        # Player combo box - make non-editable and clickable anywhere to open dropdown
        self.player_combo = QComboBox()
        self.player_combo.currentIndexChanged.connect(self._on_player_selected)
        self.player_combo.activated.connect(self._on_player_activated)  # Fired when user selects from dropdown
        player_row.addWidget(self.player_combo, 1)  # Use stretch factor to make it responsive
        
        # Apply combobox styling using StyleManager
        # StyleManager reads combobox-specific settings (like padding) from centralized config automatically
        StyleManager.style_comboboxes(
            [self.player_combo],
            self.config,
            combo_text,
            font_family,
            font_size,
            combo_bg,
            combo_border,
            combo_focus,
            selection_bg,
            selection_text,
            border_width=1,
            border_radius=3,
            editable=False
        )
        
        # Set button height to match button styling
        self.player_combo.setMinimumHeight(button_height)
        self.player_combo.setMaximumHeight(button_height)

        self._player_pattern_classifier = RegexEditorController(
            self.config,
            case_sensitive=False,
            show_replace=False,
            replacement="",
        )
        self.player_regex_input = RegexPatternLine(
            regex_token_colors(self.config),
            self._player_pattern_classifier.classify,
            object_name="playerRegexPattern",
        )
        self.player_regex_input.setPlaceholderText("Regular expression")
        self.player_regex_input.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.player_regex_input.setVisible(False)
        self.player_regex_input.returnPressed.connect(self._apply_player_regex)
        self._install_player_regex_editor_action()
        self._style_player_regex_input(combo_text, font_family, font_size, combo_bg, combo_border, combo_focus)
        self.player_regex_input.setFixedHeight(int(button_height))
        self.player_regex_input.set_line_metrics(pad_h=self._player_regex_pad_h, border_width=self._player_regex_border_width)
        player_row.addWidget(self.player_regex_input, 1)

        self.player_regex_check = QCheckBox("Regex")
        self.player_regex_check.setToolTip("Match player names with a regular expression.")
        self.player_regex_check.setFont(label_font)
        from app.utils.path_resolver import get_app_resource_path

        StyleManager.style_checkboxes(
            [self.player_regex_check],
            self.config,
            combo_text,
            font_family,
            font_size,
            combo_bg,
            combo_border,
            get_app_resource_path("app/resources/icons/checkmark.svg"),
        )
        self.player_regex_check.toggled.connect(self._on_player_regex_toggled)
        player_row.addWidget(self.player_regex_check)
        self._sync_player_regex_enabled()
        
        # Refresh button removed - dropdown auto-refreshes when databases change
        
        layout.addLayout(player_row)
        
        ph_cfg = player_stats_config.get('placeholder', {})
        act_rgb = ph_cfg.get('text_color', [150, 150, 150])
        act_fs = int(scale_font_size(player_stats_config.get('activity_status_font_size', 10)))
        self._player_stats_activity_label = QLabel()
        self._player_stats_activity_label.setWordWrap(True)
        self._player_stats_activity_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._player_stats_activity_label.setStyleSheet(
            f"color: rgb({int(act_rgb[0])}, {int(act_rgb[1])}, {int(act_rgb[2])});"
            f" font-size: {act_fs}pt; padding: 4px 8px; background: transparent;"
        )
        self._player_stats_activity_label.hide()
        layout.addWidget(self._player_stats_activity_label)
        
        # Store reference to widget
        self.player_selection_widget = container
        
        # Insert at the beginning
        self.content_layout.insertWidget(0, container)
        
        # Add placeholder after player selection (will be shown/hidden as needed)
        self.content_layout.addWidget(self.disabled_placeholder, 0)
        
        # Populate player dropdown if controller is available and source is not None
        # Use QTimer.singleShot to ensure this happens after the UI is fully set up
        if self._stats_controller:
            source_index = self._stats_controller.get_source_selection()
            if source_index != 0:
                QTimer.singleShot(100, lambda: self._stats_controller._schedule_dropdown_update())
    
    def _player_regex_mode(self) -> bool:
        check = getattr(self, "player_regex_check", None)
        return bool(check is not None and check.isChecked())

    def _source_is_none(self) -> bool:
        combo = getattr(self, "source_combo", None)
        if combo is None:
            return True
        try:
            return combo.currentIndex() <= 0
        except RuntimeError:
            return True

    def _sync_player_regex_enabled(self) -> None:
        """A name pattern needs a data source. Until then the field stays inactive."""
        enabled = not self._source_is_none()
        check = getattr(self, "player_regex_check", None)
        field = getattr(self, "player_regex_input", None)
        if check is not None:
            check.setEnabled(enabled)
        if field is not None:
            field.setEnabled(enabled)
        if not enabled:
            self._regex_validation_error = ""

    def _install_player_regex_editor_action(self) -> None:
        editor_cfg = self.config.get("ui", {}).get("dialogs", {}).get("regex_editor", {})
        if not isinstance(editor_cfg, dict):
            editor_cfg = {}
        action_cfg = editor_cfg.get("find_action", {})
        if not isinstance(action_cfg, dict):
            action_cfg = {}
        icon_svg = str(action_cfg.get("icon_svg") or SVG_REGEX)
        tint = action_cfg.get("icon_tint", [200, 200, 200])
        if not isinstance(tint, (list, tuple)) or len(tint) < 3:
            tint = [200, 200, 200]
        px = max(1, int(action_cfg.get("icon_px", 16)))
        icon = QAction(self.player_regex_input)
        icon.setIcon(themed_icon_from_svg(icon_svg, tint))
        icon.setToolTip(str(editor_cfg.get("open_tooltip", "Edit regular expression")))
        icon.triggered.connect(self._open_player_regex_editor)
        icon.setVisible(True)
        self._player_regex_action = icon
        self.player_regex_input.set_editor_action(icon, px)

    def _style_player_regex_input(
        self,
        text_color: List[int],
        font_family: str,
        font_size: float,
        bg_color: List[int],
        border_color: List[int],
        focus_border: List[int],
    ) -> None:
        line_edit = self.config.get("ui", {}).get("styles", {}).get("line_edit", {})
        if not isinstance(line_edit, dict):
            line_edit = {}
        padding = line_edit.get("padding", [8, 4])
        pad_h = int(padding[0]) if isinstance(padding, list) and padding else 8
        border_width = int(line_edit.get("border_width", 1))
        sheet = generate_line_edit_stylesheet(
            self.config,
            text_color,
            font_family,
            font_size,
            bg_color,
            border_color,
            focus_border,
            border_width=border_width,
            border_radius=int(line_edit.get("border_radius", 3)),
            padding=[0, 0],
            hover_border_offset=int(line_edit.get("hover_border_offset", 20)),
            disabled_brightness_factor=float(line_edit.get("disabled_brightness_factor", 0.5)),
        ).replace("QLineEdit", "QPlainTextEdit#playerRegexPattern")
        font = self.player_regex_input.font()
        font.setFamily(font_family)
        font.setPointSizeF(float(font_size))
        self.player_regex_input.set_line_style(sheet, font)
        self._player_regex_pad_h = pad_h
        self._player_regex_border_width = border_width

    def _on_player_regex_toggled(self, checked: bool) -> None:
        """Swap the name list for a pattern field. Stats update when the pattern is applied."""
        self.player_combo.setVisible(not checked)
        self.player_regex_input.setVisible(checked)
        self.player_regex_input.set_highlighting(checked)
        if checked:
            self._apply_player_regex()
            return
        self._regex_validation_error = ""
        if self._stats_controller:
            self._stats_controller.set_player_selection(None)
        self._sync_player_stats_activity_label()

    def _apply_player_regex(self) -> None:
        """Use the pattern for statistics. Invalid patterns stay on the status line."""
        if not self._player_regex_mode() or self._source_is_none():
            return
        pattern = self.player_regex_input.text()
        error = DatabaseSearchService.regex_pattern_error(pattern)
        self._regex_validation_error = error
        if not self._stats_controller:
            self._sync_player_stats_activity_label()
            return
        if error:
            self._stats_controller.set_player_selection(None)
            self._sync_player_stats_activity_label()
            return
        self._stats_controller.set_player_selection(pattern, name_is_regex=True)

    def _open_player_regex_editor(self) -> None:
        if self._source_is_none() or not self.player_regex_input.isEnabled():
            return
        # The selection frame paints a border on every QFrame. Parenting the
        # editor there would draw that border through the dialog.
        result = edit_regex(
            self.config,
            pattern=self.player_regex_input.text(),
            replacement="",
            case_sensitive=False,
            show_replace=False,
            parent=self.window(),
        )
        if result is None:
            return
        self.player_regex_input.setText(result.pattern)
        self.player_regex_input.set_highlighting(True)
        self._apply_player_regex()

    def _on_player_activated(self, index: int) -> None:
        """Handle player selection from dropdown (user clicked on item)."""
        if index < 0:
            return
        self._on_player_selected(index)
    
    def _on_player_selected(self, index: int = -1) -> None:
        """Handle player selection from combo box."""
        if self._player_regex_mode():
            return
        if not self._stats_controller or not hasattr(self, 'player_combo') or not self.player_combo:
            return
        
        # Get selected index if not provided
        if index == -1:
            index = self.player_combo.currentIndex()
        
        if index == -1 or index < 0:
            # Check if there's text in the editable field
            text = self.player_combo.currentText()
            if text and " (" in text:
                # Extract player name from display text
                player_name = text.split(" (")[0].strip()
                if player_name:
                    # Find matching item
                    for i in range(self.player_combo.count()):
                        item_data = self.player_combo.itemData(i)
                        if item_data == player_name:
                            index = i
                            break
                    if index >= 0:
                        # Temporarily disconnect to avoid recursion
                        self.player_combo.currentIndexChanged.disconnect()
                        self.player_combo.setCurrentIndex(index)
                        self.player_combo.currentIndexChanged.connect(self._on_player_selected)
            
            if index == -1 or index < 0:
                # Clear selection - call controller method
                self._stats_controller.set_player_selection(None)
                return
        
        # Get player name from combo box data
        player_name = self.player_combo.itemData(index)
        if not player_name:
            # Fallback: extract from display text
            display_text = self.player_combo.itemText(index)
            if " (" in display_text:
                player_name = display_text.split(" (")[0]
            else:
                player_name = display_text.strip()
        
        # Call controller method to handle player selection
        if player_name:
            self._stats_controller.set_player_selection(player_name)
    
    def _apply_button_styling(self, button: QPushButton, error_pattern_button: bool = False) -> None:
        """Apply standard button styling from config using StyleManager.
        
        Args:
            button: The button to style.
            error_pattern_button: If True, use error_patterns button config instead of default button config.
        """
        ui_config = self.config.get('ui', {})
        detail_config = ui_config.get('panels', {}).get('detail', {})
        player_stats_config = detail_config.get('player_stats', {})
        tabs_config = detail_config.get('tabs', {})
        
        # Get button config - use error_patterns button config if specified, otherwise default button config
        if error_pattern_button:
            error_patterns_config = player_stats_config.get('error_patterns', {})
            button_config = error_patterns_config.get('button', {})
            # Fallback to default button config if error_patterns button config not found
            if not button_config:
                button_config = player_stats_config.get('button', {})
        else:
            button_config = player_stats_config.get('button', {})
        
        # Get base background color from view (pane_background)
        pane_bg = tabs_config.get('pane_background', [40, 40, 45])
        button_height = button_config.get('height', 28)
        border_color = button_config.get('border_color', [60, 60, 65])
        
        # Calculate background offset from button_config if available
        # If button_config has explicit background_color, calculate offset from pane_bg
        button_bg_color = button_config.get('background_color', [50, 50, 55])
        default_background_offset = button_config.get('background_offset', 20)
        background_offset = button_bg_color[0] - pane_bg[0] if button_bg_color[0] > pane_bg[0] else default_background_offset
        
        bg_color_list = [pane_bg[0], pane_bg[1], pane_bg[2]]
        border_color_list = [border_color[0], border_color[1], border_color[2]]
        
        # Calculate minimum width for "View 99999 →" (5 digits) to ensure consistent button widths
        # Get font settings from unified config
        styles_config = ui_config.get('styles', {})
        button_style_config = styles_config.get('button', {})
        from app.utils.font_utils import resolve_font_family, scale_font_size
        font_family = resolve_font_family(button_style_config.get('font_family', 'Helvetica Neue'))
        font_size = scale_font_size(button_style_config.get('font_size', 11))
        button_font = QFont(font_family, int(font_size))
        font_metrics = QFontMetrics(button_font)
        # Calculate width for "View 99999 →" (5 digits) plus padding
        max_text = "View 99999 →"
        text_width = font_metrics.horizontalAdvance(max_text)
        padding = button_style_config.get('padding', 5)
        # Get border width from button config if available, otherwise use default
        border_width = button_config.get('border_width', 1)
        min_button_width = text_width + (padding * 2) + (border_width * 2)
        
        # Apply button styling using StyleManager (uses unified config)
        from app.views.style import StyleManager
        StyleManager.style_buttons(
            [button],
            self.config,
            bg_color_list,
            border_color_list,
            background_offset=background_offset,
            min_height=button_height,
            min_width=min_button_width
        )
        # Set max height manually (StyleManager doesn't support max_height)
        button.setMaximumHeight(button_height)

    @staticmethod
    def _html_escape(s: str) -> str:
        """Escape for use inside HTML content."""
        return (
            s.replace("&", "&amp;")
            .replace("<", "&lt;")
            .replace(">", "&gt;")
            .replace('"', "&quot;")
        )

    def _build_two_line_html(
        self,
        title: str,
        detail: str,
        section_config: Dict[str, Any],
        label_font: QFont,
        value_font: QFont,
        text_color: QColor,
    ) -> str:
        """Build rich-text HTML for the two-line block so the inter-line gap is one fixed margin."""
        fm = QFontMetrics(label_font)
        gap_factor = float(section_config.get("two_line_gap_factor", 0.15))
        gap_px = max(0, int(fm.lineSpacing() * gap_factor))
        r, g, b = text_color.red(), text_color.green(), text_color.blue()
        color = f"rgb({r},{g},{b})"
        font_family = label_font.family()
        size1 = label_font.pointSize() if label_font.pointSize() > 0 else 11
        size2 = value_font.pointSize() if value_font.pointSize() > 0 else 11
        p1 = f'<p style="margin:0; padding:0; font-family:\'{font_family}\'; font-size:{size1}pt; color:{color};">{self._html_escape(title)}</p>'
        if not detail:
            return p1
        margin_top = f"margin-top:{gap_px}px;"
        p2 = f'<p style="margin:0; padding:0; {margin_top} font-family:\'{font_family}\'; font-size:{size2}pt; color:{color};">{self._html_escape(detail)}</p>'
        return p1 + p2

    def _create_two_line_text_column(
        self,
        title_text: str,
        detail_text: str,
        label_font: QFont,
        value_font: QFont,
        text_color: QColor,
        section_config: Dict[str, Any],
        wrap_title: bool = True,
        wrap_detail: bool = False,
    ) -> Tuple[QVBoxLayout, QLabel, QLabel]:
        """Create a single label with two lines (rich text) so the inter-line gap is one fixed CSS margin.
        Row height is capped at two lines so all cards (Games by Performance and Error Patterns) match.
        """
        text_column = QVBoxLayout()
        text_column.setContentsMargins(0, 0, 0, 0)

        fm_title = QFontMetrics(label_font)
        fm_detail = QFontMetrics(value_font)
        gap_factor = float(section_config.get("two_line_gap_factor", 0.15))
        gap_px = max(0, int(fm_title.lineSpacing() * gap_factor))
        two_line_height = fm_title.lineSpacing() + gap_px + fm_detail.lineSpacing()

        html = self._build_two_line_html(
            title_text, detail_text, section_config, label_font, value_font, text_color
        )
        block_label = QLabel()
        block_label.setTextFormat(Qt.TextFormat.RichText)
        block_label.setWordWrap(wrap_title)
        block_label.setText(html)
        block_label.setStyleSheet(
            "border: none; background: transparent; padding: 0; margin: 0;"
        )
        block_label.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        block_label.setFixedHeight(two_line_height)
        text_column.addWidget(block_label)

        return text_column, block_label, block_label
    
    def _create_indicator_item_row(
        self,
        title_text: str,
        detail_text: str,
        indicator_color: List[int],
        label_font: QFont,
        value_font: QFont,
        text_color: QColor,
        bg_color: QColor,
        border_color: QColor,
        section_config: Dict[str, Any],
        button_text: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Create a standardized indicator + two-line-text + button row used by multiple cards."""
        # Layout config
        item_margins = section_config.get("item_margins", [8, 6, 8, 6])
        item_spacing = section_config.get("item_spacing", 8)
        button_column_spacing = section_config.get("button_column_spacing", 8)
        severity_indicator_config = section_config.get("severity_indicator", {})
        indicator_size = severity_indicator_config.get("size", [12, 12])
        indicator_border_radius = severity_indicator_config.get("border_radius", 6)
        indicator_border_width = int(severity_indicator_config.get("border_width", 1))

        # Root item frame
        item = QFrame()
        item.setFrameShape(QFrame.Shape.NoFrame)
        item.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        item.setMinimumWidth(0)
        item.setMaximumWidth(16777215)

        row = QHBoxLayout(item)
        row.setSpacing(button_column_spacing)
        row.setContentsMargins(item_margins[0], item_margins[1], item_margins[2], item_margins[3])
        row.setSizeConstraint(QHBoxLayout.SizeConstraint.SetNoConstraint)

        # Left column: indicator + two-line text
        left_column = QHBoxLayout()
        left_column.setSpacing(item_spacing)
        left_column.setContentsMargins(0, 0, 0, 0)

        indicator = QWidget()
        indicator.setFixedSize(indicator_size[0], indicator_size[1])
        bw = max(0, int(indicator_border_width))
        border_css = (
            f"border: {bw}px solid rgb({border_color.red()}, {border_color.green()}, {border_color.blue()});"
            if bw > 0
            else "border: none;"
        )
        indicator.setStyleSheet(f"""
            QWidget {{
                background-color: rgb({indicator_color[0]}, {indicator_color[1]}, {indicator_color[2]});
                {border_css}
                border-radius: {indicator_border_radius}px;
            }}
        """)
        left_column.addWidget(indicator)

        text_column, title_label, detail_label = self._create_two_line_text_column(
            title_text,
            detail_text,
            label_font,
            value_font,
            text_color,
            section_config,
            wrap_title=True,
            wrap_detail=False,
        )
        text_column.setAlignment(Qt.AlignmentFlag.AlignTop)
        left_column.addLayout(text_column, 1)

        row.addLayout(left_column, 1)

        # Right column: button (optional)
        button: Optional[QPushButton] = None
        if button_text:
            button = QPushButton(button_text)
            self._apply_button_styling(button, error_pattern_button=True)
            button.setSizePolicy(QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Minimum)
            row.addWidget(button, 0, Qt.AlignmentFlag.AlignVCenter)

        return {
            "item": item,
            "button": button,
            "title_label": title_label,
            "detail_label": detail_label,
        }
    
    def _on_source_changed(self, index: int = -1) -> None:
        """Handle data source combobox change."""
        if not self._stats_controller:
            return
        
        # Get selected index if not provided
        if index < 0:
            index = self.source_combo.currentIndex()
        
        # Call controller method to handle source selection.
        # A theme rebuild sets the same source again, and the controller then
        # ignores it. Enable Regex from the combo either way.
        self._stats_controller.set_source_selection(index)
        self._sync_player_regex_enabled()
        self._sync_player_stats_activity_label()
    
    
    def _on_players_ready(self, players_with_analyzed: List[Tuple[str, int, int]]) -> None:
        """Handle players ready from controller signal."""
        # Check if view still exists and combo box is available
        try:
            has_combo_attr = hasattr(self, 'player_combo')
            if not has_combo_attr:
                return
            
            combo_value = getattr(self, 'player_combo', None)
            if combo_value is None:
                return
            
            # Try to access a method to verify the widget is still valid
            try:
                # This will raise RuntimeError if the widget has been deleted
                combo_value.count()
            except RuntimeError:
                return
        except RuntimeError:
            # View might be destroyed
            return
        
        # Temporarily disconnect signal to prevent auto-selection
        try:
            self.player_combo.currentIndexChanged.disconnect()
        except (RuntimeError, TypeError):
            pass
        
        # Store current selection from controller
        current_player = self._stats_controller.get_current_player() if self._stats_controller else None
        current_index = self.player_combo.currentIndex()
        
        # Clear and repopulate dropdown
        try:
            self.player_combo.clear()
        except RuntimeError:
            return
        
        # If no players found, show placeholder and return.
        # A regex selection is not a dropdown name, so a refresh must leave it alone.
        if not players_with_analyzed:
            if self._player_regex_mode():
                self.player_combo.currentIndexChanged.connect(self._on_player_selected)
                return
            # Clear player selection in controller if one was set
            if self._stats_controller and self._stats_controller.get_current_player():
                self._stats_controller.set_player_selection(None)
            # Reconnect signal
            self.player_combo.currentIndexChanged.connect(self._on_player_selected)
            self.player_combo.setCurrentIndex(-1)
            self._stats_recalculation_ui_pending = False
            self._sync_player_stats_activity_label()
            self._clear_stats_sections()
            # Show placeholder indicating no players with at least 2 analyzed games
            placeholder_text = self.player_stats_config.get(
                'placeholder_text_no_analyzed_players',
                'No players with at least 2 analyzed games found in selected database(s).'
            )
            self._set_disabled_placeholder_visible(True, placeholder_text)
            return
        
        # Track if current player still exists and what their new counts are
        current_player_found = False
        current_player_analyzed = 0
        current_player_total = 0
        
        try:
            for player_name, game_count, analyzed_count in players_with_analyzed:
                display_text = f"{player_name} ({analyzed_count} analyzed, {game_count} total)"
                self.player_combo.addItem(display_text, player_name)
                
                if current_player and player_name == current_player and not self._player_regex_mode():
                    current_player_found = True
                    current_player_analyzed = analyzed_count
                    current_player_total = game_count
            
            # Reconnect signal
            self.player_combo.currentIndexChanged.connect(self._on_player_selected)
            
            # Hide placeholder since we have players
            self._set_disabled_placeholder_visible(False)
            
            # Restore selection or update if player still exists
            if current_player_found:
                # Find the index of the current player
                index = self.player_combo.findData(current_player)
                if index != -1:
                    # Temporarily disconnect to avoid triggering selection
                    try:
                        self.player_combo.currentIndexChanged.disconnect()
                    except (RuntimeError, TypeError):
                        pass
                    self.player_combo.setCurrentIndex(index)
                    self.player_combo.currentIndexChanged.connect(self._on_player_selected)
                    
                    # Update the item text silently if counts changed
                    current_text = self.player_combo.currentText()
                    expected_text = f"{current_player} ({current_player_analyzed} analyzed, {current_player_total} total)"
                    if current_text != expected_text:
                        self.player_combo.setItemText(index, expected_text)
            elif current_player and not self._player_regex_mode():
                # Player no longer in list, clear selection
                self.player_combo.setCurrentIndex(-1)
                self._stats_controller.set_player_selection(None) if self._stats_controller else None
                self._stats_recalculation_ui_pending = False
                self._sync_player_stats_activity_label()
                self._set_disabled_placeholder_visible(True, self.placeholder_text_no_player)
                self._clear_stats_sections()
            elif self._player_regex_mode():
                self.player_combo.setCurrentIndex(-1)
            else:
                # No previous selection, ensure combo is empty and show placeholder
                self.player_combo.setCurrentIndex(-1)
                self._set_disabled_placeholder_visible(True, self.placeholder_text_no_player)
        except RuntimeError:
            # View might be destroyed during update
            return
    
    def _on_player_selection_cleared(self) -> None:
        """Handle player selection cleared from controller."""
        if hasattr(self, 'player_combo') and self.player_combo:
            try:
                self.player_combo.currentIndexChanged.disconnect()
            except (RuntimeError, TypeError):
                pass
            self.player_combo.setCurrentIndex(-1)
            self.player_combo.currentIndexChanged.connect(self._on_player_selected)
        self._stats_recalculation_ui_pending = False
        self._sync_player_stats_activity_label()
        self._clear_stats_sections()
        if self._source_is_none():
            self._regex_validation_error = ""
            self._set_disabled_placeholder_visible(True, self.placeholder_text_no_source)
            return
        if self._player_regex_mode() and self._regex_validation_error:
            self._set_disabled_placeholder_visible(False)
            return
        self._set_disabled_placeholder_visible(True, self.placeholder_text_no_player)
    
    def _on_source_selection_changed(self, index: int) -> None:
        """Handle source selection changed from controller."""
        if index == 0:
            # "None" selected - clear player dropdown and stats
            if hasattr(self, 'player_combo') and self.player_combo:
                try:
                    self.player_combo.currentIndexChanged.disconnect()
                except (RuntimeError, TypeError):
                    pass
                self.player_combo.clear()
                self.player_combo.currentIndexChanged.connect(self._on_player_selected)
            self._clear_stats_sections()
            self._set_disabled_placeholder_visible(True, self.placeholder_text_no_source)
        else:
            # Show loading placeholder to prevent layout shift while dropdown is being populated
            loading_text = self.player_stats_config.get(
                'placeholder_text_loading',
                'Loading players...'
            )
            self._set_disabled_placeholder_visible(True, loading_text)
        self._sync_player_regex_enabled()
        self._sync_player_stats_activity_label()
    
    
    def _create_analysis_coverage_banner(self, analyzed_count: int, total_count: int,
                                        text_color: QColor, label_font: QFont,
                                        bg_color: QColor, border_color: QColor) -> QWidget:
        """Create banner showing analysis coverage."""
        # Get config
        ui_config = self.config.get('ui', {})
        panel_config = ui_config.get('panels', {}).get('detail', {})
        player_stats_config = panel_config.get('player_stats', {})
        coverage_config = player_stats_config.get('analysis_coverage', {})
        colors_config = coverage_config.get('colors', {})
        thresholds = coverage_config.get('thresholds', {})
        
        # Calculate percentage
        percentage = (analyzed_count / total_count * 100) if total_count > 0 else 0
        
        # Determine color based on coverage
        if percentage >= thresholds.get('good_coverage_percent', 80):
            indicator_color = QColor(*colors_config.get('good_coverage', [100, 200, 100]))
        elif percentage >= thresholds.get('moderate_coverage_percent', 50):
            indicator_color = QColor(*colors_config.get('moderate_coverage', [255, 200, 100]))
        else:
            indicator_color = QColor(*colors_config.get('low_coverage', [255, 150, 150]))
        
        # Create banner frame
        banner = QFrame()
        banner_margins = coverage_config.get('banner_margins', [10, 8, 10, 8])
        banner_spacing = coverage_config.get('banner_spacing', 5)
        banner_bg = QColor(*coverage_config.get('banner_background_color', [45, 45, 50]))
        banner_border = QColor(*coverage_config.get('banner_border_color', [60, 60, 65]))
        banner_text_color = QColor(*coverage_config.get('banner_text_color', [200, 200, 200]))
        banner_font_size = coverage_config.get('banner_font_size', 10)
        
        banner.setStyleSheet(f"""
            QFrame {{
                background-color: rgb({banner_bg.red()}, {banner_bg.green()}, {banner_bg.blue()});
                border: 1px solid rgb({banner_border.red()}, {banner_border.green()}, {banner_border.blue()});
                border-radius: 5px;
            }}
        """)
        
        layout = QHBoxLayout(banner)
        layout.setContentsMargins(banner_margins[0], banner_margins[1], banner_margins[2], banner_margins[3])
        layout.setSpacing(banner_spacing)
        
        # Create small colored indicator widget
        indicator_size = coverage_config.get('indicator_size', [12, 12])
        indicator = QWidget()
        indicator.setFixedSize(indicator_size[0], indicator_size[1])
        indicator.setStyleSheet(f"""
            QWidget {{
                background-color: rgb({indicator_color.red()}, {indicator_color.green()}, {indicator_color.blue()});
                border: 1px solid rgb({border_color.red()}, {border_color.green()}, {border_color.blue()});
            }}
        """)
        layout.addWidget(indicator)
        
        # Create text label
        text = QLabel(f"Statistics based on {analyzed_count} analyzed games ({analyzed_count}/{total_count} total)")
        text.setFont(label_font)
        text.setStyleSheet(f"""
            QLabel {{
                color: rgb({banner_text_color.red()}, {banner_text_color.green()}, {banner_text_color.blue()});
                font-size: {banner_font_size}pt;
            }}
        """)
        layout.addWidget(text)
        layout.addStretch()
        
        return banner
    
    def _create_overview_widget(self, stats: "AggregatedPlayerStats",
                               text_color: QColor, label_font: QFont, value_font: QFont,
                               bg_color: QColor, border_color: QColor,
                               widgets_config: Dict[str, Any]) -> QWidget:
        """Create overview statistics widget."""
        border_radius = widgets_config.get('border_radius', 5)
        section_margins = widgets_config.get('section_margins', [10, 10, 10, 10])
        section_spacing = widgets_config.get('section_spacing', 8)
        grid_spacing = widgets_config.get('grid_spacing', 5)
        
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
        
        # Statistics grid
        # Use 3 columns: labels (left), stretch (flexible space), values (right)
        grid = QGridLayout()
        grid.setSpacing(grid_spacing)
        # Make columns responsive to width - label column takes minimum needed, stretch column is flexible, value column fixed
        ui_config = self.config.get('ui', {})
        panel_config = ui_config.get('panels', {}).get('detail', {})
        player_stats_config = panel_config.get('player_stats', {})
        grid_config = player_stats_config.get('grid', {})
        label_col_min_width = grid_config.get('label_column_minimum_width', 150)
        value_col_min_width = grid_config.get('value_column_minimum_width', 100)
        grid.setColumnStretch(0, 0)  # Label column - no stretch, use minimum width
        grid.setColumnStretch(1, 1)  # Stretch column - flexible space between labels and values (will shrink first)
        grid.setColumnStretch(2, 0)  # Value column - no stretch, use minimum width
        # Use preferred width hints instead of minimum widths to allow shrinking when needed
        # The stretch column will collapse first when width is reduced
        grid.setColumnMinimumWidth(0, 0)  # Allow labels to shrink if needed
        grid.setColumnMinimumWidth(1, 0)  # No minimum for stretch column - this will collapse first
        grid.setColumnMinimumWidth(2, 0)  # Allow values to shrink if needed
        
        # Allow widget to expand horizontally to use available space
        # This ensures KPIs can move to the left when width is reduced
        # Overview is a compact KPI block; it should never absorb leftover viewport height.
        widget.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        # Set minimum width to 0 to allow proper shrinking
        widget.setMinimumWidth(0)
        
        # Total Games
        self._add_stat_row(grid, 0, "Total Games:", str(stats.total_games), label_font, value_font, text_color)
        # Win Rate
        self._add_stat_row(grid, 1, "Win Rate:", f"{stats.win_rate:.1f}%", label_font, value_font, text_color)
        # Wins/Draws/Losses
        self._add_stat_row(grid, 2, "Record:", f"{stats.wins}-{stats.draws}-{stats.losses}", label_font, value_font, text_color)
        # Average Accuracy (include per-game min/max if available)
        accuracy = stats.player_stats.accuracy if stats.player_stats.accuracy is not None else 0.0
        min_acc = getattr(stats, "min_accuracy", None)
        max_acc = getattr(stats, "max_accuracy", None)
        if min_acc is not None and max_acc is not None and stats.analyzed_games > 1:
            accuracy_text = f"{accuracy:.1f}% (Min: {min_acc:.1f}%, Max: {max_acc:.1f}%)"
        else:
            accuracy_text = f"{accuracy:.1f}%"
        self._add_stat_row(
            grid, 3, "Average Accuracy:", accuracy_text, label_font, value_font, text_color,
            kpi_id="accuracy", kpi_value=float(accuracy), kpi_display=f"{accuracy:.1f}%",
        )
        # Estimated Elo
        est_elo = stats.player_stats.estimated_elo if stats.player_stats.estimated_elo is not None else 0
        self._add_stat_row(
            grid, 4, "Estimated Elo:", str(est_elo), label_font, value_font, text_color,
            kpi_id="estimated_elo", kpi_value=float(est_elo), kpi_display=str(est_elo),
        )
        # Average CPL (include per-game min/max if available)
        avg_cpl = stats.player_stats.average_cpl if stats.player_stats.average_cpl is not None else 0.0
        min_acpl = getattr(stats, "min_acpl", None)
        max_acpl = getattr(stats, "max_acpl", None)
        if min_acpl is not None and max_acpl is not None and stats.analyzed_games > 1:
            cpl_text = f"{avg_cpl:.1f} (Min: {min_acpl:.1f}, Max: {max_acpl:.1f})"
        else:
            cpl_text = f"{avg_cpl:.1f}"
        self._add_stat_row(
            grid, 5, "Average CPL:", cpl_text, label_font, value_font, text_color,
            kpi_id="average_cpl", kpi_value=float(avg_cpl), kpi_display=f"{avg_cpl:.1f}",
        )
        # Best Move % (include per-game min/max if available)
        best_move_pct = stats.player_stats.best_move_percentage if stats.player_stats.best_move_percentage is not None else 0.0
        min_best = getattr(stats, "min_best_move_pct", None)
        max_best = getattr(stats, "max_best_move_pct", None)
        if min_best is not None and max_best is not None and stats.analyzed_games > 1:
            best_text = f"{best_move_pct:.1f}% (Min: {min_best:.1f}%, Max: {max_best:.1f}%)"
        else:
            best_text = f"{best_move_pct:.1f}%"
        self._add_stat_row(grid, 6, "Best Move %:", best_text, label_font, value_font, text_color)
        # Top 3 Move % (include per-game min/max if available)
        top3_move_pct = stats.player_stats.top3_move_percentage if stats.player_stats.top3_move_percentage is not None else 0.0
        min_top3 = getattr(stats, "min_top3_move_pct", None)
        max_top3 = getattr(stats, "max_top3_move_pct", None)
        if min_top3 is not None and max_top3 is not None and stats.analyzed_games > 1:
            top3_text = f"{top3_move_pct:.1f}% (Min: {min_top3:.1f}%, Max: {max_top3:.1f}%)"
        else:
            top3_text = f"{top3_move_pct:.1f}%"
        self._add_stat_row(grid, 7, "Top 3 Move %:", top3_text, label_font, value_font, text_color)
        # Blunder Rate (include per-game min/max if available)
        blunder_rate = stats.player_stats.blunder_rate if stats.player_stats.blunder_rate is not None else 0.0
        min_blunder = getattr(stats, "min_blunder_rate", None)
        max_blunder = getattr(stats, "max_blunder_rate", None)
        if min_blunder is not None and max_blunder is not None and stats.analyzed_games > 1:
            blunder_text = f"{blunder_rate:.1f}% (Min: {min_blunder:.1f}%, Max: {max_blunder:.1f}%)"
        else:
            blunder_text = f"{blunder_rate:.1f}%"
        self._add_stat_row(
            grid, 8, "Blunder Rate:", blunder_text, label_font, value_font, text_color,
            kpi_id="blunder_rate", kpi_value=float(blunder_rate), kpi_display=f"{blunder_rate:.1f}%",
        )
        clock_stats = getattr(stats, "clock_stats", None)
        clock_cfg = player_stats_config["clock_stats"]
        if clock_stats is not None and clock_stats.games_with_clock >= int(clock_cfg["min_games_with_clock"]):
            labels = clock_cfg["labels"]
            self._add_stat_row(
                grid, 9, f"{labels['games_with_clock']}:", str(clock_stats.games_with_clock),
                label_font, value_font, text_color,
            )
            if clock_stats.critical_accuracy is not None:
                critical_text = f"{clock_stats.critical_accuracy:.1f}%"
                self._add_stat_row(
                    grid, 10, f"{labels['critical_accuracy']}:", critical_text,
                    label_font, value_font, text_color,
                )
        
        # The grid itself has a stretch column between labels and values for flexible spacing
        # The grid widget will expand to fill available space, and the stretch column will shrink when width is reduced
        # Create a widget to hold the grid that can expand
        grid_widget = QWidget()
        # Remove any default styling that might add borders
        grid_widget.setStyleSheet("QWidget { border: none; background: transparent; }")
        grid_widget.setLayout(grid)
        grid_widget.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        # Set minimum width to 0 so it can shrink when needed
        grid_widget.setMinimumWidth(0)
        
        layout.addWidget(grid_widget)  # Grid widget expands to fill available space
        
        return widget

    def _apply_tree_height_control_icons(
        self,
        *,
        decrease_btn: QToolButton,
        increase_btn: QToolButton,
        tint_rgb: List[int],
        zoom_in_svg: str,
        zoom_out_svg: str,
        icon_px: int,
        button_style_cfg: Dict[str, Any],
    ) -> None:
        for b in (decrease_btn, increase_btn):
            b.setText("")
            b.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
            b.setIconSize(QSize(icon_px, icon_px))
            b.setAutoRaise(False)

        # Style: match other Player Stats buttons (hover/pressed/disabled) using config.
        try:
            bg = button_style_cfg.get("background_color", [50, 50, 55])
            hover_bg = button_style_cfg.get("hover_background_color", bg)
            border = button_style_cfg.get("border_color", [60, 60, 65])
            border_w = int(button_style_cfg.get("border_width", 1))
            radius = int(button_style_cfg.get("border_radius", 4))
            pad = button_style_cfg.get("padding", [6, 4])
            pad_h = int(pad[0]) if isinstance(pad, list) and len(pad) >= 1 else 6
            pad_v = int(pad[1]) if isinstance(pad, list) and len(pad) >= 2 else 4
            hover_text = button_style_cfg.get("hover_text_color", tint_rgb)

            bg_rgb = f"rgb({int(bg[0])}, {int(bg[1])}, {int(bg[2])})"
            hover_bg_rgb = f"rgb({int(hover_bg[0])}, {int(hover_bg[1])}, {int(hover_bg[2])})"
            border_rgb = f"rgb({int(border[0])}, {int(border[1])}, {int(border[2])})"
            hover_text_rgb = f"rgb({int(hover_text[0])}, {int(hover_text[1])}, {int(hover_text[2])})"

            ss = "\n".join(
                [
                    "QToolButton {",
                    f"  background-color: {bg_rgb};",
                    f"  border: {border_w}px solid {border_rgb};",
                    f"  border-radius: {radius}px;",
                    f"  padding: {pad_v}px {pad_h}px;",
                    "}",
                    "QToolButton:hover {",
                    f"  background-color: {hover_bg_rgb};",
                    f"  color: {hover_text_rgb};",
                    "}",
                    "QToolButton:pressed {",
                    f"  background-color: {hover_bg_rgb};",
                    "}",
                    "QToolButton:disabled {",
                    "  opacity: 0.45;",
                    "}",
                ]
            )
            decrease_btn.setStyleSheet(ss)
            increase_btn.setStyleSheet(ss)
        except Exception:
            pass

        decrease_btn.setIcon(themed_icon_from_svg(zoom_out_svg, tint_rgb))
        increase_btn.setIcon(themed_icon_from_svg(zoom_in_svg, tint_rgb))

    def _create_top_games_widget(self, stats: "AggregatedPlayerStats",
                                 text_color: QColor, label_font: QFont, value_font: QFont,
                                 bg_color: QColor, border_color: QColor,
                                 widgets_config: Dict[str, Any]) -> QWidget:
        """Create 'Games by Performance' widget with Best/Worst sub-cards and View buttons."""
        widget = QWidget()
        border_radius = widgets_config.get('border_radius', 5)
        section_margins = widgets_config.get('section_margins', [10, 10, 10, 10])
        section_spacing = widgets_config.get('section_spacing', 8)

        widget.setStyleSheet(f"""
            QWidget {{
                background-color: rgb({bg_color.red()}, {bg_color.green()}, {bg_color.blue()});
                border: 1px solid rgb({border_color.red()}, {border_color.green()}, {border_color.blue()});
                border-radius: {border_radius}px;
            }}
        """)

        layout = QVBoxLayout(widget)
        # Match error patterns card: ensure bottom padding is at least top padding
        bottom_margin = max(section_margins[1], section_margins[3])
        layout.setContentsMargins(section_margins[0], section_margins[1], section_margins[2], bottom_margin)
        layout.setSpacing(section_spacing)

        # Store reference for responsive handling
        self._top_games_widget = widget
        self._top_games_items = []

        # Determine how many best/worst games are available (may be less than configured max)
        best_count = 0
        worst_count = 0
        best_min_acc: Optional[float] = None
        best_max_acc: Optional[float] = None
        worst_min_acc: Optional[float] = None
        worst_max_acc: Optional[float] = None

        ui_config = self.config.get('ui', {})
        panel_config = ui_config.get('panels', {}).get('detail', {})
        player_stats_config = panel_config.get('player_stats', {})
        error_patterns_config = player_stats_config.get('error_patterns', {})
        top_games_config = player_stats_config.get('top_games', {})
        max_best = int(top_games_config.get('max_best', 3))
        max_worst = int(top_games_config.get('max_worst', 3))

        if self._stats_controller and stats:
            try:
                best_count, best_min_acc, best_max_acc = self._stats_controller.get_top_best_games_summary(max_best)
                worst_count, worst_min_acc, worst_max_acc = self._stats_controller.get_top_worst_games_summary(max_worst, max_best)
            except Exception:
                best_count = 0
                worst_count = 0
                best_min_acc = best_max_acc = None
                worst_min_acc = worst_max_acc = None

        # Reuse the exact layout pattern of error pattern items, including indicator dots.
        # Best games sub-card
        severity_indicator_config = error_patterns_config.get('severity_indicator', {})
        severity_colors_config = severity_indicator_config.get('colors', {})
        # Use a "low" (typically greenish) severity color for best games
        best_color = severity_colors_config.get('low', [120, 200, 120])
        indicator_size = severity_indicator_config.get('size', [12, 12])
        indicator_border_radius = severity_indicator_config.get('border_radius', 6)

        if best_min_acc is not None and best_max_acc is not None:
            best_detail_text = (
                f"(lowest CPL, Accuracy {best_min_acc:.1f}–{best_max_acc:.1f}%, {best_count} game(s))"
            )
        else:
            best_detail_text = f"(lowest CPL, {best_count} game(s))"
        best_button_text = f"View {best_count} →" if best_count > 0 else "View →"

        best_row_data = self._create_indicator_item_row(
            title_text="Best Games",
            detail_text=best_detail_text,
            indicator_color=best_color,
            label_font=label_font,
            value_font=value_font,
            text_color=text_color,
            bg_color=bg_color,
            border_color=border_color,
            section_config=error_patterns_config,
            button_text=best_button_text,
        )
        best_item = best_row_data["item"]
        best_button = best_row_data["button"]

        if best_count > 0 and self._on_open_best_games_in_search_results:
            best_button.clicked.connect(lambda checked=False: self._on_open_best_games_in_search_results())
        else:
            best_button.setEnabled(False)
        layout.addWidget(best_item)
        # Register for responsive button visibility updates
        self._top_games_items.append({'button': best_button})

        # Worst games sub-card
        # Use the "critical" (red) severity color for worst games
        worst_color = severity_colors_config.get('critical', [255, 100, 100])

        if worst_min_acc is not None and worst_max_acc is not None:
            worst_detail_text = (
                f"(highest CPL, Accuracy {worst_min_acc:.1f}–{worst_max_acc:.1f}%, {worst_count} game(s))"
            )
        else:
            worst_detail_text = f"(highest CPL, {worst_count} game(s))"
        worst_button_text = f"View {worst_count} →" if worst_count > 0 else "View →"

        worst_row_data = self._create_indicator_item_row(
            title_text="Worst Games",
            detail_text=worst_detail_text,
            indicator_color=worst_color,
            label_font=label_font,
            value_font=value_font,
            text_color=text_color,
            bg_color=bg_color,
            border_color=border_color,
            section_config=error_patterns_config,
            button_text=worst_button_text,
        )
        worst_item = worst_row_data["item"]
        worst_button = worst_row_data["button"]

        if worst_count > 0 and self._on_open_worst_games_in_search_results:
            worst_button.clicked.connect(lambda checked=False: self._on_open_worst_games_in_search_results())
        else:
            worst_button.setEnabled(False)
        layout.addWidget(worst_item)
        # Register for responsive button visibility updates
        self._top_games_items.append({'button': worst_button})
        # Add a tiny spacer after the last sub-card so buttons don't visually touch the outer border
        layout.addSpacing(2)

        # Initial responsive update
        QTimer.singleShot(0, self._update_top_games_visibility)

        return widget

    def _clock_time_text(self, seconds: Optional[float]) -> str:
        from app.services.clock_time_service import format_clock_time

        return format_clock_time(seconds, self.config["clock_time"])

    def _create_clock_section_shell(
        self,
        bg_color: QColor,
        border_color: QColor,
        widgets_config: Dict[str, Any],
    ) -> Tuple[QWidget, QVBoxLayout]:
        border_radius = widgets_config["border_radius"]
        section_margins = widgets_config["section_margins"]
        section_spacing = widgets_config["section_spacing"]
        widget = QWidget()
        widget.setStyleSheet(
            f"""
            QWidget {{
                background-color: rgb({bg_color.red()}, {bg_color.green()}, {bg_color.blue()});
                border: 1px solid rgb({border_color.red()}, {border_color.green()}, {border_color.blue()});
                border-radius: {border_radius}px;
            }}
            """
        )
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(
            section_margins[0], section_margins[1], section_margins[2], section_margins[3]
        )
        layout.setSpacing(section_spacing)
        widget.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        widget.setMinimumWidth(0)
        return widget, layout

    def _clock_habits_grid(self, widgets_config: Dict[str, Any], *, indent: bool) -> QGridLayout:
        grid = QGridLayout()
        grid.setSpacing(widgets_config["grid_spacing"])
        grid.setColumnStretch(1, 1)
        if indent:
            grid.setContentsMargins(int(widgets_config["group_indent"]), 0, 0, 0)
        return grid

    def _add_clock_habits_group_header(
        self,
        layout: QVBoxLayout,
        title: str,
        label_font: QFont,
        header_color: QColor,
        border_color: QColor,
        widgets_config: Dict[str, Any],
    ) -> None:
        layout.addSpacing(int(widgets_config["section_spacing"]))
        header = QLabel(title)
        header_font = QFont(label_font)
        header_font.setBold(True)
        header.setFont(header_font)
        header.setStyleSheet(
            f"color: rgb({header_color.red()}, {header_color.green()}, {header_color.blue()}); "
            "border: none; background: transparent;"
        )
        layout.addWidget(header)
        rule = QFrame()
        rule.setFrameShape(QFrame.Shape.HLine)
        rule.setFixedHeight(1)
        rule.setStyleSheet(
            f"background-color: rgb({border_color.red()}, {border_color.green()}, {border_color.blue()}); "
            "border: none;"
        )
        layout.addWidget(rule)

    def _clock_habits_phase_table(
        self,
        clock_stats: Any,
        phase_labels: Dict[str, Any],
        labels: Dict[str, Any],
        text_color: QColor,
        header_color: QColor,
        label_font: QFont,
        value_font: QFont,
        widgets_config: Dict[str, Any],
    ) -> QGridLayout:
        grid = QGridLayout()
        grid.setSpacing(widgets_config["grid_spacing"])
        grid.setContentsMargins(int(widgets_config["group_indent"]), 0, 0, 0)
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1)
        grid.setColumnStretch(2, 1)

        header_font = QFont(label_font)
        header_font.setBold(True)
        headers = (
            (0, "", Qt.AlignmentFlag.AlignLeft),
            (1, str(labels["player_phase_time"]), Qt.AlignmentFlag.AlignRight),
            (2, str(labels["opponent_phase_time"]), Qt.AlignmentFlag.AlignRight),
        )
        for column, text, alignment in headers:
            header = QLabel(text)
            header.setFont(header_font)
            header.setStyleSheet(
                f"color: rgb({header_color.red()}, {header_color.green()}, {header_color.blue()}); "
                "border: none; background: transparent;"
            )
            header.setAlignment(alignment | Qt.AlignmentFlag.AlignVCenter)
            grid.addWidget(header, 0, column)

        for row, phase_id in enumerate(("opening", "middlegame", "endgame"), start=1):
            phase = QLabel(str(phase_labels[phase_id]))
            phase.setFont(label_font)
            phase.setStyleSheet(
                f"color: rgb({text_color.red()}, {text_color.green()}, {text_color.blue()}); "
                "border: none; background: transparent;"
            )
            phase.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
            grid.addWidget(phase, row, 0)

            values = (
                self._clock_time_text(clock_stats.phase_move_seconds[phase_id]),
                self._clock_time_text(clock_stats.opponent_phase_move_seconds[phase_id]),
            )
            for column, text in enumerate(values, start=1):
                value = QLabel(text)
                value.setFont(value_font)
                value.setStyleSheet(
                    f"color: rgb({text_color.red()}, {text_color.green()}, {text_color.blue()}); "
                    "border: none; background: transparent;"
                )
                value.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                grid.addWidget(value, row, column)
        return grid

    def _create_clock_habits_widget(
        self,
        clock_stats: Any,
        text_color: QColor,
        header_color: QColor,
        label_font: QFont,
        value_font: QFont,
        bg_color: QColor,
        border_color: QColor,
        widgets_config: Dict[str, Any],
    ) -> QWidget:
        widget, layout = self._create_clock_section_shell(bg_color, border_color, widgets_config)
        clock_cfg = self.player_stats_config["clock_stats"]
        labels = clock_cfg["labels"]
        phase_labels = clock_cfg["phase_labels"]
        summary = self._clock_habits_grid(widgets_config, indent=False)
        self._add_stat_row(
            summary, 0, f"{labels['median_move_time']}:",
            self._clock_time_text(clock_stats.median_move_seconds),
            label_font, value_font, text_color,
        )
        missing = self.config["clock_time"]["missing_value"]
        fast = clock_stats.fast_move_share
        self._add_stat_row(
            summary, 1, f"{labels['fast_moves']}:",
            missing if fast is None else f"{fast:.1f}%",
            label_font, value_font, text_color,
        )
        long_share = clock_stats.long_think_share
        self._add_stat_row(
            summary, 2, f"{labels['long_thinks']}:",
            missing if long_share is None else f"{long_share:.1f}%",
            label_font, value_font, text_color,
        )
        layout.addLayout(summary)

        self._add_clock_habits_group_header(
            layout,
            str(labels["time_use_by_phase"]),
            label_font,
            header_color,
            border_color,
            widgets_config,
        )
        layout.addLayout(
            self._clock_habits_phase_table(
                clock_stats,
                phase_labels,
                labels,
                text_color,
                header_color,
                label_font,
                value_font,
                widgets_config,
            )
        )

        if clock_stats.accuracy_by_time_control:
            self._add_clock_habits_group_header(
                layout,
                str(labels["accuracy_by_time_control"]),
                label_font,
                header_color,
                border_color,
                widgets_config,
            )
            controls = self._clock_habits_grid(widgets_config, indent=True)
            for row, (tc_label, accuracy, games) in enumerate(clock_stats.accuracy_by_time_control):
                self._add_stat_row(
                    controls, row, f"{tc_label}:", f"{accuracy:.1f}% ({games})",
                    label_font, value_font, text_color,
                )
            layout.addLayout(controls)
        return widget

    def _create_significant_moves_widget(
        self,
        stats: "AggregatedPlayerStats",
        text_color: QColor,
        label_font: QFont,
        value_font: QFont,
        bg_color: QColor,
        border_color: QColor,
        widgets_config: Dict[str, Any],
    ) -> QWidget:
        """Create 'Significant Moves' widget with Brilliant, Misses, and Blunders rows and View buttons."""
        widget = QWidget()
        border_radius = widgets_config.get("border_radius", 5)
        section_margins = widgets_config.get("section_margins", [10, 10, 10, 10])
        section_spacing = widgets_config.get("section_spacing", 8)

        widget.setStyleSheet(
            f"""
            QWidget {{
                background-color: rgb({bg_color.red()}, {bg_color.green()}, {bg_color.blue()});
                border: 1px solid rgb({border_color.red()}, {border_color.green()}, {border_color.blue()});
                border-radius: {border_radius}px;
            }}
        """
        )

        layout = QVBoxLayout(widget)
        bottom_margin = max(section_margins[1], section_margins[3])
        layout.setContentsMargins(
            section_margins[0], section_margins[1], section_margins[2], bottom_margin
        )
        layout.setSpacing(section_spacing)

        ui_config = self.config.get("ui", {})
        panel_config = ui_config.get("panels", {}).get("detail", {})
        player_stats_config = panel_config.get("player_stats", {})
        significant_config = player_stats_config.get("significant_moves", {})
        brilliant_config = significant_config.get("brilliant_moves") or player_stats_config.get("brilliant_moves", {})
        misses_config = significant_config.get("misses", {})
        blunders_config = significant_config.get("blunders", {})

        total_moves = 0
        if stats and getattr(stats, "player_stats", None):
            total_moves = (stats.player_stats.total_moves or 0)

        error_patterns_config = player_stats_config.get("error_patterns", {})
        summary_config = panel_config.get("summary", {})
        summary_colors = summary_config.get("colors", {})

        def add_row(
            title: str,
            stats_count: int,
            list_count: int,
            color_key: str,
            color_fallback: List[int],
            callback: Optional[Callable[[], None]],
        ) -> None:
            pct = (stats_count / total_moves * 100.0) if total_moves > 0 else 0.0
            detail_text = f"{list_count} listed ({pct:.1f}% of moves)"
            color = summary_colors.get(color_key, color_fallback)
            row_data = self._create_indicator_item_row(
                title_text=title,
                detail_text=detail_text,
                indicator_color=color,
                label_font=label_font,
                value_font=value_font,
                text_color=text_color,
                bg_color=bg_color,
                border_color=border_color,
                section_config=error_patterns_config,
                button_text="View →",
            )
            item = row_data["item"]
            button = row_data["button"]
            if list_count > 0 and callback:
                button.setText(f"View {list_count} →")
                button.clicked.connect(lambda checked=False, c=callback: c())
            else:
                button.setEnabled(False)
            layout.addWidget(item)
            layout.addSpacing(2)

        # Brilliant — use aggregated counts for the row label; full scan runs only when the user clicks View.
        stats_brilliant = (stats.player_stats.brilliant_moves or 0) if stats and getattr(stats, "player_stats", None) else 0
        max_brilliant = int(brilliant_config.get("max_moves", 999))
        list_brilliant = min(stats_brilliant, max_brilliant) if max_brilliant > 0 else 0
        add_row("Brilliant Moves", stats_brilliant, list_brilliant, "brilliant", [255, 215, 0], self._on_open_brilliant_moves_in_search_results)

        # Misses
        stats_misses = (stats.player_stats.misses or 0) if stats and getattr(stats, "player_stats", None) else 0
        max_misses = int(misses_config.get("max_moves", 999))
        list_misses = min(stats_misses, max_misses) if max_misses > 0 else 0
        add_row("Misses", stats_misses, list_misses, "miss", [200, 100, 255], self._on_open_misses_in_search_results)

        # Blunders
        stats_blunders = (stats.player_stats.blunders or 0) if stats and getattr(stats, "player_stats", None) else 0
        max_blunders = int(blunders_config.get("max_moves", 999))
        list_blunders = min(stats_blunders, max_blunders) if max_blunders > 0 else 0
        add_row("Blunders", stats_blunders, list_blunders, "blunder", [255, 100, 100], self._on_open_blunders_in_search_results)

        clock_stats = getattr(stats, "clock_stats", None) if stats else None
        clock_cfg = player_stats_config["clock_stats"]
        if clock_stats is not None and clock_stats.games_with_remaining >= int(clock_cfg["min_games_with_clock"]):
            pressure_cfg = significant_config["pressure_blunders"]
            stats_pressure = int(clock_stats.pressure_blunders)
            max_pressure = int(pressure_cfg["max_moves"])
            list_pressure = min(stats_pressure, max_pressure) if max_pressure > 0 else 0
            add_row(
                str(clock_cfg["labels"]["pressure_blunders"]),
                stats_pressure,
                list_pressure,
                "blunder",
                [255, 100, 100],
                self._on_open_pressure_blunders_in_search_results,
            )

        return widget

    def _create_accuracy_distribution_widget(
        self,
        stats: "AggregatedPlayerStats",
        text_color: QColor,
    ) -> QWidget:
        """Chart only (no bordered container), matching accuracy progression time-series layout."""
        from app.views.widgets.accuracy_distribution_chart_widget import (
            AccuracyDistributionChartWidget,
        )

        dist_widget = AccuracyDistributionChartWidget(
            self.config, getattr(stats, "accuracy_values", []), text_color, None
        )
        self._accuracy_distribution_widget = dist_widget
        return dist_widget
    
    def _create_move_accuracy_widget(self, stats: "AggregatedPlayerStats",
                                    text_color: QColor, label_font: QFont, value_font: QFont,
                                    bg_color: QColor, border_color: QColor,
                                    widgets_config: Dict[str, Any]) -> QWidget:
        """Create move accuracy widget with pie chart and percentages for all move classifications."""
        border_radius = widgets_config.get('border_radius', 5)
        section_margins = widgets_config.get('section_margins', [10, 10, 10, 10])
        section_spacing = widgets_config.get('section_spacing', 8)
        grid_spacing = widgets_config.get('grid_spacing', 5)
        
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
        
        player_stats = stats.player_stats
        total_moves = player_stats.total_moves if player_stats.total_moves else 0
        
        if total_moves > 0:
            # Create horizontal layout for pie chart and stats grid
            content_layout = QHBoxLayout()
            content_layout.setSpacing(section_spacing)
            content_layout.setContentsMargins(0, 0, 0, 0)  # No margins to allow full expansion
            
            # Pie chart on the left
            pie_data = {
                'Book Move': player_stats.book_moves if player_stats.book_moves else 0,
                'Brilliant': player_stats.brilliant_moves if player_stats.brilliant_moves else 0,
                'Best Move': player_stats.best_moves if player_stats.best_moves else 0,
                'Good Move': player_stats.good_moves if player_stats.good_moves else 0,
                'Inaccuracy': player_stats.inaccuracies if player_stats.inaccuracies else 0,
                'Mistake': player_stats.mistakes if player_stats.mistakes else 0,
                'Miss': player_stats.misses if player_stats.misses else 0,
                'Blunder': player_stats.blunders if player_stats.blunders else 0,
            }

            ui_config = self.config.get('ui', {})
            panel_config = ui_config.get('panels', {}).get('detail', {})
            player_stats_config = panel_config.get('player_stats', {})
            mcp_opts = player_stats_config.get('move_classification_pie')

            pie_chart = PieChartWidget(
                self.config,
                classification_pie_options=mcp_opts if isinstance(mcp_opts, dict) else None,
            )
            pie_chart.set_data(pie_data)
            pie_chart.set_opponent_data(getattr(stats, 'opponent_move_classification', None))
            # Allow pie chart to expand when legend is hidden
            pie_chart.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
            # Store reference for responsive width handling
            self._pie_chart_widget = pie_chart
            content_layout.addWidget(pie_chart, 1)  # Give it stretch factor
            
            # Statistics grid on the right
            grid = QGridLayout()
            grid.setSpacing(grid_spacing)
            summary_config = panel_config.get('summary', {})
            grid_config = player_stats_config.get('grid', {})
            
            # Get colors from summary config (same as game summary view)
            colors_config = summary_config.get('colors', {})
            
            # Get color indicator size from summary widgets config (same as game summary view)
            summary_widgets_config = summary_config.get('widgets', {})
            color_indicator_size = summary_widgets_config.get('color_indicator_size', [12, 12])
            
            value_col_min_width = grid_config.get('value_column_minimum_width', 100)
            grid.setColumnStretch(0, 0)  # Color indicator + Label column (combined)
            grid.setColumnStretch(1, 0)  # Value column
            grid.setColumnMinimumWidth(0, 0)  # No minimum - let content determine width
            grid.setColumnMinimumWidth(1, value_col_min_width)
            
            row = 0
            # Book Moves
            book_pct = (player_stats.book_moves / total_moves * 100) if player_stats.book_moves else 0.0
            book_color = colors_config.get('book_move', [150, 150, 150])
            self._add_stat_row_with_color(grid, row, "Book Move:", f"{book_pct:.1f}%", book_color, color_indicator_size, border_color, label_font, value_font, text_color)
            row += 1
            
            # Brilliant Moves
            brilliant_pct = (player_stats.brilliant_moves / total_moves * 100) if player_stats.brilliant_moves else 0.0
            brilliant_color = colors_config.get('brilliant', [255, 215, 0])
            self._add_stat_row_with_color(grid, row, "Brilliant:", f"{brilliant_pct:.1f}%", brilliant_color, color_indicator_size, border_color, label_font, value_font, text_color)
            row += 1
            
            # Best Moves
            best_pct = (player_stats.best_moves / total_moves * 100) if player_stats.best_moves else 0.0
            best_color = colors_config.get('best_move', [100, 255, 100])
            self._add_stat_row_with_color(grid, row, "Best Move:", f"{best_pct:.1f}%", best_color, color_indicator_size, border_color, label_font, value_font, text_color)
            row += 1
            
            # Good Moves
            good_pct = (player_stats.good_moves / total_moves * 100) if player_stats.good_moves else 0.0
            good_color = colors_config.get('good_move', [150, 255, 150])
            self._add_stat_row_with_color(grid, row, "Good Move:", f"{good_pct:.1f}%", good_color, color_indicator_size, border_color, label_font, value_font, text_color)
            row += 1
            
            # Inaccuracies
            inaccuracy_pct = (player_stats.inaccuracies / total_moves * 100) if player_stats.inaccuracies else 0.0
            inaccuracy_color = colors_config.get('inaccuracy', [255, 255, 100])
            self._add_stat_row_with_color(grid, row, "Inaccuracy:", f"{inaccuracy_pct:.1f}%", inaccuracy_color, color_indicator_size, border_color, label_font, value_font, text_color)
            row += 1
            
            # Mistakes
            mistake_pct = (player_stats.mistakes / total_moves * 100) if player_stats.mistakes else 0.0
            mistake_color = colors_config.get('mistake', [255, 200, 100])
            self._add_stat_row_with_color(grid, row, "Mistake:", f"{mistake_pct:.1f}%", mistake_color, color_indicator_size, border_color, label_font, value_font, text_color)
            row += 1
            
            # Misses
            miss_pct = (player_stats.misses / total_moves * 100) if player_stats.misses else 0.0
            miss_color = colors_config.get('miss', [200, 100, 255])
            self._add_stat_row_with_color(grid, row, "Miss:", f"{miss_pct:.1f}%", miss_color, color_indicator_size, border_color, label_font, value_font, text_color)
            row += 1
            
            # Blunders
            blunder_pct = (player_stats.blunders / total_moves * 100) if player_stats.blunders else 0.0
            blunder_color = colors_config.get('blunder', [255, 100, 100])
            self._add_stat_row_with_color(grid, row, "Blunder:", f"{blunder_pct:.1f}%", blunder_color, color_indicator_size, border_color, label_font, value_font, text_color)
            
            grid_widget = QWidget()
            grid_widget.setLayout(grid)
            # Set size policy to prevent it from expanding
            grid_widget.setSizePolicy(QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Minimum)
            # Set minimum width to 0 so it can collapse completely
            grid_widget.setMinimumWidth(0)
            
            # Store reference for responsive width handling
            self._move_classification_legend_widget = grid_widget
            
            # Setup opacity effect and animation for responsive width
            self._move_classification_opacity_effect = QGraphicsOpacityEffect(grid_widget)
            grid_widget.setGraphicsEffect(self._move_classification_opacity_effect)
            
            # Setup animation
            self._setup_move_classification_animation()
            
            content_layout.addWidget(grid_widget, 0)  # No stretch - will be hidden when narrow
            
            layout.addLayout(content_layout)
            
            # Update visibility based on initial width (defer to allow layout to complete)
            QTimer.singleShot(0, self._update_move_classification_visibility)
        
        # Set size policy to prevent excessive width usage
        widget.setSizePolicy(QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Minimum)
        
        return widget
    
    def _create_phase_performance_widget(self, stats: "AggregatedPlayerStats",
                                        text_color: QColor, label_font: QFont, value_font: QFont,
                                        bg_color: QColor, border_color: QColor,
                                        widgets_config: Dict[str, Any]) -> QWidget:
        """Create phase performance widget with bar chart and accuracy values."""
        border_radius = widgets_config.get('border_radius', 5)
        section_margins = widgets_config.get('section_margins', [10, 10, 10, 10])
        section_spacing = widgets_config.get('section_spacing', 8)
        grid_spacing = widgets_config.get('grid_spacing', 5)
        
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
        
        # Set size policy to allow shrinking
        widget.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        widget.setMinimumWidth(0)
        
        # Create horizontal layout for bar chart and stats grid
        content_layout = QHBoxLayout()
        content_layout.setSpacing(section_spacing)
        
        # Bar chart on the left
        phase_bar_chart = PhaseBarChartWidget(self.config, text_color, label_font, value_font)
        phase_data = {
            'Opening': stats.opening_stats.accuracy,
            'Middlegame': stats.middlegame_stats.accuracy,
            'Endgame': stats.endgame_stats.accuracy,
        }
        phase_bar_chart.set_data(phase_data)
        phase_bar_chart.set_opponent_data(getattr(stats, "opponent_phase_accuracy", None))
        phase_bar_chart.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        content_layout.addWidget(phase_bar_chart, 1, Qt.AlignmentFlag.AlignTop)
        
        # Phase statistics grid on the right
        grid = QGridLayout()
        grid.setSpacing(grid_spacing)
        ui_config = self.config.get('ui', {})
        panel_config = ui_config.get('panels', {}).get('detail', {})
        player_stats_config = panel_config.get('player_stats', {})
        grid_config = player_stats_config.get('grid', {})
        label_col_min_width = grid_config.get('label_column_minimum_width', 150)
        value_col_min_width = grid_config.get('value_column_minimum_width', 100)
        grid.setColumnStretch(0, 0)
        grid.setColumnStretch(1, 0)
        # Allow columns to shrink - remove fixed minimum widths
        grid.setColumnMinimumWidth(0, 0)
        grid.setColumnMinimumWidth(1, 0)
        
        # Header row
        header_font = QFont(label_font)
        header_font.setBold(True)
        self._add_stat_row(grid, 0, "Phase", "Avg CPL", header_font, header_font, text_color)
        self._add_stat_row(grid, 1, "Opening", f"{stats.opening_stats.average_cpl:.1f}", label_font, value_font, text_color)
        self._add_stat_row(grid, 2, "Middlegame", f"{stats.middlegame_stats.average_cpl:.1f}", label_font, value_font, text_color)
        self._add_stat_row(grid, 3, "Endgame", f"{stats.endgame_stats.average_cpl:.1f}", label_font, value_font, text_color)
        
        grid_widget = QWidget()
        grid_widget.setLayout(grid)
        grid_widget.setSizePolicy(QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Minimum)
        grid_widget.setMinimumWidth(0)
        content_layout.addWidget(grid_widget)
        
        layout.addLayout(content_layout)
        
        return widget
    
    def _create_endgame_type_performance_widget(self, stats: "AggregatedPlayerStats",
                                                text_color: QColor, label_font: QFont, value_font: QFont,
                                                bg_color: QColor, border_color: QColor,
                                                widgets_config: Dict[str, Any]) -> QWidget:
        """Create widget showing accuracy by endgame type: groups (expand to see types), tree view."""
        from PyQt6.QtWidgets import QHeaderView
        from app.views.style import StyleManager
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
        widget.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        widget.setMinimumWidth(0)
        grouped = getattr(stats, 'accuracy_by_endgame_type_grouped', []) or []
        tree_widget = NoWheelTreeWidget(widget)
        # Columns:
        # 0 = Type / Group label
        # 1 = Total games
        # 2 = White games
        # 3 = Black games
        # 4 = Game accuracy (%)
        # 5 = Phase accuracy (%)
        tree_widget.setColumnCount(6)
        tree_widget.setHeaderLabels([
            self._endgame_tree_header_compact,
            "Total",
            "White",
            "Black",
            "Game Acc",
            "Phase Acc",
        ])
        tree_widget.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        header = tree_widget.header()
        header.setStretchLastSection(False)

        # Apply unified tree view styling (overrides default platform look)
        StyleManager.style_tree_views([tree_widget], self.config, style_key="tree_view")
        ui_config = self.config.get('ui', {})
        panel_config = ui_config.get('panels', {}).get('detail', {})
        player_stats_config = panel_config.get('player_stats', {})
        tree_config = player_stats_config.get('endgame_tree', {}) or player_stats_config.get('endgame_type_tree', {})
        show_root_decorations = bool(tree_config.get('show_root_decorations', True))
        alternating_rows = bool(tree_config.get('alternating_row_colors', True))
        tree_widget.setRootIsDecorated(show_root_decorations)
        tree_widget.setAlternatingRowColors(alternating_rows)
        resize_config = tree_config.get('column_resize_modes', {}) or {}
        def _mode_for(key: str, default_mode: QHeaderView.ResizeMode) -> QHeaderView.ResizeMode:
            raw = resize_config.get(key, None)
            if isinstance(raw, str):
                try:
                    mode = getattr(QHeaderView.ResizeMode, raw.strip())
                    if isinstance(mode, QHeaderView.ResizeMode):
                        return mode
                except AttributeError:
                    pass
            return default_mode
        header.setSectionResizeMode(0, _mode_for("endgame_type", QHeaderView.ResizeMode.Stretch))
        header.setSectionResizeMode(1, _mode_for("total", QHeaderView.ResizeMode.ResizeToContents))
        header.setSectionResizeMode(2, _mode_for("white", QHeaderView.ResizeMode.ResizeToContents))
        header.setSectionResizeMode(3, _mode_for("black", QHeaderView.ResizeMode.ResizeToContents))
        header.setSectionResizeMode(4, _mode_for("game_accuracy", QHeaderView.ResizeMode.ResizeToContents))
        header.setSectionResizeMode(5, _mode_for("endgame_accuracy", QHeaderView.ResizeMode.ResizeToContents))
        for (
            group_key,
            group_label,
            group_endgame_accuracy,
            group_game_accuracy,
            group_count,
            group_white,
            group_black,
            types_list,
        ) in grouped:
            group_item = EndgameTreeItem([
                group_label,
                str(group_count),
                str(group_white),
                str(group_black),
                f"{group_game_accuracy:.1f}%" if group_count else "",
                f"{group_endgame_accuracy:.1f}%" if group_count else "",
            ])
            group_item.setData(0, Qt.ItemDataRole.UserRole, ("group", group_key))
            group_item.setData(1, Qt.ItemDataRole.UserRole, int(group_count))
            group_item.setData(2, Qt.ItemDataRole.UserRole, int(group_white))
            group_item.setData(3, Qt.ItemDataRole.UserRole, int(group_black))
            group_item.setData(4, Qt.ItemDataRole.UserRole, float(group_game_accuracy))
            group_item.setData(5, Qt.ItemDataRole.UserRole, float(group_endgame_accuracy))
            for (
                raw_type,
                type_label,
                type_endgame_accuracy,
                type_game_accuracy,
                type_count,
                type_white,
                type_black,
            ) in types_list:
                child_item = EndgameTreeItem([
                    type_label,
                    str(type_count),
                    str(type_white),
                    str(type_black),
                    f"{type_game_accuracy:.1f}%" if type_count else "",
                    f"{type_endgame_accuracy:.1f}%" if type_count else "",
                ])
                child_item.setData(0, Qt.ItemDataRole.UserRole, ("type", raw_type))
                child_item.setData(1, Qt.ItemDataRole.UserRole, int(type_count))
                child_item.setData(2, Qt.ItemDataRole.UserRole, int(type_white))
                child_item.setData(3, Qt.ItemDataRole.UserRole, int(type_black))
                child_item.setData(4, Qt.ItemDataRole.UserRole, float(type_game_accuracy))
                child_item.setData(5, Qt.ItemDataRole.UserRole, float(type_endgame_accuracy))
                group_item.addChild(child_item)
            tree_widget.addTopLevelItem(group_item)
        tree_widget.setSortingEnabled(True)
        tree_widget.sortByColumn(1, Qt.SortOrder.DescendingOrder)
        initial_depth = int(tree_config.get('initial_expand_depth', 0))
        tree_widget.expandToDepth(initial_depth)
        default_height = int(tree_config.get('height', 180))
        self._endgame_tree_min_height = int(tree_config.get('min_height', max(80, default_height // 2)))
        self._endgame_tree_max_height = int(tree_config.get('max_height', max(default_height, default_height * 2)))
        self._endgame_tree_height_step = int(tree_config.get('height_step', 40))
        self._endgame_tree_current_height = default_height
        tree_widget.setFixedHeight(self._endgame_tree_current_height)
        tree_widget.itemDoubleClicked.connect(self._on_endgame_tree_item_double_clicked)
        self._endgame_tree_widget = tree_widget
        layout.addWidget(tree_widget)
        controls_layout = QHBoxLayout()
        controls_layout.setContentsMargins(0, 0, 0, 0)
        controls_layout.addStretch()
        height_step = self._endgame_tree_height_step or 40
        decrease_btn = QToolButton(widget)
        decrease_btn.setToolTip("Decrease endgame tree height")
        increase_btn = QToolButton(widget)
        increase_btn.setToolTip("Increase endgame tree height")
        button_config = player_stats_config.get('button', {})
        btn_height = int(button_config.get('height', 24))
        decrease_btn.setFixedHeight(btn_height)
        increase_btn.setFixedHeight(btn_height)
        decrease_btn.setFixedWidth(btn_height)
        increase_btn.setFixedWidth(btn_height)
        # Use themed icons (configurable).
        controls_cfg = player_stats_config.get("tree_height_controls", {}) if isinstance(player_stats_config.get("tree_height_controls", {}), dict) else {}
        icon_tint = controls_cfg.get("icon_tint_rgb", [text_color.red(), text_color.green(), text_color.blue()])
        icons_cfg = controls_cfg.get("icons", {}) if isinstance(controls_cfg.get("icons", {}), dict) else {}
        zoom_in_svg = str(icons_cfg.get("zoom_in_svg", SVG_ZOOM_IN))
        zoom_out_svg = str(icons_cfg.get("zoom_out_svg", SVG_ZOOM_OUT))
        icon_px = int(controls_cfg.get("icon_size_px", 16))
        self._apply_tree_height_control_icons(
            decrease_btn=decrease_btn,
            increase_btn=increase_btn,
            tint_rgb=icon_tint,
            zoom_in_svg=zoom_in_svg,
            zoom_out_svg=zoom_out_svg,
            icon_px=icon_px,
            button_style_cfg=button_config,
        )
        decrease_btn.clicked.connect(lambda checked=False, step=height_step: self._adjust_endgame_tree_height(-step))
        increase_btn.clicked.connect(lambda checked=False, step=height_step: self._adjust_endgame_tree_height(step))
        controls_layout.addWidget(decrease_btn)
        controls_layout.addWidget(increase_btn)
        layout.addLayout(controls_layout)
        self._endgame_tree_decrease_button = decrease_btn
        self._endgame_tree_increase_button = increase_btn
        self._update_endgame_tree_height_buttons()
        return widget

    def _create_opening_tree_section_widget(
        self,
        text_color: QColor,
        label_font: QFont,
        value_font: QFont,
        bg_color: QColor,
        border_color: QColor,
        widgets_config: Dict[str, Any],
        opening_tree_data: Optional[Dict[str, Any]] = None,
    ) -> Optional[QWidget]:
        """Create standalone Opening tree section (tree + height controls), same style as endgame tree section."""
        if not self._stats_controller:
            return None
        from PyQt6.QtWidgets import QHeaderView
        from app.views.style import StyleManager
        ui_config = self.config.get('ui', {})
        panel_config = ui_config.get('panels', {}).get('detail', {})
        player_stats_config = panel_config.get('player_stats', {})
        tree_config = player_stats_config.get('opening_tree', {})
        max_depth = int(tree_config.get('max_depth', 12))
        min_games = int(tree_config.get('min_games', 1))
        if opening_tree_data is not None:
            opening_tree = opening_tree_data
        else:
            opening_tree = self._stats_controller.get_opening_tree(max_depth=max_depth, min_games=min_games)
        if not opening_tree.get("children"):
            return None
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
        widget.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        widget.setMinimumWidth(0)
        tree_widget = NoWheelTreeWidget(widget)
        # Columns:
        # 0 = Move / opening label
        # 1 = Total games
        # 2 = White games
        # 3 = Black games
        # 4 = Game accuracy (%)
        # 5 = Phase accuracy (%)
        tree_widget.setColumnCount(6)
        tree_widget.setHeaderLabels([
            self._opening_tree_header_compact,
            "Total",
            "White",
            "Black",
            "Game Acc",
            "Phase Acc",
        ])
        show_root_decorations = bool(tree_config.get('show_root_decorations', True))
        alternating_rows = bool(tree_config.get('alternating_row_colors', True))
        tree_widget.setRootIsDecorated(show_root_decorations)
        tree_widget.setAlternatingRowColors(alternating_rows)
        tree_widget.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.MinimumExpanding)
        header = tree_widget.header()
        header.setStretchLastSection(False)
        resize_config = tree_config.get('column_resize_modes', {}) or {}

        def _mode_for(key: str, default_mode: QHeaderView.ResizeMode) -> QHeaderView.ResizeMode:
            raw = resize_config.get(key, None)
            if isinstance(raw, str):
                try:
                    mode = getattr(QHeaderView.ResizeMode, raw.strip())
                    if isinstance(mode, QHeaderView.ResizeMode):
                        return mode
                except AttributeError:
                    pass
            return default_mode

        header.setSectionResizeMode(0, _mode_for("move_opening", QHeaderView.ResizeMode.Stretch))
        header.setSectionResizeMode(1, _mode_for("total", QHeaderView.ResizeMode.ResizeToContents))
        header.setSectionResizeMode(2, _mode_for("white", QHeaderView.ResizeMode.ResizeToContents))
        header.setSectionResizeMode(3, _mode_for("black", QHeaderView.ResizeMode.ResizeToContents))
        header.setSectionResizeMode(4, _mode_for("game_accuracy", QHeaderView.ResizeMode.ResizeToContents))
        header.setSectionResizeMode(5, _mode_for("opening_accuracy", QHeaderView.ResizeMode.ResizeToContents))

        # Apply unified tree view styling (overrides default platform look)
        StyleManager.style_tree_views([tree_widget], self.config, style_key="tree_view")

        def format_label(san: str, node_data: Dict[str, Any]) -> str:
            eco = node_data.get("eco")
            opening_name = node_data.get("opening_name")
            if opening_name and eco:
                return f"{san} – {eco} ({opening_name})"
            if opening_name:
                return f"{san} – {opening_name}"
            if eco:
                return f"{san} – {eco}"
            return san

        def add_children(parent_item: Optional[QTreeWidgetItem], node: Dict[str, Any], path: List[str]) -> None:
            node_children = node.get("children", {})
            sorted_items = sorted(
                node_children.items(),
                key=lambda kv: kv[1].get("games", 0),
                reverse=True,
            )
            for san, child in sorted_items:
                total_games = child.get("games", 0)
                white_games = child.get("white_games", 0)
                black_games = child.get("black_games", 0)
                game_acc_sum = float(child.get("game_accuracy_sum", 0.0) or 0.0)
                game_acc_count = int(child.get("game_accuracy_count", 0) or 0)
                opening_acc_sum = float(child.get("opening_accuracy_sum", 0.0) or 0.0)
                opening_acc_count = int(child.get("opening_accuracy_count", 0) or 0)
                game_acc_text = f"{game_acc_sum / float(game_acc_count):.1f}%" if game_acc_count > 0 else ""
                opening_acc_text = f"{opening_acc_sum / float(opening_acc_count):.1f}%" if opening_acc_count > 0 else ""
                label_text = format_label(san, child)
                item = OpeningTreeItem([
                    label_text,
                    str(total_games),
                    str(white_games),
                    str(black_games),
                    game_acc_text,
                    opening_acc_text,
                ])
                item.setData(1, Qt.ItemDataRole.UserRole, int(total_games))
                item.setData(2, Qt.ItemDataRole.UserRole, int(white_games))
                item.setData(3, Qt.ItemDataRole.UserRole, int(black_games))
                if game_acc_count > 0:
                    item.setData(4, Qt.ItemDataRole.UserRole, float(game_acc_sum / float(game_acc_count)))
                if opening_acc_count > 0:
                    item.setData(5, Qt.ItemDataRole.UserRole, float(opening_acc_sum / float(opening_acc_count)))
                new_path = path + [san]
                item.setData(0, Qt.ItemDataRole.UserRole, new_path)
                if parent_item is None:
                    tree_widget.addTopLevelItem(item)
                else:
                    parent_item.addChild(item)
                add_children(item, child, new_path)

        add_children(None, opening_tree, [])
        tree_widget.expandToDepth(int(tree_config.get('initial_expand_depth', 2)))
        default_height = int(tree_config.get('height', 280))
        self._opening_tree_min_height = int(tree_config.get('min_height', max(80, default_height // 2)))
        self._opening_tree_max_height = int(tree_config.get('max_height', max(default_height, default_height * 2)))
        self._opening_tree_height_step = int(tree_config.get('height_step', 40))
        self._opening_tree_current_height = default_height
        tree_widget.setFixedHeight(self._opening_tree_current_height)
        tree_widget.itemDoubleClicked.connect(self._on_opening_tree_item_double_clicked)
        tree_widget.setSortingEnabled(True)
        tree_widget.sortByColumn(1, Qt.SortOrder.DescendingOrder)
        self._opening_tree_widget = tree_widget
        layout.addWidget(tree_widget)
        controls_layout = QHBoxLayout()
        controls_layout.setContentsMargins(0, 0, 0, 0)
        controls_layout.addStretch()
        height_step = self._opening_tree_height_step or 40
        decrease_btn = QToolButton(widget)
        decrease_btn.setToolTip("Decrease opening tree height")
        increase_btn = QToolButton(widget)
        increase_btn.setToolTip("Increase opening tree height")
        button_config = player_stats_config.get('button', {})
        btn_height = int(button_config.get('height', 24))
        decrease_btn.setFixedHeight(btn_height)
        increase_btn.setFixedHeight(btn_height)
        decrease_btn.setFixedWidth(btn_height)
        increase_btn.setFixedWidth(btn_height)
        # Use themed icons (configurable).
        controls_cfg = player_stats_config.get("tree_height_controls", {}) if isinstance(player_stats_config.get("tree_height_controls", {}), dict) else {}
        icon_tint = controls_cfg.get("icon_tint_rgb", [text_color.red(), text_color.green(), text_color.blue()])
        icons_cfg = controls_cfg.get("icons", {}) if isinstance(controls_cfg.get("icons", {}), dict) else {}
        zoom_in_svg = str(icons_cfg.get("zoom_in_svg", SVG_ZOOM_IN))
        zoom_out_svg = str(icons_cfg.get("zoom_out_svg", SVG_ZOOM_OUT))
        icon_px = int(controls_cfg.get("icon_size_px", 16))
        self._apply_tree_height_control_icons(
            decrease_btn=decrease_btn,
            increase_btn=increase_btn,
            tint_rgb=icon_tint,
            zoom_in_svg=zoom_in_svg,
            zoom_out_svg=zoom_out_svg,
            icon_px=icon_px,
            button_style_cfg=button_config,
        )
        decrease_btn.clicked.connect(lambda checked=False, step=height_step: self._adjust_opening_tree_height(-step))
        increase_btn.clicked.connect(lambda checked=False, step=height_step: self._adjust_opening_tree_height(step))
        controls_layout.addWidget(decrease_btn)
        controls_layout.addWidget(increase_btn)
        layout.addLayout(controls_layout)
        self._opening_tree_decrease_button = decrease_btn
        self._opening_tree_increase_button = increase_btn
        self._update_opening_tree_height_buttons()
        return widget

    def _create_openings_widget(self, stats: "AggregatedPlayerStats",
                               text_color: QColor, label_font: QFont, value_font: QFont,
                               bg_color: QColor, border_color: QColor,
                               widgets_config: Dict[str, Any]) -> QWidget:
        """Create openings widget showing most played, worst, and best accuracy openings.

        Layout:
            - One section for each of: Most Played, Worst Accuracy, Best Accuracy.
            - Each section has a label and a compact grid of rows:
                ECO | Name | Games | CPL (for worst/best).

        Responsiveness:
            - When the view becomes narrow, opening names are hidden via
              _update_openings_visibility(), keeping ECO and numeric data visible.
        """
        border_radius = widgets_config.get('border_radius', 5)
        section_margins = widgets_config.get('section_margins', [10, 10, 10, 10])
        section_spacing = widgets_config.get('section_spacing', 8)
        grid_spacing = widgets_config.get('grid_spacing', 5)
        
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
        
        # Set size policy to allow shrinking when width is reduced
        widget.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        widget.setMinimumWidth(0)  # Allow widget to shrink
        
        # Store reference for responsive width handling
        self._openings_widget = widget
        self._openings_items = []
        self._openings_grids = []
        openings_copy = self.config["ui"]["panels"]["detail"]["player_stats"]["openings"]
        self._openings_tips = CaretHoverTips(
            self.config,
            widget,
            int(openings_copy["tooltip_wrap_width"]),
        )
        self._opening_encyclopedia = OpeningEncyclopediaService.get_instance(self.config)
        
        # Get grid config for column widths
        ui_config = self.config.get('ui', {})
        panel_config = ui_config.get('panels', {}).get('detail', {})
        player_stats_config = panel_config.get('player_stats', {})
        grid_config = player_stats_config.get('grid', {})
        eco_col_min_width = grid_config.get('label_column_minimum_width', 150)
        name_col_min_width = grid_config.get('value_column_minimum_width', 100)
        self._openings_eco_col_min = int(eco_col_min_width)
        self._openings_name_col_min = int(name_col_min_width)

        def _add_openings_section(
            title: str,
            rows: List[Tuple[str, Optional[str], Optional[float], int]],
            show_cpl: bool,
        ) -> None:
            """Add a compact openings section with one row per opening."""
            if not rows:
                return

            section_label = QLabel(title)
            section_label.setFont(label_font)
            section_label.setStyleSheet(
                f"color: rgb({text_color.red()}, {text_color.green()}, {text_color.blue()}); "
                "border: none; background: transparent;"
            )
            section_label.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
            layout.addWidget(section_label)

            grid = QGridLayout()
            grid.setSpacing(grid_spacing)
            # Column layout: 0=ECO, 1=Name, 2=Games, 3=CPL (optional)
            grid.setColumnStretch(0, 0)
            grid.setColumnStretch(1, 1)
            grid.setColumnStretch(2, 0)
            grid.setColumnStretch(3, 0)
            grid.setColumnMinimumWidth(0, eco_col_min_width)
            grid.setColumnMinimumWidth(1, name_col_min_width)
            self._openings_grids.append(grid)

            row_idx = 0
            for eco, opening_name, avg_cpl, count in rows:
                eco_text = eco if eco and eco != "Unknown" else "?"
                # Show name when available; keep empty to allow compact mode to hide it.
                full_name = opening_name or ""
                if not full_name and not (eco and eco != "Unknown"):
                    full_name = "Unknown"
                name_text = full_name
                games_text = f"{count} game" if count == 1 else f"{count} games"
                cpl_text = f"{avg_cpl:.1f} CPL" if (show_cpl and avg_cpl is not None) else ""

                eco_label = QLabel(eco_text)
                eco_label.setFont(value_font)
                eco_label.setStyleSheet(
                    f"color: rgb({text_color.red()}, {text_color.green()}, {text_color.blue()}); "
                    "border: none; background: transparent;"
                )
                eco_label.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)

                name_label = QLabel(name_text)
                name_label.setFont(value_font)
                name_label.setStyleSheet(
                    f"color: rgb({text_color.red()}, {text_color.green()}, {text_color.blue()}); "
                    "border: none; background: transparent;"
                )
                name_label.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
                name_label.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Minimum)
                name_label.setMinimumWidth(0)

                name_row = QWidget()
                name_row.setStyleSheet("background: transparent; border: none;")
                name_layout = QHBoxLayout(name_row)
                name_layout.setContentsMargins(0, 0, 0, 0)
                name_layout.setSpacing(int(openings_copy["name_icon_spacing"]))
                name_layout.addWidget(name_label, 0)
                encyclopedia_btn = self._opening_encyclopedia_button(
                    eco,
                    full_name,
                    text_color,
                    openings_copy,
                )
                if encyclopedia_btn is not None:
                    name_layout.addWidget(encyclopedia_btn, 0, Qt.AlignmentFlag.AlignVCenter)
                name_layout.addStretch(1)

                link_color = openings_copy["link_color"]
                games_label = _OpeningGamesLink(games_text)
                games_label.setFont(value_font)
                games_label.setStyleSheet(
                    f"color: rgb({int(link_color[0])}, {int(link_color[1])}, {int(link_color[2])}); "
                    "border: none; background: transparent; text-decoration: underline;"
                )
                games_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                games_label.setCursor(Qt.CursorShape.PointingHandCursor)
                games_label.clicked.connect(
                    lambda checked_eco=eco, checked_name=opening_name: self._on_opening_summary_games_clicked(
                        checked_eco, checked_name
                    )
                )
                self._openings_tips.attach(
                    games_label,
                    HoverDetailTip(
                        openings_copy["games_tooltip_title"],
                        body=openings_copy["games_tooltip_body"],
                    ),
                )

                cpl_label: Optional[QLabel] = None
                if show_cpl:
                    cpl_label = QLabel(cpl_text)
                    cpl_label.setFont(value_font)
                    cpl_label.setStyleSheet(
                        f"color: rgb({text_color.red()}, {text_color.green()}, {text_color.blue()}); "
                        "border: none; background: transparent;"
                    )
                    cpl_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

                grid.addWidget(eco_label, row_idx, 0)
                grid.addWidget(name_row, row_idx, 1)
                grid.addWidget(games_label, row_idx, 2)
                if cpl_label is not None:
                    grid.addWidget(cpl_label, row_idx, 3)

                # Track row for responsive updates
                self._openings_items.append(
                    {
                        "eco_label": eco_label,
                        "name_label": name_label,
                        "encyclopedia_btn": encyclopedia_btn,
                        "games_label": games_label,
                        "cpl_label": cpl_label,
                        "full_name": full_name,
                    }
                )

                row_idx += 1

            grid_widget = QWidget()
            grid_widget.setLayout(grid)
            grid_widget.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
            layout.addWidget(grid_widget)
            layout.addSpacing(section_spacing)

        # Build sections from AggregatedPlayerStats
        if stats.top_openings:
            top_rows: List[Tuple[str, Optional[str], Optional[float], int]] = [
                (eco, opening_name, None, count) for eco, opening_name, count in stats.top_openings
            ]
            _add_openings_section("Most Played:", top_rows, show_cpl=False)

        if stats.worst_accuracy_openings:
            worst_rows: List[Tuple[str, Optional[str], Optional[float], int]] = [
                (eco, opening_name, avg_cpl, count)
                for eco, opening_name, avg_cpl, count in stats.worst_accuracy_openings
            ]
            _add_openings_section("Worst Accuracy:", worst_rows, show_cpl=True)

        if stats.best_accuracy_openings:
            best_rows: List[Tuple[str, Optional[str], Optional[float], int]] = [
                (eco, opening_name, avg_cpl, count)
                for eco, opening_name, avg_cpl, count in stats.best_accuracy_openings
            ]
            _add_openings_section("Best Accuracy:", best_rows, show_cpl=True)

        layout.addStretch()

        # Update visibility based on initial width (for text blocks)
        QTimer.singleShot(0, self._update_openings_visibility)

        return widget

    def _opening_encyclopedia_button(
        self,
        eco: str,
        opening_name: str,
        text_color: QColor,
        openings_copy: Dict[str, Any],
    ) -> Optional[QToolButton]:
        if not opening_name or not self._opening_encyclopedia.available:
            return None
        if not self._opening_encyclopedia.has_entry(opening_name, eco):
            return None
        button_size = int(openings_copy["encyclopedia_button_size"])
        icon_size = int(openings_copy["encyclopedia_icon_size"])
        button = QToolButton()
        button.setAutoRaise(True)
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.setFixedSize(button_size, button_size)
        button.setIconSize(QSize(icon_size, icon_size))
        tint = (text_color.red(), text_color.green(), text_color.blue())
        button.setIcon(themed_icon_from_svg(SVG_MENU_INFO, tint))
        button.setStyleSheet(
            "QToolButton { background: transparent; border: none; padding: 0px; }"
        )
        button.clicked.connect(
            lambda checked=False, name=opening_name, code=eco: self._open_opening_encyclopedia(name, code)
        )
        self._openings_tips.attach(
            button,
            HoverDetailTip(
                openings_copy["encyclopedia_tooltip_title"],
                body=openings_copy["encyclopedia_tooltip_body"],
            ),
        )
        return button

    def _open_opening_encyclopedia(self, opening_name: str, eco: str) -> None:
        entry = self._opening_encyclopedia.lookup(opening_name, eco)
        if entry is None:
            return
        OpeningEncyclopediaDialog.show_entry(
            self.config,
            entry,
            self._opening_encyclopedia,
            parent=self.window(),
        )

    def _on_opening_summary_games_clicked(self, eco: str, opening_name: Optional[str]) -> None:
        if self._stats_controller is None:
            return
        games_with_sources = self._stats_controller.get_opening_summary_games_with_sources(
            eco, opening_name
        )
        self._open_games_in_search_results_tab(games_with_sources)
    
    def _create_repeated_position_errors_widget(
        self,
        patterns: List["ErrorPattern"],
        text_color: QColor,
        label_font: QFont,
        value_font: QFont,
        bg_color: QColor,
        border_color: QColor,
        widgets_config: Dict[str, Any],
    ) -> QWidget:
        """Create repeated same-position error cards (no coverage slider)."""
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
        widget.setSizePolicy(QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Minimum)
        widget.setMinimumWidth(0)
        widget.setMaximumWidth(16777215)

        layout = QVBoxLayout(widget)
        bottom_margin = max(section_margins[1], section_margins[3])
        layout.setContentsMargins(section_margins[0], section_margins[1], section_margins[2], bottom_margin)
        layout.setSpacing(section_spacing)

        self._repeated_position_errors_widget = widget
        self._repeated_position_error_items = []
        self._error_patterns_label_font = label_font
        self._error_patterns_value_font = value_font
        self._error_patterns_text_color = text_color

        for i, pattern in enumerate(patterns):
            pattern_data = self._create_error_pattern_item(
                pattern, text_color, label_font, value_font, bg_color, border_color, widgets_config
            )
            layout.addWidget(pattern_data['item'])
            self._repeated_position_error_items.append(pattern_data)
            if i == len(patterns) - 1:
                layout.addSpacing(2)

        QTimer.singleShot(0, self._update_error_patterns_visibility)
        return widget

    def _create_error_patterns_widget(self, patterns: List["ErrorPattern"],
                                     text_color: QColor, label_font: QFont, value_font: QFont,
                                     bg_color: QColor, border_color: QColor,
                                     widgets_config: Dict[str, Any]) -> QWidget:
        """Create error patterns widget."""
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
        
        # Set size policy to prevent expansion - use Minimum instead of Expanding
        widget.setSizePolicy(QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Minimum)
        widget.setMinimumWidth(0)  # Allow widget to shrink
        widget.setMaximumWidth(16777215)  # Will be constrained by parent
        
        layout = QVBoxLayout(widget)
        # Ensure bottom margin matches top margin for consistent padding
        # Use top margin value for bottom to ensure equal padding
        bottom_margin = max(section_margins[1], section_margins[3])  # Use the larger of top or original bottom
        layout.setContentsMargins(section_margins[0], section_margins[1], section_margins[2], bottom_margin)
        layout.setSpacing(section_spacing)
        
        # Store reference for responsive width handling and HTML rebuild
        self._error_patterns_widget = widget
        self._error_pattern_items = []
        self._error_patterns_label_font = label_font
        self._error_patterns_value_font = value_font
        self._error_patterns_text_color = text_color

        ui_config = self.config.get('ui', {})
        panel_config = ui_config.get('panels', {}).get('detail', {})
        player_stats_config = panel_config.get('player_stats', {})
        error_patterns_config = player_stats_config.get('error_patterns', {})
        slider_cfg = error_patterns_config.get('coverage_slider', {}) if isinstance(
            error_patterns_config.get('coverage_slider'), dict
        ) else {}
        slider_label_text = slider_cfg.get('label', 'Min. share of games')
        slider_tooltip = slider_cfg.get(
            'tooltip',
            'Show patterns that appear in at least this share of relevant games',
        )
        empty_text = slider_cfg.get(
            'empty_text',
            'No patterns at this cutoff. Lower the slider to see less frequent issues.',
        )
        try:
            self._error_pattern_cutoff_debounce_ms = max(
                0, int(slider_cfg.get("debounce_ms", 150))
            )
        except (TypeError, ValueError):
            self._error_pattern_cutoff_debounce_ms = 150

        from app.services.error_pattern_service import coverage_cutoff_range

        min_pct, max_pct, _default = coverage_cutoff_range(self.config)
        cutoff = self._error_pattern_coverage_cutoff()

        slider_row = QWidget()
        slider_row.setStyleSheet("background: transparent; border: none;")
        slider_layout = QHBoxLayout(slider_row)
        slider_layout.setContentsMargins(0, 0, 0, 0)
        slider_layout.setSpacing(8)
        slider_caption = QLabel(str(slider_label_text))
        slider_caption.setFont(label_font)
        slider_caption.setStyleSheet(
            f"color: rgb({text_color.red()}, {text_color.green()}, {text_color.blue()}); "
            "background: transparent; border: none;"
        )
        slider_caption.setToolTip(str(slider_tooltip))
        slider_layout.addWidget(slider_caption)

        slider = NoWheelSlider(Qt.Orientation.Horizontal)
        slider.setMinimum(int(round(min_pct)))
        slider.setMaximum(int(round(max_pct)))
        slider.setValue(int(round(cutoff)))
        slider.setSingleStep(1)
        slider.setPageStep(5)
        slider.setToolTip(str(slider_tooltip))
        groove_color = _qcolor_from_rgb(slider_cfg.get("groove_color"), border_color)
        handle_color = _qcolor_from_rgb(slider_cfg.get("handle_color"), text_color)
        groove = f"rgb({groove_color.red()}, {groove_color.green()}, {groove_color.blue()})"
        handle = f"rgb({handle_color.red()}, {handle_color.green()}, {handle_color.blue()})"
        slider.setStyleSheet(
            f"""
            QSlider {{ background: transparent; border: none; }}
            QSlider::groove:horizontal {{
                height: 4px;
                background: {groove};
                border-radius: 2px;
            }}
            QSlider::handle:horizontal {{
                width: 12px;
                height: 12px;
                margin: -4px 0;
                background: {handle};
                border-radius: 6px;
            }}
            """
        )
        slider_layout.addWidget(slider, 1)
        value_label = QLabel(f"{int(round(cutoff))}%")
        value_label.setFont(value_font)
        value_label.setStyleSheet(
            f"color: rgb({text_color.red()}, {text_color.green()}, {text_color.blue()}); "
            "background: transparent; border: none;"
        )
        value_label.setMinimumWidth(36)
        slider_layout.addWidget(value_label)
        layout.addWidget(slider_row)
        self._error_pattern_coverage_slider = slider
        self._error_pattern_coverage_value_label = value_label

        empty_label = QLabel(str(empty_text))
        empty_label.setFont(label_font)
        empty_label.setWordWrap(True)
        empty_label.setStyleSheet(
            f"color: rgb({text_color.red()}, {text_color.green()}, {text_color.blue()}); "
            "background: transparent; border: none;"
        )
        empty_label.setVisible(False)
        layout.addWidget(empty_label)
        self._error_pattern_empty_label = empty_label

        slider.valueChanged.connect(self._on_error_pattern_coverage_slider_changed)
        slider.sliderReleased.connect(self._on_error_pattern_coverage_slider_released)

        # Add each pattern
        for i, pattern in enumerate(patterns):
            pattern_data = self._create_error_pattern_item(
                pattern, text_color, label_font, value_font, bg_color, border_color, widgets_config
            )
            pattern_widget = pattern_data['item']
            layout.addWidget(pattern_widget)
            self._error_pattern_items.append(pattern_data)
            
            # Add extra spacing after the last item to ensure bottom padding
            if i == len(patterns) - 1:
                # Add explicit spacing to guarantee bottom margin is visible
                layout.addSpacing(2)
        
        self._apply_error_pattern_coverage_filter(cutoff)
        # Update visibility based on initial width
        QTimer.singleShot(0, self._update_error_patterns_visibility)
        
        return widget

    def _on_error_pattern_coverage_slider_changed(self, value: int) -> None:
        if getattr(self, "_error_pattern_cutoff_applying", False):
            return
        label = getattr(self, "_error_pattern_coverage_value_label", None)
        if label is not None:
            label.setText(f"{int(value)}%")
        self._error_pattern_cutoff_pending = float(value)
        delay = int(getattr(self, "_error_pattern_cutoff_debounce_ms", 150) or 0)
        timer = getattr(self, "_error_pattern_cutoff_debounce_timer", None)
        if delay <= 0 or timer is None:
            self._flush_error_pattern_coverage_cutoff()
            return
        timer.stop()
        timer.start(delay)

    def _on_error_pattern_coverage_slider_released(self) -> None:
        if getattr(self, "_error_pattern_cutoff_applying", False):
            return
        self._flush_error_pattern_coverage_cutoff()

    def _on_error_pattern_coverage_debounce_timeout(self) -> None:
        self._flush_error_pattern_coverage_cutoff()

    def _cancel_error_pattern_coverage_debounce(self) -> None:
        timer = getattr(self, "_error_pattern_cutoff_debounce_timer", None)
        if timer is not None:
            timer.stop()
        self._error_pattern_cutoff_pending = None

    def _flush_error_pattern_coverage_cutoff(self) -> None:
        timer = getattr(self, "_error_pattern_cutoff_debounce_timer", None)
        if timer is not None:
            timer.stop()
        pending = self._error_pattern_cutoff_pending
        if pending is None:
            slider = getattr(self, "_error_pattern_coverage_slider", None)
            if slider is None:
                return
            pending = float(slider.value())
        self._error_pattern_cutoff_pending = None
        self._apply_error_pattern_coverage_filter(pending)
        try:
            from app.services.user_settings_service import UserSettingsService

            UserSettingsService.get_instance().update_player_stats_error_patterns(
                {"coverage_cutoff": float(pending)}
            )
        except Exception:
            pass

    def _apply_error_pattern_coverage_filter(self, cutoff: Optional[float] = None) -> None:
        if cutoff is None:
            cutoff = self._error_pattern_coverage_cutoff()
        shown = 0
        for pattern_data in getattr(self, "_error_pattern_items", []) or []:
            pattern = pattern_data.get("pattern")
            item = pattern_data.get("item")
            coverage = float(getattr(pattern, "game_coverage", 0.0) or 0.0) if pattern is not None else 0.0
            visible = coverage + 1e-9 >= float(cutoff)
            if item is not None:
                try:
                    item.setVisible(visible)
                except RuntimeError:
                    continue
            if visible:
                shown += 1
        empty = getattr(self, "_error_pattern_empty_label", None)
        if empty is not None:
            try:
                empty.setVisible(shown == 0)
            except RuntimeError:
                pass
        label = getattr(self, "_error_pattern_coverage_value_label", None)
        if label is not None:
            try:
                label.setText(f"{int(round(float(cutoff)))}%")
            except RuntimeError:
                pass
        self._update_error_patterns_visibility()
    
    def _create_error_pattern_item(self, pattern: "ErrorPattern",
                                  text_color: QColor, label_font: QFont, value_font: QFont,
                                  bg_color: QColor, border_color: QColor,
                                  widgets_config: Dict[str, Any]) -> QWidget:
        """Create a single error pattern item using the unified row builder."""
        # Get error patterns config
        ui_config = self.config.get('ui', {})
        panel_config = ui_config.get('panels', {}).get('detail', {})
        player_stats_config = panel_config.get('player_stats', {})
        error_patterns_config = player_stats_config.get('error_patterns', {})
        
        severity_indicator_config = error_patterns_config.get('severity_indicator', {})
        severity_colors_config = severity_indicator_config.get('colors', {})
        severity_colors = {
            "critical": severity_colors_config.get('critical', [255, 100, 100]),
            "high": severity_colors_config.get('high', [255, 150, 100]),
            "moderate": severity_colors_config.get('moderate', [255, 200, 100]),
            "low": severity_colors_config.get('low', [200, 200, 100])
        }
        severity_color = severity_colors.get(pattern.severity, severity_colors_config.get('default', [150, 150, 150]))
        
        ref_plies = getattr(pattern, "related_ref_plies", None)
        coverage = float(getattr(pattern, "game_coverage", None) or pattern.percentage or 0.0)
        if ref_plies:
            num_occurrences = len(ref_plies)
            num_games = len(pattern.related_games)
            freq_text = (
                f"({num_occurrences} occurrence{'s' if num_occurrences != 1 else ''} in "
                f"{num_games} game{'s' if num_games != 1 else ''}, {coverage:.1f}%)"
            )
            button_text = f"View {num_occurrences} →" if pattern.related_games else None
        else:
            n_games = len(pattern.related_games or [])
            if n_games:
                freq_text = (
                    f"({n_games} game{'s' if n_games != 1 else ''}, {coverage:.1f}%)"
                )
            else:
                freq_text = f"({pattern.frequency} occurrences, {coverage:.1f}%)"
            button_text = f"View {n_games} →" if n_games else None
        
        row_data = self._create_indicator_item_row(
            title_text=pattern.description,
            detail_text=freq_text,
            indicator_color=severity_color,
            label_font=label_font,
            value_font=value_font,
            text_color=text_color,
            bg_color=bg_color,
            border_color=border_color,
            section_config=error_patterns_config,
            button_text=button_text,
        )
        
        view_button = row_data["button"]
        if view_button and pattern.related_games:
            view_button.clicked.connect(lambda checked, p=pattern: self._on_view_pattern_games(p))
        
        # Return item data for responsive handling (title_label and detail_label are the same block label)
        return {
            'item': row_data["item"],
            'button': view_button,
            'desc_label': row_data["title_label"],
            'freq_label': row_data["detail_label"],
            'full_text': pattern.description,
            'freq_text': freq_text,
            'pattern': pattern,
        }
    
    def _on_view_pattern_games(self, pattern: "ErrorPattern") -> None:
        """Handle click on 'View games' button for a pattern.

        If an open-in-search-results callback is set, opens the pattern's games in a Search Results tab.
        Otherwise falls back to grouping by database and highlighting in the database with the most games.
        """
        if not pattern.related_games:
            return
        if self._on_open_pattern_games_in_search_results:
            self._on_open_pattern_games_in_search_results(pattern)
            return
        if not self._database_panel or not self._stats_controller:
            return
        # Fallback: group games by database, switch to database with most games, highlight
        games_by_database: Dict[DatabaseModel, List[int]] = {}
        for game in pattern.related_games:
            result = self._stats_controller.find_game_in_databases(game, use_all_databases=True)
            if result:
                database, row_index = result
                if database not in games_by_database:
                    games_by_database[database] = []
                games_by_database[database].append(row_index)
        if not games_by_database:
            return
        target_database = max(games_by_database.items(), key=lambda x: len(x[1]))[0]
        target_row_indices = games_by_database[target_database]
        self._stats_controller.highlight_rows(target_database, target_row_indices)

    def _on_endgame_tree_item_double_clicked(self, item) -> None:
        """Open games for the double-clicked endgame type/group row in a Search Results tab."""
        if not item or not self._stats_controller:
            return
        filter_data = item.data(0, Qt.ItemDataRole.UserRole)
        if not filter_data or not isinstance(filter_data, (list, tuple)) or len(filter_data) != 2:
            return
        kind, key = filter_data[0], filter_data[1]
        if kind == "group":
            games_with_sources = self._stats_controller.get_games_for_endgame_filter(group_key=key)
        elif kind == "type":
            games_with_sources = self._stats_controller.get_games_for_endgame_filter(raw_type=key)
        else:
            return
        if not games_with_sources:
            return
        self._open_games_in_search_results_tab(games_with_sources)

    def _open_games_in_search_results_tab(self, games_with_sources: List[Tuple[Any, str]]) -> None:
        """Open a Search Results tab with the given (GameData, source_name) list. Used by opening tree and endgame tree."""
        if not games_with_sources or not self._database_panel:
            return
        main_window = self._database_panel.parent()
        while main_window is not None and not hasattr(main_window, "controller"):
            main_window = main_window.parent()
        if not main_window or not hasattr(main_window, "controller"):
            return
        app_controller = main_window.controller
        if not hasattr(app_controller, "get_search_controller"):
            return
        search_controller = app_controller.get_search_controller()
        if not search_controller:
            return
        search_results_model = search_controller.create_search_results_model(games_with_sources)
        if not hasattr(self._database_panel, "add_search_results_tab"):
            return
        tab_index = self._database_panel.add_search_results_tab(search_results_model)
        tab_widget = getattr(self._database_panel, "tab_widget", None)
        if tab_widget is not None and hasattr(tab_widget, "setCurrentIndex"):
            tab_widget.setCurrentIndex(tab_index)

    def _on_opening_tree_item_double_clicked(self, item) -> None:
        """Open games corresponding to the double-clicked opening tree node in a Search Results tab."""
        if not item or not self._stats_controller:
            return
        san_path = item.data(0, Qt.ItemDataRole.UserRole)
        if not san_path:
            return
        # Resolve games for this opening path
        try:
            games_with_sources = self._stats_controller.get_games_for_opening_path(san_path)
        except Exception:
            return
        if not games_with_sources:
            return
        self._open_games_in_search_results_tab(games_with_sources)

    def _adjust_opening_tree_height(self, delta: int) -> None:
        """Adjust the opening tree height by delta, clamped to configured min/max."""
        if not self._opening_tree_widget:
            return
        if self._opening_tree_height_step <= 0:
            return
        new_height = self._opening_tree_current_height + int(delta)
        # Clamp to min/max
        if self._opening_tree_min_height > 0:
            new_height = max(self._opening_tree_min_height, new_height)
        if self._opening_tree_max_height > 0:
            new_height = min(self._opening_tree_max_height, new_height)
        if new_height == self._opening_tree_current_height:
            return
        self._opening_tree_current_height = new_height
        self._opening_tree_widget.setFixedHeight(new_height)
        self._update_opening_tree_height_buttons()

    def _update_opening_tree_height_buttons(self) -> None:
        """Enable/disable opening tree height buttons when min/max are reached."""
        if not self._opening_tree_widget:
            return
        can_decrease = (
            self._opening_tree_min_height > 0
            and self._opening_tree_current_height > self._opening_tree_min_height
        )
        can_increase = (
            self._opening_tree_max_height > 0
            and self._opening_tree_current_height < self._opening_tree_max_height
        )
        if self._opening_tree_decrease_button is not None:
            self._opening_tree_decrease_button.setEnabled(can_decrease)
        if self._opening_tree_increase_button is not None:
            self._opening_tree_increase_button.setEnabled(can_increase)

    def _adjust_endgame_tree_height(self, delta: int) -> None:
        """Adjust the endgame type tree height by delta, clamped to configured min/max."""
        if not self._endgame_tree_widget:
            return
        if self._endgame_tree_height_step <= 0:
            return
        new_height = self._endgame_tree_current_height + int(delta)
        if self._endgame_tree_min_height > 0:
            new_height = max(self._endgame_tree_min_height, new_height)
        if self._endgame_tree_max_height > 0:
            new_height = min(self._endgame_tree_max_height, new_height)
        if new_height == self._endgame_tree_current_height:
            return
        self._endgame_tree_current_height = new_height
        self._endgame_tree_widget.setFixedHeight(new_height)
        self._update_endgame_tree_height_buttons()

    def _update_endgame_tree_height_buttons(self) -> None:
        """Enable/disable endgame tree height buttons when min/max are reached."""
        if not self._endgame_tree_widget:
            return
        can_decrease = (
            self._endgame_tree_min_height > 0
            and self._endgame_tree_current_height > self._endgame_tree_min_height
        )
        can_increase = (
            self._endgame_tree_max_height > 0
            and self._endgame_tree_current_height < self._endgame_tree_max_height
        )
        if self._endgame_tree_decrease_button is not None:
            self._endgame_tree_decrease_button.setEnabled(can_decrease)
        if self._endgame_tree_increase_button is not None:
            self._endgame_tree_increase_button.setEnabled(can_increase)
    
    def _ensure_kpi_explain_popup(self) -> KpiExplainPopup:
        popup = self._kpi_explain_popup
        if popup is None:
            popup = KpiExplainPopup(self.config, self)
            self._kpi_explain_popup = popup
        return popup

    def _hide_kpi_explain_popup(self, *_args) -> None:
        popup = getattr(self, "_kpi_explain_popup", None)
        if popup is not None:
            popup.hide()

    def _hide_hover_popups(self, *_args) -> None:
        self._hide_kpi_explain_popup()
        chart = getattr(self, "_time_pressure_chart", None)
        if chart is not None:
            chart.hide_hover_popup()

    def hideEvent(self, event) -> None:  # noqa: N802
        self._hide_hover_popups()
        super().hideEvent(event)

    def _add_stat_row(self, grid: QGridLayout, row: int, label_text: str, value_text: str,
                     label_font: QFont, value_font: QFont, text_color: QColor,
                     *, kpi_id: Optional[str] = None, kpi_value: Optional[float] = None,
                     kpi_display: Optional[str] = None) -> None:
        """Add a statistics row to a grid.
        
        Grid has 3 columns: 0=label (left), 1=stretch (flexible), 2=value (right)
        """
        label = QLabel(label_text)
        label.setFont(label_font)
        label.setStyleSheet(f"color: rgb({text_color.red()}, {text_color.green()}, {text_color.blue()}); border: none; background: transparent;")
        label.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        # Set size policy to use preferred width but allow shrinking
        label.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Minimum)
        label.setMinimumWidth(0)  # Allow label to shrink if needed
        grid.addWidget(label, row, 0)
        
        # Column 1 is the stretch column - no widget needed, it's handled by column stretch
        
        tip = None
        if kpi_id is not None and kpi_value is not None:
            tip = build_kpi_tip(
                kpi_id,
                float(kpi_value),
                kpi_display if kpi_display is not None else value_text,
                self.config,
                value_label="Overall",
            )
        if tip is not None:
            value: QLabel = HoverableKpiValueLabel(value_text)
            value.attach_kpi_tip(tip, self._ensure_kpi_explain_popup())
        else:
            value = QLabel(value_text)
        value.setFont(value_font)
        value.setStyleSheet(f"color: rgb({text_color.red()}, {text_color.green()}, {text_color.blue()}); border: none; background: transparent;")
        value.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        # Set size policy to use preferred width but allow shrinking
        value.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Minimum)
        value.setMinimumWidth(0)  # Allow value to shrink if needed
        grid.addWidget(value, row, 2)  # Value in column 2
    
    def _add_stat_row_with_color(self, grid: QGridLayout, row: int, label_text: str, value_text: str,
                                 color: List[int], color_indicator_size: List[int], border_color: QColor,
                                 label_font: QFont, value_font: QFont, text_color: QColor) -> None:
        """Add a statistics row to a grid with a colored circle indicator."""
        # Create a horizontal layout for color indicator and label (close together)
        indicator_label_layout = QHBoxLayout()
        indicator_label_layout.setContentsMargins(0, 0, 0, 0)
        indicator_label_layout.setSpacing(5)  # Small spacing between indicator and label
        
        # Color indicator widget - use QLabel to avoid default widget borders
        color_widget = QLabel()
        color_widget.setFixedSize(color_indicator_size[0], color_indicator_size[1])
        # Ensure color is a valid tuple/list with 3 elements
        color_r = color[0] if isinstance(color, (list, tuple)) and len(color) >= 1 else 150
        color_g = color[1] if isinstance(color, (list, tuple)) and len(color) >= 2 else 150
        color_b = color[2] if isinstance(color, (list, tuple)) and len(color) >= 3 else 150
        color_widget.setStyleSheet(f"""
            QLabel {{
                background-color: rgb({color_r}, {color_g}, {color_b});
                border: none;
                border-radius: {color_indicator_size[0] // 2}px;
            }}
        """)
        color_widget.setText("")  # Empty text, just background color
        indicator_label_layout.addWidget(color_widget)
        
        # Label
        label = QLabel(label_text)
        label.setFont(label_font)
        label.setStyleSheet(f"color: rgb({text_color.red()}, {text_color.green()}, {text_color.blue()}); border: none;")
        label.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        indicator_label_layout.addWidget(label)
        indicator_label_layout.addStretch()  # Push content to the left
        
        # Create a widget to hold the indicator and label layout
        indicator_label_widget = QWidget()
        indicator_label_widget.setLayout(indicator_label_layout)
        # Ensure parent widget has no border that might show through
        indicator_label_widget.setStyleSheet("QWidget { border: none; background: transparent; }")
        grid.addWidget(indicator_label_widget, row, 0, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        
        # Value
        value = QLabel(value_text)
        value.setFont(value_font)
        value.setStyleSheet(f"color: rgb({text_color.red()}, {text_color.green()}, {text_color.blue()}); border: none;")
        value.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        grid.addWidget(value, row, 1)
    
    def _setup_move_classification_animation(self) -> None:
        """Setup animation for move classification legend fade in/out and width change."""
        if not self._move_classification_legend_widget or not self._move_classification_opacity_effect:
            return
        
        # Check if widget is still valid (not deleted)
        try:
            if not hasattr(self._move_classification_legend_widget, 'parent'):
                self._move_classification_legend_widget = None
                return
        except RuntimeError:
            # Widget was deleted
            self._move_classification_legend_widget = None
            return
        
        # Opacity animation
        opacity_animation = QPropertyAnimation(self._move_classification_opacity_effect, b"opacity", self)
        opacity_animation.setDuration(self.animation_duration)
        opacity_animation.setEasingCurve(QEasingCurve.Type.InOutQuad)
        
        # Width animation (to allow pie chart to expand) - animate both min and max width
        self._move_classification_width_animation = QPropertyAnimation(self._move_classification_legend_widget, b"maximumWidth", self)
        self._move_classification_width_animation.setDuration(self.animation_duration)
        self._move_classification_width_animation.setEasingCurve(QEasingCurve.Type.InOutQuad)
        
        # Also animate minimum width to ensure complete collapse
        self._move_classification_min_width_animation = QPropertyAnimation(self._move_classification_legend_widget, b"minimumWidth", self)
        self._move_classification_min_width_animation.setDuration(self.animation_duration)
        self._move_classification_min_width_animation.setEasingCurve(QEasingCurve.Type.InOutQuad)
        
        # Store full width for restoration
        if self._move_classification_full_width <= 0:
            self._move_classification_full_width = max(0, self._move_classification_legend_widget.sizeHint().width())
        
        self._move_classification_animation = QParallelAnimationGroup(self)
        self._move_classification_animation.addAnimation(opacity_animation)
        self._move_classification_animation.addAnimation(self._move_classification_width_animation)
        self._move_classification_animation.addAnimation(self._move_classification_min_width_animation)
        self._move_classification_animation.finished.connect(self._on_move_classification_animation_finished)

    def _player_stats_content_inner_width(self) -> int:
        """Width for children of ``content_layout`` (viewport minus that layout's left/right margins)."""
        sa = getattr(self, "scroll_area", None)
        lay = getattr(self, "content_layout", None)
        if sa is None or lay is None:
            return 0
        vw = sa.viewport().width()
        if vw <= 0:
            return 0
        m = lay.contentsMargins()
        return max(0, vw - m.left() - m.right())

    def _sync_player_stats_content_widget_width_to_viewport(self) -> None:
        """Keep scroll document width equal to the viewport so wide minimumSizeHints cannot force a horizontal bar."""
        cw = getattr(self, "content_widget", None)
        sa = getattr(self, "scroll_area", None)
        if cw is None or sa is None:
            return
        vw = sa.viewport().width()
        if vw <= 0:
            return
        cw.setFixedWidth(vw)
    
    def _update_move_classification_visibility(self) -> None:
        """Update visibility of move classification legend based on available width."""
        if not self._move_classification_legend_widget or not hasattr(self, 'scroll_area'):
            return
        
        # Get current width of the scroll area viewport (actual visible width)
        available_width = self.scroll_area.viewport().width()
        
        # If widget hasn't been laid out yet (width is 0), skip check
        if available_width == 0:
            return
        
        # Estimate minimum width needed for legend
        # Pie chart needs ~200px, legend needs ~250px, spacing ~20px
        # Total: ~470px, use threshold from config
        should_show = available_width >= self.move_classification_collapse_threshold
        
        # Get current state
        animation_running = False
        if self._move_classification_animation:
            animation_running = self._move_classification_animation.state() == QAbstractAnimation.State.Running
        
        is_visible = self._move_classification_visible
        
        # Only update if state changed and animation is not running
        if should_show != is_visible and not animation_running:
            self._set_move_classification_visible(should_show)
    
    def _set_move_classification_visible(self, visible: bool) -> None:
        """Set move classification legend visibility with animation."""
        if not self._move_classification_legend_widget or not self._move_classification_opacity_effect:
            return
        
        # Check if widget is still valid (not deleted)
        try:
            if not hasattr(self._move_classification_legend_widget, 'parent'):
                self._move_classification_legend_widget = None
                return
        except RuntimeError:
            # Widget was deleted
            self._move_classification_legend_widget = None
            return
        
        if not self._move_classification_animation or not self._move_classification_width_animation:
            # No animation - just set visibility and width
            try:
                self._move_classification_legend_widget.setVisible(visible)
                if visible:
                    self._move_classification_legend_widget.setMaximumWidth(16777215)  # QWIDGETSIZE_MAX
                else:
                    self._move_classification_legend_widget.setMaximumWidth(0)
                self._move_classification_visible = visible
            except RuntimeError:
                # Widget was deleted
                self._move_classification_legend_widget = None
            return
        
        if self._move_classification_visible == visible and not self._move_classification_visibility_pending:
            return
        
        self._move_classification_visibility_pending = True
        
        self._move_classification_animation.stop()
        
        try:
            if visible:
                self._move_classification_legend_widget.setVisible(True)
                # Restore full width
                if self._move_classification_full_width <= 0:
                    self._move_classification_full_width = max(0, self._move_classification_legend_widget.sizeHint().width())
            
            # Animate opacity
            current_opacity = self._move_classification_opacity_effect.opacity()
            self._move_classification_animation.animationAt(0).setStartValue(current_opacity)
            self._move_classification_animation.animationAt(0).setEndValue(1.0 if visible else 0.0)
            
            # Animate maximum width
            current_max_width = self._move_classification_legend_widget.maximumWidth()
            end_max_width = self._move_classification_full_width if visible else 0
            if end_max_width <= 0 and visible:
                end_max_width = max(0, self._move_classification_legend_widget.sizeHint().width())
        except RuntimeError:
            # Widget was deleted during operation
            self._move_classification_legend_widget = None
            return
        
        self._move_classification_width_animation.setStartValue(max(0, current_max_width))
        self._move_classification_width_animation.setEndValue(max(0, end_max_width))
        
        # Animate minimum width (to ensure complete collapse)
        current_min_width = self._move_classification_legend_widget.minimumWidth()
        end_min_width = 0 if not visible else self._move_classification_legend_widget.sizeHint().width()
        
        self._move_classification_min_width_animation.setStartValue(current_min_width)
        self._move_classification_min_width_animation.setEndValue(end_min_width)
        
        self._move_classification_animation.start()
    
    def _on_move_classification_animation_finished(self) -> None:
        """Handle move classification animation finished."""
        # Check if widgets are still valid before accessing
        if not self._move_classification_legend_widget:
            return
        try:
            if not hasattr(self._move_classification_legend_widget, 'parent'):
                self._move_classification_legend_widget = None
                return
        except RuntimeError:
            self._move_classification_legend_widget = None
            return
        
        self._move_classification_visible = not (self._move_classification_opacity_effect.opacity() < 0.5)
        self._move_classification_visibility_pending = False
        
        try:
            if not self._move_classification_visible:
                self._move_classification_legend_widget.setVisible(False)
                self._move_classification_legend_widget.setMaximumWidth(0)
                self._move_classification_legend_widget.setMinimumWidth(0)
            else:
                # Restore widths to allow natural sizing
                self._move_classification_legend_widget.setMaximumWidth(16777215)  # QWIDGETSIZE_MAX
                # Let minimum width be determined by content
            
            # Force layout update to redistribute space
            if self._move_accuracy_widget:
                try:
                    # Get the content layout (parent of pie chart and legend)
                    parent = self._move_classification_legend_widget.parent()
                    if parent:
                        layout = parent.layout()
                        if layout:
                            # Invalidate the layout to force recalculation
                            layout.invalidate()
                            parent.updateGeometry()
                            parent.update()
                            # Also update the move accuracy widget
                            if hasattr(self._move_accuracy_widget, 'updateGeometry'):
                                self._move_accuracy_widget.updateGeometry()
                                self._move_accuracy_widget.update()
                            # Force a layout recalculation
                            QApplication.processEvents()
                except RuntimeError:
                    # Widgets were deleted
                    self._move_accuracy_widget = None
                    self._move_classification_legend_widget = None
        except RuntimeError:
            # Widget was deleted during operation
            self._move_classification_legend_widget = None
    
    def _update_error_patterns_visibility(self) -> None:
        """Update error / repeated-position pattern row truncation based on width."""
        self._update_pattern_card_list_visibility(
            self._error_patterns_widget,
            self._error_pattern_items,
        )
        self._update_pattern_card_list_visibility(
            getattr(self, "_repeated_position_errors_widget", None),
            getattr(self, "_repeated_position_error_items", None) or [],
        )

    def _update_pattern_card_list_visibility(
        self,
        section_widget: Optional[QWidget],
        pattern_items: List[Dict[str, Any]],
    ) -> None:
        """Update pattern card visibility and text truncation based on available width."""
        if not section_widget or not hasattr(self, 'scroll_area'):
            return
        
        # Check if widget is still valid (not deleted)
        try:
            if not hasattr(section_widget, 'parent'):
                return
        except RuntimeError:
            return
        
        # Viewport width drives collapse thresholds; inner width matches the content track (layout margins).
        viewport_width = self.scroll_area.viewport().width()
        if viewport_width == 0:
            return
        inner_w = self._player_stats_content_inner_width()
        if inner_w <= 0:
            return

        # Determine if we should show full content or compact
        should_show_full = viewport_width >= self.error_patterns_collapse_threshold

        ui_config = self.config.get('ui', {})
        panel_config = ui_config.get('panels', {}).get('detail', {})
        player_stats_config = panel_config.get('player_stats', {})
        error_patterns_config = player_stats_config.get('error_patterns', {})
        label_font = getattr(self, '_error_patterns_label_font', None)
        value_font = getattr(self, '_error_patterns_value_font', None)
        text_color = getattr(self, '_error_patterns_text_color', None)
        if not label_font or not value_font or not text_color:
            return

        ep_lay = section_widget.layout()
        ep_m = ep_lay.contentsMargins() if ep_lay is not None else None
        ep_lr = (ep_m.left() + ep_m.right()) if ep_m is not None else 0
        row_budget = max(50, inner_w - ep_lr)

        # Update each error pattern item
        for pattern_data in pattern_items:
            button = pattern_data.get('button')
            desc_label = pattern_data.get('desc_label')
            full_text = pattern_data.get('full_text', '')
            freq_text = pattern_data.get('freq_text', '')

            if not desc_label:
                continue

            # Update button visibility with fade
            if button:
                if should_show_full:
                    button.setVisible(True)
                    button.setMaximumWidth(16777215)
                    if hasattr(button, 'graphicsEffect') and button.graphicsEffect():
                        button.graphicsEffect().setOpacity(1.0)
                else:
                    if not hasattr(button, 'graphicsEffect') or not button.graphicsEffect():
                        opacity_effect = QGraphicsOpacityEffect(button)
                        button.setGraphicsEffect(opacity_effect)
                    button.graphicsEffect().setOpacity(0.0)
                    button.setMaximumWidth(0)
                    button.setVisible(False)

            # Update block label content (two-line HTML). Keep title to one line (elide) so row height matches Games cards.
            item = pattern_data.get('item')
            item_margins_config = error_patterns_config.get('item_margins', [8, 6, 8, 6])
            item_margins = item_margins_config[0] + item_margins_config[2]
            severity_indicator_config = error_patterns_config.get('severity_indicator', {})
            indicator_size = severity_indicator_config.get('size', [12, 12])
            indicator_width = indicator_size[0]
            spacing = error_patterns_config.get('item_spacing', 8)
            truncation_config = error_patterns_config.get('truncation', {})
            min_text_width = truncation_config.get('min_text_width', 50)
            # Reserve space for the View button when visible so the title elides to one line.
            # Use the actual widget size hint (instead of a hardcoded pixel guess) to be robust across fonts/themes.
            button_reserve = 0
            if should_show_full and button and button.isVisible():
                try:
                    button_reserve = int(button.sizeHint().width()) + spacing
                except Exception:
                    button_reserve = 90
            estimated_available = max(
                min_text_width,
                row_budget - item_margins - indicator_width - spacing - button_reserve,
            )
            font_metrics = QFontMetrics(label_font)
            title_one_line = font_metrics.elidedText(full_text, Qt.TextElideMode.ElideRight, estimated_available)

            if should_show_full:
                html = self._build_two_line_html(
                    title_one_line, freq_text, error_patterns_config,
                    label_font, value_font, text_color,
                )
                desc_label.setTextFormat(Qt.TextFormat.RichText)
                desc_label.setText(html)
                desc_label.setWordWrap(False)
                # Fixed width keeps rich-text QLabel minimumSizeHint from exceeding the row (horizontal scrollbar).
                desc_label.setFixedWidth(estimated_available)
                desc_label.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
                if item:
                    item.setFixedWidth(row_budget)
                    item.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
            else:
                html = self._build_two_line_html(
                    title_one_line, "", error_patterns_config,
                    label_font, value_font, text_color,
                )
                desc_label.setTextFormat(Qt.TextFormat.RichText)
                desc_label.setText(html)
                desc_label.setWordWrap(False)
                desc_label.setFixedWidth(estimated_available)
                desc_label.setSizePolicy(QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Fixed)
                if item:
                    item.setFixedWidth(row_budget)
                    item.setSizePolicy(QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Minimum)

    def _update_top_games_visibility(self) -> None:
        """Update Games by Performance button visibility based on available width.

        Uses the same collapse threshold and fade-out behavior as error patterns.
        """
        if not self._top_games_widget or not hasattr(self, 'scroll_area'):
            return

        # Check if widget is still valid (not deleted) - can happen after content rebuild during bulk analysis
        try:
            if not hasattr(self._top_games_widget, 'parent'):
                self._top_games_widget = None
                return
        except RuntimeError:
            self._top_games_widget = None
            self._top_games_items = []
            return

        # Get current width of the scroll area viewport
        available_width = self.scroll_area.viewport().width()

        if available_width == 0:
            return

        # Reuse the error patterns collapse threshold for consistent behavior
        should_show_full = available_width >= self.error_patterns_collapse_threshold

        for item_data in self._top_games_items:
            button = item_data.get('button')
            if not button:
                continue
            try:
                # Update button visibility with the same fade pattern as error patterns
                if should_show_full:
                    button.setVisible(True)
                    button.setMaximumWidth(16777215)  # QWIDGETSIZE_MAX
                    if hasattr(button, 'graphicsEffect') and button.graphicsEffect():
                        button.graphicsEffect().setOpacity(1.0)
                else:
                    if not hasattr(button, 'graphicsEffect') or not button.graphicsEffect():
                        opacity_effect = QGraphicsOpacityEffect(button)
                        button.setGraphicsEffect(opacity_effect)
                    button.graphicsEffect().setOpacity(0.0)
                    button.setMaximumWidth(0)
                    button.setVisible(False)
            except RuntimeError:
                # Button was deleted (e.g. content rebuilt before this timer ran)
                continue
    
    def _update_openings_visibility(self) -> None:
        """Update openings rows based on available width (show/hide opening names)."""
        if not self._openings_widget or not hasattr(self, 'scroll_area'):
            return
        
        # Check if widget is still valid (not deleted)
        try:
            if not hasattr(self._openings_widget, 'parent'):
                self._openings_widget = None
                return
        except RuntimeError:
            # Widget was deleted
            self._openings_widget = None
            return
        
        viewport_width = self.scroll_area.viewport().width()
        if viewport_width == 0:
            return
        inner_w = self._player_stats_content_inner_width()
        if inner_w <= 0:
            return

        # Determine whether to show full names or elided (shortened) names
        show_full_names = viewport_width >= self.openings_collapse_threshold

        # QGridLayout column minimums (ECO + name) were forcing ~612px width even when names are elided.
        eco_full = max(0, int(getattr(self, "_openings_eco_col_min", 150)))
        name_full = max(0, int(getattr(self, "_openings_name_col_min", 100)))
        for grid in list(getattr(self, "_openings_grids", [])):
            try:
                if show_full_names:
                    grid.setColumnMinimumWidth(0, eco_full)
                    grid.setColumnMinimumWidth(1, name_full)
                else:
                    narrow_eco = max(28, min(eco_full, inner_w // 6))
                    grid.setColumnMinimumWidth(0, narrow_eco)
                    grid.setColumnMinimumWidth(1, 0)
            except RuntimeError:
                continue

        # Update opening tree header hint and columns based on width (when tree is present)
        if self._opening_tree_widget is not None:
            try:
                header_item = self._opening_tree_widget.headerItem()
                if header_item is not None:
                    if show_full_names:
                        header_item.setText(0, self._opening_tree_header_with_hint)
                    else:
                        header_item.setText(0, self._opening_tree_header_compact)

                # Simple, threshold-driven column visibility:
                # When narrow, keep: 0=Move/Opening, 1=Total, 5=Phase Acc.
                # Hide: 2=White, 3=Black, 4=Game Acc.
                col_count = self._opening_tree_widget.columnCount()
                if show_full_names:
                    # Show all columns when there is enough width.
                    for col in range(col_count):
                        self._opening_tree_widget.setColumnHidden(col, False)
                else:
                    # Narrow view: hide less important numeric columns.
                    for col in range(col_count):
                        if col in (2, 3, 4):
                            self._opening_tree_widget.setColumnHidden(col, True)
                        else:
                            self._opening_tree_widget.setColumnHidden(col, False)
            except RuntimeError:
                # Tree widget may have been deleted
                self._opening_tree_widget = None

        # Update endgame tree header hint and columns based on width (when tree is present)
        if self._endgame_tree_widget is not None:
            try:
                header_item = self._endgame_tree_widget.headerItem()
                if header_item is not None:
                    if show_full_names:
                        header_item.setText(0, self._endgame_tree_header_with_hint)
                    else:
                        header_item.setText(0, self._endgame_tree_header_compact)

                # Same behavior as opening tree:
                # Keep: 0=Endgame type, 1=Total, 5=Phase Acc.
                # Hide: 2=White, 3=Black, 4=Game Acc.
                col_count = self._endgame_tree_widget.columnCount()
                if show_full_names:
                    for col in range(col_count):
                        self._endgame_tree_widget.setColumnHidden(col, False)
                else:
                    for col in range(col_count):
                        if col in (2, 3, 4):
                            self._endgame_tree_widget.setColumnHidden(col, True)
                        else:
                            self._endgame_tree_widget.setColumnHidden(col, False)
            except RuntimeError:
                self._endgame_tree_widget = None
        
        # Update each openings row: truncate or restore the middle (name) column
        for item_data in self._openings_items:
            name_label: Optional[QLabel] = item_data.get("name_label")
            full_name: str = item_data.get("full_name", "")
            if not name_label:
                continue
            if not full_name:
                continue

            if show_full_names:
                # Restore full name
                name_label.setText(full_name)
            else:
                # Elide name text based on available width so ECO and metrics stay visible
                panel_config = self.config.get('ui', {}).get('panels', {}).get('detail', {})
                player_stats_config = panel_config.get('player_stats', {})
                openings_config = player_stats_config.get('openings', {})
                label_column_width = openings_config.get('label_column_width', 120)
                margins_width = openings_config.get('margins_width', 40)
                min_name_width = openings_config.get('min_value_width', 150)
                # Reserve some space for ECO and numeric columns (~140px as heuristic)
                reserved_for_other = label_column_width + margins_width + 140
                encyclopedia_btn = item_data.get("encyclopedia_btn")
                if encyclopedia_btn is not None:
                    reserved_for_other += int(
                        self.config["ui"]["panels"]["detail"]["player_stats"]["openings"][
                            "encyclopedia_button_size"
                        ]
                    )
                max_name_width = max(min_name_width, inner_w - reserved_for_other)

                metrics = QFontMetrics(name_label.font())
                elided = metrics.elidedText(full_name, Qt.TextElideMode.ElideRight, max_name_width)
                name_label.setText(elided)

    def _debug_player_stats_horizontal_scroll_after_resize(self) -> None:
        """TEMPORARY: print why horizontal scrollbar may appear (viewport vs content min widths).

        All output goes to stderr under prefix [PlayerStatsScrollDebug]. Toggle module flag
        ``_DEBUG_PLAYER_STATS_HORIZONTAL_SCROLL`` to disable.
        """
        import sys

        if not _DEBUG_PLAYER_STATS_HORIZONTAL_SCROLL:
            return

        tag = "[PlayerStatsScrollDebug]"
        cw = getattr(self, "content_widget", None)
        sa = getattr(self, "scroll_area", None)
        if cw is None or sa is None:
            print(f"{tag} skip: missing content_widget or scroll_area", file=sys.stderr)
            return

        try:
            vp = sa.viewport()
            vw, vh = vp.width(), vp.height()
            sb = sa.horizontalScrollBar()
            sb_vis = sb.isVisible() if sb is not None else False
            sb_page = sb.pageStep() if sb is not None else 0
            sb_max = sb.maximum() if sb is not None else 0
            sb_val = sb.value() if sb is not None else 0

            cw_min_w = cw.minimumWidth()
            cw_w = cw.width()
            cw_max_w = cw.maximumWidth()
            cw_sh = cw.sizeHint()
            cw_msh = cw.minimumSizeHint()

            print(
                f"{tag} viewport={vw}x{vh}  content_widget: width={cw_w} minW={cw_min_w} maxW={cw_max_w} "
                f"sizeHint.w={cw_sh.width()} minSizeHint.w={cw_msh.width()}",
                file=sys.stderr,
            )
            print(
                f"{tag} horizontalScrollBar: visible={sb_vis} value={sb_val} max={sb_max} pageStep={sb_page}",
                file=sys.stderr,
            )
            print(
                f"{tag} thresholds: move_classification>={getattr(self, 'move_classification_collapse_threshold', '?')} "
                f"error_patterns>={getattr(self, 'error_patterns_collapse_threshold', '?')} "
                f"openings>={getattr(self, 'openings_collapse_threshold', '?')}",
                file=sys.stderr,
            )

            if vw <= 0:
                print(f"{tag} skip widget walk: viewport width is 0 (not laid out yet)", file=sys.stderr)
                return

            widgets: List[QWidget] = [cw]
            try:
                widgets.extend(cw.findChildren(QWidget))
            except RuntimeError:
                print(f"{tag} aborted: content_widget invalid during findChildren", file=sys.stderr)
                return

            rows: List[Tuple[int, str, str, int, int, int, int, str, bool, str]] = []
            for w in widgets:
                try:
                    vis = w.isVisible()
                    min_w = w.minimumWidth()
                    max_w = w.maximumWidth()
                    sh_w = w.sizeHint().width()
                    msh_w = w.minimumSizeHint().width()
                    pol = w.sizePolicy().horizontalPolicy()
                    pol_name = str(pol).split(".")[-1] if pol is not None else "?"
                    eff = max(min_w, msh_w, sh_w)
                    cls = type(w).__name__
                    oname = w.objectName() or ""
                    prop_sec = ""
                    try:
                        sid = w.property("player_stats_section_id")
                        sname = w.property("section_name")
                        if sid:
                            prop_sec = str(sid)
                        elif sname:
                            prop_sec = str(sname)
                    except Exception:
                        prop_sec = ""
                    rows.append((eff, cls, oname, min_w, msh_w, sh_w, max_w, pol_name, vis, prop_sec))
                except RuntimeError:
                    continue

            rows.sort(key=lambda r: r[0], reverse=True)
            over = [r for r in rows if r[0] > vw]
            print(
                f"{tag} widgets with max(minW,minSizeHint.w,sizeHint.w) > viewport_w ({vw}): {len(over)}",
                file=sys.stderr,
            )
            limit = 35
            for i, r in enumerate(over[:limit]):
                eff, cls, oname, min_w, msh_w, sh_w, max_w, pol_name, vis, prop_sec = r
                sec = f" section={prop_sec!r}" if prop_sec else ""
                print(
                    f"{tag}   #{i+1} eff={eff} vis={vis} {cls} name={oname!r}{sec} "
                    f"minW={min_w} mshW={msh_w} shW={sh_w} maxW={max_w} hPolicy={pol_name}",
                    file=sys.stderr,
                )

            # Second pass: top eff overall (even if <= vw) for context
            print(f"{tag} top {limit} by eff (all descendants):", file=sys.stderr)
            for i, r in enumerate(rows[:limit]):
                eff, cls, oname, min_w, msh_w, sh_w, max_w, pol_name, vis, prop_sec = r
                sec = f" section={prop_sec!r}" if prop_sec else ""
                print(
                    f"{tag}   #{i+1} eff={eff} vis={vis} {cls} name={oname!r}{sec} "
                    f"minW={min_w} mshW={msh_w} shW={sh_w} maxW={max_w} hPolicy={pol_name}",
                    file=sys.stderr,
                )
        except Exception as e:
            print(f"{tag} error: {e}", file=sys.stderr)

    def _on_resize_debounce_timeout(self) -> None:
        """Run all visibility updates once after resize has settled (avoids stack overflow from rapid resizes)."""
        if self._updating_visibility:
            return
        self._updating_visibility = True
        try:
            self._sync_player_stats_content_widget_width_to_viewport()
            self._update_move_classification_visibility()
            self._update_top_games_visibility()
            self._update_error_patterns_visibility()
            self._update_openings_visibility()
        finally:
            self._updating_visibility = False
        self._debug_player_stats_horizontal_scroll_after_resize()
        try:
            self._sync_bottom_stretch()
        except Exception:
            pass

    def eventFilter(self, obj: QWidget, event: QEvent) -> bool:
        """Event filter to monitor width changes for responsive layout."""
        if obj == self.scroll_area and event.type() == QEvent.Type.Resize:
            # Skip scheduling while building content to avoid deep stack during live updates
            if getattr(self, '_building_content', False):
                return super().eventFilter(obj, event)
            # Debounce: one coalesced update after resizes settle (avoids 0xc00000fd during bulk analysis)
            self._resize_debounce_timer.stop()
            self._resize_debounce_timer.start(self._resize_debounce_ms)
        elif obj == self.scroll_area and event.type() in {
            QEvent.Type.StyleChange,
            QEvent.Type.Polish,
            QEvent.Type.PolishRequest,
        }:
            # Theme switches trigger repolish; keep the scroll content pinned to the top immediately,
            # so the selection header doesn't momentarily appear centered in the viewport on macOS.
            try:
                self.scroll_area.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
            except Exception:
                pass
            try:
                QTimer.singleShot(0, self._sync_bottom_stretch)
            except Exception:
                pass
        return super().eventFilter(obj, event)
    
    def _ensure_player_stats_time_series_context_menu_controller(self) -> None:
        if self._ps_ts_context_menu_controller is not None:
            return
        from app.views.menus.player_stats_time_series_menu import PlayerStatsTimeSeriesMenuController
        from app.views.style import StyleManager

        def _style_ts_submenu(m: QMenu) -> None:
            StyleManager.style_context_menu(m, self.config)

        self._ps_ts_context_menu_controller = PlayerStatsTimeSeriesMenuController(self, _style_ts_submenu)

    def _ensure_player_stats_activity_heatmap_context_menu_controller(self) -> None:
        if self._ps_ah_context_menu_controller is not None:
            return
        from app.views.menus.player_stats_activity_heatmap_menu import (
            PlayerStatsActivityHeatmapMenuController,
        )
        from app.views.style import StyleManager

        def _style_ah_submenu(m: QMenu) -> None:
            StyleManager.style_context_menu(m, self.config)

        self._ps_ah_context_menu_controller = PlayerStatsActivityHeatmapMenuController(
            self, _style_ah_submenu
        )

    def _ensure_player_stats_accuracy_distribution_context_menu_controller(self) -> None:
        if self._ps_ad_context_menu_controller is not None:
            return
        from app.views.menus.player_stats_accuracy_distribution_menu import (
            PlayerStatsAccuracyDistributionMenuController,
        )
        from app.views.style import StyleManager

        def _style_ad_submenu(m: QMenu) -> None:
            StyleManager.style_context_menu(m, self.config)

        self._ps_ad_context_menu_controller = PlayerStatsAccuracyDistributionMenuController(
            self, _style_ad_submenu
        )

    def contextMenuEvent(self, event: QContextMenuEvent) -> None:
        """Handle context menu event for copying sections or full stats.
        
        Args:
            event: Context menu event.
        """
        if not self.current_stats:
            return
        
        # Find which section was clicked by checking widget geometries
        section_name = None
        click_in_opening_tree = False
        click_in_endgame_tree = False
        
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
                            widget_global_pos = widget.mapToGlobal(QPoint(0, 0))
                            widget_global_rect = widget.geometry()
                            widget_global_rect.moveTopLeft(widget_global_pos)
                            
                            # Check if click is within this widget's bounds
                            if widget_global_rect.contains(global_pos):
                                section_name = section
                                # Additionally track if click is inside the opening tree widget
                                if section == "Opening tree" and self._opening_tree_widget is not None:
                                    click_in_opening_tree = True
                                # Track if click is inside the endgame type tree widget
                                if section == "Endgame tree" and self._endgame_tree_widget is not None:
                                    try:
                                        tree_global_pos = self._endgame_tree_widget.mapToGlobal(QPoint(0, 0))
                                        tree_global_rect = self._endgame_tree_widget.geometry()
                                        tree_global_rect.moveTopLeft(tree_global_pos)
                                        if tree_global_rect.contains(global_pos):
                                            click_in_endgame_tree = True
                                    except (RuntimeError, AttributeError, TypeError):
                                        click_in_endgame_tree = False
                                break
        except (RuntimeError, AttributeError, TypeError):
            # If detection fails, just show full stats option
            pass
        
        from app.views.menus.player_stats_context_menu import build_player_stats_context_menu

        menu = build_player_stats_context_menu(
            self,
            section_name=section_name,
            click_in_opening_tree=click_in_opening_tree,
            click_in_endgame_tree=click_in_endgame_tree,
        )
        menu.exec(event.globalPos())
    
    def _get_top_games_summary_for_copy(self):
        """Get (best_count, best_min_acc, best_max_acc, worst_count, worst_min_acc, worst_max_acc) for clipboard text."""
        if not self._stats_controller or not self.current_stats:
            return None
        ui_config = self.config.get("ui", {})
        top_games_config = ui_config.get("panels", {}).get("detail", {}).get("player_stats", {}).get("top_games", {})
        max_best = int(top_games_config.get("max_best", 3))
        max_worst = int(top_games_config.get("max_worst", 3))
        try:
            best_count, best_min_acc, best_max_acc = self._stats_controller.get_top_best_games_summary(max_best)
            worst_count, worst_min_acc, worst_max_acc = self._stats_controller.get_top_worst_games_summary(max_worst, max_best)
            return (best_count, best_min_acc, best_max_acc, worst_count, worst_min_acc, worst_max_acc)
        except Exception:
            return None

    def _copy_section_to_clipboard(self, section_name: str) -> None:
        """Copy a specific section to clipboard.
        
        Args:
            section_name: Name of the section to copy.
        """
        if not self.current_stats:
            return
        
        from app.utils.player_stats_text_formatter import PlayerStatsTextFormatter
        current_player = self._stats_controller.get_current_player() if self._stats_controller else None
        top_games_summary = self._get_top_games_summary_for_copy() if section_name == "Top Games" else None

        # Special handling for Opening tree: build summary from controller tree data
        if section_name == "Opening tree":
            opening_tree_summary_lines = self._build_opening_tree_summary_lines()
            if opening_tree_summary_lines:
                title = "Opening tree (first 2 moves)"
                header = [title, "=" * len(title), ""]
                text = "\n".join(header + opening_tree_summary_lines)
            else:
                text = "\n".join([section_name, "=" * len(section_name), ""])
        else:
            text = PlayerStatsTextFormatter.format_section(
                self.current_stats,
                (
                    self._visible_error_patterns()
                    if section_name == "Error Patterns"
                    else (
                        getattr(self, "current_repeated_position_patterns", None) or []
                        if section_name == "Repeated Position Errors"
                        else self.current_patterns
                    )
                ),
                section_name,
                current_player or "Player",
                top_games_summary=top_games_summary,
                clock_time_config=self.config["clock_time"],
            )
        
        if text:
            clipboard = QApplication.clipboard()
            clipboard.setText(text)
            
            if self._stats_controller:
                self._stats_controller.set_status(f"Copied '{section_name}' section to clipboard")
    
    def _build_opening_tree_summary_lines(self) -> List[str]:
        """Build compact text summary lines for the opening tree (first two plies)."""
        lines: List[str] = []
        if not self._stats_controller:
            return lines
        try:
            # Reuse the same config-driven depth and min_games as the UI tree
            ui_config = self.config.get("ui", {})
            panel_config = ui_config.get("panels", {}).get("detail", {})
            player_stats_config = panel_config.get("player_stats", {})
            tree_config = player_stats_config.get("opening_tree", {})
            max_depth = int(tree_config.get("max_depth", 12))
            min_games = int(tree_config.get("min_games", 1))
            opening_tree = self._stats_controller.get_opening_tree(
                max_depth=max_depth, min_games=min_games
            )
            # We only care about the first 2 plies (root moves + replies)
            root_children = opening_tree.get("children", {}) or {}
            if not root_children:
                return lines
            # Sort root moves by total games descending
            sorted_roots = sorted(
                root_children.items(),
                key=lambda kv: kv[1].get("games", 0),
                reverse=True,
            )
            for san_root, root_node in sorted_roots:
                total_games = int(root_node.get("games", 0) or 0)
                if total_games <= 0:
                    continue
                white_games = int(root_node.get("white_games", 0) or 0)
                black_games = int(root_node.get("black_games", 0) or 0)
                game_acc_sum = float(root_node.get("game_accuracy_sum", 0.0) or 0.0)
                game_acc_count = int(root_node.get("game_accuracy_count", 0) or 0)
                phase_acc_sum = float(root_node.get("opening_accuracy_sum", 0.0) or 0.0)
                phase_acc_count = int(root_node.get("opening_accuracy_count", 0) or 0)
                game_acc = game_acc_sum / float(game_acc_count) if game_acc_count > 0 else None
                phase_acc = phase_acc_sum / float(phase_acc_count) if phase_acc_count > 0 else None

                # Build label with optional ECO / opening name
                eco = root_node.get("eco")
                opening_name = root_node.get("opening_name")
                games_suffix = "" if total_games == 1 else "s"
                base_label = (
                    f"1. {san_root} — {total_games} game{games_suffix} "
                    f"({white_games} as White, {black_games} as Black)"
                )
                if opening_name and eco:
                    root_label = f"{base_label}, {opening_name} ({eco})"
                elif opening_name:
                    root_label = f"{base_label}, {opening_name}"
                else:
                    root_label = base_label

                if game_acc is not None and phase_acc is not None:
                    root_label += f", Game Acc {game_acc:.1f}%, Phase Acc {phase_acc:.1f}%"
                lines.append(root_label)

                # Child replies (second ply)
                child_nodes = root_node.get("children", {}) or {}
                if not child_nodes:
                    continue
                # Sort replies by games descending and limit to a few
                sorted_replies = sorted(
                    child_nodes.items(),
                    key=lambda kv: kv[1].get("games", 0),
                    reverse=True,
                )
                max_replies = 3
                for idx, (san_reply, reply_node) in enumerate(sorted_replies):
                    if idx >= max_replies:
                        break
                    reply_games = int(reply_node.get("games", 0) or 0)
                    if reply_games <= 0:
                        continue
                    reply_game_acc_sum = float(reply_node.get("game_accuracy_sum", 0.0) or 0.0)
                    reply_game_acc_count = int(reply_node.get("game_accuracy_count", 0) or 0)
                    reply_phase_acc_sum = float(reply_node.get("opening_accuracy_sum", 0.0) or 0.0)
                    reply_phase_acc_count = int(reply_node.get("opening_accuracy_count", 0) or 0)
                    reply_game_acc = (
                        reply_game_acc_sum / float(reply_game_acc_count)
                        if reply_game_acc_count > 0
                        else None
                    )
                    reply_phase_acc = (
                        reply_phase_acc_sum / float(reply_phase_acc_count)
                        if reply_phase_acc_count > 0
                        else None
                    )
                    reply_eco = reply_node.get("eco")
                    reply_name = reply_node.get("opening_name")
                    games_suffix_reply = "" if reply_games == 1 else "s"
                    if reply_name and reply_eco:
                        reply_label = (
                            f"  ... {san_reply} — {reply_games} game{games_suffix_reply} — "
                            f"{reply_name} ({reply_eco})"
                        )
                    elif reply_name:
                        reply_label = (
                            f"  ... {san_reply} — {reply_games} game{games_suffix_reply} — "
                            f"{reply_name}"
                        )
                    elif reply_eco:
                        reply_label = (
                            f"  ... {san_reply} — {reply_games} game{games_suffix_reply} — "
                            f"{reply_eco}"
                        )
                    else:
                        reply_label = (
                            f"  ... {san_reply} — {reply_games} game{games_suffix_reply}"
                        )
                    if reply_game_acc is not None and reply_phase_acc is not None:
                        reply_label += (
                            f", Game Acc {reply_game_acc:.1f}%, Phase Acc {reply_phase_acc:.1f}%"
                        )
                    lines.append(reply_label)
        except Exception:
            lines = []
        return lines
    
    def _copy_full_stats_to_clipboard(self) -> None:
        """Copy the full stats to clipboard."""
        if not self.current_stats:
            return
        
        from app.utils.player_stats_text_formatter import PlayerStatsTextFormatter
        current_player = self._stats_controller.get_current_player() if self._stats_controller else None
        top_games_summary = self._get_top_games_summary_for_copy()
        # Build a compact opening tree summary (first two plies) for text export
        opening_tree_summary_lines: List[str] = self._build_opening_tree_summary_lines()

        text = PlayerStatsTextFormatter.format_full_stats(
            self.current_stats,
            self._visible_error_patterns(),
            current_player or "Player",
            top_games_summary=top_games_summary,
            opening_tree_summary_lines=opening_tree_summary_lines if opening_tree_summary_lines else None,
            section_visibility=self._section_visibility_prefs,
            repeated_position_patterns=getattr(
                self, "current_repeated_position_patterns", None
            )
            or [],
            clock_time_config=self.config["clock_time"],
        )
        
        if text:
            clipboard = QApplication.clipboard()
            clipboard.setText(text)
            
            if self._stats_controller:
                self._stats_controller.set_status("Copied player statistics to clipboard")

    def _export_pdf_report(self) -> None:
        """Export a print-optimized PDF report for the current player stats."""
        if not self.current_stats:
            return

        from PyQt6.QtWidgets import QFileDialog
        from app.services.player_stats_pdf_service import (
            PlayerStatsPDFService,
            default_player_stats_pdf_filename,
        )

        current_player = (
            self._stats_controller.get_current_player() if self._stats_controller else None
        ) or "Player"
        suggested = default_player_stats_pdf_filename(current_player)
        path, _ = QFileDialog.getSaveFileName(
            self,
            "Export PDF Report",
            suggested,
            "PDF Files (*.pdf)",
        )
        if not path:
            return

        profile_name = None
        try:
            from app.services.user_settings_service import UserSettingsService

            profile_name = (
                UserSettingsService.get_instance()
                .get_model()
                .get_player_stats_active_profile()
            )
        except Exception:
            profile_name = None

        try:
            opening_tree_data = None
            games_by_performance = None
            significant_moves = None
            if self._stats_controller:
                try:
                    ui_config = self.config.get("ui", {})
                    panel_config = ui_config.get("panels", {}).get("detail", {})
                    player_stats_config = panel_config.get("player_stats", {})
                    tree_config = player_stats_config.get("opening_tree", {})
                    max_depth = int(tree_config.get("max_depth", 12))
                    min_games = int(tree_config.get("min_games", 1))
                    opening_tree_data = self._stats_controller.get_opening_tree(
                        max_depth=max_depth, min_games=min_games
                    )
                except Exception:
                    opening_tree_data = None
                try:
                    top_games_config = (
                        self.config.get("ui", {})
                        .get("panels", {})
                        .get("detail", {})
                        .get("player_stats", {})
                        .get("top_games", {})
                    )
                    max_best = int(top_games_config.get("max_best", 3))
                    max_worst = int(top_games_config.get("max_worst", 3))
                    games_by_performance = (
                        self._stats_controller.get_games_by_performance_for_report(
                            max_best, max_worst
                        )
                    )
                except Exception:
                    games_by_performance = None
                try:
                    ps_cfg = (
                        self.config.get("ui", {})
                        .get("panels", {})
                        .get("detail", {})
                        .get("player_stats", {})
                    )
                    sig_cfg = ps_cfg.get("significant_moves", {}) or {}
                    pdf_cap = int(
                        (ps_cfg.get("pdf_report", {}) or {}).get(
                            "max_significant_moves_per_category", 5
                        )
                    )
                    def _cap(section_key: str, legacy_key: Optional[str] = None) -> int:
                        section = sig_cfg.get(section_key) or (
                            ps_cfg.get(legacy_key, {}) if legacy_key else {}
                        )
                        ui_max = int((section or {}).get("max_moves", 999))
                        return max(0, min(ui_max, pdf_cap))

                    significant_moves = (
                        self._stats_controller.get_significant_moves_for_report(
                            max_brilliant=_cap("brilliant_moves", "brilliant_moves"),
                            max_misses=_cap("misses"),
                            max_blunders=_cap("blunders"),
                            max_pressure_blunders=_cap("pressure_blunders"),
                        )
                    )
                except Exception:
                    significant_moves = None

            PlayerStatsPDFService(self.config).export(
                path,
                stats=self.current_stats,
                patterns=self._visible_error_patterns(),
                player_name=current_player,
                section_visibility=self._section_visibility_prefs,
                profile_name=profile_name,
                top_games_summary=self._get_top_games_summary_for_copy(),
                games_by_performance=games_by_performance,
                significant_moves=significant_moves,
                opening_tree_summary_lines=self._build_opening_tree_summary_lines() or None,
                opening_tree_data=opening_tree_data,
                repeated_position_patterns=getattr(
                    self, "current_repeated_position_patterns", None
                )
                or [],
            )
            if self._stats_controller:
                self._stats_controller.set_status(f"PDF report saved: {path}")
        except Exception as e:
            if self._stats_controller:
                self._stats_controller.set_status(f"PDF export failed: {e}")
            else:
                from app.services.logging_service import LoggingService

                LoggingService.get_instance().error(
                    f"Player stats PDF export failed: {e}", exc_info=e
                )

