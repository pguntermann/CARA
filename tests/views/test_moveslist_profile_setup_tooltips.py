"""Caret hover tooltips for Moves List profile setup columns."""

from __future__ import annotations

import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import QEvent
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication

from app.config.config_loader import ConfigLoader
from app.controllers.column_profile_controller import ColumnProfileController
from app.models.column_profile_model import COL_CPL_WHITE_2, COL_GAP_WHITE_2
from app.views.dialogs.moveslist_profile_setup_dialog import MovesListProfileSetupDialog


class TestMovesListProfileSetupTooltips(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._app = QApplication.instance() or QApplication([])
        cls._config = ConfigLoader().load()

    def setUp(self) -> None:
        self.dialog = MovesListProfileSetupDialog(
            self._config,
            ColumnProfileController(),
        )
        self.dialog.show()
        QTest.qWaitForWindowExposed(self.dialog)

    def tearDown(self) -> None:
        self.dialog.close()

    def _hover(self, widget) -> None:
        QApplication.sendEvent(widget, QEvent(QEvent.Type.Enter))
        delay = self.dialog._caret_tips.hover_delay_ms
        QTest.qWait(delay + 50)

    def test_every_left_column_has_configured_copy(self) -> None:
        columns = self._config["ui"]["dialogs"]["moveslist_profile_setup"]["tooltips"]["columns"]
        self.assertEqual(set(self.dialog.column_checkboxes), set(columns))
        for column_name, checkbox in self.dialog.column_checkboxes.items():
            self.assertEqual(checkbox.toolTip(), "")
            self.assertEqual(columns[column_name]["title"], checkbox.text())
            self.assertTrue(columns[column_name]["body"])

    def test_hovering_a_column_shows_the_caret_popup(self) -> None:
        checkbox = self.dialog.column_checkboxes[COL_GAP_WHITE_2]
        copy = self._config["ui"]["dialogs"]["moveslist_profile_setup"]["tooltips"]["columns"][
            COL_GAP_WHITE_2
        ]
        self._hover(checkbox)
        popup = self.dialog._caret_tips._popup
        self.assertTrue(popup.isVisible())
        self.assertEqual(popup._title.text(), copy["title"])
        self.assertEqual(popup._body.text(), copy["body"])

    def test_leaving_a_column_hides_the_popup(self) -> None:
        checkbox = self.dialog.column_checkboxes[COL_CPL_WHITE_2]
        self._hover(checkbox)
        self.assertTrue(self.dialog._caret_tips._popup.isVisible())
        QApplication.sendEvent(checkbox, QEvent(QEvent.Type.Leave))
        QTest.qWait(20)
        self.assertFalse(self.dialog._caret_tips._popup.isVisible())


if __name__ == "__main__":
    unittest.main()
