"""Chip wrap layout and PGN tag picker for bulk operations."""

from __future__ import annotations

from typing import Any, Callable, Dict, List

from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtGui import QColor, QFont, QFontMetrics, QPalette, QShowEvent
from PyQt6.QtWidgets import (
    QFrame,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from app.utils.font_utils import resolve_font_family, scale_font_size


class _ChipWrapContainer(QWidget):
    """Manual wrap layout container for chip buttons."""

    def __init__(self, spacing: int, parent=None) -> None:
        super().__init__(parent)
        self._spacing = int(spacing)
        self._chips: List[QPushButton] = []

    def set_chips(self, chips: List[QPushButton]) -> None:
        self._chips = chips
        self._layout()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._layout()

    def _layout(self) -> None:
        if not self._chips:
            self.setMinimumHeight(1)
            return
        w_total = max(1, int(self.width()))
        x = 0
        y = 0
        line_h = 0
        spacing = max(1, int(self._spacing))
        for chip in self._chips:
            try:
                chip.ensurePolished()
                chip.adjustSize()
            except Exception:
                pass
            sh = chip.sizeHint()
            cw = max(int(chip.minimumWidth()), int(sh.width()), 1)
            ch = max(int(chip.minimumHeight()), int(sh.height()), 1)
            if x > 0 and x + cw > w_total:
                x = 0
                y += line_h + spacing
                line_h = 0
            chip.setGeometry(int(x), int(y), int(min(cw, w_total)), int(ch))
            chip.show()
            x += min(cw, w_total) + spacing
            line_h = max(line_h, ch)
        self.setMinimumHeight(int(y + line_h))


class _PgnTagsChipPickerPopup(QFrame):
    """Popup that shows PGN header tag chips for multi-select."""

    def __init__(
        self,
        config: Dict[str, Any],
        available_tags: List[str],
        selected_tags: List[str],
        on_change: Callable[[List[str]], None],
        parent=None,
    ) -> None:
        super().__init__(parent, Qt.WindowType.Popup | Qt.WindowType.FramelessWindowHint)
        self.config = config
        self._available_tags = list(available_tags or [])
        self._selected = list(selected_tags or [])
        self._on_change = on_change
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        try:
            self.setAttribute(Qt.WidgetAttribute.WA_MacShowFocusRect, False)
        except Exception:
            pass

        board_cfg = (self.config.get("ui", {}) or {}).get("panels", {}).get("main", {}).get("board", {})
        tags_cfg = board_cfg.get("game_tags_widget", {}) if isinstance(board_cfg, dict) else {}
        self.flow_spacing = int(tags_cfg.get("flow_spacing", 6))
        chip_cfg = tags_cfg.get("chip", {}) if isinstance(tags_cfg.get("chip", {}), dict) else {}
        self.chip_border_radius = int(chip_cfg.get("border_radius", 10))
        self.chip_padding = chip_cfg.get("padding", [2, 8])
        self.chip_min_height = int(chip_cfg.get("minimum_height", 22))
        self.chip_unmanaged_bg = chip_cfg.get("unmanaged_background_color", [95, 95, 100])
        self.chip_font_family = resolve_font_family(chip_cfg.get("font_family", "Helvetica Neue"))
        self.chip_font_size = int(scale_font_size(chip_cfg.get("font_size", 11)))
        self.chip_font_weight = str(chip_cfg.get("font_weight", "bold")).strip().lower()

        dlg_cfg = (self.config.get("ui", {}) or {}).get("dialogs", {}).get("bulk_operations", {})
        bg = dlg_cfg.get("background_color", [40, 40, 45])
        border = dlg_cfg.get("border_color", [60, 60, 65])
        tag_picker_cfg = dlg_cfg.get("tag_picker", {}) if isinstance(dlg_cfg.get("tag_picker", {}), dict) else {}
        self._selected_border_color = tag_picker_cfg.get("selected_border_color", [70, 90, 130])
        self._selected_border_width = int(tag_picker_cfg.get("selected_border_width", 2))
        self._bg = QColor(*bg) if isinstance(bg, list) else QColor(40, 40, 45)
        self._border = QColor(*border) if isinstance(border, list) else QColor(60, 60, 65)
        self._popup_width = int(tag_picker_cfg.get("popup_width", 360))
        self._popup_max_height = int(tag_picker_cfg.get("popup_max_height", 260))
        self._layout_margins = tag_picker_cfg.get("popup_layout_margins", [10, 10, 10, 10])
        self._layout_spacing = int(tag_picker_cfg.get("popup_layout_spacing", 8))
        self._extra_height = int(tag_picker_cfg.get("popup_extra_height", 16))

        try:
            self.setAutoFillBackground(True)
            pal = self.palette()
            pal.setColor(QPalette.ColorRole.Window, self._bg)
            self.setPalette(pal)
        except Exception:
            pass

        self.setObjectName("bulk_tags_chip_picker")
        self.setStyleSheet(
            "#bulk_tags_chip_picker {"
            f"  background-color: rgb({self._bg.red()},{self._bg.green()},{self._bg.blue()});"
            f"  border: 1px solid rgb({self._border.red()},{self._border.green()},{self._border.blue()});"
            "  border-radius: 6px;"
            "}"
            "QWidget:focus { outline: none; }"
            "QPushButton:focus { outline: none; }"
        )

        layout = QVBoxLayout(self)
        try:
            m = self._layout_margins
            layout.setContentsMargins(int(m[0]), int(m[1]), int(m[2]), int(m[3]))
        except Exception:
            layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(int(self._layout_spacing))

        self._scroll = QScrollArea()
        self._scroll.setWidgetResizable(True)
        self._scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self._scroll.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }")

        self._root = QWidget()
        self._root.setAutoFillBackground(False)
        self._root.setStyleSheet("background: transparent; border: none;")
        root_layout = QVBoxLayout(self._root)
        root_layout.setContentsMargins(0, 0, 0, 0)
        root_layout.setSpacing(0)
        self._wrap = _ChipWrapContainer(self.flow_spacing, self._root)
        self._wrap.setStyleSheet("background: transparent; border: none;")
        root_layout.addWidget(self._wrap)
        # Do not add a stretch: with setWidgetResizable(True), the scroll widget
        # must keep a minimum height larger than the viewport for the scrollbar.
        self._scroll.setWidget(self._root)
        layout.addWidget(self._scroll, 1)

        self.setFixedWidth(int(self._popup_width))
        try:
            m = self.layout().contentsMargins()
            # Leave room for the vertical scrollbar when content overflows.
            inner_w = max(1, int(self._popup_width - m.left() - m.right() - 14))
            self._root.setMinimumWidth(inner_w)
            self._wrap.setFixedWidth(inner_w)
        except Exception:
            pass

        try:
            from app.views.style import StyleManager

            StyleManager.style_scroll_area(
                self._scroll,
                self.config,
                [self._bg.red(), self._bg.green(), self._bg.blue()],
                [self._border.red(), self._border.green(), self._border.blue()],
                3,
                include_scroll_area_border=False,
            )
        except Exception:
            pass
        self._rebuild()

    def showEvent(self, event: QShowEvent) -> None:
        super().showEvent(event)

        def _reflow() -> None:
            try:
                m = self.layout().contentsMargins()
                bar_w = 14
                if self._scroll.verticalScrollBar().isVisible():
                    bar_w = max(bar_w, int(self._scroll.verticalScrollBar().sizeHint().width()))
                inner_w = max(1, int(self.width() - m.left() - m.right() - bar_w))
                self._wrap.setFixedWidth(inner_w)
                self._root.setMinimumWidth(inner_w)
            except Exception:
                pass
            self._sync_height()

        QTimer.singleShot(0, _reflow)

    def _sync_height(self, *, max_height: int | None = None) -> None:
        try:
            self._wrap._layout()
            self._root.adjustSize()
            self._wrap.adjustSize()
        except Exception:
            pass
        contents_h = int(max(1, self._wrap.minimumHeight()))
        try:
            self._wrap.setMinimumHeight(contents_h)
            self._root.setMinimumHeight(contents_h)
        except Exception:
            pass
        margins = self.layout().contentsMargins() if self.layout() else None
        mh = (int(margins.top()) + int(margins.bottom())) if margins else 20
        natural = int(contents_h + mh + int(self._extra_height))
        max_h = int(max_height) if max_height is not None else int(self._popup_max_height)
        if max_h > 0:
            self.setFixedHeight(max(1, min(max_h, natural)))
        else:
            self.setFixedHeight(max(1, natural))
        # Force a scrollbar when chips exceed the capped popup height. Minimum
        # height on the scroll widget prevents Qt from collapsing content.
        needs_scroll = natural > self.height()
        try:
            self._scroll.setVerticalScrollBarPolicy(
                Qt.ScrollBarPolicy.ScrollBarAsNeeded
                if needs_scroll
                else Qt.ScrollBarPolicy.ScrollBarAlwaysOff
            )
            if needs_scroll:
                self._scroll.verticalScrollBar().setVisible(True)
        except Exception:
            pass

    def _rebuild(self) -> None:
        selected = {t.casefold() for t in self._selected}
        rgb = self.chip_unmanaged_bg if isinstance(self.chip_unmanaged_bg, list) else [95, 95, 100]

        def mk_chip(name: str) -> QPushButton:
            btn = QPushButton(name, self._root)
            btn.setCheckable(True)
            btn.setChecked(name.casefold() in selected)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            self._style_chip(btn, QColor(int(rgb[0]), int(rgb[1]), int(rgb[2])))
            btn.toggled.connect(lambda checked, n=name: self._toggle(n, checked))
            return btn

        chips = [mk_chip(tag) for tag in self._available_tags]
        for w in self._wrap.findChildren(QPushButton):
            w.setParent(None)
            w.deleteLater()
        for c in chips:
            c.setParent(self._wrap)
        self._wrap.set_chips(chips)
        self._sync_height()

    def _toggle(self, name: str, checked: bool) -> None:
        cur = list(self._selected)
        key = name.casefold()
        if checked:
            if all(t.casefold() != key for t in cur):
                cur.append(name)
        else:
            cur = [t for t in cur if t.casefold() != key]
        self._selected = cur
        if callable(self._on_change):
            self._on_change(list(self._selected))

    def _style_chip(self, chip: QPushButton, color: QColor) -> None:
        chip.setMinimumHeight(int(self.chip_min_height))
        chip.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        chip.setFlat(True)
        font = QFont(self.chip_font_family, self.chip_font_size)
        if self.chip_font_weight in ("bold", "700", "800", "900"):
            font.setBold(True)
        chip.setFont(font)
        bg = f"rgb({color.red()}, {color.green()}, {color.blue()})"
        lum = 0.2126 * color.red() + 0.7152 * color.green() + 0.0722 * color.blue()
        text = "rgb(15, 15, 18)" if lum > 150 else "rgb(245, 245, 245)"
        pad_v = int(self.chip_padding[0]) if isinstance(self.chip_padding, list) and len(self.chip_padding) >= 1 else 2
        pad_h = int(self.chip_padding[1]) if isinstance(self.chip_padding, list) and len(self.chip_padding) >= 2 else 8
        fm = QFontMetrics(font)
        chip.setMinimumWidth(int(fm.horizontalAdvance(chip.text()) + 2 * pad_h + 8))
        sel = self._selected_border_color if isinstance(self._selected_border_color, list) else [70, 90, 130]
        sel_w = max(1, int(self._selected_border_width))
        sel_css = f"rgba({int(sel[0])}, {int(sel[1])}, {int(sel[2])}, 255)"
        chip.setStyleSheet(
            "QPushButton {"
            f"  background-color: {bg}; color: {text};"
            f"  border-radius: {int(self.chip_border_radius)}px;"
            f"  padding: {pad_v}px {pad_h}px; border: 1px solid rgba(0,0,0,0);"
            "}"
            "QPushButton:hover { border: 1px solid rgba(255,255,255,0.30); }"
            f"QPushButton:checked {{ border: {sel_w}px solid {sel_css}; }}"
            f"QPushButton:checked:hover {{ border: {sel_w}px solid {sel_css}; }}"
        )

