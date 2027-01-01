"""Tests for menu and menu-independent keyboard shortcut catalog entries."""

import unittest

from PyQt6.QtGui import QAction, QKeySequence
from PyQt6.QtWidgets import QApplication, QMainWindow

from app.utils.keyboard_shortcuts_catalog import (
    collect_all_shortcuts,
    find_menu_action,
)


class TestKeyboardShortcutsCatalog(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._app = QApplication.instance() or QApplication([])

    def test_extra_actions_are_bindable_and_stay_enabled(self) -> None:
        window = QMainWindow()
        menu = window.menuBar().addMenu("Board")
        visible = QAction("3D Board", window)
        menu.addAction(visible)

        zoom_in = QAction("3D Board Zoom In", window)
        zoom_in.setShortcut(QKeySequence("+"))
        zoom_out = QAction("3D Board Zoom Out", window)
        zoom_out.setShortcut(QKeySequence("-"))
        window.extra_shortcut_actions = [
            ("Board", zoom_in),
            ("Board", zoom_out),
        ]

        entries = collect_all_shortcuts(window.menuBar(), include_unbound=True)
        ids = [entry.binding_id for entry in entries]
        self.assertIn("Board/3D Board", ids)
        self.assertIn("Board/3D Board Zoom In", ids)
        self.assertIn("Board/3D Board Zoom Out", ids)
        self.assertIs(find_menu_action(window.menuBar(), "Board/3D Board Zoom In"), zoom_in)
        self.assertIs(find_menu_action(window.menuBar(), "Board/3D Board Zoom Out"), zoom_out)
        self.assertTrue(zoom_in.isEnabled())
        self.assertTrue(zoom_out.isEnabled())
        self.assertEqual(
            [action.text() for action in menu.actions() if not action.isSeparator()],
            ["3D Board"],
        )
        window.close()


if __name__ == "__main__":
    unittest.main()
