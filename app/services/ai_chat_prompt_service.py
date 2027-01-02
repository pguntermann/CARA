"""Build AI chat prompts and a compact analysis table."""

from __future__ import annotations

import json
from typing import Any, Dict, List, Optional, Sequence

from app.services.move_analysis_service import MoveAnalysisService


class AIChatPromptService:
    """Format stable chat context for the AI providers."""

    @staticmethod
    def text(value: Any) -> str:
        """Join a config string or a list of lines into one prompt block."""
        if isinstance(value, str):
            return value
        if isinstance(value, list):
            return "\n".join(str(line) for line in value)
        return ""

    @staticmethod
    def compact_analysis_from_json(raw: Optional[str], table_header: str) -> str:
        """Return a compact table, or an empty string if the stored JSON is unusable."""
        if not raw:
            return ""
        try:
            data = json.loads(raw)
        except (TypeError, ValueError, json.JSONDecodeError):
            return ""
        if not isinstance(data, list):
            return ""
        return AIChatPromptService.compact_analysis(data, table_header)

    @staticmethod
    def compact_analysis(moves: Sequence[Any], table_header: str) -> str:
        """One short line per played move instead of the raw stored JSON."""
        rows = [table_header]
        for move in moves:
            if not isinstance(move, dict):
                continue
            move_number = move.get("move_number", "")
            for side, dots in (("white", "."), ("black", "...")):
                played = str(move.get(f"{side}_move") or "").strip()
                if not played:
                    continue
                rows.append("|".join([
                    f"{move_number}{dots}{played}",
                    str(move.get(f"eval_{side}") or ""),
                    str(move.get(f"cpl_{side}") or ""),
                    str(move.get(f"assess_{side}") or ""),
                    AIChatPromptService._alternatives(move, side),
                ]))
        if len(rows) == 1:
            return ""
        return "\n".join(rows)

    @staticmethod
    def build_system_prompt(
        prompts: Dict[str, Any],
        pgn: str,
        played_moves: Sequence[str],
        analysis: str = "",
    ) -> str:
        """Return the game context that stays the same while the user moves around."""
        parts = [
            AIChatPromptService.text(prompts["system_preamble"]),
            AIChatPromptService.text(prompts["formatting_rules"]),
            AIChatPromptService.text(prompts["context_rules"]),
        ]
        if pgn:
            parts.append(AIChatPromptService.text(prompts["game_intro"]) + "\n" + pgn)
        if played_moves:
            parts.append(
                AIChatPromptService.text(prompts["played_moves_intro"])
                + "\n"
                + ", ".join(played_moves)
            )
        if analysis:
            parts.append(AIChatPromptService.text(prompts["analysis_intro"]) + "\n" + analysis)
        return "\n\n".join(part for part in parts if part)

    @staticmethod
    def _alternatives(move: Dict[str, Any], side: str) -> str:
        best = str(move.get(f"best_{side}") or "").strip()
        second = str(move.get(f"best_{side}_2") or "").strip()
        third = str(move.get(f"best_{side}_3") or "").strip()
        gap_2 = MoveAnalysisService.alternative_distance(
            str(move.get(f"gap_{side}_2") or ""),
            str(move.get(f"cpl_{side}_2") or ""),
        )
        gap_3 = MoveAnalysisService.alternative_distance(
            str(move.get(f"gap_{side}_3") or ""),
            str(move.get(f"cpl_{side}_3") or ""),
        )
        parts: List[str] = []
        if best:
            parts.append(best)
        if second:
            parts.append(f"{second} ({gap_2})" if gap_2 else second)
        if third:
            parts.append(f"{third} ({gap_3})" if gap_3 else third)
        return " ".join(parts)
