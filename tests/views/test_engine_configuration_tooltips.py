"""Caret hover tooltips for the engine configuration dialog."""

from __future__ import annotations

import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import QEvent, QRect
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QLabel, QLineEdit

from app.config.config_loader import ConfigLoader
from app.controllers.engine_controller import EngineController
from app.models.engine_model import EngineData
from app.views.dialogs.engine_configuration_dialog import EngineConfigurationDialog
from app.views.widgets.hover_detail_popup import HoverDetailPopup, HoverDetailTip


class TestHoverDetailPopupBody(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._app = QApplication.instance() or QApplication([])
        cls._config = ConfigLoader().load()

    def test_body_wraps_within_the_configured_width(self) -> None:
        owner = QLabel("anchor")
        owner.resize(80, 24)
        owner.show()
        QTest.qWaitForWindowExposed(owner)
        popup = HoverDetailPopup(self._config, owner)
        wrap_width = int(
            self._config["ui"]["dialogs"]["engine_configuration"]["tooltips"]["wrap_width"]
        )
        tip = HoverDetailTip(
            "Max Depth",
            body=(
                "How many half-moves ahead the evaluation engine looks. "
                "The default is 25. Enter 0 to keep searching until the position changes."
            ),
        )
        popup.present_at(QRect(20, 20, 80, 24), tip, owner=owner, wrap_width=wrap_width)
        self.assertTrue(popup.isVisible())
        self.assertFalse(popup._body.isHidden())
        body_w, body_h = popup._wrapped_body_size()
        self.assertEqual(body_w, wrap_width)
        self.assertGreater(body_h, popup._title.height())
        self.assertGreaterEqual(popup._content.height(), body_h + popup._title.height())
        popup.hide()
        owner.close()


class TestEngineConfigurationTooltips(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._app = QApplication.instance() or QApplication([])
        cls._config = ConfigLoader().load()

    def setUp(self) -> None:
        self._engine_controller = EngineController(self._config)
        engine = EngineData(
            id="tooltip-engine",
            path=r"D:\plentychess\PlentyChess-7.0.0-windows-avx512.exe",
            name="PlentyChess",
            author="",
            version="",
            is_valid=True,
            validation_error="",
            last_validated="",
        )
        self.assertTrue(self._engine_controller.get_engine_model().add_engine(engine))
        self.dialog = EngineConfigurationDialog(
            self._config,
            engine.id,
            self._engine_controller,
        )
        self.dialog.show()
        QTest.qWaitForWindowExposed(self.dialog)

    def tearDown(self) -> None:
        self.dialog.close()

    def _evaluation_depth_edit(self) -> QLineEdit:
        return self.dialog.task_widgets[self.dialog.TASK_EVALUATION]["depth"]

    def _evaluation_movetime_label(self) -> QLabel:
        movetime_edit = self.dialog.task_widgets[self.dialog.TASK_EVALUATION]["movetime"]
        parent = movetime_edit.parentWidget()
        self.assertIsNotNone(parent)
        labels = [child for child in parent.findChildren(QLabel) if child.text() == "Move Time:"]
        self.assertEqual(len(labels), 1)
        return labels[0]

    def _hover(self, widget) -> None:
        QApplication.sendEvent(widget, QEvent(QEvent.Type.Enter))
        delay = self.dialog._caret_tips.hover_delay_ms
        QTest.qWait(delay + 50)

    def test_native_tooltips_are_replaced_by_caret_popup(self) -> None:
        depth_edit = self._evaluation_depth_edit()
        self.assertEqual(depth_edit.toolTip(), "")
        self._hover(depth_edit)
        popup = self.dialog._caret_tips._popup
        self.assertTrue(popup.isVisible())
        self.assertTrue(popup._title.text())
        self.assertTrue(popup._body.text())
        self._assert_detail_columns_align(popup)

    def test_disabled_move_time_label_still_shows_the_popup(self) -> None:
        label = self._evaluation_movetime_label()
        self.assertFalse(label.isEnabled())
        self._hover(label)
        popup = self.dialog._caret_tips._popup
        self.assertTrue(popup.isVisible())
        self.assertTrue(popup._title.text())
        self.assertTrue(popup._body.text())

    def test_leaving_the_field_hides_the_popup(self) -> None:
        depth_edit = self._evaluation_depth_edit()
        self._hover(depth_edit)
        self.assertTrue(self.dialog._caret_tips._popup.isVisible())
        QApplication.sendEvent(depth_edit, QEvent(QEvent.Type.Leave))
        QTest.qWait(20)
        self.assertFalse(self.dialog._caret_tips._popup.isVisible())

    def _assert_detail_columns_align(self, popup) -> None:
        label_x = None
        value_x = None
        for index in range(popup._details_layout.count()):
            row = popup._details_layout.itemAt(index).widget()
            layout = row.layout()
            name = layout.itemAt(0).widget()
            value = layout.itemAt(1).widget()
            if label_x is None:
                label_x = name.x()
                value_x = value.x()
            self.assertEqual(name.x(), label_x)
            self.assertEqual(value.x(), value_x)
            self.assertEqual(name.width(), popup._details_layout.itemAt(0).widget().layout().itemAt(0).widget().width())
            self.assertEqual(value.width(), popup._details_layout.itemAt(0).widget().layout().itemAt(1).widget().width())
