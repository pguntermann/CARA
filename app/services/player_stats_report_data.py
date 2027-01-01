"""Shared Player Stats section data for the view, PDF report, and text export."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Tuple


TopGamesSummary = Tuple[
    int, Optional[float], Optional[float], int, Optional[float], Optional[float]
]


@dataclass
class PlayerStatsReportData:
    """Prepared Player Stats sections for rendering by view, PDF, or text."""

    stats: Any
    patterns: List[Any]
    repeated_position_patterns: List[Any]
    player_name: str
    section_visibility: Optional[Dict[str, bool]] = None
    profile_name: Optional[str] = None
    top_games_summary: Optional[TopGamesSummary] = None
    games_by_performance: Optional[Dict[str, List[Dict[str, Any]]]] = None
    significant_moves: Optional[Dict[str, List[Dict[str, Any]]]] = None
    opening_tree_data: Optional[Dict[str, Any]] = None
    opening_tree_summary_lines: List[str] = field(default_factory=list)


def _player_stats_config(config: Dict[str, Any]) -> Dict[str, Any]:
    return (
        config.get("ui", {})
        .get("panels", {})
        .get("detail", {})
        .get("player_stats", {})
    )


def opening_tree_summary_lines(tree_data: Optional[Dict[str, Any]]) -> List[str]:
    """Build compact text summary lines for the opening tree (first two plies)."""
    lines: List[str] = []
    if not isinstance(tree_data, dict):
        return lines
    root_children = tree_data.get("children", {}) or {}
    if not isinstance(root_children, dict) or not root_children:
        return lines

    sorted_roots = sorted(
        root_children.items(),
        key=lambda kv: kv[1].get("games", 0) if isinstance(kv[1], dict) else 0,
        reverse=True,
    )
    for san_root, root_node in sorted_roots:
        if not isinstance(root_node, dict):
            continue
        total_games = int(root_node.get("games", 0) or 0)
        if total_games <= 0:
            continue
        white_games = int(root_node.get("white_games", 0) or 0)
        black_games = int(root_node.get("black_games", 0) or 0)
        game_acc_sum = float(root_node.get("game_accuracy_sum", 0.0) or 0.0)
        game_acc_count = int(root_node.get("game_accuracy_count", 0) or 0)
        phase_acc_sum = float(root_node.get("opening_accuracy_sum", 0.0) or 0.0)
        phase_acc_count = int(root_node.get("opening_accuracy_count", 0) or 0)
        game_acc = game_acc_sum / float(game_acc_count) if game_acc_count > 0 else None
        phase_acc = phase_acc_sum / float(phase_acc_count) if phase_acc_count > 0 else None

        eco = root_node.get("eco")
        opening_name = root_node.get("opening_name")
        games_suffix = "" if total_games == 1 else "s"
        base_label = (
            f"1. {san_root} — {total_games} game{games_suffix} "
            f"({white_games} as White, {black_games} as Black)"
        )
        if opening_name and eco:
            root_label = f"{base_label}, {opening_name} ({eco})"
        elif opening_name:
            root_label = f"{base_label}, {opening_name}"
        else:
            root_label = base_label
        if game_acc is not None and phase_acc is not None:
            root_label += f", Game Acc {game_acc:.1f}%, Phase Acc {phase_acc:.1f}%"
        lines.append(root_label)

        child_nodes = root_node.get("children", {}) or {}
        if not isinstance(child_nodes, dict) or not child_nodes:
            continue
        sorted_replies = sorted(
            child_nodes.items(),
            key=lambda kv: kv[1].get("games", 0) if isinstance(kv[1], dict) else 0,
            reverse=True,
        )
        for idx, (san_reply, reply_node) in enumerate(sorted_replies):
            if idx >= 3:
                break
            if not isinstance(reply_node, dict):
                continue
            reply_games = int(reply_node.get("games", 0) or 0)
            if reply_games <= 0:
                continue
            reply_game_acc_sum = float(reply_node.get("game_accuracy_sum", 0.0) or 0.0)
            reply_game_acc_count = int(reply_node.get("game_accuracy_count", 0) or 0)
            reply_phase_acc_sum = float(reply_node.get("opening_accuracy_sum", 0.0) or 0.0)
            reply_phase_acc_count = int(reply_node.get("opening_accuracy_count", 0) or 0)
            reply_game_acc = (
                reply_game_acc_sum / float(reply_game_acc_count)
                if reply_game_acc_count > 0
                else None
            )
            reply_phase_acc = (
                reply_phase_acc_sum / float(reply_phase_acc_count)
                if reply_phase_acc_count > 0
                else None
            )
            reply_eco = reply_node.get("eco")
            reply_name = reply_node.get("opening_name")
            games_suffix_reply = "" if reply_games == 1 else "s"
            if reply_name and reply_eco:
                reply_label = (
                    f"  ... {san_reply} — {reply_games} game{games_suffix_reply} — "
                    f"{reply_name} ({reply_eco})"
                )
            elif reply_name:
                reply_label = (
                    f"  ... {san_reply} — {reply_games} game{games_suffix_reply} — "
                    f"{reply_name}"
                )
            elif reply_eco:
                reply_label = (
                    f"  ... {san_reply} — {reply_games} game{games_suffix_reply} — "
                    f"{reply_eco}"
                )
            else:
                reply_label = (
                    f"  ... {san_reply} — {reply_games} game{games_suffix_reply}"
                )
            if reply_game_acc is not None and reply_phase_acc is not None:
                reply_label += (
                    f", Game Acc {reply_game_acc:.1f}%, Phase Acc {reply_phase_acc:.1f}%"
                )
            lines.append(reply_label)
    return lines


def _fmt_tree_acc(sum_v: float, count: int) -> str:
    if count <= 0:
        return "—"
    return f"{sum_v / float(count):.1f}%"


def opening_node_label(san: str, node: Dict[str, Any]) -> str:
    eco = node.get("eco")
    name = node.get("opening_name")
    if name and eco:
        return f"{san} – {eco} ({name})"
    if name:
        return f"{san} – {name}"
    if eco:
        return f"{san} – {eco}"
    return str(san)


def opening_tree_table_rows(
    tree_data: Optional[Dict[str, Any]],
    *,
    max_tree_rows: int,
) -> List[Tuple[int, bool, Tuple[str, str, str, str, str, str]]]:
    """Flatten first two plies of the opening tree into PDF table rows."""
    rows: List[Tuple[int, bool, Tuple[str, str, str, str, str, str]]] = []
    if not isinstance(tree_data, dict):
        return rows
    children = tree_data.get("children") or {}
    if not isinstance(children, dict) or not children:
        return rows

    sorted_roots = sorted(
        children.items(),
        key=lambda kv: int(kv[1].get("games", 0) or 0) if isinstance(kv[1], dict) else 0,
        reverse=True,
    )
    max_roots = max(1, int(max_tree_rows) // 4)
    max_replies = 3
    for root_i, (san_root, root_node) in enumerate(sorted_roots):
        if root_i >= max_roots or len(rows) >= max_tree_rows:
            break
        if not isinstance(root_node, dict):
            continue
        total = int(root_node.get("games", 0) or 0)
        if total <= 0:
            continue
        white = int(root_node.get("white_games", 0) or 0)
        black = int(root_node.get("black_games", 0) or 0)
        g_sum = float(root_node.get("game_accuracy_sum", 0.0) or 0.0)
        g_cnt = int(root_node.get("game_accuracy_count", 0) or 0)
        p_sum = float(root_node.get("opening_accuracy_sum", 0.0) or 0.0)
        p_cnt = int(root_node.get("opening_accuracy_count", 0) or 0)
        rows.append(
            (
                0,
                True,
                (
                    opening_node_label(str(san_root), root_node),
                    str(total),
                    str(white),
                    str(black),
                    _fmt_tree_acc(g_sum, g_cnt),
                    _fmt_tree_acc(p_sum, p_cnt),
                ),
            )
        )
        replies = root_node.get("children") or {}
        if not isinstance(replies, dict):
            continue
        sorted_replies = sorted(
            replies.items(),
            key=lambda kv: int(kv[1].get("games", 0) or 0) if isinstance(kv[1], dict) else 0,
            reverse=True,
        )
        for reply_i, (san_reply, reply_node) in enumerate(sorted_replies):
            if reply_i >= max_replies or len(rows) >= max_tree_rows:
                break
            if not isinstance(reply_node, dict):
                continue
            r_total = int(reply_node.get("games", 0) or 0)
            if r_total <= 0:
                continue
            r_white = int(reply_node.get("white_games", 0) or 0)
            r_black = int(reply_node.get("black_games", 0) or 0)
            rg_sum = float(reply_node.get("game_accuracy_sum", 0.0) or 0.0)
            rg_cnt = int(reply_node.get("game_accuracy_count", 0) or 0)
            rp_sum = float(reply_node.get("opening_accuracy_sum", 0.0) or 0.0)
            rp_cnt = int(reply_node.get("opening_accuracy_count", 0) or 0)
            rows.append(
                (
                    1,
                    False,
                    (
                        opening_node_label(str(san_reply), reply_node),
                        str(r_total),
                        str(r_white),
                        str(r_black),
                        _fmt_tree_acc(rg_sum, rg_cnt),
                        _fmt_tree_acc(rp_sum, rp_cnt),
                    ),
                )
            )
    return rows


def _significant_move_caps(config: Dict[str, Any]) -> Dict[str, int]:
    ps_cfg = _player_stats_config(config)
    sig_cfg = ps_cfg.get("significant_moves", {}) or {}
    pdf_cap = int(
        (ps_cfg.get("pdf_report", {}) or {}).get("max_significant_moves_per_category", 5)
    )

    def _cap(section_key: str, legacy_key: Optional[str] = None) -> int:
        section = sig_cfg.get(section_key) or (
            ps_cfg.get(legacy_key, {}) if legacy_key else {}
        )
        ui_max = int((section or {}).get("max_moves", 999))
        return max(0, min(ui_max, pdf_cap))

    return {
        "brilliant": _cap("brilliant_moves", "brilliant_moves"),
        "misses": _cap("misses"),
        "blunders": _cap("blunders"),
        "pressure_blunders": _cap("pressure_blunders"),
    }


def build_player_stats_report_data(
    *,
    config: Dict[str, Any],
    stats: Any,
    patterns: Sequence[Any],
    repeated_position_patterns: Optional[Sequence[Any]] = None,
    stats_controller: Any = None,
    player_name: Optional[str] = None,
    section_visibility: Optional[Dict[str, bool]] = None,
    profile_name: Optional[str] = None,
) -> PlayerStatsReportData:
    """Assemble the shared Player Stats sections used by view, PDF, and text."""
    player = player_name or "Player"
    if stats_controller is not None and not player_name:
        try:
            player = stats_controller.get_current_player() or "Player"
        except Exception:
            player = "Player"

    tree_data = None
    summary_lines: List[str] = []
    top_games_summary = None
    games_by_performance = None
    significant_moves = None
    resolved_profile = profile_name

    if stats_controller is not None:
        ps_cfg = _player_stats_config(config)
        tree_config = ps_cfg.get("opening_tree", {}) or {}
        try:
            tree_data = stats_controller.get_opening_tree(
                max_depth=int(tree_config.get("max_depth", 12)),
                min_games=int(tree_config.get("min_games", 1)),
            )
            summary_lines = opening_tree_summary_lines(tree_data)
        except Exception:
            tree_data = None
            summary_lines = []
        try:
            top_games = ps_cfg.get("top_games", {}) or {}
            max_best = int(top_games.get("max_best", 3))
            max_worst = int(top_games.get("max_worst", 3))
            best_count, best_min_acc, best_max_acc = stats_controller.get_top_best_games_summary(
                max_best
            )
            worst_count, worst_min_acc, worst_max_acc = (
                stats_controller.get_top_worst_games_summary(max_worst, max_best)
            )
            top_games_summary = (
                best_count,
                best_min_acc,
                best_max_acc,
                worst_count,
                worst_min_acc,
                worst_max_acc,
            )
        except Exception:
            top_games_summary = None
        try:
            top_games = ps_cfg.get("top_games", {}) or {}
            games_by_performance = stats_controller.get_games_by_performance_for_report(
                int(top_games.get("max_best", 3)),
                int(top_games.get("max_worst", 3)),
            )
        except Exception:
            games_by_performance = None
        try:
            caps = _significant_move_caps(config)
            significant_moves = stats_controller.get_significant_moves_for_report(
                max_brilliant=caps["brilliant"],
                max_misses=caps["misses"],
                max_blunders=caps["blunders"],
                max_pressure_blunders=caps["pressure_blunders"],
            )
        except Exception:
            significant_moves = None
        if resolved_profile is None:
            try:
                resolved_profile = stats_controller.get_player_stats_active_profile()
            except Exception:
                resolved_profile = None

    return PlayerStatsReportData(
        stats=stats,
        patterns=list(patterns or []),
        repeated_position_patterns=list(repeated_position_patterns or []),
        player_name=player or "Player",
        section_visibility=section_visibility,
        profile_name=resolved_profile,
        top_games_summary=top_games_summary,
        games_by_performance=games_by_performance,
        significant_moves=significant_moves,
        opening_tree_data=tree_data,
        opening_tree_summary_lines=summary_lines,
    )
