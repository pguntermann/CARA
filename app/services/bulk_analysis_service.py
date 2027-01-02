"""Service for bulk game analysis without requiring games to be active."""

import io
import os
import chess
import chess.pgn
import time
import threading
from typing import Optional, Dict, Any, List, Tuple, Callable, Iterator
from pathlib import Path
from PyQt6.QtCore import QObject, Qt, pyqtSignal

from app.models.database_model import GameData
from app.models.engine_model import EngineModel
from app.models.move_classification_model import MoveClassificationModel
from app.models.moveslist_model import MoveData
from app.services.game_analysis_engine_service import GameAnalysisEngineService
from app.services.move_analysis_service import MoveAnalysisService
from app.services.brilliant_move_detection_service import run_brilliant_move_detection
from app.services.book_move_service import BookMoveService
from app.services.opening_service import OpeningService
from app.services.analysis_data_storage_service import AnalysisDataStorageService
from app.services.engine_parameters_service import EngineParametersService
from app.services.logging_service import LoggingService
from app.utils.material_tracker import (
    get_captured_piece_letter,
    calculate_material_count,
    count_pieces
)


_BOOK_MOVE_ASSESSMENT = "Book Move"
_BEST_MOVE_ASSESSMENT = "Best Move"
_DEFAULT_MAX_MISSING_BEST_MOVES = 0


class BulkAnalysisService(QObject):
    """Service for analyzing multiple games in bulk without making them active."""
    
    def __init__(self, config: Dict[str, Any], engine_model: EngineModel,
                 opening_service: OpeningService, book_move_service: BookMoveService,
                 classification_model: Optional[MoveClassificationModel] = None,
                 threads_override: Optional[int] = None,
                 movetime_override: Optional[int] = None,
                 brilliant_move_detection: bool = False,
                 auto_game_tagging: bool = True,
                 auto_game_tagging_enabled_tags: Optional[List[str]] = None,
                 update_move_quality_nags: bool = False,
                 on_incomplete_analysis: Optional[Callable[["GameData"], None]] = None) -> None:
        """Initialize bulk analysis service.
        
        Args:
            config: Configuration dictionary.
            engine_model: EngineModel instance.
            opening_service: OpeningService instance.
            book_move_service: BookMoveService instance.
            classification_model: Optional MoveClassificationModel instance for classification settings.
            threads_override: Optional override for engine threads (used for parallel analysis).
            movetime_override: Optional override for movetime in ms.
            brilliant_move_detection: Whether to run brilliancy detection after each game.
            auto_game_tagging: Whether to run auto-tagging after each game.
            auto_game_tagging_enabled_tags: Enabled auto-tag names.
            update_move_quality_nags: Whether to write quality NAGs into the PGN.
            on_incomplete_analysis: Optional callback when a game fails the best-move integrity check.
                Receives the ``GameData`` that failed.
        """
        super().__init__()
        self.config = config
        self.engine_model = engine_model
        self.opening_service = opening_service
        self.book_move_service = book_move_service
        self.classification_model = classification_model
        self._cancelled = False
        self._engine_service: Optional[GameAnalysisEngineService] = None
        self._threads_override = threads_override
        self._movetime_override = movetime_override
        self._brilliant_move_detection = brilliant_move_detection
        self._auto_game_tagging = bool(auto_game_tagging)
        self._auto_game_tagging_enabled_tags = list(auto_game_tagging_enabled_tags or [])
        self._update_move_quality_nags = bool(update_move_quality_nags)
        self._on_incomplete_analysis = on_incomplete_analysis
        # Note: Opening service should be loaded before creating BulkAnalysisService instances
        # to avoid blocking during analysis. We don't load it here to avoid blocking worker threads.
        
        # Get game analysis configuration
        game_analysis_config = config.get("game_analysis", {})
        self.max_depth = game_analysis_config.get("max_depth", 18)
        self.time_limit_ms = game_analysis_config.get("time_limit_per_move_ms", 3000)
        self.max_threads = game_analysis_config.get("max_threads", 6)
        self.progress_update_interval_ms = game_analysis_config.get("progress_update_interval_ms", 500)
        
        # Load classification thresholds
        self._load_classification_thresholds()
    
    @staticmethod
    def calculate_parallel_resources(max_parallel_games: int = 4, 
                                     max_total_threads: Optional[int] = None) -> Tuple[int, List[int]]:
        """Calculate optimal number of parallel games and thread distribution per engine.
        
        This method intelligently splits available CPU resources across multiple
        engine instances for parallel game analysis. It distributes threads dynamically
        to maximize utilization, using only the max_total_threads setting from the
        bulk analysis dialog, ignoring the engine's normal thread configuration.
        
        Args:
            max_parallel_games: Maximum number of parallel games to allow (default: 4).
            max_total_threads: Optional maximum total threads to use across all parallel games (None = unlimited).
            
        Returns:
            Tuple of (parallel_games, threads_per_engine_list).
            - parallel_games: Number of games to analyze in parallel
            - threads_per_engine_list: List of thread counts, one per parallel game (may vary to use all threads)
        """
        # Get available CPU cores
        # If max_total_threads is provided, use it instead of available cores
        if max_total_threads is not None:
            available_cores = max_total_threads
        else:
            available_cores = os.cpu_count() or 4  # Fallback to 4 if detection fails
        
        # Determine number of parallel games (limited by max_parallel_games)
        max_parallel = min(max_parallel_games, available_cores)
        
        # Ensure at least 1 parallel game
        if max_parallel < 1:
            max_parallel = 1
        
        # Distribute threads dynamically to use all available cores
        # Some games may get more threads than others if cores don't divide evenly
        threads_per_engine_list = []
        base_threads = available_cores // max_parallel
        remainder = available_cores % max_parallel
        
        # Distribute base threads to all games
        for i in range(max_parallel):
            threads = base_threads
            # Distribute remainder threads to first 'remainder' games
            if i < remainder:
                threads += 1
            threads_per_engine_list.append(threads)
        
        return (max_parallel, threads_per_engine_list)
    
    def _load_classification_thresholds(self) -> None:
        """Load classification thresholds from model or config."""
        brilliant_criteria = self.config.get("game_analysis", {}).get("brilliant_criteria", {})
        if self.classification_model:
            self.good_move_max_cpl = self.classification_model.good_move_max_cpl
            self.inaccuracy_max_cpl = self.classification_model.inaccuracy_max_cpl
            self.mistake_max_cpl = self.classification_model.mistake_max_cpl
            self.shallow_depth_min = self.classification_model.shallow_depth_min
            self.shallow_depth_max = self.classification_model.shallow_depth_max
            self.min_depths_show_error = self.classification_model.min_depths_show_error
            self.shallow_error_classifications = self.classification_model.shallow_error_classifications
            self.candidate_selection = self.classification_model.candidate_selection
            self.exclude_already_winning_enabled = bool(
                getattr(self.classification_model, "exclude_already_winning_enabled", True)
            )
            try:
                self.exclude_already_winning_threshold_cpl = int(
                    getattr(self.classification_model, "exclude_already_winning_threshold_cpl", 600)
                )
            except Exception:
                self.exclude_already_winning_threshold_cpl = 600
        else:
            # Fallback to config defaults
            classification_config = self.config.get("game_analysis", {}).get("move_classification", {})
            self.good_move_max_cpl = classification_config.get("good_move_max_cpl", 50)
            self.inaccuracy_max_cpl = classification_config.get("inaccuracy_max_cpl", 100)
            self.mistake_max_cpl = classification_config.get("mistake_max_cpl", 200)
            self.shallow_depth_min = classification_config.get("shallow_depth_min", 3)
            self.shallow_depth_max = classification_config.get("shallow_depth_max", 7)
            self.min_depths_show_error = brilliant_criteria.get("min_depths_show_error", 3)
            self.shallow_error_classifications = brilliant_criteria.get("shallow_error_classifications", ["Mistake", "Blunder", "Miss"])
            self.candidate_selection = brilliant_criteria.get("candidate_selection", "best_move_only")
            self.exclude_already_winning_enabled = bool(
                brilliant_criteria.get("exclude_already_winning_enabled", True)
            )
            try:
                self.exclude_already_winning_threshold_cpl = int(
                    brilliant_criteria.get("exclude_already_winning_threshold_cpl", 600)
                )
            except Exception:
                self.exclude_already_winning_threshold_cpl = 600
    
    def cancel(self) -> None:
        """Cancel the current analysis."""
        self._cancelled = True
        if self._engine_service:
            self._engine_service.stop_analysis()
            # Note: cleanup() is called in finally block, not here
    
    def cleanup(self) -> None:
        """Cleanup engine service after analysis completes normally."""
        if self._engine_service:
            self._engine_service.cleanup()
            self._engine_service = None

    @staticmethod
    def format_game_label(game: Optional[GameData]) -> str:
        """Short identity line for dialogs and logs, e.g. ``game Nr. 48 Kramnik - Carlsen 1-0 (...)``."""
        if game is None:
            return "game Nr. ? Unknown - Unknown * (????.??.?? - 0 moves)"
        number = getattr(game, "game_number", None)
        if number is None or number == "":
            number = "?"
        white = str(getattr(game, "white", "") or "").strip() or "Unknown"
        black = str(getattr(game, "black", "") or "").strip() or "Unknown"
        result = str(getattr(game, "result", "") or "").strip() or "*"
        date = str(getattr(game, "date", "") or "").strip() or "????.??.??"
        try:
            moves = int(getattr(game, "moves", 0) or 0)
        except (TypeError, ValueError):
            moves = 0
        return f"game Nr. {number} {white} - {black} {result} ({date} - {moves} moves)"

    @staticmethod
    def iter_integrity_plies(
        moves_data: List[Dict[str, Any]],
        analyzed_moves: List[MoveData],
    ) -> Iterator[Dict[str, Any]]:
        """Yield per-ply integrity rows (played SAN, assessment, best SAN, missing flag)."""
        for move_info in moves_data:
            move_number = int(move_info.get("move_number") or 0)
            is_white_move = bool(move_info.get("is_white_move"))
            expected_san = str(move_info.get("move_san") or "").strip()
            row_index = move_number - 1
            played = ""
            assess = ""
            best = ""
            skipped = False
            if row_index < 0 or row_index >= len(analyzed_moves):
                skipped = True
            else:
                move_data = analyzed_moves[row_index]
                if is_white_move:
                    played = (move_data.white_move or "").strip()
                    assess = (move_data.assess_white or "").strip()
                    best = (move_data.best_white or "").strip()
                else:
                    played = (move_data.black_move or "").strip()
                    assess = (move_data.assess_black or "").strip()
                    best = (move_data.best_black or "").strip()
                if not played:
                    skipped = True

            if skipped:
                missing = True
            elif assess in (_BOOK_MOVE_ASSESSMENT, _BEST_MOVE_ASSESSMENT):
                missing = False
            else:
                missing = not best

            yield {
                "move_number": move_number,
                "is_white_move": is_white_move,
                "played": played or expected_san,
                "assess": assess,
                "best": best,
                "missing": missing,
                "skipped": skipped,
            }

    @staticmethod
    def missing_best_move_threshold(config: Optional[Dict[str, Any]] = None) -> int:
        """Return how many missing best-move SANs are allowed before aborting the game."""
        dialog = (
            (config or {})
            .get("ui", {})
            .get("dialogs", {})
            .get("bulk_analysis_dialog", {})
        )
        raw = (dialog.get("integrity_check") or {}).get(
            "max_missing_best_moves", _DEFAULT_MAX_MISSING_BEST_MOVES
        )
        try:
            return max(0, int(raw))
        except (TypeError, ValueError):
            return _DEFAULT_MAX_MISSING_BEST_MOVES

    @staticmethod
    def count_missing_best_moves(
        moves_data: List[Dict[str, Any]],
        analyzed_moves: List[MoveData],
    ) -> int:
        """Count non-book, non-best plies that have no best-move SAN (including skipped plies)."""
        return sum(1 for ply in BulkAnalysisService.iter_integrity_plies(moves_data, analyzed_moves) if ply["missing"])

    @staticmethod
    def format_integrity_fail_dump(
        game: Optional[GameData],
        moves_data: List[Dict[str, Any]],
        analyzed_moves: List[MoveData],
    ) -> str:
        """Plain-text dump of every ply, marking those missing a best-move SAN."""
        plies = list(BulkAnalysisService.iter_integrity_plies(moves_data, analyzed_moves))
        missing_count = sum(1 for ply in plies if ply["missing"])
        lines = [
            "BulkAnalysis integrity fail dump: "
            f"{BulkAnalysisService.format_game_label(game)} "
            f"missing={missing_count}/{len(plies)}"
        ]
        for ply in plies:
            dots = "." if ply["is_white_move"] else "..."
            played = ply["played"] or "-"
            assess = ply["assess"] or "-"
            best = ply["best"] or "-"
            if ply["skipped"]:
                flag = " [SKIPPED]"
            elif ply["missing"]:
                flag = " [MISSING_BEST]"
            else:
                flag = ""
            lines.append(
                f"  {ply['move_number']}{dots} {played}  assess={assess}  best={best}{flag}"
            )
        return "\n".join(lines)

    def _dump_integrity_fail_enabled(self) -> bool:
        debug = (self.config or {}).get("debug") or {}
        return bool(debug.get("dump_bulkanalysis_integrity_fail", False))

    def _handle_incomplete_analysis(
        self,
        game: GameData,
        missing_count: int,
        total_plies: int,
        moves_data: List[Dict[str, Any]],
        analyzed_moves: List[MoveData],
    ) -> None:
        """Log and notify the bulk run that this game's analysis is not safe to store."""
        label = self.format_game_label(game)
        try:
            LoggingService.get_instance().warning(
                "Bulk analysis halted: incomplete best-move data "
                f"({label}; missing={missing_count}, plies={total_plies}; possible OS standby)"
            )
        except Exception:
            pass
        if self._dump_integrity_fail_enabled():
            try:
                LoggingService.get_instance().debug(
                    self.format_integrity_fail_dump(game, moves_data, analyzed_moves)
                )
            except Exception:
                pass
        if self._on_incomplete_analysis:
            self._on_incomplete_analysis(game)

    def _perform_brilliant_move_detection_bulk(
        self,
        move_infos: List[Dict[str, Any]],
        analyzed_moves: List[MoveData],
        progress_callback=None,
        total_moves: int = 0,
    ) -> None:
        """Run brilliancy detection on analyzed moves (bulk analysis) via shared orchestrator."""
        if not move_infos or not analyzed_moves:
            return
        engine_assignment = self.engine_model.get_assignment(EngineModel.TASK_BRILLIANCY_DETECTION)
        if engine_assignment is None:
            logging_service = LoggingService.get_instance()
            logging_service.debug("Brilliant move detection skipped: No engine assigned to brilliancy detection task")
            return
        engine = self.engine_model.get_engine(engine_assignment)
        if engine is None or not engine.is_valid:
            return
        
        # Check if engine is incompatible with brilliancy detection
        from app.services.brilliant_move_detection_service import is_engine_incompatible
        if is_engine_incompatible(engine.name, self.config):
            logging_service = LoggingService.get_instance()
            logging_service.warning(f"Brilliant move detection skipped: Engine '{engine.name}' is incompatible")
            return  # Skip silently, no message dialog
        
        engine_path = Path(engine.path) if not isinstance(engine.path, Path) else engine.path
        task_params = EngineParametersService.get_task_parameters_for_engine(engine_path, EngineModel.TASK_BRILLIANCY_DETECTION, self.config)
        time_limit_ms = task_params.get("movetime", self.time_limit_ms)
        max_threads = task_params.get("threads") or self.max_threads
        engine_options = {}
        if max_threads:
            engine_options["Threads"] = max_threads

        def get_move_data(row_index: int):
            if 0 <= row_index < len(analyzed_moves):
                return analyzed_moves[row_index]
            return None

        def on_progress(msg: str) -> None:
            if progress_callback:
                progress_callback(total_moves - 1, total_moves, 0, True, msg, None)

        run_brilliant_move_detection(
            move_infos=move_infos,
            get_move_data=get_move_data,
            on_brilliant=lambda row_index, is_white_move, assessment_text: None,
            shallow_depth_min=self.shallow_depth_min,
            shallow_depth_max=self.shallow_depth_max,
            min_depths_show_error=self.min_depths_show_error,
            good_move_max_cpl=self.good_move_max_cpl,
            inaccuracy_max_cpl=self.inaccuracy_max_cpl,
            mistake_max_cpl=self.mistake_max_cpl,
            exclude_already_winning_enabled=getattr(self, "exclude_already_winning_enabled", True),
            exclude_already_winning_threshold_cpl=getattr(self, "exclude_already_winning_threshold_cpl", 600),
            engine_path=engine_path,
            time_limit_ms=time_limit_ms,
            max_threads=max_threads,
            engine_name=engine.name,
            engine_options=engine_options,
            config=self.config,
            error_classifications=self.shallow_error_classifications,
            candidate_selection=self.candidate_selection,
            on_progress=on_progress,
            is_cancelled=lambda: self._cancelled,
        )

    def analyze_game(self, game: GameData, progress_callback=None) -> bool:
        """Analyze a single game without making it active.
        
        Args:
            game: GameData instance to analyze.
            progress_callback: Optional callback function(game_move_index, total_moves, current_move_number, is_white_move, status_message, engine_info).
                              game_move_index: 0-based index of current move being analyzed
                              total_moves: Total number of moves in game
                              current_move_number: Current move number (1, 2, 3, etc.)
                              is_white_move: True if analyzing white move, False for black
                              status_message: Status message string
                              engine_info: Optional dict with engine info (depth, centipawns, engine_name, threads, elapsed_ms)
            
        Returns:
            True if analysis succeeded, False otherwise.
        """
        if self._cancelled:
            return False
        
        try:
            # Extract moves from game
            moves_data = self._extract_moves_for_analysis(game)
            if not moves_data:
                if progress_callback:
                    progress_callback(0, 0, 0, True, "No moves found in game")
                return False
            
            total_moves = len(moves_data)
            
            # Initialize engine service if needed
            if not self._engine_service or not self._engine_service.analysis_thread or not self._engine_service.analysis_thread.isRunning():
                if not self._initialize_engine_service():
                    if progress_callback:
                        progress_callback(0, total_moves, 0, True, "Failed to initialize engine")
                    return False
            
            # Analyze each move
            analyzed_moves: List[MoveData] = []
            previous_eval = 0.0
            previous_is_mate = False
            previous_mate_moves = 0
            
            # Store best move info from previous position analysis (position after move N = position before move N+1)
            cached_best_move_info = None  # (best_move_eval, best_move_is_mate, best_mate_moves, best_move_san, pv2_move_san, pv3_move_san, pv2_score, pv3_score, pv2_score_black, pv3_score_black, depth)
            
            # Track opening information (for repeat indicator)
            last_known_eco = None
            last_known_opening_name = None
            previous_move_eco = None
            previous_move_opening_name = None
            opening_repeat_indicator = self.config.get('resources', {}).get('opening_repeat_indicator', '*')
            move_infos_for_brilliancy: List[Dict[str, Any]] = []

            for move_index, move_info in enumerate(moves_data):
                if self._cancelled:
                    return False
                
                move_number = move_info["move_number"]
                is_white_move = move_info["is_white_move"]
                
                # Update progress (will be updated with engine info when analysis starts)
                if progress_callback:
                    status = f"Analyzing move {move_index + 1}/{total_moves} (Move {move_number}{'W' if is_white_move else 'B'})"
                    progress_callback(move_index, total_moves, move_number, is_white_move, status, None)
                
                # Get best move info: reuse from previous analysis if available, otherwise analyze position before move
                if cached_best_move_info is not None:
                    # Reuse best move info from previous position analysis (position after move N-1 = position before move N)
                    best_move_eval, best_move_is_mate, best_mate_moves, best_move_san, pv2_move_san, pv3_move_san, \
                        pv2_score, pv3_score, pv2_score_black, pv3_score_black, depth, seldepth = cached_best_move_info
                else:
                    # First move: analyze position before move to get best move
                    best_move_result = self._analyze_position(
                        move_info["fen_before"],
                        move_number,
                        is_white_move,
                        progress_callback,
                        move_index,
                        total_moves
                    )
                    
                    if not best_move_result:
                        continue
                    
                    best_move_eval, best_move_is_mate, best_mate_moves, best_move_san, pv2_move_san, pv3_move_san, \
                        pv2_score, pv3_score, pv2_score_black, pv3_score_black, depth, seldepth = best_move_result
                
                # Analyze position after move (to get evaluation AND best move for next iteration)
                eval_result = self._analyze_position(
                    move_info["fen_after"],
                    move_number,
                    is_white_move,
                    progress_callback,
                    move_index,
                    total_moves
                )
                
                if not eval_result:
                    continue
                
                # Extract both evaluation (for current move) and best move info (for next move)
                eval_after, is_mate, mate_moves, best_move_san_next, pv2_move_san_next, pv3_move_san_next, \
                    pv2_score_next, pv3_score_next, pv2_score_black_next, pv3_score_black_next, depth_after, seldepth_after = eval_result
                
                # Cache best move info for next iteration (position after move N = position before move N+1)
                cached_best_move_info = (
                    eval_after, is_mate, mate_moves, best_move_san_next, pv2_move_san_next, pv3_move_san_next,
                    pv2_score_next, pv3_score_next, pv2_score_black_next, pv3_score_black_next, depth_after, seldepth_after
                )

                # Collect move info for brilliancy detection (if enabled)
                move_infos_for_brilliancy.append({
                    **move_info,
                    "eval_before": previous_eval,
                    "eval_after": eval_after,
                    "is_mate_before": previous_is_mate,
                    "mate_moves_before": previous_mate_moves,
                })

                # Calculate CPL
                played_move_san = move_info["move_san"]
                moves_match = MoveAnalysisService.normalize_move(played_move_san) == MoveAnalysisService.normalize_move(best_move_san) if best_move_san else False
                
                cpl = MoveAnalysisService.calculate_cpl(
                    eval_before=previous_eval,
                    eval_after=eval_after,
                    eval_after_best_move=best_move_eval,
                    is_white_move=is_white_move,
                    is_mate=is_mate,
                    is_mate_before=previous_is_mate,
                    is_mate_after_best=best_move_is_mate,
                    mate_moves=mate_moves,
                    mate_moves_before=previous_mate_moves,
                    mate_moves_after_best=best_mate_moves,
                    moves_match=moves_match
                )
                
                # Check if book move
                is_book_move = self.book_move_service.is_book_move(move_info["board_before"], move_info["move"])
                
                # Assess move quality
                classification_thresholds = {
                    "good_move_max_cpl": self.good_move_max_cpl,
                    "inaccuracy_max_cpl": self.inaccuracy_max_cpl,
                    "mistake_max_cpl": self.mistake_max_cpl,
                    "best_move_is_mate": best_move_is_mate
                }
                
                if is_book_move:
                    assess = "Book Move"
                else:
                    assess = MoveAnalysisService.assess_move_quality(
                        cpl, previous_eval, eval_after, move_info, best_move_san, moves_match,
                        classification_thresholds, material_sacrifice=0
                    )
                
                # Calculate PV CPL and gaps. A line exists when the engine reported a move;
                # a score of exactly 0.00 is a real evaluation, not a missing line.
                cpl_2_str = ""
                cpl_3_str = ""
                gap_2_str = ""
                gap_3_str = ""
                if not is_book_move:
                    pv2_ref = pv2_score if is_white_move else pv2_score_black
                    pv3_ref = pv3_score if is_white_move else pv3_score_black
                    cpl_2_str, gap_2_str = MoveAnalysisService.format_pv_alternative(
                        pv2_move_san, pv2_ref, best_move_eval, eval_after, is_white_move
                    )
                    cpl_3_str, gap_3_str = MoveAnalysisService.format_pv_alternative(
                        pv3_move_san, pv3_ref, best_move_eval, eval_after, is_white_move
                    )
                
                # Format evaluation and CPL
                eval_str = MoveAnalysisService.format_evaluation(eval_after, is_mate, mate_moves, is_white_move)
                cpl_str = MoveAnalysisService.format_cpl(cpl) if not is_book_move else ""
                
                # Check if move is in top 3
                played_normalized = MoveAnalysisService.normalize_move(played_move_san)
                is_top3 = MoveAnalysisService.is_move_in_top3(
                    played_normalized, best_move_san, pv2_move_san, pv3_move_san
                ) if not is_book_move else False
                
                # Calculate material and captures
                board_before = move_info["board_before"]
                board_after = move_info["board_after"]
                move = move_info["move"]
                
                white_material_after = calculate_material_count(board_after, is_white=True)
                black_material_after = calculate_material_count(board_after, is_white=False)
                white_pieces = count_pieces(board_after, is_white=True)
                black_pieces = count_pieces(board_after, is_white=False)
                
                # Look up opening information for this position (after the move)
                fen_after = move_info["fen_after"]
                eco, opening_name = None, None
                if self.opening_service:
                    try:
                        # Only lookup if service is loaded (should be pre-loaded before analysis starts)
                        if self.opening_service.is_loaded():
                            eco, opening_name = self.opening_service.get_opening_info(fen_after)
                        # If not loaded, skip lookup to avoid blocking (opening info will be None)
                    except Exception as e:
                        # If opening lookup fails, continue without opening info
                        logging_service = LoggingService.get_instance()
                        logging_service.warning(f"Opening lookup failed: {e}", exc_info=e)
                        eco, opening_name = None, None
                
                # If we found an opening, update our tracking variables
                if eco:
                    last_known_eco = eco
                if opening_name:
                    last_known_opening_name = opening_name
                
                # Use the found opening, or fall back to last known opening if not found
                display_eco = eco if eco else (last_known_eco if last_known_eco else "")
                display_opening_name = opening_name if opening_name else (last_known_opening_name if last_known_opening_name else "")
                
                # Check if this opening is the same as the previous move's opening
                # Compare actual opening values (not display values) to determine if they match
                actual_eco = eco if eco else (last_known_eco if last_known_eco else "")
                actual_opening_name = opening_name if opening_name else (last_known_opening_name if last_known_opening_name else "")
                
                if actual_eco and actual_opening_name and previous_move_eco and previous_move_opening_name:
                    if actual_eco == previous_move_eco and actual_opening_name == previous_move_opening_name:
                        # Same as previous - use repeat indicator
                        display_eco = opening_repeat_indicator
                        display_opening_name = opening_repeat_indicator
                
                # Update previous move tracking for next iteration (use actual values, not display values)
                previous_move_eco = actual_eco if actual_eco else None
                previous_move_opening_name = actual_opening_name if actual_opening_name else None
                
                # Get or create MoveData for this move number
                row_index = move_number - 1
                while len(analyzed_moves) <= row_index:
                    analyzed_moves.append(MoveData(len(analyzed_moves) + 1))
                
                move_data = analyzed_moves[row_index]
                
                # Set opening information
                move_data.eco = display_eco
                move_data.opening_name = display_opening_name
                
                # Update move data
                if is_white_move:
                    move_data.white_move = move_info["move_san"]
                    move_data.eval_white = eval_str
                    move_data.cpl_white = cpl_str
                    move_data.cpl_white_2 = cpl_2_str
                    move_data.cpl_white_3 = cpl_3_str
                    move_data.gap_white_2 = gap_2_str
                    move_data.gap_white_3 = gap_3_str
                    move_data.assess_white = assess
                    if not is_book_move:
                        move_data.best_white = best_move_san
                        move_data.best_white_2 = pv2_move_san
                        move_data.best_white_3 = pv3_move_san
                        move_data.white_depth = depth
                        move_data.white_seldepth = seldepth
                        move_data.white_is_top3 = is_top3
                    else:
                        move_data.best_white = ""
                        move_data.best_white_2 = ""
                        move_data.best_white_3 = ""
                        move_data.gap_white_2 = ""
                        move_data.gap_white_3 = ""
                        move_data.white_depth = 0
                        move_data.white_seldepth = 0
                        move_data.white_is_top3 = False
                    move_data.white_capture = get_captured_piece_letter(board_before, move)
                    move_data.white_material = white_material_after
                    move_data.black_material = black_material_after
                    move_data.white_queens = white_pieces[chess.QUEEN]
                    move_data.white_rooks = white_pieces[chess.ROOK]
                    move_data.white_bishops = white_pieces[chess.BISHOP]
                    move_data.white_knights = white_pieces[chess.KNIGHT]
                    move_data.white_pawns = white_pieces[chess.PAWN]
                    move_data.black_queens = black_pieces[chess.QUEEN]
                    move_data.black_rooks = black_pieces[chess.ROOK]
                    move_data.black_bishops = black_pieces[chess.BISHOP]
                    move_data.black_knights = black_pieces[chess.KNIGHT]
                    move_data.black_pawns = black_pieces[chess.PAWN]
                    move_data.fen_white = board_after.fen()
                else:
                    move_data.black_move = move_info["move_san"]
                    move_data.eval_black = eval_str
                    move_data.cpl_black = cpl_str
                    move_data.cpl_black_2 = cpl_2_str
                    move_data.cpl_black_3 = cpl_3_str
                    move_data.gap_black_2 = gap_2_str
                    move_data.gap_black_3 = gap_3_str
                    move_data.assess_black = assess
                    if not is_book_move:
                        move_data.best_black = best_move_san
                        move_data.best_black_2 = pv2_move_san
                        move_data.best_black_3 = pv3_move_san
                        move_data.black_depth = depth
                        move_data.black_seldepth = seldepth
                        move_data.black_is_top3 = is_top3
                    else:
                        move_data.best_black = ""
                        move_data.best_black_2 = ""
                        move_data.best_black_3 = ""
                        move_data.gap_black_2 = ""
                        move_data.gap_black_3 = ""
                        move_data.black_depth = 0
                        move_data.black_seldepth = 0
                        move_data.black_is_top3 = False
                    move_data.black_capture = get_captured_piece_letter(board_before, move)
                    move_data.white_material = white_material_after
                    move_data.black_material = black_material_after
                    move_data.white_queens = white_pieces[chess.QUEEN]
                    move_data.white_rooks = white_pieces[chess.ROOK]
                    move_data.white_bishops = white_pieces[chess.BISHOP]
                    move_data.white_knights = white_pieces[chess.KNIGHT]
                    move_data.white_pawns = white_pieces[chess.PAWN]
                    move_data.black_queens = black_pieces[chess.QUEEN]
                    move_data.black_rooks = black_pieces[chess.ROOK]
                    move_data.black_bishops = black_pieces[chess.BISHOP]
                    move_data.black_knights = black_pieces[chess.KNIGHT]
                    move_data.black_pawns = black_pieces[chess.PAWN]
                    move_data.fen_black = board_after.fen()
                
                # Update previous evaluation for next move
                previous_eval = eval_after
                previous_is_mate = is_mate
                previous_mate_moves = mate_moves

            if self._cancelled:
                return False

            missing_best = self.count_missing_best_moves(moves_data, analyzed_moves)
            if missing_best > self.missing_best_move_threshold(self.config):
                self._handle_incomplete_analysis(
                    game, missing_best, total_moves, moves_data, analyzed_moves
                )
                if progress_callback:
                    progress_callback(
                        total_moves,
                        total_moves,
                        0,
                        True,
                        "Incomplete analysis results",
                        None,
                    )
                return False

            # Brilliancy detection (if enabled)
            if self._brilliant_move_detection and move_infos_for_brilliancy and analyzed_moves and not self._cancelled:
                t0 = time.perf_counter()
                self._perform_brilliant_move_detection_bulk(
                    move_infos_for_brilliancy, analyzed_moves, progress_callback, total_moves
                )
                try:
                    LoggingService.get_instance().debug(
                        "BulkAnalysis post-step: brilliancy_detection "
                        f"game_number={getattr(game, 'game_number', None)} "
                        f"moves={len(analyzed_moves)} "
                        f"elapsed_ms={(time.perf_counter() - t0) * 1000.0:.1f}"
                    )
                except Exception:
                    pass

            # Post-steps: NAGs → store analysis tag (same order as single-game analysis).
            if analyzed_moves:
                # Game ECO is OpeningService's last named book ply — not the
                # move-table ``*`` display values filled during analysis.
                if self.opening_service:
                    last_opening = self.opening_service.last_opening_for_pgn(game.pgn)
                    if last_opening:
                        game.eco = last_opening.eco

                # Optionally rewrite mainline quality NAGs from assessments (before tag store
                # so the exported PGN keeps both NAGs and a matching analysis snapshot).
                if self._update_move_quality_nags and not self._cancelled:
                    try:
                        from app.services.move_quality_nag_service import MoveQualityNagService

                        t_nag = time.perf_counter()
                        ok = MoveQualityNagService.apply_to_game(game, analyzed_moves)
                        try:
                            LoggingService.get_instance().debug(
                                "BulkAnalysis post-step: update_move_quality_nags "
                                f"game_number={getattr(game, 'game_number', None)} "
                                f"success={bool(ok)} "
                                f"elapsed_ms={(time.perf_counter() - t_nag) * 1000.0:.1f}"
                            )
                        except Exception:
                            pass
                    except Exception as e:
                        LoggingService.get_instance().warning(
                            f"Move quality NAG update skipped due to error: {e}",
                            exc_info=e,
                        )

                t_store = time.perf_counter()
                success = AnalysisDataStorageService.store_analysis_data(
                    game,
                    analyzed_moves,
                    self.config
                )
                try:
                    LoggingService.get_instance().debug(
                        "BulkAnalysis post-step: store_analysis_data "
                        f"game_number={getattr(game, 'game_number', None)} "
                        f"moves={len(analyzed_moves)} "
                        f"pgn_len={len(getattr(game, 'pgn', '') or '')} "
                        f"success={bool(success)} "
                        f"elapsed_ms={(time.perf_counter() - t_store) * 1000.0:.1f}"
                    )
                except Exception:
                    pass

                if success:
                    game.analyzed = True
                    # Auto game tagging (if enabled): derive tags from evaluation curve and phases.
                    if self._auto_game_tagging and not self._cancelled:
                        try:
                            from app.services.game_auto_tagging_service import GameAutoTaggingService

                            t_tag = time.perf_counter()
                            tagging_service = GameAutoTaggingService(self.config)
                            result = tagging_service.detect_tags(
                                analyzed_moves,
                                game_result=getattr(game, "result", None),
                                enabled_tags=self._auto_game_tagging_enabled_tags,
                            )
                            merged = tagging_service.merge_with_existing_tags(
                                getattr(game, "game_tags_raw", "") or "",
                                result.detected_tags,
                            )
                            tagging_service.apply_to_game_data(game, merged)
                            try:
                                LoggingService.get_instance().debug(
                                    "BulkAnalysis post-step: auto_tagging "
                                    f"game_number={getattr(game, 'game_number', None)} "
                                    f"detected={len(getattr(result, 'detected_tags', []) or [])} "
                                    f"elapsed_ms={(time.perf_counter() - t_tag) * 1000.0:.1f}"
                                )
                            except Exception:
                                pass
                        except Exception as e:
                            logging_service = LoggingService.get_instance()
                            logging_service.warning(f"Auto-tagging skipped due to error: {e}", exc_info=e)

                    if progress_callback:
                        progress_callback(total_moves, total_moves, 0, True, f"Analysis complete: {total_moves} moves analyzed", None)
                    return True
                else:
                    if progress_callback:
                        progress_callback(total_moves, total_moves, 0, True, "Failed to store analysis results", None)
                    return False
            else:
                if progress_callback:
                    progress_callback(0, total_moves, 0, True, "No moves analyzed", None)
                return False
        
        except Exception as e:
            if progress_callback:
                progress_callback(0, 0, 0, True, f"Error during analysis: {str(e)}", None)
            return False
    
    def _extract_moves_for_analysis(self, game_data: GameData) -> List[Dict[str, Any]]:
        """Extract moves from game data for analysis.
        
        Args:
            game_data: GameData instance.
            
        Returns:
            List of move dictionaries with position info.
        """
        moves_list = []
        
        try:
            pgn_text = game_data.pgn
            pgn_io = io.StringIO(pgn_text)
            game = chess.pgn.read_game(pgn_io)
            
            if game is None:
                return []
            
            board = game.board()
            move_number = 1
            
            # Iterate through mainline moves
            node = game
            while node.variations:
                # Get the next move in the mainline
                node = node.variation(0)
                move = node.move
                
                if move is None:
                    break
                
                is_white_move = board.turn == chess.WHITE
                
                # Get position before move
                fen_before = board.fen()
                board_before = board.copy()
                
                # Make move
                board.push(move)
                fen_after = board.fen()
                board_after = board.copy()
                
                # Get move SAN
                board.pop()
                move_san = board.san(move)
                board.push(move)
                
                # Store move info
                move_info = {
                    "move_number": move_number,
                    "is_white_move": is_white_move,
                    "move_san": move_san,
                    "move": move,
                    "fen_before": fen_before,
                    "fen_after": fen_after,
                    "board_before": board_before,
                    "board_after": board_after,
                }
                
                moves_list.append(move_info)
                
                # Update move number after black moves
                if not is_white_move:
                    move_number += 1
            
            return moves_list
        
        except Exception as e:
            return []
    
    def _initialize_engine_service(self) -> bool:
        """Initialize the engine service for analysis.
        
        Returns:
            True if initialized successfully, False otherwise.
        """
        # Get engine assignment
        engine_assignment = self.engine_model.get_assignment(EngineModel.TASK_GAME_ANALYSIS)
        if engine_assignment is None:
            return False
        
        engine = self.engine_model.get_engine(engine_assignment)
        if engine is None or not engine.is_valid:
            return False
        
        # Get task-specific parameters
        engine_path = Path(engine.path) if not isinstance(engine.path, Path) else engine.path
        
        task_params = EngineParametersService.get_task_parameters_for_engine(
            engine_path,
            "game_analysis",
            self.config
        )
        
        max_depth = task_params.get("depth", self.max_depth)
        
        # Use movetime override if provided (for bulk analysis), otherwise use normal setting
        if self._movetime_override is not None:
            time_limit_ms = self._movetime_override
        else:
            time_limit_ms = task_params.get("movetime", self.time_limit_ms)
        
        # Use threads override if provided (for parallel analysis), otherwise use normal setting
        if self._threads_override is not None:
            max_threads = self._threads_override
        else:
            max_threads = task_params.get("threads", self.max_threads)
        
        engine_options = {}
        for key, value in task_params.items():
            if key not in ["threads", "depth", "movetime"]:
                engine_options[key] = value
        
        # Initialize engine service
        self._engine_service = GameAnalysisEngineService(
            engine_path,
            max_depth,
            time_limit_ms,
            max_threads,
            engine.name,
            engine_options
        )
        
        if not self._engine_service.start_engine():
            return False
        
        return True
    
    def _analyze_position(self, fen: str, move_number: int, is_white_move: bool, 
                          progress_callback=None, game_move_index: int = 0, total_moves: int = 0) -> Optional[tuple]:
        """Analyze a position and return evaluation.
        
        Args:
            fen: FEN string of position to analyze.
            move_number: Move number for progress reporting.
            is_white_move: True if analyzing white move, False for black.
            progress_callback: Optional callback for progress updates.
            game_move_index: Current move index in game (for progress callback).
            total_moves: Total moves in game (for progress callback).
            
        Returns:
            Tuple of (eval, is_mate, mate_moves, best_move_san, pv2_move_san, pv3_move_san,
                     pv2_score, pv3_score, pv2_score_black, pv3_score_black, depth) or None if failed.
        """
        if not self._engine_service:
            return None
        
        # Create request handle, connect signals, then enqueue.
        handle = self._engine_service.create_analysis_request(fen, move_number, self.progress_update_interval_ms)
        if handle is None:
            return None
        
        # Wait for analysis to complete using signals
        result_container = {"result": None, "completed": False}
        last_progress_info = {"depth": 0, "seldepth": 0, "centipawns": 0.0, "engine_name": "", "threads": 0, "elapsed_ms": 0.0}
        last_progress_time = {"value": None}  # Use dict to allow modification in nested function
        first_progress_received = {"value": False}  # Track if we've received at least one progress update
        done_event = threading.Event()
        
        def on_progress_update(depth, seldepth, centipawns, elapsed_ms, engine_name, threads, move_num, nps):
            """Handle progress update from engine."""
            last_progress_info["depth"] = depth
            last_progress_info["seldepth"] = seldepth
            last_progress_info["centipawns"] = float(centipawns)
            last_progress_info["engine_name"] = engine_name
            last_progress_info["threads"] = threads
            last_progress_info["elapsed_ms"] = elapsed_ms
            last_progress_info["nps"] = nps if nps > 0 else 0
            last_progress_time["value"] = time.time()  # Update progress timestamp
            first_progress_received["value"] = True  # Mark that we've received progress
            
            # Forward to progress callback if provided
            if progress_callback:
                engine_info = {
                    "depth": depth,
                    "seldepth": seldepth,
                    "centipawns": float(centipawns),
                    "engine_name": engine_name,
                    "threads": threads,
                    "elapsed_ms": elapsed_ms,
                    "nps": nps if nps > 0 else 0
                }
                status = f"Analyzing move {game_move_index + 1}/{total_moves} (Move {move_number}{'W' if is_white_move else 'B'})"
                progress_callback(game_move_index, total_moves, move_number, is_white_move, status, engine_info)
        
        def on_complete(centipawns, is_mate, mate_moves, best_move_san, pv1_string, pv2_move_san, pv3_move_san,
                       pv2_score, pv3_score, pv2_score_black, pv3_score_black, depth, seldepth, nps, engine_name):
            result_container["result"] = (
                centipawns, is_mate, mate_moves, best_move_san, pv2_move_san, pv3_move_san,
                pv2_score, pv3_score, pv2_score_black, pv3_score_black, depth, seldepth
            )
            result_container["completed"] = True
            done_event.set()
        
        def on_error(error_message: str):
            result_container["completed"] = True
            done_event.set()
        
        # Connect signals with DirectConnection so we don't need to pump the Qt event loop here.
        handle.progress_update.connect(on_progress_update, type=Qt.ConnectionType.DirectConnection)
        handle.analysis_complete.connect(on_complete, type=Qt.ConnectionType.DirectConnection)
        handle.error_occurred.connect(on_error, type=Qt.ConnectionType.DirectConnection)

        if not self._engine_service.enqueue_analysis_request(handle):
            try:
                handle.progress_update.disconnect(on_progress_update)
                handle.analysis_complete.disconnect(on_complete)
                handle.error_occurred.disconnect(on_error)
            except TypeError:
                pass
            return None
        
        # Wait for completion with progress-based timeout
        start_time = time.time()
        
        # Get actual movetime from engine service (which has the override applied)
        actual_time_limit_ms = self._engine_service.time_limit_ms if self._engine_service else self.time_limit_ms
        
        # Calculate timeouts: progress timeout (no progress for 2x movetime) and absolute max (safety net)
        movetime_seconds = actual_time_limit_ms / 1000.0
        # Progress timeout: no progress for 2x movetime, but minimum 10 seconds to allow engine startup
        # This prevents false timeouts when engines take time to send first progress update
        progress_timeout_seconds = max(movetime_seconds * 2.0, 10.0)
        timeout_buffer_seconds = max(movetime_seconds * 0.2, 5.0)
        absolute_max_timeout_seconds = movetime_seconds + timeout_buffer_seconds
        
        # Log timeout configuration for debugging
        # if hasattr(self._engine_service, 'analysis_thread') and self._engine_service.analysis_thread:
        #     if hasattr(self._engine_service.analysis_thread, 'uci') and self._engine_service.analysis_thread.uci:
        #         self._engine_service.analysis_thread.uci._debug_lifecycle(
        #             "TIMEOUT_CONFIG",
        #             f" (movetime: {actual_time_limit_ms}ms, progress_timeout: {progress_timeout_seconds:.1f}s, absolute_max: {absolute_max_timeout_seconds:.1f}s)"
        #         )
        
        timeout_occurred = False
        
        # Wait until complete without QApplication.processEvents() to avoid Qt re-entrancy/stack overflow.
        while not done_event.is_set() and not self._cancelled:
            elapsed = time.time() - start_time
            
            # Only check progress timeout if we've received at least one progress update
            # Engines may take time to send the first progress update, which is normal
            # Also wait a minimum time after first progress before checking (engines may have gaps between updates)
            if first_progress_received["value"] and last_progress_time["value"]:
                time_since_progress = time.time() - last_progress_time["value"]
                time_since_first_progress = elapsed  # Time since we started waiting
                
                # Only check progress timeout if:
                # 1. We've waited at least 5 seconds since start (allow engine to settle)
                # 2. No progress for extended period (2x movetime, min 10s)
                if time_since_first_progress >= 5.0 and time_since_progress > progress_timeout_seconds:
                    timeout_occurred = True
                    # Log timeout to debug lifecycle if available
                    if hasattr(self._engine_service, 'analysis_thread') and self._engine_service.analysis_thread:
                        if hasattr(self._engine_service.analysis_thread, 'uci') and self._engine_service.analysis_thread.uci:
                            self._engine_service.analysis_thread.uci._debug_lifecycle(
                                "TIMEOUT",
                                f" (progress timeout: no progress for {time_since_progress:.1f}s, elapsed: {elapsed:.1f}s)"
                            )
                    self._engine_service.stop_current_analysis()
                    break
            
            # Check for absolute maximum timeout (safety net)
            if elapsed > absolute_max_timeout_seconds:
                timeout_occurred = True
                # Log timeout to debug lifecycle if available
                if hasattr(self._engine_service, 'analysis_thread') and self._engine_service.analysis_thread:
                    if hasattr(self._engine_service.analysis_thread, 'uci') and self._engine_service.analysis_thread.uci:
                        self._engine_service.analysis_thread.uci._debug_lifecycle(
                            "TIMEOUT",
                            f" (absolute max timeout: {elapsed:.1f}s > {absolute_max_timeout_seconds:.1f}s)"
                        )
                self._engine_service.stop_current_analysis()
                break
            
            done_event.wait(0.01)
        
        # Disconnect signals
        try:
            handle.progress_update.disconnect(on_progress_update)
            handle.analysis_complete.disconnect(on_complete)
            handle.error_occurred.disconnect(on_error)
        except TypeError:
            pass
        
        if self._cancelled:
            return None
        
        # If timeout occurred, try to use partial results
        if timeout_occurred:
            # Check if we have partial results from progress updates
            if last_progress_info["depth"] > 0:
                # Use partial results instead of failing
                # Note: We don't have best move info from progress updates, so use empty strings
                partial_result = (
                    last_progress_info["centipawns"],
                    False,  # is_mate (unknown from partial data)
                    0,      # mate_moves
                    "",     # best_move_san (unknown)
                    "",     # pv2_move_san
                    "",     # pv3_move_san
                    0.0,    # pv2_score
                    0.0,    # pv3_score
                    0.0,    # pv2_score_black
                    0.0,    # pv3_score_black
                    last_progress_info["depth"],
                    last_progress_info["seldepth"]
                )
                return partial_result
            else:
                # No progress data available - return None
                return None
        
        return result_container["result"]
