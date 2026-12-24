"""Per-game clock figures for Game Summary."""

from __future__ import annotations

import io
from dataclasses import dataclass, replace
from statistics import median
from typing import Any, Dict, List, Mapping, Optional, Tuple

import chess.pgn

from app.services.clock_time_service import format_clock_time, parse_game_clocks_from_game
from app.services.game_summary_service import CriticalMove, GameSummary, format_half_move_notation
from app.utils.time_control_utils import get_base_seconds, parse_simple_increment_time_control


@dataclass(frozen=True)
class SideClockSummary:
    """Clock habits for one side in a single game."""

    median_move_seconds: Optional[float]
    longest_think_seconds: Optional[float]
    remaining_at_end: Optional[float]
    longest_think_ply: Optional[int]
    longest_think_san: str


@dataclass(frozen=True)
class GameSummaryClock:
    """Per-side clock figures for one game."""

    white: SideClockSummary
    black: SideClockSummary


@dataclass(frozen=True)
class MoveClockContext:
    """Clock state for one half-move."""

    ply: int
    think_seconds: Optional[float]
    remaining_before: Optional[float]
    remaining_fraction: Optional[float]


@dataclass(frozen=True)
class RemainingTimeSeries:
    """Remaining clock after each ply, for White and Black."""

    white: Tuple[Tuple[int, float], ...]
    black: Tuple[Tuple[int, float], ...]


def build_game_summary_clock(pgn: str) -> Optional[GameSummaryClock]:
    """Build Game Summary clock data, or None when the PGN has no clock annotations."""
    walked = _walk_game_clocks(pgn)
    if walked is None:
        return None
    white_moves, black_moves, white_remaining, black_remaining, _contexts = walked
    if not white_moves and not black_moves and white_remaining is None and black_remaining is None:
        return None
    return GameSummaryClock(
        white=_side_summary(white_moves, white_remaining),
        black=_side_summary(black_moves, black_remaining),
    )


def build_remaining_time_series(pgn: str) -> Optional[RemainingTimeSeries]:
    """Remaining-clock series for both sides, or None when remaining time is unavailable."""
    if not (pgn or "").strip():
        return None
    game = chess.pgn.read_game(io.StringIO(pgn))
    if game is None:
        return None
    clock_data = parse_game_clocks_from_game(game)
    if not clock_data.shows_remaining():
        return None

    time_control = str(game.headers.get("TimeControl", "") or "")
    start = _starting_remaining(time_control, True, clock_data.has_clk)
    clocks = {item.ply: item for item in clock_data.mainline_moves()}
    if not clocks:
        return None

    white_remaining = start
    black_remaining = start
    white_points: List[Tuple[int, float]] = []
    black_points: List[Tuple[int, float]] = []
    if start is not None:
        white_points.append((0, float(start)))
        black_points.append((0, float(start)))

    last_ply = max(_mainline_ply_count(game), max(clocks))
    for ply in range(1, last_ply + 1):
        clock = clocks.get(ply)
        after = clock.clk_seconds if clock is not None else None
        if ply % 2 == 1:
            if after is not None:
                white_remaining = after
        elif after is not None:
            black_remaining = after
        if white_remaining is not None:
            white_points.append((ply, float(white_remaining)))
        if black_remaining is not None:
            black_points.append((ply, float(black_remaining)))

    if not white_points or not black_points:
        return None
    return RemainingTimeSeries(white=tuple(white_points), black=tuple(black_points))


def move_clock_contexts(pgn: str) -> Dict[int, MoveClockContext]:
    """Clock context for each mainline ply, or an empty map without clock data."""
    walked = _walk_game_clocks(pgn)
    if walked is None:
        return {}
    return walked[4]


def clock_popup_rows(
    ply: int,
    contexts: Mapping[int, MoveClockContext],
    config: Mapping[str, Any],
) -> tuple[tuple[str, str], ...]:
    """Think-time and remaining-clock rows for one half-move hover."""
    context = contexts.get(int(ply))
    if context is None:
        return ()
    labels = config["ui"]["panels"]["detail"]["summary"]["critical_moments"]
    clock_cfg = config["clock_time"]
    rows: list[tuple[str, str]] = []
    if context.think_seconds is not None:
        rows.append(
            (str(labels["clock_tip_think"]), format_clock_time(context.think_seconds, clock_cfg))
        )
    if context.remaining_before is not None:
        rows.append(
            (
                str(labels["clock_tip_remaining"]),
                format_clock_time(context.remaining_before, clock_cfg),
            )
        )
    return tuple(rows)


def critical_time_pressure_mark(move: CriticalMove, config: Mapping[str, Any]) -> str:
    """Configured low-time mark for a worst move, or an empty string."""
    if not move.under_time_pressure:
        return ""
    labels = config["ui"]["panels"]["detail"]["summary"]["critical_moments"]
    return str(labels["time_pressure_mark"])


def annotate_summary_clock(
    summary: GameSummary,
    pgn: str,
    config: Mapping[str, Any],
) -> GameSummary:
    """Add clock popup rows and low-time marks to the summary's critical moves."""
    contexts = move_clock_contexts(pgn)
    if not contexts:
        return summary
    labels = config["ui"]["panels"]["detail"]["summary"]["critical_moments"]
    clock_cfg = config["clock_time"]
    threshold = float(
        config["ui"]["panels"]["detail"]["player_stats"]["clock_stats"]["low_min_remaining_fraction"]
    )
    return replace(
        summary,
        white_top_worst=_annotate_moves(
            summary.white_top_worst, True, contexts, labels, clock_cfg, threshold, True
        ),
        white_top_best=_annotate_moves(
            summary.white_top_best, True, contexts, labels, clock_cfg, threshold, False
        ),
        black_top_worst=_annotate_moves(
            summary.black_top_worst, False, contexts, labels, clock_cfg, threshold, True
        ),
        black_top_best=_annotate_moves(
            summary.black_top_best, False, contexts, labels, clock_cfg, threshold, False
        ),
    )


def _starting_remaining(
    time_control: str,
    shows_remaining: bool,
    has_clk: bool,
) -> Optional[float]:
    if not shows_remaining:
        return None
    simple = parse_simple_increment_time_control(time_control)
    if simple is not None:
        return float(simple.base_seconds)
    if has_clk:
        base = get_base_seconds(time_control)
        if base is not None and base > 0:
            return float(base)
    return None


def _mainline_ply_count(game: chess.pgn.Game) -> int:
    count = 0
    node: chess.pgn.GameNode = game
    while node.variations:
        node = node.variation(0)
        count += 1
    return count


def longest_think_move_label(side: SideClockSummary) -> str:
    """Display notation for the first move that used the longest think."""
    if side.longest_think_ply is None:
        return ""
    ply = int(side.longest_think_ply)
    return format_half_move_notation((ply + 1) // 2, ply % 2 == 1, side.longest_think_san)


def _walk_game_clocks(
    pgn: str,
) -> Optional[
    Tuple[
        List[Tuple[float, int, str]],
        List[Tuple[float, int, str]],
        Optional[float],
        Optional[float],
        Dict[int, MoveClockContext],
    ]
]:
    if not (pgn or "").strip():
        return None
    game = chess.pgn.read_game(io.StringIO(pgn))
    if game is None:
        return None
    clock_data = parse_game_clocks_from_game(game)
    if not clock_data.has_clock_data():
        return None

    time_control = str(game.headers.get("TimeControl", "") or "")
    simple = parse_simple_increment_time_control(time_control)
    increment = float(simple.increment_seconds) if simple is not None else 0.0
    start = _starting_remaining(time_control, clock_data.shows_remaining(), clock_data.has_clk)
    clocks = {item.ply: item for item in clock_data.mainline_moves()}
    if not clocks:
        return None

    white_remaining = start
    black_remaining = start
    white_moves: List[Tuple[float, int, str]] = []
    black_moves: List[Tuple[float, int, str]] = []
    pending: List[Tuple[int, Optional[float], Optional[float]]] = []
    last_ply = max(_mainline_ply_count(game), max(clocks))
    for ply in range(1, last_ply + 1):
        clock = clocks.get(ply)
        is_white = ply % 2 == 1
        before = white_remaining if is_white else black_remaining
        after = clock.clk_seconds if clock is not None else None
        elapsed = clock.emt_seconds if clock is not None else None
        if elapsed is None and before is not None and after is not None:
            derived = float(before) - float(after) + increment
            if derived >= 0:
                elapsed = derived
        if after is not None:
            if is_white:
                white_remaining = after
            else:
                black_remaining = after
        pending.append((ply, elapsed, before))
        if elapsed is not None:
            san = clock.san if clock is not None else ""
            (white_moves if is_white else black_moves).append((float(elapsed), ply, san))

    observed = [before for _ply, _elapsed, before in pending if before is not None]
    reference = float(start) if start is not None else (max(observed) if observed else None)
    contexts: Dict[int, MoveClockContext] = {}
    for ply, elapsed, before in pending:
        fraction = None
        if before is not None and reference is not None and reference > 0:
            fraction = max(0.0, min(1.0, float(before) / float(reference)))
        contexts[ply] = MoveClockContext(
            ply=ply,
            think_seconds=float(elapsed) if elapsed is not None else None,
            remaining_before=float(before) if before is not None else None,
            remaining_fraction=fraction,
        )
    return white_moves, black_moves, white_remaining, black_remaining, contexts


def _annotate_moves(
    moves: List[CriticalMove],
    is_white: bool,
    contexts: Mapping[int, MoveClockContext],
    labels: Mapping[str, Any],
    clock_cfg: Mapping[str, Any],
    threshold: float,
    mark_pressure: bool,
) -> List[CriticalMove]:
    annotated: List[CriticalMove] = []
    for move in moves:
        ply = int(move.move_number) * 2 - (1 if is_white else 0)
        context = contexts.get(ply)
        details = list(move.tip_details)
        pressure = False
        if context is not None:
            if context.think_seconds is not None:
                details.append(
                    (str(labels["clock_tip_think"]), format_clock_time(context.think_seconds, clock_cfg))
                )
            if context.remaining_before is not None:
                details.append(
                    (
                        str(labels["clock_tip_remaining"]),
                        format_clock_time(context.remaining_before, clock_cfg),
                    )
                )
            pressure = (
                mark_pressure
                and context.remaining_fraction is not None
                and context.remaining_fraction < threshold
            )
        annotated.append(
            replace(move, tip_details=tuple(details), under_time_pressure=pressure)
        )
    return annotated


def _side_summary(
    moves: List[Tuple[float, int, str]],
    remaining_at_end: Optional[float],
) -> SideClockSummary:
    elapsed = [seconds for seconds, _ply, _san in moves]
    longest = None
    if moves:
        longest = moves[0]
        for sample in moves[1:]:
            if sample[0] > longest[0]:
                longest = sample
    return SideClockSummary(
        median_move_seconds=float(median(elapsed)) if elapsed else None,
        longest_think_seconds=longest[0] if longest is not None else None,
        remaining_at_end=remaining_at_end,
        longest_think_ply=longest[1] if longest is not None else None,
        longest_think_san=longest[2] if longest is not None else "",
    )
