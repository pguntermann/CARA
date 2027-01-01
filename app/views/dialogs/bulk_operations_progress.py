"""Busy spinner and progress overlay for bulk operations."""

from __future__ import annotations

from typing import Any, Dict, Optional

from PyQt6.QtCore import Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QPainter, QPen
from PyQt6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from app.utils.font_utils import resolve_font_family, scale_font_size


class _BusySpinner(QWidget):
    """Animated circular spinner for modal busy overlays."""

    def __init__(
        self,
        *,
        color: QColor,
        track_color: Optional[QColor] = None,
        size: int = 40,
        line_width: int = 3,
        span_degrees: int = 110,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self._color = color
        self._track_color = track_color
        self._line_width = max(2, int(line_width))
        self._span_degrees = max(60, min(270, int(span_degrees)))
        self._angle = 0
        side = max(24, int(size))
        self.setFixedSize(side, side)
        self._timer = QTimer(self)
        self._timer.setInterval(16)
        self._timer.timeout.connect(self._tick)

    def start(self) -> None:
        if not self._timer.isActive():
            self._timer.start()
        self.show()

    def stop(self) -> None:
        self._timer.stop()

    def _tick(self) -> None:
        self._angle = (self._angle + 8) % 360
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802
        from PyQt6.QtGui import QPainter, QPen
        from PyQt6.QtCore import QRectF

        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        inset = self._line_width / 2.0 + 1.0
        rect = QRectF(inset, inset, self.width() - 2 * inset, self.height() - 2 * inset)

        if self._track_color is not None:
            track_pen = QPen(self._track_color, float(self._line_width), Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
            painter.setPen(track_pen)
            painter.drawEllipse(rect)

        pen = QPen(self._color, float(self._line_width), Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
        painter.setPen(pen)
        painter.drawArc(rect, int((-self._angle) * 16), int(self._span_degrees) * 16)


class _ProgressOverlay(QWidget):
    """Dimmed overlay with a spinner while bulk operations run, then a compact summary."""

    cancel_requested = pyqtSignal()
    accept_requested = pyqtSignal()  # success → close dialog
    dismiss_requested = pyqtSignal()  # cancel/fail → return to form

    def __init__(self, config: Dict[str, Any], parent: QWidget) -> None:
        super().__init__(parent)
        # Hidden before any child widgets exist — parent may already be visible (lazy create).
        self.setVisible(False)
        self.config = config
        self._phase = "running"  # running | success | dismiss
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self._load_config()
        self._setup_ui()
        self._apply_styling()

    def _load_config(self) -> None:
        dialog_config = self.config.get("ui", {}).get("dialogs", {}).get("bulk_operations", {})
        overlay_cfg = dialog_config.get("overlay", {})
        progress_cfg = dialog_config.get("progress", {})

        self.overlay_dim = overlay_cfg.get("dim_color", [0, 0, 0, 150])
        self.card_bg = QColor(
            *overlay_cfg.get("card_background_color", dialog_config.get("background_color", [40, 40, 45]))
        )
        self.card_border = QColor(
            *overlay_cfg.get("card_border_color", dialog_config.get("border_color", [60, 60, 65]))
        )
        self.card_radius = int(overlay_cfg.get("card_border_radius", 8))
        self.card_width = int(progress_cfg.get("card_width", 360))
        self.card_margins = progress_cfg.get(
            "card_margins",
            overlay_cfg.get("card_margins", [28, 28, 28, 24]),
        )
        self.card_spacing = int(progress_cfg.get("card_spacing", 16))
        self.buttons_top_spacing = int(
            progress_cfg.get("buttons_top_spacing", overlay_cfg.get("buttons_top_spacing", 8))
        )

        labels_config = dialog_config.get("labels", {})
        self.label_font_family = resolve_font_family(labels_config.get("font_family", "Helvetica Neue"))
        self.label_font_size = int(scale_font_size(labels_config.get("font_size", 11)))
        self.label_text_color = QColor(*labels_config.get("text_color", [200, 200, 200]))
        self.title_font_size = int(
            scale_font_size(progress_cfg.get("title_font_size", labels_config.get("font_size", 11)))
        )
        # Summary uses the same body label size/color as the rest of the dialog.
        self.summary_font_size = int(
            scale_font_size(progress_cfg.get("summary_font_size", labels_config.get("font_size", 11)))
        )
        self.summary_text_color = QColor(
            *progress_cfg.get(
                "summary_text_color",
                [
                    self.label_text_color.red(),
                    self.label_text_color.green(),
                    self.label_text_color.blue(),
                ],
            )
        )

        spinner_color = progress_cfg.get(
            "spinner_color",
            dialog_config.get("operations_list", {}).get("selected_background_color", [70, 90, 130]),
        )
        track = progress_cfg.get("spinner_track_color")
        self.spinner_color = QColor(*spinner_color)
        self.spinner_track_color = QColor(*track) if isinstance(track, list) and len(track) >= 3 else None
        self.spinner_size = int(progress_cfg.get("spinner_size", 40))
        self.spinner_line_width = int(progress_cfg.get("spinner_line_width", 3))
        self.spinner_span_degrees = int(progress_cfg.get("spinner_span_degrees", 110))

        buttons_config = dialog_config.get("buttons", {})
        self.button_width = int(buttons_config.get("width", 120))
        self.button_height = int(buttons_config.get("height", 30))
        self.dialog_bg = dialog_config.get("background_color", [40, 40, 45])
        self.dialog_border = dialog_config.get("border_color", [60, 60, 65])

    def _setup_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self.card = QFrame()
        self.card.setObjectName("bulk_operations_progress_card")
        self.card.setFixedWidth(self.card_width)
        card_layout = QVBoxLayout(self.card)
        card_layout.setContentsMargins(
            int(self.card_margins[0]),
            int(self.card_margins[1]),
            int(self.card_margins[2]),
            int(self.card_margins[3]),
        )
        card_layout.setSpacing(self.card_spacing)
        card_layout.setAlignment(Qt.AlignmentFlag.AlignHCenter)

        self.spinner = _BusySpinner(
            color=self.spinner_color,
            track_color=self.spinner_track_color,
            size=self.spinner_size,
            line_width=self.spinner_line_width,
            span_degrees=self.spinner_span_degrees,
        )
        spinner_row = QHBoxLayout()
        spinner_row.setContentsMargins(0, 0, 0, 0)
        spinner_row.addStretch(1)
        spinner_row.addWidget(self.spinner, 0, Qt.AlignmentFlag.AlignCenter)
        spinner_row.addStretch(1)
        card_layout.addLayout(spinner_row)

        self.title_label = QLabel("Running operations…")
        self.title_label.setWordWrap(True)
        self.title_label.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        card_layout.addWidget(self.title_label)

        self.step_label = QLabel("")
        self.step_label.setWordWrap(True)
        self.step_label.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        self.step_label.hide()
        card_layout.addWidget(self.step_label)

        self._stats_labels: Dict[str, QLabel] = {}
        self._stats_value_labels: Dict[str, QLabel] = {}
        self.stats_grid = QGridLayout()
        self.stats_grid.setContentsMargins(0, 0, 0, 0)
        self.stats_grid.setHorizontalSpacing(14)
        self.stats_grid.setVerticalSpacing(2)
        self.stats_grid.setColumnStretch(0, 1)
        self.stats_grid.setColumnStretch(1, 0)
        stat_rows = [
            ("processed", "Games processed:"),
            ("updated", "Games updated:"),
            ("failed", "Games failed:"),
            ("skipped", "Games skipped:"),
        ]
        for row, (key, title) in enumerate(stat_rows):
            label = QLabel(title)
            value = QLabel("0")
            label.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
            value.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            self._stats_labels[key] = label
            self._stats_value_labels[key] = value
            self.stats_grid.addWidget(label, row, 0)
            self.stats_grid.addWidget(value, row, 1)
        card_layout.addLayout(self.stats_grid)

        self.message_label = QLabel("")
        self.message_label.setWordWrap(True)
        self.message_label.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        self.message_label.hide()
        card_layout.addWidget(self.message_label)

        if self.buttons_top_spacing > 0:
            card_layout.addSpacing(self.buttons_top_spacing)

        buttons = QHBoxLayout()
        buttons.setContentsMargins(0, 0, 0, 0)
        buttons.addStretch(1)
        self.action_button = QPushButton("Cancel")
        self.action_button.setAutoDefault(False)
        self.action_button.setDefault(False)
        self.action_button.clicked.connect(self._on_action_clicked)
        buttons.addWidget(self.action_button)
        buttons.addStretch(1)
        card_layout.addLayout(buttons)

        root.addWidget(self.card, 0, Qt.AlignmentFlag.AlignCenter)

    def paintEvent(self, event) -> None:  # noqa: N802
        from PyQt6.QtGui import QPainter

        painter = QPainter(self)
        dim = self.overlay_dim if isinstance(self.overlay_dim, list) else [0, 0, 0, 150]
        a = int(dim[3]) if len(dim) > 3 else 150
        painter.fillRect(self.rect(), QColor(int(dim[0]), int(dim[1]), int(dim[2]), a))
        super().paintEvent(event)

    def _apply_styling(self) -> None:
        from app.views.style import StyleManager

        self.card.setStyleSheet(
            f"#bulk_operations_progress_card {{"
            f"  background-color: rgb({self.card_bg.red()}, {self.card_bg.green()}, {self.card_bg.blue()});"
            f"  border: 1px solid rgb({self.card_border.red()}, {self.card_border.green()}, {self.card_border.blue()});"
            f"  border-radius: {self.card_radius}px;"
            f"}}"
        )

        title_style = (
            f"QLabel {{ color: rgb({self.label_text_color.red()}, {self.label_text_color.green()}, {self.label_text_color.blue()}); "
            f"font-family: {self.label_font_family}; font-size: {self.title_font_size}pt; font-weight: 600; "
            f"background: transparent; }}"
        )
        summary_style = (
            f"QLabel {{ color: rgb({self.summary_text_color.red()}, {self.summary_text_color.green()}, {self.summary_text_color.blue()}); "
            f"font-family: {self.label_font_family}; font-size: {self.summary_font_size}pt; background: transparent; }}"
        )
        self.title_label.setStyleSheet(title_style)
        self.step_label.setStyleSheet(summary_style)
        self.message_label.setStyleSheet(summary_style)
        for label in self._stats_labels.values():
            label.setStyleSheet(summary_style)
        for label in self._stats_value_labels.values():
            label.setStyleSheet(summary_style)

        StyleManager.style_buttons(
            [self.action_button],
            self.config,
            self.dialog_bg,
            self.dialog_border,
            min_width=self.button_width,
            min_height=self.button_height,
        )
        self.action_button.setFixedHeight(self.button_height)

    def open_running(self) -> None:
        self._phase = "running"
        self.title_label.setText("Running operations…")
        self.set_step("")
        self.set_live_stats(0, 0, 0, 0)
        self._set_message("")
        self.spinner.start()
        self.spinner.show()
        self.action_button.setText("Cancel")
        self.action_button.setEnabled(True)
        parent = self.parentWidget()
        if parent is not None:
            self.setGeometry(parent.rect())
        self.raise_()
        self.show()

    def set_status(self, message: str) -> None:
        """Optional title update while running (e.g. Cancelling…)."""
        if self._phase == "running" and message:
            self.title_label.setText(message)

    def set_step(self, step_text: str) -> None:
        """Show the active plan step under the title."""
        text = (step_text or "").strip()
        if text:
            self.step_label.setText(text)
            self.step_label.show()
        else:
            self.step_label.clear()
            self.step_label.hide()

    def set_live_stats(
        self,
        games_processed: int,
        games_updated: int,
        games_failed: int,
        games_skipped: int,
    ) -> None:
        """Update running counters shown under the spinner."""
        self._set_stats(
            games_processed,
            games_updated,
            games_failed,
            games_skipped,
        )

    def _set_stats(
        self,
        games_processed: int,
        games_updated: int,
        games_failed: int,
        games_skipped: int,
    ) -> None:
        values = {
            "processed": max(0, int(games_processed)),
            "updated": max(0, int(games_updated)),
            "failed": max(0, int(games_failed)),
            "skipped": max(0, int(games_skipped)),
        }
        for key, value in values.items():
            self._stats_value_labels[key].setText(str(value))

    def _set_message(self, message: str) -> None:
        text = (message or "").strip()
        self.message_label.setText(text)
        self.message_label.setVisible(bool(text))

    def show_complete(self, stats) -> None:
        self._phase = "success"
        self.spinner.stop()
        self.spinner.hide()
        self.title_label.setText("Complete")
        self.step_label.hide()
        self.step_label.clear()
        self._set_stats(
            stats.games_processed,
            stats.games_updated,
            stats.games_failed,
            stats.games_skipped,
        )
        self._set_message("")
        self.action_button.setText("Close")
        self.action_button.setEnabled(True)
        self.card.adjustSize()

    def show_cancelled(self) -> None:
        self._phase = "dismiss"
        self.spinner.stop()
        self.spinner.hide()
        self.title_label.setText("Cancelled")
        self._set_message("")
        self.action_button.setText("Close")
        self.action_button.setEnabled(True)

    def show_failed(self, message: str) -> None:
        self._phase = "dismiss"
        self.spinner.stop()
        self.spinner.hide()
        self.title_label.setText("Failed")
        self._set_message(message or "Operation failed")
        self.action_button.setText("Close")
        self.action_button.setEnabled(True)

    def _on_action_clicked(self) -> None:
        if self._phase == "success":
            self.spinner.stop()
            self.hide()
            self.accept_requested.emit()
            return
        if self._phase == "dismiss":
            self.spinner.stop()
            self.hide()
            self.dismiss_requested.emit()
            return
        self.action_button.setEnabled(False)
        self.title_label.setText("Cancelling…")
        self.cancel_requested.emit()

