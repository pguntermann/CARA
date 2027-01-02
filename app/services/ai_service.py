"""Service for interacting with AI models (OpenAI and Anthropic)."""

import json
import time
import requests
import threading
from dataclasses import replace
from datetime import datetime
from typing import Dict, Any, Optional, List, Tuple, Callable
from enum import Enum
from app.services.ai_token_usage import AIChatResult, read_usage
from app.services.logging_service import LoggingService

# Module-level debug callbacks (set from MainWindow)
_debug_outbound_callback: Optional[Callable[[], bool]] = None
_debug_inbound_callback: Optional[Callable[[], bool]] = None

# Thread-safe debug flags (updated from MainWindow)
_debug_outbound_enabled = False
_debug_inbound_enabled = False


def set_debug_callbacks(outbound_callback: Optional[Callable[[], bool]] = None,
                       inbound_callback: Optional[Callable[[], bool]] = None) -> None:
    """Set global debug callbacks for AI communication.
    
    Args:
        outbound_callback: Callback to check if outbound debugging is enabled.
        inbound_callback: Callback to check if inbound debugging is enabled.
    """
    global _debug_outbound_callback, _debug_inbound_callback
    _debug_outbound_callback = outbound_callback
    _debug_inbound_callback = inbound_callback


def set_debug_flags(outbound_enabled: bool = False, inbound_enabled: bool = False) -> None:
    """Set thread-safe debug flags for AI communication.
    
    Args:
        outbound_enabled: True if outbound debugging is enabled.
        inbound_enabled: True if inbound debugging is enabled.
    """
    global _debug_outbound_enabled, _debug_inbound_enabled
    _debug_outbound_enabled = outbound_enabled
    _debug_inbound_enabled = inbound_enabled


class AIProvider(str, Enum):
    """AI provider types."""
    OPENAI = "openai"
    ANTHROPIC = "anthropic"
    CUSTOM = "custom"


class AIService:
    """Service for making API calls to AI providers."""
    
    # Cache for models that require max_completion_tokens instead of max_tokens
    # This is a class-level cache so it persists across all instances
    _models_requiring_max_completion_tokens: set = set()
    
    # Cache for models that don't support temperature parameter (or only support default)
    # This is a class-level cache so it persists across all instances
    _models_not_supporting_temperature: set = set()
    
    def __init__(self, config: Optional[Dict[str, Any]] = None) -> None:
        """Initialize the AI service.
        
        Args:
            config: Configuration dictionary. If None, uses default endpoints.
        """
        self.config = config or {}
        # Load API endpoints from config
        ai_config = self.config.get("ai", {}).get("api_endpoints", {})
        openai_config = ai_config.get("openai", {})
        anthropic_config = ai_config.get("anthropic", {})
        
        # Use config values or fall back to defaults
        self.OPENAI_CHAT_URL = openai_config.get("chat", "https://api.openai.com/v1/chat/completions")
        self.OPENAI_RESPONSES_URL = openai_config.get("responses", "https://api.openai.com/v1/responses")
        self.ANTHROPIC_MESSAGES_URL = anthropic_config.get("messages", "https://api.anthropic.com/v1/messages")
    
    @staticmethod
    def _extract_error_message(response: requests.Response, status_code: int) -> str:
        """Extract a human-readable error message from an API error response."""
        fallback = f"API error: {status_code}"
        try:
            body = response.json() if response.content else None
        except Exception:
            body = None
        if body is None:
            return fallback
        if isinstance(body, dict):
            # OpenAI-style: {"error": {"message": "..."}}
            err = body.get("error")
            if isinstance(err, dict) and err.get("message"):
                return f"API error: {status_code} - {err.get('message')}"
            if isinstance(err, str):
                return f"API error: {status_code} - {err}"
            # Common alternatives: detail, message
            for key in ("detail", "message", "error"):
                val = body.get(key)
                if isinstance(val, str) and val:
                    return f"API error: {status_code} - {val}"
            if isinstance(body.get("detail"), list) and body["detail"]:
                # e.g. FastAPI validation: [{"loc": [...], "msg": "..."}]
                first = body["detail"][0]
                msg = first.get("msg") if isinstance(first, dict) else str(first)
                if msg:
                    return f"API error: {status_code} - {msg}"
        if isinstance(body, str) and body.strip():
            return f"API error: {status_code} - {body[:300]}"
        return fallback

    def _debug_console(self, message: str, direction: str) -> None:
        """Log debug message to console if console debugging is enabled.
        
        Args:
            message: Debug message to log.
            direction: Direction of communication: "SEND" (outbound) or "RECV" (inbound).
        """
        try:
            # Check if console debugging is enabled for this direction
            # Use thread-safe flags first (most reliable), then try callbacks as fallback
            should_log = False
            if direction == "SEND":
                # Check thread-safe flag first
                should_log = _debug_outbound_enabled
                # If flag is False, try callbacks as fallback
                if not should_log and _debug_outbound_callback:
                    try:
                        should_log = _debug_outbound_callback()
                    except Exception:
                        pass
            elif direction == "RECV":
                # Check thread-safe flag first
                should_log = _debug_inbound_enabled
                # If flag is False, try callbacks as fallback
                if not should_log and _debug_inbound_callback:
                    try:
                        should_log = _debug_inbound_callback()
                    except Exception:
                        pass
            
            if should_log:
                # Build message (logging service handles timestamp/thread)
                formatted_message = f"[AI {direction}] {message}"
                
                logging_service = LoggingService.get_instance()
                logging_service.debug(formatted_message)
        except Exception:
            # Silently ignore debug logging errors
            pass
    
    def send_message(
        self,
        provider: str,
        model: str,
        api_key: str,
        messages: List[Dict[str, str]],
        system_prompt: Optional[str] = None,
        token_limit: Optional[int] = None,
        base_url_override: Optional[str] = None,
        timeout_seconds: int = 60
    ) -> AIChatResult:
        """Send a message to an AI provider and get response.
        
        Args:
            provider: Provider name ("openai", "anthropic", or "custom").
            model: Model ID (e.g., "gpt-4", "claude-3-5-sonnet-20241022").
            api_key: API key for the provider (optional for custom endpoints).
            messages: List of message dicts with "role" and "content" keys.
            system_prompt: Optional system prompt (for OpenAI Responses, first developer message; for custom Chat Completions, first system message; for Anthropic, separate).
            base_url_override: For custom provider, the base URL (e.g. http://localhost:1234/v1).
            timeout_seconds: Request timeout in seconds.
            
        Returns:
            AIChatResult with success, reply or error text, usage, duration, model, and stop reason.
        """
        started = time.perf_counter()
        try:
            if provider == AIProvider.OPENAI:
                result = self._send_openai_responses_message(
                    model, api_key, messages, system_prompt, token_limit, timeout_seconds=timeout_seconds
                )
            elif provider == AIProvider.ANTHROPIC:
                result = self._send_anthropic_message(
                    model, api_key, messages, system_prompt, token_limit, timeout_seconds=timeout_seconds
                )
            elif provider == AIProvider.CUSTOM and base_url_override:
                chat_url = base_url_override.rstrip("/") + "/chat/completions"
                result = self._send_openai_message(
                    model, api_key or "", messages, system_prompt, token_limit, chat_url=chat_url, timeout_seconds=timeout_seconds
                )
            else:
                result = AIChatResult(False, f"Unknown or misconfigured provider: {provider}")
        except Exception as e:
            result = AIChatResult(False, str(e))
        if result.model is None and model:
            result = replace(result, model=model)
        return replace(result, duration_seconds=time.perf_counter() - started)
    
    def _send_openai_message(
        self,
        model: str,
        api_key: str,
        messages: List[Dict[str, str]],
        system_prompt: Optional[str] = None,
        token_limit: Optional[int] = None,
        chat_url: Optional[str] = None,
        timeout_seconds: int = 60
    ) -> AIChatResult:
        """Send message to OpenAI API or OpenAI-compatible endpoint.
        
        Args:
            model: Model ID.
            api_key: API key (optional for local endpoints).
            messages: List of message dicts.
            system_prompt: Optional system prompt.
            chat_url: Optional override URL (for custom provider); default is self.OPENAI_CHAT_URL.
            timeout_seconds: Request timeout in seconds.
            
        Returns:
            AIChatResult with success, reply or error text, and usage when reported.
        """
        url = chat_url if chat_url is not None else self.OPENAI_CHAT_URL
        # Prepare messages for OpenAI
        openai_messages = []
        
        # Add system prompt if provided
        if system_prompt:
            openai_messages.append({
                "role": "system",
                "content": system_prompt
            })
        
        # Add conversation messages
        for msg in messages:
            # OpenAI uses "assistant" instead of "ai"
            role = msg["role"]
            if role == "ai":
                role = "assistant"
            openai_messages.append({
                "role": role,
                "content": msg["content"]
            })
        
        # Make API request
        headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json"
        }
        
        # Some newer OpenAI models have different parameter requirements:
        # - Use max_completion_tokens instead of max_tokens
        # - Don't support temperature parameter
        # - For o3 models, need higher token limit to account for reasoning tokens + output tokens
        # Check if we've cached that this model requires max_completion_tokens, or if it's o3/o1
        requires_max_completion = (
            model in self._models_requiring_max_completion_tokens or
            model.startswith("o3-") or 
            model.startswith("o1-")
        )
        
        # Check if model doesn't support temperature (cached or known o3/o1 models)
        no_temperature = (
            model in self._models_not_supporting_temperature or
            model.startswith("o3-") or 
            model.startswith("o1-")
        )
        
        limit = token_limit if token_limit is not None else (4000 if model.startswith("o3-") else 2000)
        
        if requires_max_completion:
            payload = {
                "model": model,
                "messages": openai_messages,
                "max_completion_tokens": limit
            }
        else:
            # Older models use max_tokens
            payload = {
                "model": model,
                "messages": openai_messages,
                "max_tokens": limit
            }
            # Only add temperature if model supports it
            if not no_temperature:
                payload["temperature"] = 0.7
        payload["stream"] = False
        
        # Debug outbound: log request payload (hide API key)
        debug_payload = payload.copy()
        debug_headers = {k: ("Bearer ***" if k == "Authorization" else v) for k, v in headers.items()}
        debug_message = ("POST " + str(url) + "\nHeaders: " + 
                        json.dumps(debug_headers, indent=2) + "\nPayload: " + 
                        json.dumps(debug_payload, indent=2))
        self._debug_console(debug_message, "SEND")
        
        response = requests.post(
            url,
            headers=headers,
            json=payload,
            timeout=timeout_seconds
        )
        
        # Debug inbound: log response
        try:
            response_data = response.json() if response.content else {}
            # Hide sensitive data in debug output
            debug_response = response_data.copy()
            if "choices" in debug_response:
                # Truncate content for readability
                for choice in debug_response.get("choices", []):
                    msg = choice.get("message", {})
                    if "content" in msg and len(msg["content"]) > 200:
                        msg["content"] = msg["content"][:200] + "... (truncated)"
            debug_message = ("Status: " + str(response.status_code) + "\nResponse: " + 
                            json.dumps(debug_response, indent=2))
            self._debug_console(debug_message, "RECV")
        except Exception:
            debug_message = ("Status: " + str(response.status_code) + 
                            "\nResponse: (non-JSON or error)")
            self._debug_console(debug_message, "RECV")
        
        if response.status_code != 200:
            error_message = self._extract_error_message(response, response.status_code)

            # Handle max_tokens error - retry with max_completion_tokens
            if "max_tokens" in error_message and "max_completion_tokens" in error_message.lower():
                # This model requires max_completion_tokens instead of max_tokens
                # Cache this information so we use the correct parameter from the start next time
                self._models_requiring_max_completion_tokens.add(model)
                
                # Retry the request with the correct parameter
                payload_retry = payload.copy()
                if "max_tokens" in payload_retry:
                    del payload_retry["max_tokens"]
                payload_retry["max_completion_tokens"] = limit
                
                # Also remove temperature if present - models requiring max_completion_tokens often don't support temperature
                if "temperature" in payload_retry:
                    del payload_retry["temperature"]
                    # Cache that this model doesn't support temperature
                    self._models_not_supporting_temperature.add(model)
                
                # Debug retry
                debug_payload_retry = payload_retry.copy()
                debug_message_retry = ("POST (RETRY) " + str(url) + "\nPayload: " +
                                      json.dumps(debug_payload_retry, indent=2))
                self._debug_console(debug_message_retry, "SEND")
                
                # Retry request
                response = requests.post(
                    url,
                    headers=headers,
                    json=payload_retry,
                    timeout=timeout_seconds
                )
                
                # Debug retry response
                try:
                    response_data_retry = response.json() if response.content else {}
                    debug_response_retry = response_data_retry.copy()
                    if "choices" in debug_response_retry:
                        for choice in debug_response_retry.get("choices", []):
                            msg = choice.get("message", {})
                            if "content" in msg and len(msg["content"]) > 200:
                                msg["content"] = msg["content"][:200] + "... (truncated)"
                    debug_message_retry = ("Status (RETRY): " + str(response.status_code) + "\nResponse: " + 
                                          json.dumps(debug_response_retry, indent=2))
                    self._debug_console(debug_message_retry, "RECV")
                except Exception:
                    debug_message_retry = ("Status (RETRY): " + str(response.status_code) + 
                                          "\nResponse: (non-JSON or error)")
                    self._debug_console(debug_message_retry, "RECV")
                
                # If retry also failed, return the error
                if response.status_code != 200:
                    return AIChatResult(False, self._extract_error_message(response, response.status_code))
                # Otherwise, continue processing the successful retry response below (fall through to normal processing)
            
            # Handle temperature error - retry without temperature parameter
            # Check for various temperature error patterns
            # Error messages like: "Unsupported value: 'temperature' does not support 0.7..."
            # If error mentions temperature and any unsupported/error keywords, try without temperature
            # Be permissive - if temperature is mentioned in an error, try without it
            elif "temperature" in error_message.lower():
                # This model doesn't support temperature parameter (or only supports default)
                # Cache this information so we don't use temperature from the start next time
                self._models_not_supporting_temperature.add(model)
                
                # Retry the request without temperature parameter
                payload_retry = payload.copy()
                if "temperature" in payload_retry:
                    del payload_retry["temperature"]
                
                # Debug retry
                debug_payload_retry = payload_retry.copy()
                debug_message_retry = ("POST (RETRY) " + str(url) + "\nPayload: " +
                                      json.dumps(debug_payload_retry, indent=2))
                self._debug_console(debug_message_retry, "SEND")
                
                # Retry request
                response = requests.post(
                    url,
                    headers=headers,
                    json=payload_retry,
                    timeout=timeout_seconds
                )
                
                # Debug retry response
                try:
                    response_data_retry = response.json() if response.content else {}
                    debug_response_retry = response_data_retry.copy()
                    if "choices" in debug_response_retry:
                        for choice in debug_response_retry.get("choices", []):
                            msg = choice.get("message", {})
                            if "content" in msg and len(msg["content"]) > 200:
                                msg["content"] = msg["content"][:200] + "... (truncated)"
                    debug_message_retry = ("Status (RETRY): " + str(response.status_code) + "\nResponse: " + 
                                          json.dumps(debug_response_retry, indent=2))
                    self._debug_console(debug_message_retry, "RECV")
                except Exception:
                    debug_message_retry = ("Status (RETRY): " + str(response.status_code) + 
                                          "\nResponse: (non-JSON or error)")
                    self._debug_console(debug_message_retry, "RECV")
                
                # If retry also failed, return the error
                if response.status_code != 200:
                    return AIChatResult(False, self._extract_error_message(response, response.status_code))
                # Otherwise, continue processing the successful retry response below (fall through to normal processing)
            
            # Provide helpful error messages for other common issues
            elif "not supported in the v1/chat/completions" in error_message or "not in v1/chat/completions" in error_message:
                if "o3-" in model:
                    return AIChatResult(False, (
                        f"Model {model} requires the v1/responses endpoint, which is not currently supported. "
                        "Please select a different model (e.g., gpt-4, gpt-3.5-turbo, or o1 models)."
                    ))
                else:
                    return AIChatResult(False, (
                        f"Model {model} is not compatible with the chat completions endpoint. "
                        "This model may require a different API endpoint. Please select a different model."
                    ))
            else:
                # Other errors - return the error message
                return AIChatResult(False, error_message)
        
        try:
            data = response.json()
            if not isinstance(data, dict):
                return AIChatResult(False, (
                    f"Unexpected API response format (expected JSON object, got {type(data).__name__}). "
                    "The server may have returned an error or non-standard response."
                ))

            usage = read_usage("chat", data.get("usage"))
            # Extract content from response
            # Structure: {"choices": [{"message": {"content": "..."}}]}
            choices = data.get("choices", [])
            if not choices:
                # Log the full response for debugging
                return self._chat_result(False, f"Empty choices in API response: {data}", usage, data, model)
            
            choice = choices[0]
            message = choice.get("message", {})
            content = message.get("content", "")
            finish_reason = choice.get("finish_reason", "")
            
            # Truncated / thinking-only empty reply (OpenAI and local OpenAI-compatible APIs)
            if finish_reason == "length" and not content:
                completion_tokens = usage.output_tokens if usage is not None else None
                reasoning_tokens = usage.reasoning_tokens if usage is not None else None
                return self._chat_result(False, self.output_token_limit_message(
                    output_tokens=completion_tokens,
                    reasoning_tokens=reasoning_tokens,
                ), usage, data, model, finish_reason)
            
            if not content:
                # Log the full response for debugging
                return self._chat_result(
                    False,
                    f"Empty content in API response. Finish reason: {finish_reason}. Full response: {data}",
                    usage,
                    data,
                    model,
                    finish_reason,
                )
            
            return self._chat_result(True, content, usage, data, model, finish_reason)
        except Exception as e:
            return AIChatResult(False, f"Error parsing API response: {str(e)}")

    def _send_openai_responses_message(
        self,
        model: str,
        api_key: str,
        messages: List[Dict[str, str]],
        system_prompt: Optional[str] = None,
        token_limit: Optional[int] = None,
        timeout_seconds: int = 60
    ) -> AIChatResult:
        """Send a message to the OpenAI Responses API.

        Args:
            model: Model ID.
            api_key: OpenAI API key.
            messages: List of message dicts.
            system_prompt: Optional standing instructions, sent as the first developer message.
            token_limit: Optional max output tokens (defaults to 2000).
            timeout_seconds: Request timeout in seconds.

        Returns:
            AIChatResult with success, reply or error text, and usage when reported.
        """
        url = self.OPENAI_RESPONSES_URL
        headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json"
        }
        limit = token_limit if token_limit is not None else 2000
        instruction_role = "developer"
        payload = self._openai_responses_payload(
            model, messages, system_prompt, limit, instruction_role
        )
        response = self._post_openai_responses(url, headers, payload, timeout_seconds)

        if response.status_code != 200:
            error_message = self._extract_error_message(response, response.status_code)
            if system_prompt and self._responses_role_unsupported(error_message, instruction_role):
                instruction_role = "system"
                payload = self._openai_responses_payload(
                    model, messages, system_prompt, limit, instruction_role
                )
                response = self._post_openai_responses(
                    url, headers, payload, timeout_seconds, retry=True
                )
                if response.status_code != 200:
                    return AIChatResult(False, self._extract_error_message(response, response.status_code))
            else:
                return AIChatResult(False, error_message)

        try:
            data = response.json()
            if not isinstance(data, dict):
                return AIChatResult(False, (
                    f"Unexpected API response format (expected JSON object, got {type(data).__name__}). "
                    "The server may have returned an error or non-standard response."
                ))
            return self._parse_openai_responses_result(data, model)
        except Exception as e:
            return AIChatResult(False, f"Error parsing API response: {str(e)}")

    def _openai_responses_payload(
        self,
        model: str,
        messages: List[Dict[str, str]],
        system_prompt: Optional[str],
        token_limit: int,
        instruction_role: str,
    ) -> Dict[str, Any]:
        """Build a Responses request that keeps standing instructions at the start."""
        input_items: List[Dict[str, str]] = []
        if system_prompt:
            input_items.append({
                "role": instruction_role,
                "content": system_prompt
            })
        for msg in messages:
            role = msg["role"]
            if role == "ai":
                role = "assistant"
            input_items.append({
                "role": role,
                "content": msg["content"]
            })
        return {
            "model": model,
            "input": input_items,
            "max_output_tokens": token_limit,
            "store": False,
            "stream": False,
        }

    def _post_openai_responses(
        self,
        url: str,
        headers: Dict[str, str],
        payload: Dict[str, Any],
        timeout_seconds: int,
        retry: bool = False,
    ) -> requests.Response:
        """POST one Responses request and write the configured debug logs."""
        debug_headers = {k: ("Bearer ***" if k == "Authorization" else v) for k, v in headers.items()}
        retry_label = " (RETRY)" if retry else ""
        debug_message = (
            "POST" + retry_label + " " + str(url) + "\nHeaders: " +
            json.dumps(debug_headers, indent=2) + "\nPayload: " +
            json.dumps(payload, indent=2)
        )
        self._debug_console(debug_message, "SEND")

        response = requests.post(
            url,
            headers=headers,
            json=payload,
            timeout=timeout_seconds
        )

        try:
            response_data = response.json() if response.content else {}
            debug_response = self._responses_debug_body(response_data)
            debug_message = (
                "Status" + retry_label + ": " + str(response.status_code) + "\nResponse: " +
                json.dumps(debug_response, indent=2)
            )
            self._debug_console(debug_message, "RECV")
        except Exception:
            debug_message = (
                "Status" + retry_label + ": " + str(response.status_code) +
                "\nResponse: (non-JSON or error)"
            )
            self._debug_console(debug_message, "RECV")
        return response

    def _parse_openai_responses_result(self, data: Dict[str, Any], model: str) -> AIChatResult:
        """Turn one Responses payload into a chat result."""
        usage = read_usage("responses", data.get("usage"))
        status = str(data.get("status") or "").strip()
        stop_reason = self.responses_stop_reason(data)
        content = self.responses_message_text(data)

        if status == "failed":
            error = data.get("error")
            if isinstance(error, dict) and error.get("message"):
                message = str(error.get("message"))
            elif isinstance(error, str) and error.strip():
                message = error.strip()
            else:
                message = "The OpenAI Responses request failed."
            return self._chat_result(False, message, usage, data, model, stop_reason)

        if not content:
            if stop_reason == "length":
                output_tokens = usage.output_tokens if usage is not None else None
                reasoning_tokens = usage.reasoning_tokens if usage is not None else None
                return self._chat_result(False, self.output_token_limit_message(
                    output_tokens=output_tokens,
                    reasoning_tokens=reasoning_tokens,
                ), usage, data, model, stop_reason)
            if stop_reason == "content_filter":
                return self._chat_result(
                    False,
                    "The model filtered the reply before producing text.",
                    usage,
                    data,
                    model,
                    stop_reason,
                )
            return self._chat_result(
                False,
                f"Empty content in API response. Status: {status or 'unknown'}.",
                usage,
                data,
                model,
                stop_reason,
            )

        return self._chat_result(True, content, usage, data, model, stop_reason)

    @staticmethod
    def _responses_role_unsupported(error_message: str, role: str) -> bool:
        """True when the model rejected the standing-instruction role."""
        lowered = error_message.lower()
        return role in lowered and ("role" in lowered or "unsupported" in lowered)

    @staticmethod
    def _responses_debug_body(response_data: Any) -> Any:
        """Copy a Responses payload and truncate long visible text for debug logs."""
        if not isinstance(response_data, dict):
            return response_data
        debug_response = dict(response_data)
        output_text = debug_response.get("output_text")
        if isinstance(output_text, str) and len(output_text) > 200:
            debug_response["output_text"] = output_text[:200] + "... (truncated)"
        output_items = debug_response.get("output")
        if isinstance(output_items, list):
            truncated_items = []
            for item in output_items:
                if not isinstance(item, dict):
                    truncated_items.append(item)
                    continue
                item_copy = dict(item)
                content = item_copy.get("content")
                if isinstance(content, list):
                    truncated_content = []
                    for block in content:
                        if isinstance(block, dict) and isinstance(block.get("text"), str) and len(block["text"]) > 200:
                            block_copy = dict(block)
                            block_copy["text"] = block["text"][:200] + "... (truncated)"
                            truncated_content.append(block_copy)
                        else:
                            truncated_content.append(block)
                    item_copy["content"] = truncated_content
                truncated_items.append(item_copy)
            debug_response["output"] = truncated_items
        return debug_response

    @staticmethod
    def responses_message_text(data: Dict[str, Any]) -> str:
        """Visible reply text from a Responses payload, skipping reasoning items."""
        top_level = data.get("output_text")
        if isinstance(top_level, str) and top_level.strip():
            return top_level.strip()

        parts: List[str] = []
        refusals: List[str] = []
        for item in data.get("output") or []:
            if not isinstance(item, dict) or item.get("type") != "message":
                continue
            for block in item.get("content") or []:
                if not isinstance(block, dict):
                    continue
                block_type = block.get("type")
                if block_type == "output_text" and block.get("text"):
                    parts.append(str(block.get("text")))
                elif block_type == "refusal" and block.get("refusal"):
                    refusals.append(str(block.get("refusal")))
        text = "".join(parts).strip()
        if text:
            return text
        return "".join(refusals).strip()

    @staticmethod
    def responses_stop_reason(data: Dict[str, Any]) -> Optional[str]:
        """Map Responses status fields onto the chat stop-reason labels."""
        status = str(data.get("status") or "").strip()
        details = data.get("incomplete_details")
        reason = ""
        if isinstance(details, dict):
            reason = str(details.get("reason") or "").strip()
        if status == "completed":
            return "stop"
        if status == "incomplete":
            if reason == "max_output_tokens":
                return "length"
            if reason:
                return reason
            return "incomplete"
        return status or None
    
    def _send_anthropic_message(
        self,
        model: str,
        api_key: str,
        messages: List[Dict[str, str]],
        system_prompt: Optional[str] = None,
        token_limit: Optional[int] = None,
        timeout_seconds: int = 60
    ) -> AIChatResult:
        """Send message to Anthropic API.
        
        Args:
            model: Model ID.
            api_key: Anthropic API key.
            messages: List of message dicts.
            system_prompt: Optional system prompt.
            token_limit: Optional max output tokens (defaults to 2000).
            timeout_seconds: Request timeout in seconds.
            
        Returns:
            AIChatResult with success, reply or error text, and usage when reported.
        """
        # Prepare messages for Anthropic
        anthropic_messages = []
        
        for msg in messages:
            # Anthropic uses "assistant" instead of "ai"
            role = msg["role"]
            if role == "ai":
                role = "assistant"
            anthropic_messages.append({
                "role": role,
                "content": msg["content"]
            })
        
        # Make API request
        headers = {
            "x-api-key": api_key,
            "anthropic-version": "2023-06-01",
            "Content-Type": "application/json"
        }
        
        limit = token_limit if token_limit is not None else 2000
        if anthropic_messages:
            last_message = anthropic_messages[-1]
            last_message["content"] = self._anthropic_cached_text_block(str(last_message["content"]))
        payload = {
            "model": model,
            "max_tokens": limit,
            "messages": anthropic_messages,
            "stream": False,
        }
        
        if system_prompt:
            payload["system"] = self._anthropic_cached_text_block(system_prompt)
        
        # Debug outbound: log request payload (hide API key)
        debug_payload = payload.copy()
        debug_headers = {k: ("***" if k == "x-api-key" else v) for k, v in headers.items()}
        debug_message = ("POST " + str(self.ANTHROPIC_MESSAGES_URL) + "\nHeaders: " + 
                        json.dumps(debug_headers, indent=2) + "\nPayload: " + 
                        json.dumps(debug_payload, indent=2))
        self._debug_console(debug_message, "SEND")
        
        response = requests.post(
            self.ANTHROPIC_MESSAGES_URL,
            headers=headers,
            json=payload,
            timeout=timeout_seconds
        )
        
        # Debug inbound: log response
        try:
            response_data = response.json() if response.content else {}
            # Hide sensitive data and truncate content for readability
            debug_response = response_data.copy()
            if "content" in debug_response:
                content_list = debug_response.get("content", [])
                for item in content_list:
                    if isinstance(item, dict) and "text" in item and len(item["text"]) > 200:
                        item["text"] = item["text"][:200] + "... (truncated)"
            debug_message = ("Status: " + str(response.status_code) + "\nResponse: " + 
                            json.dumps(debug_response, indent=2))
            self._debug_console(debug_message, "RECV")
        except Exception:
            debug_message = ("Status: " + str(response.status_code) + 
                            "\nResponse: (non-JSON or error)")
            self._debug_console(debug_message, "RECV")
        
        if response.status_code != 200:
            error_data = response.json() if response.content else {}
            error_message = error_data.get("error", {}).get("message", f"API error: {response.status_code}")
            return AIChatResult(False, error_message)
        
        data = response.json()
        content = self.anthropic_message_text(data)
        usage = read_usage("anthropic", data.get("usage"))
        stop_reason = data.get("stop_reason", "")
        
        if not content:
            if stop_reason == "max_tokens":
                output_tokens = usage.output_tokens if usage is not None else None
                return self._chat_result(False, self.output_token_limit_message(
                    output_tokens=output_tokens,
                ), usage, data, model, stop_reason)
            return self._chat_result(False, "Empty response from API", usage, data, model, stop_reason)
        
        return self._chat_result(True, content, usage, data, model, stop_reason)

    @staticmethod
    def _chat_result(
        success: bool,
        text: str,
        usage,
        data: Optional[Dict[str, Any]],
        requested_model: str,
        stop_reason: Optional[str] = None,
    ) -> AIChatResult:
        """Attach the response model and stop reason to one provider result."""
        response_model = None
        if isinstance(data, dict):
            raw_model = data.get("model")
            if isinstance(raw_model, str) and raw_model.strip():
                response_model = raw_model.strip()
        reason = str(stop_reason).strip() if stop_reason else None
        return AIChatResult(
            success,
            text,
            usage,
            model=response_model or requested_model,
            stop_reason=reason or None,
        )

    @staticmethod
    def output_token_limit_message(
        output_tokens: Optional[int] = None,
        reasoning_tokens: Optional[int] = None,
    ) -> str:
        """User-facing message when the model hit max output tokens with no visible reply."""
        detail = ""
        if output_tokens is not None and reasoning_tokens is not None and reasoning_tokens > 0:
            detail = (
                f" Thinking/reasoning used {reasoning_tokens} of {output_tokens} output tokens."
            )
        elif output_tokens is not None:
            detail = f" The response used all {output_tokens} output tokens."
        return (
            "The model reached its output token limit before producing a reply"
            f" (thinking/reasoning may have used the full budget).{detail}"
            " Increase Max. output in AI Model Settings, or choose a different model."
        )

    @staticmethod
    def _anthropic_cached_text_block(text: str) -> List[Dict[str, Any]]:
        """Return one Anthropic text block marked for prompt caching."""
        return [{
            "type": "text",
            "text": text,
            "cache_control": {"type": "ephemeral"},
        }]

    @staticmethod
    def anthropic_message_text(data: Dict[str, Any]) -> str:
        """Visible reply text, skipping thinking blocks that precede it on newer models."""
        parts = [
            block.get("text", "")
            for block in data.get("content", [])
            if isinstance(block, dict) and block.get("type") == "text"
        ]
        return "".join(parts).strip()
    
    @staticmethod
    def parse_model_string(model_string: str) -> Tuple[str, str]:
        """Parse a model string with provider prefix.
        
        Args:
            model_string: Model string like "OpenAI: gpt-4" or "Anthropic: claude-3-5-sonnet".
            
        Returns:
            Tuple of (provider: str, model: str).
        """
        if ":" in model_string:
            parts = model_string.split(":", 1)
            provider_name = parts[0].strip().lower()
            model = parts[1].strip()
            
            if provider_name == "openai":
                return AIProvider.OPENAI, model
            elif provider_name == "anthropic":
                return AIProvider.ANTHROPIC, model
            elif provider_name == "custom":
                return AIProvider.CUSTOM, model
        
        # Default to OpenAI if no prefix
        return AIProvider.OPENAI, model_string

