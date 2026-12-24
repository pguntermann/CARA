"""Game summary service for calculating game statistics from analysis data."""

from typing import Callable, Dict, Any, List, Optional, Tuple
from dataclasses import dataclass
import math

from asteval import Interpreter

from app.models.moveslist_model import MoveData
from app.models.move_classification_model import MoveClassificationModel
from app.services.best_move_ranking import (
    EVAL_IMPROVEMENT_CAP_CP as _EVAL_IMPROVEMENT_CAP_CP,
    display_eval_gain_cp,
    eval_before_cp,
    load_best_move_tactic_rules,
    select_top_best_moves,
)
from app.services.game_highlights.base_rule import GameHighlight
from app.services.logging_service import LoggingService
from app.services.missed_tactic_ranking import (
    format_missed_tactic_line as format_missed_tactic_line,
    load_missed_tactic_rules,
    select_top_missed_tactics,
)


@dataclass
class PlayerStatistics:
    """Statistics for a single player (White or Black)."""
    total_moves: int
    analyzed_moves: int
    book_moves: int
    brilliant_moves: int
    best_moves: int
    good_moves: int
    inaccuracies: int
    mistakes: int
    misses: int
    blunders: int
    average_cpl: float
    median_cpl: float
    min_cpl: float
    max_cpl: float
    accuracy: float
    estimated_elo: int
    best_move_percentage: float
    top3_move_percentage: float
    blunder_rate: float


@dataclass
class PlayerMoveInfo:
    """Color-agnostic move data for one player move (SAN, assessment, CPL, top3)."""
    move_san: str
    assessment: str
    cpl: Optional[str]
    is_top3: bool


@dataclass
class PhaseStatistics:
    """Statistics for a game phase (Opening, Middlegame, Endgame)."""
    moves: int
    average_cpl: float
    accuracy: float
    book_moves: int
    brilliant_moves: int
    best_moves: int
    good_moves: int
    inaccuracies: int
    mistakes: int
    misses: int
    blunders: int


@dataclass
class CriticalMove:
    """Represents a critical move (best or worst)."""
    move_number: int
    move_notation: str
    cpl: float
    assessment: str
    evaluation: str
    best_move: str = ""  # Best alternative move suggested by engine
    eval_improvement: float = 0.0  # Capped mover-perspective CP gain (display; ranking may discount it)
    tip_subtitle: str = ""  # Hover-popup heading under the move notation
    tip_details: tuple[tuple[str, str], ...] = ()  # Hover-popup label/value rows
    tactic_type: str = ""  # Missed-tactic kind (fork, mate, capture, …); empty for best/worst
    under_time_pressure: bool = False  # Worst move played with little remaining clock


def format_cp_gain(gain: float) -> str:
    """Format mover-perspective centipawn gain; negative values display as 0."""
    n = max(0, int(round(float(gain or 0.0))))
    if n == 0:
        return "CP gain: 0"
    return f"CP gain: {n:+d}"


def format_half_move_notation(move_number: int, is_white: bool, san: str) -> str:
    """Display notation for one half-move, e.g. ``12. Nf3`` or ``12. ...Nf6``."""
    text = str(san or "").strip()
    if not text:
        return ""
    if is_white:
        return f"{int(move_number)}. {text}"
    return f"{int(move_number)}. ...{text}"


def format_half_move_tip(
    *,
    assessment: str,
    cpl: str,
    best_move: str,
    description: str = "",
) -> tuple[str, tuple[tuple[str, str], ...]]:
    """Subtitle and detail rows for a linked half-move that is not a ranked critical move."""
    assessment_text = str(assessment or "").strip()
    description_text = str(description or "").strip()
    subtitle = description_text or assessment_text
    details: list[tuple[str, str]] = []
    if description_text and assessment_text:
        details.append(("Assessment", assessment_text))
    cpl_text = str(cpl or "").strip()
    if cpl_text:
        try:
            details.append(("CPL", f"{float(cpl_text):.0f}"))
        except ValueError:
            details.append(("CPL", cpl_text))
    best = str(best_move or "").strip()
    if best:
        details.append(("Best", best))
    return subtitle, tuple(details)


def format_worst_move_tip(
    *,
    assessment: str,
    cpl: float,
    best_move: str,
) -> tuple[str, tuple[tuple[str, str], ...]]:
    """Subtitle and detail rows for a top-worst-move hover."""
    subtitle = str(assessment or "").strip() or "Worst move"
    details: list[tuple[str, str]] = [("CPL", f"{float(cpl):.0f}")]
    best = str(best_move or "").strip()
    if best:
        details.append(("Best", best))
    return subtitle, tuple(details)


def format_best_move_stat(move: "CriticalMove") -> str:
    """Metric shown next to a top-best-move: CP gain for Best/Brilliant, else CPL."""
    assessment = str(getattr(move, "assessment", "") or "")
    if assessment == "Best Move" or assessment.startswith("Brilliant"):
        return format_cp_gain(getattr(move, "eval_improvement", 0.0))
    cpl = getattr(move, "cpl", None)
    n = 0.0 if cpl is None else float(cpl)
    return f"CPL: {n:.0f}"


def critical_moments_display_counts(
    config: Optional[Dict[str, Any]] = None,
) -> Tuple[int, int, int]:
    """Display caps for worst / best / missed-tactics rows in summary UI, clipboard, and PDF.

    Storage caps (especially missed tactics) can be higher so player stats can
    aggregate more occurrences than the summary strip shows.
    """
    cm: Dict[str, Any] = {}
    if isinstance(config, dict):
        raw = (
            config.get("ui", {})
            .get("panels", {})
            .get("detail", {})
            .get("summary", {})
            .get("critical_moments", {})
        )
        if isinstance(raw, dict):
            cm = raw

    def _count(key: str, default: int) -> int:
        try:
            return max(1, int(cm.get(key, default)))
        except (TypeError, ValueError):
            return default

    return (
        _count("worst_count", 3),
        _count("best_count", 3),
        _count("missed_tactics_display_count", 99),
    )


def ply_to_fullmove(ply: int) -> int:
    """Convert 0-based/1-based ply index to full-move number (ply 1→1, 2→1, 3→2, …)."""
    return max(0, (int(ply) + 1) // 2)


@dataclass(frozen=True)
class AccuracyProgressXScale:
    """Piecewise X mapping that compresses book moves before the first scored point.

    Mirrors Chess Recorder's AccuracyProgressXScale: when the first scored full-move
    is ≥ 3, moves ``1…bookEnd`` squeeze into a short strip, then scored moves advance
    one plot unit per full-move.
    """

    first_scored_move: int
    compressed_units: float
    enabled: bool = True

    @property
    def is_compressed(self) -> bool:
        return bool(self.enabled) and self.first_scored_move >= 3

    @property
    def book_end_move(self) -> Optional[int]:
        if not self.is_compressed:
            return None
        return self.first_scored_move - 1

    @property
    def shows_first_scored_axis_label(self) -> bool:
        # Allow labeling the first scored move unless the strip is extremely narrow.
        return self.is_compressed and self.compressed_units >= 0.5

    @staticmethod
    def default_compressed_units(
        first_scored_move: int,
        last_scored_move: int,
        *,
        fraction: float = 0.045,
        min_units: float = 0.55,
        max_units: float = 1.0,
    ) -> float:
        scored_span = max(int(last_scored_move) - int(first_scored_move), 1)
        return min(float(max_units), max(float(min_units), float(scored_span) * float(fraction)))

    @classmethod
    def from_move_numbers(
        cls,
        scored_moves: List[int],
        *,
        enabled: bool = True,
        compressed_units: Optional[float] = None,
        fraction: float = 0.045,
        min_units: float = 0.55,
        max_units: float = 1.0,
    ) -> "AccuracyProgressXScale":
        moves = sorted({int(m) for m in scored_moves if int(m) > 0})
        first = moves[0] if moves else 1
        last = moves[-1] if moves else first
        if compressed_units is None:
            units = cls.default_compressed_units(
                first, last, fraction=fraction, min_units=min_units, max_units=max_units
            )
        else:
            units = max(0.15, float(compressed_units))
        return cls(first_scored_move=first, compressed_units=units, enabled=enabled)

    @classmethod
    def from_curve_points(
        cls,
        white_data: List[Tuple[int, float]],
        black_data: List[Tuple[int, float]],
        *,
        config: Optional[Dict[str, Any]] = None,
    ) -> "AccuracyProgressXScale":
        """Build scale from (ply, accuracy) curve points using summary theme config."""
        chart_cfg: Dict[str, Any] = {}
        if isinstance(config, dict):
            raw = (
                config.get("ui", {})
                .get("panels", {})
                .get("detail", {})
                .get("summary", {})
                .get("accuracy_curve", {})
            )
            if isinstance(raw, dict):
                chart_cfg = raw
        move_numbers = [ply_to_fullmove(ply) for ply, _ in (white_data or [])]
        move_numbers.extend(ply_to_fullmove(ply) for ply, _ in (black_data or []))
        return cls.from_move_numbers(
            move_numbers,
            enabled=bool(chart_cfg.get("opening_compression_enabled", True)),
            fraction=float(chart_cfg.get("opening_compression_fraction", 0.045)),
            min_units=float(chart_cfg.get("opening_compression_min_units", 0.55)),
            max_units=float(chart_cfg.get("opening_compression_max_units", 1.0)),
        )

    def plot_x(self, move_number: int) -> float:
        move_number = int(move_number)
        if not self.is_compressed or self.book_end_move is None:
            return float(move_number)
        book_end = self.book_end_move
        if move_number <= book_end:
            if book_end <= 0:
                return 0.0
            return float(move_number) / float(book_end) * self.compressed_units
        return self.compressed_units + float(move_number - book_end)

    def plot_x_for_ply(self, ply: int) -> float:
        return self.plot_x(ply_to_fullmove(ply))

    def domain(self, max_move_number: int) -> Tuple[float, float]:
        upper = self.plot_x(max(int(max_move_number), self.first_scored_move))
        lower = 0.0 if self.is_compressed else self.plot_x(self.first_scored_move)
        return lower, max(upper, lower + 1.0)

    def axis_marks(
        self, scored_moves: List[int], desired_count: int = 6
    ) -> List[Tuple[float, str]]:
        unique_sorted = sorted({int(m) for m in scored_moves if int(m) > 0})
        if not unique_sorted:
            return []
        lo, hi = unique_sorted[0], unique_sorted[-1]
        marks: List[Tuple[float, str]] = []
        if self.is_compressed and self.book_end_move is not None:
            # Center under the compressed strip so "0...N" reads as the opening span.
            marks.append((self.compressed_units * 0.5, f"0...{self.book_end_move}"))
        for move in self._sample_move_numbers(lo, hi, desired_count):
            if (
                self.is_compressed
                and move == self.first_scored_move
                and not self.shows_first_scored_axis_label
            ):
                continue
            marks.append((self.plot_x(move), str(move)))
        return marks

    @staticmethod
    def filter_overlapping_axis_marks(
        marks: List[Tuple[float, str]],
        *,
        x_to_pixel: Callable[[float], float],
        text_width: Callable[[str], float],
        min_gap_px: float = 6.0,
    ) -> List[Tuple[float, str]]:
        """Drop later labels whose text boxes collide with an earlier one.

        Marks are assumed left-to-right in plot order. The compressed opening
        label is first, so a colliding first-scored move label (e.g. ``11`` next
        to ``0...10``) is skipped while later ticks are kept.
        """
        kept: List[Tuple[float, str]] = []
        last_right: Optional[float] = None
        gap = max(0.0, float(min_gap_px))
        for plot_x, label in marks:
            width = float(text_width(label))
            center = float(x_to_pixel(plot_x))
            left_edge = center - width / 2.0
            right_edge = center + width / 2.0
            if last_right is not None and left_edge < last_right + gap:
                continue
            kept.append((plot_x, label))
            last_right = right_edge
        return kept

    @staticmethod
    def _nice_step(raw_step: int) -> int:
        """Round a raw step up to a readable interval (1, 2, 5, 10, …)."""
        step = max(1, int(raw_step))
        if step <= 1:
            return 1
        magnitude = 10 ** max(0, len(str(step)) - 1)
        for factor in (1, 2, 5, 10):
            candidate = factor * magnitude
            if candidate >= step:
                return candidate
        return step

    @staticmethod
    def _sample_move_numbers(lo: int, hi: int, desired_count: int) -> List[int]:
        """Evenly spaced full-move ticks for the non-compressed chart region.

        Always includes ``lo`` and ``hi``. Intermediate ticks use a uniform nice
        step so labels do not show irregular single-move gaps.
        """
        lo_i, hi_i = int(lo), int(hi)
        if hi_i < lo_i:
            lo_i, hi_i = hi_i, lo_i
        span = hi_i - lo_i
        if span <= 0:
            return [lo_i]
        desired = max(2, int(desired_count))
        if span + 1 <= desired:
            return list(range(lo_i, hi_i + 1))

        raw_step = int(math.ceil(span / float(desired - 1)))
        step = AccuracyProgressXScale._nice_step(raw_step)

        picked: List[int] = [lo_i]
        # Snap intermediates to the step grid (e.g. …, 15, 20, 25, …) while
        # keeping the first scored move as the left endpoint.
        first_mid = ((lo_i // step) + 1) * step
        for move in range(first_mid, hi_i, step):
            if move > lo_i:
                picked.append(move)

        if picked[-1] != hi_i:
            # Drop a trailing intermediate that would crowd the final label.
            if len(picked) > 1 and (hi_i - picked[-1]) < (step * 0.6):
                picked[-1] = hi_i
            else:
                picked.append(hi_i)
        return picked


def accuracy_legend_prefers_bottom(
    samples: List[float],
    *,
    top: float,
    bottom: float,
    legend_band_height: float,
) -> bool:
    """True when the top-right chart corner is busier than the bottom-right.

    Used to flip the White/Black legend away from overlapping series lines.
    """
    if not samples:
        return False
    margin = 4.0
    top_limit = top + legend_band_height + margin
    bottom_start = bottom - legend_band_height - margin
    top_hits = sum(1 for y in samples if y <= top_limit)
    bottom_hits = sum(1 for y in samples if y >= bottom_start)
    if top_hits == bottom_hits:
        avg = sum(samples) / len(samples)
        return avg < (top + bottom) / 2.0
    return top_hits > bottom_hits


@dataclass
class GameSummary:
    """Complete game summary statistics."""
    white_stats: PlayerStatistics
    black_stats: PlayerStatistics
    white_opening: PhaseStatistics
    white_middlegame: PhaseStatistics
    white_endgame: PhaseStatistics
    black_opening: PhaseStatistics
    black_middlegame: PhaseStatistics
    black_endgame: PhaseStatistics
    white_top_worst: List[CriticalMove]
    white_top_best: List[CriticalMove]
    black_top_worst: List[CriticalMove]
    black_top_best: List[CriticalMove]
    white_missed_tactics: List[CriticalMove]
    black_missed_tactics: List[CriticalMove]
    evaluation_data: List[Tuple[int, float]]  # (ply_index, evaluation) pairs
    opening_end: int  # Move number where opening phase ends
    middlegame_end: int  # Move number where middlegame phase ends
    endgame_type: Optional[str]  # Specific endgame type from classifier (e.g. "Pawn", "Rook", "Queen + Two Minor Piece")
    endgame_type_group: Optional[str]  # Group for UI aggregation: "Pawn", "Rook", "Queen", "Minor Piece", "Heavy Piece", "Other", or None
    highlights: List[GameHighlight]  # Game highlights (key moments and facts)
    white_accuracy_curve: List[Tuple[int, float]]  # (ply_index, running accuracy %)
    black_accuracy_curve: List[Tuple[int, float]]  # (ply_index, running accuracy %)


class GameSummaryService:
    """Service for calculating game summary statistics from analysis data."""
    
    def __init__(self, config: Dict[str, Any], classification_model: Optional[MoveClassificationModel] = None) -> None:
        """Initialize the game summary service.
        
        Args:
            config: Configuration dictionary.
            classification_model: Optional MoveClassificationModel instance for classification settings.
        """
        self.config = config
        self.classification_model = classification_model
        
        # Get assessment thresholds from model or config
        if self.classification_model:
            self.good_move_max_cpl = self.classification_model.good_move_max_cpl
            self.inaccuracy_max_cpl = self.classification_model.inaccuracy_max_cpl
            self.mistake_max_cpl = self.classification_model.mistake_max_cpl
        else:
            # Fallback to config if no model provided
            game_analysis_config = config.get('game_analysis', {})
            thresholds = game_analysis_config.get('assessment_thresholds', {})
            self.good_move_max_cpl = thresholds.get('good_move_max_cpl', 50)
            self.inaccuracy_max_cpl = thresholds.get('inaccuracy_max_cpl', 100)
            self.mistake_max_cpl = thresholds.get('mistake_max_cpl', 200)
        
        # Get phase analysis config
        ui_config = config.get('ui', {})
        panel_config = ui_config.get('panels', {}).get('detail', {})
        summary_config = panel_config.get('summary', {})
        phase_config = summary_config.get('phase_analysis', {})
        self.opening_moves = phase_config.get('opening_moves', 15)
        self.endgame_moves = phase_config.get('endgame_moves', 10)
        
        # Get highlights config
        highlights_config = summary_config.get('highlights', {})
        self.highlights_per_phase_limit = highlights_config.get('max_per_phase', 7)
        critical_config = summary_config.get('critical_moments', {})
        self.worst_move_count = max(1, int(critical_config.get('worst_count', 3)))
        self.best_move_count = max(1, int(critical_config.get('best_count', 3)))
        self.missed_tactics_count = max(1, int(critical_config.get('missed_tactics_count', 99)))
        self.missed_tactics_display_count = max(1, int(critical_config.get('missed_tactics_display_count', 99)))
        self._best_move_tactic_rules = None
        self._missed_tactic_rules = None
    
    def _evaluate_formula(self, formula: Optional[str], default_formula: str, value_on_error: Any,
                          clamp_min: Optional[float] = None, clamp_max: Optional[float] = None,
                          additional_functions: Optional[Dict[str, Any]] = None, **kwargs) -> Any:
        """Generic formula evaluation method using asteval.
        
        Args:
            formula: Formula string to evaluate. If None, uses default_formula.
            default_formula: Default formula to use if formula is None or empty.
            value_on_error: Value to return if evaluation fails.
            clamp_min: Optional minimum value to clamp result to.
            clamp_max: Optional maximum value to clamp result to.
            additional_functions: Optional dict of additional functions to add to symtable.
            **kwargs: All available variables for the formula.
            
        Returns:
            Calculated result (clamped if specified).
        """
        formula_to_use = formula if formula else default_formula
        
        try:
            aeval = Interpreter()
            # Set variables in the symtable
            for key, value in kwargs.items():
                aeval.symtable[key] = value
            # Add built-in functions
            aeval.symtable['min'] = min
            aeval.symtable['max'] = max
            aeval.symtable['abs'] = abs
            aeval.symtable['int'] = int
            # Add not() function for logical negation
            aeval.symtable['not'] = lambda x: not x
            # Add additional functions if provided
            if additional_functions:
                for func_name, func in additional_functions.items():
                    aeval.symtable[func_name] = func
            # Evaluate the formula
            result = aeval(formula_to_use)
            if result is None:
                return value_on_error
            # Clamp if specified
            if clamp_min is not None:
                result = max(clamp_min, result)
            if clamp_max is not None:
                result = min(clamp_max, result)
            return result
        except Exception as e:
            # Log error for debugging
            logging_service = LoggingService.get_instance()
            logging_service.error(f"Error evaluating formula: {e}", exc_info=e)
            return value_on_error
    
    def _evaluate_accuracy_formula(self, **kwargs) -> float:
        """Evaluate accuracy formula using asteval.
        
        Args:
            **kwargs: All available variables for the formula.
            
        Returns:
            Calculated accuracy value (0.0 to 100.0).
        """
        game_analysis_config = self.config.get('game_analysis', {})
        accuracy_config = game_analysis_config.get('accuracy_formula', {})
        formula = accuracy_config.get('formula', None)
        value_on_error = accuracy_config.get('value_on_error', 0.0)
        
        # Default formula (current hardcoded one)
        default_formula = "max(5.0, min(100.0, 100.0 - (average_cpl / 3.5)))"
        
        return float(self._evaluate_formula(
            formula=formula,
            default_formula=default_formula,
            value_on_error=value_on_error,
            **kwargs
        ))
    
    def _evaluate_elo_formula(self, **kwargs) -> int:
        """Evaluate ELO formula using asteval.
        
        Args:
            **kwargs: All available variables for the formula.
            
        Returns:
            Calculated ELO value (clamped to >= 0).
        """
        game_analysis_config = self.config.get('game_analysis', {})
        elo_config = game_analysis_config.get('elo_estimation', {})
        formula = elo_config.get('formula', None)
        value_on_error = elo_config.get('value_on_error', 0)
        
        # Default formula (current hardcoded one)
        default_formula = "max(0, int(2800 - (average_cpl * 8.5) - ((blunder_rate * 50 + mistake_rate * 20) * 40)))"
        
        return int(self._evaluate_formula(
            formula=formula,
            default_formula=default_formula,
            value_on_error=value_on_error,
            **kwargs
        ))
    
    def _evaluate_phase_accuracy_formula(self, phase: str, average_cpl_overall: float,
                                       average_cpl_opening: float, average_cpl_middlegame: float,
                                       average_cpl_endgame: float, **kwargs) -> float:
        """Evaluate phase-specific accuracy formula using asteval.
        
        Args:
            phase: Phase name ("opening", "middlegame", or "endgame").
            average_cpl_overall: Overall game average CPL.
            average_cpl_opening: Opening phase average CPL.
            average_cpl_middlegame: Middlegame phase average CPL.
            average_cpl_endgame: Endgame phase average CPL.
            **kwargs: All other available variables for the formula.
            
        Returns:
            Calculated accuracy value (0.0 to 100.0).
        """
        game_analysis_config = self.config.get('game_analysis', {})
        phase_formulas_config = game_analysis_config.get('phase_accuracy_formulas', {})
        
        # Get phase-specific config, fallback to overall accuracy formula if not found
        phase_config = phase_formulas_config.get(phase, {})
        formula = phase_config.get('formula', None)
        value_on_error = phase_config.get('value_on_error', 0.0)
        
        # If no phase-specific formula, fallback to overall accuracy formula
        if not formula:
            accuracy_config = game_analysis_config.get('accuracy_formula', {})
            formula = accuracy_config.get('formula', None)
            if not value_on_error:
                value_on_error = accuracy_config.get('value_on_error', 0.0)
        
        # Default formula (current hardcoded one)
        default_formula = "max(5.0, min(100.0, 100.0 - (average_cpl / 3.5)))"
        
        # Add all CPL variables to kwargs
        kwargs['average_cpl'] = average_cpl_overall  # Overall game CPL
        kwargs['average_cpl_opening'] = average_cpl_opening
        kwargs['average_cpl_middlegame'] = average_cpl_middlegame
        kwargs['average_cpl_endgame'] = average_cpl_endgame
        
        return float(self._evaluate_formula(
            formula=formula,
            default_formula=default_formula,
            value_on_error=value_on_error,
            **kwargs
        ))
    
    def calculate_summary(self, moves: List[MoveData], total_moves: int, game_result: Optional[str] = None) -> GameSummary:
        """Calculate complete game summary from moves data.
        
        Args:
            moves: List of MoveData instances from MovesListModel.
            total_moves: Total number of moves in the game.
            
        Returns:
            GameSummary instance with all calculated statistics.
        """
        logging_service = LoggingService.get_instance()
        logging_service.debug(f"Starting game summary calculation: total_moves={total_moves}, game_result={game_result or 'None'}")
        
        # Determine phase boundaries first (needed for phase statistics and overall formulas)
        opening_end, middlegame_end = self._determine_phase_boundaries(moves, total_moves)
        
        # Count moves per phase (for overall formulas)
        opening_moves_count = 0
        middlegame_moves_count = 0
        endgame_moves_count = 0
        
        for move in moves:
            if not move.white_move and not move.black_move:
                continue
            move_num = move.move_number
            if move_num <= opening_end:
                opening_moves_count += 1
            elif move_num < middlegame_end:
                middlegame_moves_count += 1
            else:
                endgame_moves_count += 1
        
        # Calculate phase-specific CPLs first (needed for overall formulas)
        # Get relevant fields for white
        white_cpl_field = 'cpl_white'
        white_assess_field = 'assess_white'
        # Get relevant fields for black
        black_cpl_field = 'cpl_black'
        black_assess_field = 'assess_black'
        
        # Collect moves for each phase (for both players)
        white_opening_moves: List[MoveData] = []
        white_middlegame_moves: List[MoveData] = []
        white_endgame_moves: List[MoveData] = []
        black_opening_moves: List[MoveData] = []
        black_middlegame_moves: List[MoveData] = []
        black_endgame_moves: List[MoveData] = []
        
        for move in moves:
            move_num = move.move_number
            if move.white_move:
                if move_num <= opening_end:
                    white_opening_moves.append(move)
                elif move_num < middlegame_end:
                    white_middlegame_moves.append(move)
                else:
                    white_endgame_moves.append(move)
            if move.black_move:
                if move_num <= opening_end:
                    black_opening_moves.append(move)
                elif move_num < middlegame_end:
                    black_middlegame_moves.append(move)
                else:
                    black_endgame_moves.append(move)
        
        # Calculate phase-specific CPLs for white and black
        white_average_cpl_opening = self._calculate_phase_average_cpl(white_opening_moves, white_cpl_field, white_assess_field)
        white_average_cpl_middlegame = self._calculate_phase_average_cpl(white_middlegame_moves, white_cpl_field, white_assess_field)
        white_average_cpl_endgame = self._calculate_phase_average_cpl(white_endgame_moves, white_cpl_field, white_assess_field)
        
        black_average_cpl_opening = self._calculate_phase_average_cpl(black_opening_moves, black_cpl_field, black_assess_field)
        black_average_cpl_middlegame = self._calculate_phase_average_cpl(black_middlegame_moves, black_cpl_field, black_assess_field)
        black_average_cpl_endgame = self._calculate_phase_average_cpl(black_endgame_moves, black_cpl_field, black_assess_field)
        
        # Calculate player statistics with all phase information (phase move counts and phase CPLs)
        white_moves = self._extract_player_moves(moves, is_white=True)
        black_moves = self._extract_player_moves(moves, is_white=False)
        white_has_won = 1 if game_result == "1-0" else 0
        white_has_drawn = 1 if (game_result in ("1/2-1/2", "", "*") or not game_result) else 0
        black_has_won = 1 if game_result == "0-1" else 0
        black_has_drawn = 1 if (game_result in ("1/2-1/2", "", "*") or not game_result) else 0
        white_stats = self._calculate_player_statistics(
            white_moves,
            has_won=white_has_won,
            has_drawn=white_has_drawn,
            opening_moves=opening_moves_count,
            middlegame_moves=middlegame_moves_count,
            endgame_moves=endgame_moves_count,
            average_cpl_opening=white_average_cpl_opening,
            average_cpl_middlegame=white_average_cpl_middlegame,
            average_cpl_endgame=white_average_cpl_endgame,
        )
        black_stats = self._calculate_player_statistics(
            black_moves,
            has_won=black_has_won,
            has_drawn=black_has_drawn,
            opening_moves=opening_moves_count,
            middlegame_moves=middlegame_moves_count,
            endgame_moves=endgame_moves_count,
            average_cpl_opening=black_average_cpl_opening,
            average_cpl_middlegame=black_average_cpl_middlegame,
            average_cpl_endgame=black_average_cpl_endgame,
        )
        
        # Classify endgame type - check all moves in the endgame phase to find the most specific type
        endgame_type: Optional[str] = None
        if middlegame_end <= total_moves:
            # Check all moves from middlegame_end onwards to find the most specific endgame type
            # This ensures we catch more specific rules that might match later in the endgame
            for move in moves:
                if move.move_number >= middlegame_end:
                    move_endgame_type = self._classify_endgame_type(move)
                    if move_endgame_type is not None:
                        # If we haven't found a type yet, or if this is more specific than the current one
                        # (more specific = not "Endgame" catch-all)
                        if endgame_type is None:
                            endgame_type = move_endgame_type
                        elif endgame_type == "Endgame" and move_endgame_type != "Endgame":
                            # Found a more specific type, use it
                            endgame_type = move_endgame_type
                        # If we already have a specific type, keep it (don't downgrade to catch-all)
                        elif endgame_type != "Endgame" and move_endgame_type == "Endgame":
                            # Keep the more specific type we already found
                            pass
        
        # Calculate phase statistics for each player (pass overall stats for formulas)
        white_opening, white_middlegame, white_endgame = self._calculate_phase_statistics(
            moves, total_moves, is_white=True, opening_end=opening_end, middlegame_end=middlegame_end,
            average_cpl_overall=white_stats.average_cpl,
            overall_stats=white_stats
        )
        black_opening, black_middlegame, black_endgame = self._calculate_phase_statistics(
            moves, total_moves, is_white=False, opening_end=opening_end, middlegame_end=middlegame_end,
            average_cpl_overall=black_stats.average_cpl,
            overall_stats=black_stats
        )
        
        # Find critical moves
        white_top_worst = self._find_top_worst_moves(moves, is_white=True, count=self.worst_move_count)
        white_top_best = self._find_top_best_moves(moves, is_white=True, count=self.best_move_count)
        black_top_worst = self._find_top_worst_moves(moves, is_white=False, count=self.worst_move_count)
        black_top_best = self._find_top_best_moves(moves, is_white=False, count=self.best_move_count)
        white_missed_tactics = self._find_top_missed_tactics(
            moves, is_white=True, count=self.missed_tactics_count
        )
        black_missed_tactics = self._find_top_missed_tactics(
            moves, is_white=False, count=self.missed_tactics_count
        )
        
        # Extract evaluation data for graph
        evaluation_data = self._extract_evaluation_data(moves)
        white_accuracy_curve, black_accuracy_curve = self._extract_accuracy_curves(moves)
        
        # Detect game highlights
        # Use new highlight detector
        from app.services.game_highlights.rule_registry import RuleRegistry
        from app.services.game_highlights.highlight_detector import HighlightDetector
        from app.services.game_highlight_rules_service import GameHighlightRulesService
        
        highlights_config = self.config.get('ui', {}).get('panels', {}).get('detail', {}).get('summary', {}).get('highlights', {})
        rules_service = GameHighlightRulesService.get_instance()
        rule_config = rules_service.build_registry_config(
            highlights_config.get('rules', {})
        )
        composer = rules_service.get_composer_settings(
            default_max_per_phase=self.highlights_per_phase_limit
        )
        
        rule_registry = RuleRegistry({'rules': rule_config})
        highlight_detector = HighlightDetector(
            {
                'highlights_per_phase_limit': composer.max_per_phase,
                'max_per_move': composer.max_per_move,
                'phase_dedupe_enabled': composer.phase_dedupe_enabled,
                'cross_phase_penalty_enabled': composer.cross_phase_penalty_enabled,
                'cross_phase_penalty': composer.cross_phase_penalty,
                'cross_phase_penalty_min_highlights': composer.cross_phase_penalty_min_highlights,
            },
            rule_registry,
            good_move_max_cpl=self.good_move_max_cpl,
            inaccuracy_max_cpl=self.inaccuracy_max_cpl,
            mistake_max_cpl=self.mistake_max_cpl
        )
        highlights = highlight_detector.detect_highlights(moves, total_moves, opening_end, middlegame_end)
        
        endgame_type_group = self.get_endgame_type_group(endgame_type) if endgame_type else None
        summary = GameSummary(
            white_stats=white_stats,
            black_stats=black_stats,
            white_opening=white_opening,
            white_middlegame=white_middlegame,
            white_endgame=white_endgame,
            black_opening=black_opening,
            black_middlegame=black_middlegame,
            black_endgame=black_endgame,
            white_top_worst=white_top_worst,
            white_top_best=white_top_best,
            black_top_worst=black_top_worst,
            black_top_best=black_top_best,
            white_missed_tactics=white_missed_tactics,
            black_missed_tactics=black_missed_tactics,
            evaluation_data=evaluation_data,
            opening_end=opening_end,
            middlegame_end=middlegame_end,
            endgame_type=endgame_type,
            endgame_type_group=endgame_type_group,
            highlights=highlights,
            white_accuracy_curve=white_accuracy_curve,
            black_accuracy_curve=black_accuracy_curve,
        )
        
        logging_service.debug(f"Completed game summary calculation: opening_end={opening_end}, middlegame_end={middlegame_end}, white_accuracy={white_stats.accuracy:.1f}%, black_accuracy={black_stats.accuracy:.1f}%, endgame_type={endgame_type or 'None'}")
        
        return summary
    
    def _extract_player_moves(self, moves: List[MoveData], is_white: bool) -> List[PlayerMoveInfo]:
        """Extract color-agnostic player move info from MoveData list for one side."""
        if is_white:
            move_field, assess_field, cpl_field, top3_field = (
                "white_move", "assess_white", "cpl_white", "white_is_top3"
            )
        else:
            move_field, assess_field, cpl_field, top3_field = (
                "black_move", "assess_black", "cpl_black", "black_is_top3"
            )
        out: List[PlayerMoveInfo] = []
        for move in moves:
            move_san = getattr(move, move_field, "") or ""
            if not move_san:
                continue
            out.append(PlayerMoveInfo(
                move_san=move_san,
                assessment=getattr(move, assess_field, "") or "",
                cpl=getattr(move, cpl_field, None) or None,
                is_top3=bool(getattr(move, top3_field, False)),
            ))
        return out

    def _calculate_player_statistics(
        self,
        player_moves: List[PlayerMoveInfo],
        has_won: int = 0,
        has_drawn: int = 0,
        opening_moves: int = 0,
        middlegame_moves: int = 0,
        endgame_moves: int = 0,
        average_cpl_opening: float = 0.0,
        average_cpl_middlegame: float = 0.0,
        average_cpl_endgame: float = 0.0,
    ) -> PlayerStatistics:
        """Calculate statistics from a color-agnostic list of player moves.
        
        Args:
            player_moves: List of PlayerMoveInfo (one entry per player move, any color).
            has_won: 1 if the player won (for formula), 0 otherwise.
            has_drawn: 1 if the player drew (for formula), 0 otherwise.
            opening_moves: Total number of moves in opening phase.
            middlegame_moves: Total number of moves in middlegame phase.
            endgame_moves: Total number of moves in endgame phase.
            average_cpl_opening: Opening phase average CPL.
            average_cpl_middlegame: Middlegame phase average CPL.
            average_cpl_endgame: Endgame phase average CPL.
            
        Returns:
            PlayerStatistics instance.
        """
        total_moves = 0
        non_book_moves = 0
        book_moves = 0
        brilliant_moves = 0
        best_moves = 0
        top3_moves = 0
        good_moves = 0
        inaccuracies = 0
        mistakes = 0
        misses = 0
        blunders = 0
        cpl_values: List[float] = []

        for move in player_moves:
            if not move.move_san:
                continue
            total_moves += 1
            assessment = move.assessment
            cpl_str = move.cpl
            is_top3 = move.is_top3

            if is_top3 and assessment != "Book Move":
                top3_moves += 1
            if assessment == "Book Move":
                book_moves += 1
            elif assessment.startswith("Brilliant"):
                brilliant_moves += 1
                non_book_moves += 1
            elif assessment == "Best Move":
                best_moves += 1
                non_book_moves += 1
            elif assessment == "Good Move":
                good_moves += 1
                non_book_moves += 1
            elif assessment == "Inaccuracy":
                inaccuracies += 1
                non_book_moves += 1
            elif assessment == "Mistake":
                mistakes += 1
                non_book_moves += 1
            elif assessment == "Miss":
                misses += 1
                non_book_moves += 1
            elif assessment == "Blunder":
                blunders += 1
                non_book_moves += 1

            if cpl_str and assessment != "Book Move":
                try:
                    cpl_values.append(float(cpl_str))
                except (ValueError, TypeError):
                    pass

        CPL_CAP_FOR_AVERAGE = 500.0
        if cpl_values:
            cpl_values_sorted = sorted(cpl_values)
            capped_cpl_values = [min(cpl, CPL_CAP_FOR_AVERAGE) for cpl in cpl_values]
            average_cpl = sum(capped_cpl_values) / len(capped_cpl_values)
            n = len(cpl_values_sorted)
            if n % 2 == 0:
                median_cpl = (cpl_values_sorted[n // 2 - 1] + cpl_values_sorted[n // 2]) / 2.0
            else:
                median_cpl = cpl_values_sorted[n // 2]
            min_cpl = min(cpl_values)
            max_cpl = max(cpl_values)
        else:
            average_cpl = 0.0
            median_cpl = 0.0
            min_cpl = 0.0
            max_cpl = 0.0

        if total_moves > 0:
            blunder_rate = blunders / total_moves
            mistake_rate = mistakes / total_moves
        else:
            blunder_rate = 0.0
            mistake_rate = 0.0

        accuracy = self._evaluate_accuracy_formula(
            average_cpl=average_cpl,
            average_cpl_opening=average_cpl_opening,
            average_cpl_middlegame=average_cpl_middlegame,
            average_cpl_endgame=average_cpl_endgame,
            total_moves=total_moves,
            non_book_moves=non_book_moves,
            book_moves=book_moves,
            blunders=blunders,
            mistakes=mistakes,
            inaccuracies=inaccuracies,
            misses=misses,
            best_moves=best_moves,
            good_moves=good_moves,
            brilliant_moves=brilliant_moves,
            median_cpl=median_cpl,
            min_cpl=min_cpl,
            max_cpl=max_cpl,
            blunder_rate=blunder_rate,
            mistake_rate=mistake_rate,
            opening_moves=opening_moves,
            middlegame_moves=middlegame_moves,
            endgame_moves=endgame_moves,
            has_won=has_won,
            has_drawn=has_drawn
        )

        estimated_elo = self._evaluate_elo_formula(
            average_cpl=average_cpl,
            average_cpl_opening=average_cpl_opening,
            average_cpl_middlegame=average_cpl_middlegame,
            average_cpl_endgame=average_cpl_endgame,
            total_moves=total_moves,
            non_book_moves=non_book_moves,
            book_moves=book_moves,
            blunders=blunders,
            mistakes=mistakes,
            inaccuracies=inaccuracies,
            misses=misses,
            best_moves=best_moves,
            good_moves=good_moves,
            brilliant_moves=brilliant_moves,
            median_cpl=median_cpl,
            min_cpl=min_cpl,
            max_cpl=max_cpl,
            blunder_rate=blunder_rate,
            mistake_rate=mistake_rate,
            accuracy=accuracy,
            opening_moves=opening_moves,
            middlegame_moves=middlegame_moves,
            endgame_moves=endgame_moves,
            has_won=has_won,
            has_drawn=has_drawn
        )
        
        # Calculate percentages
        # Use non_book_moves as denominator for best_move_percentage and top3_move_percentage
        # since book moves are excluded from the numerator (book moves are typically optimal)
        # Edge case: if all moves are book moves, return 100% (all optimal moves)
        if non_book_moves > 0:
            best_move_percentage = (best_moves / non_book_moves * 100)
            top3_move_percentage = (top3_moves / non_book_moves * 100)
        elif book_moves > 0:
            # All moves were book moves (optimal), so 100%
            best_move_percentage = 100.0
            top3_move_percentage = 100.0
        else:
            # No moves at all
            best_move_percentage = 0.0
            top3_move_percentage = 0.0
        blunder_rate_percentage = (blunders / total_moves * 100) if total_moves > 0 else 0.0
        
        return PlayerStatistics(
            total_moves=total_moves,
            analyzed_moves=non_book_moves,  # Keep field name for backward compatibility
            book_moves=book_moves,
            brilliant_moves=brilliant_moves,
            best_moves=best_moves,
            good_moves=good_moves,
            inaccuracies=inaccuracies,
            mistakes=mistakes,
            misses=misses,
            blunders=blunders,
            average_cpl=average_cpl,
            median_cpl=median_cpl,
            min_cpl=min_cpl,
            max_cpl=max_cpl,
            accuracy=accuracy,
            estimated_elo=estimated_elo,
            best_move_percentage=best_move_percentage,
            top3_move_percentage=top3_move_percentage,
            blunder_rate=blunder_rate_percentage
        )
    
    def _determine_phase_boundaries(self, moves: List[MoveData], total_moves: int) -> Tuple[int, int]:
        """Determine phase boundaries for the game (same for both players).
        
        Args:
            moves: List of MoveData instances.
            total_moves: Total number of moves in the game.
            
        Returns:
            Tuple of (opening_end, middlegame_end) move numbers.
        """
        # Determine opening phase end using new rules:
        # 1. Find last book move (check both white and black)
        # 2. Find first non-pawn capture (check both white and black)
        # 3. Opening ends at: max(last_book_move_number + 1, first_non_pawn_capture_move_number) if non-pawn capture exists
        #    OR opening_moves if no non-pawn capture exists
        last_book_move_number = 0
        first_non_pawn_capture_move_number = 0
        
        for move in moves:
            move_num = move.move_number
            
            # Check if white's move is a book move
            if move.white_move and move.assess_white == "Book Move":
                last_book_move_number = max(last_book_move_number, move_num)
            
            # Check if black's move is a book move
            if move.black_move and move.assess_black == "Book Move":
                last_book_move_number = max(last_book_move_number, move_num)
            
            # Check if white's move has a non-pawn capture
            if move.white_capture and move.white_capture in ["r", "n", "b", "q"]:
                if first_non_pawn_capture_move_number == 0:
                    first_non_pawn_capture_move_number = move_num
            
            # Check if black's move has a non-pawn capture
            if move.black_capture and move.black_capture in ["r", "n", "b", "q"]:
                if first_non_pawn_capture_move_number == 0:
                    first_non_pawn_capture_move_number = move_num
        
        # Determine opening end
        if first_non_pawn_capture_move_number > 0:
            # Non-pawn capture exists - opening ends at max of last book move + 1 and first non-pawn capture
            opening_end = max(last_book_move_number + 1, first_non_pawn_capture_move_number)
        else:
            # No non-pawn capture exists - use move count threshold
            opening_end = self.opening_moves
        
        # Determine middlegame end using the new ruleset
        # Check each move to see if it meets any endgame criteria
        middlegame_end = total_moves + 1  # Default: no endgame (all moves are middlegame)
        
        for move in moves:
            move_num = move.move_number
            
            # Classify endgame type for this position
            # This returns a specific type if it's an endgame, or None if not
            endgame_type = self._classify_endgame_type(move)
            
            # If this position is classified as an endgame (any type), middlegame ends here
            if endgame_type is not None:
                middlegame_end = move_num
                break
        
        return (opening_end, middlegame_end)
    
    def _classify_endgame_type(self, move: MoveData) -> Optional[str]:
        """Classify endgame type based on piece counts.
        
        Args:
            move: MoveData instance with piece counts.
            
        Returns:
            Endgame type string: "Pawn", "Minor Piece", "Rook", "Queen", "Heavy Piece",
            "Asymmetric Heavy Piece", "Strong Material Imbalance", "Transitional" (late middlegame
            with reduced material), "Endgame" (catch-all for simplified positions), or None if not an endgame.
        """
        # Get piece counts for both sides
        w_q = move.white_queens
        w_r = move.white_rooks
        w_b = move.white_bishops
        w_n = move.white_knights
        w_p = move.white_pawns
        
        b_q = move.black_queens
        b_r = move.black_rooks
        b_b = move.black_bishops
        b_n = move.black_knights
        b_p = move.black_pawns
        
        # Calculate non-pawn material (in points, not centipawns)
        # Piece values: Q=9, R=5, B=3, N=3, P=1
        w_non_pawn = w_q * 9 + w_r * 5 + w_b * 3 + w_n * 3
        b_non_pawn = b_q * 9 + b_r * 5 + b_b * 3 + b_n * 3
        
        # Calculate minor pieces (bishops + knights)
        w_minors = w_b + w_n
        b_minors = b_b + b_n
        
        # Rule 1: Pawn-Only Endgame
        # Both sides have no queens, no rooks, no bishops, no knights
        if (w_q == 0 and w_r == 0 and w_b == 0 and w_n == 0 and
            b_q == 0 and b_r == 0 and b_b == 0 and b_n == 0):
            return "Pawn"
        
        # Rule 2: Minor Piece Endgame
        # No queens, no rooks, each side has ≤ 1 minor piece, remaining material ≤ 6 points per side
        if (w_q == 0 and w_r == 0 and b_q == 0 and b_r == 0 and
            w_minors <= 1 and b_minors <= 1 and
            w_non_pawn <= 6 and b_non_pawn <= 6):
            return "Minor Piece"
        
        # Rule 2.75: Two Minor Piece Endgame
        # No queens, no rooks, each side has exactly 2 minor pieces (any combination of bishops/knights)
        # Total non-pawn material per side is ≤ 6 points (2 minors = 6)
        # This catches positions like: bishop pair vs bishop pair, knight pair vs knight pair,
        # bishop + knight vs bishop + knight, etc.
        if (w_q == 0 and w_r == 0 and b_q == 0 and b_r == 0 and
            w_minors == 2 and b_minors == 2 and
            w_non_pawn <= 6 and b_non_pawn <= 6):
            return "Two Minor Piece"
        
        # Rule 2.95: Rook + Two Minor Piece Endgame
        # No queens, exactly 1 rook per side, exactly 2 minor pieces per side (any combination: 2 bishops, 2 knights, or 1 bishop + 1 knight)
        # Total non-pawn material per side is ≤ 11 points (rook = 5 + 2 minors = 6, total = 11)
        # This catches positions like: rook + bishop + knight vs rook + bishop + knight,
        # rook + 2 knights vs rook + 2 knights, rook + 2 bishops vs rook + 2 bishops
        if (w_q == 0 and b_q == 0 and w_r == 1 and b_r == 1 and
            w_minors == 2 and b_minors == 2 and
            w_non_pawn <= 11 and b_non_pawn <= 11):
            return "Rook + Two Minor Piece"
        
        # Rule 2.97: Rook vs Rook (Unequal Minors) Endgame
        # No queens, exactly 1 rook per side
        # One side has exactly 2 minor pieces, the other side has exactly 1 minor piece
        # Material thresholds:
        #   Side with 2 minors: ≤14 non-pawn points (rook = 5 + 2 minors = 6, total = 11, allows up to 14 for flexibility)
        #   Side with 1 minor: ≤10 non-pawn points (rook = 5 + 1 minor = 3, total = 8, allows up to 10 for flexibility)
        # This catches positions like: rook + bishop + knight vs rook + knight,
        # rook + two knights vs rook + bishop, rook + bishop + knight vs rook + bishop
        if (w_q == 0 and b_q == 0 and w_r == 1 and b_r == 1):
            # Check if one side has 2 minors and the other has 1 minor
            if w_minors == 2 and b_minors == 1:
                # White has 2 minors, Black has 1 minor
                if w_non_pawn <= 14 and b_non_pawn <= 10:
                    return "Rook vs Rook (Unequal Minors)"
            elif w_minors == 1 and b_minors == 2:
                # White has 1 minor, Black has 2 minors
                if w_non_pawn <= 10 and b_non_pawn <= 14:
                    return "Rook vs Rook (Unequal Minors)"
        
        # Rule 2.5: Rook vs Minor Piece Endgame
        # No queens, one side has exactly 1 rook, the other side has no rooks but exactly 1 minor piece
        # Total non-pawn material per side is ≤ 8 points
        # This catches positions like: rook + pawns vs bishop + pawns, rook + pawns vs knight + pawns
        if (w_q == 0 and b_q == 0 and
            ((w_r == 1 and b_r == 0 and b_minors == 1 and w_minors == 0) or
             (b_r == 1 and w_r == 0 and w_minors == 1 and b_minors == 0)) and
            w_non_pawn <= 8 and b_non_pawn <= 8):
            return "Rook vs Minor Piece"
        
        # Rule 3: Rook Endgame
        # No queens, at least one rook, each side has ≤ 1 minor piece, total non-pawn material ≤ 10 points per side
        if (w_q == 0 and b_q == 0 and (w_r > 0 or b_r > 0) and
            w_minors <= 1 and b_minors <= 1 and
            w_non_pawn <= 10 and b_non_pawn <= 10):
            return "Rook"
        
        # Rule 3.25: Double Rook Endgame
        # No queens, exactly 2 rooks per side, each side has ≤ 1 minor piece, total non-pawn material ≤ 15 points per side
        # This catches positions like: two rooks vs two rooks, two rooks + one minor vs two rooks + one minor
        if (w_q == 0 and b_q == 0 and w_r == 2 and b_r == 2 and
            w_minors <= 1 and b_minors <= 1 and
            w_non_pawn <= 15 and b_non_pawn <= 15):
            return "Double Rook"
        
        # Rule 3.5: Rook + Minor Piece Endgame
        # No queens, at least one rook, each side has ≤ 1 minor piece, total non-pawn material ≤ 13 points per side
        # This catches positions like: two rooks + one minor vs two rooks + one minor (with pawns)
        # Note: This rule applies to positions that don't match Rule 3.25 (Double Rook Endgame)
        if (w_q == 0 and b_q == 0 and (w_r > 0 or b_r > 0) and
            w_minors <= 1 and b_minors <= 1 and
            w_non_pawn <= 13 and b_non_pawn <= 13):
            return "Rook + Minor Piece"
        
        # Rule 3.75: Heavy Piece Endgame
        # At least one queen per side, at least one rook per side, each side has ≤ 1 minor piece
        # Symmetric minors (both sides have the same minor count) to avoid overlap with Rule 3.7
        # Total non-pawn material per side is ≤ 15 points (increased from 14 to catch edge cases)
        # This catches positions like: queen + rook vs queen + rook + pawns
        if (w_q > 0 and b_q > 0 and w_r > 0 and b_r > 0 and
            w_minors <= 1 and b_minors <= 1 and
            w_minors == b_minors and  # Symmetric minors to avoid overlap with Rule 3.7
            w_non_pawn <= 15 and b_non_pawn <= 15):
            return "Heavy Piece"
        
        # Rule 3.7: Asymmetric Heavy Piece Endgame
        # At least one queen per side
        # Either: both sides have rooks (asymmetric minors), OR only one side has rooks
        # Each side has ≤1 minor piece
        # Thresholds based on piece composition:
        #   - Queen only (no rooks): ≤12 points
        #   - Queen + Rook (no minors): ≤14 points
        #   - Queen + Rook + Minor: ≤17 points
        # This catches positions like: queen + rook vs queen + rook + minor, queen vs queen + rook
        if (w_q > 0 and b_q > 0 and w_minors <= 1 and b_minors <= 1):
            # Case 1: Both sides have rooks (asymmetric minors)
            if (w_r > 0 and b_r > 0 and
                ((w_minors == 0 and b_minors <= 1) or (b_minors == 0 and w_minors <= 1))):
                # Check thresholds based on minor count for each side
                w_threshold_ok = (w_minors == 0 and w_non_pawn <= 14) or (w_minors <= 1 and w_non_pawn <= 17)
                b_threshold_ok = (b_minors == 0 and b_non_pawn <= 14) or (b_minors <= 1 and b_non_pawn <= 17)
                if w_threshold_ok and b_threshold_ok:
                    return "Asymmetric Heavy Piece"
            # Case 2: Only one side has rooks
            elif ((w_r > 0 and b_r == 0) or (w_r == 0 and b_r > 0)):
                # Check thresholds based on piece composition for each side
                # Side with queen only (no rooks): ≤12 points
                # Side with queen + rook: ≤14 points (no minors) or ≤17 points (with minor)
                w_threshold_ok = False
                b_threshold_ok = False
                
                if w_r == 0:
                    # White has queen only (no rooks)
                    w_threshold_ok = w_non_pawn <= 12
                else:
                    # White has queen + rook
                    w_threshold_ok = (w_minors == 0 and w_non_pawn <= 14) or (w_minors <= 1 and w_non_pawn <= 17)
                
                if b_r == 0:
                    # Black has queen only (no rooks)
                    b_threshold_ok = b_non_pawn <= 12
                else:
                    # Black has queen + rook
                    b_threshold_ok = (b_minors == 0 and b_non_pawn <= 14) or (b_minors <= 1 and b_non_pawn <= 17)
                
                if w_threshold_ok and b_threshold_ok:
                    return "Asymmetric Heavy Piece"
        
        # Rule 4: Queen Endgame
        # At least one queen, no rooks, each side has ≤ 1 minor piece, total non-pawn material ≤ 12 points per side
        if ((w_q > 0 or b_q > 0) and w_r == 0 and b_r == 0 and
            w_minors <= 1 and b_minors <= 1 and
            w_non_pawn <= 12 and b_non_pawn <= 12):
            return "Queen"
        
        # Rule 4.5: Queen + Two Minor Piece Endgame
        # At least one queen per side, no rooks, exactly 2 minor pieces per side (any combination: 2 bishops, 2 knights, or 1 bishop + 1 knight)
        # Total non-pawn material per side is ≤ 15 points (queen = 9 + 2 minors = 6, total = 15)
        # This catches positions like: queen + 2 bishops vs queen + 2 bishops,
        # queen + 2 knights vs queen + 2 knights, queen + bishop + knight vs queen + bishop + knight
        if (w_q > 0 and b_q > 0 and w_r == 0 and b_r == 0 and
            w_minors == 2 and b_minors == 2 and
            w_non_pawn <= 15 and b_non_pawn <= 15):
            return "Queen + Two Minor Piece"
        
        # Rule 4.75: Strong Material Imbalance Endgame
        # One side has very low material (≤8 points) while the other side has moderate material (≤30 points)
        # This catches asymmetric endgames where one side is clearly in an endgame situation
        # (trying to convert/defend) even if the other side has more material
        # Examples: 1 rook vs 2 queens, 1 queen vs 2 queens + rooks, etc.
        # Threshold of 30 for the stronger side catches cases like 2 queens + 2 rooks (28 points)
        # while avoiding middlegame positions with excessive material
        if ((w_non_pawn <= 8 and b_non_pawn <= 30) or (b_non_pawn <= 8 and w_non_pawn <= 30)):
            return "Strong Material Imbalance"
        
        # Rule 5: Material Threshold Catch-All
        # Regardless of piece types, if non-pawn material ≤ 15 points per side
        # Only applies if the more specific rules above don't match
        # Threshold increased to ≤15 points to match the highest specific rule threshold
        if w_non_pawn <= 15 and b_non_pawn <= 15:
            # Distinguish between true endgames and transitional positions
            # If queens are present, classify as "Transitional" (late middlegame/transition)
            # True endgames typically have no queens and simplified positions
            if w_q > 0 or b_q > 0:
                return "Transitional"
            else:
                return "Endgame"
        
        # Not an endgame
        return None
    
    # Endgame type -> group key for aggregation/UI (group rows, expand to show types).
    # When adding a new type in _classify_endgame_type, add it here under the right group.
    _ENDGAME_TYPE_GROUP: Dict[str, str] = {
        "Pawn": "Pawn",
        "Minor Piece": "Minor Piece",
        "Two Minor Piece": "Minor Piece",
        "Rook": "Rook",
        "Double Rook": "Rook",
        "Rook + Minor Piece": "Rook",
        "Rook + Two Minor Piece": "Rook",
        "Rook vs Rook (Unequal Minors)": "Rook",
        "Rook vs Minor Piece": "Rook",
        "Queen": "Queen",
        "Queen + Two Minor Piece": "Queen",
        "Heavy Piece": "Heavy Piece",
        "Asymmetric Heavy Piece": "Heavy Piece",
        "Strong Material Imbalance": "Other",
        "Transitional": "Other",
        "Endgame": "Other",
    }

    def get_endgame_type_group(self, raw_type: str) -> str:
        """Return the group key for an endgame type (for grouped UI: one row per group, expand for types).
        
        Args:
            raw_type: Value returned by _classify_endgame_type.
            
        Returns:
            Group key (e.g. "Pawn", "Rook", "Queen", "Minor Piece", "Heavy Piece", "Other").
        """
        return self._ENDGAME_TYPE_GROUP.get(raw_type, "Other")

    def get_endgame_type_group_display_name(self, group_key: str) -> str:
        """Return the display label for a group key (e.g. for tree parent row)."""
        return group_key

    def get_endgame_type_display_name(self, raw_type: str) -> str:
        """Return the display label for an endgame type for use in UI (e.g. player stats).
        
        Centralizes type-to-label mapping so new types added in _classify_endgame_type
        can be given display names in one place. Callers should use this when showing
        endgame type in the UI.
        
        Args:
            raw_type: Value returned by _classify_endgame_type (e.g. "Pawn", "Rook", "Queen").
            
        Returns:
            Label to display (currently the raw type as-is; override here for shorter labels).
        """
        return raw_type
    
    def _calculate_phase_statistics(self, moves: List[MoveData], total_moves: int, 
                                    is_white: bool, opening_end: int, middlegame_end: int,
                                    average_cpl_overall: float,
                                    overall_stats: Optional[PlayerStatistics] = None) -> Tuple[PhaseStatistics, PhaseStatistics, PhaseStatistics]:
        """Calculate statistics for each game phase.
        
        Args:
            moves: List of MoveData instances.
            total_moves: Total number of moves in the game.
            is_white: True for White, False for Black.
            opening_end: Move number where opening phase ends.
            middlegame_end: Move number where middlegame phase ends.
            average_cpl_overall: Overall game average CPL (for use in phase formulas).
            
        Returns:
            Tuple of (opening, middlegame, endgame) PhaseStatistics.
        """
        # Get relevant fields
        if is_white:
            cpl_field = 'cpl_white'
            assess_field = 'assess_white'
            move_field = 'white_move'
        else:
            cpl_field = 'cpl_black'
            assess_field = 'assess_black'
            move_field = 'black_move'
        
        # Collect moves for each phase
        opening_moves: List[MoveData] = []
        middlegame_moves: List[MoveData] = []
        endgame_moves: List[MoveData] = []
        
        for move in moves:
            move_num = move.move_number
            move_str = getattr(move, move_field)
            if not move_str:
                continue
            
            if move_num <= opening_end:
                opening_moves.append(move)
            elif move_num < middlegame_end:
                middlegame_moves.append(move)
            else:
                endgame_moves.append(move)
        
        # Calculate phase-specific CPLs first (needed for all phase formulas)
        average_cpl_opening = self._calculate_phase_average_cpl(opening_moves, cpl_field, assess_field)
        average_cpl_middlegame = self._calculate_phase_average_cpl(middlegame_moves, cpl_field, assess_field)
        average_cpl_endgame = self._calculate_phase_average_cpl(endgame_moves, cpl_field, assess_field)
        
        # Calculate statistics for each phase (pass all CPL values and overall stats for formulas)
        opening = self._calculate_phase_stats(
            opening_moves, cpl_field, assess_field,
            phase="opening",
            average_cpl_overall=average_cpl_overall,
            average_cpl_opening=average_cpl_opening,
            average_cpl_middlegame=average_cpl_middlegame,
            average_cpl_endgame=average_cpl_endgame,
            opening_moves=len(opening_moves),
            middlegame_moves=len(middlegame_moves),
            endgame_moves=len(endgame_moves),
            overall_stats=overall_stats
        )
        middlegame = self._calculate_phase_stats(
            middlegame_moves, cpl_field, assess_field,
            phase="middlegame",
            average_cpl_overall=average_cpl_overall,
            average_cpl_opening=average_cpl_opening,
            average_cpl_middlegame=average_cpl_middlegame,
            average_cpl_endgame=average_cpl_endgame,
            opening_moves=len(opening_moves),
            middlegame_moves=len(middlegame_moves),
            endgame_moves=len(endgame_moves),
            overall_stats=overall_stats
        )
        endgame = self._calculate_phase_stats(
            endgame_moves, cpl_field, assess_field,
            phase="endgame",
            average_cpl_overall=average_cpl_overall,
            average_cpl_opening=average_cpl_opening,
            average_cpl_middlegame=average_cpl_middlegame,
            average_cpl_endgame=average_cpl_endgame,
            opening_moves=len(opening_moves),
            middlegame_moves=len(middlegame_moves),
            endgame_moves=len(endgame_moves),
            overall_stats=overall_stats
        )
        
        return (opening, middlegame, endgame)
    
    def _calculate_phase_average_cpl(self, phase_moves: List[MoveData], cpl_field: str, assess_field: str) -> float:
        """Calculate average CPL for a phase (helper method).
        
        Args:
            phase_moves: List of MoveData instances for this phase.
            cpl_field: Field name for CPL ('cpl_white' or 'cpl_black').
            assess_field: Field name for assessment ('assess_white' or 'assess_black').
            
        Returns:
            Average CPL for this phase (capped at 500.0).
        """
        cpl_values: List[float] = []
        
        for move in phase_moves:
            assessment = getattr(move, assess_field)
            cpl_str = getattr(move, cpl_field)
            
            # Parse CPL (exclude book moves)
            if cpl_str and assessment != "Book Move":
                try:
                    cpl = float(cpl_str)
                    cpl_values.append(cpl)
                except (ValueError, TypeError):
                    pass
        
        # Calculate average CPL (cap at 500.0)
        CPL_CAP_FOR_AVERAGE = 500.0
        if cpl_values:
            capped_cpl_values = [min(cpl, CPL_CAP_FOR_AVERAGE) for cpl in cpl_values]
            return sum(capped_cpl_values) / len(capped_cpl_values)
        else:
            return 0.0
    
    def _calculate_phase_stats(self, phase_moves: List[MoveData], 
                               cpl_field: str, assess_field: str,
                               phase: str = "opening",
                               average_cpl_overall: float = 0.0,
                               average_cpl_opening: float = 0.0,
                               average_cpl_middlegame: float = 0.0,
                               average_cpl_endgame: float = 0.0,
                               opening_moves: int = 0,
                               middlegame_moves: int = 0,
                               endgame_moves: int = 0,
                               overall_stats: Optional[PlayerStatistics] = None) -> PhaseStatistics:
        """Calculate statistics for a single phase.
        
        Args:
            phase_moves: List of MoveData instances for this phase.
            cpl_field: Field name for CPL ('cpl_white' or 'cpl_black').
            assess_field: Field name for assessment ('assess_white' or 'assess_black').
            phase: Phase name ("opening", "middlegame", or "endgame").
            average_cpl_overall: Overall game average CPL.
            average_cpl_opening: Opening phase average CPL.
            average_cpl_middlegame: Middlegame phase average CPL.
            average_cpl_endgame: Endgame phase average CPL.
            opening_moves: Total number of moves in opening phase.
            middlegame_moves: Total number of moves in middlegame phase.
            endgame_moves: Total number of moves in endgame phase.
            
        Returns:
            PhaseStatistics instance.
        """
        moves_count = len(phase_moves)
        book_moves = 0
        brilliant_moves = 0
        best_moves = 0
        good_moves = 0
        inaccuracies = 0
        mistakes = 0
        misses = 0
        blunders = 0
        
        cpl_values: List[float] = []
        
        for move in phase_moves:
            assessment = getattr(move, assess_field)
            cpl_str = getattr(move, cpl_field)
            
            # Count classifications
            if assessment == "Book Move":
                book_moves += 1
            elif assessment.startswith("Brilliant"):
                brilliant_moves += 1
            elif assessment == "Best Move":
                best_moves += 1
            elif assessment == "Good Move":
                good_moves += 1
            elif assessment == "Inaccuracy":
                inaccuracies += 1
            elif assessment == "Mistake":
                mistakes += 1
            elif assessment == "Miss":
                misses += 1
            elif assessment == "Blunder":
                blunders += 1
            
            # Parse CPL (exclude book moves)
            if cpl_str and assessment != "Book Move":
                try:
                    cpl = float(cpl_str)
                    cpl_values.append(cpl)
                except (ValueError, TypeError):
                    pass
        
        # Calculate average CPL for this phase
        # Cap very high CPL values (e.g., from blunders leading to mate) to prevent skewing the average
        CPL_CAP_FOR_AVERAGE = 500.0  # Cap CPL at 500 centipawns for average calculation
        if cpl_values:
            # Cap CPL values when calculating average to prevent extreme outliers from skewing results
            capped_cpl_values = [min(cpl, CPL_CAP_FOR_AVERAGE) for cpl in cpl_values]
            average_cpl = sum(capped_cpl_values) / len(capped_cpl_values)
        else:
            average_cpl = 0.0
        
        # Calculate rates for this phase
        non_book_moves = moves_count - book_moves
        if moves_count > 0:
            blunder_rate = blunders / moves_count
            mistake_rate = mistakes / moves_count
        else:
            blunder_rate = 0.0
            mistake_rate = 0.0
        
        # Calculate accuracy using phase-specific customizable formula
        # Pass phase-specific stats and overall game stats for comparison
        formula_kwargs = {
            'total_moves': moves_count,  # Phase-specific: moves in this phase
            'non_book_moves': non_book_moves,  # Phase-specific
            'book_moves': book_moves,  # Phase-specific
            'blunders': blunders,  # Phase-specific
            'mistakes': mistakes,  # Phase-specific
            'inaccuracies': inaccuracies,  # Phase-specific
            'misses': misses,  # Phase-specific
            'best_moves': best_moves,  # Phase-specific
            'good_moves': good_moves,  # Phase-specific
            'brilliant_moves': brilliant_moves,  # Phase-specific
            'blunder_rate': blunder_rate,  # Phase-specific
            'mistake_rate': mistake_rate,  # Phase-specific
            'opening_moves': opening_moves,
            'middlegame_moves': middlegame_moves,
            'endgame_moves': endgame_moves,
            'has_won': 0,  # Phase stats don't have game result context
            'has_drawn': 0  # Phase stats don't have game result context
        }
        
        # Add overall game statistics if available (for comparison in formulas)
        if overall_stats:
            formula_kwargs['total_moves_overall'] = overall_stats.total_moves
            formula_kwargs['non_book_moves_overall'] = overall_stats.analyzed_moves
            formula_kwargs['book_moves_overall'] = overall_stats.book_moves
            formula_kwargs['blunders_overall'] = overall_stats.blunders
            formula_kwargs['mistakes_overall'] = overall_stats.mistakes
            formula_kwargs['inaccuracies_overall'] = overall_stats.inaccuracies
            formula_kwargs['misses_overall'] = overall_stats.misses
            formula_kwargs['best_moves_overall'] = overall_stats.best_moves
            formula_kwargs['good_moves_overall'] = overall_stats.good_moves
            formula_kwargs['brilliant_moves_overall'] = overall_stats.brilliant_moves
            formula_kwargs['blunder_rate_overall'] = overall_stats.blunder_rate
            # Calculate mistake_rate from overall_stats (not stored as attribute)
            mistake_rate_overall = (overall_stats.mistakes / overall_stats.total_moves) if overall_stats.total_moves > 0 else 0.0
            formula_kwargs['mistake_rate_overall'] = mistake_rate_overall
        
        accuracy = self._evaluate_phase_accuracy_formula(
            phase=phase,
            average_cpl_overall=average_cpl_overall,
            average_cpl_opening=average_cpl_opening,
            average_cpl_middlegame=average_cpl_middlegame,
            average_cpl_endgame=average_cpl_endgame,
            **formula_kwargs
        )
        
        return PhaseStatistics(
            moves=moves_count,
            average_cpl=average_cpl,
            accuracy=accuracy,
            book_moves=book_moves,
            brilliant_moves=brilliant_moves,
            best_moves=best_moves,
            good_moves=good_moves,
            inaccuracies=inaccuracies,
            mistakes=mistakes,
            misses=misses,
            blunders=blunders
        )
    
    def _find_top_worst_moves(self, moves: List[MoveData], is_white: bool, count: int) -> List[CriticalMove]:
        """Find top N worst moves (highest CPL).
        
        Args:
            moves: List of MoveData instances.
            is_white: True for White, False for Black.
            count: Number of moves to return.
            
        Returns:
            List of CriticalMove instances sorted by CPL descending.
        """
        if is_white:
            cpl_field = 'cpl_white'
            assess_field = 'assess_white'
            eval_field = 'eval_white'
            move_field = 'white_move'
            best_field = 'best_white'
        else:
            cpl_field = 'cpl_black'
            assess_field = 'assess_black'
            eval_field = 'eval_black'
            move_field = 'black_move'
            best_field = 'best_black'
        
        critical_moves: List[CriticalMove] = []
        
        for move in moves:
            move_str = getattr(move, move_field)
            if not move_str:
                continue
            
            cpl_str = getattr(move, cpl_field)
            if not cpl_str:
                continue
            
            try:
                cpl = float(cpl_str)
                assessment = getattr(move, assess_field)
                evaluation = getattr(move, eval_field)
                best_move = getattr(move, best_field, "") or ""
                
                # Format move notation (e.g., "23. Qd4")
                move_notation = f"{move.move_number}. {move_str}"
                
                tip_subtitle, tip_details = format_worst_move_tip(
                    assessment=assessment,
                    cpl=cpl,
                    best_move=best_move,
                )
                critical_moves.append(CriticalMove(
                    move_number=move.move_number,
                    move_notation=move_notation,
                    cpl=cpl,
                    assessment=assessment,
                    evaluation=evaluation,
                    best_move=best_move,
                    tip_subtitle=tip_subtitle,
                    tip_details=tip_details,
                ))
            except (ValueError, TypeError):
                continue
        
        # Sort by CPL descending and return top N
        critical_moves.sort(key=lambda x: x.cpl, reverse=True)
        return critical_moves[:count]
    
    def _eval_before_cp(
        self, moves: List[MoveData], index: int, is_white: bool
    ) -> Optional[float]:
        """White-relative eval of the position immediately before this half-move."""
        return eval_before_cp(moves, index, is_white, self._parse_evaluation)

    def _eval_improvement_cp(
        self, moves: List[MoveData], index: int, is_white: bool
    ) -> float:
        """Mover-perspective eval change in centipawns (positive = better for mover).

        Mate-sized jumps are capped so they rank above quiet Best Moves without
        crowding out every other candidate. Ranking may discount this further.
        """
        return display_eval_gain_cp(moves, index, is_white, self._parse_evaluation)

    def _get_best_move_tactic_rules(self):
        """Allowlisted tactic rules for best-move ranking (not the highlight story list)."""
        if self._best_move_tactic_rules is None:
            highlights = (
                self.config.get("ui", {})
                .get("panels", {})
                .get("detail", {})
                .get("summary", {})
                .get("highlights", {})
            )
            self._best_move_tactic_rules = load_best_move_tactic_rules(
                highlights.get("rules", {})
            )
        return self._best_move_tactic_rules

    def _find_top_best_moves(self, moves: List[MoveData], is_white: bool, count: int) -> List[CriticalMove]:
        """Find top N best moves: Brilliant/Best first, then tactics, uniqueness, CPL, gain.

        Book moves are excluded. Fill three slots from Brilliant and Best when
        possible; Good Moves are fillers only. Displayed CP gain is the capped
        eval change; ranking discounts recaptures, search-noise jumps, and
        already-winning positions.
        """
        opening_end, middlegame_end = self._determine_phase_boundaries(
            moves, len(moves)
        )
        ranked = select_top_best_moves(
            moves,
            is_white=is_white,
            count=count,
            parse_eval=self._parse_evaluation,
            good_move_max_cpl=self.good_move_max_cpl,
            inaccuracy_max_cpl=self.inaccuracy_max_cpl,
            mistake_max_cpl=self.mistake_max_cpl,
            opening_end=opening_end,
            middlegame_end=middlegame_end,
            tactic_rules=self._get_best_move_tactic_rules(),
        )
        return [
            CriticalMove(
                move_number=item.move_number,
                move_notation=item.move_notation,
                cpl=item.cpl,
                assessment=item.assessment,
                evaluation=item.evaluation,
                best_move=item.best_move,
                eval_improvement=item.display_gain,
                tip_subtitle=item.tip_subtitle,
                tip_details=item.tip_details,
            )
            for item in ranked
        ]

    def _get_missed_tactic_rules(self):
        """Allowlisted board-tactic rules for missed-PV1 detection (not the highlight story list)."""
        if self._missed_tactic_rules is None:
            highlights = (
                self.config.get("ui", {})
                .get("panels", {})
                .get("detail", {})
                .get("summary", {})
                .get("highlights", {})
            )
            self._missed_tactic_rules = load_missed_tactic_rules(
                highlights.get("rules", {})
            )
        return self._missed_tactic_rules

    def _find_top_missed_tactics(
        self, moves: List[MoveData], is_white: bool, count: int
    ) -> List[CriticalMove]:
        """Find top N missed tactics: mate, named tactic, underdefended capture; then CPL / eval drop.

        Book moves and already-lost desperation positions are excluded. PV1 is
        scored on the before-board; quiet forks with no capture/check still count.
        Bare checks are not listed.
        """
        opening_end, middlegame_end = self._determine_phase_boundaries(
            moves, len(moves)
        )
        ranked = select_top_missed_tactics(
            moves,
            is_white=is_white,
            count=count,
            parse_eval=self._parse_evaluation,
            good_move_max_cpl=self.good_move_max_cpl,
            inaccuracy_max_cpl=self.inaccuracy_max_cpl,
            mistake_max_cpl=self.mistake_max_cpl,
            opening_end=opening_end,
            middlegame_end=middlegame_end,
            tactic_rules=self._get_missed_tactic_rules(),
        )
        return [
            CriticalMove(
                move_number=item.move_number,
                move_notation=item.move_notation,
                cpl=item.cpl,
                assessment=item.assessment,
                evaluation=item.evaluation,
                best_move=item.best_move,
                tip_subtitle=item.tip_subtitle,
                tip_details=item.tip_details,
                tactic_type=item.tactic_type,
            )
            for item in ranked
        ]
    
    def _extract_evaluation_data(self, moves: List[MoveData]) -> List[Tuple[int, float]]:
        """Extract evaluation data for graph (move number, evaluation in centipawns).
        
        Args:
            moves: List of MoveData instances.
            
        Returns:
            List of (move_number, evaluation_centipawns) tuples.
        """
        evaluation_data: List[Tuple[int, float]] = []
        
        # Starting position (move 0, evaluation 0.0)
        evaluation_data.append((0, 0.0))
        
        for move in moves:
            # Get white evaluation
            if move.eval_white:
                eval_cp = self._parse_evaluation(move.eval_white)
                if eval_cp is not None:
                    # White move is at move_number * 2 - 1 (ply index)
                    ply_index = move.move_number * 2 - 1
                    evaluation_data.append((ply_index, eval_cp))
            
            # Get black evaluation
            if move.eval_black:
                eval_cp = self._parse_evaluation(move.eval_black)
                if eval_cp is not None:
                    # Black move is at move_number * 2 (ply index)
                    ply_index = move.move_number * 2
                    evaluation_data.append((ply_index, eval_cp))
        
        return evaluation_data

    def _extract_accuracy_curves(
        self, moves: List[MoveData]
    ) -> Tuple[List[Tuple[int, float]], List[Tuple[int, float]]]:
        """Build running accuracy series for White and Black keyed by ply index.

        Book moves are included in the running prefix (so later accuracy matches
        overall stats) but are omitted from the plotted series — matching Chess
        Recorder — so a long theory stretch does not dominate the X-axis.
        Opening compression is applied at draw time via ``AccuracyProgressXScale``.
        """
        white_prefix: List[PlayerMoveInfo] = []
        black_prefix: List[PlayerMoveInfo] = []
        white_curve: List[Tuple[int, float]] = []
        black_curve: List[Tuple[int, float]] = []

        for move in moves:
            if move.white_move:
                assessment = getattr(move, "assess_white", "") or ""
                white_prefix.append(
                    PlayerMoveInfo(
                        move_san=move.white_move,
                        assessment=assessment,
                        cpl=getattr(move, "cpl_white", None) or None,
                        is_top3=bool(getattr(move, "white_is_top3", False)),
                    )
                )
                if assessment != "Book Move":
                    stats = self._calculate_player_statistics(
                        white_prefix,
                        opening_moves=len(white_prefix),
                        middlegame_moves=0,
                        endgame_moves=0,
                    )
                    white_curve.append((move.move_number * 2 - 1, float(stats.accuracy)))
            if move.black_move:
                assessment = getattr(move, "assess_black", "") or ""
                black_prefix.append(
                    PlayerMoveInfo(
                        move_san=move.black_move,
                        assessment=assessment,
                        cpl=getattr(move, "cpl_black", None) or None,
                        is_top3=bool(getattr(move, "black_is_top3", False)),
                    )
                )
                if assessment != "Book Move":
                    stats = self._calculate_player_statistics(
                        black_prefix,
                        opening_moves=len(black_prefix),
                        middlegame_moves=0,
                        endgame_moves=0,
                    )
                    black_curve.append((move.move_number * 2, float(stats.accuracy)))

        return white_curve, black_curve
    
    def _parse_evaluation(self, eval_str: str) -> Optional[float]:
        """Parse evaluation string to centipawns.
        
        Args:
            eval_str: Evaluation string (e.g., "+1.5", "M3", "-M2").
            
        Returns:
            Evaluation in centipawns, or None if invalid.
        """
        if not eval_str:
            return None
        
        eval_str = eval_str.strip()
        
        # Handle mate notation (M3, -M2, M0, -M0)
        if eval_str.startswith('M') or eval_str.startswith('-M'):
            # Mate positions - use large centipawn values
            # M3 = mate in 3 for white = +30000 centipawns
            # -M2 = mate in 2 for black = -30000 centipawns
            # M0 = checkmate = +30000 or -30000 depending on sign
            try:
                if eval_str.startswith('-M'):
                    mate_moves = int(eval_str[2:])
                    # Negative mate = black winning
                    return -30000.0 + mate_moves  # Closer to mate = higher absolute value
                else:
                    mate_moves = int(eval_str[1:])
                    # Positive mate = white winning
                    return 30000.0 - mate_moves  # Closer to mate = higher absolute value
            except (ValueError, TypeError):
                return None
        
        # Handle regular centipawn evaluation (e.g., "+1.5", "-0.8")
        try:
            pawns = float(eval_str)
            return pawns * 100.0  # Convert to centipawns
        except (ValueError, TypeError):
            return None
    