"""Normalize provider token-usage reports for the AI chat."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Optional


@dataclass(frozen=True)
class TokenUsage:
    """Provider-reported token counts for one reply or a chat total."""

    input_tokens: int
    output_tokens: int
    cached_tokens: Optional[int] = None
    reasoning_tokens: Optional[int] = None
    cache_write_tokens: Optional[int] = None

    def plus(self, other: "TokenUsage") -> "TokenUsage":
        """Add another reported usage record into this total."""
        return TokenUsage(
            self.input_tokens + other.input_tokens,
            self.output_tokens + other.output_tokens,
            _add_optional(self.cached_tokens, other.cached_tokens),
            _add_optional(self.reasoning_tokens, other.reasoning_tokens),
            _add_optional(self.cache_write_tokens, other.cache_write_tokens),
        )

    def cache_share_percent(self) -> Optional[float]:
        """Return cached input as a percentage of total input, when both are known."""
        if self.cached_tokens is None or self.input_tokens <= 0:
            return None
        return (self.cached_tokens / self.input_tokens) * 100.0


@dataclass(frozen=True)
class ReplyStats:
    """Usage and request metadata for one reply or a chat total."""

    usage: Optional[TokenUsage] = None
    duration_seconds: Optional[float] = None
    model: Optional[str] = None
    stop_reason: Optional[str] = None
    reply_count: int = 1

    def plus(self, other: "ReplyStats") -> "ReplyStats":
        """Add another reply into this chat total."""
        usage = self.usage
        if other.usage is not None:
            usage = other.usage if usage is None else usage.plus(other.usage)
        model = self.model if self.model and self.model == other.model else None
        return ReplyStats(
            usage=usage,
            duration_seconds=_add_optional_float(self.duration_seconds, other.duration_seconds),
            model=model,
            stop_reason=None,
            reply_count=self.reply_count + other.reply_count,
        )

    def output_tokens_per_second(self) -> Optional[float]:
        """Return output tokens divided by request duration, when both are known."""
        if self.usage is None or self.duration_seconds is None or self.duration_seconds <= 0:
            return None
        return self.usage.output_tokens / self.duration_seconds

    def has_caption(self) -> bool:
        """True when the caption has tokens or a measured duration."""
        return self.usage is not None or self.duration_seconds is not None


@dataclass(frozen=True)
class AIChatResult:
    """One provider reply, including usage when the server reported it."""

    success: bool
    text: str
    usage: Optional[TokenUsage] = None
    duration_seconds: Optional[float] = None
    model: Optional[str] = None
    stop_reason: Optional[str] = None

    def reply_stats(self) -> ReplyStats:
        """Return the display stats for this reply."""
        return ReplyStats(
            usage=self.usage,
            duration_seconds=self.duration_seconds,
            model=self.model,
            stop_reason=self.stop_reason,
            reply_count=1,
        )


def read_usage(api: str, usage: Optional[dict[str, Any]]) -> Optional[TokenUsage]:
    """Return None when the server reports no usable numbers."""
    if not isinstance(usage, dict):
        return None

    def detail(group: str, key: str) -> Optional[int]:
        value = (usage.get(group) or {}).get(key)
        return _as_int(value)

    if api == "anthropic":
        input_tokens = _as_int(usage.get("input_tokens"))
        if input_tokens is None:
            return None
        cached = _as_int(usage.get("cache_read_input_tokens")) or 0
        written = _as_int(usage.get("cache_creation_input_tokens"))
        output_tokens = _as_int(usage.get("output_tokens")) or 0
        thinking = _as_int((usage.get("output_tokens_details") or {}).get("thinking_tokens"))
        written_total = written or 0
        return TokenUsage(
            input_tokens + cached + written_total,
            output_tokens,
            cached,
            thinking,
            written,
        )

    if api == "responses":
        input_name, output_name = "input_tokens", "output_tokens"
    else:
        input_name, output_name = "prompt_tokens", "completion_tokens"
    input_tokens = _as_int(usage.get(input_name))
    if input_tokens is None:
        return None
    return TokenUsage(
        input_tokens,
        _as_int(usage.get(output_name)) or 0,
        detail(f"{input_name}_details", "cached_tokens"),
        detail(f"{output_name}_details", "reasoning_tokens"),
        detail(f"{input_name}_details", "cache_write_tokens"),
    )


def format_token_caption(usage: TokenUsage) -> str:
    """Short token caption for one reply or the chat total."""
    parts = [f"{usage.input_tokens:,} in"]
    if usage.cached_tokens:
        parts.append(f"{usage.cached_tokens:,} cached")
    output = f"{usage.output_tokens:,} out"
    if usage.reasoning_tokens:
        output += f" ({usage.reasoning_tokens:,} reasoning)"
    parts.append(output)
    return " · ".join(parts)


def format_usage_caption(
    stats: ReplyStats,
    *,
    duration_decimals: int,
    duration_format: str,
    reply_singular: str,
    reply_plural: str,
    include_replies: bool = False,
) -> str:
    """Short caption for one reply or the chat total."""
    parts = []
    if stats.usage is not None:
        parts.append(format_token_caption(stats.usage))
    if stats.duration_seconds is not None:
        parts.append(
            duration_format.format(value=f"{stats.duration_seconds:.{duration_decimals}f}")
        )
    if include_replies and stats.reply_count > 0:
        noun = reply_singular if stats.reply_count == 1 else reply_plural
        parts.append(f"{stats.reply_count} {noun}")
    return " · ".join(parts)


def format_stop_reason(stop_reason: Optional[str], labels: dict[str, str]) -> Optional[str]:
    """Return the configured stop-reason label, or the raw value when unknown."""
    if not stop_reason:
        return None
    return labels.get(stop_reason, stop_reason)


def _as_int(value: Any) -> Optional[int]:
    if isinstance(value, bool) or value is None:
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _add_optional(left: Optional[int], right: Optional[int]) -> Optional[int]:
    if left is None and right is None:
        return None
    return (left or 0) + (right or 0)


def _add_optional_float(left: Optional[float], right: Optional[float]) -> Optional[float]:
    if left is None and right is None:
        return None
    return (left or 0.0) + (right or 0.0)
