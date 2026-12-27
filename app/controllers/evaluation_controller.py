"""Evaluation controller for managing position evaluation."""

from pathlib import Path
from typing import Dict, Any, Optional
from PyQt6.QtCore import QTimer

from app.models.evaluation_model import EvaluationModel
from app.services.evaluation_engine_service import EvaluationEngineService
from app.services.progress_service import ProgressService
from app.services.logging_service import LoggingService
from app.controllers.engine_controller import TASK_EVALUATION


class EvaluationController:
    """Controller for managing position evaluation.
    
    This controller orchestrates evaluation operations and manages
    the evaluation model and engine service.
    """
    
    def __init__(self, config: Dict[str, Any], engine_controller, manual_analysis_controller=None) -> None:
        """Initialize the evaluation controller.
        
        Args:
            config: Configuration dictionary.
            engine_controller: EngineController instance for getting evaluation engine.
            manual_analysis_controller: Optional ManualAnalysisController instance for sharing engine.
        """
        self.config = config
        self.engine_controller = engine_controller
        self.manual_analysis_controller = manual_analysis_controller
        self.game_analysis_controller = None
        self.bulk_analysis_controller = None
        
        # Initialize evaluation model
        self.evaluation_model = EvaluationModel()
        
        # Initialize evaluation engine service
        self.evaluation_service = EvaluationEngineService(config)
        
        # Get progress service for status updates
        self.progress_service = ProgressService.get_instance()
        
        # Get max depth for progress calculation.
        # A configured depth of 0 keeps the search unlimited.
        self.max_depth = config.get("ui", {}).get("panels", {}).get("main", {}).get("board", {}).get("evaluation_bar", {}).get("max_depth_evaluation", 25)
        
        # Connect service signals to model
        self.evaluation_service.evaluation_update.connect(self._on_evaluation_update)
        self.evaluation_service.error_occurred.connect(self._on_evaluation_error)
        self.evaluation_service.depth_limit_reached.connect(self._on_depth_limit_reached)
        
        # Get configured thread count for status display
        eval_bar_config = config.get("ui", {}).get("panels", {}).get("main", {}).get("board", {}).get("evaluation_bar", {})
        self.max_threads = eval_bar_config.get("max_threads", None)
        
        # Track if we're using manual analysis data
        self._using_manual_analysis = False
        # Game Analysis, including brilliant-move detection, owns the status bar.
        self._game_analysis_holds_status = False
        # Bulk Analysis owns the status bar until its dialog finishes hiding progress.
        self._bulk_analysis_holds_status = False
        self._stopped_at_max_depth = False
        self._last_fen: str | None = None
        self._last_status_depth = 0
        self._last_status_centipawns = 0.0
        self._last_status_is_mate = False
        self._last_status_mate_moves = 0
        self._last_status_nps = -1
        self._last_status_hashfull = -1
        self._last_status_pv = ""
    
    def get_evaluation_model(self) -> EvaluationModel:
        """Get the evaluation model.
        
        Returns:
            The EvaluationModel instance for observing evaluation state.
        """
        return self.evaluation_model

    def set_game_analysis_controller(self, game_analysis_controller) -> None:
        """Let Game Analysis take the status bar while it is running."""
        self.game_analysis_controller = game_analysis_controller
        if game_analysis_controller is None:
            return
        game_analysis_controller.analysis_started.connect(self._on_game_analysis_started)
        game_analysis_controller.analysis_completed.connect(self._on_game_analysis_finished)
        game_analysis_controller.analysis_cancelled.connect(self._on_game_analysis_finished)

    def _on_game_analysis_started(self) -> None:
        """Keep Evaluation Bar status updates off the status line during Game Analysis."""
        self._game_analysis_holds_status = True

    def _on_game_analysis_finished(self) -> None:
        """Return the status line to the Evaluation Bar after Game Analysis ends."""
        self._game_analysis_holds_status = False
        self._restore_evaluation_status()

    def set_bulk_analysis_controller(self, bulk_analysis_controller) -> None:
        """Let Bulk Analysis take the status bar while it is running."""
        self.bulk_analysis_controller = bulk_analysis_controller
        if bulk_analysis_controller is None:
            return
        bulk_analysis_controller.analysis_started.connect(self._on_bulk_analysis_started)
        bulk_analysis_controller.finished.connect(self._on_bulk_analysis_finished)

    def _on_bulk_analysis_started(self) -> None:
        """Keep Evaluation Bar status updates off the status line during Bulk Analysis."""
        self._bulk_analysis_holds_status = True

    def _on_bulk_analysis_finished(self, _success: bool = False, _message: str = "") -> None:
        """Restore Evaluation Bar status after Bulk Analysis finishes hiding progress."""
        # The bulk analysis dialog sets its completion status and hides progress
        # in its own finished handler. Restore on the next event-loop turn so
        # that hide does not wipe the Evaluation Bar status.
        QTimer.singleShot(0, self._release_bulk_analysis_status)

    def _release_bulk_analysis_status(self) -> None:
        """Give the status line back once the bulk analysis thread has stopped."""
        thread = None
        if self.bulk_analysis_controller is not None:
            thread = self.bulk_analysis_controller.get_analysis_thread()
        if thread is not None and thread.isRunning():
            try:
                thread.finished.disconnect(self._on_bulk_analysis_thread_finished)
            except TypeError:
                pass
            thread.finished.connect(self._on_bulk_analysis_thread_finished)
            if not thread.isRunning():
                QTimer.singleShot(0, self._release_bulk_analysis_status)
            return
        self._bulk_analysis_holds_status = False
        self._restore_evaluation_status()

    def _on_bulk_analysis_thread_finished(self) -> None:
        """Finish the Bulk Analysis status handoff after the worker thread exits."""
        QTimer.singleShot(0, self._release_bulk_analysis_status)

    def _progress_status_reserved(self) -> bool:
        """True when another task should keep the shared status line and progress bar."""
        if self._using_manual_analysis:
            return True
        if self.manual_analysis_controller:
            analysis_model = self.manual_analysis_controller.get_analysis_model()
            if analysis_model.is_analyzing:
                return True
        if self._game_analysis_holds_status:
            return True
        if self.game_analysis_controller and self.game_analysis_controller.is_analyzing:
            return True
        if self._bulk_analysis_holds_status:
            return True
        if self.bulk_analysis_controller and self.bulk_analysis_controller.is_analysis_running():
            return True
        return False

    def _restore_evaluation_status(self) -> None:
        """Show the latest Evaluation Bar status if the bar is still evaluating."""
        if self._progress_status_reserved():
            return
        if not self.evaluation_model.is_evaluating and self.evaluation_service.evaluation_thread is None:
            return
        self.progress_service.show_progress()
        if (
            self._stopped_at_max_depth
            or self._last_status_depth > 0
            or self._last_status_pv
            or self._last_status_centipawns != 0.0
            or self._last_status_is_mate
        ):
            self._update_progress_status(
                self._last_status_depth,
                self._last_status_centipawns,
                self._last_status_is_mate,
                self._last_status_mate_moves,
                self._last_status_nps,
                self._last_status_hashfull,
                self._last_status_pv,
                stopped_at_max_depth=self._stopped_at_max_depth,
            )
            return
        engine_id = self.engine_controller.get_engine_assignment(TASK_EVALUATION)
        engine_name = "Engine"
        if engine_id:
            engine = self.engine_controller.get_engine_model().get_engine(engine_id)
            if engine:
                engine_name = engine.name
        self.progress_service.set_status(f"Engine analyzing: {engine_name}...")
    
    def start_evaluation(self, fen: str) -> bool:
        """Start evaluation for a position.
        
        Args:
            fen: FEN string of position to evaluate.
            
        Returns:
            True if evaluation started, False if no evaluation engine configured.
        """
        # Check if manual analysis is running - if so, use its data instead
        if self.manual_analysis_controller:
            analysis_model = self.manual_analysis_controller.get_analysis_model()
            if analysis_model.is_analyzing:
                # Manual analysis is running - use its data instead of starting evaluation engine
                # Disconnect signal first to prevent any pending updates
                try:
                    self.evaluation_service.evaluation_update.disconnect(self._on_evaluation_update)
                except TypeError:
                    pass
                self._switch_to_manual_analysis()
                # Don't show progress bar here - manual analysis already manages it
                # The status will be updated by manual analysis controller
                return True
        
        # If already using manual analysis, don't start evaluation engine
        if self._using_manual_analysis:
            return True
        
        # Get evaluation engine assignment
        engine_id = self.engine_controller.get_engine_assignment(TASK_EVALUATION)
        if not engine_id:
            return False
        
        # Get engine data
        engine = self.engine_controller.get_engine_model().get_engine(engine_id)
        if not engine:
            return False
        
        # Ensure we're not using manual analysis before starting
        if self._using_manual_analysis:
            return True
        
        # Reconnect signal if it was disconnected
        try:
            self.evaluation_service.evaluation_update.connect(self._on_evaluation_update)
        except TypeError:
            pass  # Already connected
        try:
            self.evaluation_service.depth_limit_reached.connect(self._on_depth_limit_reached)
        except TypeError:
            pass
        
        # Log evaluation started
        logging_service = LoggingService.get_instance()
        logging_service.info(f"Evaluation started: engine={engine.name}, FEN={fen[:50]}...")
        
        # Start evaluation
        engine_path = Path(engine.path)
        
        # Load actual threads value from engine parameters (not just config.json default)
        from app.services.engine_parameters_service import EngineParametersService
        task_params = EngineParametersService.get_task_parameters_for_engine(
            engine_path,
            "evaluation",
            self.config
        )
        # Update max_threads with actual configured value
        self.max_threads = task_params.get("threads", self.max_threads)
        self.max_depth = int(task_params.get("depth", self.max_depth))
        self._stopped_at_max_depth = False
        self._last_fen = fen
        
        self.evaluation_model.is_evaluating = True
        self.evaluation_model.reset()
        
        # Show progress bar and set initial status unless another task owns them
        if not self._progress_status_reserved():
            self.progress_service.show_progress()
            self.progress_service.set_progress(0)
            self.progress_service.set_status(f"Engine analyzing: {engine.name}...")
        
        self._using_manual_analysis = False
        return self.evaluation_service.start_evaluation(engine_path, fen)
    
    def update_position(self, fen: str) -> None:
        """Update evaluation position.
        
        Args:
            fen: FEN string of new position.
        """
        # If using manual analysis, don't update position here (manual analysis handles it)
        if self._using_manual_analysis:
            return
        
        # Check if manual analysis is running - if so, switch to it instead
        if self.manual_analysis_controller:
            analysis_model = self.manual_analysis_controller.get_analysis_model()
            if analysis_model.is_analyzing:
                # Manual analysis is running - switch to it
                self._switch_to_manual_analysis()
                return
        
        # Always update position if evaluation is supposed to be running
        # Check if we have an engine assigned first
        engine_id = self.engine_controller.get_engine_assignment(TASK_EVALUATION)
        if not engine_id:
            return
        
        # Check if evaluation thread exists and is running (don't rely on model flag)
        thread_exists = self.evaluation_service.evaluation_thread is not None
        thread_is_running = False
        if thread_exists:
            thread_is_running = self.evaluation_service.evaluation_thread.running
        
        if thread_exists:
            # Same position that already reached the max depth stays stopped.
            if fen == self._last_fen and self._stopped_at_max_depth:
                return
            # Just updating position: don't reset the model (keep previous eval visible until
            # engine sends new one). Matches manual analysis behavior and avoids bar stuck at 0.
            # A max-depth stop applies only to the position that reached the limit.
            self._stopped_at_max_depth = False
            self._last_fen = fen
            self.evaluation_service.update_position(fen)
            self.evaluation_model.is_evaluating = True
            engine = self.engine_controller.get_engine_model().get_engine(engine_id)
            if engine and not self._progress_status_reserved():
                self.progress_service.set_status(f"Engine analyzing: {engine.name}...")
        else:
            # No thread - starting fresh: reset then start evaluation
            self.evaluation_model.reset()
            self.start_evaluation(fen)
    
    def restart_evaluation_after_settings_change(self) -> None:
        """Apply a saved evaluation depth to the current position.

        Manual analysis keeps feeding the evaluation bar, so the evaluation
        engine stays unused while that analysis is running.
        """
        if self._using_manual_analysis:
            return
        if self.manual_analysis_controller:
            analysis_model = self.manual_analysis_controller.get_analysis_model()
            if analysis_model.is_analyzing:
                return
        engine_id = self.engine_controller.get_engine_assignment(TASK_EVALUATION)
        if not engine_id:
            return
        engine = self.engine_controller.get_engine_model().get_engine(engine_id)
        if not engine or not self._last_fen:
            return
        if not self.evaluation_service.evaluation_thread:
            return
        from app.services.engine_parameters_service import EngineParametersService
        task_params = EngineParametersService.get_task_parameters_for_engine(
            Path(engine.path),
            "evaluation",
            self.config,
        )
        self.max_depth = int(task_params.get("depth", self.max_depth))
        self._stopped_at_max_depth = False
        self.evaluation_model.is_evaluating = True
        if not self._progress_status_reserved():
            self.progress_service.show_progress()
            self.progress_service.set_status(f"Engine analyzing: {engine.name}...")
        self.evaluation_service.restart_with_current_depth(Path(engine.path))

    def stop_evaluation(self) -> None:
        """Stop current evaluation."""
        # Disconnect from manual analysis if we were using it
        if self._using_manual_analysis:
            self._switch_away_from_manual_analysis()
        
        # Disconnect signal first to prevent any updates during shutdown
        try:
            self.evaluation_service.evaluation_update.disconnect(self._on_evaluation_update)
        except TypeError:
            pass  # Not connected, ignore
        try:
            self.evaluation_service.depth_limit_reached.disconnect(self._on_depth_limit_reached)
        except TypeError:
            pass
        
        # Log evaluation stopped
        logging_service = LoggingService.get_instance()
        logging_service.info("Evaluation stopped")
        
        # Stop evaluation service (this ensures no more updates are emitted)
        self.evaluation_service.stop_evaluation()
        self._using_manual_analysis = False  # Ensure flag is cleared
        self._stopped_at_max_depth = False
        self._last_fen = None
        self.evaluation_model.is_evaluating = False
        self.evaluation_model.reset()
        
        # Hide progress bar only when no other task is using it
        if not self._progress_status_reserved():
            self.progress_service.hide_progress()
            self.progress_service.set_progress(0)
    
    def _on_evaluation_update(self, centipawns: float, is_mate: bool, mate_moves: int, depth: int, nps: int, hashfull: int, pv: str) -> None:
        """Handle evaluation update from service.
        
        Args:
            centipawns: Evaluation in centipawns.
            is_mate: True if mate score.
            mate_moves: Mate moves (positive for white, negative for black).
            depth: Current depth.
            nps: Nodes per second (-1 if not available).
            hashfull: Hash table usage 0-1000 (-1 if not available).
            pv: Principal variation as space-separated moves (empty string if not available).
        """
        # Don't process updates if we're using manual analysis
        if self._using_manual_analysis:
            return
        
        # Defer both model and status update to the same timer so they run together
        QTimer.singleShot(
            0,
            lambda c=centipawns, i=is_mate, m=mate_moves, d=depth, n=nps, h=hashfull, pv_val=pv: self._apply_evaluation_update(c, i, m, d, n, h, pv_val),
        )
    
    def _apply_evaluation_update(self, centipawns: float, is_mate: bool, mate_moves: int, depth: int, nps: int, hashfull: int, pv: str) -> None:
        """Update evaluation model and progress status (called from singleShot)."""
        if self._using_manual_analysis:
            return
        self.evaluation_model.centipawns = centipawns
        self.evaluation_model.is_mate = is_mate
        self.evaluation_model.mate_moves = mate_moves
        self.evaluation_model.depth = depth
        self._last_status_depth = depth
        self._last_status_centipawns = centipawns
        self._last_status_is_mate = is_mate
        self._last_status_mate_moves = mate_moves
        self._last_status_nps = nps
        self._last_status_hashfull = hashfull
        self._last_status_pv = pv
        if self._stopped_at_max_depth:
            self._update_progress_status(
                depth, centipawns, is_mate, mate_moves, nps, hashfull, pv, stopped_at_max_depth=True
            )
            return
        self._update_progress_status(depth, centipawns, is_mate, mate_moves, nps, hashfull, pv)
    
    def _on_depth_limit_reached(self, depth: int) -> None:
        """Show that the evaluation engine stopped because it reached the max depth."""
        if self._using_manual_analysis:
            return
        QTimer.singleShot(0, lambda d=depth: self._apply_depth_limit_reached(d))

    def _apply_depth_limit_reached(self, depth: int) -> None:
        """Apply the max-depth stop on the UI thread."""
        if self._using_manual_analysis:
            return
        self._stopped_at_max_depth = True
        reached_depth = depth if depth > 0 else self._last_status_depth
        self._update_progress_status(
            reached_depth,
            self._last_status_centipawns,
            self._last_status_is_mate,
            self._last_status_mate_moves,
            self._last_status_nps,
            self._last_status_hashfull,
            self._last_status_pv,
            stopped_at_max_depth=True,
        )

    def _update_progress_status(
        self,
        depth: int,
        centipawns: float,
        is_mate: bool,
        mate_moves: int,
        nps: int,
        hashfull: int,
        pv: str,
        stopped_at_max_depth: bool = False,
    ) -> None:
        """Update progress bar status with evaluation details.
        
        Args:
            depth: Current evaluation depth.
            centipawns: Evaluation in centipawns.
            is_mate: True if mate score.
            mate_moves: Mate moves (positive for white, negative for black).
            nps: Nodes per second (-1 if not available).
            hashfull: Hash table usage 0-1000 (-1 if not available).
            pv: Principal variation as space-separated moves (empty string if not available).
        """
        # Don't update status if another task owns the status line
        if self._progress_status_reserved():
            return
        
        # Get engine name for status
        engine_id = self.engine_controller.get_engine_assignment(TASK_EVALUATION)
        engine_name = "Engine"
        if engine_id:
            engine = self.engine_controller.get_engine_model().get_engine(engine_id)
            if engine:
                engine_name = engine.name
        
        # Format evaluation value
        if is_mate:
            if mate_moves > 0:
                eval_str = f"M{mate_moves}"  # White mates
            elif mate_moves < 0:
                eval_str = f"-M{abs(mate_moves)}"  # Black mates
            else:
                # Mate 0 (checkmate on board): derive winner from score sign.
                eval_str = "M0" if centipawns >= 0 else "-M0"
        else:
            # Convert centipawns to pawns and format
            pawns = centipawns / 100.0
            if pawns > 0:
                eval_str = f"+{pawns:.2f}"
            else:
                eval_str = f"{pawns:.2f}"
        
        # Build status message with hardware info
        if stopped_at_max_depth:
            status_parts = [
                f"Engine stopped: {engine_name}",
                f"Max depth {self.max_depth} reached",
                f"Depth: {depth}",
                f"Eval: {eval_str}",
            ]
        else:
            status_parts = [f"Engine analyzing: {engine_name}", f"Depth: {depth}", f"Eval: {eval_str}"]
        
        # Add thread count if configured
        if self.max_threads is not None:
            status_parts.append(f"Threads: {self.max_threads}")
        
        # Add nodes per second if available (nps >= 0 means available)
        if nps >= 0:
            # Format nps nicely (e.g., 1.5M, 500K, etc.)
            if nps >= 1_000_000:
                nps_str = f"{nps / 1_000_000:.1f}M"
            elif nps >= 1_000:
                nps_str = f"{nps / 1_000:.1f}K"
            else:
                nps_str = str(nps)
            status_parts.append(f"NPS: {nps_str}")
        
        # Add hash table usage if available (hashfull >= 0 means available)
        if hashfull >= 0:
            hash_percent = hashfull / 10.0  # hashfull is 0-1000, convert to percentage
            status_parts.append(f"Hash: {hash_percent:.1f}%")
        
        # Add principal variation if available (pv non-empty means available)
        if pv:
            status_parts.append(f"PV: {pv}")
        
        status_message = " | ".join(status_parts)
        self.progress_service.set_status(status_message)
        
        # Update progress bar based on depth
        if stopped_at_max_depth:
            self.progress_service.set_indeterminate(False)
            self.progress_service.set_progress(100)
        elif self.max_depth > 0 and depth > 0:
            # Capped depth - show as percentage (0-100% based on max_depth)
            # Disable indeterminate mode and show normal progress
            self.progress_service.set_indeterminate(False)
            progress_percent = int((depth / self.max_depth) * 100)
            progress_percent = min(100, max(0, progress_percent))
            self.progress_service.set_progress(progress_percent)
        else:
            # Infinite analysis (max_depth = 0) or no depth - use indeterminate (pulsing) mode
            # For infinite analysis, there's no completion to track
            # Use pulsing indicator to show that analysis is running continuously
            self.progress_service.set_indeterminate(True)
    
    def _on_evaluation_error(self, error_message: str) -> None:
        """Handle evaluation error from service.
        
        Args:
            error_message: Error message.
        """
        # Mark as not evaluating temporarily
        self.evaluation_model.is_evaluating = False
        
        # Update progress bar with error status unless another task owns it
        if not self._progress_status_reserved():
            self.progress_service.set_status(f"Evaluation error: {error_message}")
        
        # Try to restart evaluation if we still have an engine path
        # The service will handle restarting if the bar is still visible
        # by checking when update_position is called
    
    def _switch_to_manual_analysis(self) -> None:
        """Switch evaluation bar to use manual analysis data instead of evaluation engine."""
        if self._using_manual_analysis:
            return  # Already using manual analysis
        
        # Disconnect from evaluation service signals FIRST to prevent any pending updates
        try:
            self.evaluation_service.evaluation_update.disconnect(self._on_evaluation_update)
        except TypeError:
            pass  # Not connected, ignore
        try:
            self.evaluation_service.depth_limit_reached.disconnect(self._on_depth_limit_reached)
        except TypeError:
            pass
        self._stopped_at_max_depth = False
        
        # Set flag to prevent processing any pending evaluation updates
        self._using_manual_analysis = True
        
        # Check if manual analysis uses the same engine - if so, suspend instead of stopping
        if self.manual_analysis_controller:
            manual_engine_id = self.manual_analysis_controller._current_engine_id
            evaluation_engine_id = self.engine_controller.get_engine_assignment(TASK_EVALUATION)
            
            if manual_engine_id and evaluation_engine_id and manual_engine_id == evaluation_engine_id:
                # Same engine - suspend evaluation (keep engine process alive)
                self.evaluation_service.suspend_evaluation()
            else:
                # Different engine - stop evaluation normally
                self.evaluation_service.stop_evaluation()
        else:
            # No manual analysis controller - stop evaluation normally
            self.evaluation_service.stop_evaluation()
        
        # Wait a moment for any pending signals to be processed (with flag set, they'll be ignored)
        QTimer.singleShot(50, lambda: None)  # Small delay to let pending signals clear
        
        # Hide progress bar from evaluation only if manual analysis is not managing it
        # (If manual analysis is running, it will manage the progress bar)
        if self.manual_analysis_controller:
            analysis_model = self.manual_analysis_controller.get_analysis_model()
            if not analysis_model.is_analyzing:
                # Manual analysis not running, hide progress bar
                self.progress_service.hide_progress()
                self.progress_service.set_progress(0)
        
        # Connect to manual analysis model
        if self.manual_analysis_controller:
            analysis_model = self.manual_analysis_controller.get_analysis_model()
            # Connect to analysis_changed signal to update evaluation model
            analysis_model.analysis_changed.connect(self._on_manual_analysis_changed)
            # Update immediately with current best line
            self._on_manual_analysis_changed()
    
    def _switch_away_from_manual_analysis(self) -> None:
        """Switch evaluation bar back to using evaluation engine."""
        if not self._using_manual_analysis:
            return  # Not using manual analysis
        
        # Disconnect from manual analysis model
        if self.manual_analysis_controller:
            analysis_model = self.manual_analysis_controller.get_analysis_model()
            try:
                analysis_model.analysis_changed.disconnect(self._on_manual_analysis_changed)
            except TypeError:
                pass  # Not connected, ignore
        
        self._using_manual_analysis = False
        
        # Reconnect to evaluation service signals
        try:
            self.evaluation_service.evaluation_update.connect(self._on_evaluation_update)
        except TypeError:
            pass  # Already connected, ignore
        try:
            self.evaluation_service.depth_limit_reached.connect(self._on_depth_limit_reached)
        except TypeError:
            pass
        
        # Clear evaluation model (will be updated by evaluation engine when it starts)
        self.evaluation_model.reset()
    
    def _on_manual_analysis_changed(self) -> None:
        """Handle manual analysis change - update evaluation model from best line."""
        if not self.manual_analysis_controller:
            return
        
        # If the current position is terminal (checkmate/stalemate), derive the eval bar value
        # directly from the FEN. This avoids transient stale "info score mate 1" lines from a
        # just-stopped previous search being interpreted as the current position when navigating
        # back/forward around checkmate while manual analysis is active.
        try:
            import chess

            fen = getattr(self.manual_analysis_controller, "_expected_fen", None)
            if not fen:
                try:
                    service = getattr(self.manual_analysis_controller, "analysis_service", None)
                    thread = getattr(service, "analysis_thread", None) if service else None
                    fen = getattr(thread, "current_fen", None) if thread else None
                except Exception:
                    fen = None
            if fen:
                board = chess.Board(str(fen))
                if board.legal_moves.count() == 0:
                    if board.is_checkmate():
                        side_to_move_is_black = bool(not board.turn)
                        # side-to-move is mated: if black to move then white wins (+), else black wins (-)
                        cp = 10000.0 if side_to_move_is_black else -10000.0
                        if not (
                            self.evaluation_model.is_mate
                            and self.evaluation_model.mate_moves == 0
                            and self.evaluation_model.centipawns == cp
                            and self.evaluation_model.depth == 0
                            and self.evaluation_model.is_evaluating
                        ):
                            self.evaluation_model.centipawns = cp
                            self.evaluation_model.is_mate = True
                            self.evaluation_model.mate_moves = 0
                            self.evaluation_model.depth = 0
                            self.evaluation_model.is_evaluating = True
                            self.evaluation_model.evaluation_changed.emit()
                        return
                    # Stalemate/other terminal: neutral
                    if not (
                        self.evaluation_model.is_mate is False
                        and self.evaluation_model.mate_moves == 0
                        and self.evaluation_model.centipawns == 0.0
                        and self.evaluation_model.depth == 0
                        and self.evaluation_model.is_evaluating
                    ):
                        self.evaluation_model.centipawns = 0.0
                        self.evaluation_model.is_mate = False
                        self.evaluation_model.mate_moves = 0
                        self.evaluation_model.depth = 0
                        self.evaluation_model.is_evaluating = True
                        self.evaluation_model.evaluation_changed.emit()
                    return
        except Exception:
            pass

        analysis_model = self.manual_analysis_controller.get_analysis_model()
        best_line = analysis_model.get_best_line()
        
        if best_line:
            # Update evaluation model from best line.
            # Special-case mate 0: UCI "mate 0" means side-to-move is checkmated. When navigating
            # around terminal positions, some engines / synthetic streams can yield ambiguous
            # centipawn signs; derive the winner from the current target FEN instead.
            if bool(getattr(best_line, "is_mate", False)) and int(getattr(best_line, "mate_moves", 0)) == 0:
                try:
                    import chess

                    fen = getattr(self.manual_analysis_controller, "_expected_fen", None)
                    if not fen:
                        try:
                            service = getattr(self.manual_analysis_controller, "analysis_service", None)
                            thread = getattr(service, "analysis_thread", None) if service else None
                            fen = getattr(thread, "current_fen", None) if thread else None
                        except Exception:
                            fen = None
                    if fen:
                        board = chess.Board(str(fen))
                        side_to_move_is_black = bool(not board.turn)
                        # side-to-move is mated: if black to move then white wins (+), else black wins (-)
                        self.evaluation_model.centipawns = 10000.0 if side_to_move_is_black else -10000.0
                        self.evaluation_model.is_mate = True
                        self.evaluation_model.mate_moves = 0
                        self.evaluation_model.depth = int(getattr(best_line, "depth", 0) or 0)
                        self.evaluation_model.is_evaluating = True
                        self.evaluation_model.evaluation_changed.emit()
                        try:
                            LoggingService.get_instance().debug(
                                "EvalBar(manual) mate0 applied "
                                f"side_to_move={'black' if side_to_move_is_black else 'white'} "
                                f"centipawns={self.evaluation_model.centipawns} "
                                f"fen_prefix={(str(fen)[:40] + ('…' if len(str(fen)) > 40 else ''))}"
                            )
                        except Exception:
                            pass
                        return
                except Exception:
                    pass
            self.evaluation_model.update_from_analysis_line(best_line)
            if bool(getattr(best_line, "is_mate", False)):
                try:
                    LoggingService.get_instance().debug(
                        "EvalBar(manual) line "
                        f"mate_moves={getattr(best_line, 'mate_moves', None)} "
                        f"centipawns={getattr(best_line, 'centipawns', None)} "
                        f"depth={getattr(best_line, 'depth', None)}"
                    )
                except Exception:
                    pass
        else:
            # No best line yet - reset evaluation
            self.evaluation_model.reset()

