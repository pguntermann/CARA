"""Text formatter for game summary sections.

This module provides utilities to format game summary data as plain text,
matching exactly what is displayed in the UI sections.
"""

from typing import Any, Dict, List, Optional
from app.services.clock_time_service import format_clock_time
from app.services.game_summary_clock_service import (
    GameSummaryClock,
    RemainingTimeSeries,
    SideClockSummary,
    critical_time_pressure_mark,
    longest_think_move_label,
)
from app.services.game_summary_service import (
    GameSummary, PlayerStatistics, PhaseStatistics, CriticalMove, GameHighlight,
    critical_moments_display_counts,
    format_best_move_stat,
    format_missed_tactic_line,
)


def _worst_move_line(
    index: int,
    move_notation: str,
    assessment: str,
    cpl: float,
    move: CriticalMove,
    config: Optional[Dict[str, Any]],
) -> str:
    mark = critical_time_pressure_mark(move, config) if config is not None else ""
    suffix = f", {mark}" if mark else ""
    return f"  {index}. {move_notation} ({assessment}, CPL: {cpl:.0f}{suffix})"


class SummaryTextFormatter:
    """Formats game summary data as plain text matching the UI display."""
    
    @staticmethod
    def format_key_statistics(
        summary: GameSummary,
        white_name: str,
        black_name: str,
        clock: Optional[GameSummaryClock] = None,
        config: Optional[Dict[str, Any]] = None,
    ) -> List[str]:
        """Format key statistics section matching the UI display.
        
        Args:
            summary: GameSummary instance.
            white_name: White player name.
            black_name: Black player name.
            
        Returns:
            List of formatted lines.
        """
        lines = []
        lines.append("Key Statistics")
        lines.append("-" * 14)
        
        if summary.white_stats:
            lines.append(f"\n{white_name} (White):")
            stats = summary.white_stats
            avg_cpl = stats.average_cpl if stats.average_cpl is not None else 0.0
            accuracy = stats.accuracy if stats.accuracy is not None else 0.0
            est_elo = stats.estimated_elo if stats.estimated_elo is not None else 0
            total_moves = stats.total_moves if stats.total_moves is not None else 0
            best_move_pct = stats.best_move_percentage if stats.best_move_percentage is not None else 0.0
            top3_move_pct = stats.top3_move_percentage if stats.top3_move_percentage is not None else 0.0
            blunder_rate = stats.blunder_rate if stats.blunder_rate is not None else 0.0
            
            lines.append(f"  Average CPL: {avg_cpl:.1f}")
            lines.append(f"  Accuracy: {accuracy:.1f}%")
            lines.append(f"  Est. Elo: {est_elo}")
            lines.append(f"  Total Moves: {total_moves}")
            lines.append(f"  Best Move %: {best_move_pct:.1f}%")
            lines.append(f"  Top3-Move Accuracy: {top3_move_pct:.1f}%")
            lines.append(f"  Blunder Rate: {blunder_rate:.1f}%")
            lines.extend(SummaryTextFormatter._clock_stat_lines(clock.white if clock else None, config))
        
        if summary.black_stats:
            lines.append(f"\n{black_name} (Black):")
            stats = summary.black_stats
            avg_cpl = stats.average_cpl if stats.average_cpl is not None else 0.0
            accuracy = stats.accuracy if stats.accuracy is not None else 0.0
            est_elo = stats.estimated_elo if stats.estimated_elo is not None else 0
            total_moves = stats.total_moves if stats.total_moves is not None else 0
            best_move_pct = stats.best_move_percentage if stats.best_move_percentage is not None else 0.0
            top3_move_pct = stats.top3_move_percentage if stats.top3_move_percentage is not None else 0.0
            blunder_rate = stats.blunder_rate if stats.blunder_rate is not None else 0.0
            
            lines.append(f"  Average CPL: {avg_cpl:.1f}")
            lines.append(f"  Accuracy: {accuracy:.1f}%")
            lines.append(f"  Est. Elo: {est_elo}")
            lines.append(f"  Total Moves: {total_moves}")
            lines.append(f"  Best Move %: {best_move_pct:.1f}%")
            lines.append(f"  Top3-Move Accuracy: {top3_move_pct:.1f}%")
            lines.append(f"  Blunder Rate: {blunder_rate:.1f}%")
            lines.extend(SummaryTextFormatter._clock_stat_lines(clock.black if clock else None, config))
        
        return lines

    @staticmethod
    def _clock_stat_lines(
        side: Optional[SideClockSummary],
        config: Optional[Dict[str, Any]],
    ) -> List[str]:
        if side is None or config is None:
            return []
        labels = config["ui"]["panels"]["detail"]["summary"]["clock_statistics"]
        clock_cfg = config["clock_time"]
        lines = []
        if side.median_move_seconds is not None:
            lines.append(
                f"  {labels['median_move_time']} {format_clock_time(side.median_move_seconds, clock_cfg)}"
            )
        if side.longest_think_seconds is not None:
            think = format_clock_time(side.longest_think_seconds, clock_cfg)
            move = longest_think_move_label(side)
            value = f"{think}  {move}" if move else think
            lines.append(f"  {labels['longest_think']} {value}")
        if side.remaining_at_end is not None:
            lines.append(
                f"  {labels['remaining_at_end']} {format_clock_time(side.remaining_at_end, clock_cfg)}"
            )
        return lines
    
    @staticmethod
    def format_move_classification(summary: GameSummary, white_name: str, black_name: str) -> List[str]:
        """Format move classification section matching the UI display.
        
        Args:
            summary: GameSummary instance.
            white_name: White player name.
            black_name: Black player name.
            
        Returns:
            List of formatted lines.
        """
        lines = []
        lines.append("Move Classification")
        lines.append("-" * 20)
        
        if summary.white_stats:
            lines.append(f"\n{white_name} (White):")
            stats = summary.white_stats
            lines.append(f"  Book Move: {stats.book_moves or 0}")
            lines.append(f"  Brilliant: {stats.brilliant_moves or 0}")
            lines.append(f"  Best Move: {stats.best_moves or 0}")
            lines.append(f"  Good Move: {stats.good_moves or 0}")
            lines.append(f"  Inaccuracy: {stats.inaccuracies or 0}")
            lines.append(f"  Mistake: {stats.mistakes or 0}")
            lines.append(f"  Miss: {stats.misses or 0}")
            lines.append(f"  Blunder: {stats.blunders or 0}")
        
        if summary.black_stats:
            lines.append(f"\n{black_name} (Black):")
            stats = summary.black_stats
            lines.append(f"  Book Move: {stats.book_moves or 0}")
            lines.append(f"  Brilliant: {stats.brilliant_moves or 0}")
            lines.append(f"  Best Move: {stats.best_moves or 0}")
            lines.append(f"  Good Move: {stats.good_moves or 0}")
            lines.append(f"  Inaccuracy: {stats.inaccuracies or 0}")
            lines.append(f"  Mistake: {stats.mistakes or 0}")
            lines.append(f"  Miss: {stats.misses or 0}")
            lines.append(f"  Blunder: {stats.blunders or 0}")
        
        return lines
    
    @staticmethod
    def format_phase_analysis(summary: GameSummary, white_name: str, black_name: str) -> List[str]:
        """Format phase analysis section matching the UI display.
        
        Args:
            summary: GameSummary instance.
            white_name: White player name.
            black_name: Black player name.
            
        Returns:
            List of formatted lines.
        """
        lines = []
        lines.append("Phase Analysis")
        lines.append("-" * 15)
        
        if summary.opening_end > 0:
            lines.append(f"\nOpening ends at move {summary.opening_end}")
        if summary.middlegame_end > 0:
            lines.append(f"Middlegame ends at move {summary.middlegame_end}")
        if summary.endgame_type:
            lines.append(f"Endgame type: {summary.endgame_type}")
        
        if summary.white_opening:
            lines.append(f"\n{white_name} (White):")
            lines.extend(SummaryTextFormatter._format_player_phases(
                summary.white_opening, summary.white_middlegame, summary.white_endgame,
                summary.opening_end, summary.middlegame_end, summary.endgame_type
            ))
        
        if summary.black_opening:
            lines.append(f"\n{black_name} (Black):")
            lines.extend(SummaryTextFormatter._format_player_phases(
                summary.black_opening, summary.black_middlegame, summary.black_endgame,
                summary.opening_end, summary.middlegame_end, summary.endgame_type
            ))
        
        return lines
    
    @staticmethod
    def _format_player_phases(opening: PhaseStatistics, middlegame: Optional[PhaseStatistics],
                              endgame: Optional[PhaseStatistics], opening_end: int,
                              middlegame_end: int, endgame_type: Optional[str]) -> List[str]:
        """Format phases for a single player.
        
        Args:
            opening: Opening phase statistics.
            middlegame: Middlegame phase statistics.
            endgame: Endgame phase statistics.
            opening_end: Move number where opening ends.
            middlegame_end: Move number where middlegame ends.
            endgame_type: Type of endgame.
            
        Returns:
            List of formatted lines.
        """
        lines = []
        
        # Opening
        move_range = f" (.. move {opening_end})" if opening_end > 0 else ""
        phase_name = f"Opening{move_range}"
        accuracy = "-" if opening.moves == 0 else f"{opening.accuracy:.1f}%" if opening.accuracy is not None else "-"
        acpl = opening.average_cpl if opening.average_cpl is not None else 0.0
        lines.append(f"  {phase_name}:")
        lines.append(f"    Accuracy: {accuracy}")
        lines.append(f"    ACPL: {acpl:.1f}")
        
        # Middlegame
        if middlegame:
            move_range = f" (.. move {middlegame_end})" if middlegame_end > 0 else ""
            phase_name = f"Middlegame{move_range}"
            accuracy = "-" if middlegame.moves == 0 else f"{middlegame.accuracy:.1f}%" if middlegame.accuracy is not None else "-"
            acpl = middlegame.average_cpl if middlegame.average_cpl is not None else 0.0
            lines.append(f"  {phase_name}:")
            lines.append(f"    Accuracy: {accuracy}")
            lines.append(f"    ACPL: {acpl:.1f}")
        
        # Endgame
        if endgame:
            if endgame_type:
                if endgame_type == "Endgame":
                    phase_name = "Endgame\n    (undefined)"
                else:
                    phase_name = f"Endgame\n    ({endgame_type})"
            else:
                phase_name = "Endgame"
            accuracy = "-" if endgame.moves == 0 else f"{endgame.accuracy:.1f}%" if endgame.accuracy is not None else "-"
            acpl = endgame.average_cpl if endgame.average_cpl is not None else 0.0
            lines.append(f"  {phase_name}:")
            lines.append(f"    Accuracy: {accuracy}")
            lines.append(f"    ACPL: {acpl:.1f}")
        
        return lines
    
    @staticmethod
    def format_game_highlights(highlights: List[GameHighlight]) -> List[str]:
        """Format game highlights section matching the UI display.
        
        Args:
            highlights: List of GameHighlight instances.
            
        Returns:
            List of formatted lines.
        """
        lines = []
        lines.append("Game Highlights")
        lines.append("-" * 16)
        
        if highlights:
            for highlight in highlights:
                lines.append(f"\n{highlight.move_notation}: {highlight.description}")
        
        return lines
    
    @staticmethod
    def format_critical_moments(
        summary: GameSummary,
        white_name: str,
        black_name: str,
        config: Optional[Dict[str, Any]] = None,
    ) -> List[str]:
        """Format critical moments section matching the UI display.
        
        Args:
            summary: GameSummary instance.
            white_name: White player name.
            black_name: Black player name.
            config: Optional app config for display caps.
            
        Returns:
            List of formatted lines.
        """
        worst_n, best_n, missed_n = critical_moments_display_counts(config)
        lines = []
        lines.append("Critical Moments")
        lines.append("-" * 17)
        
        if summary.white_top_worst:
            lines.append(f"\n{white_name} (White) - Top {worst_n} Worst Moves:")
            for i, move in enumerate(summary.white_top_worst[:worst_n], 1):
                move_notation = move.move_notation if move.move_notation else "N/A"
                assessment = move.assessment if move.assessment else "N/A"
                cpl = move.cpl if move.cpl is not None else 0.0
                lines.append(
                    _worst_move_line(i, move_notation, assessment, cpl, move, config)
                )
                if move.best_move:
                    lines.append(f"     Best: {move.best_move}")
        
        if summary.white_top_best:
            lines.append(f"\n{white_name} (White) - Top {best_n} Best Moves:")
            for i, move in enumerate(summary.white_top_best[:best_n], 1):
                move_notation = move.move_notation if move.move_notation else "N/A"
                assessment = move.assessment if move.assessment else "N/A"
                lines.append(
                    f"  {i}. {move_notation} ({assessment}, {format_best_move_stat(move)})"
                )

        if getattr(summary, "white_missed_tactics", None):
            lines.append(f"\n{white_name} (White) - Missed Tactics:")
            for i, move in enumerate(summary.white_missed_tactics[:missed_n], 1):
                move_notation = move.move_notation if move.move_notation else "N/A"
                assessment = move.assessment if move.assessment else "N/A"
                lines.append(f"  {i}. {move_notation} ({assessment})")
                missed_line = format_missed_tactic_line(move)
                if missed_line:
                    lines.append(f"     {missed_line}")
        
        if summary.black_top_worst:
            lines.append(f"\n{black_name} (Black) - Top {worst_n} Worst Moves:")
            for i, move in enumerate(summary.black_top_worst[:worst_n], 1):
                move_notation = move.move_notation if move.move_notation else "N/A"
                assessment = move.assessment if move.assessment else "N/A"
                cpl = move.cpl if move.cpl is not None else 0.0
                lines.append(
                    _worst_move_line(i, move_notation, assessment, cpl, move, config)
                )
                if move.best_move:
                    lines.append(f"     Best: {move.best_move}")
        
        if summary.black_top_best:
            lines.append(f"\n{black_name} (Black) - Top {best_n} Best Moves:")
            for i, move in enumerate(summary.black_top_best[:best_n], 1):
                move_notation = move.move_notation if move.move_notation else "N/A"
                assessment = move.assessment if move.assessment else "N/A"
                lines.append(
                    f"  {i}. {move_notation} ({assessment}, {format_best_move_stat(move)})"
                )

        if getattr(summary, "black_missed_tactics", None):
            lines.append(f"\n{black_name} (Black) - Missed Tactics:")
            for i, move in enumerate(summary.black_missed_tactics[:missed_n], 1):
                move_notation = move.move_notation if move.move_notation else "N/A"
                assessment = move.assessment if move.assessment else "N/A"
                lines.append(f"  {i}. {move_notation} ({assessment})")
                missed_line = format_missed_tactic_line(move)
                if missed_line:
                    lines.append(f"     {missed_line}")
        
        return lines

    @staticmethod
    def format_time_economy(
        series: RemainingTimeSeries,
        white_name: str,
        black_name: str,
        config: Dict[str, Any],
    ) -> List[str]:
        """Format remaining-clock rows matching the Time economy chart."""
        labels = config["ui"]["panels"]["detail"]["summary"]["time_economy"]
        clock_cfg = config["clock_time"]
        title = str(labels["title"])
        lines = [title, "-" * len(title)]
        lines.append(
            f"{labels['move_label']:<8}{white_name:>12}{black_name:>12}"
        )
        white = dict(series.white)
        black = dict(series.black)
        plys = sorted(set(white) | set(black))
        if 0 in plys:
            lines.append(
                f"{labels['start_label']:<8}"
                f"{format_clock_time(white.get(0), clock_cfg):>12}"
                f"{format_clock_time(black.get(0), clock_cfg):>12}"
            )
        last_ply = plys[-1] if plys else 0
        for move in range(1, (last_ply + 1) // 2 + 1):
            white_ply = move * 2 - 1
            black_ply = move * 2
            white_value = white.get(white_ply)
            if white_value is None and white_ply - 1 in white:
                white_value = white[white_ply - 1]
            black_value = black.get(black_ply)
            if black_value is None:
                black_value = black.get(white_ply)
            if white_value is None and black_value is None:
                continue
            lines.append(
                f"{move:<8}"
                f"{format_clock_time(white_value, clock_cfg):>12}"
                f"{format_clock_time(black_value, clock_cfg):>12}"
            )
        return lines
    
    @staticmethod
    def format_section(
        summary: GameSummary,
        section_name: str,
        white_name: str,
        black_name: str,
        config: Optional[Dict[str, Any]] = None,
        clock: Optional[GameSummaryClock] = None,
        time_series: Optional[RemainingTimeSeries] = None,
    ) -> str:
        """Format a specific section as text.
        
        Args:
            summary: GameSummary instance.
            section_name: Name of the section to format.
            white_name: White player name.
            black_name: Black player name.
            
        Returns:
            Formatted text string for the section.
        """
        lines = []
        lines.append(section_name)
        lines.append("=" * len(section_name))
        
        if section_name == "Key Statistics":
            # Skip the header line from format_key_statistics
            section_lines = SummaryTextFormatter.format_key_statistics(
                summary, white_name, black_name, clock, config
            )
            lines.extend(section_lines[2:])  # Skip "Key Statistics" and "--------------"
        elif section_name == "Move Classification":
            # Skip the header line from format_move_classification
            section_lines = SummaryTextFormatter.format_move_classification(summary, white_name, black_name)
            lines.extend(section_lines[2:])  # Skip "Move Classification" and "---------------------"
        elif section_name == "Phase Analysis":
            # Skip the header line from format_phase_analysis
            section_lines = SummaryTextFormatter.format_phase_analysis(summary, white_name, black_name)
            lines.extend(section_lines[2:])  # Skip "Phase Analysis" and "---------------"
        elif (
            time_series is not None
            and config is not None
            and section_name == str(config["ui"]["panels"]["detail"]["summary"]["time_economy"]["title"])
        ):
            section_lines = SummaryTextFormatter.format_time_economy(
                time_series, white_name, black_name, config
            )
            lines.extend(section_lines[2:])
        elif section_name == "Game Highlights":
            # Skip the header line from format_game_highlights
            section_lines = SummaryTextFormatter.format_game_highlights(summary.highlights or [])
            lines.extend(section_lines[2:])  # Skip "Game Highlights" and "----------------"
        elif section_name == "Critical Moments":
            # Skip the header line from format_critical_moments
            section_lines = SummaryTextFormatter.format_critical_moments(
                summary, white_name, black_name, config
            )
            lines.extend(section_lines[2:])  # Skip "Critical Moments" and "-----------------"
        
        return "\n".join(lines)
    
    @staticmethod
    def format_full_summary(
        summary: GameSummary,
        white_name: str,
        black_name: str,
        config: Optional[Dict[str, Any]] = None,
        clock: Optional[GameSummaryClock] = None,
        time_series: Optional[RemainingTimeSeries] = None,
    ) -> str:
        """Format the full summary as text.
        
        Args:
            summary: GameSummary instance.
            white_name: White player name.
            black_name: Black player name.
            
        Returns:
            Formatted text string for the entire summary.
        """
        lines = []
        lines.append("Game Summary\n" + "=" * 12 + "\n")
        
        # Add all sections
        lines.extend(SummaryTextFormatter.format_key_statistics(
            summary, white_name, black_name, clock, config
        ))
        lines.append("")
        lines.extend(SummaryTextFormatter.format_move_classification(summary, white_name, black_name))
        lines.append("")
        lines.extend(SummaryTextFormatter.format_phase_analysis(summary, white_name, black_name))
        lines.append("")
        if time_series is not None and config is not None:
            lines.extend(
                SummaryTextFormatter.format_time_economy(
                    time_series, white_name, black_name, config
                )
            )
            lines.append("")
        if summary.highlights:
            lines.extend(SummaryTextFormatter.format_game_highlights(summary.highlights))
            lines.append("")
        lines.extend(SummaryTextFormatter.format_critical_moments(
            summary, white_name, black_name, config
        ))
        
        return "\n".join(lines)

