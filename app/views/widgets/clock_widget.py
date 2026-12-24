"""Board clock widget for one side, showing remaining time and optional move time."""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple

from PyQt6.QtCore import Qt, QRect
from PyQt6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPen
from PyQt6.QtWidgets import QWidget

from app.services.clock_time_service import format_clock_time
from app.utils.font_utils import resolve_font_family, scale_font_size

# value text, caption, font, color
_ClockReading = Tuple[str, str, QFont, QColor]


def _rgb(raw: Any) -> QColor:
    if isinstance(raw, (list, tuple)) and len(raw) >= 3:
        alpha = int(raw[3]) if len(raw) >= 4 else 255
        return QColor(int(raw[0]), int(raw[1]), int(raw[2]), alpha)
    raise ValueError("Clock widget color must be an RGB list")


def _font(family: Any, size: Any, weight: Any) -> QFont:
    font = QFont(resolve_font_family(str(family)), int(scale_font_size(int(size))))
    weight_key = str(weight).strip().lower()
    if weight_key in ("bold", "700", "800", "900"):
        font.setBold(True)
    return font


class ClockWidget(QWidget):
    """Compact clock for White or Black."""

    def __init__(self, config: Dict[str, Any], *, is_white: bool, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.config = config
        self._is_white = bool(is_white)
        self._attachment_side = "bottom"
        self._clk_seconds: Optional[float] = None
        self._emt_seconds: Optional[float] = None
        self._show_clk = True
        self._show_emt = False
        self._active = False
        self._load_config()
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, False)
        self._apply_tooltip()
        self._resize_to_content()

    def _board_config(self) -> Dict[str, Any]:
        return self.config.get("ui", {}).get("panels", {}).get("main", {}).get("board", {})

    def _load_config(self) -> None:
        style = self._board_config().get("clock_widget", {})
        timing = self.config.get("clock_time", {})
        self._format_config = timing
        self._label = str(timing["white_label"] if self._is_white else timing["black_label"])
        self._remaining_label = str(timing["remaining_label"])
        self._elapsed_label = str(timing["elapsed_label"])
        self._tooltip = str(timing["white_tooltip"] if self._is_white else timing["black_tooltip"])
        self.padding = [int(value) for value in style["padding"]]
        self.inner_padding = [int(value) for value in style["inner_padding"]]
        self.border_radius = int(style["border_radius"])
        self.border_width = int(style["border_width"])
        self.active_border_width = int(style["active_border_width"])
        self.minimum_width = int(style["minimum_width"])
        self.minimum_height = int(style["minimum_height"])
        self.row_spacing = int(style["row_spacing"])
        self.column_spacing = int(style["column_spacing"])
        prefix = "white" if self._is_white else "black"
        self._background = _rgb(style[f"{prefix}_background_color"])
        self._text = _rgb(style[f"{prefix}_text_color"])
        self._emt_color = _rgb(style[f"{prefix}_emt_color"])
        self._border = _rgb(style[f"{prefix}_border_color"])
        self._active_border = _rgb(style[f"{prefix}_active_border_color"])
        self._label_font = _font(style["label_font_family"], style["label_font_size"], style["label_font_weight"])
        self._clock_font = _font(style["clock_font_family"], style["clock_font_size"], style["clock_font_weight"])
        self._emt_font = _font(style["emt_font_family"], style["emt_font_size"], style["emt_font_weight"])

    def board_gap(self) -> int:
        """Board-adjacent gap, matching the other chrome widgets' padding convention."""
        return int(self.padding[3])

    def set_attachment_side(self, side: str) -> None:
        side_key = str(side).strip().lower()
        if side_key not in ("left", "right", "top", "bottom"):
            side_key = "bottom"
        if side_key == self._attachment_side:
            return
        self._attachment_side = side_key
        self._resize_to_content()

    def set_reading(
        self,
        *,
        clk_seconds: Optional[float],
        emt_seconds: Optional[float],
        show_clk: bool,
        show_emt: bool,
        active: bool,
    ) -> None:
        self._clk_seconds = clk_seconds
        self._emt_seconds = emt_seconds
        self._show_clk = bool(show_clk)
        self._show_emt = bool(show_emt)
        self._active = bool(active)
        self._resize_to_content()
        self.update()

    def preferred_along_size(self, side: str, _limit: int = 0) -> int:
        self.set_attachment_side(side)
        if str(side).strip().lower() in ("left", "right"):
            return int(self.height())
        return int(self.width())

    def preferred_cross_size(self, side: str) -> int:
        self.set_attachment_side(side)
        if str(side).strip().lower() in ("left", "right"):
            return int(self.width())
        return int(self.height())

    def _apply_tooltip(self) -> None:
        self.setToolTip(self._tooltip)

    def _readings(self) -> List[_ClockReading]:
        """Visible values with captions for remaining time, elapsed time, or both."""
        readings: List[_ClockReading] = []
        if self._show_clk:
            readings.append(
                (
                    format_clock_time(self._clk_seconds, self._format_config),
                    self._remaining_label,
                    self._clock_font,
                    self._text,
                )
            )
        if self._show_emt:
            emt_is_secondary = bool(self._show_clk)
            readings.append(
                (
                    format_clock_time(self._emt_seconds, self._format_config),
                    self._elapsed_label,
                    self._emt_font if emt_is_secondary else self._clock_font,
                    self._emt_color if emt_is_secondary else self._text,
                )
            )
        return readings

    def _primary_text(self) -> str:
        readings = self._readings()
        return readings[0][0] if readings else ""

    def _secondary_text(self) -> str:
        readings = self._readings()
        return readings[1][0] if len(readings) > 1 else ""

    def _captions(self) -> List[str]:
        return [caption for _value, caption, _font, _color in self._readings()]

    def _horizontal(self) -> bool:
        return self._attachment_side in ("top", "bottom")

    def _reading_column_width(self, value: str, caption: str, font: QFont) -> int:
        value_metrics = QFontMetrics(font)
        caption_metrics = QFontMetrics(self._label_font)
        return max(value_metrics.horizontalAdvance(value), caption_metrics.horizontalAdvance(caption))

    def _reading_block_height(self, font: QFont) -> int:
        return QFontMetrics(font).height() + self.row_spacing + QFontMetrics(self._label_font).height()

    def _content_size(self) -> tuple[int, int]:
        label_metrics = QFontMetrics(self._label_font)
        readings = self._readings()
        pad_top, pad_right, pad_bottom, pad_left = self.inner_padding
        if self._horizontal():
            width = pad_left + pad_right + label_metrics.horizontalAdvance(self._label)
            block_height = label_metrics.height()
            for value, caption, font, _color in readings:
                width += self.column_spacing + self._reading_column_width(value, caption, font)
                block_height = max(block_height, self._reading_block_height(font))
            height = pad_top + pad_bottom + block_height
            return max(self.minimum_width, width), max(self.minimum_height, height)

        # Match the material widget's side width so the right and left edges line up.
        width = int(self._board_config()["material_widget"]["width"])
        height = pad_top + pad_bottom + label_metrics.height()
        for value, caption, font, _color in readings:
            height += self.row_spacing + self._reading_block_height(font)
        return width, max(self.minimum_height, height)

    def _resize_to_content(self) -> None:
        width, height = self._content_size()
        self.setFixedSize(width, height)

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        border_width = self.active_border_width if self._active else self.border_width
        inset = max(border_width, 1) / 2
        rect = self.rect().adjusted(int(inset), int(inset), -int(inset), -int(inset))
        painter.setBrush(self._background)
        painter.setPen(QPen(self._active_border if self._active else self._border, border_width))
        painter.drawRoundedRect(rect, self.border_radius, self.border_radius)

        pad_top, pad_right, pad_bottom, pad_left = self.inner_padding
        content = QRect(
            pad_left,
            pad_top,
            max(1, self.width() - pad_left - pad_right),
            max(1, self.height() - pad_top - pad_bottom),
        )
        if self._horizontal():
            self._paint_horizontal(painter, content)
        else:
            self._paint_vertical(painter, content)

    def _paint_reading(
        self,
        painter: QPainter,
        rect: QRect,
        value: str,
        caption: str,
        font: QFont,
        color: QColor,
        alignment: Qt.AlignmentFlag,
    ) -> None:
        value_height = QFontMetrics(font).height()
        caption_height = QFontMetrics(self._label_font).height()
        painter.setFont(font)
        painter.setPen(color)
        painter.drawText(
            QRect(rect.left(), rect.top(), rect.width(), value_height),
            alignment | Qt.AlignmentFlag.AlignVCenter,
            value,
        )
        painter.setFont(self._label_font)
        painter.setPen(self._emt_color)
        painter.drawText(
            QRect(rect.left(), rect.top() + value_height + self.row_spacing, rect.width(), caption_height),
            alignment | Qt.AlignmentFlag.AlignVCenter,
            caption,
        )

    def _paint_horizontal(self, painter: QPainter, content: QRect) -> None:
        painter.setFont(self._label_font)
        painter.setPen(self._text)
        label_width = QFontMetrics(self._label_font).horizontalAdvance(self._label)
        painter.drawText(content, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, self._label)

        x = content.left() + label_width
        for value, caption, font, color in self._readings():
            x += self.column_spacing
            column_width = self._reading_column_width(value, caption, font)
            block_height = self._reading_block_height(font)
            top = content.top() + max(0, (content.height() - block_height) // 2)
            self._paint_reading(
                painter,
                QRect(x, top, column_width, block_height),
                value,
                caption,
                font,
                color,
                Qt.AlignmentFlag.AlignHCenter,
            )
            x += column_width

    def _paint_vertical(self, painter: QPainter, content: QRect) -> None:
        label_height = QFontMetrics(self._label_font).height()
        y = content.top()
        painter.setFont(self._label_font)
        painter.setPen(self._text)
        painter.drawText(
            QRect(content.left(), y, content.width(), label_height),
            Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter,
            self._label,
        )
        y += label_height
        for value, caption, font, color in self._readings():
            y += self.row_spacing
            block_height = self._reading_block_height(font)
            self._paint_reading(
                painter,
                QRect(content.left(), y, content.width(), block_height),
                value,
                caption,
                font,
                color,
                Qt.AlignmentFlag.AlignHCenter,
            )
            y += block_height
