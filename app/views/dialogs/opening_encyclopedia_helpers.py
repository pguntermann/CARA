"""Shared color and bool helpers for Opening Encyclopedia views."""

from __future__ import annotations

from typing import Any


def _coerce_bool(value: Any, default: bool) -> bool:
    """Parse a persisted bool; unknown values keep ``default``."""
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return bool(value)
    if isinstance(value, str):
        lowered = value.strip().lower()
        if lowered in ("1", "true", "yes", "on"):
            return True
        if lowered in ("0", "false", "no", "off"):
            return False
    return default


def _rgb(value: Any, default: list[int]) -> list[int]:
    if isinstance(value, (list, tuple)) and len(value) >= 3:
        return [int(value[0]), int(value[1]), int(value[2])]
    return list(default)

