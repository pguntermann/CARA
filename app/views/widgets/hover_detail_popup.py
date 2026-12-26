"""Themed caret popup for a short title and labeled detail rows.

Uses the same tooltip theme and placement as the Game Summary hover popups.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional, Tuple

from PyQt6.QtCore import QPoint, QRect, QRectF, QSize, Qt
from PyQt6.QtGui import QColor, QFont, QFontMetrics, QGuiApplication, QPainter, QPainterPath, QPen
from PyQt6.QtWidgets import QHBoxLayout, QLabel, QVBoxLayout, QWidget

from app.utils.font_utils import resolve_font_family, scale_font_size
from app.views.style.tooltip import load_tooltip_style
from app.views.widgets.move_link_popup import place_move_link_popup

Rgb = Tuple[int, int, int]


@dataclass(frozen=True)
class HoverDetailTip:
    """Content for one anchored hover popup."""

    title: str
    details: Tuple[Tuple[str, str], ...] = ()
    body: str = ""


class HoverDetailPopup(QWidget):
    """Hover popup: themed body and a caret aimed at the hovered region."""

    def __init__(self, config: dict, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._style = load_tooltip_style(config)
        self._anchor: Optional[QWidget] = None
        self._caret_edge = "top"
        self._caret_x = 0
        self._content_size = QSize(0, 0)
        self._wrap_width = 0

        self.setWindowFlags(
            Qt.WindowType.ToolTip
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.NoDropShadowWindowHint
            | Qt.WindowType.WindowDoesNotAcceptFocus
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setAutoFillBackground(False)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)

        family = resolve_font_family(self._style.font_family)
        self._title_font = QFont(family, max(8, scale_font_size(self._style.title_font_size)))
        self._title_font.setBold(self._style.title_font_weight.lower() == "bold")
        self._body_font = QFont(family, max(8, scale_font_size(self._style.font_size)))

        self._content = QWidget(self)
        self._content.setAutoFillBackground(False)
        bg = self._style.background
        self._content.setStyleSheet(
            f"background-color: rgb({bg[0]}, {bg[1]}, {bg[2]}); border: none;"
        )
        layout = QVBoxLayout(self._content)
        layout.setContentsMargins(
            self._style.padding,
            self._style.padding,
            self._style.padding,
            self._style.padding,
        )
        layout.setSpacing(4)

        self._title = self._make_label(self._title_font, self._style.title_color)
        self._body = self._make_label(self._body_font, self._style.text)
        self._body.setWordWrap(True)
        self._body.hide()
        self._separator = QWidget()
        self._separator.setFixedHeight(1)
        sep = self._style.separator_color
        self._separator.setStyleSheet(
            f"background-color: rgb({sep[0]}, {sep[1]}, {sep[2]}); border: none;"
        )
        self._details_host = QWidget()
        self._details_host.setAutoFillBackground(False)
        self._details_host.setStyleSheet(self._content.styleSheet())
        self._details_layout = QVBoxLayout(self._details_host)
        self._details_layout.setContentsMargins(0, 2, 0, 0)
        self._details_layout.setSpacing(2)
        self._details_layout.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)

        layout.addWidget(self._title)
        layout.addWidget(self._body)
        layout.addWidget(self._separator)
        layout.addWidget(self._details_host)

    @property
    def hover_delay_ms(self) -> int:
        return self._style.hover_delay_ms

    def present_at(
        self,
        global_rect: QRect,
        tip: HoverDetailTip,
        *,
        owner: QWidget,
        wrap_width: int = 0,
    ) -> None:
        """Show ``tip`` with the caret aimed at a rectangle in global coordinates."""
        if global_rect.isEmpty() or not owner.isVisible():
            return
        self._anchor = owner
        self._wrap_width = max(0, int(wrap_width))
        self._apply_tip(tip)

        unbounded = 16777215
        self.setMinimumSize(0, 0)
        self.setMaximumSize(unbounded, unbounded)
        self._content.setMinimumSize(0, 0)
        self._content.setMaximumSize(unbounded, unbounded)

        content_size = self._preferred_content_size()
        self._content_size = content_size
        self._content.setFixedSize(content_size)

        radius = self._style.border_radius
        popup_width = max(1, content_size.width() + 2 * radius)
        popup_height = max(1, content_size.height() + self._style.caret_size + 2 * radius)
        self.setFixedSize(popup_width, popup_height)

        content_layout = self._content.layout()
        if content_layout is not None:
            content_layout.invalidate()
            content_layout.activate()
        self._relayout_details()

        screen = QGuiApplication.screenAt(global_rect.center()) or QGuiApplication.primaryScreen()
        if screen is None:
            return
        avail = screen.availableGeometry()
        x, y, edge, caret_x = place_move_link_popup(
            anchor_left=global_rect.left(),
            anchor_top=global_rect.top(),
            anchor_width=global_rect.width(),
            anchor_height=global_rect.height(),
            popup_width=popup_width,
            popup_height=popup_height,
            screen_left=avail.left(),
            screen_top=avail.top(),
            screen_right=avail.right(),
            screen_bottom=avail.bottom(),
            caret_size=self._style.caret_size,
            anchor_gap=self._style.anchor_gap,
            border_radius=self._style.border_radius,
            border_width=self._style.border_width,
        )
        self._caret_edge = edge
        self._caret_x = caret_x
        self._place_content()
        self.update()
        self.move(x, y)
        self.show()
        self.raise_()

    def hide_for(self, anchor: QWidget) -> None:
        """Hide when ``anchor`` is the widget that opened this popup."""
        if self._anchor is anchor:
            self._anchor = None
            self.hide()

    def hide(self) -> None:  # noqa: A003
        self._anchor = None
        super().hide()

    def owns(self, anchor: QWidget) -> bool:
        return self._anchor is anchor and self.isVisible()

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._place_content()

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        path = self._shape_path()
        bg = self._style.background
        border = self._style.border
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(bg[0], bg[1], bg[2]))
        painter.drawPath(path)
        if self._style.border_width > 0:
            pen = QPen(QColor(border[0], border[1], border[2]))
            pen.setWidth(self._style.border_width)
            pen.setCosmetic(True)
            pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawPath(path)

    def _apply_tip(self, tip: HoverDetailTip) -> None:
        self._title.setText(tip.title)
        body = tip.body.strip()
        self._body.setText(body)
        self._body.setVisible(bool(body))
        self._separator.setVisible(bool(tip.details))
        self._clear_details()
        label_width = self._label_column_width(tip.details)
        for label, value in tip.details:
            self._details_layout.addWidget(self._detail_row(label, value, label_width))
        self._details_host.setVisible(bool(tip.details))

    def _clear_details(self) -> None:
        while self._details_layout.count():
            item = self._details_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.setParent(None)
                widget.deleteLater()

    def _relayout_details(self) -> None:
        if self._details_layout.count() == 0:
            return
        self._details_host.show()
        for index in range(self._details_layout.count()):
            item = self._details_layout.itemAt(index)
            row = item.widget() if item is not None else None
            if row is not None:
                row.show()
        self._details_layout.invalidate()
        self._details_layout.setGeometry(self._details_host.contentsRect())
        for index in range(self._details_layout.count()):
            item = self._details_layout.itemAt(index)
            row = item.widget() if item is not None else None
            row_layout = row.layout() if row is not None else None
            if row is None or row_layout is None:
                continue
            row_layout.invalidate()
            row_layout.setGeometry(row.contentsRect())

    def _label_column_width(self, details: Tuple[Tuple[str, str], ...]) -> int:
        return max((self._label_text_size(label)[0] for label, _value in details), default=0)

    def _detail_value_size(self, text: str, label_width: int, row_spacing: int) -> Tuple[int, int]:
        value_w, value_h = self._label_text_size(text)
        if self._wrap_width <= 0:
            return value_w, value_h
        max_value_width = max(1, self._wrap_width - label_width - row_spacing)
        if value_w <= max_value_width:
            return value_w, value_h
        metrics = QFontMetrics(self._body_font)
        unbounded = 16777215
        rect = metrics.boundingRect(
            0,
            0,
            max_value_width,
            unbounded,
            int(Qt.TextFlag.TextWordWrap),
            text,
        )
        return max_value_width, max(value_h, rect.height() + 2)

    def _label_text_size(self, text: str) -> Tuple[int, int]:
        if not text:
            return 0, 0
        metrics = QFontMetrics(self._body_font)
        return metrics.boundingRect(text).width() + 4, metrics.height() + 2

    def _title_text_size(self, text: str) -> Tuple[int, int]:
        if not text:
            return 0, 0
        metrics = QFontMetrics(self._title_font)
        return metrics.boundingRect(text).width() + 4, metrics.height() + 2

    def _wrapped_body_size(self) -> Tuple[int, int]:
        text = self._body.text()
        if not text:
            return 0, 0
        metrics = QFontMetrics(self._body_font)
        single_width = metrics.horizontalAdvance(text) + 4
        max_width = self._wrap_width if self._wrap_width > 0 else single_width
        if single_width <= max_width:
            return single_width, metrics.height() + 2
        unbounded = 16777215
        rect = metrics.boundingRect(0, 0, max_width, unbounded, int(Qt.TextFlag.TextWordWrap), text)
        return max_width, max(metrics.height() + 2, rect.height() + 2)

    def _preferred_content_size(self) -> QSize:
        title_w, title_h = self._title_text_size(self._title.text())
        self._title.setMinimumSize(title_w, title_h)
        blocks = [(title_w, title_h)]

        if not self._body.isHidden():
            body_w, body_h = self._wrapped_body_size()
            self._body.setMinimumSize(body_w, body_h)
            self._body.setMaximumWidth(body_w)
            blocks.append((body_w, body_h))

        detail_w, detail_h, rows = self._detail_block_size()
        if not self._separator.isHidden():
            blocks.append((0, max(1, self._separator.height())))
        if rows:
            blocks.append((detail_w, detail_h))

        text_w = max((width for width, _height in blocks), default=0)
        spacing = 0
        layout = self._content.layout()
        if layout is not None:
            spacing = layout.spacing()
        text_h = sum(height for _width, height in blocks)
        if len(blocks) > 1:
            text_h += spacing * (len(blocks) - 1)

        margins = layout.contentsMargins() if layout is not None else None
        left = margins.left() if margins is not None else 0
        right = margins.right() if margins is not None else 0
        top = margins.top() if margins is not None else 0
        bottom = margins.bottom() if margins is not None else 0
        return QSize(max(1, left + right + text_w), max(1, top + bottom + text_h))

    def _detail_block_size(self) -> Tuple[int, int, int]:
        detail_w = 0
        detail_h = 0
        rows = 0
        spacing = self._details_layout.spacing()
        measured = []
        label_w = 0
        value_w = 0
        for index in range(self._details_layout.count()):
            item = self._details_layout.itemAt(index)
            row = item.widget() if item is not None else None
            row_layout = row.layout() if row is not None else None
            if row_layout is None or row_layout.count() < 2:
                continue
            name = row_layout.itemAt(0).widget()
            value = row_layout.itemAt(1).widget()
            if not isinstance(name, QLabel) or not isinstance(value, QLabel):
                continue
            _name_w, name_h = self._label_text_size(name.text())
            column_w = name.maximumWidth()
            if column_w >= 16777215:
                column_w = _name_w
            label_w = max(label_w, column_w)
            natural_w, _natural_h = self._label_text_size(value.text())
            value_w = max(value_w, natural_w)
            measured.append((row, row_layout, name, value, column_w, name_h))
        if self._wrap_width > 0 and measured:
            row_spacing = measured[0][1].spacing()
            value_w = min(value_w, max(1, self._wrap_width - label_w - row_spacing))
        for row, row_layout, name, value, _column_w, name_h in measured:
            _shown_w, value_h = self._detail_value_size(value.text(), label_w, row_layout.spacing())
            shown_w = value_w
            name.setFixedWidth(label_w)
            name.setMinimumHeight(name_h)
            name.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
            value.setWordWrap(self._wrap_width > 0)
            value.setFixedWidth(shown_w)
            value.setMinimumHeight(value_h)
            value.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
            row_w = label_w + row_layout.spacing() + shown_w
            row_h = max(name_h, value_h)
            row.setFixedWidth(row_w)
            row.setMinimumHeight(row_h)
            row_layout.invalidate()
            detail_w = max(detail_w, row_w)
            detail_h += row_h
            rows += 1
        if rows > 1:
            detail_h += (rows - 1) * spacing
        if rows:
            detail_h += self._details_layout.contentsMargins().top()
            detail_h += self._details_layout.contentsMargins().bottom()
        self._details_layout.invalidate()
        self._details_host.setMinimumSize(detail_w, detail_h)
        self._details_host.updateGeometry()
        return detail_w, detail_h, rows

    def _detail_row(self, label: str, value: str, label_width: int) -> QWidget:
        row = QWidget()
        row.setAutoFillBackground(False)
        row.setStyleSheet(self._content.styleSheet())
        layout = QHBoxLayout(row)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)
        name = self._make_label(self._body_font, self._style.muted_color)
        name.setText(label)
        name.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        if label_width > 0:
            name.setFixedWidth(label_width)
        shown = self._make_label(self._body_font, self._style.text)
        shown.setText(value)
        shown.setWordWrap(self._wrap_width > 0)
        shown.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        layout.addWidget(name, 0, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        layout.addWidget(shown, 0, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        layout.addStretch(1)
        return row

    def _make_label(self, font: QFont, color: Rgb) -> QLabel:
        label = QLabel()
        label.setFont(font)
        bg = self._style.background
        label.setStyleSheet(
            f"QLabel {{ color: rgb({color[0]}, {color[1]}, {color[2]}); "
            f"background-color: rgb({bg[0]}, {bg[1]}, {bg[2]}); "
            f"border: none; padding: 0px; margin: 0px; }}"
        )
        return label

    def _place_content(self) -> None:
        radius = self._style.border_radius
        caret = self._style.caret_size
        top = caret + radius if self._caret_edge == "top" else radius
        self._content.setGeometry(
            radius,
            top,
            max(0, self._content_size.width()),
            max(0, self._content_size.height()),
        )

    def _shape_path(self) -> QPainterPath:
        style = self._style
        caret = float(style.caret_size)
        radius = float(style.border_radius)
        inset = max(0.5, style.border_width / 2.0)
        width = float(self.width())
        height = float(self.height())
        if self._caret_edge == "top":
            body = QRectF(inset, caret + inset, width - 2 * inset, height - caret - 2 * inset)
            tip_y = inset
            base_y = caret + inset + 1.0
        else:
            body = QRectF(inset, inset, width - 2 * inset, height - caret - 2 * inset)
            tip_y = height - inset
            base_y = height - caret - inset - 1.0
        center = float(self._caret_x)
        path = QPainterPath()
        path.addRoundedRect(body, radius, radius)
        triangle = QPainterPath()
        triangle.moveTo(center - caret, base_y)
        triangle.lineTo(center, tip_y)
        triangle.lineTo(center + caret, base_y)
        triangle.closeSubpath()
        return path.united(triangle)
