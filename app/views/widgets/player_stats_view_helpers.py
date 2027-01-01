"""Small label and color helpers used by the Player Stats view."""

from typing import Any

from PyQt6.QtGui import QColor, QFont
from PyQt6.QtWidgets import QLabel, QSizePolicy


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
