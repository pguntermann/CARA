"""AI chat view shows usage and keeps request limits in settings."""

from __future__ import annotations

import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import QPoint
from PyQt6.QtGui import QCursor
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QLabel, QSpinBox

from app.config.config_loader import ConfigLoader
from app.services.ai_token_usage import ReplyStats, TokenUsage
from app.views.detail_ai_chat_view import DetailAIChatView
from app.views.widgets.caret_hover_tips import CaretHoverTips
from app.views.widgets.hover_detail_popup import HoverDetailTip


class TestDetailAIChatUsageView(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._app = QApplication.instance() or QApplication([])
        cls._config = ConfigLoader().load()

    def setUp(self) -> None:
        self.view = DetailAIChatView(self._config)
        self.view.show()

    def tearDown(self) -> None:
        self.view.close()

    def test_chat_view_has_no_timeout_or_max_output_controls(self) -> None:
        self.assertEqual(self.view.findChildren(QSpinBox), [])
        self.assertFalse(hasattr(self.view, "timeout_spin"))
        self.assertFalse(hasattr(self.view, "tokens_spin"))

    def test_reply_caption_and_chat_total_appear_when_usage_is_reported(self) -> None:
        stats = ReplyStats(
            usage=TokenUsage(1200, 80, 400, None),
            duration_seconds=4.2,
            model="gpt-test",
            stop_reason="stop",
        )
        self.view._add_message("ai", "Play e4.")
        self.view._on_reply_usage_added(stats)
        captions = [
            label.text()
            for label in self.view.messages_widget.findChildren(type(self.view.chat_usage_label))
            if "1,200 in" in label.text()
        ]
        self.assertTrue(captions)
        self.assertTrue(any("4.2 s" in text for text in captions))
        tip = self.view._usage_tip(self.view.usage_copy["reply_title"], stats)
        details = dict(tip.details)
        self.assertEqual(details["Duration"], "4.2 s")
        self.assertEqual(details["Stop reason"], "Finished")
        self.assertEqual(details["Model"], "gpt-test")
        self.view._on_chat_usage_changed(stats)
        self.assertTrue(self.view.chat_usage_label.isVisible())
        self.assertIn("This chat:", self.view.chat_usage_label.text())
        self.assertIn("1,200 in", self.view.chat_usage_label.text())
        self.assertIn("1 reply", self.view.chat_usage_label.text())

    def test_missing_usage_leaves_the_chat_total_hidden(self) -> None:
        self.view._add_message("ai", "Play e4.")
        self.view._on_chat_usage_changed(None)
        self.assertFalse(self.view.chat_usage_label.isVisible())

    def test_empty_chat_aligns_the_model_dropdown_with_the_send_button(self) -> None:
        self.view.setFixedSize(640, 420)
        self.view.show()
        QTest.qWaitForWindowExposed(self.view)
        QApplication.processEvents()
        self.assertFalse(self.view.chat_usage_host.isVisible())
        combo_right = self.view.model_combo.mapTo(
            self.view, self.view.model_combo.rect().bottomRight()
        ).x()
        send_right = self.view.send_button.mapTo(
            self.view, self.view.send_button.rect().bottomRight()
        ).x()
        self.assertEqual(combo_right, send_right)

    def test_chat_total_keeps_the_configured_gap_after_the_dropdown(self) -> None:
        self.view.setFixedSize(640, 420)
        self.view.show()
        QTest.qWaitForWindowExposed(self.view)
        self.view._on_chat_usage_changed(
            ReplyStats(usage=TokenUsage(1200, 80, 400, None), duration_seconds=4.2)
        )
        QApplication.processEvents()
        self.assertTrue(self.view.chat_usage_host.isVisible())
        self.assertTrue(self.view.chat_usage_label.isVisible())
        combo_right = self.view.model_combo.mapTo(
            self.view, self.view.model_combo.rect().bottomRight()
        ).x()
        usage_left = self.view.chat_usage_label.mapTo(
            self.view, self.view.chat_usage_label.rect().topLeft()
        ).x()
        spacing = int(self._config["ui"]["panels"]["detail"]["ai_chat"]["usage"]["chat_spacing_before"])
        self.assertGreaterEqual(usage_left - combo_right, spacing)

    def test_reply_caption_hugs_the_usage_text(self) -> None:
        self.view.resize(640, 420)
        QTest.qWaitForWindowExposed(self.view)
        self.view._add_message("ai", "Play e4.")
        self.view._on_reply_usage_added(ReplyStats(usage=TokenUsage(1200, 80, 400, None)))
        QApplication.processEvents()
        caption = next(
            label
            for label in self.view.messages_widget.findChildren(QLabel)
            if "1,200 in" in label.text()
        )
        self.assertLess(caption.width(), caption.parentWidget().width())
        self.assertEqual(caption.width(), caption.sizeHint().width())


class TestCaretHoverTipAnchor(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._app = QApplication.instance() or QApplication([])
        cls._config = ConfigLoader().load()

    def test_anchor_follows_the_pointer_on_a_wide_label(self) -> None:
        label = QLabel("1,200 in · 80 out")
        label.resize(480, 24)
        label.show()
        QTest.qWaitForWindowExposed(label)
        tips = CaretHoverTips(self._config, label, 280)
        tips.attach(label, HoverDetailTip("Token usage", details=(("Input", "1,200"),)))
        pointer = label.mapToGlobal(QPoint(18, 12))
        QCursor.setPos(pointer)
        QApplication.processEvents()
        rect = tips._anchor_rect(label)
        self.assertEqual(rect.center().x(), pointer.x())
        self.assertNotEqual(rect.center().x(), label.mapToGlobal(label.rect().center()).x())
        label.close()
