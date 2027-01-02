"""OpenAI Responses requests, reply parsing, and custom Chat Completions."""

from __future__ import annotations

import unittest
from unittest.mock import MagicMock, patch

from app.config.config_loader import ConfigLoader
from app.services.ai_model_discovery_service import AIModelDiscoveryService
from app.services.ai_service import AIProvider, AIService


def _ok_response(payload: dict) -> MagicMock:
    mock_response = MagicMock()
    mock_response.status_code = 200
    mock_response.content = b"{}"
    mock_response.json.return_value = payload
    return mock_response


def _error_response(status_code: int, message: str) -> MagicMock:
    mock_response = MagicMock()
    mock_response.status_code = status_code
    mock_response.content = b"{}"
    mock_response.json.return_value = {"error": {"message": message}}
    return mock_response


class TestOpenAIResponsesRequest(unittest.TestCase):
    @patch("app.services.ai_service.requests.post")
    def test_openai_posts_to_responses_with_store_false(self, mock_post: MagicMock) -> None:
        mock_post.return_value = _ok_response({
            "status": "completed",
            "model": "gpt-6.3-astra",
            "output": [{
                "type": "reasoning",
                "content": [],
            }, {
                "type": "message",
                "role": "assistant",
                "content": [{"type": "output_text", "text": "Play e4."}],
            }],
            "usage": {
                "input_tokens": 40,
                "output_tokens": 12,
                "input_tokens_details": {"cached_tokens": 18, "cache_write_tokens": 6},
                "output_tokens_details": {"reasoning_tokens": 4},
            },
        })

        service = AIService({
            "ai": {"api_endpoints": {"openai": {
                "responses": "https://api.openai.com/v1/responses",
            }}}
        })
        result = service.send_message(
            AIProvider.OPENAI,
            "gpt-6.3-astra",
            "test-key",
            [
                {"role": "user", "content": "How is White doing?"},
                {"role": "ai", "content": "White is slightly better."},
                {"role": "user", "content": "What should White play?"},
            ],
            system_prompt="Game moves (PGN):\n1. e4 e5",
            token_limit=1800,
        )

        self.assertTrue(result.success)
        self.assertEqual(result.text, "Play e4.")
        self.assertEqual(result.stop_reason, "stop")
        self.assertEqual(result.model, "gpt-6.3-astra")
        self.assertIsNotNone(result.usage)
        self.assertEqual(result.usage.input_tokens, 40)
        self.assertEqual(result.usage.cached_tokens, 18)
        self.assertEqual(result.usage.cache_write_tokens, 6)
        self.assertEqual(result.usage.reasoning_tokens, 4)
        self.assertEqual(mock_post.call_args.args[0], "https://api.openai.com/v1/responses")
        payload = mock_post.call_args.kwargs["json"]
        self.assertEqual(payload["store"], False)
        self.assertEqual(payload["stream"], False)
        self.assertEqual(payload["max_output_tokens"], 1800)
        self.assertNotIn("temperature", payload)
        self.assertNotIn("messages", payload)
        self.assertEqual(
            payload["input"],
            [
                {"role": "developer", "content": "Game moves (PGN):\n1. e4 e5"},
                {"role": "user", "content": "How is White doing?"},
                {"role": "assistant", "content": "White is slightly better."},
                {"role": "user", "content": "What should White play?"},
            ],
        )

    @patch("app.services.ai_service.requests.post")
    def test_custom_endpoint_keeps_chat_completions(self, mock_post: MagicMock) -> None:
        mock_post.return_value = _ok_response({
            "choices": [{
                "message": {"content": "Local reply"},
                "finish_reason": "stop",
            }],
            "usage": {"prompt_tokens": 9, "completion_tokens": 3},
        })

        service = AIService()
        result = service.send_message(
            AIProvider.CUSTOM,
            "local-model",
            "",
            [{"role": "user", "content": "Hello"}],
            system_prompt="Stay brief.",
            token_limit=200,
            base_url_override="http://localhost:1234/v1",
        )

        self.assertTrue(result.success)
        self.assertEqual(result.text, "Local reply")
        self.assertEqual(
            mock_post.call_args.args[0],
            "http://localhost:1234/v1/chat/completions",
        )
        payload = mock_post.call_args.kwargs["json"]
        self.assertEqual(payload["messages"][0], {"role": "system", "content": "Stay brief."})
        self.assertIn("max_tokens", payload)
        self.assertEqual(payload["stream"], False)
        self.assertNotIn("store", payload)

    @patch("app.services.ai_service.requests.post")
    def test_retries_with_system_role_when_developer_is_rejected(
        self, mock_post: MagicMock
    ) -> None:
        mock_post.side_effect = [
            _error_response(400, "Unsupported value: 'input[0].role' does not support 'developer'."),
            _ok_response({
                "status": "completed",
                "output": [{
                    "type": "message",
                    "content": [{"type": "output_text", "text": "Nf3."}],
                }],
            }),
        ]

        service = AIService()
        result = service.send_message(
            AIProvider.OPENAI,
            "gpt-4o",
            "test-key",
            [{"role": "user", "content": "Move?"}],
            system_prompt="You are a chess coach.",
        )

        self.assertTrue(result.success)
        self.assertEqual(result.text, "Nf3.")
        self.assertEqual(mock_post.call_count, 2)
        self.assertEqual(mock_post.call_args_list[0].kwargs["json"]["input"][0]["role"], "developer")
        self.assertEqual(mock_post.call_args_list[1].kwargs["json"]["input"][0]["role"], "system")


class TestOpenAIResponsesParsing(unittest.TestCase):
    def test_reads_visible_text_and_skips_reasoning(self) -> None:
        data = {
            "output_text": "",
            "output": [
                {"type": "reasoning", "content": []},
                {
                    "type": "message",
                    "content": [
                        {"type": "output_text", "text": "First. "},
                        {"type": "output_text", "text": "Second."},
                    ],
                },
            ],
        }
        self.assertEqual(AIService.responses_message_text(data), "First. Second.")

    def test_maps_completed_and_max_output_stop_reasons(self) -> None:
        self.assertEqual(AIService.responses_stop_reason({"status": "completed"}), "stop")
        self.assertEqual(
            AIService.responses_stop_reason({
                "status": "incomplete",
                "incomplete_details": {"reason": "max_output_tokens"},
            }),
            "length",
        )

    @patch("app.services.ai_service.requests.post")
    def test_empty_incomplete_reply_reports_the_output_limit(
        self, mock_post: MagicMock
    ) -> None:
        mock_post.return_value = _ok_response({
            "status": "incomplete",
            "incomplete_details": {"reason": "max_output_tokens"},
            "output": [{"type": "reasoning", "content": []}],
            "usage": {
                "input_tokens": 50,
                "output_tokens": 2000,
                "output_tokens_details": {"reasoning_tokens": 2000},
            },
        })

        service = AIService()
        result = service.send_message(
            AIProvider.OPENAI,
            "gpt-6.3-astra",
            "test-key",
            [{"role": "user", "content": "Analyze this."}],
            token_limit=2000,
        )

        self.assertFalse(result.success)
        self.assertIn("Increase Max. output in AI Model Settings", result.text)
        self.assertIn("2000 of 2000", result.text)
        self.assertEqual(result.stop_reason, "length")
        self.assertIsNotNone(result.usage)
        self.assertEqual(result.usage.output_tokens, 2000)
        self.assertEqual(result.usage.reasoning_tokens, 2000)

    @patch("app.services.ai_service.requests.post")
    def test_truncated_visible_reply_is_still_returned(self, mock_post: MagicMock) -> None:
        mock_post.return_value = _ok_response({
            "status": "incomplete",
            "incomplete_details": {"reason": "max_output_tokens"},
            "output": [{
                "type": "message",
                "content": [{"type": "output_text", "text": "White should keep the bishop"}],
            }],
            "usage": {"input_tokens": 20, "output_tokens": 80},
        })

        service = AIService()
        result = service.send_message(
            AIProvider.OPENAI,
            "gpt-6.3-astra",
            "test-key",
            [{"role": "user", "content": "Plan?"}],
        )

        self.assertTrue(result.success)
        self.assertEqual(result.text, "White should keep the bishop")
        self.assertEqual(result.stop_reason, "length")


class TestOpenAIModelFilter(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._config = ConfigLoader().load()
        cls._service = AIModelDiscoveryService(cls._config)

    def test_chat_models_blocked_only_by_chat_completions_are_listed(self) -> None:
        for model_id in ("o3", "o1", "o4-mini", "gpt-6.3-astra"):
            self.assertFalse(
                self._service._should_exclude_model(model_id, "openai"),
                msg=model_id,
            )

    def test_non_chat_and_specialized_models_stay_excluded(self) -> None:
        for model_id in (
            "gpt-live-1.2",
            "gpt-6.3-astra-healthcare",
            "o3-pro",
            "o3-deep-research",
            "whisper-1",
            "gpt-image-1",
        ):
            self.assertTrue(
                self._service._should_exclude_model(model_id, "openai"),
                msg=model_id,
            )

    def test_config_exposes_the_responses_endpoint(self) -> None:
        self.assertEqual(
            self._config["ai"]["api_endpoints"]["openai"]["responses"],
            "https://api.openai.com/v1/responses",
        )
        self.assertEqual(
            self._config["ai"]["api_endpoints"]["openai"]["chat"],
            "https://api.openai.com/v1/chat/completions",
        )


if __name__ == "__main__":
    unittest.main()
