"""Time-pressure accuracy chart for Player Stats."""

from typing import Any, Dict, List, Optional, Sequence, Tuple

from PyQt6.QtCore import QEvent, QPoint, QRect, QRectF, QSize, Qt, QTimer
from PyQt6.QtGui import (
    QBrush,
    QColor,
    QFont,
    QFontMetrics,
    QMouseEvent,
    QPainter,
    QPen,
)
from PyQt6.QtWidgets import QSizePolicy, QToolTip, QWidget

from app.utils.font_utils import resolve_font_family, scale_font_size
from app.utils.player_stats_chart_axis import accuracy_axis_fraction, time_pressure_y_axis
from app.views.widgets.hover_detail_popup import HoverDetailPopup, HoverDetailTip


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

