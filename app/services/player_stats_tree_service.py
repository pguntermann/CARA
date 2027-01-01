"""Player Stats opening-tree, endgame-filter, and significant-move construction."""

from __future__ import annotations

from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple, TYPE_CHECKING

from app.services.player_name_match import player_is_white

if TYPE_CHECKING:
    from app.models.database_model import GameData
    from app.models.moveslist_model import MoveData

MovesLoader = Callable[[int, Any], Optional[Sequence[Any]]]
OpeningLookup = Callable[[str], Tuple[str, str]]

_STARTING_FEN = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1"


def _starting_fen() -> str:
    try:
        import chess

        return chess.STARTING_FEN
    except Exception:
        return _STARTING_FEN


def _empty_tree() -> Dict[str, Any]:
    return {
        "games": 0,
        "white_games": 0,
        "black_games": 0,
        "children": {},
    }


def _new_tree_child() -> Dict[str, Any]:
    return {
        "games": 0,
        "white_games": 0,
        "black_games": 0,
        "game_accuracy_sum": 0.0,
        "game_accuracy_count": 0,
        "opening_accuracy_sum": 0.0,
        "opening_accuracy_count": 0,
        "children": {},
    }


def build_opening_tree(
    *,
    player: Optional[str],
    name_is_regex: bool,
    analyzed_games: Sequence[Any],
    summaries: Sequence[Any],
    moves_for_index: MovesLoader,
    opening_lookup: Optional[OpeningLookup] = None,
    max_depth: int = 12,
    min_games: int = 1,
) -> Dict[str, Any]:
    """Build an opening move tree from analyzed games for the current player."""
    tree = _empty_tree()
    if not player:
        return tree
    if not analyzed_games or not summaries or len(analyzed_games) != len(summaries):
        return tree

    for gi, (game, summary) in enumerate(zip(analyzed_games, summaries)):
        if not getattr(game, "analyzed", False):
            continue
        moves = moves_for_index(gi, game)
        if not moves:
            continue

        is_white_game = player_is_white(
            game.white, game.black, player, name_is_regex=name_is_regex
        )
        if is_white_game:
            player_stats = getattr(summary, "white_stats", None)
            phase_stats = getattr(summary, "white_opening", None)
        else:
            player_stats = getattr(summary, "black_stats", None)
            phase_stats = getattr(summary, "black_opening", None)

        game_accuracy = (
            player_stats.accuracy
            if player_stats is not None and getattr(player_stats, "accuracy", None) is not None
            else 0.0
        )
        opening_phase_accuracy = (
            phase_stats.accuracy
            if phase_stats is not None and getattr(phase_stats, "accuracy", None) is not None
            else 0.0
        )

        node = tree
        ply_count = 0
        for move in moves:
            if ply_count >= max_depth:
                break

            if move.white_move:
                ply_count += 1
                if ply_count > max_depth:
                    break
                node = _add_tree_ply(
                    node,
                    san=move.white_move,
                    is_white_game=is_white_game,
                    game_accuracy=float(game_accuracy),
                    opening_phase_accuracy=float(opening_phase_accuracy),
                    fen_after=getattr(move, "fen_white", "") or "",
                    opening_lookup=opening_lookup,
                )

            if move.black_move and ply_count < max_depth:
                ply_count += 1
                if ply_count > max_depth:
                    break
                node = _add_tree_ply(
                    node,
                    san=move.black_move,
                    is_white_game=is_white_game,
                    game_accuracy=float(game_accuracy),
                    opening_phase_accuracy=float(opening_phase_accuracy),
                    fen_after=getattr(move, "fen_black", "") or "",
                    opening_lookup=opening_lookup,
                )

        tree["games"] += 1
        if is_white_game:
            tree["white_games"] += 1
        else:
            tree["black_games"] += 1

    if min_games > 1:
        _prune_tree(tree, min_games)
    return tree


def _add_tree_ply(
    node: Dict[str, Any],
    *,
    san: str,
    is_white_game: bool,
    game_accuracy: float,
    opening_phase_accuracy: float,
    fen_after: str,
    opening_lookup: Optional[OpeningLookup],
) -> Dict[str, Any]:
    children = node.setdefault("children", {})
    child = children.setdefault(san, _new_tree_child())
    child["games"] += 1
    if is_white_game:
        child["white_games"] += 1
    else:
        child["black_games"] += 1
    child["game_accuracy_sum"] += game_accuracy
    child["game_accuracy_count"] += 1
    child["opening_accuracy_sum"] += opening_phase_accuracy
    child["opening_accuracy_count"] += 1

    if fen_after and "eco" not in child and opening_lookup is not None:
        eco, name = opening_lookup(fen_after)
        if eco or name:
            if eco:
                child["eco"] = eco
            if name:
                child["opening_name"] = name
    return child


def _prune_tree(node: Dict[str, Any], min_games: int) -> None:
    children = node.get("children", {})
    to_delete = []
    for san, child in children.items():
        if child.get("games", 0) < min_games:
            to_delete.append(san)
        else:
            _prune_tree(child, min_games)
    for san in to_delete:
        del children[san]


def games_for_opening_path(
    *,
    player: Optional[str],
    analyzed_games: Sequence[Any],
    moves_for_index: MovesLoader,
    san_path: Sequence[str],
    max_depth: int = 12,
) -> List[Tuple[Any, int]]:
    """Return games and ref_ply that follow ``san_path`` from the start."""
    matches: List[Tuple[Any, int]] = []
    if not san_path or not player or not analyzed_games:
        return matches

    max_plies = min(max_depth, len(san_path))
    for gi, game in enumerate(analyzed_games):
        if not getattr(game, "analyzed", False):
            continue
        moves = moves_for_index(gi, game)
        if not moves:
            continue

        path_idx = 0
        ply_count = 0
        matched = True
        for move in moves:
            if ply_count >= max_plies:
                break
            if move.white_move:
                if path_idx >= len(san_path):
                    break
                ply_count += 1
                if ply_count > max_plies:
                    break
                if move.white_move != san_path[path_idx]:
                    matched = False
                    break
                path_idx += 1
            if move.black_move and ply_count < max_plies:
                if path_idx >= len(san_path):
                    break
                ply_count += 1
                if ply_count > max_plies:
                    break
                if move.black_move != san_path[path_idx]:
                    matched = False
                    break
                path_idx += 1

        if matched and path_idx == len(san_path):
            ref_ply = int(ply_count) if ply_count > 0 else 0
            matches.append((game, ref_ply))
    return matches


def games_for_endgame_filter(
    *,
    analyzed_games: Sequence[Any],
    summaries: Sequence[Any],
    raw_type: Optional[str] = None,
    group_key: Optional[str] = None,
) -> List[Tuple[Any, int]]:
    """Return games and ref_ply matching an endgame type or group."""
    matches: List[Tuple[Any, int]] = []
    if not analyzed_games or not summaries or len(analyzed_games) != len(summaries):
        return matches
    if (raw_type is None) == (group_key is None):
        return matches

    for game, summary in zip(analyzed_games, summaries):
        if raw_type is not None:
            if getattr(summary, "endgame_type", None) != raw_type:
                continue
        elif getattr(summary, "endgame_type_group", None) != group_key:
            continue
        middlegame_end = getattr(summary, "middlegame_end", 0) or 0
        ref_ply = middlegame_end * 2 if middlegame_end > 0 else 0
        matches.append((game, ref_ply))
    return matches


def top_moves_by_assessment(
    *,
    player: Optional[str],
    name_is_regex: bool,
    analyzed_games: Sequence[Any],
    moves_for_index: MovesLoader,
    assessment_match: str,
    match_startswith: bool,
    max_moves: int,
    sort_cpl_ascending: bool,
) -> List[Tuple[Any, int]]:
    """Return top assessed moves as ``(game, ply)`` pairs."""
    if not player or max_moves <= 0 or not analyzed_games:
        return []

    records: List[Tuple[float, Any, int]] = []
    for gi, game in enumerate(analyzed_games):
        if not getattr(game, "analyzed", False):
            continue
        is_white_game = player_is_white(
            game.white, game.black, player, name_is_regex=name_is_regex
        )
        moves = moves_for_index(gi, game)
        if not moves:
            continue

        if is_white_game:
            cpl_field, assess_field, move_field = "cpl_white", "assess_white", "white_move"
        else:
            cpl_field, assess_field, move_field = "cpl_black", "assess_black", "black_move"

        for move in moves:
            move_str = getattr(move, move_field, "")
            if not move_str:
                continue
            assessment = getattr(move, assess_field, "") or ""
            if match_startswith:
                if not assessment.startswith(assessment_match):
                    continue
            elif assessment != assessment_match:
                continue
            cpl_str = getattr(move, cpl_field, "")
            if not cpl_str:
                continue
            try:
                cpl = float(cpl_str)
            except (ValueError, TypeError):
                continue
            if is_white_game:
                ply_index = move.move_number * 2 - 1
            else:
                ply_index = move.move_number * 2
            records.append((cpl, game, ply_index))

    if not records:
        return []
    records.sort(key=lambda item: item[0], reverse=not sort_cpl_ascending)
    return [(game, ply_index) for _cpl, game, ply_index in records[:max_moves]]


def significant_move_report_rows(
    *,
    player: Optional[str],
    name_is_regex: bool,
    analyzed_games: Sequence[Any],
    moves_for_index: MovesLoader,
    assessment_match: str,
    match_startswith: bool,
    max_moves: int,
    sort_cpl_ascending: bool,
) -> List[Dict[str, Any]]:
    """Build PDF rows for top moves of one assessment type."""
    if not player or max_moves <= 0 or not analyzed_games:
        return []

    starting_fen = _starting_fen()
    records: List[Tuple[float, Any, int, str, bool, str, str]] = []

    for gi, game in enumerate(analyzed_games):
        if not getattr(game, "analyzed", False):
            continue
        is_white_game = player_is_white(
            game.white, game.black, player, name_is_regex=name_is_regex
        )
        moves = moves_for_index(gi, game)
        if not moves:
            continue
        moves_by_number = {int(getattr(move, "move_number", 0) or 0): move for move in moves}

        if is_white_game:
            cpl_field, assess_field, move_field = "cpl_white", "assess_white", "white_move"
        else:
            cpl_field, assess_field, move_field = "cpl_black", "assess_black", "black_move"

        for move in moves:
            move_str = (getattr(move, move_field, "") or "").strip()
            if not move_str:
                continue
            assessment = getattr(move, assess_field, "") or ""
            if match_startswith:
                if not assessment.startswith(assessment_match):
                    continue
            elif assessment != assessment_match:
                continue
            cpl_str = getattr(move, cpl_field, "")
            if not cpl_str:
                continue
            try:
                cpl = float(cpl_str)
            except (ValueError, TypeError):
                continue
            move_number = int(getattr(move, "move_number", 0) or 0)
            if move_number <= 0:
                continue

            if is_white_game:
                fen_after = (getattr(move, "fen_white", "") or "").strip()
                if move_number <= 1:
                    fen_before = starting_fen
                else:
                    prev = moves_by_number.get(move_number - 1)
                    fen_before = (
                        (getattr(prev, "fen_black", "") or "").strip() if prev is not None else ""
                    )
            else:
                fen_after = (getattr(move, "fen_black", "") or "").strip()
                fen_before = (getattr(move, "fen_white", "") or "").strip()

            records.append(
                (cpl, game, move_number, move_str, is_white_game, fen_after, fen_before)
            )

    if not records:
        return []
    records.sort(key=lambda item: item[0], reverse=not sort_cpl_ascending)

    rows: List[Dict[str, Any]] = []
    for cpl, game, move_number, san, is_white, fen_after, fen_before in records[:max_moves]:
        opponent = game.black if is_white else game.white
        notation = f"{move_number}. {san}" if is_white else f"{move_number}... {san}"
        rows.append(
            {
                "move": notation,
                "san": san,
                "opponent": str(opponent or "—"),
                "color": "White" if is_white else "Black",
                "date": str(getattr(game, "date", "") or "—"),
                "cpl": float(cpl),
                "fen": fen_after,
                "fen_before": fen_before,
            }
        )
    return rows


def pressure_blunder_report_rows(
    *,
    player: Optional[str],
    name_is_regex: bool,
    analyzed_games: Sequence[Any],
    moves_for_index: MovesLoader,
    refs: Sequence[Any],
    max_moves: int,
) -> List[Dict[str, Any]]:
    """PDF rows for blunders played with little remaining clock."""
    if max_moves <= 0 or not refs:
        return []
    starting_fen = _starting_fen()
    rows: List[Dict[str, Any]] = []
    for ref in list(refs)[:max_moves]:
        game_index = int(getattr(ref, "game_index", -1))
        if not (0 <= game_index < len(analyzed_games)):
            continue
        game = analyzed_games[game_index]
        is_white = player_is_white(
            game.white, game.black, player, name_is_regex=name_is_regex
        )
        moves = moves_for_index(game_index, game)
        if not moves:
            continue
        ply = int(getattr(ref, "ply", 0) or 0)
        move_number = (ply + 1) // 2
        move = next((item for item in moves if item.move_number == move_number), None)
        if move is None:
            continue
        san = move.white_move if is_white else move.black_move
        if not san:
            continue
        if is_white:
            fen_after = (move.fen_white or "").strip()
            if move_number <= 1:
                fen_before = starting_fen
            else:
                prev = next((item for item in moves if item.move_number == move_number - 1), None)
                fen_before = (prev.fen_black or "").strip() if prev is not None else ""
        else:
            fen_after = (move.fen_black or "").strip()
            fen_before = (move.fen_white or "").strip()
        opponent = game.black if is_white else game.white
        notation = f"{move_number}. {san}" if is_white else f"{move_number}... {san}"
        rows.append(
            {
                "move": notation,
                "san": san,
                "opponent": str(opponent or "—"),
                "color": "White" if is_white else "Black",
                "date": str(getattr(game, "date", "") or "—"),
                "cpl": float(getattr(ref, "cpl", 0.0) or 0.0),
                "fen": fen_after,
                "fen_before": fen_before,
            }
        )
    return rows
