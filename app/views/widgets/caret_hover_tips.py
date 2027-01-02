"""Attach caret-style hover tips to ordinary widgets."""

from __future__ import annotations

from typing import Callable, Dict, Optional, Union

from PyQt6.QtCore import QEvent, QObject, QPoint, QRect, QTimer, Qt
from PyQt6.QtGui import QCursor
from PyQt6.QtWidgets import QWidget

from app.views.widgets.hover_detail_popup import HoverDetailPopup, HoverDetailTip

TipSource = Union[HoverDetailTip, Callable[[], HoverDetailTip]]


class CaretHoverTips(QObject):
    """Show the shared caret popup when the pointer rests on a registered widget."""

    def __init__(self, config: dict, owner: QWidget, wrap_width: int) -> None:
        super().__init__(owner)
        self._owner = owner
        self._wrap_width = int(wrap_width)
        self._popup = HoverDetailPopup(config, owner)
        self._tips: Dict[QWidget, TipSource] = {}
        self._pending: Optional[QWidget] = None
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self._show_pending)
        self._hide_timer = QTimer(self)
        self._hide_timer.setSingleShot(True)
        self._hide_timer.timeout.connect(self._hide_if_left)

    @property
    def hover_delay_ms(self) -> int:
        return self._popup.hover_delay_ms

    def attach(self, widget: QWidget, tip: TipSource) -> None:
        """Replace the native tooltip on ``widget`` with the caret popup."""
        widget.setToolTip("")
        widget.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        widget.installEventFilter(self)
        self._tips[widget] = tip
        shown = tip() if callable(tip) else tip
        widget.setAccessibleDescription(self._description(shown))

    def hide(self) -> None:
        self._timer.stop()
        self._hide_timer.stop()
        self._pending = None
        self._popup.hide()

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:  # noqa: N802
        if not isinstance(watched, QWidget) or watched not in self._tips:
            return False
        event_type = event.type()
        if event_type in (QEvent.Type.Enter, QEvent.Type.HoverEnter):
            self._hide_timer.stop()
            self._pending = watched
            if self._popup.isVisible():
                self._show_for(watched)
            else:
                self._timer.start(self.hover_delay_ms)
        elif event_type == QEvent.Type.Hide:
            if self._pending is watched or self._popup.owns(watched):
                self.hide()
        elif event_type in (QEvent.Type.Leave, QEvent.Type.HoverLeave):
            if self._pending is watched or self._popup.owns(watched):
                self._timer.stop()
                self._hide_timer.start(0)
        return False

    def _hide_if_left(self) -> None:
        pending = self._pending
        if pending is not None and pending.isVisible() and pending.underMouse():
            return
        self.hide()

    def _show_pending(self) -> None:
        widget = self._pending
        if widget is None or not widget.isVisible() or not widget.underMouse():
            return
        self._show_for(widget)

    def _show_for(self, widget: QWidget) -> None:
        source = self._tips.get(widget)
        if source is None:
            return
        tip = source() if callable(source) else source
        if not tip.title and not tip.body:
            return
        self._popup.present_at(
            self._anchor_rect(widget),
            tip,
            owner=widget,
            wrap_width=self._wrap_width,
        )
        widget.setAccessibleDescription(self._description(tip))

    def _anchor_rect(self, widget: QWidget) -> QRect:
        """Aim the caret at the pointer when it is over ``widget``."""
        local = widget.mapFromGlobal(QCursor.pos())
        if not widget.rect().contains(local):
            local = widget.rect().center()
        top_left = widget.mapToGlobal(widget.rect().topLeft())
        pointer_x = widget.mapToGlobal(local).x()
        bottom = top_left.y() + max(0, widget.height() - 1)
        return QRect(QPoint(pointer_x, top_left.y()), QPoint(pointer_x, bottom))

    def _description(self, tip: HoverDetailTip) -> str:
        parts = []
        body = tip.body.strip()
        if body:
            parts.append(body)
        elif tip.title:
            parts.append(tip.title)
        for label, value in tip.details:
            parts.append(f"{label}: {value}")
        return ". ".join(parts)
