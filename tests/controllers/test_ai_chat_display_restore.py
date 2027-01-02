"""AI chat controller keeps a display transcript for rebuilt views."""

from __future__ import annotations

import os
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtWidgets import QApplication

from app.config.config_loader import ConfigLoader
from app.controllers.ai_chat_controller import AIChatController, AIRequestThread
from app.services.ai_service import AIProvider
from app.services.ai_token_usage import AIChatResult, TokenUsage


class TestAIChatDisplayRestore(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._app = QApplication.instance() or QApplication([])
        cls._config = ConfigLoader().load()

    def setUp(self) -> None:
        self.controller = AIChatController(self._config, None, None)
        self.controller._get_model_config = lambda: (
            AIProvider.OPENAI,
            "gpt-test",
            "key",
            None,
        )

    def tearDown(self) -> None:
        self.controller.clear_conversation()

    def test_successful_reply_is_kept_for_view_restore(self) -> None:
        with patch.object(AIRequestThread, "start", lambda self: None):
            self.assertTrue(self.controller.send_message("Play e4."))
        self.controller._on_ai_response(
            AIChatResult(
                True,
                "Start with e4.",
                usage=TokenUsage(12, 4),
                duration_seconds=1.5,
                model="gpt-test",
                stop_reason="stop",
            )
        )

        entries = self.controller.get_display_entries()
        self.assertEqual([entry.role for entry in entries], ["user", "ai"])
        self.assertEqual(entries[0].content, "Play e4.")
        self.assertEqual(entries[1].content, "Start with e4.")
        self.assertIsNotNone(entries[1].stats)
        self.assertEqual(entries[1].stats.usage, TokenUsage(12, 4))
        self.assertEqual(self.controller.get_chat_stats().reply_count, 1)

        self.controller.clear_conversation()
        self.assertEqual(self.controller.get_display_entries(), ())
        self.assertIsNone(self.controller.get_chat_stats())
