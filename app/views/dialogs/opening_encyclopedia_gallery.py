"""Opening Encyclopedia gallery and board overlays."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from PyQt6.QtCore import Qt, QTimer, QUrl, pyqtSignal
from PyQt6.QtGui import QKeyEvent, QMouseEvent, QPixmap
from PyQt6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from app.utils.external_open import open_url
from app.utils.font_utils import scale_font_size
from app.views.dialogs.opening_encyclopedia_helpers import _rgb
from app.views.widgets.mini_chessboard_widget import MiniChessBoardWidget


def _fit_pixmap(pix: QPixmap, column_w: int) -> QPixmap:
    """Scale pixmap to the shared column width (aspect ratio preserved)."""
    if pix.isNull() or column_w <= 0:
        return pix
    if pix.width() == column_w:
        return pix
    return pix.scaledToWidth(column_w, Qt.TransformationMode.SmoothTransformation)


def _fit_gallery_pixmap(pix: QPixmap, max_w: int, max_h: int) -> QPixmap:
    """Fit pixmap into bounds without upscaling past the original size."""
    if pix.isNull() or max_w <= 0 or max_h <= 0:
        return pix
    if pix.width() <= max_w and pix.height() <= max_h:
        return pix
    return pix.scaled(
        max_w,
        max_h,
        Qt.AspectRatioMode.KeepAspectRatio,
        Qt.TransformationMode.SmoothTransformation,
    )


class _ClickableImageLabel(QLabel):
    """Thumbnail / gallery image that reports left-clicks."""

    clicked = pyqtSignal()

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()
        super().mouseReleaseEvent(event)


class EncyclopediaGalleryOverlay(QWidget):
    """In-dialog gallery: dimmed backdrop, fitted image, optional image switcher."""

    closed = pyqtSignal()

    def __init__(
        self,
        parent: QWidget,
        pixmaps: List[QPixmap],
        captions: List[Optional[str]],
        subcaptions: List[Optional[str]],
        gallery_config: Dict[str, Any],
    ) -> None:
        super().__init__(parent)
        self._pixmaps = list(pixmaps)
        self._captions = list(captions)
        self._subcaptions = list(subcaptions)
        self._index = 0
        self._nav_widgets: List[QWidget] = []

        overlay_rgb = _rgb(gallery_config.get("overlay_color"), [0, 0, 0])
        opacity = float(gallery_config.get("overlay_opacity", 0.78))
        opacity = max(0.0, min(1.0, opacity))
        alpha = int(round(255 * opacity))
        padding = int(gallery_config.get("padding", 28))
        self._padding = max(8, padding)

        caption_color = _rgb(gallery_config.get("caption_color"), [220, 220, 225])
        caption_size = int(scale_font_size(gallery_config.get("caption_font_size", 10)))
        subcaption_color = _rgb(
            gallery_config.get("subcaption_color"),
            gallery_config.get("credit_color", [160, 160, 165]),
        )
        subcaption_size = int(
            scale_font_size(
                gallery_config.get(
                    "subcaption_font_size",
                    gallery_config.get("credit_font_size", 8),
                )
            )
        )
        link_color = _rgb(
            gallery_config.get("subcaption_link_color"),
            gallery_config.get("credit_link_color", caption_color),
        )

        nav_cfg = gallery_config.get("nav", {})
        if not isinstance(nav_cfg, dict):
            nav_cfg = {}
        self._dot_size = max(6, int(nav_cfg.get("dot_size", 9)))
        self._dot_color = _rgb(nav_cfg.get("dot_color"), [120, 120, 125])
        self._dot_active = _rgb(nav_cfg.get("dot_active_color"), [235, 235, 240])
        nav_spacing = int(nav_cfg.get("spacing", 10))

        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setStyleSheet(
            f"background-color: rgba({overlay_rgb[0]}, {overlay_rgb[1]}, {overlay_rgb[2]}, {alpha});"
        )
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.hide()

        root = QVBoxLayout(self)
        root.setContentsMargins(self._padding, self._padding, self._padding, self._padding)
        root.setSpacing(10)

        root.addStretch(1)

        self._image = _ClickableImageLabel()
        self._image.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._image.setScaledContents(False)
        self._image.setStyleSheet("background: transparent; border: none;")
        self._image.setCursor(Qt.CursorShape.PointingHandCursor)
        self._image.clicked.connect(self.close_gallery)
        root.addWidget(self._image, 0, Qt.AlignmentFlag.AlignCenter)

        self._caption = QLabel()
        self._caption.setWordWrap(True)
        self._caption.setAlignment(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop)
        self._caption.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum
        )
        self._caption.setStyleSheet(
            f"color: rgb({caption_color[0]}, {caption_color[1]}, {caption_color[2]}); "
            f"font-size: {caption_size}pt; background: transparent; border: none;"
        )
        # Full-width row (text centered). AlignHCenter on the widget would shrink it
        # to sizeHint and clip captions.
        root.addWidget(self._caption)

        self._subcaption = QLabel()
        self._subcaption.setWordWrap(True)
        self._subcaption.setAlignment(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop)
        self._subcaption.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum
        )
        self._subcaption.setTextFormat(Qt.TextFormat.RichText)
        self._subcaption.setOpenExternalLinks(False)
        self._subcaption.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextBrowserInteraction
        )
        self._subcaption.linkActivated.connect(
            lambda url: open_url(QUrl(url), context="encyclopedia.gallery_source")
        )
        self._subcaption.setStyleSheet(
            f"color: rgb({subcaption_color[0]}, {subcaption_color[1]}, {subcaption_color[2]}); "
            f"font-size: {subcaption_size}pt; background: transparent; border: none;"
        )
        root.addWidget(self._subcaption)

        self._nav = QWidget()
        self._nav.setStyleSheet("background: transparent;")
        self._nav.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        nav_row = QHBoxLayout(self._nav)
        nav_row.setContentsMargins(0, 4, 0, 0)
        nav_row.setSpacing(nav_spacing)
        nav_row.addStretch(1)
        if len(self._pixmaps) > 1:
            for i in range(len(self._pixmaps)):
                dot = QPushButton()
                dot.setFixedSize(self._dot_size, self._dot_size)
                dot.setCursor(Qt.CursorShape.PointingHandCursor)
                dot.setFocusPolicy(Qt.FocusPolicy.NoFocus)
                dot.clicked.connect(lambda _checked=False, idx=i: self.show_index(idx))
                nav_row.addWidget(dot, 0, Qt.AlignmentFlag.AlignCenter)
                self._nav_widgets.append(dot)
        nav_row.addStretch(1)
        root.addWidget(self._nav)
        self._nav.setVisible(len(self._pixmaps) > 1)

        root.addStretch(1)

    def open_at(self, index: int) -> None:
        if not self._pixmaps:
            return
        parent = self.parentWidget()
        if parent is not None:
            self.setGeometry(parent.rect())
        self._index = max(0, min(int(index), len(self._pixmaps) - 1))
        self._apply_caption_texts()
        self._refresh_nav()
        # Show first so width/height and word-wrap metrics are valid, then fit.
        self.show()
        self.raise_()
        self.setFocus(Qt.FocusReason.PopupFocusReason)
        self._refresh_image()
        # Second pass after Qt finishes the initial layout (avoids caption/image collision).
        QTimer.singleShot(0, self._refresh_image)

    def close_gallery(self) -> None:
        if not self.isVisible():
            return
        self.hide()
        self.closed.emit()

    def show_index(self, index: int) -> None:
        if not self._pixmaps:
            return
        self._index = max(0, min(int(index), len(self._pixmaps) - 1))
        self._refresh_image()
        self._refresh_nav()

    def refresh_geometry(self) -> None:
        parent = self.parentWidget()
        if parent is not None:
            self.setGeometry(parent.rect())
        if self.isVisible():
            self._refresh_image()

    def _apply_caption_texts(self) -> None:
        caption = ""
        if 0 <= self._index < len(self._captions) and self._captions[self._index]:
            caption = str(self._captions[self._index])
        self._caption.setText(caption)
        self._caption.setVisible(bool(caption))

        subcaption = ""
        if 0 <= self._index < len(self._subcaptions) and self._subcaptions[self._index]:
            subcaption = str(self._subcaptions[self._index])
        self._subcaption.setText(subcaption)
        self._subcaption.setVisible(bool(subcaption))

    def _footer_height(self, content_width: int) -> int:
        """Vertical space reserved under the image (caption, nav, layout gaps)."""
        layout = self.layout()
        spacing = int(layout.spacing()) if layout is not None else 10
        parts_visible = 0
        total = 0

        if self._caption.isVisible() and self._caption.text():
            # Prefer unwrapped single-line height when the text fits.
            fm = self._caption.fontMetrics()
            text = self._caption.text()
            if fm.horizontalAdvance(text) <= content_width:
                caption_h = fm.height()
            else:
                caption_h = self._caption.heightForWidth(content_width)
                if caption_h < 0:
                    caption_h = self._caption.sizeHint().height()
            total += max(int(caption_h), fm.height())
            parts_visible += 1

        if self._subcaption.isVisible() and self._subcaption.text():
            fm = self._subcaption.fontMetrics()
            hfw = self._subcaption.heightForWidth(content_width)
            if hfw < 0:
                hfw = self._subcaption.sizeHint().height()
            total += max(int(hfw), fm.height())
            parts_visible += 1

        if self._nav.isVisible():
            nav_h = self._nav.sizeHint().height()
            total += max(nav_h, self._dot_size + 8)
            parts_visible += 1

        # Gaps between image / caption / nav, plus a little breathing room.
        if parts_visible:
            total += spacing * parts_visible
        return total

    def _refresh_image(self) -> None:
        self._apply_caption_texts()

        if self.width() <= 1 or self.height() <= 1:
            parent = self.parentWidget()
            if parent is not None:
                self.setGeometry(parent.rect())

        max_w = max(1, self.width() - 2 * self._padding)
        footer_h = self._footer_height(max_w)
        max_h = max(1, self.height() - 2 * self._padding - footer_h)

        pix = self._pixmaps[self._index]
        fitted = _fit_gallery_pixmap(pix, max_w, max_h)
        self._image.setPixmap(fitted)
        self._image.setFixedSize(fitted.size())

        layout = self.layout()
        if layout is not None:
            layout.activate()

    def _refresh_nav(self) -> None:
        for i, dot in enumerate(self._nav_widgets):
            active = i == self._index
            color = self._dot_active if active else self._dot_color
            r = self._dot_size // 2
            dot.setStyleSheet(
                f"""
                QPushButton {{
                    background-color: rgb({color[0]}, {color[1]}, {color[2]});
                    border: none;
                    border-radius: {r}px;
                }}
                """
            )

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            # Keep interactive chrome (nav dots / credit links) from closing the gallery.
            child = self.childAt(event.position().toPoint())
            if child is not None and (
                child is self._nav
                or self._nav.isAncestorOf(child)
                or child is self._subcaption
                or self._subcaption.isAncestorOf(child)
            ):
                super().mouseReleaseEvent(event)
                return
            self.close_gallery()
            return
        super().mouseReleaseEvent(event)

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802
        key = event.key()
        if key in (Qt.Key.Key_Escape, Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space):
            self.close_gallery()
            return
        if key in (Qt.Key.Key_Left, Qt.Key.Key_Up) and len(self._pixmaps) > 1:
            self.show_index((self._index - 1) % len(self._pixmaps))
            return
        if key in (Qt.Key.Key_Right, Qt.Key.Key_Down) and len(self._pixmaps) > 1:
            self.show_index((self._index + 1) % len(self._pixmaps))
            return
        super().keyPressEvent(event)


class EncyclopediaBoardOverlay(QWidget):
    """In-dialog enlarged tabiya board: same dimmed overlay language as the gallery."""

    closed = pyqtSignal()

    def __init__(
        self,
        parent: QWidget,
        config: Dict[str, Any],
        fen: str,
        caption: str,
        gallery_config: Dict[str, Any],
        board_overlay_config: Dict[str, Any],
    ) -> None:
        super().__init__(parent)
        self._app_config = config
        self._fen = fen
        self._board: Optional[MiniChessBoardWidget] = None
        overlay_cfg = gallery_config if isinstance(gallery_config, dict) else {}
        board_cfg = board_overlay_config if isinstance(board_overlay_config, dict) else {}

        overlay_rgb = _rgb(overlay_cfg.get("overlay_color"), [0, 0, 0])
        opacity = float(overlay_cfg.get("overlay_opacity", 0.78))
        opacity = max(0.0, min(1.0, opacity))
        alpha = int(round(255 * opacity))
        padding = int(overlay_cfg.get("padding", 28))
        self._padding = max(8, padding)
        self._min_size = max(64, int(board_cfg.get("min_size", 240)))

        caption_color = _rgb(overlay_cfg.get("caption_color"), [220, 220, 225])
        caption_size = int(scale_font_size(overlay_cfg.get("caption_font_size", 10)))
        caption_text = str(caption or board_cfg.get("caption") or "Tabiya").strip()

        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setStyleSheet(
            f"background-color: rgba({overlay_rgb[0]}, {overlay_rgb[1]}, {overlay_rgb[2]}, {alpha});"
        )
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.hide()

        root = QVBoxLayout(self)
        root.setContentsMargins(self._padding, self._padding, self._padding, self._padding)
        root.setSpacing(10)
        root.addStretch(1)

        self._board_host = QWidget()
        self._board_host.setStyleSheet("background: transparent;")
        host_col = QVBoxLayout(self._board_host)
        host_col.setContentsMargins(0, 0, 0, 0)
        host_col.setSpacing(0)
        host_col.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._board_host_layout = host_col
        root.addWidget(self._board_host, 0, Qt.AlignmentFlag.AlignCenter)

        self._caption = QLabel(caption_text)
        self._caption.setWordWrap(True)
        self._caption.setAlignment(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop)
        self._caption.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum
        )
        self._caption.setStyleSheet(
            f"color: rgb({caption_color[0]}, {caption_color[1]}, {caption_color[2]}); "
            f"font-size: {caption_size}pt; background: transparent; border: none;"
        )
        self._caption.setVisible(bool(caption_text))
        root.addWidget(self._caption)
        root.addStretch(1)

    def open_overlay(self) -> None:
        parent = self.parentWidget()
        if parent is not None:
            self.setGeometry(parent.rect())
        self.show()
        self.raise_()
        self.setFocus(Qt.FocusReason.PopupFocusReason)
        self._fit_board()
        QTimer.singleShot(0, self._fit_board)

    def close_overlay(self) -> None:
        if not self.isVisible():
            return
        self.hide()
        self.closed.emit()

    def refresh_geometry(self) -> None:
        parent = self.parentWidget()
        if parent is not None:
            self.setGeometry(parent.rect())
        if self.isVisible():
            self._fit_board()

    def _footer_height(self, content_width: int) -> int:
        if not self._caption.isVisible() or not self._caption.text():
            return 0
        layout = self.layout()
        spacing = int(layout.spacing()) if layout is not None else 10
        fm = self._caption.fontMetrics()
        text = self._caption.text()
        if fm.horizontalAdvance(text) <= content_width:
            caption_h = fm.height()
        else:
            caption_h = self._caption.heightForWidth(content_width)
            if caption_h < 0:
                caption_h = self._caption.sizeHint().height()
        return max(int(caption_h), fm.height()) + spacing

    def _fit_board(self) -> None:
        if self.width() <= 1 or self.height() <= 1:
            parent = self.parentWidget()
            if parent is not None:
                self.setGeometry(parent.rect())

        max_w = max(1, self.width() - 2 * self._padding)
        footer_h = self._footer_height(max_w)
        max_h = max(1, self.height() - 2 * self._padding - footer_h)
        avail = max(self._min_size, min(max_w, max_h))
        inner = max(8, (int(avail) // 8) * 8)

        if self._board is None:
            self._board = MiniChessBoardWidget(
                self._app_config,
                self._fen,
                is_flipped=False,
                embedded=True,
                size_override=inner,
                clickable=True,
            )
            self._board.clicked.connect(self.close_overlay)
            self._board_host_layout.addWidget(
                self._board, 0, Qt.AlignmentFlag.AlignCenter
            )
        else:
            self._board.set_size_override(inner)

        extra = max(0, int(self._board.width()) - int(self._board.board_size))
        fit_w = max(8, ((max_w - extra) // 8) * 8)
        fit_h = max(8, ((max_h - extra) // 8) * 8)
        fitted = max(8, min(int(self._board.board_size), fit_w, fit_h))
        fitted = (fitted // 8) * 8
        if fitted != int(self._board.board_size):
            self._board.set_size_override(fitted)

        layout = self.layout()
        if layout is not None:
            layout.activate()

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self.close_overlay()
            return
        super().mouseReleaseEvent(event)

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802
        if event.key() in (
            Qt.Key.Key_Escape,
            Qt.Key.Key_Return,
            Qt.Key.Key_Enter,
            Qt.Key.Key_Space,
        ):
            self.close_overlay()
            return
        super().keyPressEvent(event)

