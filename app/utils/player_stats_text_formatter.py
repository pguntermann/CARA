"""Text formatter for player statistics view."""

import math
from typing import Any, Dict, List, Optional, Tuple, TYPE_CHECKING

if TYPE_CHECKING:
    from app.services.player_stats_service import AggregatedPlayerStats
    from app.services.error_pattern_service import ErrorPattern


class PlayerStatsTextFormatter:
    """Formatter for converting player statistics to text format."""

    @staticmethod
    def _add_section_header(lines: List[str], title: str) -> None:
        """Append a standardized section header (title + '=' underline + blank line)."""
        lines.append(title)
        lines.append("=" * len(title))
        lines.append("")

    @staticmethod
    def _format_top_games(
        best_count: int,
        best_min_acc: Optional[float],
        best_max_acc: Optional[float],
        worst_count: int,
        worst_min_acc: Optional[float],
        worst_max_acc: Optional[float],
    ) -> List[str]:
        """Format Games by Performance (best/worst) section."""
        lines = []
        lines.append("Top Games")
        lines.append("---------")
        lines.append("")
        if best_min_acc is not None and best_max_acc is not None and best_count > 0:
            lines.append(f"Best Games (lowest CPL, Accuracy {best_min_acc:.1f}–{best_max_acc:.1f}%): {best_count} game(s)")
        else:
            lines.append(f"Best Games (lowest CPL): {best_count} game(s)")
        if worst_min_acc is not None and worst_max_acc is not None and worst_count > 0:
            lines.append(f"Worst Games (highest CPL, Accuracy {worst_min_acc:.1f}–{worst_max_acc:.1f}%): {worst_count} game(s)")
        else:
            lines.append(f"Worst Games (highest CPL): {worst_count} game(s)")
        return lines
    
    @staticmethod
    def _is_section_visible_for_export(
        section_id: str, section_visibility: Optional[Dict[str, bool]]
    ) -> bool:
        """True if section should appear in full export; missing key => visible (default on)."""
        if not section_visibility:
            return True
        return bool(section_visibility.get(section_id, True))

    is_section_visible_for_export = _is_section_visible_for_export

    @staticmethod
    def format_report(report: Any, *, clock_time_config: Dict[str, Any]) -> str:
        """Format a shared Player Stats report payload as text."""
        return PlayerStatsTextFormatter.format_full_stats(
            report.stats,
            report.patterns,
            report.player_name,
            top_games_summary=report.top_games_summary,
            opening_tree_summary_lines=report.opening_tree_summary_lines or None,
            section_visibility=report.section_visibility,
            repeated_position_patterns=report.repeated_position_patterns,
            clock_time_config=clock_time_config,
        )

    @staticmethod
    def format_full_stats(
        stats: "AggregatedPlayerStats",
        patterns: List["ErrorPattern"],
        player_name: str,
        *,
        top_games_summary: Optional[Tuple[int, Optional[float], Optional[float], int, Optional[float], Optional[float]]] = None,
        opening_tree_summary_lines: Optional[List[str]] = None,
        section_visibility: Optional[Dict[str, bool]] = None,
        repeated_position_patterns: Optional[List["ErrorPattern"]] = None,
        clock_time_config: Dict[str, Any],
    ) -> str:
        """Format the full player statistics as text.
        
        Args:
            stats: AggregatedPlayerStats instance.
            patterns: List of ErrorPattern instances.
            player_name: Name of the player.
            top_games_summary: Optional (best_count, best_min_acc, best_max_acc, worst_count, worst_min_acc, worst_max_acc).
            section_visibility: Optional map section_id -> visible (matches Player Stats menu); omitted ids default to True.
            repeated_position_patterns: Optional repeated same-position patterns (own section).

        Returns:
            Formatted text string for the full stats.
        """
        vis = section_visibility
        show = PlayerStatsTextFormatter._is_section_visible_for_export

        lines = []
        PlayerStatsTextFormatter._add_section_header(lines, f"Player Statistics: {player_name}")

        if show("overview", vis):
            lines.extend(PlayerStatsTextFormatter._format_overview(stats))
            lines.append("")
        if show("accuracy_distribution", vis):
            dist_lines = PlayerStatsTextFormatter._format_accuracy_distribution(stats)
            if dist_lines:
                lines.extend(dist_lines)
                lines.append("")
        if show("accuracy_vs_progress", vis):
            progress_lines = PlayerStatsTextFormatter._format_accuracy_over_progress(stats)
            if progress_lines:
                lines.extend(progress_lines)
                lines.append("")
        clock_stats = getattr(stats, "clock_stats", None)
        if clock_stats is not None and clock_stats.games_with_clock > 0:
            if show("clock_habits", vis):
                lines.extend(PlayerStatsTextFormatter._format_clock_habits(clock_stats, clock_time_config))
                lines.append("")
            if show("time_pressure", vis) and clock_stats.pressure_bands:
                lines.extend(PlayerStatsTextFormatter._format_time_pressure(clock_stats, clock_time_config))
                lines.append("")
            if show("accuracy_vs_clock", vis) and clock_stats.accuracy_by_remaining:
                lines.extend(PlayerStatsTextFormatter._format_accuracy_over_clock(clock_stats))
                lines.append("")
        if show("accuracy_progression", vis):
            time_lines = PlayerStatsTextFormatter._format_accuracy_over_time(stats)
            if time_lines:
                lines.extend(time_lines)
                lines.append("")
        if show("move_quality_progression", vis):
            mq_time_lines = PlayerStatsTextFormatter._format_move_quality_over_time(stats)
            if mq_time_lines:
                lines.extend(mq_time_lines)
                lines.append("")
        if show("acpl_phase_progression", vis):
            ap_time_lines = PlayerStatsTextFormatter._format_acpl_phase_over_time(stats)
            if ap_time_lines:
                lines.extend(ap_time_lines)
                lines.append("")
        if show("move_accuracy", vis):
            lines.extend(PlayerStatsTextFormatter._format_move_accuracy(stats))
            lines.append("")
        if show("performance_by_phase", vis):
            lines.extend(PlayerStatsTextFormatter._format_phase_performance(stats))
            lines.append("")

        if show("openings", vis) and (
            stats.top_openings or stats.worst_accuracy_openings or stats.best_accuracy_openings
        ):
            lines.extend(PlayerStatsTextFormatter._format_openings(stats))
            lines.append("")

        if show("opening_tree", vis) and opening_tree_summary_lines:
            lines.append("Opening tree (first 2 moves)")
            lines.append("----------------------------")
            lines.append("")
            lines.extend(opening_tree_summary_lines)
            lines.append("")

        if show("endgame_tree", vis):
            endgame_tree_lines = PlayerStatsTextFormatter._format_endgame_tree(stats)
            if endgame_tree_lines:
                lines.extend(endgame_tree_lines)
                lines.append("")

        if show("games_by_performance", vis) and top_games_summary is not None:
            lines.extend(PlayerStatsTextFormatter._format_top_games(*top_games_summary))
            lines.append("")

        if show("repeated_position_errors", vis) and repeated_position_patterns:
            lines.extend(
                PlayerStatsTextFormatter._format_repeated_position_errors(
                    repeated_position_patterns
                )
            )
            lines.append("")

        if show("error_patterns", vis) and patterns:
            lines.extend(PlayerStatsTextFormatter._format_error_patterns(patterns))

        return "\n".join(lines)
    
    @staticmethod
    def format_section(
        stats: "AggregatedPlayerStats",
        patterns: List["ErrorPattern"],
        section_name: str,
        player_name: str,
        *,
        top_games_summary: Optional[Tuple[int, Optional[float], Optional[float], int, Optional[float], Optional[float]]] = None,
        clock_time_config: Dict[str, Any],
    ) -> str:
        """Format a specific section as text.
        
        Args:
            stats: AggregatedPlayerStats instance.
            patterns: List of ErrorPattern instances.
            section_name: Name of the section to format.
            player_name: Name of the player.
            top_games_summary: Required for "Top Games" section: (best_count, best_min_acc, best_max_acc, worst_count, worst_min_acc, worst_max_acc).
            
        Returns:
            Formatted text string for the section.
        """
        lines: List[str] = []
        PlayerStatsTextFormatter._add_section_header(lines, section_name)
        
        if section_name == "Overview":
            section_lines = PlayerStatsTextFormatter._format_overview(stats)
            # Skip the duplicated header (title + underline + blank line)
            lines.extend(section_lines[3:])
        elif section_name == "Accuracy Distribution":
            section_lines = PlayerStatsTextFormatter._format_accuracy_distribution(stats)
            if section_lines:
                lines.extend(section_lines[3:])
        elif section_name == "Avg. Accuracy over game duration":
            section_lines = PlayerStatsTextFormatter._format_accuracy_over_progress(stats)
            if section_lines:
                lines.extend(section_lines[3:])
        elif section_name == "Clock habits":
            clock_stats = getattr(stats, "clock_stats", None)
            if clock_stats is not None:
                section_lines = PlayerStatsTextFormatter._format_clock_habits(clock_stats, clock_time_config)
                lines.extend(section_lines[3:])
        elif section_name == "Accuracy under time pressure":
            clock_stats = getattr(stats, "clock_stats", None)
            if clock_stats is not None:
                section_lines = PlayerStatsTextFormatter._format_time_pressure(clock_stats, clock_time_config)
                lines.extend(section_lines[3:])
        elif section_name == "Accuracy over remaining clock":
            clock_stats = getattr(stats, "clock_stats", None)
            if clock_stats is not None:
                section_lines = PlayerStatsTextFormatter._format_accuracy_over_clock(clock_stats)
                lines.extend(section_lines[3:])
        elif section_name == "Accuracy progression":
            section_lines = PlayerStatsTextFormatter._format_accuracy_over_time(stats)
            if section_lines:
                lines.extend(section_lines[3:])
        elif section_name == "Move quality progression":
            section_lines = PlayerStatsTextFormatter._format_move_quality_over_time(stats)
            if section_lines:
                lines.extend(section_lines[3:])
        elif section_name == "Activity heatmap":
            lines.append("Visual games-played heatmap (see Player Stats tab in the app).")
        elif section_name == "ACPL progression by phase":
            section_lines = PlayerStatsTextFormatter._format_acpl_phase_over_time(stats)
            if section_lines:
                lines.extend(section_lines[3:])
        elif section_name == "Move Accuracy":
            section_lines = PlayerStatsTextFormatter._format_move_accuracy(stats)
            lines.extend(section_lines[3:])
        elif section_name == "Performance by Phase":
            section_lines = PlayerStatsTextFormatter._format_phase_performance(stats)
            lines.extend(section_lines[3:])
        elif section_name == "Openings":
            section_lines = PlayerStatsTextFormatter._format_openings(stats)
            lines.extend(section_lines[3:])
        elif section_name == "Endgame tree":
            section_lines = PlayerStatsTextFormatter._format_endgame_tree(stats)
            lines.extend(section_lines[3:])
        elif section_name == "Top Games":
            if top_games_summary is not None:
                section_lines = PlayerStatsTextFormatter._format_top_games(*top_games_summary)
                lines.extend(section_lines[3:])
        elif section_name == "Error Patterns":
            section_lines = PlayerStatsTextFormatter._format_error_patterns(patterns)
            lines.extend(section_lines[3:])
        elif section_name == "Repeated Position Errors":
            section_lines = PlayerStatsTextFormatter._format_repeated_position_errors(patterns)
            lines.extend(section_lines[3:])
        
        return "\n".join(lines)
    
    @staticmethod
    def _format_overview(stats: "AggregatedPlayerStats") -> List[str]:
        """Format overview statistics.
        
        Args:
            stats: AggregatedPlayerStats instance.
            
        Returns:
            List of formatted lines.
        """
        lines: List[str] = []
        PlayerStatsTextFormatter._add_section_header(lines, "Overview")
        
        lines.append(f"Total Games: {stats.total_games}")
        lines.append(f"Win Rate: {stats.win_rate:.1f}%")
        lines.append(f"Record: {stats.wins}-{stats.draws}-{stats.losses}")
        
        accuracy = stats.player_stats.accuracy if stats.player_stats.accuracy is not None else 0.0
        # Include per-game min/max accuracy if available
        min_acc = getattr(stats, "min_accuracy", None)
        max_acc = getattr(stats, "max_accuracy", None)
        if min_acc is not None and max_acc is not None and stats.analyzed_games > 1:
            lines.append(f"Average Accuracy: {accuracy:.1f}% (Min: {min_acc:.1f}%, Max: {max_acc:.1f}%)")
        else:
            lines.append(f"Average Accuracy: {accuracy:.1f}%")
        
        est_elo = stats.player_stats.estimated_elo if stats.player_stats.estimated_elo is not None else 0
        lines.append(f"Estimated Elo: {est_elo}")
        
        avg_cpl = stats.player_stats.average_cpl if stats.player_stats.average_cpl is not None else 0.0
        # Include per-game min/max ACPL if available
        min_acpl = getattr(stats, "min_acpl", None)
        max_acpl = getattr(stats, "max_acpl", None)
        if min_acpl is not None and max_acpl is not None and stats.analyzed_games > 1:
            lines.append(f"Average CPL: {avg_cpl:.1f} (Min: {min_acpl:.1f}, Max: {max_acpl:.1f})")
        else:
            lines.append(f"Average CPL: {avg_cpl:.1f}")
        
        best_move_pct = stats.player_stats.best_move_percentage if stats.player_stats.best_move_percentage is not None else 0.0
        min_best = getattr(stats, "min_best_move_pct", None)
        max_best = getattr(stats, "max_best_move_pct", None)
        if min_best is not None and max_best is not None and stats.analyzed_games > 1:
            lines.append(f"Best Move %: {best_move_pct:.1f}% (Min: {min_best:.1f}%, Max: {max_best:.1f}%)")
        else:
            lines.append(f"Best Move %: {best_move_pct:.1f}%")
        
        top3_move_pct = stats.player_stats.top3_move_percentage if stats.player_stats.top3_move_percentage is not None else 0.0
        min_top3 = getattr(stats, "min_top3_move_pct", None)
        max_top3 = getattr(stats, "max_top3_move_pct", None)
        if min_top3 is not None and max_top3 is not None and stats.analyzed_games > 1:
            lines.append(f"Top 3 Move %: {top3_move_pct:.1f}% (Min: {min_top3:.1f}%, Max: {max_top3:.1f}%)")
        else:
            lines.append(f"Top 3 Move %: {top3_move_pct:.1f}%")
        
        blunder_rate = stats.player_stats.blunder_rate if stats.player_stats.blunder_rate is not None else 0.0
        min_blunder = getattr(stats, "min_blunder_rate", None)
        max_blunder = getattr(stats, "max_blunder_rate", None)
        if min_blunder is not None and max_blunder is not None and stats.analyzed_games > 1:
            lines.append(f"Blunder Rate: {blunder_rate:.1f}% (Min: {min_blunder:.1f}%, Max: {max_blunder:.1f}%)")
        else:
            lines.append(f"Blunder Rate: {blunder_rate:.1f}%")

        clock_stats = getattr(stats, "clock_stats", None)
        if clock_stats is not None and clock_stats.games_with_clock > 0:
            lines.append(f"Games with clock data: {clock_stats.games_with_clock}")
            if clock_stats.critical_accuracy is not None:
                lines.append(f"Accuracy at critical clock: {clock_stats.critical_accuracy:.1f}%")
        
        return lines

    @staticmethod
    def _format_accuracy_distribution(stats: "AggregatedPlayerStats") -> List[str]:
        """Format accuracy distribution based on per-game accuracy samples.

        Args:
            stats: AggregatedPlayerStats instance.

        Returns:
            List of formatted lines, or empty list if not enough data.
        """
        values = getattr(stats, "accuracy_values", None) or []
        # Require at least 2 games to make a distribution meaningful
        if len(values) < 2:
            return []

        lines: List[str] = []
        PlayerStatsTextFormatter._add_section_header(lines, "Accuracy Distribution")

        # Same non-linear binning as chart: t = (acc/100)^k over data range, bin count scales with range
        clamped = [max(0.0, min(100.0, v)) for v in values]
        data_min = min(clamped)
        data_max = max(clamped)
        margin = 2.5
        low = max(0.0, data_min - margin)
        high = min(100.0, data_max + margin)
        if high <= low:
            high = min(100.0, low + 5.0)
        range_size = high - low
        bin_count = max(5, min(25, int(round(range_size / 5.0))))

        transform_exponent = 4.0
        t_low = (low / 100.0) ** transform_exponent
        t_high = (high / 100.0) ** transform_exponent
        t_range = t_high - t_low
        t_edges = [t_low + (i / float(bin_count)) * t_range for i in range(bin_count + 1)]
        acc_edges = [100.0 * (t ** (1.0 / transform_exponent)) for t in t_edges]

        bins = [0] * bin_count
        for v in clamped:
            t = (v / 100.0) ** transform_exponent
            if t <= t_low:
                idx = 0
            elif t >= t_high:
                idx = bin_count - 1
            else:
                idx = int((t - t_low) / t_range * bin_count)
                if idx >= bin_count:
                    idx = bin_count - 1
            bins[idx] += 1

        # Emit only non-empty bins, in ascending order
        for i, count in enumerate(bins):
            if count <= 0:
                continue
            start = acc_edges[i]
            end = acc_edges[i + 1]
            label = f"{start:.1f}–{end:.1f}%"
            game_word = "game" if count == 1 else "games"
            lines.append(f"{label}: {count} {game_word}")

        return lines
    
    @staticmethod
    def _format_accuracy_over_progress(stats: "AggregatedPlayerStats") -> List[str]:
        """Format a compact summary of accuracy vs game progress (line chart data).

        Emits a single line of 3–5 representative accuracy values from early to late game.
        """
        data = getattr(stats, "accuracy_by_progress", None) or []
        if not data:
            return []

        # Target progress buckets (percent); we'll pick closest available samples.
        targets = [5.0, 25.0, 50.0, 75.0, 100.0]
        sampled: List[Optional[float]] = []

        for target in targets:
            # Find closest bucket by progress percentage
            closest = min(data, key=lambda p: abs(float(p[0]) - target))
            acc = closest[1]
            sampled.append(float(acc) if acc is not None else None)

        # If all samples are None, skip
        if all(v is None for v in sampled):
            return []

        lines: List[str] = []
        PlayerStatsTextFormatter._add_section_header(lines, "Avg. Accuracy over game duration")
        # Compact table: fixed-width label column then tab-separated buckets so columns align.
        label_width = 17  # matches "Opponents (avg):"
        header_cells = [f"{int(t):02d}%" for t in targets]
        value_cells = [
            (f"{v:.1f}%" if v is not None else "n/a")
            for v in sampled
        ]
        # Header row: extra tab after each progress % so they align above the value columns
        lines.append("".ljust(label_width) + "\t" + "\t\t".join(header_cells))
        lines.append("Player:".ljust(label_width) + "\t" + "\t".join(value_cells))
        opponent_data = getattr(stats, "opponent_accuracy_by_progress", None) or []
        if opponent_data:
            opp_sampled: List[Optional[float]] = []
            for target in targets:
                closest = min(opponent_data, key=lambda p: abs(float(p[0]) - target))
                acc = closest[1]
                opp_sampled.append(float(acc) if acc is not None else None)
            if not all(v is None for v in opp_sampled):
                opp_cells = [(f"{v:.1f}%" if v is not None else "n/a") for v in opp_sampled]
                lines.append("Opponents (avg):".ljust(label_width) + "\t" + "\t".join(opp_cells))
        return lines

    @staticmethod
    def _format_clock_habits(clock_stats: Any, clock_time_config: Dict[str, Any]) -> List[str]:
        from app.services.clock_time_service import format_clock_time

        lines: List[str] = []
        PlayerStatsTextFormatter._add_section_header(lines, "Clock habits")
        missing = str(clock_time_config["missing_value"])
        lines.append(f"Median move time: {format_clock_time(clock_stats.median_move_seconds, clock_time_config)}")
        fast = clock_stats.fast_move_share
        lines.append(f"Fast moves: {missing if fast is None else f'{fast:.1f}%'}")
        long_share = clock_stats.long_think_share
        lines.append(f"Long thinks: {missing if long_share is None else f'{long_share:.1f}%'}")
        lines.append("")
        lines.append("Time use by phase")
        lines.append("\tPlayer\tOpponents")
        for phase_id, phase_label in (
            ("opening", "Opening"),
            ("middlegame", "Middlegame"),
            ("endgame", "Endgame"),
        ):
            player_time = format_clock_time(clock_stats.phase_move_seconds[phase_id], clock_time_config)
            opponent_time = format_clock_time(clock_stats.opponent_phase_move_seconds[phase_id], clock_time_config)
            lines.append(f"{phase_label}\t{player_time}\t{opponent_time}")
        for tc_label, accuracy, games in clock_stats.accuracy_by_time_control:
            lines.append(f"{tc_label}: {accuracy:.1f}% ({games})")
        return lines

    @staticmethod
    def _format_time_pressure(clock_stats: Any, clock_time_config: Dict[str, Any]) -> List[str]:
        lines: List[str] = []
        PlayerStatsTextFormatter._add_section_header(lines, "Accuracy under time pressure")
        missing = str(clock_time_config["missing_value"])
        for band in clock_stats.pressure_bands:
            accuracy = missing if band.accuracy is None else f"{band.accuracy:.1f}%"
            opponent = missing if band.opponent_accuracy is None else f"{band.opponent_accuracy:.1f}%"
            cpl = missing if band.average_cpl is None else f"{band.average_cpl:.1f}"
            blunders = missing if band.blunder_rate is None else f"{band.blunder_rate:.1f}%"
            lines.append(
                f"{band.label}: {band.moves} moves, accuracy {accuracy}, opponents {opponent}, CPL {cpl}, blunders {blunders}"
            )
        return lines

    @staticmethod
    def _format_accuracy_over_clock(clock_stats: Any) -> List[str]:
        data = clock_stats.accuracy_by_remaining
        if not data:
            return []
        lines: List[str] = []
        PlayerStatsTextFormatter._add_section_header(lines, "Accuracy over remaining clock")
        for remaining, accuracy in data:
            lines.append(f"{remaining:.0f}% remaining: {accuracy:.1f}%")
        return lines

    @staticmethod
    def _format_accuracy_over_time(stats: "AggregatedPlayerStats") -> List[str]:
        """Text summary for binned accuracy vs game date (accuracy progression chart)."""
        series = getattr(stats, "accuracy_over_time", None) or []
        if not series:
            return []
        sub = getattr(stats, "trends_subcaption", "") or ""
        lines: List[str] = []
        PlayerStatsTextFormatter._add_section_header(lines, "Accuracy progression")
        if sub:
            lines.append(sub)
            lines.append("")
        lines.append("Bin date range\tGames\tCombined\tWhite\tBlack")
        for row in sorted(series, key=lambda x: x[0]):
            _t_pct, p_all, p_w, p_b, cnt, l0, l1 = row
            w_cell = f"{p_w:.1f}%" if p_w == p_w else "n/a"
            b_cell = f"{p_b:.1f}%" if p_b == p_b else "n/a"
            lines.append(f"{l0} – {l1}\t{cnt}\t{p_all:.1f}%\t{w_cell}\t{b_cell}")
        return lines

    @staticmethod
    def _format_move_quality_over_time(stats: "AggregatedPlayerStats") -> List[str]:
        """Median best-move %, top-3 %, and blunder % vs game date (move quality progression chart)."""
        bins = getattr(stats, "move_quality_over_time", None) or []
        labels = getattr(stats, "move_quality_series_labels", None) or []
        if not bins or not labels:
            return []
        sub = getattr(stats, "move_quality_subcaption", "") or ""
        lines: List[str] = []
        PlayerStatsTextFormatter._add_section_header(lines, "Move quality progression")
        if sub:
            lines.append(sub)
            lines.append("")
        header = "Bin date range\tGames\t" + "\t".join(labels)
        lines.append(header)
        for row in sorted(bins, key=lambda x: x[0]):
            _t_pct, cnt, l0, l1, meds = row
            cells = [f"{l0} – {l1}", str(cnt)]
            for j in range(len(labels)):
                cells.append(f"{meds[j]:.1f}%" if j < len(meds) else "n/a")
            lines.append("\t".join(cells))
        return lines

    @staticmethod
    def _format_acpl_phase_over_time(stats: "AggregatedPlayerStats") -> List[str]:
        """Median phase ACPL vs game date (ACPL progression by phase)."""
        bins = getattr(stats, "acpl_phase_over_time", None) or []
        labels = getattr(stats, "acpl_phase_series_labels", None) or []
        if not bins or not labels:
            return []
        sub = getattr(stats, "acpl_phase_subcaption", "") or ""
        lines: List[str] = []
        PlayerStatsTextFormatter._add_section_header(lines, "ACPL progression by phase")
        if sub:
            lines.append(sub)
            lines.append("")
        header = "Bin date range\tGames\t" + "\t".join(labels) + " (median ACPL)"
        lines.append(header)
        for row in sorted(bins, key=lambda x: x[0]):
            _t_pct, cnt, l0, l1, meds = row
            cells = [f"{l0} – {l1}", str(cnt)]
            for j in range(len(labels)):
                if j < len(meds) and math.isfinite(meds[j]):
                    cells.append(f"{meds[j]:.1f}")
                else:
                    cells.append("n/a")
            lines.append("\t".join(cells))
        return lines
    
    @staticmethod
    def _format_move_accuracy(stats: "AggregatedPlayerStats") -> List[str]:
        """Format move accuracy statistics.
        
        Args:
            stats: AggregatedPlayerStats instance.
            
        Returns:
            List of formatted lines.
        """
        lines: List[str] = []
        PlayerStatsTextFormatter._add_section_header(lines, "Move Accuracy")
        
        player_stats = stats.player_stats
        total_moves = player_stats.total_moves if player_stats.total_moves else 0
        
        if total_moves > 0:
            book_moves = player_stats.book_moves if player_stats.book_moves else 0
            brilliant_moves = player_stats.brilliant_moves if player_stats.brilliant_moves else 0
            best_moves = player_stats.best_moves if player_stats.best_moves else 0
            good_moves = player_stats.good_moves if player_stats.good_moves else 0
            inaccuracies = player_stats.inaccuracies if player_stats.inaccuracies else 0
            mistakes = player_stats.mistakes if player_stats.mistakes else 0
            misses = player_stats.misses if player_stats.misses else 0
            blunders = player_stats.blunders if player_stats.blunders else 0
            
            book_pct = (book_moves / total_moves * 100) if book_moves else 0.0
            brilliant_pct = (brilliant_moves / total_moves * 100) if brilliant_moves else 0.0
            best_pct = (best_moves / total_moves * 100) if best_moves else 0.0
            good_pct = (good_moves / total_moves * 100) if good_moves else 0.0
            inaccuracy_pct = (inaccuracies / total_moves * 100) if inaccuracies else 0.0
            mistake_pct = (mistakes / total_moves * 100) if mistakes else 0.0
            miss_pct = (misses / total_moves * 100) if misses else 0.0
            blunder_pct = (blunders / total_moves * 100) if blunders else 0.0
            
            lines.append(f"Book Move: {book_pct:.1f}%")
            lines.append(f"Brilliant: {brilliant_pct:.1f}%")
            lines.append(f"Best Move: {best_pct:.1f}%")
            lines.append(f"Good Move: {good_pct:.1f}%")
            lines.append(f"Inaccuracy: {inaccuracy_pct:.1f}%")
            lines.append(f"Mistake: {mistake_pct:.1f}%")
            lines.append(f"Miss: {miss_pct:.1f}%")
            lines.append(f"Blunder: {blunder_pct:.1f}%")
        
        return lines
    
    @staticmethod
    def _format_phase_performance(stats: "AggregatedPlayerStats") -> List[str]:
        """Format phase performance statistics.
        
        Args:
            stats: AggregatedPlayerStats instance.
            
        Returns:
            List of formatted lines.
        """
        lines: List[str] = []
        PlayerStatsTextFormatter._add_section_header(lines, "Performance by Phase")
        
        lines.append("Phase          Avg CPL")
        lines.append("Opening        {:.1f}".format(stats.opening_stats.average_cpl))
        lines.append("Middlegame     {:.1f}".format(stats.middlegame_stats.average_cpl))
        lines.append("Endgame        {:.1f}".format(stats.endgame_stats.average_cpl))
        
        return lines
    
    @staticmethod
    def _format_openings(stats: "AggregatedPlayerStats") -> List[str]:
        """Format openings statistics.
        
        Args:
            stats: AggregatedPlayerStats instance.
            
        Returns:
            List of formatted lines.
        """
        lines: List[str] = []
        PlayerStatsTextFormatter._add_section_header(lines, "Openings")
        
        # Most Played Openings
        if stats.top_openings:
            lines.append("Most Played:")
            for eco, opening_name, count in stats.top_openings:
                if opening_name and eco != "Unknown":
                    lines.append(f"  {eco} ({opening_name}): ({count} games)")
                elif eco != "Unknown":
                    lines.append(f"  {eco}: ({count} games)")
                else:
                    lines.append(f"  Unknown: ({count} games)")
            lines.append("")
        
        # Worst Accuracy Openings
        if stats.worst_accuracy_openings:
            lines.append("Worst Accuracy:")
            for eco, opening_name, avg_cpl, count in stats.worst_accuracy_openings:
                if opening_name and eco != "Unknown":
                    lines.append(f"  {eco} ({opening_name}): Avg CPL {avg_cpl:.1f} ({count} games)")
                elif eco != "Unknown":
                    lines.append(f"  {eco}: Avg CPL {avg_cpl:.1f} ({count} games)")
                else:
                    lines.append(f"  Unknown: Avg CPL {avg_cpl:.1f} ({count} games)")
            lines.append("")
        
        # Best Accuracy Openings
        if stats.best_accuracy_openings:
            lines.append("Best Accuracy:")
            for eco, opening_name, avg_cpl, count in stats.best_accuracy_openings:
                if opening_name and eco != "Unknown":
                    lines.append(f"  {eco} ({opening_name}): Avg CPL {avg_cpl:.1f} ({count} games)")
                elif eco != "Unknown":
                    lines.append(f"  {eco}: Avg CPL {avg_cpl:.1f} ({count} games)")
                else:
                    lines.append(f"  Unknown: Avg CPL {avg_cpl:.1f} ({count} games)")
        
        return lines
    
    @staticmethod
    def _format_endgame_tree(stats: "AggregatedPlayerStats") -> List[str]:
        """Format a high-level summary of endgame performance by type/group.

        Uses AggregatedPlayerStats.accuracy_by_endgame_type_grouped and emits only a few
        top groups and types to avoid excessive verbosity.
        """
        grouped = getattr(stats, "accuracy_by_endgame_type_grouped", None) or []
        if not grouped:
            return []

        lines: List[str] = []
        PlayerStatsTextFormatter._add_section_header(lines, "Endgame tree (by type)")

        # Show at most the top 3 groups by game count (data is already sorted by count).
        max_groups = 3
        max_types_per_group = 3

        for idx, group in enumerate(grouped):
            if idx >= max_groups:
                break
            (
                group_key,
                group_label,
                group_endgame_accuracy,
                group_game_accuracy,
                group_count,
                group_white,
                group_black,
                types_list,
            ) = group

            if group_count <= 0:
                continue

            lines.append(
                f"{group_label} — {group_count} game"
                f"{'' if group_count == 1 else 's'} "
                f"({group_white} as White, {group_black} as Black), "
                f"Game Acc {group_game_accuracy:.1f}%, Phase Acc {group_endgame_accuracy:.1f}%"
            )

            # List top types within this group (by count, already sorted)
            for t_idx, t in enumerate(types_list):
                if t_idx >= max_types_per_group:
                    break
                (
                    raw_type,
                    type_label,
                    type_endgame_accuracy,
                    type_game_accuracy,
                    type_count,
                    type_white,
                    type_black,
                ) = t
                if type_count <= 0:
                    continue
                lines.append(
                    f"  {type_label} — {type_count} game"
                    f"{'' if type_count == 1 else 's'}, "
                    f"Game Acc {type_game_accuracy:.1f}%, Phase Acc {type_endgame_accuracy:.1f}%"
                )

            lines.append("")

        # Remove trailing blank line if present
        if lines and not lines[-1].strip():
            lines.pop()

        return lines
    
    @staticmethod
    def _format_error_patterns(patterns: List["ErrorPattern"]) -> List[str]:
        """Format error patterns.
        
        Args:
            patterns: List of ErrorPattern instances.
            
        Returns:
            List of formatted lines.
        """
        return PlayerStatsTextFormatter._format_pattern_cards(
            patterns, "Error Patterns"
        )

    @staticmethod
    def _format_repeated_position_errors(patterns: List["ErrorPattern"]) -> List[str]:
        """Format repeated same-position error patterns."""
        return PlayerStatsTextFormatter._format_pattern_cards(
            patterns, "Repeated Position Errors"
        )

    @staticmethod
    def _format_pattern_cards(
        patterns: List["ErrorPattern"],
        header: str,
    ) -> List[str]:
        """Format pattern cards under a section header."""
        lines: List[str] = []
        PlayerStatsTextFormatter._add_section_header(lines, header)
        
        for pattern in patterns:
            lines.append(f"{pattern.description}")
            ref_plies = getattr(pattern, "related_ref_plies", None)
            coverage = float(getattr(pattern, "game_coverage", None) or pattern.percentage or 0.0)
            if ref_plies:
                num_occurrences = len(ref_plies)
                num_games = len(pattern.related_games)
                lines.append(
                    f"  Frequency: {num_occurrences} occurrence"
                    f"{'s' if num_occurrences != 1 else ''} in {num_games} game"
                    f"{'s' if num_games != 1 else ''} ({coverage:.1f}%)"
                )
            else:
                n_games = len(getattr(pattern, "related_games", None) or [])
                if n_games:
                    lines.append(
                        f"  Frequency: {n_games} game"
                        f"{'s' if n_games != 1 else ''} ({coverage:.1f}%)"
                    )
                else:
                    lines.append(f"  Frequency: {pattern.frequency} ({coverage:.1f}%)")
            lines.append("")
        
        return lines

    format_top_games = _format_top_games
    format_accuracy_over_time = _format_accuracy_over_time
    format_move_quality_over_time = _format_move_quality_over_time
    format_acpl_phase_over_time = _format_acpl_phase_over_time

