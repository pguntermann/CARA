"""Tree and slider widgets used by Player Stats sections."""

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QSlider, QTreeWidget, QTreeWidgetItem


class NoWheelSlider(QSlider):
    """Slider that ignores mouse wheel so the outer scroll area handles scrolling."""

    def wheelEvent(self, event) -> None:
        event.ignore()


class NoWheelTreeWidget(QTreeWidget):
    """Tree widget that ignores mouse wheel events so the outer scroll area handles scrolling,
    and uses double-click only for custom handlers (no auto expand/collapse)."""

    def wheelEvent(self, event) -> None:
        event.ignore()

    def mouseDoubleClickEvent(self, event) -> None:
        # Emit itemDoubleClicked without the default expand/collapse behavior.
        item = self.itemAt(event.position().toPoint())
        if item is not None:
            # Use column 0 by default; handlers can ignore the column if not needed.
            self.itemDoubleClicked.emit(item, 0)
        event.accept()


class OpeningTreeItem(QTreeWidgetItem):
    """Tree item with numeric-aware sorting for opening tree columns."""

    def __lt__(self, other: "QTreeWidgetItem") -> bool:  # type: ignore[override]
        tree = self.treeWidget()
        if not tree:
            return super().__lt__(other)
        column = tree.sortColumn()

        # Numeric columns:
        # 1 = Total, 2 = White, 3 = Black,
        # 4 = Game accuracy (%), 5 = Opening-phase accuracy (%)
        if column in (1, 2, 3, 4, 5):
            try:
                left_val = self.data(column, Qt.ItemDataRole.UserRole)
                right_val = other.data(column, Qt.ItemDataRole.UserRole)
                if left_val is not None and right_val is not None:
                    return float(left_val) < float(right_val)
            except Exception:
                pass

        # Fallback to default string-based comparison
        return super().__lt__(other)


class EndgameTreeItem(QTreeWidgetItem):
    """Tree item with numeric-aware sorting for endgame tree.

    Numeric columns:
      1 = Total
      2 = White
      3 = Black
      4 = Game accuracy (%)
      5 = Endgame-phase accuracy (%)
    """

    def __lt__(self, other: "QTreeWidgetItem") -> bool:  # type: ignore[override]
        tree = self.treeWidget()
        if not tree:
            return super().__lt__(other)
        column = tree.sortColumn()
        if column in (1, 2, 3, 4, 5):
            try:
                left_val = self.data(column, Qt.ItemDataRole.UserRole)
                right_val = other.data(column, Qt.ItemDataRole.UserRole)
                if left_val is not None and right_val is not None:
                    return float(left_val) < float(right_val)
            except Exception:
                pass
        return super().__lt__(other)
