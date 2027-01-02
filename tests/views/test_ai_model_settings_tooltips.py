"""Caret hover tooltips for the AI Model Settings dialog."""

from __future__ import annotations

import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import QEvent
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QLabel

from app.config.config_loader import ConfigLoader
from app.services.user_settings_service import UserSettingsService
from app.views.dialogs.ai_model_settings_dialog import AIModelSettingsDialog


class TestAIModelSettingsTooltips(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._app = QApplication.instance() or QApplication([])
        cls._config = ConfigLoader().load()

    def setUp(self) -> None:
        self.dialog = AIModelSettingsDialog(
            self._config,
            UserSettingsService.get_instance(),
        )
        self.dialog.show()
        QTest.qWaitForWindowExposed(self.dialog)

    def tearDown(self) -> None:
        self.dialog.close()

    def _copy(self) -> dict:
        return self._config["ui"]["dialogs"]["ai_model_settings"]["tooltips"]

    def _hover(self, widget) -> None:
        QApplication.sendEvent(widget, QEvent(QEvent.Type.Enter))
        delay = self.dialog._caret_tips.hover_delay_ms
        QTest.qWait(delay + 50)

    def _label_with_text(self, text: str):
        matches = [label for label in self.dialog.findChildren(QLabel) if label.text() == text]
        self.assertEqual(len(matches), 1, text)
        return matches[0]

    def _field_widgets(self) -> list:
        return [
            self.dialog.openai_api_key_label,
            self.dialog.openai_api_key_input,
            self.dialog.openai_model_label,
            self.dialog.openai_model_combo,
            self.dialog.anthropic_api_key_label,
            self.dialog.anthropic_api_key_input,
            self.dialog.anthropic_model_label,
            self.dialog.anthropic_model_combo,
            self.dialog.custom_enabled_checkbox,
            self.dialog.custom_base_url_label,
            self.dialog.custom_base_url_input,
            self.dialog.custom_api_key_label,
            self.dialog.custom_api_key_input,
            self.dialog.custom_model_label,
            self.dialog.custom_model_combo,
            self.dialog.request_timeout_spinbox,
            self.dialog.max_output_spinbox,
            self._label_with_text("Request timeout (seconds):"),
            self._label_with_text(
                str(self._config["ui"]["panels"]["detail"]["ai_chat"]["usage"]["max_output_label"])
                + ":"
            ),
            self.dialog.refresh_models_button,
            self.dialog.help_button,
        ]

    def test_exposed_fields_use_caret_tips_instead_of_native_tooltips(self) -> None:
        for widget in self._field_widgets():
            self.assertEqual(widget.toolTip(), "")
            self.assertTrue(widget.accessibleDescription())

    def test_hovering_the_openai_api_key_shows_the_configured_copy(self) -> None:
        copy = self._copy()
        self._hover(self.dialog.openai_api_key_input)
        popup = self.dialog._caret_tips._popup
        self.assertTrue(popup.isVisible())
        self.assertEqual(popup._title.text(), copy["openai_api_key_title"])
        self.assertEqual(popup._body.text(), copy["openai_api_key_body"])

    def test_hovering_max_output_fills_the_configured_range(self) -> None:
        copy = self._copy()
        tokens = self._config["ui"]["panels"]["detail"]["ai_chat"]["tokens"]
        expected = copy["max_output_body"].format(
            minimum=int(tokens["minimum"]),
            maximum=int(tokens["maximum"]),
            default=int(tokens["default"]),
        )
        self._hover(self.dialog.max_output_spinbox)
        popup = self.dialog._caret_tips._popup
        self.assertTrue(popup.isVisible())
        self.assertEqual(popup._title.text(), copy["max_output_title"])
        self.assertEqual(popup._body.text(), expected)

    def test_disabled_custom_base_url_label_still_shows_the_popup(self) -> None:
        self.dialog.custom_enabled_checkbox.setChecked(False)
        self.assertFalse(self.dialog.custom_base_url_input.isEnabled())
        copy = self._copy()
        expected = copy["custom_base_url_body"].format(
            default_url=self.dialog.default_custom_base_url,
        )
        self._hover(self.dialog.custom_base_url_label)
        popup = self.dialog._caret_tips._popup
        self.assertTrue(popup.isVisible())
        self.assertEqual(popup._title.text(), copy["custom_base_url_title"])
        self.assertEqual(popup._body.text(), expected)

    def test_hovering_help_shows_the_manual_tip(self) -> None:
        copy = self._copy()
        self._hover(self.dialog.help_button)
        popup = self.dialog._caret_tips._popup
        self.assertTrue(popup.isVisible())
        self.assertEqual(popup._title.text(), copy["help_title"])
        self.assertEqual(popup._body.text(), copy["help_body"])

    def test_leaving_a_field_hides_the_popup(self) -> None:
        field = self.dialog.request_timeout_spinbox
        self._hover(field)
        self.assertTrue(self.dialog._caret_tips._popup.isVisible())
        QApplication.sendEvent(field, QEvent(QEvent.Type.Leave))
        QTest.qWait(20)
        self.assertFalse(self.dialog._caret_tips._popup.isVisible())


if __name__ == "__main__":
    unittest.main()
