"""Clock-based player statistics built from parsed PGN clock annotations."""

from __future__ import annotations

import io
from dataclasses import dataclass, replace
from statistics import median
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

import chess.pgn

from app.models.moveslist_model import MoveData
from app.services.clock_time_service import parse_game_clocks_from_game
from app.services.game_summary_service import GameSummaryService, PlayerMoveInfo
from app.utils.time_control_utils import (
    get_base_seconds,
    get_tc_type,
    parse_simple_increment_time_control,
)


PHASE_OPENING = "opening"
PHASE_MIDDLEGAME = "middlegame"
PHASE_ENDGAME = "endgame"
BAND_COMFORTABLE = "comfortable"
BAND_LOW = "low"
BAND_CRITICAL = "critical"


@dataclass(frozen=True)
class ClockMoveSample:
    """One analyzed player move with the clock state before that move."""

    ply: int
    move_number: int
    is_white: bool
    san: str
    assessment: str
    cpl: Optional[float]
    accuracy: Optional[float]
    emt_seconds: Optional[float]
    remaining_before: Optional[float]
    remaining_fraction: Optional[float]
    phase: str


@dataclass(frozen=True)
class GameClockStats:
    """Clock samples for both players in one analyzed game."""

    game_index: int
    player_samples: Tuple[ClockMoveSample, ...]
    opponent_samples: Tuple[ClockMoveSample, ...]
    time_control_type: str
    has_remaining: bool
    has_elapsed: bool


@dataclass
class ClockBandStats:
    """Aggregated quality for one remaining-time band."""

    band_id: str
    label: str
    moves: int
    accuracy: Optional[float]
    average_cpl: Optional[float]
    blunder_rate: Optional[float]
    opponent_accuracy: Optional[float]


@dataclass(frozen=True)
class PressureBlunderRef:
    """A player blunder played with little remaining time."""

    game_index: int
    ply: int
    cpl: float


@dataclass
class AggregatedClockStats:
    """Clock statistics pooled across analyzed games."""

    games_with_clock: int
    games_with_remaining: int
    median_move_seconds: Optional[float]
    fast_move_share: Optional[float]
    long_think_share: Optional[float]
    phase_move_seconds: Dict[str, Optional[float]]
    opponent_phase_move_seconds: Dict[str, Optional[float]]
    pressure_bands: List[ClockBandStats]
    accuracy_by_remaining: List[Tuple[float, float]]
    opponent_accuracy_by_remaining: List[Tuple[float, float]]
    accuracy_by_time_control: List[Tuple[str, float, int]]
    critical_accuracy: Optional[float]
    pressure_blunders: int
    pressure_blunder_refs: List[PressureBlunderRef]


def clock_stats_config(config: Mapping[str, Any]) -> Mapping[str, Any]:
    """Return the Player Stats clock configuration block."""
    return config["ui"]["panels"]["detail"]["player_stats"]["clock_stats"]


def build_game_clock_stats(
    *,
    pgn: str,
    moves: Sequence[MoveData],
    player_is_white: bool,
    config: Mapping[str, Any],
    summary_service: GameSummaryService,
    game_index: int,
    parsed_game: Optional[chess.pgn.Game] = None,
) -> Optional[GameClockStats]:
    """Build per-move clock samples for one analyzed game, or None without clock data."""
    if not moves:
        return None
    game = parsed_game
    if game is None:
        if not (pgn or "").strip():
            return None
        game = chess.pgn.read_game(io.StringIO(pgn))
    if game is None:
        return None
    clock_data = parse_game_clocks_from_game(game)
    if not clock_data.has_clock_data():
        return None

    time_control = str(game.headers.get("TimeControl", "") or "")
    tc_type_cfg = config["ui"]["panels"]["database"]["tc_type"]
    time_control_type = get_tc_type(time_control, tc_type_cfg)
    simple_control = parse_simple_increment_time_control(time_control)
    increment = float(simple_control.increment_seconds) if simple_control is not None else 0.0
    start_remaining = _starting_remaining_seconds(time_control)
    clocks_by_ply = {item.ply: item for item in clock_data.mainline_moves()}
    opening_end, middlegame_end = summary_service._determine_phase_boundaries(list(moves), len(moves))

    last_remaining = {True: start_remaining, False: start_remaining}
    player_samples: List[ClockMoveSample] = []
    opponent_samples: List[ClockMoveSample] = []
    observed_remaining: List[float] = []

    for move in moves:
        if move.white_move:
            ply = move.move_number * 2 - 1
            sample = _sample_for_move(
                move=move,
                is_white=True,
                ply=ply,
                clock=clocks_by_ply.get(ply),
                remaining_before=last_remaining[True],
                increment=increment,
                opening_end=opening_end,
                middlegame_end=middlegame_end,
                summary_service=summary_service,
            )
            (player_samples if player_is_white else opponent_samples).append(sample)
            if sample.remaining_before is not None:
                observed_remaining.append(sample.remaining_before)
            clock = clocks_by_ply.get(ply)
            if clock is not None and clock.clk_seconds is not None:
                last_remaining[True] = clock.clk_seconds
            elif sample.emt_seconds is not None and last_remaining[True] is not None:
                last_remaining[True] = last_remaining[True] - sample.emt_seconds + increment
        if move.black_move:
            ply = move.move_number * 2
            sample = _sample_for_move(
                move=move,
                is_white=False,
                ply=ply,
                clock=clocks_by_ply.get(ply),
                remaining_before=last_remaining[False],
                increment=increment,
                opening_end=opening_end,
                middlegame_end=middlegame_end,
                summary_service=summary_service,
            )
            (player_samples if not player_is_white else opponent_samples).append(sample)
            if sample.remaining_before is not None:
                observed_remaining.append(sample.remaining_before)
            clock = clocks_by_ply.get(ply)
            if clock is not None and clock.clk_seconds is not None:
                last_remaining[False] = clock.clk_seconds
            elif sample.emt_seconds is not None and last_remaining[False] is not None:
                last_remaining[False] = last_remaining[False] - sample.emt_seconds + increment

    reference = float(start_remaining) if start_remaining else (max(observed_remaining) if observed_remaining else None)
    if reference and reference > 0:
        player_samples = [_with_fraction(sample, reference) for sample in player_samples]
        opponent_samples = [_with_fraction(sample, reference) for sample in opponent_samples]

    has_remaining = any(sample.remaining_fraction is not None for sample in player_samples)
    has_elapsed = any(sample.emt_seconds is not None for sample in player_samples)
    if not has_remaining and not has_elapsed:
        return None
    return GameClockStats(
        game_index=game_index,
        player_samples=tuple(player_samples),
        opponent_samples=tuple(opponent_samples),
        time_control_type=time_control_type,
        has_remaining=has_remaining,
        has_elapsed=has_elapsed,
    )


def aggregate_clock_stats(
    games: Sequence[GameClockStats],
    config: Mapping[str, Any],
) -> AggregatedClockStats:
    """Pool per-game clock samples into Player Stats clock sections."""
    if not games:
        return empty_clock_stats()
    cfg = clock_stats_config(config)
    bins = int(cfg["remaining_bins"])
    comfortable_min = float(cfg["comfortable_min_remaining_fraction"])
    low_min = float(cfg["low_min_remaining_fraction"])
    fast_max = float(cfg["fast_move_max_seconds"])
    long_min = float(cfg["long_think_min_seconds"])
    labels = cfg["band_labels"]
    unknown_tc = str(cfg["unknown_time_control_label"])

    player_samples = [sample for game in games for sample in game.player_samples]
    opponent_samples = [sample for game in games for sample in game.opponent_samples]
    elapsed = [sample.emt_seconds for sample in player_samples if sample.emt_seconds is not None]

    bands = [
        _band_stats(BAND_COMFORTABLE, str(labels[BAND_COMFORTABLE]), player_samples, opponent_samples, comfortable_min, None),
        _band_stats(BAND_LOW, str(labels[BAND_LOW]), player_samples, opponent_samples, low_min, comfortable_min),
        _band_stats(BAND_CRITICAL, str(labels[BAND_CRITICAL]), player_samples, opponent_samples, None, low_min),
    ]
    critical = next(band for band in bands if band.band_id == BAND_CRITICAL)
    refs = [
        PressureBlunderRef(game_index=game.game_index, ply=sample.ply, cpl=float(sample.cpl))
        for game in games
        for sample in game.player_samples
        if sample.assessment == "Blunder"
        and sample.cpl is not None
        and sample.remaining_fraction is not None
        and sample.remaining_fraction < low_min
    ]
    refs.sort(key=lambda item: item.cpl, reverse=True)

    return AggregatedClockStats(
        games_with_clock=len(games),
        games_with_remaining=sum(1 for game in games if game.has_remaining),
        median_move_seconds=float(median(elapsed)) if elapsed else None,
        fast_move_share=_share(elapsed, lambda value: value <= fast_max),
        long_think_share=_share(elapsed, lambda value: value >= long_min),
        phase_move_seconds=_phase_average_seconds(player_samples),
        opponent_phase_move_seconds=_phase_average_seconds(opponent_samples),
        pressure_bands=bands,
        accuracy_by_remaining=_accuracy_by_remaining(player_samples, bins),
        opponent_accuracy_by_remaining=_accuracy_by_remaining(opponent_samples, bins),
        accuracy_by_time_control=_accuracy_by_time_control(games, unknown_tc),
        critical_accuracy=critical.accuracy,
        pressure_blunders=len(refs),
        pressure_blunder_refs=refs,
    )


def empty_clock_stats() -> AggregatedClockStats:
    """Clock stats used when no analyzed game has usable clock data."""
    return AggregatedClockStats(
        games_with_clock=0,
        games_with_remaining=0,
        median_move_seconds=None,
        fast_move_share=None,
        long_think_share=None,
        phase_move_seconds={PHASE_OPENING: None, PHASE_MIDDLEGAME: None, PHASE_ENDGAME: None},
        opponent_phase_move_seconds={PHASE_OPENING: None, PHASE_MIDDLEGAME: None, PHASE_ENDGAME: None},
        pressure_bands=[],
        accuracy_by_remaining=[],
        opponent_accuracy_by_remaining=[],
        accuracy_by_time_control=[],
        critical_accuracy=None,
        pressure_blunders=0,
        pressure_blunder_refs=[],
    )


def _starting_remaining_seconds(time_control: str) -> Optional[float]:
    base = get_base_seconds(time_control)
    if base is not None and base > 0:
        return float(base)
    return None


def _sample_for_move(
    *,
    move: MoveData,
    is_white: bool,
    ply: int,
    clock: Any,
    remaining_before: Optional[float],
    increment: float,
    opening_end: int,
    middlegame_end: int,
    summary_service: GameSummaryService,
) -> ClockMoveSample:
    san = move.white_move if is_white else move.black_move
    assessment = str((move.assess_white if is_white else move.assess_black) or "")
    cpl = _parse_cpl(move.cpl_white if is_white else move.cpl_black)
    emt = clock.emt_seconds if clock is not None else None
    remaining_after = clock.clk_seconds if clock is not None else None
    if emt is None and remaining_before is not None and remaining_after is not None:
        derived = float(remaining_before) - float(remaining_after) + float(increment)
        if derived >= 0:
            emt = derived
    return ClockMoveSample(
        ply=ply,
        move_number=move.move_number,
        is_white=is_white,
        san=san,
        assessment=assessment,
        cpl=cpl,
        accuracy=_single_move_accuracy(summary_service, san, assessment, cpl, is_white, move),
        emt_seconds=emt,
        remaining_before=remaining_before,
        remaining_fraction=None,
        phase=_phase_for_move(move.move_number, opening_end, middlegame_end),
    )


def _with_fraction(sample: ClockMoveSample, reference: float) -> ClockMoveSample:
    fraction = None
    if sample.remaining_before is not None and reference > 0:
        fraction = max(0.0, min(1.0, float(sample.remaining_before) / float(reference)))
    return replace(sample, remaining_fraction=fraction)


def _single_move_accuracy(
    summary_service: GameSummaryService,
    san: str,
    assessment: str,
    cpl: Optional[float],
    is_white: bool,
    move: MoveData,
) -> Optional[float]:
    if not assessment or cpl is None:
        return None
    info = PlayerMoveInfo(
        move_san=san,
        assessment=assessment,
        cpl=str(cpl),
        is_top3=bool(move.white_is_top3 if is_white else move.black_is_top3),
    )
    stats = summary_service._calculate_player_statistics(
        [info],
        opening_moves=1,
        middlegame_moves=0,
        endgame_moves=0,
    )
    return float(stats.accuracy)


def _parse_cpl(raw: Any) -> Optional[float]:
    if raw is None or raw == "":
        return None
    try:
        return float(raw)
    except (TypeError, ValueError):
        return None


def _phase_for_move(move_number: int, opening_end: int, middlegame_end: int) -> str:
    if move_number <= opening_end:
        return PHASE_OPENING
    if move_number <= middlegame_end:
        return PHASE_MIDDLEGAME
    return PHASE_ENDGAME


def _band_stats(
    band_id: str,
    label: str,
    player_samples: Sequence[ClockMoveSample],
    opponent_samples: Sequence[ClockMoveSample],
    min_fraction: Optional[float],
    max_fraction: Optional[float],
) -> ClockBandStats:
    player = [sample for sample in player_samples if _in_band(sample.remaining_fraction, min_fraction, max_fraction)]
    opponent = [sample for sample in opponent_samples if _in_band(sample.remaining_fraction, min_fraction, max_fraction)]
    accuracies = [sample.accuracy for sample in player if sample.accuracy is not None]
    opponent_accuracies = [sample.accuracy for sample in opponent if sample.accuracy is not None]
    cpls = [sample.cpl for sample in player if sample.cpl is not None and sample.assessment]
    judged = [sample for sample in player if sample.assessment]
    blunders = [sample for sample in judged if sample.assessment == "Blunder"]
    return ClockBandStats(
        band_id=band_id,
        label=label,
        moves=len(judged),
        accuracy=(sum(accuracies) / len(accuracies)) if accuracies else None,
        average_cpl=(sum(cpls) / len(cpls)) if cpls else None,
        blunder_rate=(100.0 * len(blunders) / len(judged)) if judged else None,
        opponent_accuracy=(sum(opponent_accuracies) / len(opponent_accuracies)) if opponent_accuracies else None,
    )


def _in_band(fraction: Optional[float], min_fraction: Optional[float], max_fraction: Optional[float]) -> bool:
    if fraction is None:
        return False
    if min_fraction is not None and fraction < min_fraction:
        return False
    if max_fraction is not None and fraction >= max_fraction:
        return False
    return True


def _share(values: Sequence[float], predicate) -> Optional[float]:
    if not values:
        return None
    return 100.0 * sum(1 for value in values if predicate(value)) / len(values)


def _phase_average_seconds(samples: Sequence[ClockMoveSample]) -> Dict[str, Optional[float]]:
    grouped: Dict[str, List[float]] = {PHASE_OPENING: [], PHASE_MIDDLEGAME: [], PHASE_ENDGAME: []}
    for sample in samples:
        if sample.emt_seconds is None:
            continue
        grouped[sample.phase].append(sample.emt_seconds)
    return {
        phase: (sum(values) / len(values) if values else None)
        for phase, values in grouped.items()
    }


def _accuracy_by_remaining(samples: Sequence[ClockMoveSample], bins: int) -> List[Tuple[float, float]]:
    buckets: Dict[float, List[float]] = {}
    for sample in samples:
        if sample.remaining_fraction is None or sample.accuracy is None:
            continue
        pct = sample.remaining_fraction * 100.0
        index = min(bins - 1, int(pct / 100.0 * (bins - 1)))
        key = (index * 100.0) / (bins - 1)
        buckets.setdefault(key, []).append(sample.accuracy)
    return [(pct, sum(values) / len(values)) for pct, values in sorted(buckets.items(), reverse=True)]


def _accuracy_by_time_control(
    games: Sequence[GameClockStats],
    unknown_label: str,
) -> List[Tuple[str, float, int]]:
    grouped: Dict[str, List[float]] = {}
    for game in games:
        label = game.time_control_type or unknown_label
        accuracies = [sample.accuracy for sample in game.player_samples if sample.accuracy is not None]
        if not accuracies:
            continue
        grouped.setdefault(label, []).append(sum(accuracies) / len(accuracies))
    rows = [(label, sum(values) / len(values), len(values)) for label, values in grouped.items()]
    rows.sort(key=lambda item: (-item[2], item[0]))
    return rows
