"""Clickable openings game-count link for Player Stats."""

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtGui import QMouseEvent
from PyQt6.QtWidgets import QLabel


class _OpeningGamesLink(QLabel):
    """Clickable game count that opens the matching games in Search Results."""

    clicked = pyqtSignal()

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()
        super().mousePressEvent(event)
