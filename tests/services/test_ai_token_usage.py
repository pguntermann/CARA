"""Provider token-usage parsing and chat totals."""

from __future__ import annotations

import unittest

from app.config.config_loader import ConfigLoader
from app.services.ai_token_usage import (
    ReplyStats,
    TokenUsage,
    format_stop_reason,
    format_usage_caption,
    read_usage,
)


class TestReadUsage(unittest.TestCase):
    def test_returns_none_when_server_reports_nothing(self) -> None:
        self.assertIsNone(read_usage("chat", None))
        self.assertIsNone(read_usage("chat", {}))
        self.assertIsNone(read_usage("anthropic", {"output_tokens": 12}))

    def test_reads_chat_completions_usage(self) -> None:
        usage = read_usage(
            "chat",
            {
                "prompt_tokens": 1200,
                "completion_tokens": 80,
                "prompt_tokens_details": {"cached_tokens": 400, "cache_write_tokens": 30},
                "completion_tokens_details": {"reasoning_tokens": 20},
            },
        )
        self.assertEqual(usage, TokenUsage(1200, 80, 400, 20, 30))

    def test_reads_anthropic_usage_including_cache_tokens(self) -> None:
        usage = read_usage(
            "anthropic",
            {
                "input_tokens": 900,
                "cache_read_input_tokens": 100,
                "cache_creation_input_tokens": 50,
                "output_tokens": 40,
                "output_tokens_details": {"thinking_tokens": 12},
            },
        )
        self.assertEqual(usage, TokenUsage(1050, 40, 100, 12, 50))

    def test_reads_responses_usage_names(self) -> None:
        usage = read_usage(
            "responses",
            {
                "input_tokens": 10,
                "output_tokens": 4,
                "input_tokens_details": {"cached_tokens": 2, "cache_write_tokens": 3},
                "output_tokens_details": {"reasoning_tokens": 1},
            },
        )
        self.assertEqual(usage, TokenUsage(10, 4, 2, 1, 3))


class TestUsageTotals(unittest.TestCase):
    def test_plus_keeps_optional_fields_only_when_reported(self) -> None:
        first = TokenUsage(100, 20, 10, None)
        second = TokenUsage(50, 5, None, 3)
        self.assertEqual(first.plus(second), TokenUsage(150, 25, 10, 3))

    def test_caption_omits_cached_and_reasoning_when_absent(self) -> None:
        caption_args = {
            "duration_decimals": 1,
            "duration_format": "{value} s",
            "reply_singular": "reply",
            "reply_plural": "replies",
        }
        self.assertEqual(
            format_usage_caption(ReplyStats(usage=TokenUsage(1200, 80)), **caption_args),
            "1,200 in · 80 out",
        )
        self.assertEqual(
            format_usage_caption(
                ReplyStats(usage=TokenUsage(1200, 80, 400, 20), duration_seconds=4.24),
                **caption_args,
            ),
            "1,200 in · 400 cached · 80 out (20 reasoning) · 4.2 s",
        )

    def test_chat_total_adds_duration_and_reply_count(self) -> None:
        first = ReplyStats(
            usage=TokenUsage(100, 20, 10, None, 4),
            duration_seconds=2.0,
            model="gpt-test",
            stop_reason="stop",
        )
        second = ReplyStats(
            usage=TokenUsage(50, 5, None, 3, None),
            duration_seconds=1.5,
            model="gpt-test",
            stop_reason="length",
        )
        total = first.plus(second)
        self.assertEqual(total.usage, TokenUsage(150, 25, 10, 3, 4))
        self.assertEqual(total.duration_seconds, 3.5)
        self.assertEqual(total.reply_count, 2)
        self.assertEqual(total.model, "gpt-test")
        self.assertIsNone(total.stop_reason)
        self.assertAlmostEqual(total.output_tokens_per_second(), 25 / 3.5)

    def test_stop_reason_uses_configured_label(self) -> None:
        self.assertEqual(format_stop_reason("max_tokens", {"max_tokens": "Max. output reached"}), "Max. output reached")
        self.assertEqual(format_stop_reason("custom_stop", {}), "custom_stop")


class TestUsageConfig(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._config = ConfigLoader().load()

    def test_merged_config_has_usage_copy_and_style(self) -> None:
        for style_ref in (
            "app/config/style_default.config.json",
            "app/config/style_light.config.json",
            "app/config/style_scholar.config.json",
        ):
            config = ConfigLoader().load_with_style_override(style_ref)
            usage = config["ui"]["panels"]["detail"]["ai_chat"]["usage"]
            for key in (
                "reply_title",
                "chat_title",
                "chat_prefix",
                "input_label",
                "cached_label",
                "cache_write_label",
                "cache_share_label",
                "output_label",
                "reasoning_label",
                "duration_label",
                "speed_label",
                "stop_reason_label",
                "model_label",
                "replies_label",
                "max_output_label",
                "duration_decimals",
                "speed_decimals",
                "cache_share_decimals",
                "duration_format",
                "speed_format",
                "cache_share_format",
                "reply_singular",
                "reply_plural",
                "stop_reasons",
                "font_family",
                "font_size",
                "text_color",
                "reply_margin",
                "chat_spacing_before",
                "wrap_width",
            ):
                self.assertIn(key, usage, msg=f"{style_ref} missing usage.{key}")
            self.assertEqual(
                config["ui"]["panels"]["detail"]["ai_chat"]["model_combo"]["minimum_width"],
                200,
            )
            self.assertNotIn("timeout", config["ui"]["panels"]["detail"]["ai_chat"])
            self.assertNotIn("width", config["ui"]["panels"]["detail"]["ai_chat"]["tokens"])


if __name__ == "__main__":
    unittest.main()
