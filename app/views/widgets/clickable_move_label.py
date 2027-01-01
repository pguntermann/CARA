"""Clickable move label used by Game Summary."""

from typing import Callable, Optional

from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtGui import QMouseEvent
from PyQt6.QtWidgets import QLabel

from app.controllers.game_controller import GameController
from app.views.widgets.move_link_popup import MoveLinkPopup, MoveLinkTip


class ClickableMoveLabel(QLabel):
    """A clickable QLabel that navigates to a specific move when clicked."""
    
    def __init__(self, text: str, move_number: int, is_white: bool, 
                 game_controller: Optional[GameController] = None) -> None:
        """Initialize the clickable move label.
        
        Args:
            text: Label text to display.
            move_number: Move number (1-indexed).
            is_white: True if this is a white move, False if black.
            game_controller: Optional GameController for navigation.
        """
        super().__init__(text)
        self.move_number = move_number
        self.is_white = is_white
        self.game_controller = game_controller
        self._link_tip: Optional[MoveLinkTip] = None
        self._link_popup: Optional[MoveLinkPopup] = None
        self._flip_provider: Optional[Callable[[], bool]] = None
        self._hover_timer: Optional[QTimer] = None
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def attach_link_tip(
        self,
        tip: MoveLinkTip,
        popup: MoveLinkPopup,
        flip_provider: Callable[[], bool],
    ) -> None:
        """Show ``tip`` in ``popup`` while the pointer is over this move."""
        self._link_tip = tip
        self._link_popup = popup
        self._flip_provider = flip_provider
        if self._hover_timer is None:
            timer = QTimer(self)
            timer.setSingleShot(True)
            timer.timeout.connect(self._show_link_tip)
            self._hover_timer = timer

    def enterEvent(self, event) -> None:  # noqa: N802
        super().enterEvent(event)
        tip = self._link_tip
        popup = self._link_popup
        timer = self._hover_timer
        if tip is None or popup is None or timer is None:
            return
        delay = popup.hover_delay_ms
        if delay <= 0:
            self._show_link_tip()
        else:
            timer.start(delay)

    def leaveEvent(self, event) -> None:  # noqa: N802
        if self._hover_timer is not None:
            self._hover_timer.stop()
        if self._link_popup is not None:
            self._link_popup.hide_for(self)
        super().leaveEvent(event)

    def _show_link_tip(self) -> None:
        tip = self._link_tip
        popup = self._link_popup
        if tip is None or popup is None or not self.underMouse():
            return
        flipped = bool(self._flip_provider()) if self._flip_provider is not None else False
        popup.present(self, tip, is_flipped=flipped)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        """Handle mouse click to navigate to the move.
        
        Args:
            event: Mouse event.
        """
        if self._hover_timer is not None:
            self._hover_timer.stop()
        if self._link_popup is not None:
            self._link_popup.hide_for(self)
        if event.button() == Qt.MouseButton.LeftButton and self.game_controller:
            try:
                # Calculate ply_index from move_number and is_white
                # For move_number N:
                #   White move: ply_index = N * 2 - 1 (after white's move)
                #   Black move: ply_index = N * 2 (after black's move)
                if self.is_white:
                    ply_index = self.move_number * 2 - 1
                else:
                    ply_index = self.move_number * 2
                
                # Navigate to this ply - defensive check for valid ply_index
                if ply_index >= 0:
                    self.game_controller.navigate_to_ply(ply_index)
                event.accept()
                return
            except (AttributeError, RuntimeError):
                # Game controller or widget deleted, ignore
                pass
        
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        """Accept left-button release so parent card handlers do not override navigation."""
        if event.button() == Qt.MouseButton.LeftButton:
            event.accept()
            return
        super().mouseReleaseEvent(event)

