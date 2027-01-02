"""AI chat view restores the controller transcript after a rebuild."""

from __future__ import annotations

import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import QObject, pyqtSignal
from PyQt6.QtWidgets import QApplication, QLabel

from app.config.config_loader import ConfigLoader
from app.controllers.ai_chat_controller import ChatDisplayEntry
from app.services.ai_token_usage import ReplyStats, TokenUsage
from app.views.detail_ai_chat_view import DetailAIChatView


class _StubAIChatController(QObject):
    message_added = pyqtSignal(str, str)
    reply_usage_added = pyqtSignal(object)
    chat_usage_changed = pyqtSignal(object)
    conversation_cleared = pyqtSignal()
    error_occurred = pyqtSignal(str)
    request_started = pyqtSignal()
    request_completed = pyqtSignal()

    def __init__(self) -> None:
        super().__init__()
        self.game_controller = None
        self._entries = (
            ChatDisplayEntry("user", "Play e4."),
            ChatDisplayEntry(
                "ai",
                "Start with e4.",
                ReplyStats(usage=TokenUsage(12, 4), duration_seconds=1.5),
            ),
        )
        self._stats = ReplyStats(usage=TokenUsage(12, 4), duration_seconds=1.5)
        self._selected_model = "OpenAI: gpt-test"

    def get_display_entries(self):
        return self._entries

    def get_chat_stats(self):
        return self._stats

    def get_available_models(self):
        return ["OpenAI: gpt-other", "OpenAI: gpt-test"]

    def get_default_model(self):
        return "OpenAI: gpt-other"

    def get_selected_model(self):
        return self._selected_model

    def set_selected_model(self, model_string: str) -> None:
        self._selected_model = model_string

    def is_request_in_progress(self) -> bool:
        return False


class TestDetailAIChatRestore(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._app = QApplication.instance() or QApplication([])
        cls._config = ConfigLoader().load()

    def test_rebuilt_view_restores_messages_usage_and_selected_model(self) -> None:
        controller = _StubAIChatController()
        view = DetailAIChatView(self._config, ai_chat_controller=controller)
        view.show()
        texts = [label.text() for label in view.messages_widget.findChildren(QLabel)]
        self.assertTrue(any("Play e4." in text for text in texts))
        self.assertTrue(any("Start with e4." in text for text in texts))
        self.assertTrue(any("12 in" in text for text in texts))
        self.assertTrue(view.chat_usage_host.isVisible())
        self.assertIn("This chat:", view.chat_usage_label.text())
        self.assertEqual(view.model_combo.currentText(), "OpenAI: gpt-test")
        view.close()
