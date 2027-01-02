"""Service for move analysis calculations and classifications.

This service contains pure calculation logic extracted from GameAnalysisController
to make it reusable and testable without UI dependencies.
"""

from typing import Dict, Any, Optional, List
import chess
from app.utils.material_tracker import (
    calculate_material_loss,
    calculate_material_balance
)


class MoveAnalysisService:
    """Service for move analysis calculations and classifications."""
    
    @staticmethod
    def normalize_move(move: str) -> str:
        """Normalize move string for comparison.
        
        Removes check/checkmate symbols and converts to lowercase.
        
        Args:
            move: Move string in SAN notation.
            
        Returns:
            Normalized move string.
        """
        if not move:
            return ""
        # Remove check (+) and checkmate (#) symbols, convert to lowercase
        return move.replace("+", "").replace("#", "").lower().strip()
    
    @staticmethod
    def calculate_cpl(
        eval_before: float,
        eval_after: float,
        eval_after_best_move: float,
        is_white_move: bool,
        is_mate: bool,
        is_mate_before: bool,
        is_mate_after_best: bool,
        mate_moves: int,
        mate_moves_before: int,
        mate_moves_after_best: int,
        moves_match: bool
    ) -> float:
        """Calculate Centipawn Loss (CPL) for a move.

        CPL is the loss vs the engine's best move: (eval after best move) vs
        (eval after played move). Callers must have analyzed the position before
        the move and pass the evaluation after the best move. (Game analysis
        does not call this for book moves; it assigns CPL 0 for those.)

        Args:
            eval_before: Evaluation before the move (centipawns).
            eval_after: Evaluation after the played move (centipawns).
            eval_after_best_move: Evaluation after best move (centipawns).
            is_white_move: True if white just moved, False if black.
            is_mate: True if position after move is mate.
            is_mate_before: True if position before move was mate.
            is_mate_after_best: True if position after best move is mate.
            mate_moves: Number of moves to mate after played move.
            mate_moves_before: Number of moves to mate before move.
            mate_moves_after_best: Number of moves to mate after best move.
            moves_match: True if played move matches best move.

        Returns:
            CPL value in centipawns.
        """
        # If moves match, CPL is always 0
        if moves_match:
            return 0.0
        
        # Handle mate positions specially
        if is_mate or is_mate_before or is_mate_after_best:
            return MoveAnalysisService.calculate_cpl_for_mate(
                is_white_move, eval_after_best_move, eval_after,
                is_mate_after_best, mate_moves_after_best,
                is_mate, mate_moves
            )
        # Normal centipawn evaluation: loss from the mover's perspective (eval is from White's view).
        # Only positive loss counts as CPL; if played move is better than "best", CPL = 0.
        if is_white_move:
            signed_cpl = eval_after_best_move - eval_after  # White lost if eval dropped
        else:
            signed_cpl = eval_after - eval_after_best_move  # Black lost if White's eval rose
        return max(0.0, signed_cpl)
    
    @staticmethod
    def _cpl_signed_eval(eval_before: float, eval_after: float, is_white_move: bool) -> float:
        """Return CPL from signed comparison (eval from White's perspective)."""
        if is_white_move:
            signed_cpl = eval_before - eval_after  # White lost if eval dropped
        else:
            signed_cpl = eval_after - eval_before  # Black lost if White's eval rose
        return max(0.0, signed_cpl)
    
    @staticmethod
    def calculate_cpl_for_mate(
        is_white_move: bool,
        eval_before: float,
        eval_after: float,
        is_mate_before: bool,
        mate_moves_before: int,
        is_mate_after: bool,
        mate_moves_after: int
    ) -> float:
        """Calculate CPL when mate positions are involved.
        
        Args:
            is_white_move: True if white just moved, False if black.
            eval_before: Evaluation before move (centipawns, may be mate-derived).
            eval_after: Evaluation after move (centipawns, may be mate-derived).
            is_mate_before: True if position before was mate.
            mate_moves_before: Mate moves before (positive = white winning, negative = black winning).
            is_mate_after: True if position after is mate.
            mate_moves_after: Mate moves after (positive = white winning, negative = black winning).
            
        Returns:
            CPL value in centipawns.
        """
        # Neither position is mate (e.g. mate branch was entered due to main-analysis is_mate_before
        # while shallow analysis sees no mate in either resulting position).
        if not is_mate_before and not is_mate_after:
            return MoveAnalysisService._cpl_signed_eval(eval_before, eval_after, is_white_move)
        
        # Both positions are mate
        if is_mate_before and is_mate_after:
            # Check if mate_moves_after is 0 (checkmate achieved)
            # Checkmate is always the best move - CPL should be 0
            if mate_moves_after == 0:
                # Checkmate achieved - this is the best move
                return 0.0
            
            # Mate moves: positive = white winning, negative = black winning.
            # Same side winning: compare mate distance (smaller = closer to mate = better).
            if (mate_moves_before > 0 and mate_moves_after > 0) or (mate_moves_before < 0 and mate_moves_after < 0):
                mate_distance_before = abs(mate_moves_before)
                mate_distance_after = abs(mate_moves_after)
                mate_distance_change = mate_distance_after - mate_distance_before
                mover_winning = (is_white_move and mate_moves_after > 0) or (not is_white_move and mate_moves_after < 0)
                # Winner: good = mate got closer (change <= 0). Loser: good = mate got further away (change > 0).
                good_move = (mover_winning and mate_distance_change <= 0) or (not mover_winning and mate_distance_change > 0)
                return abs(mate_distance_change) * 50 if good_move else max(0, mate_distance_change) * 100
            
            # Mate switched sides
            return MoveAnalysisService._cpl_signed_eval(eval_before, eval_after, is_white_move)
        
        # Only position before is mate
        elif is_mate_before:
            return MoveAnalysisService._cpl_signed_eval(eval_before, eval_after, is_white_move)
        
        # Only position after is mate (creating mate = 0 CPL, allowing mate = blunder)
        else:  # is_mate_after
            mate_benefits_mover = (is_white_move and mate_moves_after >= 0) or (not is_white_move and mate_moves_after <= 0)
            if mate_benefits_mover:
                return 0.0
            return MoveAnalysisService._cpl_signed_eval(eval_before, eval_after, is_white_move)
    
    @staticmethod
    def calculate_pv_cpl(pv_score: float, eval_after: float, is_white_move: bool) -> float:
        """Calculate CPL for PV2/PV3. Both scores in same convention as main CPL (white: positive=white; black: stored positive=good for black).
        Loss = pv_score - eval_after for white; loss = eval_after - pv_score for black."""
        if is_white_move:
            signed_cpl = pv_score - eval_after
        else:
            signed_cpl = eval_after - pv_score
        return max(0.0, signed_cpl)

    # Mate scores are stored near ±10000. Gaps at or above this are shown as M / -M.
    MATE_GAP_DISPLAY_MIN = 9000.0
    MATE_GAP_VALUE = 10000.0

    @staticmethod
    def calculate_gap(best_score: float, other_score: float, is_white_move: bool) -> float:
        """Centipawns by which another engine line is behind the best line.

        Both scores come from the same search, from White's point of view.
        """
        gap = best_score - other_score if is_white_move else other_score - best_score
        return max(0.0, gap)

    @staticmethod
    def format_gap(gap: float, is_white_move: bool) -> str:
        """Format a gap for storage and display.

        Mate-scale gaps are stored as ``M`` for White and ``-M`` for Black.
        """
        if gap >= MoveAnalysisService.MATE_GAP_DISPLAY_MIN:
            return "M" if is_white_move else "-M"
        return f"{int(gap)}"

    @staticmethod
    def parse_gap(raw: Optional[str]) -> Optional[float]:
        """Parse a stored gap or fallback CPL value.

        ``M`` and ``-M`` are mate-scale gaps. Empty or invalid values return None.
        """
        if raw is None:
            return None
        text = str(raw).strip()
        if not text:
            return None
        if text == "M" or text == "-M":
            return MoveAnalysisService.MATE_GAP_VALUE
        try:
            return float(text)
        except (ValueError, TypeError):
            return None

    @staticmethod
    def alternative_distance(gap: str, cpl: str) -> str:
        """Prefer a stored gap; fall back to CPL 2/3 for older analyses."""
        return gap or cpl or ""

    @staticmethod
    def format_pv_alternative(
        pv_move: str,
        pv_score: float,
        best_score: float,
        eval_after: float,
        is_white_move: bool,
    ) -> tuple[str, str]:
        """Return ``(cpl, gap)`` for one alternative line, or empty strings if missing."""
        if not pv_move:
            return "", ""
        cpl = MoveAnalysisService.format_cpl(
            MoveAnalysisService.calculate_pv_cpl(pv_score, eval_after, is_white_move)
        )
        gap = MoveAnalysisService.format_gap(
            MoveAnalysisService.calculate_gap(best_score, pv_score, is_white_move),
            is_white_move,
        )
        return cpl, gap
    
    @staticmethod
    def is_move_in_top3(
        played_move: str,
        best_move: str,
        pv2_move: str,
        pv3_move: str
    ) -> bool:
        """Check if played move is in top 3 moves.
        
        Args:
            played_move: Played move in SAN notation.
            best_move: Best move in SAN notation.
            pv2_move: PV2 move in SAN notation.
            pv3_move: PV3 move in SAN notation.
            
        Returns:
            True if played move matches any of the top 3 moves.
        """
        played_normalized = MoveAnalysisService.normalize_move(played_move)
        best_normalized = MoveAnalysisService.normalize_move(best_move)
        pv2_normalized = MoveAnalysisService.normalize_move(pv2_move)
        pv3_normalized = MoveAnalysisService.normalize_move(pv3_move)
        
        return (played_normalized == best_normalized or
                played_normalized == pv2_normalized or
                played_normalized == pv3_normalized)
    
    @staticmethod
    def assess_move_quality(
        cpl: float,
        eval_before: float,
        eval_after: float,
        move_info: Dict[str, Any],
        best_move_san: str,
        moves_match: bool,
        classification_thresholds: Dict[str, Any],
        material_sacrifice: int = 0
    ) -> str:
        """Assess move quality based on CPL and evaluation change.
        
        Args:
            cpl: Centipawn loss.
            eval_before: Evaluation before move.
            eval_after: Evaluation after move.
            move_info: Move information dictionary.
            best_move_san: Best move suggestion.
            moves_match: True if the played move matches the best move.
            classification_thresholds: Dictionary with thresholds:
                - good_move_max_cpl: Maximum CPL for "Good Move"
                - inaccuracy_max_cpl: Maximum CPL for "Inaccuracy"
                - mistake_max_cpl: Maximum CPL for "Mistake"
            material_sacrifice: Material sacrifice in centipawns (unused, kept for compatibility).
            
        Returns:
            Assessment string (e.g., "Best Move", "Good Move", etc.).
        """
        # Check if played move matches best move - this is always Best Move
        if moves_match:
            return "Best Move"
        
        # Check for miss (must be checked before Mistake/Blunder classification)
        if MoveAnalysisService.is_miss(
            move_info, best_move_san, classification_thresholds.get("best_move_is_mate", False), cpl
        ):
            return "Miss"
        
        # Check based on CPL thresholds
        good_move_max_cpl = classification_thresholds.get("good_move_max_cpl", 50)
        inaccuracy_max_cpl = classification_thresholds.get("inaccuracy_max_cpl", 100)
        mistake_max_cpl = classification_thresholds.get("mistake_max_cpl", 200)
        
        if cpl <= good_move_max_cpl:
            return "Good Move"
        elif cpl <= inaccuracy_max_cpl:
            return "Inaccuracy"
        elif cpl <= mistake_max_cpl:
            return "Mistake"
        else:
            # Anything above mistake_max_cpl is a Blunder
            return "Blunder"
    
    @staticmethod
    def is_miss(
        move_info: Dict[str, Any],
        best_move_san: str,
        best_move_is_mate: bool,
        cpl: float,
        classification_thresholds: Optional[Dict[str, Any]] = None
    ) -> bool:
        """Check if a move is a miss (failed to capitalize on tactical opportunity).
        
        A miss occurs when:
        1. The best move is a tactical opportunity (capture or checkmate)
        2. The played move fails to capitalize on this opportunity
        3. The CPL is significant (>= 100 centipawns)
        4. The move would be classified as Mistake/Blunder or Inaccuracy with high CPL
        
        Args:
            move_info: Move information dictionary.
            best_move_san: Best move suggestion in SAN notation.
            best_move_is_mate: True if best move leads to checkmate.
            cpl: Centipawn loss.
            classification_thresholds: Optional dictionary with thresholds.
            
        Returns:
            True if move is a miss, False otherwise.
        """
        # 1. Must have significant CPL (missed at least 1 pawn)
        if cpl < 100:
            return False
        
        # Get board_before for move analysis
        board_before = move_info["board_before"]
        
        # 2. Best move must be a tactical opportunity (capture or checkmate)
        best_move_is_tactical = False
        if best_move_is_mate:
            best_move_is_tactical = True
        else:
            # Check if best move is a capture
            try:
                # Try to parse best move from SAN
                best_move = board_before.parse_san(best_move_san)
                if board_before.is_capture(best_move):
                    best_move_is_tactical = True
            except Exception:
                # If parsing fails, check SAN notation for capture symbol 'x'
                if 'x' in best_move_san:
                    best_move_is_tactical = True
        
        if not best_move_is_tactical:
            return False
        
        # 3. Played move should NOT be a capture or checkmate
        # If the played move was already a capture or checkmate, it's not a "miss"
        # (the player didn't miss the opportunity, they just chose a different capture/mate)
        played_move = move_info["move"]
        played_move_san = move_info["move_san"]
        board_after = move_info["board_after"]
        
        # Check if played move is a checkmate
        played_move_is_mate = False
        if '#' in played_move_san:
            # Checkmate symbol in SAN notation
            played_move_is_mate = True
        elif board_after.is_checkmate():
            # Position after move is checkmate
            played_move_is_mate = True
        
        # Check if played move is a capture
        played_move_is_capture = board_before.is_capture(played_move)
        
        # If played move is a capture or checkmate, it's not a miss
        if played_move_is_capture or played_move_is_mate:
            return False
        
        # 4. Assessment should indicate a significant error
        # Check if move would be classified as Mistake/Blunder or Inaccuracy with high CPL
        # Miss can be Mistake, Blunder, or Inaccuracy if CPL is high enough
        if classification_thresholds:
            inaccuracy_max_cpl = classification_thresholds.get("inaccuracy_max_cpl", 100)
            mistake_max_cpl = classification_thresholds.get("mistake_max_cpl", 200)
            
            if cpl <= inaccuracy_max_cpl:
                # Would be classified as Good Move or Inaccuracy - not a miss
                return False
            elif cpl <= mistake_max_cpl:
                # Would be classified as Inaccuracy - only miss if CPL is high enough
                if cpl < 150:
                    return False
        else:
            # Default thresholds if not provided
            if cpl <= 100:
                return False
            elif cpl <= 200:
                if cpl < 150:
                    return False
        
        return True
    
    @staticmethod
    def calculate_material_sacrifice(
        move_info: Dict[str, Any],
        moves_sequence: List[Dict[str, Any]],
        current_index: int,
        lookahead_plies: int = 1
    ) -> int:
        """Calculate material sacrifice for a move.
        
        This method checks for material sacrifice in two ways:
        1. Direct material loss: The move itself loses material
        2. Forced material loss: The move leaves a piece en prise (undefended)
           and the opponent captures it on their next move(s).
        
        A move is NOT considered a sacrifice if:
        - The move itself captures material (gains material)
        - The opponent's later capture is unrelated to the current move
        
        Args:
            move_info: Current move information dictionary.
            moves_sequence: List of all moves in the game sequence.
            current_index: Index of current move in moves_sequence.
            lookahead_plies: Number of plies to look ahead (default: 1 for immediate capture).
            
        Returns:
            Material sacrifice in centipawns (positive = material was sacrificed).
        """
        if current_index is None or current_index < 0 or current_index >= len(moves_sequence):
            return 0
        
        board_before = move_info["board_before"]
        board_after = move_info["board_after"]
        move = move_info["move"]
        is_white_move = move_info["is_white_move"]
        
        # Check 1: Direct material loss (move itself loses material)
        direct_loss = calculate_material_loss(
            board_before,
            board_after,
            is_white_move
        )
        if direct_loss > 0:
            # Direct sacrifice - move itself loses material
            return direct_loss
        
        # Check 2: If current move is a capture (gains material), it's not a sacrifice
        if board_before.is_capture(move):
            # Current move captures material - not a sacrifice
            return 0
        
        # Check 3: Forced material loss (piece left en prise) over look-ahead window
        balance_after_current = calculate_material_balance(board_after)
        max_material_loss = 0
        
        # Check material balance over next plies
        for i in range(1, min(lookahead_plies + 1, len(moves_sequence) - current_index)):
            if current_index + i >= len(moves_sequence):
                break
            
            next_move_info = moves_sequence[current_index + i]
            
            # Only check opponent's moves (alternating turns)
            if next_move_info["is_white_move"] == move_info["is_white_move"]:
                continue  # Same side - skip
            
            # Check if opponent's move is a capture
            next_move = next_move_info["move"]
            next_board_before = next_move_info["board_before"]
            
            if next_board_before.is_capture(next_move):
                # Opponent captures something - check if it's a piece left en prise
                captured_square = next_move.to_square
                captured_piece = board_after.piece_at(captured_square)
                
                if captured_piece is not None:
                    # Check if the captured piece was left undefended after current move
                    # (i.e., it was left en prise)
                    piece_color = captured_piece.color
                    opponent_color = chess.BLACK if piece_color == chess.WHITE else chess.WHITE
                    
                    # Check if the piece was undefended after the current move
                    is_undefended = not board_after.is_attacked_by(opponent_color, captured_square)
                    
                    if is_undefended:
                        # Piece was left en prise - calculate material loss
                        balance_after_next = calculate_material_balance(next_move_info["board_after"])
                        
                        # Calculate material loss for current side
                        if is_white_move:
                            # White's move: if balance decreases, White lost material
                            material_loss = balance_after_current - balance_after_next
                        else:
                            # Black's move: if balance increases, Black lost material
                            material_loss = balance_after_next - balance_after_current
                        
                        # Track maximum material loss in the look-ahead window
                        if material_loss > max_material_loss:
                            max_material_loss = material_loss
        
        return max_material_loss
    
    @staticmethod
    def format_evaluation(centipawns: float, is_mate: bool, mate_moves: int, is_white_move: bool) -> str:
        """Format evaluation for display.
        
        Args:
            centipawns: Evaluation in centipawns.
            is_mate: True if mate was found.
            mate_moves: Number of moves to mate (positive = white winning, negative = black winning, 0 = checkmate for side to move).
            is_white_move: True if white just moved, False if black just moved.
            
        Returns:
            Formatted evaluation string.
        """
        if is_mate:
            if mate_moves > 0:
                # White is winning (mate in N moves for white)
                # Evaluation is positive from white's perspective
                return f"M{mate_moves}"
            elif mate_moves < 0:
                # Black is winning (mate in N moves for black)
                # Evaluation is negative from white's perspective
                # Show as -M0, -M1, etc. to indicate black is winning
                return f"-M{abs(mate_moves)}"
            else:
                # mate_moves = 0 means checkmate for the side to move
                # If white just moved and mate_moves = 0, then black is to move and black is mated → white wins → M0
                # If black just moved and mate_moves = 0, then white is to move and white is mated → black wins → -M0
                if is_white_move:
                    # White just moved, black is mated → white wins
                    return "M0"
                else:
                    # Black just moved, white is mated → black wins
                    return "-M0"
        else:
            # Convert centipawns to pawns with one decimal
            pawns = centipawns / 100.0
            sign = "+" if pawns >= 0 else ""
            return f"{sign}{pawns:.1f}"
    
    @staticmethod
    def format_cpl(cpl: float) -> str:
        """Format CPL for display.
        
        Args:
            cpl: Centipawn loss.
            
        Returns:
            Formatted CPL string.
        """
        return f"{int(cpl)}"

