"""Parse PGN clock annotations for board widgets and later time analysis."""

from __future__ import annotations

import io
from dataclasses import dataclass
from typing import Any, Iterator, List, Mapping, Optional, Sequence, Tuple

import chess
import chess.pgn

from app.utils.pgn_variation_path import Path, node_at_path
from app.utils.time_control_utils import SimpleTimeControl, parse_simple_increment_time_control


@dataclass(frozen=True)
class MoveClock:
    """Clock values recorded on one half-move."""

    path: Path
    ply: int
    is_white: bool
    san: str
    clk_seconds: Optional[float]
    emt_seconds: Optional[float]


@dataclass(frozen=True)
class ClockSnapshot:
    """Last known clock values for each side at one position."""

    white_clk: Optional[float]
    black_clk: Optional[float]
    white_emt: Optional[float]
    black_emt: Optional[float]
    white_to_move: bool


@dataclass(frozen=True)
class BoardClockDisplay:
    """Clock readings and visibility flags for the board widgets."""

    has_data: bool
    show_clk: bool
    show_emt: bool
    snapshot: Optional[ClockSnapshot]


@dataclass(frozen=True)
class GameClockData:
    """Reusable clock timeline for one parsed game."""

    moves: Tuple[MoveClock, ...]
    has_clk: bool
    has_emt: bool
    can_reconstruct_remaining: bool = False
    can_reconstruct_elapsed: bool = False

    def has_clock_data(self) -> bool:
        """True when the game encodes at least one ``[%clk]`` or ``[%emt]`` value."""
        return self.has_clk or self.has_emt

    def shows_remaining(self) -> bool:
        """True when remaining time is encoded or can be reconstructed."""
        return self.has_clk or self.can_reconstruct_remaining

    def shows_elapsed(self) -> bool:
        """True when elapsed time is encoded or can be reconstructed."""
        return self.has_emt or self.can_reconstruct_elapsed

    def mainline_moves(self) -> Tuple[MoveClock, ...]:
        """Main-line clock samples, in move order."""
        return tuple(move for move in self.moves if all(index == 0 for index in move.path))


def parse_clock_time_seconds(raw: str) -> Optional[float]:
    """Parse a ``H:MM:SS`` / ``M:SS`` clock value. Returns None when invalid."""
    text = (raw or "").strip()
    if not text:
        return None
    parts = text.split(":")
    try:
        if len(parts) == 3:
            hours = int(parts[0])
            minutes = int(parts[1])
            seconds = float(parts[2])
        elif len(parts) == 2:
            hours = 0
            minutes = int(parts[0])
            seconds = float(parts[1])
        elif len(parts) == 1:
            hours = 0
            minutes = 0
            seconds = float(parts[0])
        else:
            return None
    except ValueError:
        return None
    if hours < 0 or minutes < 0 or seconds < 0:
        return None
    return hours * 3600 + minutes * 60 + seconds


def format_clock_time(seconds: Optional[float], format_config: Mapping[str, Any]) -> str:
    """Format seconds with the display rules from ``clock_time`` config."""
    missing = str(format_config["missing_value"])
    if seconds is None:
        return missing
    try:
        value = float(seconds)
    except (TypeError, ValueError):
        return missing
    if value < 0:
        return missing

    seconds_per_minute = int(format_config["seconds_per_minute"])
    seconds_per_hour = int(format_config["seconds_per_hour"])
    fraction_digits = max(0, int(format_config["fraction_digits"]))
    scale = 10 ** fraction_digits
    rounded = round(value * scale) / scale
    whole = int(rounded)
    fraction = rounded - whole

    hours = whole // seconds_per_hour
    minutes = (whole % seconds_per_hour) // seconds_per_minute
    secs = whole % seconds_per_minute
    if hours:
        body = f"{hours}:{minutes:02d}:{secs:02d}"
    else:
        body = f"{minutes}:{secs:02d}"
    if fraction_digits:
        frac_text = f"{fraction:.{fraction_digits}f}"[1:]
        body = f"{body}{frac_text}"
    return body


def parse_game_clocks(pgn_text: str) -> GameClockData:
    """Parse every ``[%clk]`` and ``[%emt]`` annotation in a PGN game."""
    empty = GameClockData(
        moves=(),
        has_clk=False,
        has_emt=False,
        can_reconstruct_remaining=False,
        can_reconstruct_elapsed=False,
    )
    if not (pgn_text or "").strip():
        return empty
    game = chess.pgn.read_game(io.StringIO(pgn_text))
    if game is None:
        return empty
    return parse_game_clocks_from_game(game)


def parse_game_clocks_from_game(game: chess.pgn.Game) -> GameClockData:
    """Parse clock annotations from an already loaded python-chess game."""
    moves: List[MoveClock] = []
    has_clk = False
    has_emt = False
    time_control = _reconstructable_time_control(game)
    start_remaining = float(time_control.base_seconds) if time_control is not None else None
    remaining_at: dict[Path, Tuple[Optional[float], Optional[float]]] = {
        (): (start_remaining, start_remaining)
    }
    for path, node in _iter_move_nodes(game):
        clk = node.clock()
        emt = node.emt()
        if clk is not None:
            has_clk = True
        if emt is not None:
            has_emt = True
        parent_path = path[:-1]
        white_before, black_before = remaining_at.get(parent_path, (None, None))
        mover_is_white = node.board().turn == chess.BLACK
        before = white_before if mover_is_white else black_before
        effective = _effective_remaining(clk, emt, before, time_control)
        elapsed = _effective_elapsed(emt, before, clk, time_control)
        if mover_is_white:
            remaining_at[path] = (effective, black_before)
        else:
            remaining_at[path] = (white_before, effective)
        if clk is None and emt is None:
            continue
        board_after = node.board()
        parent = node.parent
        san = ""
        if parent is not None:
            try:
                san = parent.board().san(node.move)
            except (ValueError, AssertionError):
                san = node.move.uci() if node.move is not None else ""
        moves.append(
            MoveClock(
                path=path,
                ply=len(path),
                is_white=board_after.turn == chess.BLACK,
                san=san,
                clk_seconds=effective if effective is not None else clk,
                emt_seconds=elapsed,
            )
        )
    can_reconstruct = bool(time_control is not None and has_emt)
    can_reconstruct_elapsed = bool(time_control is not None and has_clk)
    return GameClockData(
        moves=tuple(moves),
        has_clk=has_clk,
        has_emt=has_emt,
        can_reconstruct_remaining=can_reconstruct,
        can_reconstruct_elapsed=can_reconstruct_elapsed,
    )


def clock_snapshot_at_path(game: chess.pgn.Game, path: Sequence[int]) -> ClockSnapshot:
    """Return the last known clock values for each side at ``path``."""
    time_control = _reconstructable_time_control(game)
    start_remaining = float(time_control.base_seconds) if time_control is not None else None
    white_clk: Optional[float] = start_remaining
    black_clk: Optional[float] = start_remaining
    white_emt: Optional[float] = None
    black_emt: Optional[float] = None
    node: chess.pgn.GameNode = game
    for index in path:
        child_index = int(index)
        if child_index < 0 or child_index >= len(node.variations):
            break
        node = node.variation(child_index)
        clk = node.clock()
        emt = node.emt()
        mover_is_white = node.board().turn == chess.BLACK
        before = white_clk if mover_is_white else black_clk
        effective = _effective_remaining(clk, emt, before, time_control)
        elapsed = _effective_elapsed(emt, before, clk, time_control)
        if mover_is_white:
            white_clk = effective
            if elapsed is not None:
                white_emt = elapsed
        else:
            black_clk = effective
            if elapsed is not None:
                black_emt = elapsed
    target = node_at_path(game, path)
    board = target.board() if target is not None else game.board()
    return ClockSnapshot(
        white_clk=white_clk,
        black_clk=black_clk,
        white_emt=white_emt,
        black_emt=black_emt,
        white_to_move=board.turn == chess.WHITE,
    )


def clock_snapshot_from_pgn(pgn_text: str, path: Sequence[int]) -> Optional[ClockSnapshot]:
    """Parse ``pgn_text`` and return the clock snapshot at ``path``."""
    if not (pgn_text or "").strip():
        return None
    game = chess.pgn.read_game(io.StringIO(pgn_text))
    if game is None:
        return None
    return clock_snapshot_at_path(game, path)


def board_clock_display_from_game(
    game: Optional[chess.pgn.Game],
    clock_data: Optional[GameClockData],
    path: Sequence[int],
) -> BoardClockDisplay:
    """Select the board clock snapshot and visibility flags for ``path``."""
    has_data = bool(clock_data is not None and clock_data.has_clock_data())
    snapshot = None
    if has_data and game is not None:
        snapshot = clock_snapshot_at_path(game, path)
    return BoardClockDisplay(
        has_data=has_data,
        show_clk=bool(has_data and clock_data is not None and clock_data.shows_remaining()),
        show_emt=bool(has_data and clock_data is not None and clock_data.shows_elapsed()),
        snapshot=snapshot,
    )


class BoardClockCache:
    """Parse an active PGN once and return board clock snapshots as the path changes."""

    def __init__(self) -> None:
        self._pgn = ""
        self._parsed_game: Optional[chess.pgn.Game] = None
        self._clock_data: Optional[GameClockData] = None

    def display_for(self, pgn: str, path: Sequence[int]) -> BoardClockDisplay:
        """Return clock display state for ``pgn`` at ``path``."""
        text = pgn or ""
        if text != self._pgn:
            self._pgn = text
            self._parsed_game = (
                chess.pgn.read_game(io.StringIO(text)) if text.strip() else None
            )
            self._clock_data = (
                parse_game_clocks_from_game(self._parsed_game)
                if self._parsed_game is not None
                else None
            )
        return board_clock_display_from_game(self._parsed_game, self._clock_data, path)


def _starts_from_standard_position(game: chess.pgn.Game) -> bool:
    if str(game.headers.get("SetUp", "")).strip() == "1":
        return False
    fen = str(game.headers.get("FEN", "")).strip()
    if fen and fen != chess.STARTING_FEN:
        return False
    return game.board().fen() == chess.STARTING_FEN


def _reconstructable_time_control(game: chess.pgn.Game) -> Optional[SimpleTimeControl]:
    """Simple sudden-death or increment control, only for a normal starting position."""
    if not _starts_from_standard_position(game):
        return None
    return parse_simple_increment_time_control(str(game.headers.get("TimeControl", "")))


def _effective_remaining(
    encoded_clk: Optional[float],
    emt_seconds: Optional[float],
    remaining_before: Optional[float],
    time_control: Optional[SimpleTimeControl],
) -> Optional[float]:
    """Prefer encoded remaining time; otherwise reconstruct it from elapsed time."""
    if encoded_clk is not None:
        return encoded_clk
    if emt_seconds is None or time_control is None:
        return remaining_before
    if remaining_before is None:
        return None
    remaining = float(remaining_before) - float(emt_seconds) + float(time_control.increment_seconds)
    if remaining < 0:
        return None
    return remaining


def _effective_elapsed(
    encoded_emt: Optional[float],
    remaining_before: Optional[float],
    encoded_clk: Optional[float],
    time_control: Optional[SimpleTimeControl],
) -> Optional[float]:
    """Prefer encoded elapsed time; otherwise reconstruct it from remaining time."""
    if encoded_emt is not None:
        return encoded_emt
    if encoded_clk is None or time_control is None or remaining_before is None:
        return None
    elapsed = (
        float(remaining_before) - float(encoded_clk) + float(time_control.increment_seconds)
    )
    if elapsed < 0:
        return None
    return elapsed


def _iter_move_nodes(game: chess.pgn.Game) -> Iterator[Tuple[Path, chess.pgn.ChildNode]]:
    stack: List[Tuple[chess.pgn.GameNode, Path]] = [(game, ())]
    while stack:
        node, path = stack.pop()
        for index in range(len(node.variations) - 1, -1, -1):
            child = node.variation(index)
            child_path = path + (index,)
            stack.append((child, child_path))
            yield child_path, child
