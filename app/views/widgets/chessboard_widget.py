"""Chess board widget displaying an 8x8 grid with coordinates."""

from PyQt6.QtWidgets import QApplication, QWidget, QGridLayout, QLabel, QToolTip, QPushButton
from app.utils.rule_explanation_formatter import RuleExplanationFormatter
from PyQt6.QtGui import (
    QContextMenuEvent,
    QPainter,
    QColor,
    QFont,
    QPen,
    QBrush,
    QPolygon,
    QPolygonF,
    QMouseEvent,
    QFontMetrics,
    QPainterPath,
    QPixmap,
    QRegion,
)
from PyQt6.QtSvg import QSvgRenderer
from PyQt6.QtCore import Qt, QRect, QRectF, QPointF, QTimer, QPoint, QByteArray, QVariantAnimation, QEasingCurve, QEvent
from pathlib import Path
import sys
from colorsys import rgb_to_hls, hls_to_rgb
import chess
from dataclasses import dataclass
from typing import Dict, Any, Optional, List, Tuple, TYPE_CHECKING

from app.models.board_model import BoardModel
from app.utils.pgn_variation_path import is_mainline_path
from app.utils.path_resolver import get_app_resource_path

if TYPE_CHECKING:
    from app.models.moveslist_model import MovesListModel
from app.models.evaluation_model import EvaluationModel
from app.models.annotation_model import AnnotationModel, Annotation, AnnotationType
from app.views.widgets.material_widget import MaterialWidget
from app.views.widgets.evaluation_bar_widget import EvaluationBarWidget
from app.views.widgets.game_tags_widget import GameTagsWidget
from app.views.widgets.castling_rights_widget import CastlingRightsWidget
from app.views.widgets.clock_widget import ClockWidget
from app.services.clock_time_service import BoardClockCache
from app.services.board_widget_layout import (
    STRETCH_WIDGETS,
    WIDGET_LABELS,
    default_layout,
    layout_fingerprint,
    normalize_layout,
    pack_aligned_side,
    place_widget,
    visible_widgets,
    widgets_on_side,
)
from app.services.logging_service import LoggingService


@dataclass
class _AnimatingPiece:
    """A piece sliding between squares during navigation animation."""
    color: str
    piece_type: str
    from_square: int
    to_square: int


class ChessBoardWidget(QWidget):
    """Chess board widget displaying a configurable 8x8 board."""
    
    def __init__(self, config: Dict[str, Any], board_model: Optional[BoardModel] = None,
                 evaluation_model: Optional[EvaluationModel] = None) -> None:
        """Initialize the chess board widget.
        
        Args:
            config: Configuration dictionary.
            board_model: Optional BoardModel to observe.
                        If provided, widget will automatically update when model changes.
            evaluation_model: Optional EvaluationModel to observe.
        """
        super().__init__()
        self.config = config
        self._board_model: Optional[BoardModel] = None
        self._evaluation_model: Optional[EvaluationModel] = evaluation_model
        self._load_config()
        self._setup_board()
        
        # Enable mouse tracking for hover tooltips
        self.setMouseTracking(True)
        
        # Create evaluation bar widget (attached to left side of board)
        self.evaluation_bar = EvaluationBarWidget(self.config, self._evaluation_model)
        self.evaluation_bar.setParent(self)
        self.evaluation_bar.setVisible(False)
        try:
            LoggingService.get_instance().debug(
                f"ChessBoardWidget created eval_bar widget_id={id(self.evaluation_bar)} board_widget_id={id(self)}"
            )
        except Exception:
            pass
        
        # Create material widget (attached to upper right of board)
        # Note: board_model will be set later in set_model()
        self.material_widget = MaterialWidget(self.config, None)
        self.material_widget.setParent(self)
        self.material_widget.setVisible(False)

        # Create game tags widget (attached to upper right of board, under material widget)
        self.game_tags_widget = GameTagsWidget(self.config, self)
        self.game_tags_widget.setParent(self)
        self.game_tags_widget.setVisible(True)

        self.white_clock_widget = ClockWidget(self.config, is_white=True, parent=self)
        self.white_clock_widget.setVisible(False)
        self.black_clock_widget = ClockWidget(self.config, is_white=False, parent=self)
        self.black_clock_widget.setVisible(False)
        self._clock_cache = BoardClockCache()
        self._clock_snapshot = None

        # Castling rights widget (pills) anchored near the turn indicator.
        self.castling_rights_widget = CastlingRightsWidget(self.config, None, self)
        self.castling_rights_widget.setParent(self)
        self.castling_rights_widget.setVisible(False)
        self._setup_chrome_drag()

        # Construct the OpenGL 3D board only when 3D mode is enabled. A hidden
        # QOpenGLWidget still forces Qt to use an OpenGL backing store for the
        # whole main window.
        self.board_3d_widget = None
        self._use_3d_board = False
        
        # Create positional heat-map overlay (will be set later via set_positional_heatmap_model)
        self.positional_heatmap_overlay = None
        self.positional_heatmap_controller = None  # Will be set later for hover tooltips
        
        # Annotation model reference (set by annotation controller)
        self._annotation_model: Optional[AnnotationModel] = None
        self._annotation_controller = None  # Set by annotation controller for mouse events
        self._game_model = None  # Game model reference for getting current ply
        
        # Arrow preview state (for drag preview)
        self._arrow_preview_from: Optional[str] = None
        self._arrow_preview_to: Optional[str] = None
        self._arrow_preview_color: Optional[list[int]] = None
        self._arrow_preview_size: float = 1.0
        
        # Text annotation editing state
        self._hovered_text_id: Optional[str] = None  # ID of text annotation being hovered
        self._editing_text_id: Optional[str] = None  # ID of text annotation being edited
        self._edit_mode: Optional[str] = None  # "move", "resize", "rotate"
        self._edit_start_pos: Optional[QPoint] = None  # Mouse position when edit started
        self._edit_start_params: Optional[Dict[str, float]] = None  # Initial annotation params when edit started
        self._single_click_timer: Optional[QTimer] = None  # Timer to delay single-click handling
        self._pending_click_pos: Optional[QPoint] = None  # Position of pending single-click
        self._pending_click_annotation_id: Optional[str] = None  # Annotation ID of pending click

        # Initialize turn/arrow visibility and move state before binding a board model.
        # ``set_model()`` populates these from the current BoardModel, so defaults must not
        # overwrite model-driven state afterwards.
        self._is_white_turn = True
        self.show_turn_indicator = True
        self.show_playedmove_arrow = True
        self.show_bestnextmove_arrow = True
        self.show_pv2_arrow = True
        self.show_pv3_arrow = True
        self.show_bestalternativemove_arrow = True
        self.show_move_classification_icons = False
        self._moveslist_model: Optional["MovesListModel"] = None
        self._last_move: Optional[chess.Move] = None
        self._best_next_move: Optional[chess.Move] = None
        self._pv2_move: Optional[chess.Move] = None
        self._pv3_move: Optional[chess.Move] = None
        self._best_alternative_move: Optional[chess.Move] = None
        self._viewing_variation: bool = False

        # Piece move animation (adjacent navigation only)
        self._prev_full_fen: Optional[str] = None
        self._prev_last_move: Optional[chess.Move] = None
        self._animating_pieces: List[_AnimatingPiece] = []
        self._move_anim_progress: float = 1.0
        self._piece_pixmaps: Dict[Tuple[str, str], QPixmap] = {}
        self._piece_pixmap_size: int = 0
        self._move_animation = QVariantAnimation(self)
        self._move_animation.setStartValue(0.0)
        self._move_animation.setEndValue(1.0)
        # Linear keeps short slides perceptually even; ease curves look stepped at ~120ms.
        self._move_animation.setEasingCurve(QEasingCurve.Type.Linear)
        self._move_animation.valueChanged.connect(self._on_move_animation_value)
        self._move_animation.finished.connect(self._on_move_animation_finished)

        # Board flip visualization (horizontal scale through 0, swap layout at midpoint)
        self._flip_animating = False
        self._flip_anim_progress = 1.0
        self._flip_swapped = False
        self._visual_flip_override: Optional[bool] = None
        self._flip_from_pixmap: Optional[QPixmap] = None
        self._flip_to_pixmap: Optional[QPixmap] = None
        self._flip_frame_rect: Optional[QRect] = None
        self._painting_flip_snapshot = False
        self._flip_animation = QVariantAnimation(self)
        self._flip_animation.setStartValue(0.0)
        self._flip_animation.setEndValue(1.0)
        # Linear keeps the face-swap exactly at visual midpoint (scale X == 0).
        self._flip_animation.setEasingCurve(QEasingCurve.Type.Linear)
        self._flip_animation.valueChanged.connect(self._on_flip_animation_value)
        self._flip_animation.finished.connect(self._on_flip_animation_finished)
        
        # Connect to model if provided
        # Set model after setup so it can load position from model
        if board_model:
            self.set_model(board_model)
        else:
            # If no model provided, use fallback starting position
            self._initialize_starting_position()
    
    def _load_config(self) -> None:
        """Load configuration for the chessboard."""
        ui_config = self.config.get('ui', {})
        panel_config = ui_config.get('panels', {}).get('main', {})
        board_config = panel_config.get('board', {})
        
        # Padding
        self.padding = board_config.get('padding', [20, 20, 20, 20])
        # Behind coordinates / board padding — match main panel so flip snapshots blend.
        panel_bg = panel_config.get('background_color', [40, 40, 45])
        if isinstance(panel_bg, list) and len(panel_bg) >= 3:
            self._panel_background_color = [int(panel_bg[0]), int(panel_bg[1]), int(panel_bg[2])]
        else:
            self._panel_background_color = [40, 40, 45]
        
        # Border
        border_config = board_config.get('border', {})
        self.border_size = border_config.get('size', 2)
        self.border_color = border_config.get('color', [60, 60, 65])
        
        # Square colors
        squares_config = board_config.get('squares', {})
        self.light_square_color = squares_config.get('light_color', [240, 217, 181])
        self.dark_square_color = squares_config.get('dark_color', [181, 136, 99])
        
        # Coordinates
        coords_config = board_config.get('coordinates', {})
        self.show_coordinates = coords_config.get('show', True)
        self.coord_border_width = coords_config.get('border_width', 25)
        from app.utils.font_utils import resolve_font_family, scale_font_size
        self.coord_font_family = resolve_font_family(coords_config.get('font_family', 'Helvetica Neue'))
        self.coord_font_size = int(scale_font_size(coords_config.get('font_size', 10)))
        self.coord_color = coords_config.get('color', [200, 200, 200])
        self.coord_font_style = coords_config.get('font_style', 'normal')
        
        # Pieces
        pieces_config = board_config.get('pieces', {})
        self.svg_path = pieces_config.get('svg_path', 'app/resources/chesspieces/default')
        self.piece_padding_ratio = max(0.0, min(0.5, float(pieces_config.get('padding_ratio', 0.1))))

        anim_config = board_config.get('piece_move_animation', {}) or {}
        self.piece_move_animation_enabled = bool(anim_config.get('enabled', True))
        self.piece_move_animation_duration_ms = max(0, int(anim_config.get('duration_ms', 160)))

        flip_anim_config = board_config.get('board_flip_animation', {}) or {}
        self.board_flip_animation_enabled = bool(flip_anim_config.get('enabled', True))
        self.board_flip_animation_duration_ms = max(0, int(flip_anim_config.get('duration_ms', 380)))

        # User preference (Board menu) gates both piece-move and flip animations.
        from app.services.user_settings_service import UserSettingsService
        board_visibility = UserSettingsService.get_instance().get_settings().get('board_visibility', {})
        self.board_animations_user_enabled = bool(board_visibility.get('enable_board_animations', True))
        if hasattr(self, "board_3d_widget") and self.board_3d_widget is not None:
            self.board_3d_widget.config = self.config
            self.board_3d_widget.reload_config()
        
        # Turn indicator
        indicator_config = board_config.get('turn_indicator', {})
        self.indicator_size = indicator_config.get('size', 16)
        self.indicator_padding = indicator_config.get('padding', [0, 0, 10, 14])
        self.indicator_white_color = indicator_config.get('white_color', [250, 250, 250])
        self.indicator_black_color = indicator_config.get('black_color', [40, 40, 40])
        
        # Played move arrow
        playedmove_arrow_config = board_config.get('playedmove_arrow', {})
        self.playedmove_arrow_color = playedmove_arrow_config.get('color', [255, 255, 0])

        # Variation appearance (frame, squares, last-move cue when off mainline)
        variation_config = board_config.get('variation_appearance', {}) or {}
        self.variation_appearance_enabled = bool(variation_config.get('enabled', False))
        variation_border = variation_config.get('border', {}) or {}
        self.variation_border_size = variation_border.get('size', self.border_size)
        self.variation_border_color = variation_border.get('color', self.border_color)
        variation_squares = variation_config.get('squares', {}) or {}
        self.variation_light_square_color = variation_squares.get(
            'light_color', self.light_square_color
        )
        self.variation_dark_square_color = variation_squares.get(
            'dark_color', self.dark_square_color
        )
        variation_arrow = variation_config.get('playedmove_arrow', {}) or {}
        self.variation_playedmove_arrow_color = variation_arrow.get(
            'color', self.playedmove_arrow_color
        )
        last_move_hl = variation_config.get('last_move_highlight', {}) or {}
        self.variation_last_move_highlight_color = last_move_hl.get(
            'color', [255, 170, 50]
        )
        self.variation_last_move_highlight_opacity = float(
            last_move_hl.get('opacity', 0.4)
        )
        
        # Best next move arrow
        bestnextmove_arrow_config = board_config.get('bestnextmove_arrow', {})
        self.bestnextmove_arrow_color = bestnextmove_arrow_config.get('color', [0, 0, 255])
        
        # PV2 arrow
        pv2_arrow_config = board_config.get('pv2_arrow', {})
        self.pv2_arrow_color = pv2_arrow_config.get('color', [100, 150, 255])
        
        # PV3 arrow
        pv3_arrow_config = board_config.get('pv3_arrow', {})
        self.pv3_arrow_color = pv3_arrow_config.get('color', [150, 150, 150])
        
        # Best alternative move arrow
        bestalternativemove_arrow_config = board_config.get('bestalternativemove_arrow', {})
        self.bestalternativemove_arrow_color = bestalternativemove_arrow_config.get('color', [200, 0, 100])
        
        # Evaluation bar padding
        eval_bar_config = board_config.get('evaluation_bar', {})
        self.eval_bar_padding_left = eval_bar_config.get('padding_left', 40)
        self.eval_bar_padding_horizontal = eval_bar_config.get('padding_horizontal', 14)
        self._load_widget_layout_style(board_config)
        
        # Positional plans - load configs for up to 3 trajectories
        positional_plans_config = board_config.get('positional_plans', {})
        # Check user settings first, then fall back to config default
        from app.services.user_settings_service import UserSettingsService
        settings_service = UserSettingsService.get_instance()
        user_settings = settings_service.get_settings()
        board_visibility = user_settings.get('board_visibility', {})
        use_straight_lines = board_visibility.get('use_straight_lines')
        if use_straight_lines is None:
            # Fallback to config default
            use_straight_lines = positional_plans_config.get('use_straight_lines', False)
        self.trajectory_use_straight_lines = use_straight_lines
        
        # Trajectory 1 (most moved piece)
        trajectory_config = positional_plans_config.get('trajectory', {})
        self.trajectory_line_width_start = trajectory_config.get('line_width_start', 2)
        self.trajectory_line_width_end = trajectory_config.get('line_width_end', 6)
        self.trajectory_opacity_start = trajectory_config.get('opacity_start', 0.4)
        self.trajectory_opacity_end = trajectory_config.get('opacity_end', 1.0)
        self.trajectory_color_start = trajectory_config.get('color_start', [100, 150, 255])
        self.trajectory_color_end = trajectory_config.get('color_end', [0, 100, 255])
        self.trajectory_curve_factor = trajectory_config.get('curve_factor', 0.3)
        
        # Trajectory 2 (second most moved piece)
        trajectory_2_config = positional_plans_config.get('trajectory_2', {})
        self.trajectory_2_line_width_start = trajectory_2_config.get('line_width_start', 2)
        self.trajectory_2_line_width_end = trajectory_2_config.get('line_width_end', 6)
        self.trajectory_2_opacity_start = trajectory_2_config.get('opacity_start', 0.4)
        self.trajectory_2_opacity_end = trajectory_2_config.get('opacity_end', 1.0)
        self.trajectory_2_color_start = trajectory_2_config.get('color_start', [150, 100, 255])
        self.trajectory_2_color_end = trajectory_2_config.get('color_end', [100, 0, 255])
        self.trajectory_2_curve_factor = trajectory_2_config.get('curve_factor', 0.3)
        
        # Trajectory 3 (third most moved piece)
        trajectory_3_config = positional_plans_config.get('trajectory_3', {})
        self.trajectory_3_line_width_start = trajectory_3_config.get('line_width_start', 2)
        self.trajectory_3_line_width_end = trajectory_3_config.get('line_width_end', 6)
        self.trajectory_3_opacity_start = trajectory_3_config.get('opacity_start', 0.4)
        self.trajectory_3_opacity_end = trajectory_3_config.get('opacity_end', 1.0)
        self.trajectory_3_color_start = trajectory_3_config.get('color_start', [255, 150, 100])
        self.trajectory_3_color_end = trajectory_3_config.get('color_end', [255, 100, 0])
        self.trajectory_3_curve_factor = trajectory_3_config.get('curve_factor', 0.3)
        
        # Markers for trajectory 1
        numbered_markers_config = positional_plans_config.get('numbered_markers', {})
        self.markers_enabled = numbered_markers_config.get('enabled', True)
        self.marker_background_color = numbered_markers_config.get('background_color', [0, 100, 255])
        self.marker_background_radius = numbered_markers_config.get('background_radius', 8)
        self.marker_size = numbered_markers_config.get('size', 16)
        
        # Markers for trajectory 2
        numbered_markers_2_config = positional_plans_config.get('numbered_markers_2', {})
        self.marker_2_background_color = numbered_markers_2_config.get('background_color', [0, 200, 100])
        
        # Markers for trajectory 3
        numbered_markers_3_config = positional_plans_config.get('numbered_markers_3', {})
        self.marker_3_background_color = numbered_markers_3_config.get('background_color', [255, 150, 0])

    def _variation_style_active(self) -> bool:
        return bool(
            self.variation_appearance_enabled
            and self._viewing_variation
        )

    def _effective_border_size(self) -> int:
        if self._variation_style_active():
            return int(self.variation_border_size)
        return int(self.border_size)

    def _effective_border_color(self) -> List[int]:
        if self._variation_style_active():
            return list(self.variation_border_color)
        return list(self.border_color)

    def _effective_light_square_color(self) -> List[int]:
        if self._variation_style_active():
            return list(self.variation_light_square_color)
        return list(self.light_square_color)

    def _effective_dark_square_color(self) -> List[int]:
        if self._variation_style_active():
            return list(self.variation_dark_square_color)
        return list(self.dark_square_color)

    def _effective_playedmove_arrow_color(self) -> List[int]:
        if self._variation_style_active():
            return list(self.variation_playedmove_arrow_color)
        return list(self.playedmove_arrow_color)

    def _sync_variation_appearance(self) -> None:
        """Update variation styling from the active game path."""
        viewing = False
        if (
            self.variation_appearance_enabled
            and self._game_model is not None
            and self._game_model.active_game is not None
        ):
            path = self._game_model.get_active_path()
            viewing = not is_mainline_path(path)
        if self._viewing_variation == viewing:
            return
        self._viewing_variation = viewing
        self._cached_dimensions = None
        self.update()

    def _on_active_path_for_variation_appearance(self, path: object) -> None:
        self._sync_variation_appearance()
        # Always redraw so path-keyed annotations refresh even when FEN/appearance
        # flags are unchanged (e.g. rare transpositions).
        self.update()

    def _on_active_game_for_variation_appearance(self, game) -> None:
        self._sync_variation_appearance()
    
    def _get_text_annotation_font(self, absolute_text_size: int) -> QFont:
        """Get font for text annotations, using user preferences if available.
        
        Applies DPI scaling so annotation text size is consistent with other UI text
        across different displays. The size slider (size_multiplier) is already applied
        in the caller to absolute_text_size, so the user's chosen size is preserved.
        
        Args:
            absolute_text_size: Logical text size in pixels (from text_size_ratio * square_size
                and the user's size multiplier / slider).
        
        Returns:
            QFont configured with user preferences or defaults.
        """
        from app.services.user_settings_service import UserSettingsService
        from app.utils.font_utils import scale_font_size
        settings_service = UserSettingsService.get_instance()
        settings = settings_service.get_settings()
        annotations_prefs = settings.get('annotations', {})
        
        # Get font family from user settings or config defaults
        font_family = annotations_prefs.get('text_font_family', None)
        if font_family is None:
            # Get from config
            annotations_config = self.config.get('ui', {}).get('panels', {}).get('detail', {}).get('annotations', {})
            font_family = annotations_config.get('text_font_family', 'Arial')
        
        # Convert logical pixels to approximate point size (72 pt/inch, 96 DPI reference),
        # scale up so annotation text is ~1.75x larger overall, then apply DPI scaling
        base_point_size = absolute_text_size * (72.0 / 96.0) * 1.75
        font_size = max(1, scale_font_size(base_point_size))
        
        return QFont(font_family, font_size)
    
    def _setup_board(self) -> None:
        """Setup the board structure."""
        # Board size (8x8 squares)
        self.square_count = 8
        
        # Calculate board dimensions (will be set in paintEvent)
        self.board_size = 0
        self.square_size = 0
        
        # Cache for calculated dimensions to avoid recalculating on every paintEvent
        self._cached_dimensions = None
        self._cached_widget_size = None
        self._cached_eval_bar_visible = None
        self._cached_material_widget_visible = None
        self._cached_game_tags_widget_visible = None
        self._cached_coordinates_visible = None
        self._cached_layout_fingerprint = None
        self._cached_chrome_visibility = None
        self._cached_game_tags_extent = None
        self._cached_clock_extent = None
        self._game_tags_cross_override: Optional[int] = None
        self._material_along_limit: Optional[int] = None
        self._widget_layout = default_layout()
        self._turn_indicator_rect: Optional[Tuple[int, int, int, int]] = None
        self._chrome_slots: Dict[str, Tuple[str, QRect]] = {}
        self._chrome_drag_widget_id: Optional[str] = None
        self._chrome_drag_press_pos: Optional[QPoint] = None
        self._chrome_dragging = False
        self._chrome_drag_pos: Optional[QPoint] = None
        self._chrome_drop_side: Optional[str] = None
        self._chrome_drop_align: Optional[str] = None
        self._chrome_drop_index: Optional[int] = None
        self._chrome_drop_overlay: Optional[QWidget] = None
        self._chrome_drag_preview_hint: Optional[QWidget] = None
        self._chrome_drag_source_hint: Optional[QWidget] = None
        self._chrome_drag_ghost_hint: Optional[QWidget] = None
        self._chrome_preview_measuring = False
        self._widget_layout_locked = False
        # Load piece SVGs
        self._load_pieces()
        
        # Board state will be initialized when model is set or in fallback case

    def _material_padding_left(self, material_config: Dict[str, Any]) -> int:
        """Horizontal offset from the board to the material widget: ``material_widget.padding[3]``.

        Same convention as ``game_tags_widget.padding[3]`` for the board-adjacent gap.
        """
        pad = material_config.get("padding", [10, 10, 15, 10])
        if isinstance(pad, list) and len(pad) >= 4:
            try:
                return int(pad[3])
            except (TypeError, ValueError):
                pass
        return 10
    
    def _calculate_board_dimensions(self) -> dict:
        """Calculate board dimensions and positions.
        
        Returns:
            Dictionary with calculated dimensions:
            - board_size: Size of the board in pixels
            - square_size: Size of each square in pixels
            - start_x: X position where board squares start
            - start_y: Y position where board squares start
            - coord_border_start: X position where coordinate border starts
            - board_border_start: X position where board border starts
            - board_group_start_x: X position where board group (with coordinates) starts
            - total_board_width: Total width including coordinates and borders
            - total_board_height: Total height including borders and the bottom coordinate strip
        """
        self._sync_chrome_attachment()

        # Get widget dimensions
        width = self.width()
        height = self.height()
        widget_size = (width, height)
        
        eval_bar_visible = self.evaluation_bar and self.evaluation_bar.isVisible()
        material_widget_visible = self.material_widget and self.material_widget.isVisible()
        game_tags_widget_visible = self.game_tags_widget and self.game_tags_widget.isVisible()
        coordinates_visible = self._uses_outside_coordinates()
        chrome_visibility = self._chrome_visibility()
        layout_key = layout_fingerprint(self._widget_layout)
        game_tags_extent = self._game_tags_extent()
        clock_extent = self._clock_extent()
        
        # Check if cache is valid
        border_size = self._effective_border_size()
        if (self._cached_dimensions is not None and
            self._cached_widget_size == widget_size and
            self._cached_eval_bar_visible == eval_bar_visible and
            self._cached_material_widget_visible == material_widget_visible and
            self._cached_game_tags_widget_visible == game_tags_widget_visible and
            self._cached_coordinates_visible == coordinates_visible and
            getattr(self, '_cached_border_size', None) == border_size and
            getattr(self, '_cached_layout_fingerprint', None) == layout_key and
            getattr(self, '_cached_chrome_visibility', None) == chrome_visibility and
            getattr(self, '_cached_game_tags_extent', None) == game_tags_extent and
            getattr(self, '_cached_clock_extent', None) == clock_extent):
            return self._cached_dimensions
        
        # Calculate coordinate border width
        coord_border_width = self.coord_border_width if coordinates_visible else 0
        
        # Calculate board size with padding
        padding_left = self.padding[0]
        padding_top = self.padding[1]
        padding_right = self.padding[2]
        padding_bottom = self.padding[3]

        reserves = self._chrome_side_reserves()
        left_reserve = reserves["left"]
        right_reserve = reserves["right"]
        top_reserve = reserves["top"]
        bottom_reserve = reserves["bottom"]
        
        # Available space after padding and chrome widgets on each side
        available_width_no_coord = width - padding_left - padding_right - left_reserve - right_reserve
        available_height_no_coord = height - padding_top - padding_bottom - top_reserve - bottom_reserve
        
        # Board is square. The playing squares fit after the coordinate strip and both borders.
        available_width = available_width_no_coord - coord_border_width - border_size * 2
        available_height = available_height_no_coord - coord_border_width - border_size * 2
        
        board_size = min(available_width, available_height)
        square_size = board_size // self.square_count
        
        # Adjust board size to fit exact squares
        board_size = square_size * self.square_count
        
        # Calculate starting position
        # Center the board (with coordinate border) horizontally in the available space
        # Total width needed: coordinate border + board border + board squares
        total_board_width = coord_border_width + border_size * 2 + board_size
        total_board_height = border_size * 2 + board_size + coord_border_width
        
        board_group_start_x = padding_left + left_reserve + (available_width_no_coord - total_board_width) // 2
        
        # Coordinate border starts at the left edge of the centered group
        coord_border_start = board_group_start_x
        
        # Board border starts right after coordinate border
        board_border_start = coord_border_start + coord_border_width
        # Board squares start after board border
        start_x = board_border_start + border_size
        
        # Center vertically in the space left after top/bottom chrome.
        # start_y is the top of the squares, so the board border above them is included.
        start_y = (
            padding_top
            + top_reserve
            + border_size
            + (available_height_no_coord - total_board_height) // 2
        )
        
        # Cache the results
        self._cached_dimensions = {
            'board_size': board_size,
            'square_size': square_size,
            'start_x': start_x,
            'start_y': start_y,
            'coord_border_start': coord_border_start,
            'board_border_start': board_border_start,
            'board_group_start_x': board_group_start_x,
            'total_board_width': total_board_width,
            'total_board_height': total_board_height,
            'left_reserve': left_reserve,
            'top_reserve': top_reserve,
            'bottom_reserve': bottom_reserve,
            'available_width_no_coord': available_width_no_coord,
            'available_height_no_coord': available_height_no_coord,
            'border_size': border_size,
        }
        self._cached_widget_size = widget_size
        self._cached_eval_bar_visible = eval_bar_visible
        self._cached_material_widget_visible = material_widget_visible
        self._cached_border_size = border_size
        self._cached_game_tags_widget_visible = game_tags_widget_visible
        self._cached_coordinates_visible = coordinates_visible
        self._cached_layout_fingerprint = layout_key
        self._cached_chrome_visibility = chrome_visibility
        self._cached_game_tags_extent = game_tags_extent
        self._cached_clock_extent = clock_extent
        
        return self._cached_dimensions
    
    def _invalidate_cache(self) -> None:
        """Invalidate cached dimensions to force recalculation."""
        self._cached_dimensions = None
        self._cached_widget_size = None
        self._cached_eval_bar_visible = None
        self._cached_material_widget_visible = None
        self._cached_game_tags_widget_visible = None
        self._cached_coordinates_visible = None
        self._cached_layout_fingerprint = None
        self._cached_chrome_visibility = None
        self._cached_game_tags_extent = None
        self._cached_clock_extent = None

    def _game_tags_extent(self) -> Optional[Tuple[str, int, int, int]]:
        tags = getattr(self, "game_tags_widget", None)
        if tags is None or not tags.isVisible():
            return None
        side = str(normalize_layout(self._widget_layout)["game_tags_widget"]["side"])
        along = int(tags.preferred_along_size(side, max(1, max(self.width(), self.height()))))
        cross = int(tags.preferred_cross_size(side, along))
        return side, along, cross, len(getattr(tags, "_chips", []))

    def _chrome_visibility(self) -> Tuple[bool, bool, bool, bool, bool, bool, bool]:
        castling_visible = bool(
            getattr(self, "castling_rights_widget", None) and self.castling_rights_widget.isVisible()
        )
        return (
            bool(self.evaluation_bar and self.evaluation_bar.isVisible()),
            bool(self.material_widget and self.material_widget.isVisible()),
            bool(getattr(self, "game_tags_widget", None) and self.game_tags_widget.isVisible()),
            bool(self.show_turn_indicator),
            castling_visible,
            bool(getattr(self, "white_clock_widget", None) and self.white_clock_widget.isVisible()),
            bool(getattr(self, "black_clock_widget", None) and self.black_clock_widget.isVisible()),
        )

    def _chrome_visibility_map(self) -> Dict[str, bool]:
        eval_on, material_on, tags_on, turn_on, castling_on, white_clock_on, black_clock_on = (
            self._chrome_visibility()
        )
        return {
            "evaluation_bar": eval_on,
            "material_widget": material_on,
            "game_tags_widget": tags_on,
            "turn_indicator": turn_on,
            "castling_rights_widget": castling_on,
            "white_clock_widget": white_clock_on,
            "black_clock_widget": black_clock_on,
        }

    def _clock_extent(self) -> Tuple[Optional[Tuple[int, int]], Optional[Tuple[int, int]]]:
        def _size(widget: Optional[QWidget]) -> Optional[Tuple[int, int]]:
            if widget is None or not widget.isVisible():
                return None
            return int(widget.width()), int(widget.height())

        return (
            _size(getattr(self, "white_clock_widget", None)),
            _size(getattr(self, "black_clock_widget", None)),
        )

    def _board_config(self) -> Dict[str, Any]:
        return self.config.get("ui", {}).get("panels", {}).get("main", {}).get("board", {})

    def _load_widget_layout_style(self, board_config: Dict[str, Any]) -> None:
        layout_cfg = board_config.get("widget_layout", {}) or {}
        if not isinstance(layout_cfg, dict):
            layout_cfg = {}
        outline = layout_cfg.get("drop_outline", {}) or {}
        if not isinstance(outline, dict):
            outline = {}
        self._chrome_gap = max(0, int(layout_cfg.get("gap", 6)))
        self._chrome_min_stretch_size = max(1, int(layout_cfg.get("min_stretch_size", 40)))
        self._drop_outline_color = self._cfg_rgb(outline.get("color"), (92, 176, 255))
        self._drop_outline_border_alpha = self._cfg_alpha(outline.get("border_alpha"), 210)
        self._drop_outline_fill_alpha = self._cfg_alpha(outline.get("fill_alpha"), 28)
        self._drop_outline_border_width = max(0.1, float(outline.get("border_width", 1.4)))
        self._drop_outline_radius = max(0.0, float(outline.get("radius", 6)))
        self._drop_source_dim_alpha = self._cfg_alpha(outline.get("source_dim_alpha"), 50)
        self._drop_label_background = self._cfg_rgba(outline.get("label_background_color"), (24, 28, 36, 230))
        self._drop_label_border_alpha = self._cfg_alpha(outline.get("label_border_alpha"), 220)
        self._drop_label_border_width = max(0.1, float(outline.get("label_border_width", 1.2)))
        self._drop_label_text_color = self._cfg_rgb(outline.get("label_text_color"), (236, 242, 255))
        self._drop_label_padding_x = max(0, int(outline.get("label_padding_x", 18)))
        self._drop_label_padding_y = max(0, int(outline.get("label_padding_y", 10)))
        self._drop_label_offset = int(outline.get("label_offset", 14))
        self._drop_label_radius = max(0.0, float(outline.get("label_radius", 8)))

    @staticmethod
    def _cfg_alpha(value: Any, default: int) -> int:
        try:
            return max(0, min(255, int(value)))
        except (TypeError, ValueError):
            return default

    @staticmethod
    def _cfg_rgb(value: Any, default: Tuple[int, int, int]) -> Tuple[int, int, int]:
        if isinstance(value, (list, tuple)) and len(value) >= 3:
            try:
                return (int(value[0]), int(value[1]), int(value[2]))
            except (TypeError, ValueError):
                return default
        return default

    @staticmethod
    def _cfg_rgba(value: Any, default: Tuple[int, int, int, int]) -> Tuple[int, int, int, int]:
        if isinstance(value, (list, tuple)) and len(value) >= 3:
            try:
                alpha = int(value[3]) if len(value) >= 4 else 255
                return (int(value[0]), int(value[1]), int(value[2]), max(0, min(255, alpha)))
            except (TypeError, ValueError):
                return default
        return default

    def _widget_gap(self, widget_id: str, side: str = "left") -> int:
        board_config = self._board_config()
        if widget_id == "evaluation_bar":
            if side in ("top", "bottom"):
                return int(self.eval_bar_padding_horizontal)
            return int(self.eval_bar_padding_left)
        if widget_id == "material_widget":
            return int(self._material_padding_left(board_config.get("material_widget", {})))
        if widget_id == "game_tags_widget":
            tags_padding = board_config.get("game_tags_widget", {}).get("padding", [10, 10, 15, 10])
            if isinstance(tags_padding, list) and len(tags_padding) == 4:
                return int(tags_padding[3])
            return 10
        if widget_id in ("white_clock_widget", "black_clock_widget"):
            widget = getattr(self, widget_id, None)
            if widget is not None:
                return int(widget.board_gap())
            clock_padding = board_config.get("clock_widget", {}).get("padding", [])
            if isinstance(clock_padding, list) and len(clock_padding) == 4:
                return int(clock_padding[3])
            return 0
        if widget_id == "castling_rights_widget":
            pad = board_config.get("castling_rights_widget", {}).get("padding", [0, 0, 0, 14])
            if isinstance(pad, list) and len(pad) == 4:
                return int(pad[3])
            return 10
        if isinstance(self.indicator_padding, list) and len(self.indicator_padding) == 4:
            return int(self.indicator_padding[3])
        return 10

    def _widget_cross_size(self, widget_id: str, side: str) -> int:
        vertical_side = side in ("left", "right")
        if widget_id == "evaluation_bar" and self.evaluation_bar:
            return int(self.evaluation_bar.bar_width)
        if widget_id == "material_widget" and self.material_widget:
            return int(self.material_widget.width() if vertical_side else self.material_widget.height())
        if widget_id == "game_tags_widget" and getattr(self, "game_tags_widget", None):
            tags = self.game_tags_widget
            if vertical_side:
                return int(tags.widget_width)
            if self._game_tags_cross_override:
                return int(self._game_tags_cross_override)
            length = self._horizontal_chrome_length()
            grouped = visible_widgets(self._widget_layout, self._chrome_visibility_map())
            along = self._capped_game_tags_along_size(side, grouped.get(side, []), length, self._chrome_gap)
            return int(tags.preferred_cross_size(side, max(1, along)))
        if widget_id == "castling_rights_widget" and getattr(self, "castling_rights_widget", None):
            widget = self.castling_rights_widget
            return int(widget.width() if vertical_side else widget.height())
        if widget_id in ("white_clock_widget", "black_clock_widget"):
            widget = getattr(self, widget_id, None)
            if widget is not None:
                return int(widget.preferred_cross_size(side))
        return int(self.indicator_size)

    def _widget_along_size(self, widget_id: str, side: str, max_along: Optional[int] = None) -> int:
        vertical_side = side in ("left", "right")
        if widget_id in STRETCH_WIDGETS:
            return 0
        if widget_id == "game_tags_widget" and getattr(self, "game_tags_widget", None):
            limit = int(max_along) if max_along is not None else max(1, max(self.width(), self.height()))
            return int(self.game_tags_widget.preferred_along_size(side, max(1, limit)))
        if widget_id == "material_widget" and self.material_widget:
            return int(self.material_widget.height() if vertical_side else self.material_widget.width())
        if widget_id == "castling_rights_widget" and getattr(self, "castling_rights_widget", None):
            widget = self.castling_rights_widget
            return int(widget.height() if vertical_side else widget.width())
        if widget_id in ("white_clock_widget", "black_clock_widget"):
            widget = getattr(self, widget_id, None)
            if widget is not None:
                limit = int(max_along) if max_along is not None else 0
                return int(widget.preferred_along_size(side, limit))
        return int(self.indicator_size)

    def _capped_game_tags_along_size(self, side: str, widget_ids: List[str], length: int, gap: int) -> int:
        """Keep game tags at content size, shrinking only when the side is full."""
        preferred = self._widget_along_size("game_tags_widget", side, length)
        others = [widget_id for widget_id in widget_ids if widget_id != "game_tags_widget"]
        gaps_total = gap * max(0, len(widget_ids) - 1)
        fixed_others = 0
        stretch_count = 0
        for widget_id in others:
            if widget_id in STRETCH_WIDGETS:
                stretch_count += 1
            else:
                fixed_others += self._widget_along_size(widget_id, side, length)
        reserved = fixed_others + gaps_total + (self._chrome_min_stretch_size * stretch_count)
        remaining = max(0, int(length) - reserved)
        min_size = int(self.game_tags_widget.minimum_content_extent())
        if remaining <= 0:
            return min(preferred, min_size)
        return max(min(preferred, remaining), min(min_size, remaining))

    def _sync_chrome_attachment(self) -> None:
        """Apply side-dependent chrome orientation before measuring reserved space."""
        layout = normalize_layout(self._widget_layout)
        if self.evaluation_bar:
            side = str(layout["evaluation_bar"]["side"])
            self.evaluation_bar.set_orientation("horizontal" if side in ("top", "bottom") else "vertical")
        if getattr(self, "game_tags_widget", None):
            self.game_tags_widget.set_attachment_side(str(layout["game_tags_widget"]["side"]))
        for clock_id in ("white_clock_widget", "black_clock_widget"):
            widget = getattr(self, clock_id, None)
            if widget is not None:
                widget.set_attachment_side(str(layout[clock_id]["side"]))
        if getattr(self, "material_widget", None):
            side = str(layout["material_widget"]["side"])
            if side in ("top", "bottom"):
                available = self._material_along_limit or self._horizontal_chrome_length()
            else:
                available = None
                self._material_along_limit = None
            self.material_widget.set_attachment_side(side, available)

    def _horizontal_chrome_length(self) -> int:
        """Board-group width available to widgets on the top or bottom."""
        grouped = visible_widgets(self._widget_layout, self._chrome_visibility_map())
        left = 0
        right = 0
        for side, bucket in (("left", "left"), ("right", "right")):
            thickness = 0
            for widget_id in grouped.get(side, []):
                if widget_id == "game_tags_widget" and self._game_tags_are_empty():
                    continue
                thickness = max(
                    thickness,
                    self._widget_gap(widget_id, side) + self._widget_cross_size(widget_id, side),
                )
            if bucket == "left":
                left = thickness
            else:
                right = thickness
        coord = self._coordinate_extent()
        border = self._effective_border_size()
        usable = self.width() - self.padding[0] - self.padding[2] - left - right - coord - border * 2
        return max(1, usable)

    def _chrome_side_reserves(self) -> Dict[str, int]:
        grouped = visible_widgets(self._widget_layout, self._chrome_visibility_map())
        reserves = {"left": 0, "right": 0, "top": 0, "bottom": 0}
        for side, widget_ids in grouped.items():
            thickness = 0
            for widget_id in widget_ids:
                if widget_id == "game_tags_widget" and self._game_tags_are_empty():
                    continue
                thickness = max(
                    thickness,
                    self._widget_gap(widget_id, side) + self._widget_cross_size(widget_id, side),
                )
            reserves[side] = thickness
        return reserves

    def set_widget_layout(self, layout: Any) -> None:
        """Apply a chrome layout and reflow the board."""
        self._widget_layout = normalize_layout(layout)
        self._reflow_chrome()

    def _reflow_chrome(self) -> None:
        """Recalculate board size and place every visible chrome widget."""
        self._invalidate_cache()
        self._calculate_board_dimensions()
        self._apply_chrome_layout()
        self._sync_3d_board_geometry()
        self.update()

    def _apply_chrome_layout(self) -> None:
        self._calculate_board_dimensions()
        group_left, group_top, group_right, group_bottom = self._board_group_edges()
        grouped = visible_widgets(self._widget_layout, self._chrome_visibility_map())
        self._turn_indicator_rect = None
        self._chrome_slots = {}

        self._sync_chrome_attachment()

        layout = normalize_layout(self._widget_layout)
        for side, widget_ids in grouped.items():
            if not widget_ids:
                continue
            vertical_side = side in ("left", "right")
            length = (group_bottom - group_top) if vertical_side else (group_right - group_left)
            origin = group_top if vertical_side else group_left
            gap = self._chrome_gap
            start_items = []
            center_items = []
            end_items = []
            defer_empty_tags = self._game_tags_are_empty() and "game_tags_widget" in widget_ids
            for widget_id in widget_ids:
                if defer_empty_tags and widget_id == "game_tags_widget":
                    continue
                if widget_id == "game_tags_widget":
                    along_size = self._capped_game_tags_along_size(side, widget_ids, length, gap)
                else:
                    along_size = self._widget_along_size(widget_id, side, length)
                item = {
                    "widget_id": widget_id,
                    "along_size": along_size,
                    "stretch": widget_id in STRETCH_WIDGETS,
                }
                align = str(layout[widget_id]["align"])
                if align == "end":
                    end_items.append(item)
                elif align == "center":
                    center_items.append(item)
                else:
                    start_items.append(item)
            packed = pack_aligned_side(
                length,
                start_items,
                end_items,
                gap,
                center_items=center_items,
                min_stretch=self._chrome_min_stretch_size,
            )
            band = self._chrome_side_reserves()[side]
            for item in packed:
                widget_id = str(item["widget_id"])
                along = origin + int(item["offset"])
                size = int(item["size"])
                self._place_chrome_widget(
                    widget_id,
                    side,
                    along,
                    size,
                    group_left,
                    group_top,
                    group_right,
                    group_bottom,
                    band,
                )
            if defer_empty_tags:
                self._place_empty_game_tags(
                    side,
                    str(layout["game_tags_widget"]["align"]),
                    origin,
                    length,
                    gap,
                    group_left,
                    group_top,
                    group_right,
                    group_bottom,
                    band,
                )

        self._fit_material_along_size()
        self._fit_game_tags_cross_size()

    def _place_chrome_widget(
        self,
        widget_id: str,
        side: str,
        along: int,
        along_size: int,
        group_left: int,
        group_top: int,
        group_right: int,
        group_bottom: int,
        band: int,
    ) -> None:
        gap = self._widget_gap(widget_id, side)
        cross = self._widget_cross_size(widget_id, side)
        if side == "left":
            x = group_left - gap - cross
            y = along
            w, h = cross, along_size
        elif side == "right":
            x = group_right + gap
            y = along
            w, h = cross, along_size
        elif side == "top":
            x = along
            y = group_top - gap - cross
            w, h = along_size, cross
        else:
            x = along
            y = group_bottom + gap
            w, h = along_size, cross

        if widget_id == "turn_indicator":
            self._turn_indicator_rect = (int(x), int(y), int(self.indicator_size), int(self.indicator_size))
            self._chrome_slots[widget_id] = (
                side,
                QRect(int(x), int(y), int(self.indicator_size), int(self.indicator_size)),
            )
            return

        widget = {
            "evaluation_bar": self.evaluation_bar,
            "material_widget": self.material_widget,
            "game_tags_widget": getattr(self, "game_tags_widget", None),
            "castling_rights_widget": getattr(self, "castling_rights_widget", None),
            "white_clock_widget": getattr(self, "white_clock_widget", None),
            "black_clock_widget": getattr(self, "black_clock_widget", None),
        }.get(widget_id)
        if widget is None:
            return
        if widget_id == "evaluation_bar":
            widget.setGeometry(int(x), int(y), int(w), int(h))
        elif widget_id == "game_tags_widget":
            widget.setGeometry(int(x), int(y), int(w), int(max(h, 1)))
        else:
            widget.setGeometry(int(x), int(y), int(widget.width()), int(widget.height()))
            # Keep fixed-size widgets aligned to the packed slot.
            widget.move(int(x), int(y))
        self._chrome_slots[widget_id] = (side, QRect(widget.geometry()))

    def _game_tags_are_empty(self) -> bool:
        tags = getattr(self, "game_tags_widget", None)
        return bool(tags is not None and tags.isVisible() and not getattr(tags, "_chips", None))

    def _place_empty_game_tags(
        self,
        side: str,
        align: str,
        origin: int,
        length: int,
        gap: int,
        group_left: int,
        group_top: int,
        group_right: int,
        group_bottom: int,
        band: int,
    ) -> None:
        """Place an empty tags hit target without reserving board space."""
        tags = self.game_tags_widget
        occupied = []
        vertical = side in ("left", "right")
        for widget_id, slot in self._chrome_slots.items():
            if widget_id == "game_tags_widget" or slot[0] != side:
                continue
            rect = slot[1]
            if vertical:
                occupied.append((rect.top() - origin, rect.bottom() - origin))
            else:
                occupied.append((rect.left() - origin, rect.right() - origin))
        preferred = min(
            max(1, int(length)),
            max(int(tags.minimum_content_extent()), int(tags.context_menu_padding())),
        )
        minimum = min(preferred, max(1, int(tags.minimum_content_extent())))
        size = preferred
        offset = 0
        while size >= minimum:
            if align == "end":
                desired = max(0, length - size)
            elif align == "center":
                desired = max(0, (length - size) // 2)
            else:
                desired = 0
            candidate = self._free_along_offset(desired, size, length, gap, occupied)
            fits = candidate >= 0 and candidate + size <= length
            if fits:
                for start, end in occupied:
                    if candidate < end + gap and candidate + size + gap > start:
                        fits = False
                        break
            if fits:
                offset = candidate
                break
            size -= 1
        else:
            size = minimum
            if align == "end":
                desired = max(0, length - size)
            elif align == "center":
                desired = max(0, (length - size) // 2)
            else:
                desired = 0
            offset = self._free_along_offset(desired, size, length, gap, occupied)
        along = origin + offset
        band = int(self._chrome_side_reserves()[side])
        if band > 0:
            board_gap = self._widget_gap("game_tags_widget", side)
            cross = max(1, band - board_gap)
        elif side == "left":
            board_gap = 0
            cross = max(1, group_left)
        elif side == "right":
            board_gap = 0
            cross = max(1, self.width() - group_right)
        elif side == "top":
            board_gap = 0
            cross = max(1, group_top)
        else:
            board_gap = 0
            cross = max(1, self.height() - group_bottom)

        if side == "left":
            x = group_left - board_gap - cross
            y = along
            w, h = cross, size
        elif side == "right":
            x = group_right + board_gap
            y = along
            w, h = cross, size
        elif side == "top":
            x = along
            y = group_top - board_gap - cross
            w, h = size, cross
        else:
            x = along
            y = group_bottom + board_gap
            w, h = size, cross

        tags.setMinimumSize(0, 0)
        tags.setMaximumSize(16777215, 16777215)
        tags.setGeometry(int(x), int(y), int(max(1, w)), int(max(1, h)))
        tags.raise_()
        self._chrome_slots["game_tags_widget"] = (side, QRect(tags.geometry()))

    def _free_along_offset(
        self,
        desired: int,
        size: int,
        length: int,
        gap: int,
        occupied: List[Tuple[int, int]],
    ) -> int:
        def fits(offset: int) -> bool:
            if offset < 0 or offset + size > length:
                return False
            for start, end in occupied:
                if offset < end + gap and offset + size + gap > start:
                    return False
            return True

        if fits(desired):
            return desired
        for delta in range(1, max(1, length)):
            for candidate in (desired - delta, desired + delta):
                if fits(candidate):
                    return candidate
        return max(0, min(desired, max(0, length - size)))

    def _fit_material_along_size(self) -> None:
        """Switch the top/bottom material row to two lines when the board is narrow."""
        material = getattr(self, "material_widget", None)
        if material is None or not material.isVisible():
            return
        side = str(normalize_layout(self._widget_layout)["material_widget"]["side"])
        if side not in ("top", "bottom"):
            return
        group_left, _group_top, group_right, _group_bottom = self._board_group_edges()
        available = max(1, group_right - group_left)
        if self._material_along_limit == available and material.width() <= available:
            return
        before = (material.width(), material.height(), self._material_along_limit)
        self._material_along_limit = available
        material.set_attachment_side(side, available)
        if (material.width(), material.height(), self._material_along_limit) != before:
            self._reflow_chrome()

    def _fit_game_tags_cross_size(self) -> None:
        """Grow the top/bottom tags band if the placed width wraps onto extra rows."""
        tags = getattr(self, "game_tags_widget", None)
        if tags is None or not tags.isVisible() or self._game_tags_are_empty():
            self._game_tags_cross_override = None
            return
        side = str(normalize_layout(self._widget_layout)["game_tags_widget"]["side"])
        if side not in ("top", "bottom"):
            self._game_tags_cross_override = None
            return
        needed = int(tags.preferred_cross_size(side, max(1, tags.width())))
        if abs(needed - tags.height()) <= 1:
            self._game_tags_cross_override = needed
            return
        if self._game_tags_cross_override == needed:
            return
        self._game_tags_cross_override = needed
        self._reflow_chrome()

    def _setup_chrome_drag(self) -> None:
        """Enable mouse dragging for chrome widgets around the board."""
        self._chrome_drop_overlay = _ChromeDropOverlay(self)
        self._chrome_drop_overlay.setGeometry(self.rect())
        self._chrome_drop_overlay.hide()
        for widget in self._chrome_drag_widgets():
            widget.installEventFilter(self)
            if widget is getattr(self, "game_tags_widget", None):
                for child in widget.findChildren(QPushButton):
                    self._install_game_tags_chip_drag_filter(child)

    def _chrome_drag_widgets(self) -> List[QWidget]:
        widgets: List[QWidget] = []
        for attr in (
            "evaluation_bar",
            "material_widget",
            "game_tags_widget",
            "castling_rights_widget",
            "white_clock_widget",
            "black_clock_widget",
        ):
            widget = getattr(self, attr, None)
            if widget is not None:
                widgets.append(widget)
        return widgets

    def _chrome_drag_threshold(self) -> int:
        app = QApplication.instance()
        start = int(app.startDragDistance()) if app is not None else 10
        return max(6, start)

    def _chrome_widget_id_for_object(self, obj: Any) -> Optional[str]:
        mapping = {
            getattr(self, "evaluation_bar", None): "evaluation_bar",
            getattr(self, "material_widget", None): "material_widget",
            getattr(self, "game_tags_widget", None): "game_tags_widget",
            getattr(self, "castling_rights_widget", None): "castling_rights_widget",
            getattr(self, "white_clock_widget", None): "white_clock_widget",
            getattr(self, "black_clock_widget", None): "black_clock_widget",
        }
        if obj in mapping:
            return mapping[obj]
        if self._is_game_tags_chip(obj):
            return "game_tags_widget"
        return None

    def _is_game_tags_chip(self, obj: Any) -> bool:
        tags = getattr(self, "game_tags_widget", None)
        return isinstance(obj, QPushButton) and tags is not None and obj.parent() is tags

    def _install_game_tags_chip_drag_filter(self, chip: QWidget) -> None:
        chip.installEventFilter(self)

    def _event_pos_on_board(self, obj: Any, event: Any) -> QPoint:
        if hasattr(event, "position"):
            local = event.position().toPoint()
        else:
            local = event.pos()
        if obj is self:
            return local
        return obj.mapTo(self, local)

    def _chrome_press_on_widget(self, pos: QPoint) -> bool:
        if self._turn_indicator_hit(pos):
            return True
        for widget_id, slot in self._chrome_slots.items():
            if widget_id == "turn_indicator":
                continue
            if slot[1].contains(pos):
                return True
        return False

    def _turn_indicator_hit(self, pos: QPoint) -> bool:
        if not self.show_turn_indicator or self._turn_indicator_rect is None:
            return False
        x, y, w, h = self._turn_indicator_rect
        return QRect(int(x), int(y), int(w), int(h)).contains(pos)

    def _uses_outside_coordinates(self) -> bool:
        """Return True when the 2D board reserves an outside coordinate strip."""
        if not self.show_coordinates:
            return False
        return not getattr(self, "_use_3d_board", False)

    def _coordinate_extent(self) -> int:
        """Width of the rank/file coordinate strip, or 0 when coordinates are hidden."""
        return int(self.coord_border_width) if self._uses_outside_coordinates() else 0

    def _board_group_edges(self) -> Tuple[int, int, int, int]:
        dims = self._calculate_board_dimensions()
        start_x = int(dims["start_x"])
        start_y = int(dims["start_y"])
        board_size = int(dims["board_size"])
        border_size = int(dims.get("border_size", self._effective_border_size()))
        group_left = int(dims["board_group_start_x"])
        group_top = start_y - border_size
        group_right = start_x + board_size + border_size
        group_bottom = start_y + board_size + border_size + self._coordinate_extent()
        return group_left, group_top, group_right, group_bottom

    def _chrome_side_at(self, pos: QPoint) -> str:
        group_left, group_top, group_right, group_bottom = self._board_group_edges()
        x = int(pos.x())
        y = int(pos.y())
        if x < group_left or x > group_right or y < group_top or y > group_bottom:
            overflow_left = group_left - x
            overflow_right = x - group_right
            overflow_top = group_top - y
            overflow_bottom = y - group_bottom
            best_side = "left"
            best_overflow = overflow_left
            for side, overflow in (
                ("right", overflow_right),
                ("top", overflow_top),
                ("bottom", overflow_bottom),
            ):
                if overflow > best_overflow:
                    best_side = side
                    best_overflow = overflow
            if best_overflow > 0:
                return best_side
        dist_left = abs(x - group_left)
        dist_right = abs(group_right - x)
        dist_top = abs(y - group_top)
        dist_bottom = abs(group_bottom - y)
        nearest = min(
            (dist_left, "left"),
            (dist_right, "right"),
            (dist_top, "top"),
            (dist_bottom, "bottom"),
        )
        return nearest[1]

    def _visible_chrome_on_side(
        self,
        side: str,
        *,
        align: Optional[str] = None,
        exclude: Optional[str] = None,
    ) -> List[str]:
        grouped = visible_widgets(self._widget_layout, self._chrome_visibility_map())
        layout = normalize_layout(self._widget_layout)
        visible = [widget_id for widget_id in grouped.get(side, []) if widget_id != exclude]
        if align is None:
            return visible
        return [widget_id for widget_id in visible if str(layout[widget_id]["align"]) == align]

    def _full_insert_index(
        self,
        side: str,
        align: str,
        visible_remaining: List[str],
        visible_index: int,
    ) -> int:
        dragged = self._chrome_drag_widget_id
        remaining = [
            widget_id
            for widget_id in widgets_on_side(self._widget_layout, side, align)
            if widget_id != dragged
        ]
        if not visible_remaining:
            return len(remaining)
        if visible_index <= 0:
            return remaining.index(visible_remaining[0])
        if visible_index >= len(visible_remaining):
            return remaining.index(visible_remaining[-1]) + 1
        return remaining.index(visible_remaining[visible_index])

    def _chrome_align_at(self, side: str, pos: QPoint) -> str:
        group_left, group_top, group_right, group_bottom = self._board_group_edges()
        if side in ("left", "right"):
            span = max(1, group_bottom - group_top)
            along = int(pos.y()) - group_top
        else:
            span = max(1, group_right - group_left)
            along = int(pos.x()) - group_left
        third = span / 3
        if along < third:
            return "start"
        if along < third * 2:
            return "center"
        return "end"

    def _chrome_drop_target(self, pos: QPoint) -> Tuple[str, str, int]:
        side = self._chrome_side_at(pos)
        align = self._chrome_align_at(side, pos)
        visible_remaining = self._visible_chrome_on_side(
            side,
            align=align,
            exclude=self._chrome_drag_widget_id,
        )
        vertical = side in ("left", "right")
        along = int(pos.y() if vertical else pos.x())
        visible_index = 0
        for index, widget_id in enumerate(visible_remaining):
            slot = self._chrome_slots.get(widget_id)
            if slot is None:
                continue
            rect = slot[1]
            midpoint = rect.center().y() if vertical else rect.center().x()
            if along < midpoint:
                visible_index = index
                break
            visible_index = index + 1
        return side, align, self._full_insert_index(side, align, visible_remaining, visible_index)

    def _arm_chrome_drag(self, widget_id: str, pos: QPoint) -> None:
        if self._widget_layout_locked:
            return
        self._chrome_drag_widget_id = widget_id
        self._chrome_drag_press_pos = QPoint(pos)
        self._chrome_dragging = False
        self._chrome_drag_pos = QPoint(pos)

    def _cancel_chrome_drag_arm(self) -> None:
        if self._chrome_dragging:
            return
        self._chrome_drag_widget_id = None
        self._chrome_drag_press_pos = None
        self._chrome_drag_pos = None

    def _start_chrome_drag(self, pos: QPoint) -> None:
        if self._widget_layout_locked or not self._chrome_drag_widget_id:
            return
        self._chrome_dragging = True
        self.grabMouse()
        self.setCursor(Qt.CursorShape.ClosedHandCursor)
        if self._3d_board_visible():
            # A translucent sibling overlay over QOpenGLWidget makes macOS
            # sample an unbound texture when the drag moves onto the 3D board.
            if self._chrome_drop_overlay is not None:
                self._chrome_drop_overlay.hide()
            self._ensure_3d_drag_hints()
        elif self._chrome_drop_overlay is not None:
            self._chrome_drop_overlay.setGeometry(self.rect())
            self._chrome_drop_overlay.show()
            self._raise_chrome_drop_overlay()
        self._update_chrome_drag(pos)

    def _3d_board_visible(self) -> bool:
        widget = getattr(self, "board_3d_widget", None)
        return widget is not None and widget.isVisible()

    def _update_chrome_drag(self, pos: QPoint) -> None:
        self._chrome_drag_pos = QPoint(pos)
        side, align, index = self._chrome_drop_target(pos)
        self._chrome_drop_side = side
        self._chrome_drop_align = align
        self._chrome_drop_index = index
        if self._3d_board_visible():
            self.update()
            self._update_3d_drag_hints()
        elif self._chrome_drop_overlay is not None:
            # Repaint only. Raising a translucent overlay over the 3D
            # QOpenGLWidget on every mouse move can crash Mesa.
            self._chrome_drop_overlay.update()

    def _finish_chrome_drag(self, *, commit: bool) -> None:
        widget_id = self._chrome_drag_widget_id
        side = self._chrome_drop_side
        align = self._chrome_drop_align
        index = self._chrome_drop_index
        was_dragging = self._chrome_dragging
        self._chrome_dragging = False
        self._chrome_drag_widget_id = None
        self._chrome_drag_press_pos = None
        self._chrome_drag_pos = None
        self._chrome_drop_side = None
        self._chrome_drop_align = None
        self._chrome_drop_index = None
        if was_dragging:
            self.releaseMouse()
            self.unsetCursor()
        if self._chrome_drop_overlay is not None:
            self._chrome_drop_overlay.hide()
        self._hide_3d_drag_hints()
        if commit and was_dragging and widget_id and side is not None and align is not None and index is not None:
            self._commit_chrome_drop(widget_id, side, align, index)
        self.update()
        if self._3d_board_visible():
            self.board_3d_widget.update()

    def _chrome_layout_controller(self) -> Any:
        widget: Any = self
        while widget is not None:
            controller = getattr(widget, "controller", None)
            if controller is not None and hasattr(controller, "place_board_widget"):
                return controller
            parent = widget.parent() if hasattr(widget, "parent") else None
            widget = parent() if callable(parent) else parent
        mw = QApplication.activeWindow()
        if mw is None:
            return None
        controller = getattr(mw, "controller", None)
        if controller is not None and hasattr(controller, "place_board_widget"):
            return controller
        return None

    def _commit_chrome_drop(self, widget_id: str, side: str, align: str, index: int) -> None:
        controller = self._chrome_layout_controller()
        if controller is None:
            return
        controller.place_board_widget(widget_id, side, index, align)

    def _handle_chrome_pointer_event(self, widget_id: str, board_pos: QPoint, event: Any) -> bool:
        if self._flip_animating or self._widget_layout_locked:
            return False
        event_type = event.type()
        if event_type == QEvent.Type.MouseButtonPress and event.button() == Qt.MouseButton.LeftButton:
            self._arm_chrome_drag(widget_id, board_pos)
            return True
        if event_type == QEvent.Type.MouseMove:
            if self._chrome_dragging:
                self._update_chrome_drag(board_pos)
                return True
            if (
                self._chrome_drag_widget_id
                and self._chrome_drag_press_pos is not None
                and (board_pos - self._chrome_drag_press_pos).manhattanLength() >= self._chrome_drag_threshold()
            ):
                self._start_chrome_drag(board_pos)
                return True
            return False
        if event_type == QEvent.Type.MouseButtonRelease and event.button() == Qt.MouseButton.LeftButton:
            if self._chrome_dragging:
                self._finish_chrome_drag(commit=True)
                return True
            self._cancel_chrome_drag_arm()
            return False
        return False

    def eventFilter(self, obj, event) -> bool:  # noqa: N802
        if event.type() == QEvent.Type.ChildAdded and obj is getattr(self, "game_tags_widget", None):
            child = event.child()
            # PyQt reports a new chip as QWidget during ChildAdded, before the
            # QPushButton wrapper exists, so parentage is the reliable check.
            if isinstance(child, QWidget) and child.parent() is obj:
                self._install_game_tags_chip_drag_filter(child)
            return False
        if event.type() == QEvent.Type.ContextMenu and self._is_game_tags_chip(obj):
            self._show_game_tags_context_menu(event.globalPos())
            return True
        widget_id = self._chrome_widget_id_for_object(obj)
        if widget_id and event.type() in (
            QEvent.Type.MouseButtonPress,
            QEvent.Type.MouseMove,
            QEvent.Type.MouseButtonRelease,
        ):
            if self._handle_chrome_pointer_event(widget_id, self._event_pos_on_board(obj, event), event):
                return True
        return super().eventFilter(obj, event)

    def _game_tags_context_hit(self, pos: QPoint) -> bool:
        """True when ``pos`` is on the tags widget or in its nearby empty hit margin."""
        tags = getattr(self, "game_tags_widget", None)
        if tags is None or not tags.isVisible():
            return False
        margin = int(tags.context_menu_padding())
        hit = tags.geometry().adjusted(-margin, -margin, margin, margin)
        if not hit.contains(pos):
            return False
        group_left, group_top, group_right, group_bottom = self._board_group_edges()
        board_rect = QRect(
            group_left,
            group_top,
            max(1, group_right - group_left),
            max(1, group_bottom - group_top),
        )
        if board_rect.contains(pos) and not tags.geometry().contains(pos):
            return False
        if self._turn_indicator_hit(pos):
            return False
        for widget_id, slot in self._chrome_slots.items():
            if widget_id == "game_tags_widget":
                continue
            if slot[1].contains(pos):
                return False
        return True

    def _show_game_tags_context_menu(self, global_pos: QPoint) -> None:
        tags = getattr(self, "game_tags_widget", None)
        if tags is None:
            return
        tags._on_context_menu_requested(tags.mapFromGlobal(global_pos))

    def _chrome_drop_preview_rect(self) -> Optional[QRect]:
        """Landing footprint the dragged widget will occupy after the drop."""
        if self._chrome_preview_measuring:
            return None
        widget_id = self._chrome_drag_widget_id
        side = self._chrome_drop_side
        align = self._chrome_drop_align
        index = self._chrome_drop_index
        if not widget_id or side is None or align is None or index is None:
            return None

        saved_layout = self._widget_layout
        saved_material_limit = self._material_along_limit
        saved_tags_override = self._game_tags_cross_override
        self._chrome_preview_measuring = True
        try:
            self._widget_layout = place_widget(saved_layout, widget_id, side, int(index), align)
            self._invalidate_cache()
            self._apply_chrome_layout()
            slot = self._chrome_slots.get(widget_id)
            if slot is None:
                return None
            return QRect(slot[1])
        finally:
            self._widget_layout = saved_layout
            self._material_along_limit = saved_material_limit
            self._game_tags_cross_override = saved_tags_override
            self._invalidate_cache()
            self._apply_chrome_layout()
            self._chrome_preview_measuring = False

    def _chrome_drag_ghost_rect(self) -> Optional[QRect]:
        if not self._chrome_dragging or not self._chrome_drag_widget_id or self._chrome_drag_pos is None:
            return None
        label = WIDGET_LABELS.get(self._chrome_drag_widget_id, self._chrome_drag_widget_id)
        metrics = QFontMetrics(self.font())
        text_w = metrics.horizontalAdvance(label) + self._drop_label_padding_x
        text_h = metrics.height() + self._drop_label_padding_y
        ghost_x = int(self._chrome_drag_pos.x() + self._drop_label_offset)
        ghost_y = int(self._chrome_drag_pos.y() + self._drop_label_offset)
        if ghost_x + text_w > self.width() - 4:
            ghost_x = int(self._chrome_drag_pos.x() - text_w - 10)
        if ghost_y + text_h > self.height() - 4:
            ghost_y = int(self._chrome_drag_pos.y() - text_h - 10)
        ghost = QRect(max(4, ghost_x), max(4, ghost_y), text_w, text_h)
        preview = self._chrome_drop_preview_rect()
        if preview is not None and ghost.intersects(preview):
            ghost.moveTop(min(self.height() - text_h - 4, preview.bottom() + 8))
        return ghost

    def _ensure_3d_drag_hints(self) -> None:
        if self._chrome_drag_preview_hint is None:
            self._chrome_drag_preview_hint = _ChromeDragHint(self, "preview")
            self._chrome_drag_source_hint = _ChromeDragHint(self, "source")
            self._chrome_drag_ghost_hint = _ChromeDragHint(self, "ghost")
        self._update_3d_drag_hints()

    def _update_3d_drag_hints(self) -> None:
        if not self._3d_board_visible() or not self._chrome_dragging:
            self._hide_3d_drag_hints()
            return
        self._place_3d_drag_hint(self._chrome_drag_preview_hint, self._chrome_drop_preview_rect())
        source = self._chrome_slots.get(self._chrome_drag_widget_id or "")
        self._place_3d_drag_hint(
            self._chrome_drag_source_hint,
            None if source is None else source[1],
        )
        self._place_3d_drag_hint(self._chrome_drag_ghost_hint, self._chrome_drag_ghost_rect())
        self._raise_3d_drag_hints()

    def _place_3d_drag_hint(self, hint: Optional[QWidget], rect: Optional[QRect]) -> None:
        if hint is None:
            return
        if rect is None or rect.width() <= 0 or rect.height() <= 0:
            hint.hide()
            return
        hint.setGeometry(rect)
        hint.show()
        hint.update()

    def _raise_3d_drag_hints(self) -> None:
        for hint in (
            self._chrome_drag_preview_hint,
            self._chrome_drag_source_hint,
            self._chrome_drag_ghost_hint,
        ):
            if hint is not None and not hint.isHidden():
                hint.raise_()

    def _hide_3d_drag_hints(self) -> None:
        for hint in (
            self._chrome_drag_preview_hint,
            self._chrome_drag_source_hint,
            self._chrome_drag_ghost_hint,
        ):
            if hint is not None:
                hint.hide()

    def _paint_chrome_drop_indicator(self, painter: QPainter) -> None:
        if not self._chrome_dragging or not self._chrome_drag_widget_id:
            return
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        red, green, blue = self._drop_outline_color
        preview = self._chrome_drop_preview_rect()
        if preview is not None and preview.width() > 0 and preview.height() > 0:
            painter.setPen(
                QPen(
                    QColor(red, green, blue, self._drop_outline_border_alpha),
                    self._drop_outline_border_width,
                    Qt.PenStyle.DashLine,
                )
            )
            painter.setBrush(QBrush(QColor(red, green, blue, self._drop_outline_fill_alpha)))
            painter.drawRoundedRect(QRectF(preview), self._drop_outline_radius, self._drop_outline_radius)

        source = self._chrome_slots.get(self._chrome_drag_widget_id)
        if source is not None:
            painter.fillRect(source[1], QColor(0, 0, 0, self._drop_source_dim_alpha))

        ghost = self._chrome_drag_ghost_rect()
        if ghost is not None:
            label = WIDGET_LABELS.get(self._chrome_drag_widget_id, self._chrome_drag_widget_id)
            painter.setPen(
                QPen(QColor(red, green, blue, self._drop_label_border_alpha), self._drop_label_border_width)
            )
            label_bg = self._drop_label_background
            painter.setBrush(QBrush(QColor(label_bg[0], label_bg[1], label_bg[2], label_bg[3])))
            painter.drawRoundedRect(QRectF(ghost), self._drop_label_radius, self._drop_label_radius)
            text = self._drop_label_text_color
            painter.setPen(QPen(QColor(text[0], text[1], text[2])))
            painter.drawText(ghost, int(Qt.AlignmentFlag.AlignCenter), label)
    
    def paintEvent(self, event) -> None:
        """Paint the chess board."""
        painter = QPainter(self)
        if not painter.isActive():
            return
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        
        # Get calculated dimensions (cached if possible)
        dims = self._calculate_board_dimensions()
        
        # Use cached dimensions
        self.board_size = dims['board_size']
        self.square_size = dims['square_size']
        start_x = dims['start_x']
        start_y = dims['start_y']
        coord_border_start = dims['coord_border_start']
        board_border_start = dims['board_border_start']
        coord_border_width = self._coordinate_extent()
        border_size = dims.get('border_size', self._effective_border_size())
        border_color_rgb = self._effective_border_color()
        light_rgb = self._effective_light_square_color()
        dark_rgb = self._effective_dark_square_color()

        # Flip animation draws pre-rendered board faces scaled on X. Painting SVGs
        # under a near-zero scale triggers QPainter engine warnings on Windows.
        if self._flip_animating and not self._painting_flip_snapshot:
            progress = self._flip_anim_progress
            if progress < 0.5:
                frame = self._flip_from_pixmap
                sx = 1.0 - 2.0 * progress  # 1 → 0
            else:
                frame = self._flip_to_pixmap
                sx = 2.0 * progress - 1.0  # 0 → 1
            if frame is not None and not frame.isNull() and sx >= 0.001:
                rect = self._flip_frame_rect or self._flip_board_rect(dims)
                cx = rect.x() + rect.width() / 2.0
                cy = rect.y() + rect.height() / 2.0
                painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
                painter.save()
                painter.translate(cx, cy)
                painter.scale(sx, 1.0)
                painter.translate(-cx, -cy)
                painter.drawPixmap(rect.topLeft(), frame)
                painter.restore()
            # Keep side-to-move (and other chrome) fixed like castling-rights — not in the flip.
            if self.show_turn_indicator:
                self._draw_turn_indicator(painter)
            return

        snapshotting = self._painting_flip_snapshot
        use_3d = (
            not snapshotting
            and getattr(self, "board_3d_widget", None) is not None
            and self.board_3d_widget.isVisible()
        )
        if use_3d:
            board_3d = (
                self.config.get("ui", {})
                .get("panels", {})
                .get("main", {})
                .get("board", {})
                .get("board_3d", {})
            )
            bg = board_3d["background_color"]
            painter.fillRect(
                QRect(
                    board_border_start,
                    start_y - border_size,
                    self.board_size + border_size * 2,
                    self.board_size + border_size * 2,
                ),
                QBrush(QColor(int(bg[0]), int(bg[1]), int(bg[2]))),
            )
            if self.show_turn_indicator:
                self._draw_turn_indicator(painter)
            return
        
        # Draw border
        if border_size > 0:
            border_rect = QRect(
                board_border_start,
                start_y - border_size,
                self.board_size + border_size * 2,
                self.board_size + border_size * 2
            )
            border_color = QColor(border_color_rgb[0], border_color_rgb[1], border_color_rgb[2])
            painter.fillRect(border_rect, QBrush(border_color))
        
        # Draw squares
        light_color = QColor(light_rgb[0], light_rgb[1], light_rgb[2])
        dark_color = QColor(dark_rgb[0], dark_rgb[1], dark_rgb[2])
        
        for row in range(self.square_count):
            for col in range(self.square_count):
                # Chess boards start from bottom-left (a1), so row 0 is bottom
                # In our coordinate system, row 0 is top, so we invert
                is_light = (row + col) % 2 == 0
                
                square_color = light_color if is_light else dark_color
                
                square_x = start_x + col * self.square_size
                square_y = start_y + row * self.square_size
                
                square_rect = QRect(square_x, square_y, self.square_size, self.square_size)
                painter.fillRect(square_rect, QBrush(square_color))

        # Variation last-move square highlight (from/to)
        if not snapshotting and self._variation_style_active() and self._last_move is not None:
            self._draw_variation_last_move_highlight(painter, start_x, start_y)
        
        # Draw coordinates in border area if enabled
        if self.show_coordinates:
            self._draw_coordinates(painter, start_x, start_y, coord_border_start)
        
        # Draw pieces
        self._draw_pieces(painter, start_x, start_y)
        
        # Draw turn indicator (attached to bottom right of board) if visible.
        # Skip while capturing the flip face — it is painted fixed on top of the animation.
        if self.show_turn_indicator and not snapshotting:
            self._draw_turn_indicator(painter)

        if snapshotting:
            return
        
        # Check if we should hide other arrows during plan exploration
        # Only hide if both: a plan is active AND the toggle is enabled
        should_hide_other_arrows = (self._board_model and 
                                    self._board_model.active_pv_plan > 0 and
                                    self._board_model.hide_other_arrows_during_plan_exploration)
        
        # Draw played move arrow if visible and last move exists
        # Hide if plan exploration is active and hide_other_arrows is enabled
        if (self.show_playedmove_arrow and self._last_move is not None and
            not should_hide_other_arrows):
            self._draw_arrow(
                painter,
                self._last_move,
                self._effective_playedmove_arrow_color(),
                start_x,
                start_y,
            )
        
        # Draw best next move arrow (PV1) if visible and best next move exists
        # Hide if plan exploration is active and hide_other_arrows is enabled
        if (self.show_bestnextmove_arrow and self._best_next_move is not None and
            not should_hide_other_arrows):
            self._draw_arrow(painter, self._best_next_move, self.bestnextmove_arrow_color, start_x, start_y)
        
        # Draw PV2 arrow if visible and PV2 move exists
        # Hide if plan exploration is active and hide_other_arrows is enabled
        if (self.show_pv2_arrow and self._pv2_move is not None and
            not should_hide_other_arrows):
            self._draw_arrow(painter, self._pv2_move, self.pv2_arrow_color, start_x, start_y)
        
        # Draw PV3 arrow if visible and PV3 move exists
        # Hide if plan exploration is active and hide_other_arrows is enabled
        if (self.show_pv3_arrow and self._pv3_move is not None and
            not should_hide_other_arrows):
            self._draw_arrow(painter, self._pv3_move, self.pv3_arrow_color, start_x, start_y)
        
        # Draw best alternative move arrow if visible and best alternative move exists
        # Hide if plan exploration is active and hide_other_arrows is enabled
        if (self.show_bestalternativemove_arrow and self._best_alternative_move is not None and
            not should_hide_other_arrows):
            self._draw_arrow(painter, self._best_alternative_move, self.bestalternativemove_arrow_color, start_x, start_y)
        
        # Draw move classification badge on last move destination (same hide condition as arrows)
        if (self.show_move_classification_icons and not should_hide_other_arrows and
            self._last_move is not None and self._game_model and self._moveslist_model):
            self._draw_move_classification_badge(painter, start_x, start_y)
        
        # Draw positional plan trajectories if active
        if self._board_model and self._board_model.positional_plans:
            for idx, trajectory in enumerate(self._board_model.positional_plans):
                self._draw_trajectory(painter, trajectory, start_x, start_y, idx)
        
        # Draw annotations if annotation model is set
        if self._annotation_model:
            self._draw_annotations(painter, start_x, start_y)
    
    def _draw_arrow(self, painter: QPainter, move: chess.Move, color: List[int], board_start_x: int, board_start_y: int) -> None:
        """Draw an arrow for a chess move.
        
        Args:
            painter: QPainter instance for drawing.
            move: Chess move to draw arrow for.
            color: RGB color list [r, g, b] for the arrow.
            board_start_x: X coordinate of the board's top-left corner.
            board_start_y: Y coordinate of the board's top-left corner.
        """
        if move is None:
            return
        
        # Get move squares
        from_square = move.from_square
        to_square = move.to_square
        
        # Check if board is flipped
        is_flipped = False
        if self._board_model:
            is_flipped = self._board_model.is_flipped
        
        # Convert square indices to file and rank
        from_file = chess.square_file(from_square)
        from_rank = chess.square_rank(from_square)
        to_file = chess.square_file(to_square)
        to_rank = chess.square_rank(to_square)
        
        # Adjust for flipped board
        if is_flipped:
            from_file = 7 - from_file
            from_rank = 7 - from_rank
            to_file = 7 - to_file
            to_rank = 7 - to_rank
        
        # CRITICAL: In python-chess, ranks are 0-based from bottom (0=rank1, 7=rank8)
        # But in our drawing system, row 0 is at the top (rank 8), row 7 is at the bottom (rank 1)
        # So we need to convert: visual_row = 7 - rank
        from_visual_rank = 7 - from_rank
        to_visual_rank = 7 - to_rank
        
        # Calculate square centers
        from_x = board_start_x + from_file * self.square_size + self.square_size // 2
        from_y = board_start_y + from_visual_rank * self.square_size + self.square_size // 2
        to_x = board_start_x + to_file * self.square_size + self.square_size // 2
        to_y = board_start_y + to_visual_rank * self.square_size + self.square_size // 2
        
        # Set up pen for arrow
        arrow_color = QColor(color[0], color[1], color[2])
        pen = QPen(arrow_color)
        pen.setWidth(3)
        painter.setPen(pen)
        painter.setBrush(QBrush(arrow_color))
        
        # Draw arrow line from source to destination
        # Shorten the line to leave space for arrowhead
        arrowhead_size = self.square_size * 0.15
        dx = to_x - from_x
        dy = to_y - from_y
        length = (dx * dx + dy * dy) ** 0.5
        if length > 0:
            # Normalize direction
            unit_x = dx / length
            unit_y = dy / length
            
            # Shorten line to make room for arrowhead
            shortened_to_x = to_x - unit_x * arrowhead_size
            shortened_to_y = to_y - unit_y * arrowhead_size
            
            # Draw line (convert to int for drawLine)
            painter.drawLine(int(from_x), int(from_y), int(shortened_to_x), int(shortened_to_y))
            
            # Draw arrowhead (triangle pointing to destination)
            arrowhead_points = QPolygonF([
                QPointF(to_x, to_y),
                QPointF(
                    shortened_to_x - unit_y * arrowhead_size * 0.5,
                    shortened_to_y + unit_x * arrowhead_size * 0.5
                ),
                QPointF(
                    shortened_to_x + unit_y * arrowhead_size * 0.5,
                    shortened_to_y - unit_x * arrowhead_size * 0.5
                )
            ])
            painter.drawPolygon(arrowhead_points)
    
    # Map assessment display strings (from moves list) to config color keys
    _ASSESSMENT_TO_CONFIG_KEY = {
        "Book Move": "book_move",
        "Brilliant": "brilliant",
        "Best Move": "best_move",
        "Good Move": "good_move",
        "Inaccuracy": "inaccuracy",
        "Mistake": "mistake",
        "Miss": "miss",
        "Blunder": "blunder",
    }

    @staticmethod
    def _normalize_assessment_label(assessment: str) -> str:
        """Normalize assessment labels for stable mapping to badge assets.

        Some features append extra info to the base assessment (e.g. "Brilliant (3,4,5)").
        For badge rendering we only care about the base classification token.
        """
        s = str(assessment or "").strip()
        if " (" in s and s.endswith(")"):
            s = s.split(" (", 1)[0].strip()
        return s
    
    @staticmethod
    def _contrast_color_for_badge(rgb: List[int]) -> List[int]:
        """Return a stroke/fill color that is visible on the badge background.
        Keeps the badge hue and saturation but uses opposite lightness (e.g. bright yellow -> dark yellow).
        When badge L is near 0.5 (e.g. saturated yellow), inverting would give the same color, so we
        force icon to dark (L=0.2) on light badges and light (L=0.8) on dark badges.
        """
        if len(rgb) < 3:
            return [255, 255, 255]
        r, g, b = rgb[0] / 255.0, rgb[1] / 255.0, rgb[2] / 255.0
        h, l, s = rgb_to_hls(r, g, b)
        if l > 0.55:
            l_icon = 0.2   # dark icon on light badge
        elif l < 0.45:
            l_icon = 0.8   # light icon on dark badge
        else:
            l_icon = 1.0 - l  # mid range: invert (may still be mid; prefer dark for consistency)
            if 0.4 <= l_icon <= 0.6:
                l_icon = 0.2
        r_out, g_out, b_out = hls_to_rgb(h, l_icon, s)
        return [
            max(0, min(255, round(r_out * 255))),
            max(0, min(255, round(g_out * 255))),
            max(0, min(255, round(b_out * 255))),
        ]
    
    def _draw_move_classification_badge(self, painter: QPainter, board_start_x: int, board_start_y: int) -> None:
        """Draw the move classification badge (colored circle + icon) on the last move's destination square."""
        # Classifications are mainline analysis only — omit on sidelines (same as best-alt arrow).
        if not is_mainline_path(self._game_model.get_active_path()):
            return
        active_ply = self._game_model.get_active_move_ply()
        if active_ply <= 0:
            return
        assessment = self._moveslist_model.get_assessment_for_ply(active_ply)
        if not assessment:
            return
        assessment_base = self._normalize_assessment_label(assessment)
        config_key = self._ASSESSMENT_TO_CONFIG_KEY.get(assessment_base)
        if not config_key:
            return
        badges_config = (self.config.get("ui", {}) or {}).get("panels", {}).get("main", {}).get("board", {}).get("move_classification_badges", {})
        badge_colors = badges_config.get("colors", {})
        color_rgb = badge_colors.get(config_key)
        if not color_rgb or len(color_rgb) < 3:
            return
        stroke_rgb = self._contrast_color_for_badge(color_rgb)
        stroke_hex = f"#{stroke_rgb[0]:02x}{stroke_rgb[1]:02x}{stroke_rgb[2]:02x}"
        to_square = self._last_move.to_square
        is_flipped = bool(self._board_model and self._board_model.is_flipped)
        to_file = chess.square_file(to_square)
        to_rank = chess.square_rank(to_square)
        if is_flipped:
            to_file = 7 - to_file
            to_rank = 7 - to_rank
        to_visual_rank = 7 - to_rank
        square_x = board_start_x + to_file * self.square_size
        square_y = board_start_y + to_visual_rank * self.square_size
        badge_radius = max(4, int(self.square_size * 0.18))
        inset_ratio = badges_config.get("inset_ratio", 0.04)
        inset = max(0, min(1.0, float(inset_ratio))) * self.square_size
        center_x = square_x + self.square_size - badge_radius - inset
        center_y = square_y + badge_radius + inset
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QBrush(QColor(color_rgb[0], color_rgb[1], color_rgb[2])))
        painter.drawEllipse(QPointF(center_x, center_y), badge_radius, badge_radius)
        icon_size = badge_radius * 2
        icon_path = get_app_resource_path(
            f"app/resources/icons/move_classification/{config_key}.svg"
        )
        if icon_path.exists():
            try:
                svg_bytes = icon_path.read_bytes()
                svg_str = svg_bytes.decode("utf-8")
                # Replace white stroke/fill with contrast color so icon is visible on any badge
                svg_str = svg_str.replace("#ffffff", stroke_hex).replace("#FFFFFF", stroke_hex)
                renderer = QSvgRenderer(QByteArray(svg_str.encode("utf-8")))
                if renderer.isValid():
                    icon_rect = QRectF(center_x - badge_radius, center_y - badge_radius, icon_size, icon_size)
                    renderer.render(painter, icon_rect)
            except (OSError, UnicodeDecodeError):
                pass
    
    def _draw_trajectory(self, painter: QPainter, trajectory, board_start_x: int, board_start_y: int, trajectory_index: int = 0) -> None:
        """Draw a piece trajectory showing its path through multiple moves.
        
        Args:
            painter: QPainter instance for drawing.
            trajectory: PieceTrajectory object containing squares and move numbers.
            board_start_x: X coordinate of the board's top-left corner.
            board_start_y: Y coordinate of the board's top-left corner.
            trajectory_index: Index of the trajectory (0=first/most moved, 1=second, 2=third).
        """
        if trajectory is None or not trajectory.squares or len(trajectory.squares) < 2:
            return
        
        # Reset painter state to ensure clean drawing (prevents color bleeding from previous arrows)
        # The played move arrow sets brush to yellow, so we need to explicitly reset it
        painter.setPen(QPen(Qt.PenStyle.NoPen))  # Reset pen
        painter.setBrush(QBrush(Qt.BrushStyle.NoBrush))  # Reset brush
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        
        # Check if board is flipped
        is_flipped = False
        if self._board_model:
            is_flipped = self._board_model.is_flipped
        
        # Find the piece's current square on the board (where it starts from)
        # First try to use the starting_square from the trajectory if available
        # But verify it actually has the correct piece in the current board state
        current_square = None
        if hasattr(trajectory, 'starting_square') and trajectory.starting_square is not None:
            # Verify the starting_square actually has the correct piece
            if self._board_model:
                board = self._board_model.board
                piece_type_map = {
                    'p': chess.PAWN, 'r': chess.ROOK, 'n': chess.KNIGHT,
                    'b': chess.BISHOP, 'q': chess.QUEEN, 'k': chess.KING
                }
                chess_piece_type = piece_type_map.get(trajectory.piece_type)
                chess_color = chess.WHITE if trajectory.piece_color else chess.BLACK
                
                if chess_piece_type:
                    piece_at_start = board.piece_at(trajectory.starting_square)
                    # Verify the piece at starting_square matches the trajectory
                    if (piece_at_start and 
                        piece_at_start.piece_type == chess_piece_type and 
                        piece_at_start.color == chess_color):
                        current_square = trajectory.starting_square
        
        # Fallback: find which square has a piece matching the trajectory's piece type and color
        if current_square is None and self._board_model:
            board = self._board_model.board
            piece_type_map = {
                'p': chess.PAWN, 'r': chess.ROOK, 'n': chess.KNIGHT,
                'b': chess.BISHOP, 'q': chess.QUEEN, 'k': chess.KING
            }
            chess_piece_type = piece_type_map.get(trajectory.piece_type)
            chess_color = chess.WHITE if trajectory.piece_color else chess.BLACK
            
            if chess_piece_type:
                # Find all pieces of this type and color
                pieces = list(board.pieces(chess_piece_type, chess_color))
                # If there's only one, use it; otherwise try to match by following the trajectory
                if len(pieces) == 1:
                    current_square = pieces[0]
                elif len(pieces) > 1 and trajectory.squares:
                    # Multiple pieces of same type - find which one can follow the entire trajectory
                    # Test each piece by trying to follow the path
                    best_match = None
                    best_match_score = 0
                    
                    for piece_square in pieces:
                        # Try to follow the trajectory path from this piece
                        test_board = board.copy()
                        test_square = piece_square
                        match_score = 0
                        
                        # Check if this piece can reach each square in the trajectory in sequence
                        for dest_square in trajectory.squares:
                            try:
                                # Try to create a move from current test_square to destination
                                test_move = chess.Move(test_square, dest_square)
                                if test_move in test_board.legal_moves:
                                    # This move is legal - update test_square and continue
                                    test_board.push(test_move)
                                    test_square = dest_square
                                    match_score += 1
                                else:
                                    # Can't reach this destination - this piece doesn't match
                                    break
                            except:
                                # Invalid move - this piece doesn't match
                                break
                        
                        # If we matched more moves than previous best, this is a better match
                        if match_score > best_match_score:
                            best_match = piece_square
                            best_match_score = match_score
                    
                    # Use the best match if we found one that can follow at least the first move
                    if best_match is not None and best_match_score > 0:
                        current_square = best_match
                    elif trajectory.squares:
                        # Fallback: just find any piece that can reach the first destination
                        first_dest = trajectory.squares[0]
                        for piece_square in pieces:
                            try:
                                test_move = chess.Move(piece_square, first_dest)
                                if test_move in board.legal_moves:
                                    current_square = piece_square
                                    break
                            except:
                                continue
        
        # Convert squares to pixel coordinates
        # Note: trajectory.squares now only contains squares the piece moves TO
        # (starting square is excluded)
        points = []
        
        # Add the piece's current square as the starting point if we found it
        if current_square is not None:
            file = chess.square_file(current_square)
            rank = chess.square_rank(current_square)
            if is_flipped:
                file = 7 - file
                rank = 7 - rank
            visual_rank = 7 - rank
            x = board_start_x + file * self.square_size + self.square_size // 2
            y = board_start_y + visual_rank * self.square_size + self.square_size // 2
            points.append((x, y))
        
        # Add all destination squares
        for square in trajectory.squares:
            file = chess.square_file(square)
            rank = chess.square_rank(square)
            
            # Adjust for flipped board
            if is_flipped:
                file = 7 - file
                rank = 7 - rank
            
            # Convert rank (0=rank1, 7=rank8) to visual row (0=top, 7=bottom)
            visual_rank = 7 - rank
            
            # Calculate square center
            x = board_start_x + file * self.square_size + self.square_size // 2
            y = board_start_y + visual_rank * self.square_size + self.square_size // 2
            points.append((x, y))
        
        if len(points) < 2:
            return
        
        # Select trajectory colors and settings based on index
        if trajectory_index == 0:
            color_full = self.trajectory_color_end  # Full/dark color
            color_faded = self.trajectory_color_start  # Faded/light color
            line_width_start = self.trajectory_line_width_start
            line_width_end = self.trajectory_line_width_end
            curve_factor = self.trajectory_curve_factor
        elif trajectory_index == 1:
            color_full = self.trajectory_2_color_end
            color_faded = self.trajectory_2_color_start
            line_width_start = self.trajectory_2_line_width_start
            line_width_end = self.trajectory_2_line_width_end
            curve_factor = self.trajectory_2_curve_factor
        else:  # trajectory_index == 2
            color_full = self.trajectory_3_color_end
            color_faded = self.trajectory_3_color_start
            line_width_start = self.trajectory_3_line_width_start
            line_width_end = self.trajectory_3_line_width_end
            curve_factor = self.trajectory_3_curve_factor
        
        num_segments = len(points) - 1
        MAX_EXPLORATION_DEPTH = 4  # Maximum number of moves that can be explored
        
        if self.trajectory_use_straight_lines:
            # Draw straight lines (original implementation)
            for i in range(num_segments):
                from_point = points[i]
                to_point = points[i + 1]
                
                # Calculate fade factor
                if i == 0:
                    fade_factor = 0.0
                else:
                    fade_factor = i / (MAX_EXPLORATION_DEPTH - 1)
                    fade_factor = min(1.0, fade_factor)
                
                # Interpolate color and width
                r = int(color_full[0] + (color_faded[0] - color_full[0]) * fade_factor)
                g = int(color_full[1] + (color_faded[1] - color_full[1]) * fade_factor)
                b = int(color_full[2] + (color_faded[2] - color_full[2]) * fade_factor)
                r = max(0, min(255, r))
                g = max(0, min(255, g))
                b = max(0, min(255, b))
                line_width = line_width_end + (line_width_start - line_width_end) * fade_factor
                
                color = QColor(r, g, b)
                color.setAlphaF(1.0)
                pen = QPen(color)
                pen.setWidthF(line_width)
                pen.setCapStyle(Qt.PenCapStyle.RoundCap)
                pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
                painter.setPen(pen)
                
                painter.drawLine(int(from_point[0]), int(from_point[1]), 
                               int(to_point[0]), int(to_point[1]))
        else:
            # Improved bezier curve rendering with smooth continuity
            # Calculate tangent directions at each point for smooth transitions
            tangents = []
            for i in range(len(points)):
                if i == 0:
                    # First point: tangent is direction to next point
                    if len(points) > 1:
                        dx = points[1][0] - points[0][0]
                        dy = points[1][1] - points[0][1]
                        length = (dx * dx + dy * dy) ** 0.5
                        if length > 0:
                            tangents.append((dx / length, dy / length))
                        else:
                            tangents.append((1.0, 0.0))
                    else:
                        tangents.append((1.0, 0.0))
                elif i == len(points) - 1:
                    # Last point: tangent is direction from previous point
                    dx = points[i][0] - points[i-1][0]
                    dy = points[i][1] - points[i-1][1]
                    length = (dx * dx + dy * dy) ** 0.5
                    if length > 0:
                        tangents.append((dx / length, dy / length))
                    else:
                        tangents.append((1.0, 0.0))
                else:
                    # Middle point: average direction from previous to next
                    dx1 = points[i][0] - points[i-1][0]
                    dy1 = points[i][1] - points[i-1][1]
                    dx2 = points[i+1][0] - points[i][0]
                    dy2 = points[i+1][1] - points[i][1]
                    length1 = (dx1 * dx1 + dy1 * dy1) ** 0.5
                    length2 = (dx2 * dx2 + dy2 * dy2) ** 0.5
                    
                    if length1 > 0 and length2 > 0:
                        # Average the two directions
                        tx = (dx1 / length1 + dx2 / length2) / 2
                        ty = (dy1 / length1 + dy2 / length2) / 2
                        length = (tx * tx + ty * ty) ** 0.5
                        if length > 0:
                            tangents.append((tx / length, ty / length))
                        else:
                            tangents.append((1.0, 0.0))
                    elif length1 > 0:
                        tangents.append((dx1 / length1, dy1 / length1))
                    elif length2 > 0:
                        tangents.append((dx2 / length2, dy2 / length2))
                    else:
                        tangents.append((1.0, 0.0))
            
            # Draw each segment with cubic bezier curves
            for i in range(num_segments):
                p0 = points[i]
                p1 = points[i + 1]
                t0 = tangents[i]
                t1 = tangents[i + 1]
                
                # Calculate fade factor
                if i == 0:
                    fade_factor = 0.0
                else:
                    fade_factor = i / (MAX_EXPLORATION_DEPTH - 1)
                    fade_factor = min(1.0, fade_factor)
                
                # Interpolate color and width
                r = int(color_full[0] + (color_faded[0] - color_full[0]) * fade_factor)
                g = int(color_full[1] + (color_faded[1] - color_full[1]) * fade_factor)
                b = int(color_full[2] + (color_faded[2] - color_full[2]) * fade_factor)
                r = max(0, min(255, r))
                g = max(0, min(255, g))
                b = max(0, min(255, b))
                line_width = line_width_end + (line_width_start - line_width_end) * fade_factor
                
                color = QColor(r, g, b)
                color.setAlphaF(1.0)
                pen = QPen(color)
                pen.setWidthF(line_width)
                pen.setCapStyle(Qt.PenCapStyle.RoundCap)
                pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
                painter.setPen(pen)
                
                # Calculate segment length and turn angle for adaptive curve strength
                dx = p1[0] - p0[0]
                dy = p1[1] - p0[1]
                segment_length = (dx * dx + dy * dy) ** 0.5
                
                # Calculate turn angle (angle between current and next segment)
                turn_angle = 0.0
                if i < num_segments - 1:
                    # Angle between current segment and next segment
                    next_dx = points[i + 2][0] - p1[0]
                    next_dy = points[i + 2][1] - p1[1]
                    next_length = (next_dx * next_dx + next_dy * next_dy) ** 0.5
                    if segment_length > 0 and next_length > 0:
                        # Dot product to get angle
                        dot = (dx * next_dx + dy * next_dy) / (segment_length * next_length)
                        dot = max(-1.0, min(1.0, dot))  # Clamp for acos
                        turn_angle = abs(1.0 - dot)  # 0 = straight, 1 = 90 degrees
                
                # Adaptive curve strength based on:
                # - Base curve_factor
                # - Segment length (longer = stronger curve)
                # - Turn angle (sharper turns = stronger curve)
                # - Position in path (fade_factor for visual consistency)
                length_factor = min(1.0, segment_length / (self.square_size * 2))  # Normalize to ~2 squares
                adaptive_curve = curve_factor * (0.5 + 0.5 * length_factor) * (1.0 + turn_angle * 0.5)
                
                # Calculate control point distances (proportional to segment length)
                # Use a fraction of segment length for control point distance
                # Shorter distance for tighter control, longer for smoother curves
                base_control_distance = segment_length * 0.33  # One-third of segment length
                control_distance = base_control_distance * (0.5 + adaptive_curve * 0.5)
                
                # Calculate perpendicular direction for consistent curve direction
                # Always curve in the same relative direction (right side of movement)
                perp_x = -dy / segment_length if segment_length > 0 else 0.0
                perp_y = dx / segment_length if segment_length > 0 else 0.0
                
                # Perpendicular offset magnitude based on adaptive curve strength
                perp_offset = self.square_size * adaptive_curve * 0.4
                
                # First control point: along tangent from p0, with perpendicular offset
                c1_x = p0[0] + t0[0] * control_distance
                c1_y = p0[1] + t0[1] * control_distance
                c1_x += perp_x * perp_offset
                c1_y += perp_y * perp_offset
                
                # Second control point: along tangent toward p1 (reversed), with perpendicular offset
                # For C1 continuity, this should align with the next segment's first control point
                # at the connection point, but since we draw segments separately, we position it
                # along the tangent to create smooth visual flow
                c2_x = p1[0] - t1[0] * control_distance
                c2_y = p1[1] - t1[1] * control_distance
                c2_x += perp_x * perp_offset
                c2_y += perp_y * perp_offset
                
                # Draw cubic bezier curve
                path = QPainterPath()
                path.moveTo(p0[0], p0[1])
                path.cubicTo(c1_x, c1_y, c2_x, c2_y, p1[0], p1[1])
                painter.drawPath(path)
        
        # Draw numbered markers on squares
        if self.markers_enabled:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            
            # Draw marker for starting square (if we found it)
            if current_square is not None:
                file = chess.square_file(current_square)
                rank = chess.square_rank(current_square)
                if is_flipped:
                    file = 7 - file
                    rank = 7 - rank
                visual_rank = 7 - rank
                center_x = board_start_x + file * self.square_size + self.square_size // 2
                center_y = board_start_y + visual_rank * self.square_size + self.square_size // 2
                
                # Draw marker background circle for starting position
                marker_radius = self.marker_size // 2
                
                # Starting marker should always be full color (fade_factor = 0.0)
                # Select trajectory colors based on index
                if trajectory_index == 0:
                    color_full = self.trajectory_color_end
                elif trajectory_index == 1:
                    color_full = self.trajectory_2_color_end
                else:  # trajectory_index == 2
                    color_full = self.trajectory_3_color_end
                
                # Use full color (no fading for starting marker)
                r = int(color_full[0])
                g = int(color_full[1])
                b = int(color_full[2])
                
                # Create color with full opacity
                bg_color = QColor(r, g, b)
                bg_color.setAlphaF(1.0)
                
                painter.setBrush(QBrush(bg_color))
                painter.setPen(Qt.PenStyle.NoPen)
                painter.drawEllipse(center_x - marker_radius, center_y - marker_radius, 
                                   self.marker_size, self.marker_size)
                
                # No text on starting marker - just the circle
            
            # Draw markers for each square in the trajectory
            # trajectory.squares already excludes the starting position
            if len(trajectory.squares) > 0:
                num_markers = len(trajectory.squares)
                for i, square in enumerate(trajectory.squares):
                    file = chess.square_file(square)
                    rank = chess.square_rank(square)
                    
                    # Adjust for flipped board
                    if is_flipped:
                        file = 7 - file
                        rank = 7 - rank
                    
                    # Convert rank to visual row
                    visual_rank = 7 - rank
                    
                    # Calculate square center
                    center_x = board_start_x + file * self.square_size + self.square_size // 2
                    center_y = board_start_y + visual_rank * self.square_size + self.square_size // 2
                    
                    # Scale down markers: start large, get smaller
                    # Starting marker (move 0) is always full size (drawn separately above)
                    # Numbered markers scale from slightly smaller than full (move 1) to smallest (last move)
                    # Calculate progress (0.0 to 1.0) for scaling
                    if num_markers == 1:
                        # Only one numbered marker: make it slightly smaller than starting marker
                        progress = 0.5  # Halfway between start and end
                    else:
                        progress = i / (num_markers - 1)
                    # Reverse progress so first numbered marker is largest
                    reversed_progress = 1.0 - progress
                    # Scale from 85% (first numbered marker) to 50% (last numbered marker)
                    marker_size_start = self.marker_size * 0.85
                    marker_size_end = self.marker_size * 0.5
                    # Interpolate: when reversed_progress=1.0 (first), use start; when 0.0 (last), use end
                    marker_size = marker_size_start * reversed_progress + marker_size_end * (1.0 - reversed_progress)
                    
                    marker_radius = marker_size // 2
                    
                    # Use same color as preceding line segment (the line that ends at this marker)
                    # Marker i is at the end of segment i, so it should use segment i's color
                    # Calculate fade_factor exactly as the line segment does
                    num_segments = num_markers  # Same as len(trajectory.squares)
                    
                    # Calculate fade_factor for segment i (matching line segment calculation)
                    # Use fixed maximum depth (4) so fading is consistent
                    MAX_EXPLORATION_DEPTH = 4  # Maximum number of moves that can be explored
                    
                    if i == 0:
                        fade_factor = 0.0  # Segment 0 always full color
                    else:
                        # Calculate fade_factor based on fixed maximum depth
                        fade_factor = i / (MAX_EXPLORATION_DEPTH - 1)
                        # Cap at 1.0 in case we somehow have more segments than max depth
                        fade_factor = min(1.0, fade_factor)
                    
                    # Select trajectory colors based on index (same as line segments)
                    if trajectory_index == 0:
                        color_full = self.trajectory_color_end
                        color_faded = self.trajectory_color_start
                    elif trajectory_index == 1:
                        color_full = self.trajectory_2_color_end
                        color_faded = self.trajectory_2_color_start
                    else:  # trajectory_index == 2
                        color_full = self.trajectory_3_color_end
                        color_faded = self.trajectory_3_color_start
                    
                    # Interpolate color: fade from color_full to color_faded (same as line segment)
                    r = int(color_full[0] + (color_faded[0] - color_full[0]) * fade_factor)
                    g = int(color_full[1] + (color_faded[1] - color_full[1]) * fade_factor)
                    b = int(color_full[2] + (color_faded[2] - color_full[2]) * fade_factor)
                    
                    # Clamp color values to valid range [0, 255]
                    r = max(0, min(255, r))
                    g = max(0, min(255, g))
                    b = max(0, min(255, b))
                    
                    # Create color with full opacity (no transparency, no shine-through)
                    bg_color = QColor(r, g, b)
                    bg_color.setAlphaF(1.0)
                    
                    # Draw marker background with full opacity (matches line color exactly)
                    painter.setBrush(QBrush(bg_color))
                    painter.setPen(Qt.PenStyle.NoPen)
                    painter.drawEllipse(int(center_x - marker_radius), int(center_y - marker_radius),
                                       int(marker_size), int(marker_size))
    
    def _draw_coordinates(self, painter: QPainter, board_start_x: int, board_start_y: int, coord_border_start: int) -> None:
        """Draw coordinate labels in the border area.
        
        Args:
            painter: QPainter instance.
            board_start_x: X position where the board starts.
            board_start_y: Y position where the board starts.
            coord_border_start: X position where the coordinate border starts (from centered calculation).
        """
        # Setup font
        font = QFont(self.coord_font_family, self.coord_font_size)
        if self.coord_font_style == 'bold':
            font.setBold(True)
        elif self.coord_font_style == 'italic':
            font.setItalic(True)
        painter.setFont(font)
        
        # Setup color
        text_color = QColor(self.coord_color[0], self.coord_color[1], self.coord_color[2])
        painter.setPen(text_color)
        
        # Calculate positions
        coord_padding = 3
        
        # Check if board is flipped
        is_flipped = self._display_is_flipped()
        
        # Draw file letters (a-h) in bottom border
        # Position letters right at the top edge of the coordinate border area
        file_top = board_start_y + self.board_size + self._effective_border_size() + coord_padding
        file_bottom = board_start_y + self.board_size + self._effective_border_size() + self.coord_border_width - coord_padding
        
        for col in range(self.square_count):
            if is_flipped:
                # Flip file letters: a->h, b->g, c->f, d->e, e->d, f->c, g->b, h->a
                file_letter = chr(ord('h') - col)
            else:
                file_letter = chr(ord('a') + col)
            file_x = board_start_x + col * self.square_size
            
            # Center letter in square
            text_rect = QRect(
                file_x,
                file_top,
                self.square_size,
                file_bottom - file_top
            )
            painter.drawText(text_rect, Qt.AlignmentFlag.AlignCenter | Qt.AlignmentFlag.AlignVCenter, file_letter)
        
        # Draw rank numbers (1-8) in left border
        # Position numbers at the right edge of the coordinate border (closest to board)
        # Use the calculated coord_border_start to ensure coordinates are attached to the centered board
        # Add spacing similar to file letters (coord_padding from board border)
        coord_border_left = coord_border_start
        # Calculate right edge of coordinate border (where board border starts)
        coord_border_right = board_start_x - self._effective_border_size()
        
        for row in range(self.square_count):
            if is_flipped:
                # Flip rank numbers: 1->8, 2->7, 3->6, 4->5, 5->4, 6->3, 7->2, 8->1
                rank_number = str(1 + row)  # row 0 -> rank 1, row 7 -> rank 8
            else:
                rank_number = str(self.square_count - row)  # row 0 -> rank 8, row 7 -> rank 1
            rank_y = board_start_y + row * self.square_size
            
            # Center number vertically in square, align right with padding from board border
            # Leave coord_padding space from the board border (similar to file letters)
            text_rect = QRect(
                coord_border_left,
                rank_y,
                coord_border_right - coord_padding - coord_border_left,
                self.square_size
            )
            painter.drawText(text_rect, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, rank_number)
    
    def _load_pieces(self) -> None:
        """Load chess piece SVG files from the configured path."""
        pieces_dir = get_app_resource_path(self.svg_path)
        
        if not pieces_dir.exists():
            logging_service = LoggingService.get_instance()
            logging_service.warning(f"Chess pieces directory not found: {pieces_dir}")
            self.piece_renderers = {}
            self._piece_pixmaps = {}
            self._piece_pixmap_size = 0
            return
        
        # Piece type mapping: (color, piece_type) -> filename
        # color: 'w' (white) or 'b' (black)
        # piece_type: 'p' (pawn), 'r' (rook), 'n' (knight), 'b' (bishop), 'q' (queen), 'k' (king)
        piece_types = ['p', 'r', 'n', 'b', 'q', 'k']
        colors = ['w', 'b']
        
        self.piece_renderers = {}
        self._piece_pixmaps = {}
        self._piece_pixmap_size = 0
        
        for color in colors:
            for piece_type in piece_types:
                filename = f"{color}{piece_type}.svg"
                file_path = pieces_dir / filename
                
                if file_path.exists():
                    renderer = QSvgRenderer(str(file_path))
                    if renderer.isValid():
                        self.piece_renderers[(color, piece_type)] = renderer
                    else:
                        logging_service = LoggingService.get_instance()
                        logging_service.warning(f"Invalid SVG file: {file_path}")
                else:
                    logging_service = LoggingService.get_instance()
                    logging_service.warning(f"Piece file not found: {file_path}")
    
    def _initialize_starting_position(self) -> None:
        """Initialize the board state with standard starting position.
        
        Board representation:
        - self.board[row][col] = (color, piece_type) or None
        - row 0 = rank 8 (top, black pieces)
        - row 7 = rank 1 (bottom, white pieces)
        """
        self.board = [[None for _ in range(self.square_count)] for _ in range(self.square_count)]
        self._load_standard_starting_position()
    
    def _load_position_from_model(self, flip_override: Optional[bool] = None) -> None:
        """Load board position from BoardModel.
        
        Args:
            flip_override: Optional flip orientation for piece placement. When None,
                uses the board model's current flip state.
        """
        if not self._board_model:
            return
        
        # Clear the board first to remove old pieces
        if not hasattr(self, 'board') or self.board is None:
            self.board = [[None for _ in range(self.square_count)] for _ in range(self.square_count)]
        else:
            # Clear all squares
            for row in range(self.square_count):
                for col in range(self.square_count):
                    self.board[row][col] = None
        
        # Get flip state
        is_flipped = (
            bool(flip_override)
            if flip_override is not None
            else self._board_model.is_flipped
        )
        
        pieces = self._board_model.get_all_pieces()
        for (file, rank), (color, piece_type) in pieces.items():
            # Convert rank from python-chess (0=rank1, 7=rank8) to our system (0=rank8, 7=rank1)
            # python-chess rank: 0=rank1, 7=rank8 (bottom to top)
            # Our system: row 0=rank8, row 7=rank1 (top to bottom)
            
            if is_flipped:
                # When flipped visually, mirror both file and rank for display
                # FEN position stays the same, but we display it rotated
                mirrored_file = 7 - file
                mirrored_rank = 7 - rank
                row = 7 - mirrored_rank  # Convert to our row system (rank 0 -> row 7)
                col = mirrored_file
            else:
                row = 7 - rank
                col = file
            
            self.board[row][col] = (color, piece_type)
        self._sync_3d_board_state()
    
    def _load_standard_starting_position(self) -> None:
        """Load standard chess starting position (fallback)."""
        # Rank 8 (row 0): Black pieces
        self.board[0][0] = ('b', 'r')  # a8
        self.board[0][1] = ('b', 'n')  # b8
        self.board[0][2] = ('b', 'b')  # c8
        self.board[0][3] = ('b', 'q')  # d8
        self.board[0][4] = ('b', 'k')  # e8
        self.board[0][5] = ('b', 'b')  # f8
        self.board[0][6] = ('b', 'n')  # g8
        self.board[0][7] = ('b', 'r')  # h8
        
        # Rank 7 (row 1): Black pawns
        for col in range(self.square_count):
            self.board[1][col] = ('b', 'p')
        
        # Rank 2 (row 6): White pawns
        for col in range(self.square_count):
            self.board[6][col] = ('w', 'p')
        
        # Rank 1 (row 7): White pieces
        self.board[7][0] = ('w', 'r')  # a1
        self.board[7][1] = ('w', 'n')  # b1
        self.board[7][2] = ('w', 'b')  # c1
        self.board[7][3] = ('w', 'q')  # d1
        self.board[7][4] = ('w', 'k')  # e1
        self.board[7][5] = ('w', 'b')  # f1
        self.board[7][6] = ('w', 'n')  # g1
        self.board[7][7] = ('w', 'r')  # h1
    
    def set_model(self, model: BoardModel) -> None:
        """Set the board model to observe.
        
        Args:
            model: The BoardModel instance to observe.
        """
        if self._board_model:
            # Disconnect from old model
            try:
                self._board_model.position_changed.disconnect(self._on_position_changed)
                if hasattr(self._board_model, 'flip_state_changed'):
                    self._board_model.flip_state_changed.disconnect(self._on_flip_state_changed)
                if hasattr(self._board_model, 'hide_other_arrows_during_plan_exploration_changed'):
                    self._board_model.hide_other_arrows_during_plan_exploration_changed.disconnect(self._on_hide_other_arrows_during_plan_exploration_changed)
                if hasattr(self._board_model, 'use_3d_board_changed'):
                    self._board_model.use_3d_board_changed.disconnect(self._on_use_3d_board_changed)
            except TypeError:
                # Signal was not connected, ignore
                pass
        
        self._board_model = model
        # Initialize board array if not already done
        if not hasattr(self, 'board') or self.board is None:
            self.board = [[None for _ in range(self.square_count)] for _ in range(self.square_count)]
        
        # Connect to model signals
        model.position_changed.connect(self._on_position_changed)
        model.flip_state_changed.connect(self._on_flip_state_changed)
        model.coordinates_visibility_changed.connect(self._on_coordinates_visibility_changed)
        model.turn_indicator_visibility_changed.connect(self._on_turn_indicator_visibility_changed)
        model.playedmove_arrow_visibility_changed.connect(self._on_playedmove_arrow_visibility_changed)
        model.bestnextmove_arrow_visibility_changed.connect(self._on_bestnextmove_arrow_visibility_changed)
        model.pv2_arrow_visibility_changed.connect(self._on_pv2_arrow_visibility_changed)
        model.pv3_arrow_visibility_changed.connect(self._on_pv3_arrow_visibility_changed)
        model.bestalternativemove_arrow_visibility_changed.connect(self._on_bestalternativemove_arrow_visibility_changed)
        model.move_classification_icons_visibility_changed.connect(self._on_move_classification_icons_visibility_changed)
        model.last_move_changed.connect(self._on_last_move_changed)
        model.best_next_move_changed.connect(self._on_best_next_move_changed)
        model.pv2_move_changed.connect(self._on_pv2_move_changed)
        model.pv3_move_changed.connect(self._on_pv3_move_changed)
        model.best_alternative_move_changed.connect(self._on_best_alternative_move_changed)
        model.positional_plan_changed.connect(self._on_positional_plan_changed)
        model.active_pv_plan_changed.connect(self._on_active_pv_plan_changed)
        model.hide_other_arrows_during_plan_exploration_changed.connect(self._on_hide_other_arrows_during_plan_exploration_changed)
        model.material_widget_visibility_changed.connect(self._on_material_widget_visibility_changed)
        if hasattr(model, "game_tags_widget_visibility_changed"):
            model.game_tags_widget_visibility_changed.connect(self._on_game_tags_widget_visibility_changed)
        if hasattr(model, "white_clock_widget_visibility_changed"):
            model.white_clock_widget_visibility_changed.connect(self._on_white_clock_widget_visibility_changed)
        if hasattr(model, "black_clock_widget_visibility_changed"):
            model.black_clock_widget_visibility_changed.connect(self._on_black_clock_widget_visibility_changed)
        if hasattr(model, "castling_rights_widget_visibility_changed"):
            model.castling_rights_widget_visibility_changed.connect(self._on_castling_rights_widget_visibility_changed)
        if hasattr(model, "widget_layout_changed"):
            model.widget_layout_changed.connect(self._on_widget_layout_changed)
        if hasattr(model, "widget_layout_lock_changed"):
            model.widget_layout_lock_changed.connect(self._on_widget_layout_lock_changed)
        if hasattr(model, 'turn_changed'):
            model.turn_changed.connect(self._on_turn_changed)
        if hasattr(model, "use_3d_board_changed"):
            model.use_3d_board_changed.connect(self._on_use_3d_board_changed)
        
        # Initialize view with current model state
        self._load_position_from_model()
        self._update_turn_state()
        self._update_coordinates_visibility(model.show_coordinates)
        self._update_turn_indicator_visibility(model.show_turn_indicator)
        self._update_playedmove_arrow_visibility(model.show_playedmove_arrow)
        self._update_bestnextmove_arrow_visibility(model.show_bestnextmove_arrow)
        self._update_pv2_arrow_visibility(model.show_pv2_arrow)
        self._update_pv3_arrow_visibility(model.show_pv3_arrow)
        self._update_bestalternativemove_arrow_visibility(model.show_bestalternativemove_arrow)
        self._update_move_classification_icons_visibility(model.show_move_classification_icons)
        self._update_last_move(model.last_move)
        self._update_best_next_move(model.best_next_move)
        self._update_pv2_move(model.pv2_move)
        self._update_pv3_move(model.pv3_move)
        self._update_best_alternative_move(model.best_alternative_move)
        
        # Update evaluation bar visibility if model has it
        if hasattr(model, 'show_evaluation_bar'):
            self.set_evaluation_bar_visible(model.show_evaluation_bar)
        if hasattr(model, 'is_flipped'):
            self.set_evaluation_bar_flipped(model.is_flipped)
        
        # Update material widget visibility if model has it
        if hasattr(model, 'show_material_widget'):
            self.set_material_widget_visible(model.show_material_widget)
        if hasattr(model, 'is_flipped'):
            self.set_material_widget_flipped(model.is_flipped)

        # Update game tags widget visibility if model has it
        if hasattr(model, "show_game_tags_widget"):
            self.set_game_tags_widget_visible(model.show_game_tags_widget)
        self._refresh_clock_widgets()

        # Update castling rights widget visibility if model has it
        if hasattr(model, "show_castling_rights_widget"):
            self.set_castling_rights_widget_visible(model.show_castling_rights_widget)
        if hasattr(model, "widget_layout"):
            self.set_widget_layout(model.widget_layout)
        if hasattr(model, "lock_widget_layout"):
            self.set_widget_layout_locked(model.lock_widget_layout)
        if hasattr(model, "use_3d_board"):
            self.set_use_3d_board(model.use_3d_board)
        
        # Connect material widget to board model
        self.material_widget.set_board_model(model)
        # Connect castling rights widget to board model
        try:
            self.castling_rights_widget.set_model(model)
        except Exception:
            pass

        # Seed previous position so the first adjacent step can animate
        self._prev_full_fen = model.get_fen()
        self._prev_last_move = model.last_move
        
        self.update()  # Trigger repaint
    
    def _on_position_changed(self) -> None:
        """Handle position change from model."""
        if not self._board_model:
            return

        old_fen = self._prev_full_fen
        old_last_move = self._prev_last_move
        new_board = self._board_model.board.copy(stack=False)
        new_last_move = self._board_model.last_move

        self._stop_piece_move_animation()
        self._abort_flip_animation()

        anim_pieces = self._build_adjacent_animation(
            old_fen, old_last_move, new_board, new_last_move
        )

        self._load_position_from_model()
        self._sync_3d_board_state()
        self._refresh_clock_widgets()
        self._apply_chrome_layout()

        self._prev_full_fen = new_board.fen()
        self._prev_last_move = new_last_move

        if anim_pieces:
            self._start_piece_move_animation(anim_pieces)
        else:
            self.update()
            self._notify_navigation_settled()

    def _notify_navigation_settled(self) -> None:
        """Tell listeners the board view is done applying the latest position change."""
        if self._board_model is not None:
            self._board_model.notify_navigation_settled()

    def _flip_board_rect(self, dims: Optional[dict] = None) -> QRect:
        """Board + coordinates rectangle used for the flip visualization."""
        if dims is None:
            dims = self._calculate_board_dimensions()
        border_size = dims.get('border_size', self._effective_border_size())
        flip_left = int(dims['board_group_start_x'])
        flip_top = int(dims['start_y'] - border_size)
        flip_w = int(dims['total_board_width'])
        flip_h = int(dims['total_board_height'])
        return QRect(flip_left, flip_top, max(1, flip_w), max(1, flip_h))

    def _capture_flip_frame_pixmap(self) -> QPixmap:
        """Rasterize the current board face for scaling during the flip animation."""
        dims = self._calculate_board_dimensions()
        rect = self._flip_board_rect(dims)
        dpr = max(1.0, float(self.devicePixelRatioF()) if hasattr(self, "devicePixelRatioF") else 1.0)
        pm = QPixmap(max(1, int(rect.width() * dpr)), max(1, int(rect.height() * dpr)))
        pm.setDevicePixelRatio(dpr)
        # Coordinates sit on the panel background (not painted by the board face).
        bg = getattr(self, "_panel_background_color", [40, 40, 45])
        pm.fill(QColor(bg[0], bg[1], bg[2]))

        self._painting_flip_snapshot = True
        try:
            # paintEvent only — skip widget background/children so coord strips keep panel color.
            self.render(
                pm,
                QPoint(0, 0),
                QRegion(rect),
                QWidget.RenderFlag(0),
            )
            # Bake the heatmap into the face (it is a child overlay, not part of paintEvent).
            overlay = getattr(self, "positional_heatmap_overlay", None)
            if (
                overlay is not None
                and overlay.model is not None
                and overlay.model.is_visible
                and bool(getattr(overlay, "_scores", None))
            ):
                # Ensure geometry matches before rendering into the snapshot.
                overlay.setGeometry(self.rect())
                overlay.render(
                    pm,
                    QPoint(0, 0),
                    QRegion(rect),
                    QWidget.RenderFlag(0),
                )
        finally:
            self._painting_flip_snapshot = False

        self._flip_frame_rect = QRect(rect)
        return pm

    def _set_heatmap_suppressed_for_flip(self, suppressed: bool) -> None:
        """Hide the live heatmap overlay while the flip pixmap animation runs."""
        overlay = getattr(self, "positional_heatmap_overlay", None)
        if overlay is None:
            return
        if suppressed:
            overlay.hide()
        elif overlay.model is not None and overlay.model.is_visible:
            overlay.show()

    def _clear_flip_frame(self) -> None:
        self._flip_from_pixmap = None
        self._flip_to_pixmap = None
        self._flip_frame_rect = None

    def _display_is_flipped(self) -> bool:
        """Flip orientation used for painting (may lag the model during flip animation)."""
        if self._visual_flip_override is not None:
            return bool(self._visual_flip_override)
        return bool(self._board_model and self._board_model.is_flipped)

    def _apply_flip_chrome(self, is_flipped: bool) -> None:
        """Update side widgets that follow board orientation."""
        self.set_evaluation_bar_flipped(is_flipped)
        self.set_material_widget_flipped(is_flipped)
        self._apply_chrome_layout()

    def set_board_animations_enabled(self, enabled: bool) -> None:
        """Enable or disable piece-move and board-flip animations (Board menu)."""
        self.board_animations_user_enabled = bool(enabled)
        if not self.board_animations_user_enabled:
            self._stop_piece_move_animation()
            self._abort_flip_animation(apply_model=True)
            self._load_position_from_model()
            self.update()

    def _ensure_3d_board_widget(self):
        """Create the OpenGL 3D board on first use."""
        widget = getattr(self, "board_3d_widget", None)
        if widget is not None:
            return widget
        from app.views.widgets.chessboard_3d_widget import ChessBoard3DWidget
        widget = ChessBoard3DWidget(self.config, self)
        widget.setVisible(False)
        self.board_3d_widget = widget
        return widget

    def set_use_3d_board(self, use_3d: bool) -> None:
        """Show or hide the 3D board surface."""
        if use_3d:
            widget = self._ensure_3d_board_widget()
        else:
            widget = getattr(self, "board_3d_widget", None)
            if widget is None:
                self._use_3d_board = False
                return
        widget.setVisible(bool(use_3d))
        self._use_3d_board = bool(use_3d)
        self._invalidate_cache()
        self._sync_3d_board_state()
        if self._animating_pieces:
            self._sync_3d_move_animation()
        self._sync_3d_board_geometry()
        overlay = getattr(self, "positional_heatmap_overlay", None)
        if overlay is not None:
            if use_3d:
                overlay.hide()
            elif overlay.model is not None and overlay.model.is_visible:
                overlay.show()
        if use_3d:
            self._stack_chrome_above_3d_board()
        self.update()

    def _on_heatmap_visibility_changed_for_3d(self, visible: bool) -> None:
        overlay = getattr(self, "positional_heatmap_overlay", None)
        widget = getattr(self, "board_3d_widget", None)
        if overlay is None or widget is None or not widget.isVisible():
            return
        overlay.hide()
        self._stack_chrome_above_3d_board()

    def zoom_3d_board(self, steps: float) -> None:
        """Zoom the 3D board camera. Positive steps zoom in."""
        widget = getattr(self, "board_3d_widget", None)
        if widget is None or not widget.isVisible():
            return
        widget.zoom_steps(steps)

    def _on_use_3d_board_changed(self, use_3d: bool) -> None:
        self.set_use_3d_board(use_3d)

    def _sync_3d_board_state(self) -> None:
        widget = getattr(self, "board_3d_widget", None)
        if widget is None:
            return
        if self._board_model is not None:
            widget.set_board(self._board_model.board)
            widget.set_flipped(self._board_model.is_flipped)
        widget.set_show_coordinates(self.show_coordinates)

    def _sync_3d_board_geometry(self) -> None:
        widget = getattr(self, "board_3d_widget", None)
        if widget is None:
            return
        dims = self._calculate_board_dimensions()
        border_size = dims.get("border_size", self._effective_border_size())
        board_size = int(dims["board_size"])
        self.board_size = board_size
        geometry = QRect(
            int(dims["board_border_start"]),
            int(dims["start_y"] - border_size),
            board_size + int(border_size) * 2,
            board_size + int(border_size) * 2,
        )
        if widget.geometry() != geometry:
            widget.setGeometry(geometry)
        if widget.isVisible():
            self._stack_chrome_above_3d_board()

    def _raise_chrome_drop_overlay(self) -> None:
        overlay = getattr(self, "_chrome_drop_overlay", None)
        if overlay is None or overlay.isHidden():
            return
        overlay.raise_()

    def _stack_chrome_above_3d_board(self) -> None:
        """Keep chrome widgets and the drag overlay above the 3D board."""
        widget = getattr(self, "board_3d_widget", None)
        if widget is None or widget.isHidden():
            return
        widget.raise_()
        for chrome in self._chrome_drag_widgets():
            if chrome.isVisible():
                chrome.raise_()
        self._raise_chrome_drop_overlay()
        self._raise_3d_drag_hints()

    def _on_flip_state_changed(self, is_flipped: bool) -> None:
        """Handle flip state change from model.
        
        Args:
            is_flipped: True if board is flipped, False otherwise.
        """
        self._stop_piece_move_animation()
        # The model already has the *new* orientation when this signal fires.
        # Figure out what is currently on screen — never read model.is_flipped for that.
        if (
            self._flip_animating
            and self._visual_flip_override is not None
            and self._flip_anim_progress < 0.5
        ):
            visual_from = bool(self._visual_flip_override)
        else:
            # Idle, or second half of a prior flip: previous face is the opposite of the new target.
            visual_from = not bool(is_flipped)

        self._abort_flip_animation(apply_model=False)

        use_3d = (
            getattr(self, "board_3d_widget", None) is not None
            and self.board_3d_widget.isVisible()
        )
        if (
            use_3d
            or not self.board_flip_animation_enabled
            or not getattr(self, "board_animations_user_enabled", True)
            or self.board_flip_animation_duration_ms <= 0
            or not self.isVisible()
            or self.width() <= 0
            or self.height() <= 0
        ):
            self._visual_flip_override = None
            self._clear_flip_frame()
            self._set_heatmap_suppressed_for_flip(False)
            self._load_position_from_model()
            self._apply_flip_chrome(is_flipped)
            self.update()
            self._notify_navigation_settled()
            return

        # Capture both faces up front so the piece layout only swaps at progress == 0.5
        # (when scale X is 0), even if a timer tick jumps across the midpoint.
        self._visual_flip_override = visual_from
        self._load_position_from_model(flip_override=visual_from)
        self._flip_from_pixmap = self._capture_flip_frame_pixmap()

        self._visual_flip_override = bool(is_flipped)
        self._load_position_from_model(flip_override=bool(is_flipped))
        self._flip_to_pixmap = self._capture_flip_frame_pixmap()

        self._visual_flip_override = visual_from
        self._load_position_from_model(flip_override=visual_from)
        self._flip_swapped = False
        self._flip_anim_progress = 0.0
        self._flip_animating = True
        # Live overlay would sit unscaled on top of the flipping pixmap — bake it in instead.
        self._set_heatmap_suppressed_for_flip(True)
        self._flip_animation.stop()
        self._flip_animation.setDuration(self.board_flip_animation_duration_ms)
        self._flip_animation.start()
        self.update()

    def _on_flip_animation_value(self, value: object) -> None:
        try:
            progress = float(value)
        except (TypeError, ValueError):
            progress = 1.0
        self._flip_anim_progress = progress
        if progress >= 0.5 and not self._flip_swapped:
            self._flip_swapped = True
            self._visual_flip_override = None
            self._load_position_from_model()
            if self._board_model is not None:
                self._apply_flip_chrome(bool(self._board_model.is_flipped))
        self.update()

    def _on_flip_animation_finished(self) -> None:
        if not self._flip_animating:
            return
        if not self._flip_swapped:
            self._flip_swapped = True
            self._visual_flip_override = None
            self._load_position_from_model()
            if self._board_model is not None:
                self._apply_flip_chrome(bool(self._board_model.is_flipped))
        self._flip_animating = False
        self._flip_anim_progress = 1.0
        self._visual_flip_override = None
        self._clear_flip_frame()
        self._set_heatmap_suppressed_for_flip(False)
        self.update()
        self._notify_navigation_settled()

    def _abort_flip_animation(self, *, apply_model: bool = True) -> None:
        """Stop an in-flight flip animation without emitting navigation_settled."""
        was_animating = self._flip_animating
        if self._flip_animation.state() == QVariantAnimation.State.Running:
            self._flip_animation.stop()
        self._flip_animating = False
        self._flip_anim_progress = 1.0
        self._visual_flip_override = None
        self._clear_flip_frame()
        if was_animating:
            self._set_heatmap_suppressed_for_flip(False)
        if apply_model and was_animating and not self._flip_swapped and self._board_model is not None:
            self._load_position_from_model()
            self._apply_flip_chrome(bool(self._board_model.is_flipped))
        self._flip_swapped = False

    @staticmethod
    def _chess_piece_to_key(piece: chess.Piece) -> Tuple[str, str]:
        color = 'w' if piece.color == chess.WHITE else 'b'
        type_map = {
            chess.PAWN: 'p',
            chess.KNIGHT: 'n',
            chess.BISHOP: 'b',
            chess.ROOK: 'r',
            chess.QUEEN: 'q',
            chess.KING: 'k',
        }
        return color, type_map.get(piece.piece_type, 'p')

    @staticmethod
    def _castling_rook_squares(move: chess.Move) -> Optional[Tuple[int, int]]:
        """Return (rook_from, rook_to) for a standard castling king move."""
        # King moves two files; rook lands next to the king.
        if abs(chess.square_file(move.to_square) - chess.square_file(move.from_square)) != 2:
            return None
        if move.to_square > move.from_square:
            rook_from = move.from_square + 3
            rook_to = move.to_square - 1
        else:
            rook_from = move.from_square - 4
            rook_to = move.to_square + 1
        return rook_from, rook_to

    def _board_after_push(self, board: chess.Board, move: chess.Move) -> Optional[chess.Board]:
        """Return a copy of board after pushing move, or None if illegal/invalid."""
        try:
            test = board.copy(stack=False)
            if move not in test.legal_moves:
                return None
            test.push(move)
            return test
        except Exception:
            return None

    def _build_adjacent_animation(
        self,
        old_fen: Optional[str],
        old_last_move: Optional[chess.Move],
        new_board: chess.Board,
        new_last_move: Optional[chess.Move],
    ) -> List[_AnimatingPiece]:
        """Build animating pieces for an adjacent step, or empty list to snap."""
        if (
            not self.piece_move_animation_enabled
            or not getattr(self, "board_animations_user_enabled", True)
            or self.piece_move_animation_duration_ms <= 0
            or not old_fen
        ):
            return []

        try:
            old_board = chess.Board(old_fen)
        except Exception:
            return []

        # Forward: old + new_last_move == new
        if new_last_move is not None:
            after = self._board_after_push(old_board, new_last_move)
            if after is not None and after.board_fen() == new_board.board_fen():
                return self._animating_pieces_for_move(
                    old_board, new_board, new_last_move, reverse=False
                )

        # Backward: new + old_last_move == old
        if old_last_move is not None:
            after = self._board_after_push(new_board, old_last_move)
            if after is not None and after.board_fen() == old_board.board_fen():
                return self._animating_pieces_for_move(
                    new_board, old_board, old_last_move, reverse=True
                )

        return []

    def _animating_pieces_for_move(
        self,
        board_before: chess.Board,
        board_after: chess.Board,
        move: chess.Move,
        reverse: bool,
    ) -> List[_AnimatingPiece]:
        """Create slide descriptors for a move (and castling rook).
        
        board_before / board_after are the positions before and after ``move``
        in the forward sense (regardless of navigation direction).
        """
        pieces: List[_AnimatingPiece] = []

        if reverse:
            from_sq, to_sq = move.to_square, move.from_square
            piece = board_before.piece_at(to_sq)
        else:
            from_sq, to_sq = move.from_square, move.to_square
            piece = board_after.piece_at(to_sq)
            if piece is None:
                piece = board_before.piece_at(from_sq)

        if piece is None:
            return []

        color, piece_type = self._chess_piece_to_key(piece)
        pieces.append(_AnimatingPiece(color, piece_type, from_sq, to_sq))

        if board_before.is_castling(move):
            rook = self._castling_rook_squares(move)
            if rook is not None:
                rook_from, rook_to = rook
                if reverse:
                    rook_from, rook_to = rook_to, rook_from
                if reverse:
                    rook_piece = board_before.piece_at(rook_to)
                else:
                    rook_piece = board_after.piece_at(rook_to)
                if rook_piece is None:
                    look = move.from_square + (
                        3 if move.to_square > move.from_square else -4
                    )
                    rook_piece = board_before.piece_at(look)
                if rook_piece is not None:
                    r_color, r_type = self._chess_piece_to_key(rook_piece)
                    pieces.append(_AnimatingPiece(r_color, r_type, rook_from, rook_to))

        return pieces

    def _start_piece_move_animation(self, pieces: List[_AnimatingPiece]) -> None:
        """Begin sliding pieces; destinations are cleared from the static board."""
        self._animating_pieces = pieces
        self._move_anim_progress = 0.0

        for anim in pieces:
            row, col = self._square_to_row_col(anim.to_square)
            if 0 <= row < self.square_count and 0 <= col < self.square_count:
                self.board[row][col] = None

        self._sync_3d_move_animation()
        self._move_animation.stop()
        self._move_animation.setDuration(self.piece_move_animation_duration_ms)
        self._move_animation.start()
        self.update()

    def _stop_piece_move_animation(self) -> None:
        """Abort any in-flight piece animation without restoring the board."""
        if self._move_animation.state() == QVariantAnimation.State.Running:
            self._move_animation.stop()
        self._animating_pieces = []
        self._move_anim_progress = 1.0
        self._clear_3d_move_animation()

    def _on_move_animation_value(self, value: object) -> None:
        try:
            self._move_anim_progress = float(value)
        except (TypeError, ValueError):
            self._move_anim_progress = 1.0
        self._sync_3d_move_animation()
        self.update()

    def _on_move_animation_finished(self) -> None:
        self._animating_pieces = []
        self._move_anim_progress = 1.0
        self._clear_3d_move_animation()
        self._load_position_from_model()
        self.update()
        self._notify_navigation_settled()

    def _piece_from_animation_key(self, color: str, piece_type: str) -> chess.Piece:
        type_map = {
            "p": chess.PAWN,
            "n": chess.KNIGHT,
            "b": chess.BISHOP,
            "r": chess.ROOK,
            "q": chess.QUEEN,
            "k": chess.KING,
        }
        return chess.Piece(type_map.get(piece_type, chess.PAWN), color == "w")

    def _sync_3d_move_animation(self) -> None:
        widget = getattr(self, "board_3d_widget", None)
        if widget is None or not hasattr(widget, "set_move_animation"):
            return
        slides = [
            (
                self._piece_from_animation_key(anim.color, anim.piece_type),
                anim.from_square,
                anim.to_square,
            )
            for anim in self._animating_pieces
        ]
        widget.set_move_animation(slides, self._move_anim_progress)

    def _clear_3d_move_animation(self) -> None:
        widget = getattr(self, "board_3d_widget", None)
        if widget is not None and hasattr(widget, "clear_move_animation"):
            widget.clear_move_animation()

    def _square_to_row_col(self, square: int) -> Tuple[int, int]:
        """Map a chess square to the widget's board row/col (respecting flip)."""
        file_idx = chess.square_file(square)
        rank_idx = chess.square_rank(square)
        is_flipped = bool(self._board_model and self._board_model.is_flipped)
        if is_flipped:
            file_idx = 7 - file_idx
            rank_idx = 7 - rank_idx
        return 7 - rank_idx, file_idx
    
    def _on_coordinates_visibility_changed(self, show: bool) -> None:
        """Handle coordinates visibility change from model.
        
        Args:
            show: True if coordinates should be visible, False otherwise.
        """
        self._update_coordinates_visibility(show)
        self.update()  # Trigger repaint
    
    def _update_coordinates_visibility(self, show: bool) -> None:
        """Update coordinates visibility state.
        
        Args:
            show: True if coordinates should be visible, False otherwise.
        """
        self.show_coordinates = show
        widget = getattr(self, "board_3d_widget", None)
        if widget is not None:
            widget.set_show_coordinates(show)
        self._reflow_chrome()
        # Trigger repaint to update the board with new dimensions
        self.update()
    
    def _on_turn_indicator_visibility_changed(self, show: bool) -> None:
        """Handle turn indicator visibility change from model.
        
        Args:
            show: True if turn indicator should be visible, False otherwise.
        """
        self._update_turn_indicator_visibility(show)
        self._reflow_chrome()
    
    def _update_turn_indicator_visibility(self, show: bool) -> None:
        """Update turn indicator visibility state.
        
        Args:
            show: True if turn indicator should be visible, False otherwise.
        """
        self.show_turn_indicator = show
    
    def _on_playedmove_arrow_visibility_changed(self, visible: bool) -> None:
        """Handle played move arrow visibility change from board model.
        
        Args:
            visible: True if played move arrow should be visible, False otherwise.
        """
        self._update_playedmove_arrow_visibility(visible)
    
    def _update_playedmove_arrow_visibility(self, visible: bool) -> None:
        """Update played move arrow visibility state.
        
        Args:
            visible: True if played move arrow should be visible, False otherwise.
        """
        self.show_playedmove_arrow = visible
        self.update()  # Trigger repaint
    
    def _on_last_move_changed(self, move: Optional[chess.Move]) -> None:
        """Handle last move change from board model.
        
        Args:
            move: The last Move object, or None if no move.
        """
        self._update_last_move(move)
    
    def _update_last_move(self, move: Optional[chess.Move]) -> None:
        """Update last move state.
        
        Args:
            move: The last Move object, or None if no move.
        """
        self._last_move = move
        # Avoid an extra full repaint while a slide is already driving frames.
        if self._animating_pieces:
            return
        self.update()  # Trigger repaint
    
    def _on_bestnextmove_arrow_visibility_changed(self, visible: bool) -> None:
        """Handle best next move arrow visibility change from board model.
        
        Args:
            visible: True if best next move arrow should be visible, False otherwise.
        """
        self._update_bestnextmove_arrow_visibility(visible)
        self.update()  # Trigger repaint
    
    def _update_bestnextmove_arrow_visibility(self, visible: bool) -> None:
        """Update best next move arrow visibility state.
        
        Args:
            visible: True if best next move arrow should be visible, False otherwise.
        """
        self.show_bestnextmove_arrow = visible
        self.update()  # Trigger repaint
    
    def _on_best_next_move_changed(self, move: Optional[chess.Move]) -> None:
        """Handle best next move change from board model.
        
        Args:
            move: The best next Move object, or None if no move.
        """
        self._update_best_next_move(move)
        self.update()  # Trigger repaint
    
    def _update_best_next_move(self, move: Optional[chess.Move]) -> None:
        """Update best next move state.
        
        Args:
            move: The best next move, or None if no move.
        """
        self._best_next_move = move
        self.update()  # Trigger repaint
    
    def _on_pv2_arrow_visibility_changed(self, visible: bool) -> None:
        """Handle PV2 arrow visibility change from board model.
        
        Args:
            visible: True if PV2 arrow should be visible, False otherwise.
        """
        self._update_pv2_arrow_visibility(visible)
        self.update()  # Trigger repaint
    
    def _update_pv2_arrow_visibility(self, visible: bool) -> None:
        """Update PV2 arrow visibility state.
        
        Args:
            visible: True if PV2 arrow should be visible, False otherwise.
        """
        self.show_pv2_arrow = visible
        self.update()  # Trigger repaint
    
    def _on_pv3_arrow_visibility_changed(self, visible: bool) -> None:
        """Handle PV3 arrow visibility change from board model.
        
        Args:
            visible: True if PV3 arrow should be visible, False otherwise.
        """
        self._update_pv3_arrow_visibility(visible)
        self.update()  # Trigger repaint
    
    def _update_pv3_arrow_visibility(self, visible: bool) -> None:
        """Update PV3 arrow visibility state.
        
        Args:
            visible: True if PV3 arrow should be visible, False otherwise.
        """
        self.show_pv3_arrow = visible
        self.update()  # Trigger repaint
    
    def _on_pv2_move_changed(self, move: Optional[chess.Move]) -> None:
        """Handle PV2 move change from board model.
        
        Args:
            move: The PV2 Move object, or None if no move.
        """
        self._update_pv2_move(move)
        self.update()  # Trigger repaint
    
    def _update_pv2_move(self, move: Optional[chess.Move]) -> None:
        """Update PV2 move state.
        
        Args:
            move: The PV2 move, or None if no move.
        """
        self._pv2_move = move
        self.update()  # Trigger repaint
    
    def _on_pv3_move_changed(self, move: Optional[chess.Move]) -> None:
        """Handle PV3 move change from board model.
        
        Args:
            move: The PV3 Move object, or None if no move.
        """
        self._update_pv3_move(move)
        self.update()  # Trigger repaint
    
    def _update_pv3_move(self, move: Optional[chess.Move]) -> None:
        """Update PV3 move state.
        
        Args:
            move: The PV3 move, or None if no move.
        """
        self._pv3_move = move
        self.update()  # Trigger repaint
    
    def _on_bestalternativemove_arrow_visibility_changed(self, visible: bool) -> None:
        """Handle best alternative move arrow visibility change from board model.
        
        Args:
            visible: True if best alternative move arrow should be visible, False otherwise.
        """
        self._update_bestalternativemove_arrow_visibility(visible)
        self.update()  # Trigger repaint
    
    def _update_bestalternativemove_arrow_visibility(self, visible: bool) -> None:
        """Update best alternative move arrow visibility state.

        Args:
            visible: True if best alternative move arrow should be visible, False otherwise.
        """
        self.show_bestalternativemove_arrow = visible
        self.update()  # Trigger repaint

    def _on_move_classification_icons_visibility_changed(self, visible: bool) -> None:
        """Handle move classification icons visibility change from board model."""
        self._update_move_classification_icons_visibility(visible)

    def _update_move_classification_icons_visibility(self, visible: bool) -> None:
        """Update move classification icons visibility state."""
        self.show_move_classification_icons = visible
        self.update()  # Trigger repaint

    def _on_best_alternative_move_changed(self, move: Optional[chess.Move]) -> None:
        """Handle best alternative move change from board model.
        
        Args:
            move: The best alternative Move object, or None if no move.
        """
        self._update_best_alternative_move(move)
        self.update()  # Trigger repaint
    
    def _update_best_alternative_move(self, move: Optional[chess.Move]) -> None:
        """Update best alternative move state.
        
        Args:
            move: The best alternative move, or None if no move.
        """
        self._best_alternative_move = move
        self.update()  # Trigger repaint
    
    def _on_positional_plan_changed(self, plan) -> None:
        """Handle positional plan change from board model.
        
        Args:
            plan: PieceTrajectory object, or None if no plan.
        """
        # Plan is stored in model, we just need to repaint
        self.update()  # Trigger repaint
    
    def _on_active_pv_plan_changed(self, pv_number: int) -> None:
        """Handle active PV plan change from board model.
        
        Args:
            pv_number: 0 if no plan active, 1-3 for PV1-PV3.
        """
        # Active PV plan is stored in model, we just need to repaint
        self.update()  # Trigger repaint
    
    def _on_hide_other_arrows_during_plan_exploration_changed(self, hide: bool) -> None:
        """Handle hide other arrows during plan exploration setting change.
        
        Args:
            hide: True if other arrows should be hidden, False otherwise.
        """
        self.update()
    
    def _on_turn_changed(self, is_white_turn: bool) -> None:
        """Handle turn change from model.
        
        Args:
            is_white_turn: True if White's turn, False if Black's turn.
        """
        self._update_turn_state()
        self.update()
    
    def _update_turn_state(self) -> None:
        """Update turn state from model."""
        if self._board_model:
            self._is_white_turn = self._board_model.is_white_turn()
        else:
            self._is_white_turn = True
    
    def set_positional_heatmap_model(self, model, controller=None) -> None:
        """Set the positional heat-map model.
        
        Args:
            model: PositionalHeatmapModel instance.
            controller: Optional PositionalHeatmapController instance for hover tooltips.
        """
        from app.views.positional_heatmap_overlay import PositionalHeatmapOverlay
        
        if model is None:
            # Remove overlay if model is None
            if self.positional_heatmap_overlay:
                self.positional_heatmap_overlay.setParent(None)
                self.positional_heatmap_overlay = None
            self.positional_heatmap_controller = None
            return
        
        # Store controller for hover tooltips
        self.positional_heatmap_controller = controller
        
        # Create overlay if it doesn't exist
        if self.positional_heatmap_overlay is None:
            self.positional_heatmap_overlay = PositionalHeatmapOverlay(
                self.config, model, self
            )
            self.positional_heatmap_overlay.setGeometry(self.rect())
            model.visibility_changed.connect(self._on_heatmap_visibility_changed_for_3d)
            if getattr(self, "board_3d_widget", None) is not None and self.board_3d_widget.isVisible():
                self.positional_heatmap_overlay.hide()
                self._stack_chrome_above_3d_board()
        
        # Update overlay when board is resized or repainted
        self.update()
    
    def set_evaluation_model(self, model: Optional[EvaluationModel]) -> None:
        """Set the evaluation model for the evaluation bar.
        
        Args:
            model: EvaluationModel instance or None.
        """
        self._evaluation_model = model
        if self.evaluation_bar:
            self.evaluation_bar.set_evaluation_model(model)
    
    def set_evaluation_bar_visible(self, visible: bool) -> None:
        """Set evaluation bar visibility.
        
        Args:
            visible: True if evaluation bar should be visible, False otherwise.
        """
        if self.evaluation_bar:
            self.evaluation_bar.setVisible(visible)
            self._reflow_chrome()
    
    def set_evaluation_bar_flipped(self, is_flipped: bool) -> None:
        """Set evaluation bar flip state.
        
        Args:
            is_flipped: True if board is flipped, False otherwise.
        """
        if self.evaluation_bar:
            self.evaluation_bar.set_flipped(is_flipped)
    
    def _on_material_widget_visibility_changed(self, show: bool) -> None:
        """Handle material widget visibility change from model.
        
        Args:
            show: True if material widget should be visible, False otherwise.
        """
        self.set_material_widget_visible(show)

    def _on_castling_rights_widget_visibility_changed(self, show: bool) -> None:
        """Handle castling rights widget visibility change from model."""
        self.set_castling_rights_widget_visible(show)

    def _on_widget_layout_changed(self) -> None:
        """Handle board chrome layout changes from the model."""
        if self._board_model is not None and hasattr(self._board_model, "widget_layout"):
            self.set_widget_layout(self._board_model.widget_layout)

    def _on_widget_layout_lock_changed(self, locked: bool) -> None:
        """Handle widget layout lock changes from the model."""
        self.set_widget_layout_locked(locked)

    def set_widget_layout_locked(self, locked: bool) -> None:
        """Enable or disable dragging of board chrome widgets."""
        self._widget_layout_locked = bool(locked)
        if self._widget_layout_locked and (self._chrome_dragging or self._chrome_drag_widget_id):
            self._finish_chrome_drag(commit=False)

    def set_castling_rights_widget_visible(self, visible: bool) -> None:
        """Set castling rights widget visibility."""
        if getattr(self, "castling_rights_widget", None):
            try:
                self.castling_rights_widget.set_requested_visible(bool(visible))
            except Exception:
                self.castling_rights_widget.setVisible(bool(visible))
            self._reflow_chrome()
    
    def set_material_widget_visible(self, visible: bool) -> None:
        """Set material widget visibility.
        
        Args:
            visible: True if material widget should be visible, False otherwise.
        """
        if self.material_widget:
            self.material_widget.setVisible(visible)
            self._reflow_chrome()
    
    def set_material_widget_flipped(self, is_flipped: bool) -> None:
        """Set material widget flip state.
        
        Args:
            is_flipped: True if board is flipped, False otherwise.
        """
        if self.material_widget:
            self.material_widget.set_flipped(is_flipped)
    
    def _ensure_piece_pixmaps(self, piece_size: float) -> None:
        """Rasterize SVG pieces into pixmaps sized for the current square."""
        dpr = float(self.devicePixelRatioF()) if hasattr(self, "devicePixelRatioF") else 1.0
        dpr = max(1.0, dpr)
        pixel_size = max(1, int(round(piece_size * dpr)))
        if pixel_size == self._piece_pixmap_size and self._piece_pixmaps:
            return

        self._piece_pixmaps = {}
        self._piece_pixmap_size = pixel_size
        for key, renderer in self.piece_renderers.items():
            pixmap = QPixmap(pixel_size, pixel_size)
            pixmap.fill(Qt.GlobalColor.transparent)
            painter = QPainter(pixmap)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
            renderer.render(painter, QRectF(0, 0, pixel_size, pixel_size))
            painter.end()
            pixmap.setDevicePixelRatio(dpr)
            self._piece_pixmaps[key] = pixmap

    def _draw_piece_pixmap(
        self,
        painter: QPainter,
        color: str,
        piece_type: str,
        piece_x: float,
        piece_y: float,
        piece_size: float,
    ) -> None:
        """Draw a cached piece pixmap (falls back to SVG if needed)."""
        key = (color, piece_type)
        pixmap = self._piece_pixmaps.get(key)
        if pixmap is not None and not pixmap.isNull():
            painter.drawPixmap(QPointF(piece_x, piece_y), pixmap)
            return

        renderer = self.piece_renderers.get(key)
        if renderer is not None:
            renderer.render(painter, QRectF(piece_x, piece_y, piece_size, piece_size))

    def _draw_pieces(self, painter: QPainter, board_start_x: int, board_start_y: int) -> None:
        """Draw chess pieces on the board.
        
        Args:
            painter: QPainter instance.
            board_start_x: X position where the board squares start.
            board_start_y: Y position where the board squares start.
        """
        # Piece padding (margin from square edges), from config
        piece_padding = self.piece_padding_ratio
        piece_size = self.square_size * (1 - piece_padding * 2)
        self._ensure_piece_pixmaps(piece_size)

        animating = bool(self._animating_pieces)
        if animating:
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)

        for row in range(self.square_count):
            for col in range(self.square_count):
                piece = self.board[row][col]
                if piece is None:
                    continue
                
                color, piece_type = piece
                square_x = board_start_x + col * self.square_size
                square_y = board_start_y + row * self.square_size
                piece_x = square_x + self.square_size * piece_padding
                piece_y = square_y + self.square_size * piece_padding
                self._draw_piece_pixmap(painter, color, piece_type, piece_x, piece_y, piece_size)

        # Draw sliding pieces on top during adjacent-step navigation
        if animating:
            t = max(0.0, min(1.0, float(self._move_anim_progress)))
            for anim in self._animating_pieces:
                from_row, from_col = self._square_to_row_col(anim.from_square)
                to_row, to_col = self._square_to_row_col(anim.to_square)
                col = from_col + (to_col - from_col) * t
                row = from_row + (to_row - from_row) * t
                piece_x = board_start_x + col * self.square_size + self.square_size * piece_padding
                piece_y = board_start_y + row * self.square_size + self.square_size * piece_padding
                self._draw_piece_pixmap(
                    painter, anim.color, anim.piece_type, piece_x, piece_y, piece_size
                )
    
    def showEvent(self, event) -> None:
        """Handle widget show event to position child widgets.
        
        Args:
            event: Show event.
        """
        super().showEvent(event)
        # Update positions when widget is first shown
        # Use QTimer to ensure widget has final size
        QTimer.singleShot(0, self._reflow_chrome)
    
    def resizeEvent(self, event) -> None:
        """Handle widget resize event to reposition evaluation bar.
        
        Args:
            event: Resize event.
        """
        super().resizeEvent(event)
        # Invalidate cache when widget is resized
        self._reflow_chrome()
        
        # Update overlay size
        if self.positional_heatmap_overlay:
            self.positional_heatmap_overlay.setGeometry(self.rect())
        if self._chrome_drop_overlay is not None:
            self._chrome_drop_overlay.setGeometry(self.rect())
            if self._chrome_dragging and not self._3d_board_visible():
                self._raise_chrome_drop_overlay()
        if self._chrome_dragging and self._3d_board_visible():
            self._update_3d_drag_hints()
        self._sync_3d_board_geometry()
    
    def _on_game_tags_widget_visibility_changed(self, show: bool) -> None:
        """Handle game tags widget visibility change from model."""
        self.set_game_tags_widget_visible(show)

    def set_game_tags_widget_visible(self, visible: bool) -> None:
        """Set game tags widget visibility and reflow board sizing."""
        if not hasattr(self, "game_tags_widget") or not self.game_tags_widget:
            return
        self.game_tags_widget.setVisible(bool(visible))
        self._reflow_chrome()

    def _on_white_clock_widget_visibility_changed(self, show: bool) -> None:
        self._refresh_clock_widgets()

    def _on_black_clock_widget_visibility_changed(self, show: bool) -> None:
        self._refresh_clock_widgets()

    def _on_clock_source_changed(self, *_args) -> None:
        self._refresh_clock_widgets()

    def _clock_user_visible(self, widget_id: str) -> bool:
        model = self._board_model
        if model is None:
            return False
        if widget_id == "white_clock_widget":
            return bool(getattr(model, "show_white_clock_widget", False))
        return bool(getattr(model, "show_black_clock_widget", False))

    def _refresh_clock_widgets(self) -> None:
        """Update clock readings and hide both widgets when the game has no clock data."""
        white = getattr(self, "white_clock_widget", None)
        black = getattr(self, "black_clock_widget", None)
        if white is None or black is None:
            return

        game = self._game_model.active_game if self._game_model is not None else None
        pgn = (getattr(game, "pgn", None) or "") if game is not None else ""
        path = self._game_model.get_active_path() if self._game_model is not None else ()
        display = self._clock_cache.display_for(pgn, path)
        has_data = display.has_data
        snapshot = display.snapshot
        self._clock_snapshot = snapshot

        show_clk = display.show_clk
        show_emt = display.show_emt
        before = (
            white.isVisible(),
            black.isVisible(),
            white.size(),
            black.size(),
        )
        if snapshot is None:
            white.set_reading(clk_seconds=None, emt_seconds=None, show_clk=True, show_emt=False, active=False)
            black.set_reading(clk_seconds=None, emt_seconds=None, show_clk=True, show_emt=False, active=False)
        else:
            white.set_reading(
                clk_seconds=snapshot.white_clk,
                emt_seconds=snapshot.white_emt,
                show_clk=show_clk,
                show_emt=show_emt,
                active=bool(snapshot.white_to_move),
            )
            black.set_reading(
                clk_seconds=snapshot.black_clk,
                emt_seconds=snapshot.black_emt,
                show_clk=show_clk,
                show_emt=show_emt,
                active=not bool(snapshot.white_to_move),
            )

        white.setVisible(has_data and self._clock_user_visible("white_clock_widget"))
        black.setVisible(has_data and self._clock_user_visible("black_clock_widget"))
        after = (
            white.isVisible(),
            black.isVisible(),
            white.size(),
            black.size(),
        )
        if before != after:
            self._reflow_chrome()

    def _draw_turn_indicator(self, painter: QPainter) -> None:
        """Draw the turn indicator at the chrome slot assigned by the layout."""
        if self._turn_indicator_rect is None:
            self._apply_chrome_layout()
        if self._turn_indicator_rect is None:
            return
        indicator_x, indicator_y, _, _ = self._turn_indicator_rect
        
        # Choose color based on turn
        if self._is_white_turn:
            color = QColor(self.indicator_white_color[0], self.indicator_white_color[1], self.indicator_white_color[2])
        else:
            color = QColor(self.indicator_black_color[0], self.indicator_black_color[1], self.indicator_black_color[2])
        
        # Draw circle
        painter.setBrush(QBrush(color))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.drawEllipse(int(indicator_x), int(indicator_y), self.indicator_size, self.indicator_size)
    
    def _get_square_from_mouse_pos(self, pos: QPoint) -> Optional[chess.Square]:
        """Get the chess square from mouse position.
        
        Args:
            pos: Mouse position in widget coordinates.
        
        Returns:
            Chess square index if position is over a square, None otherwise.
        """
        if not self._cached_dimensions:
            return None
        
        dims = self._cached_dimensions
        square_size = dims['square_size']
        board_start_x = dims['start_x']
        board_start_y = dims['start_y']
        
        # Check if mouse is within board bounds
        if pos.x() < board_start_x or pos.y() < board_start_y:
            return None
        
        # Calculate which square the mouse is over
        col = (pos.x() - board_start_x) // square_size
        row = (pos.y() - board_start_y) // square_size
        
        if col < 0 or col >= 8 or row < 0 or row >= 8:
            return None
        
        # Convert to chess square (accounting for board flip)
        # Match the inverse transformation used in _load_position_from_model
        if hasattr(self, '_board_model') and self._board_model and self._board_model.is_flipped:
            # When flipped: col = 7 - file, row = rank
            # So: file = 7 - col, rank = row
            file = 7 - col
            rank = row
        else:
            file = col
            rank = 7 - row  # Invert rank (chess rank 0 = row 7)
        
        return chess.square(file, rank)
    
    def _format_evaluation_tooltip(self, piece_info: Dict, board: chess.Board, square: chess.Square) -> str:
        """Format evaluation information as natural language tooltip.
        
        Args:
            piece_info: Dictionary with piece evaluation info from get_detailed_evaluation.
            board: Current chess position.
            square: Square of the piece.
        
        Returns:
            Formatted tooltip text (HTML).
        """
        return RuleExplanationFormatter.format_evaluation_tooltip(piece_info, board, square, self.config)
    
    def set_arrow_preview(self, from_square: Optional[str], to_square: Optional[str], 
                         color: Optional[list[int]], size: float = 1.0) -> None:
        """Set arrow preview for drag operation.
        
        Args:
            from_square: Starting square (e.g., "e2") or None to clear preview.
            to_square: Ending square (e.g., "e4") or None to clear preview.
            color: RGB color [r, g, b] or None to clear preview.
            size: Size multiplier (default 1.0).
        """
        self._arrow_preview_from = from_square
        self._arrow_preview_to = to_square
        self._arrow_preview_color = color
        self._arrow_preview_size = size
    
    def set_annotation_model(self, annotation_model: Optional[AnnotationModel]) -> None:
        """Set the annotation model for drawing annotations.
        
        Args:
            annotation_model: AnnotationModel instance or None.
        """
        if self._annotation_model:
            # Disconnect from old model
            self._annotation_model.annotations_changed.disconnect(self.update)
        
        self._annotation_model = annotation_model
        
        if annotation_model:
            # Connect to model signals to update when annotations change
            annotation_model.annotations_changed.connect(self.update)
            annotation_model.annotation_added.connect(self.update)
            annotation_model.annotation_removed.connect(self.update)
            annotation_model.annotations_cleared.connect(self.update)
            annotation_model.annotations_visibility_changed.connect(self.update)
            # Force update to ensure current visibility state is reflected
            self.update()
    
    def set_game_model(self, game_model) -> None:
        """Set the game model for getting current ply / variation state.
        
        Args:
            game_model: GameModel instance.
        """
        if self._game_model is not None:
            try:
                self._game_model.active_path_changed.disconnect(
                    self._on_active_path_for_variation_appearance
                )
            except TypeError:
                pass
            try:
                self._game_model.active_game_changed.disconnect(
                    self._on_active_game_for_variation_appearance
                )
            except TypeError:
                pass
            for signal_name in ("active_path_changed", "active_game_changed", "metadata_updated"):
                signal = getattr(self._game_model, signal_name, None)
                if signal is None:
                    continue
                try:
                    signal.disconnect(self._on_clock_source_changed)
                except TypeError:
                    pass

        self._game_model = game_model
        if game_model is not None:
            game_model.active_path_changed.connect(
                self._on_active_path_for_variation_appearance
            )
            game_model.active_game_changed.connect(
                self._on_active_game_for_variation_appearance
            )
            game_model.active_path_changed.connect(self._on_clock_source_changed)
            game_model.active_game_changed.connect(self._on_clock_source_changed)
            game_model.metadata_updated.connect(self._on_clock_source_changed)
        self._sync_variation_appearance()
        self._refresh_clock_widgets()

    def _annotations_for_active_path(self) -> list:
        """Return annotations for the active variation path (empty if unavailable)."""
        if not self._annotation_model or not self._game_model:
            return []
        from app.utils.pgn_variation_path import encode_path
        return self._annotation_model.get_annotations(
            encode_path(self._game_model.get_active_path())
        )

    def _draw_variation_last_move_highlight(
        self, painter: QPainter, board_start_x: int, board_start_y: int
    ) -> None:
        """Draw themed from/to square overlays for the last variation move."""
        if self._last_move is None:
            return
        opacity = max(0.0, min(1.0, float(self.variation_last_move_highlight_opacity)))
        if opacity <= 0.0:
            return

        color = self.variation_last_move_highlight_color
        overlay = QColor(int(color[0]), int(color[1]), int(color[2]))
        overlay.setAlpha(int(round(255 * opacity)))

        is_flipped = bool(self._board_model and self._board_model.is_flipped)
        for square in (self._last_move.from_square, self._last_move.to_square):
            file_idx = chess.square_file(square)
            rank_idx = chess.square_rank(square)
            if is_flipped:
                file_idx = 7 - file_idx
                rank_idx = 7 - rank_idx
            visual_row = 7 - rank_idx
            square_rect = QRect(
                board_start_x + file_idx * self.square_size,
                board_start_y + visual_row * self.square_size,
                self.square_size,
                self.square_size,
            )
            painter.fillRect(square_rect, QBrush(overlay))
    
    def set_moveslist_model(self, moveslist_model: Optional["MovesListModel"]) -> None:
        """Set the moves list model for move classification badges.
        
        Args:
            moveslist_model: MovesListModel instance or None.
        """
        self._moveslist_model = moveslist_model
        self.update()
    
    def _draw_annotations(self, painter: QPainter, board_start_x: int, board_start_y: int) -> None:
        """Draw annotations on the board.
        
        Args:
            painter: QPainter instance for drawing.
            board_start_x: X coordinate of the board's top-left corner.
            board_start_y: Y coordinate of the board's top-left corner.
        """
        if not self._annotation_model:
            return
        
        # Check if annotations are visible
        if not self._annotation_model.show_annotations:
            return  # Annotations are hidden, don't draw them
        
        if not self._game_model:
            return
        
        annotations = self._annotations_for_active_path()
        
        for annotation in annotations:
            color = QColor(annotation.color[0], annotation.color[1], annotation.color[2])
            
            # Get size multiplier (default to 1.0 if not set)
            size_multiplier = annotation.size if annotation.size is not None else 1.0
            # Get shadow setting (default to False if not set)
            has_shadow = annotation.shadow if annotation.shadow is not None else False
            
            if annotation.annotation_type == AnnotationType.ARROW:
                if annotation.from_square and annotation.to_square:
                    self._draw_annotation_arrow(painter, annotation.from_square, annotation.to_square,
                                               color, board_start_x, board_start_y, size_multiplier, has_shadow)
            elif annotation.annotation_type == AnnotationType.SQUARE:
                if annotation.square:
                    self._draw_annotation_square(painter, annotation.square, color,
                                                 board_start_x, board_start_y, size_multiplier)
            elif annotation.annotation_type == AnnotationType.CIRCLE:
                if annotation.square:
                    self._draw_annotation_circle(painter, annotation.square, color,
                                                board_start_x, board_start_y, size_multiplier, has_shadow)
            elif annotation.annotation_type == AnnotationType.TEXT:
                if annotation.square and annotation.text:
                    is_hovered = annotation.annotation_id == self._hovered_text_id
                    # text_size is stored as ratio of square_size (e.g., 0.15 = 15% of square_size)
                    # Default to 0.15 if not set (for backward compatibility with old absolute sizes)
                    default_text_size_ratio = 0.15  # 15% of square_size as default
                    text_size_ratio = annotation.text_size if annotation.text_size is not None else default_text_size_ratio
                    # If old absolute size (>= 1.0), convert to ratio (assuming square_size was ~80px)
                    if text_size_ratio >= 1.0:
                        text_size_ratio = text_size_ratio / 80.0  # Convert old absolute to ratio
                    # Apply size multiplier to text size
                    text_size_ratio = text_size_ratio * size_multiplier
                    self._draw_annotation_text(painter, annotation.square, annotation.text, color,
                                              annotation.text_x or 0.5, annotation.text_y or 0.5,
                                              text_size_ratio, annotation.text_rotation or 0.0,
                                              board_start_x, board_start_y, is_hovered, has_shadow)
        
        # Draw arrow preview if active (drawn after annotations so it appears on top)
        if self._arrow_preview_from and self._arrow_preview_to and self._arrow_preview_color:
            preview_color = QColor(self._arrow_preview_color[0], self._arrow_preview_color[1], self._arrow_preview_color[2])
            self._draw_annotation_arrow(painter, self._arrow_preview_from, self._arrow_preview_to,
                                       preview_color, board_start_x, board_start_y, self._arrow_preview_size, False)
    
    def _draw_annotation_arrow(self, painter: QPainter, from_square: str, to_square: str,
                               color: QColor, board_start_x: int, board_start_y: int,
                               size_multiplier: float = 1.0, shadow: bool = False) -> None:
        """Draw an annotation arrow.
        
        Args:
            painter: QPainter instance.
            from_square: Starting square (e.g., "e2").
            to_square: Ending square (e.g., "e4").
            color: Arrow color.
            board_start_x: Board start X.
            board_start_y: Board start Y.
            size_multiplier: Size multiplier (default 1.0).
            shadow: Whether to add black shadow for readability (default False).
        """
        try:
            from_sq = chess.parse_square(from_square)
            to_sq = chess.parse_square(to_square)
            
            # Get square centers
            from_x, from_y = self._get_square_center(from_sq, board_start_x, board_start_y)
            to_x, to_y = self._get_square_center(to_sq, board_start_x, board_start_y)
            
            # Draw arrow using existing arrow drawing logic
            # Apply size multiplier to both line width and arrowhead size
            line_width = max(1, int(2 * size_multiplier))
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            
            # Calculate arrowhead size (apply size multiplier)
            arrowhead_size = self.square_size * 0.15 * size_multiplier
            dx = to_x - from_x
            dy = to_y - from_y
            length = (dx * dx + dy * dy) ** 0.5
            if length > 0:
                unit_x = dx / length
                unit_y = dy / length
                shortened_to_x = to_x - unit_x * arrowhead_size
                shortened_to_y = to_y - unit_y * arrowhead_size
                
                # Draw shadow if enabled (offset by 2px)
                if shadow:
                    shadow_offset = 2
                    shadow_color = QColor(0, 0, 0, 200)  # Black with some transparency
                    painter.setPen(QPen(shadow_color, line_width + 2))
                    painter.setBrush(QBrush(shadow_color))
                    painter.drawLine(int(from_x + shadow_offset), int(from_y + shadow_offset),
                                   int(shortened_to_x + shadow_offset), int(shortened_to_y + shadow_offset))
                    # Shadow arrowhead
                    shadow_arrowhead_points = QPolygonF([
                        QPointF(to_x + shadow_offset, to_y + shadow_offset),
                        QPointF(shortened_to_x + shadow_offset - unit_y * arrowhead_size * 0.5,
                               shortened_to_y + shadow_offset + unit_x * arrowhead_size * 0.5),
                        QPointF(shortened_to_x + shadow_offset + unit_y * arrowhead_size * 0.5,
                               shortened_to_y + shadow_offset - unit_x * arrowhead_size * 0.5)
                    ])
                    painter.drawPolygon(shadow_arrowhead_points)
                
                # Draw arrow line (with sized line width)
                painter.setPen(QPen(color, line_width))
                painter.setBrush(QBrush(color))
                painter.drawLine(int(from_x), int(from_y), int(shortened_to_x), int(shortened_to_y))
                
                # Draw arrowhead (with sized arrowhead)
                arrowhead_points = QPolygonF([
                    QPointF(to_x, to_y),
                    QPointF(shortened_to_x - unit_y * arrowhead_size * 0.5,
                           shortened_to_y + unit_x * arrowhead_size * 0.5),
                    QPointF(shortened_to_x + unit_y * arrowhead_size * 0.5,
                           shortened_to_y - unit_x * arrowhead_size * 0.5)
                ])
                painter.drawPolygon(arrowhead_points)
        except (ValueError, AttributeError):
            pass
    
    def _draw_annotation_square(self, painter: QPainter, square: str, color: QColor,
                                board_start_x: int, board_start_y: int,
                                size_multiplier: float = 1.0) -> None:
        """Draw an annotation square highlight.
        
        Args:
            painter: QPainter instance.
            square: Square name (e.g., "e4").
            color: Square color.
            board_start_x: Board start X.
            board_start_y: Board start Y.
            size_multiplier: Size multiplier (ignored for squares - always fills entire square).
        """
        try:
            sq = chess.parse_square(square)
            center_x, center_y = self._get_square_center(sq, board_start_x, board_start_y)
            
            # Draw semi-transparent overlay - always fills entire square (size multiplier ignored)
            overlay_color = QColor(color)
            overlay_color.setAlpha(128)  # 50% opacity
            # Square always fills the entire square, regardless of size multiplier
            size = self.square_size
            x = center_x - size / 2
            y = center_y - size / 2
            painter.fillRect(int(x), int(y), int(size), int(size),
                           QBrush(overlay_color))
        except (ValueError, AttributeError):
            pass
    
    def _draw_annotation_circle(self, painter: QPainter, square: str, color: QColor,
                               board_start_x: int, board_start_y: int,
                               size_multiplier: float = 1.0, shadow: bool = False) -> None:
        """Draw an annotation circle.
        
        Args:
            painter: QPainter instance.
            square: Square name (e.g., "e4").
            color: Circle color.
            board_start_x: Board start X.
            board_start_y: Board start Y.
            size_multiplier: Size multiplier (default 1.0) - only affects line width, not radius.
            shadow: Whether to add black shadow for readability (default False).
        """
        try:
            sq = chess.parse_square(square)
            x, y = self._get_square_center(sq, board_start_x, board_start_y)
            
            # Draw circle - radius stays constant (0.4 * square_size) to remain inside square
            # Only line width is affected by size multiplier
            radius = self.square_size * 0.4
            line_width = max(1, int(3 * size_multiplier))
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            
            # Draw shadow if enabled (offset by 2px)
            if shadow:
                shadow_offset = 2
                shadow_color = QColor(0, 0, 0, 200)  # Black with some transparency
                painter.setPen(QPen(shadow_color, line_width + 2))
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawEllipse(int(x - radius + shadow_offset), int(y - radius + shadow_offset),
                                  int(radius * 2), int(radius * 2))
            
            # Draw circle
            painter.setPen(QPen(color, line_width))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawEllipse(int(x - radius), int(y - radius), int(radius * 2), int(radius * 2))
        except (ValueError, AttributeError):
            pass
    
    def _draw_annotation_text(self, painter: QPainter, square: str, text: str, color: QColor,
                             text_x: float, text_y: float, text_size: float, text_rotation: float,
                             board_start_x: int, board_start_y: int, show_handles: bool = False,
                             shadow: bool = False) -> None:
        """Draw an annotation text.
        
        Args:
            painter: QPainter instance.
            square: Square name (e.g., "e4").
            text: Text content.
            color: Text color.
            text_x: X position relative to square (0-1).
            text_y: Y position relative to square (0-1).
            text_size: Text size in points.
            text_rotation: Text rotation in degrees.
            board_start_x: Board start X.
            board_start_y: Board start Y.
            show_handles: Whether to show resize/rotate handles.
            shadow: Whether to add black shadow for readability (default False).
        """
        try:
            sq = chess.parse_square(square)
            square_x, square_y = self._get_square_top_left(sq, board_start_x, board_start_y)
            
            # Account for board flip - flip text position relative to square
            is_flipped = False
            if self._board_model:
                is_flipped = self._board_model.is_flipped
            
            if is_flipped:
                # Flip text position relative to square to maintain visual position
                adjusted_text_x = 1.0 - text_x
                adjusted_text_y = 1.0 - text_y
            else:
                adjusted_text_x = text_x
                adjusted_text_y = text_y
            
            # Calculate text position (absolute on board, can be outside square)
            text_pos_x = square_x + adjusted_text_x * self.square_size
            text_pos_y = square_y + adjusted_text_y * self.square_size
            
            # Set font and color
            # text_size is stored as ratio of square_size (e.g., 0.15 = 15% of square_size)
            # Convert to absolute pixels for drawing
            absolute_text_size = max(8, int(text_size * self.square_size))  # Minimum 8px
            font = self._get_text_annotation_font(absolute_text_size)
            painter.setFont(font)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            
            # Get text metrics for centering
            metrics = QFontMetrics(font)
            text_rect = metrics.boundingRect(text)
            
            # Draw shadow if enabled (offset by 2px)
            if shadow:
                shadow_color = QColor(0, 0, 0, 200)  # Black with some transparency
                shadow_offset = 2
                painter.setPen(QPen(shadow_color))
                if text_rotation != 0:
                    painter.save()
                    painter.translate(text_pos_x + shadow_offset, text_pos_y + shadow_offset)
                    painter.rotate(text_rotation)
                    painter.drawText(-text_rect.width() // 2, text_rect.height() // 2, text)
                    painter.restore()
                else:
                    painter.drawText(int(text_pos_x - text_rect.width() // 2 + shadow_offset), 
                                   int(text_pos_y + text_rect.height() // 2 + shadow_offset), text)
            
            # Draw text
            painter.setPen(QPen(color))
            if text_rotation != 0:
                painter.save()
                painter.translate(text_pos_x, text_pos_y)
                painter.rotate(text_rotation)
                # Draw text centered at origin (0, 0) after translation
                painter.drawText(-text_rect.width() // 2, text_rect.height() // 2, text)
                painter.restore()
            else:
                # Draw text centered at position
                painter.drawText(int(text_pos_x - text_rect.width() // 2), 
                               int(text_pos_y + text_rect.height() // 2), text)
            
            # Draw handles if hovered
            if show_handles:
                painter.save()
                painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
                
                # Get text metrics for handle positioning (already calculated above)
                # text_rect is already available from above
                
                # Account for rotation in handle positions
                import math
                # Scale handle size with text size (minimum 6px, scales with text)
                # Use a percentage of text size, but ensure minimum visibility
                handle_size = max(6, int(absolute_text_size * 0.15))  # 15% of text size, min 6px
                text_half_width = text_rect.width() / 2
                text_half_height = text_rect.height() / 2
                
                # Position handles closer to text edge (60% instead of 80% for resize, 70% instead of 90% for rotate)
                # This keeps handles near the text even when text is very large
                resize_offset_factor = 0.6  # Position at 60% of text dimensions
                rotate_offset_factor = 0.7  # Position at 70% of text height
                
                if text_rotation != 0:
                    rad = math.radians(text_rotation)
                    cos_r = math.cos(rad)
                    sin_r = math.sin(rad)
                    # Resize handle: bottom-right corner in local space (inside text bounds)
                    # Position closer to text edge
                    resize_local_x = text_half_width * resize_offset_factor
                    resize_local_y = -text_half_height * resize_offset_factor
                    # Rotate to world space
                    resize_x = text_pos_x + resize_local_x * cos_r - resize_local_y * sin_r
                    resize_y = text_pos_y + resize_local_x * sin_r + resize_local_y * cos_r
                    
                    # Rotate handle: top center in local space (inside text bounds)
                    # Position closer to text edge
                    rotate_local_x = 0
                    rotate_local_y = -text_half_height * rotate_offset_factor
                    # Rotate to world space
                    rotate_x = text_pos_x + rotate_local_x * cos_r - rotate_local_y * sin_r
                    rotate_y = text_pos_y + rotate_local_x * sin_r + rotate_local_y * cos_r
                else:
                    # No rotation - handles are at fixed positions relative to text center
                    # Position handles closer to text edge
                    resize_x = text_pos_x + text_half_width * resize_offset_factor
                    resize_y = text_pos_y - text_half_height * resize_offset_factor
                    # Rotate handle at top edge but closer to text
                    rotate_x = text_pos_x
                    rotate_y = text_pos_y - text_half_height * rotate_offset_factor
                
                # Draw resize handle (blue)
                painter.setPen(QPen(QColor(255, 255, 255), 2))
                painter.setBrush(QBrush(QColor(100, 150, 255)))
                painter.drawEllipse(int(resize_x - handle_size), int(resize_y - handle_size),
                                   handle_size * 2, handle_size * 2)
                
                # Draw rotate handle (orange)
                painter.setBrush(QBrush(QColor(255, 150, 100)))
                painter.drawEllipse(int(rotate_x - handle_size), int(rotate_y - handle_size),
                                   handle_size * 2, handle_size * 2)
                
                painter.restore()
        except (ValueError, AttributeError):
            pass
    
    def _get_square_center(self, square: chess.Square, board_start_x: int, board_start_y: int) -> tuple[float, float]:
        """Get the center coordinates of a square.
        
        Args:
            square: Chess square index.
            board_start_x: Board start X.
            board_start_y: Board start Y.
            
        Returns:
            Tuple of (x, y) center coordinates.
        """
        file = chess.square_file(square)
        rank = chess.square_rank(square)
        
        # Account for board flip
        is_flipped = False
        if self._board_model:
            is_flipped = self._board_model.is_flipped
        
        if is_flipped:
            col = 7 - file
            row = rank
        else:
            col = file
            row = 7 - rank
        
        x = board_start_x + col * self.square_size + self.square_size / 2
        y = board_start_y + row * self.square_size + self.square_size / 2
        
        return (x, y)
    
    def _get_square_top_left(self, square: chess.Square, board_start_x: int, board_start_y: int) -> tuple[float, float]:
        """Get the top-left coordinates of a square.
        
        Args:
            square: Chess square index.
            board_start_x: Board start X.
            board_start_y: Board start Y.
            
        Returns:
            Tuple of (x, y) top-left coordinates.
        """
        file = chess.square_file(square)
        rank = chess.square_rank(square)
        
        # Account for board flip
        is_flipped = False
        if self._board_model:
            is_flipped = self._board_model.is_flipped
        
        if is_flipped:
            col = 7 - file
            row = rank
        else:
            col = file
            row = 7 - rank
        
        x = board_start_x + col * self.square_size
        y = board_start_y + row * self.square_size
        
        return (x, y)
    
    def set_annotation_controller(self, annotation_controller) -> None:
        """Set the annotation controller for handling mouse events.
        
        Args:
            annotation_controller: AnnotationController instance.
        """
        self._annotation_controller = annotation_controller
    
    
    def _hit_test_text_annotation(self, pos: QPoint, annotation: Annotation, 
                                   board_start_x: int, board_start_y: int) -> Optional[str]:
        """Test if mouse position hits a text annotation or its handles.
        
        Args:
            pos: Mouse position.
            annotation: Text annotation to test.
            board_start_x: Board start X.
            board_start_y: Board start Y.
            
        Returns:
            "text" if hitting text body, "resize" if hitting resize handle,
            "rotate" if hitting rotate handle, None if not hitting.
        """
        if annotation.annotation_type != AnnotationType.TEXT or not annotation.square:
            return None
        
        try:
            sq = chess.parse_square(annotation.square)
            square_x, square_y = self._get_square_top_left(sq, board_start_x, board_start_y)
            
            # Account for board flip - flip text position relative to square
            is_flipped = False
            if self._board_model:
                is_flipped = self._board_model.is_flipped
            
            if is_flipped:
                # Flip text position relative to square to maintain visual position
                adjusted_text_x = 1.0 - (annotation.text_x or 0.5)
                adjusted_text_y = 1.0 - (annotation.text_y or 0.5)
            else:
                adjusted_text_x = annotation.text_x or 0.5
                adjusted_text_y = annotation.text_y or 0.5
            
            # Calculate text position
            text_x = square_x + adjusted_text_x * self.square_size
            text_y = square_y + adjusted_text_y * self.square_size
            
            # Get text metrics
            # text_size is stored as ratio of square_size (e.g., 0.15 = 15% of square_size)
            # Convert to absolute pixels for hit testing
            # IMPORTANT: Apply size multiplier to match how text is drawn
            default_text_size_ratio = 0.15  # 15% of square_size as default
            text_size_ratio = annotation.text_size if annotation.text_size is not None else default_text_size_ratio
            size_multiplier = annotation.size if annotation.size is not None else 1.0
            # Apply size multiplier to match drawing code
            text_size_ratio = text_size_ratio * size_multiplier
            absolute_text_size = max(8, int(text_size_ratio * self.square_size))  # Minimum 8px
            font = self._get_text_annotation_font(absolute_text_size)
            metrics = QFontMetrics(font)
            text = annotation.text or ""
            text_rect = metrics.boundingRect(text)
            
            # Text is centered at text_x, text_y
            # Text bounding box in local coordinates (before rotation)
            text_half_width = text_rect.width() / 2
            text_half_height = text_rect.height() / 2
            
            # Account for rotation in hit testing
            rotation = annotation.text_rotation or 0.0
            padding = 5
            # Scale handle size with text size (minimum 12px, scales with text)
            # Use a percentage of text size, but ensure minimum hit area for easier clicking
            # Make hit area larger than visual handle for better usability
            handle_size = max(12, int(absolute_text_size * 0.25))  # 25% of text size, min 12px (larger than visual for easier clicking)
            
            # Position handles closer to text edge (matching drawing code)
            resize_offset_factor = 0.6  # Position at 60% of text dimensions
            rotate_offset_factor = 0.7  # Position at 70% of text height
            
            if rotation != 0:
                import math
                # For rotated text, transform mouse position to text's local coordinate system
                rad = math.radians(rotation)
                cos_r = math.cos(rad)
                sin_r = math.sin(rad)
                # Transform mouse position to text's local coordinate system (rotate back)
                dx = pos.x() - text_x
                dy = pos.y() - text_y
                local_x = dx * cos_r + dy * sin_r
                local_y = -dx * sin_r + dy * cos_r
                
                # Check handles first (before text body) so they have priority
                # Resize handle (bottom-right in local space, inside text bounds)
                resize_local_x = text_half_width * resize_offset_factor
                resize_local_y = -text_half_height * resize_offset_factor
                if (abs(local_x - resize_local_x) <= handle_size and
                    abs(local_y - resize_local_y) <= handle_size):
                    return "resize"
                
                # Rotate handle (top in local space, inside text bounds)
                rotate_local_x = 0
                rotate_local_y = -text_half_height * rotate_offset_factor
                if (abs(local_x - rotate_local_x) <= handle_size and
                    abs(local_y - rotate_local_y) <= handle_size):
                    return "rotate"
                
                # Check if mouse is over text body (in local coordinates)
                if (-text_half_width - padding <= local_x <= text_half_width + padding and
                    -text_half_height - padding <= local_y <= text_half_height + padding):
                    return "text"
            else:
                # No rotation - simple hit test
                if (-text_half_width - padding <= pos.x() - text_x <= text_half_width + padding and
                    -text_half_height - padding <= pos.y() - text_y <= text_half_height + padding):
                    # Check handles first (before text body) so they have priority
                    # Check for resize handle (bottom-right corner, inside text bounds)
                    resize_handle_x = text_x + text_half_width * resize_offset_factor
                    resize_handle_y = text_y - text_half_height * resize_offset_factor
                    if (abs(pos.x() - resize_handle_x) <= handle_size and
                        abs(pos.y() - resize_handle_y) <= handle_size):
                        return "resize"
                    
                    # Check for rotate handle (top of text, inside text bounds)
                    rotate_handle_x = text_x
                    rotate_handle_y = text_y - text_half_height * rotate_offset_factor
                    if (abs(pos.x() - rotate_handle_x) <= handle_size and
                        abs(pos.y() - rotate_handle_y) <= handle_size):
                        return "rotate"
                    
                    return "text"
        except (ValueError, AttributeError):
            pass
        
        return None
    
    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        """Handle mouse move events for hover tooltips and text annotation editing.
        
        Args:
            event: Mouse event.
        """
        if self._chrome_dragging:
            self._update_chrome_drag(event.pos())
            event.accept()
            return

        if (
            self._chrome_drag_widget_id
            and self._chrome_drag_press_pos is not None
            and (event.pos() - self._chrome_drag_press_pos).manhattanLength() >= self._chrome_drag_threshold()
        ):
            self._start_chrome_drag(event.pos())
            event.accept()
            return

        # Handle text annotation editing if active
        if self._editing_text_id and self._edit_mode and self._edit_start_pos and self._annotation_controller:
            self._handle_text_edit_drag(event.pos())
            self.update()  # Force redraw
            # Don't return - continue to check hover for other annotations
        
        # Call parent to ensure normal mouse handling still works
        super().mouseMoveEvent(event)
        
        # Check for text annotation hover (only if not currently editing)
        if not self._editing_text_id and self._annotation_model and self._game_model:
            if not self._cached_dimensions:
                self._calculate_board_dimensions()
            
            start_x, start_y = self._cached_dimensions['start_x'], self._cached_dimensions['start_y']
            annotations = self._annotations_for_active_path()
            
            new_hovered_id = None
            for annotation in annotations:
                if annotation.annotation_type == AnnotationType.TEXT:
                    hit = self._hit_test_text_annotation(event.pos(), annotation, start_x, start_y)
                    if hit:
                        new_hovered_id = annotation.annotation_id
                        break
            
            if new_hovered_id != self._hovered_text_id:
                self._hovered_text_id = new_hovered_id
                self.update()  # Redraw to show/hide handles
        
        # Only show tooltip if heatmap is enabled and visible
        if (self.positional_heatmap_controller is None or 
            not self.positional_heatmap_controller.get_model().is_visible):
            QToolTip.hideText()
            return
        
        # Ensure cached dimensions are available
        if not self._cached_dimensions:
            self._calculate_board_dimensions()
        
        # Get square from mouse position
        square = self._get_square_from_mouse_pos(event.pos())
        if square is None:
            QToolTip.hideText()
            return
        
        # Check if there's a piece on this square
        if self._board_model is None or self._board_model.board.piece_at(square) is None:
            QToolTip.hideText()
            return
        
        # Get detailed evaluation
        board = self._board_model.board
        piece = board.piece_at(square)
        perspective = piece.color
        
        try:
            detailed = self.positional_heatmap_controller.analyzer.get_detailed_evaluation(board, perspective)
            piece_info = detailed.get('pieces', {}).get(square)
            
            if piece_info:
                tooltip_text = self._format_evaluation_tooltip(piece_info, board, square)
                # Convert widget position to global screen position
                global_pos = self.mapToGlobal(event.pos())
                # Use a very large timeout so tooltip stays visible until mouse moves away
                QToolTip.showText(global_pos, tooltip_text, self, QRect(), 999999)
            else:
                QToolTip.hideText()
        except Exception as e:
            # Log error for debugging
            logging_service = LoggingService.get_instance()
            logging_service.error(f"Error showing tooltip: {e}", exc_info=e)
    
    def mousePressEvent(self, event: QMouseEvent) -> None:
        """Handle mouse press events for text annotation editing.
        
        Args:
            event: Mouse event.
        """
        if self._flip_animating:
            event.accept()
            return

        if (
            event.button() == Qt.MouseButton.LeftButton
            and self._turn_indicator_hit(event.pos())
            and not self._widget_layout_locked
        ):
            self._arm_chrome_drag("turn_indicator", event.pos())
            event.accept()
            return

        if event.button() == Qt.MouseButton.LeftButton and not self._chrome_press_on_widget(event.pos()):
            self._cancel_chrome_drag_arm()

        # Cancel any pending single-click timer
        if self._single_click_timer:
            self._single_click_timer.stop()
            self._single_click_timer = None
            self._pending_click_pos = None
            self._pending_click_annotation_id = None
        
        # Check for text annotation editing
        if (event.button() == Qt.MouseButton.LeftButton and 
            self._hovered_text_id and self._annotation_model and self._game_model and
            self._annotation_controller):
            
            if not self._cached_dimensions:
                self._calculate_board_dimensions()
            
            start_x, start_y = self._cached_dimensions['start_x'], self._cached_dimensions['start_y']
            annotations = self._annotations_for_active_path()
            
            for annotation in annotations:
                if (annotation.annotation_id == self._hovered_text_id and 
                    annotation.annotation_type == AnnotationType.TEXT):
                    # Determine edit mode
                    hit = self._hit_test_text_annotation(event.pos(), annotation, start_x, start_y)
                    if hit:  # If hitting text or handle
                        # Store pending click info for delayed handling
                        self._pending_click_pos = event.pos()
                        self._pending_click_annotation_id = annotation.annotation_id
                        
                        # Start timer to delay single-click handling (wait for possible double-click)
                        self._single_click_timer = QTimer()
                        self._single_click_timer.setSingleShot(True)
                        self._single_click_timer.timeout.connect(self._handle_single_click)
                        self._single_click_timer.start(250)  # Qt's default double-click interval
                        return
        
        # Call parent for normal handling
        super().mousePressEvent(event)

    def contextMenuEvent(self, event: QContextMenuEvent) -> None:
        """Right-click context menu: mirror the main Board menu options."""
        if self._game_tags_context_hit(event.pos()):
            self._show_game_tags_context_menu(event.globalPos())
            event.accept()
            return
        try:
            from app.views.menus.board_context_menu import build_board_context_menu
        except Exception:
            return

        # Use active window as the menu source (it owns the QActions).
        mw = QApplication.activeWindow()
        if mw is None:
            return

        try:
            menu = build_board_context_menu(mw, parent=self)
            menu.exec(event.globalPos())
        except Exception:
            return
    
    def _handle_single_click(self) -> None:
        """Handle single-click on text annotation (after timer delay)."""
        if not (self._pending_click_pos and self._pending_click_annotation_id and 
                self._annotation_model and self._game_model and self._annotation_controller):
            return
        
        if not self._cached_dimensions:
            self._calculate_board_dimensions()
        
        start_x, start_y = self._cached_dimensions['start_x'], self._cached_dimensions['start_y']
        annotations = self._annotations_for_active_path()
        
        for annotation in annotations:
            if (annotation.annotation_id == self._pending_click_annotation_id and 
                annotation.annotation_type == AnnotationType.TEXT):
                # Determine edit mode
                hit = self._hit_test_text_annotation(self._pending_click_pos, annotation, start_x, start_y)
                if hit == "resize":
                    self._edit_mode = "resize"
                elif hit == "rotate":
                    self._edit_mode = "rotate"
                elif hit == "text":
                    self._edit_mode = "move"
                else:
                    # Not a valid hit, clear state
                    self._pending_click_pos = None
                    self._pending_click_annotation_id = None
                    return
                
                self._editing_text_id = annotation.annotation_id
                self._edit_start_pos = self._pending_click_pos
                # text_size is stored as ratio of square_size
                default_text_size_ratio = 0.15  # 15% of square_size as default
                text_size_ratio = annotation.text_size if annotation.text_size is not None else default_text_size_ratio
                # If old absolute size (>= 1.0), convert to ratio (assuming square_size was ~80px)
                if text_size_ratio >= 1.0:
                    text_size_ratio = text_size_ratio / 80.0  # Convert old absolute to ratio
                self._edit_start_params = {
                    'text_x': annotation.text_x or 0.5,
                    'text_y': annotation.text_y or 0.5,
                    'text_size': text_size_ratio,
                    'text_rotation': annotation.text_rotation or 0.0
                }
                
                # Clear pending state
                self._pending_click_pos = None
                self._pending_click_annotation_id = None
                return
    
    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        """Handle mouse release events to end text annotation editing.
        
        Args:
            event: Mouse event.
        """
        if event.button() == Qt.MouseButton.LeftButton and (
            self._chrome_dragging or self._chrome_drag_widget_id
        ):
            if self._chrome_dragging:
                self._finish_chrome_drag(commit=True)
            else:
                self._cancel_chrome_drag_arm()
            event.accept()
            return

        # End text editing if active
        if (event.button() == Qt.MouseButton.LeftButton and self._editing_text_id):
            # End editing
            self._editing_text_id = None
            self._edit_mode = None
            self._edit_start_pos = None
            self._edit_start_params = None
            self._hovered_text_id = None  # Clear hover state
            self.update()
            return  # Don't process further
        
        # Call parent for normal handling
        super().mouseReleaseEvent(event)
    
    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:
        """Handle double-click to edit text annotation content.
        
        Args:
            event: Mouse event.
        """
        # Cancel any pending single-click timer
        if self._single_click_timer:
            self._single_click_timer.stop()
            self._single_click_timer = None
            self._pending_click_pos = None
            self._pending_click_annotation_id = None
        
        # Only handle double-click if we're not currently editing (moving/resizing/rotating)
        if (event.button() == Qt.MouseButton.LeftButton and 
            not self._editing_text_id and
            self._hovered_text_id and self._annotation_model and self._game_model and
            self._annotation_controller):
            
            if not self._cached_dimensions:
                self._calculate_board_dimensions()
            
            start_x, start_y = self._cached_dimensions['start_x'], self._cached_dimensions['start_y']
            annotations = self._annotations_for_active_path()
            
            for annotation in annotations:
                if (annotation.annotation_id == self._hovered_text_id and 
                    annotation.annotation_type == AnnotationType.TEXT):
                    # Verify we're actually hitting the text (not a handle)
                    hit = self._hit_test_text_annotation(event.pos(), annotation, start_x, start_y)
                    if hit == "text":  # Only open dialog if clicking on text body, not handles
                        # Open text input dialog to edit text content
                        from app.views.dialogs.input_dialog import InputDialog
                        text, ok = InputDialog.get_text(
                            self.config,
                            "Edit Text Annotation",
                            "Enter text:",
                            annotation.text or "",
                            self
                        )
                        
                        if ok and text and text != annotation.text:
                            # Update text content via controller
                            self._annotation_controller.update_text_annotation(
                                annotation.annotation_id,
                                text=text
                            )
                        return
        
        # Call parent for normal handling
        super().mouseDoubleClickEvent(event)
    
    def _handle_text_edit_drag(self, current_pos: QPoint) -> None:
        """Handle dragging during text annotation editing.
        
        Args:
            current_pos: Current mouse position.
        """
        if not (self._editing_text_id and self._edit_mode and self._edit_start_pos and 
                self._edit_start_params and self._annotation_model and self._game_model):
            return
        
        if not self._cached_dimensions:
            self._calculate_board_dimensions()
        
        start_x, start_y = self._cached_dimensions['start_x'], self._cached_dimensions['start_y']
        annotations = self._annotations_for_active_path()
        
        for annotation in annotations:
            if (annotation.annotation_id == self._editing_text_id and 
                annotation.annotation_type == AnnotationType.TEXT and annotation.square):
                
                sq = chess.parse_square(annotation.square)
                square_x, square_y = self._get_square_top_left(sq, start_x, start_y)
                
                # Account for board flip when calculating positions
                is_flipped = False
                if self._board_model:
                    is_flipped = self._board_model.is_flipped
                
                # Get stored text position (in logical coordinates)
                stored_text_x = self._edit_start_params['text_x']
                stored_text_y = self._edit_start_params['text_y']
                
                # Convert to visual coordinates for calculations
                if is_flipped:
                    visual_text_x = 1.0 - stored_text_x
                    visual_text_y = 1.0 - stored_text_y
                else:
                    visual_text_x = stored_text_x
                    visual_text_y = stored_text_y
                
                if self._edit_mode == "move":
                    # Move text - calculate absolute position on board
                    delta_x = current_pos.x() - self._edit_start_pos.x()
                    delta_y = current_pos.y() - self._edit_start_pos.y()
                    
                    # Get original absolute position (using visual coordinates)
                    original_abs_x = square_x + visual_text_x * self.square_size
                    original_abs_y = square_y + visual_text_y * self.square_size
                    
                    # Calculate new absolute position
                    new_abs_x = original_abs_x + delta_x
                    new_abs_y = original_abs_y + delta_y
                    
                    # Convert back to relative position (can be outside the square)
                    new_visual_text_x = (new_abs_x - square_x) / self.square_size
                    new_visual_text_y = (new_abs_y - square_y) / self.square_size
                    
                    # Convert back to logical coordinates for storage
                    if is_flipped:
                        new_text_x = 1.0 - new_visual_text_x
                        new_text_y = 1.0 - new_visual_text_y
                    else:
                        new_text_x = new_visual_text_x
                        new_text_y = new_visual_text_y
                    
                    # Allow movement anywhere on the board (no clamping)
                    self._annotation_controller.update_text_annotation(
                        annotation.annotation_id,
                        text_x=new_text_x,
                        text_y=new_text_y
                    )
                
                elif self._edit_mode == "resize":
                    # Resize text
                    import math
                    start_text_x = square_x + visual_text_x * self.square_size
                    start_text_y = square_y + visual_text_y * self.square_size
                    
                    # Get text metrics to calculate handle position
                    # IMPORTANT: Apply size multiplier to match how text is drawn
                    default_text_size_ratio = 0.15
                    text_size_ratio = self._edit_start_params['text_size']
                    size_multiplier = annotation.size if annotation.size is not None else 1.0
                    # Apply size multiplier to match drawing code
                    text_size_ratio = text_size_ratio * size_multiplier
                    absolute_text_size = max(8, int(text_size_ratio * self.square_size))
                    font = self._get_text_annotation_font(absolute_text_size)
                    metrics = QFontMetrics(font)
                    text = annotation.text or ""
                    text_rect = metrics.boundingRect(text)
                    text_half_width = text_rect.width() / 2
                    text_half_height = text_rect.height() / 2
                    
                    # Calculate resize handle position (at 60% of text dimensions from center)
                    resize_offset_factor = 0.6
                    resize_handle_offset_x = text_half_width * resize_offset_factor
                    resize_handle_offset_y = -text_half_height * resize_offset_factor
                    
                    # Handle rotation if present
                    rotation = self._edit_start_params.get('text_rotation', 0.0)
                    if rotation != 0:
                        rad = math.radians(rotation)
                        cos_r = math.cos(rad)
                        sin_r = math.sin(rad)
                        # Rotate handle offset to world space
                        handle_world_x = resize_handle_offset_x * cos_r - resize_handle_offset_y * sin_r
                        handle_world_y = resize_handle_offset_x * sin_r + resize_handle_offset_y * cos_r
                    else:
                        handle_world_x = resize_handle_offset_x
                        handle_world_y = resize_handle_offset_y
                    
                    # Calculate resize handle position in world coordinates
                    start_handle_x = start_text_x + handle_world_x
                    start_handle_y = start_text_y + handle_world_y
                    
                    # Calculate distance from resize handle position to mouse
                    # Use handle position as reference for more intuitive scaling
                    start_dist = math.sqrt(
                        (self._edit_start_pos.x() - start_handle_x) ** 2 +
                        (self._edit_start_pos.y() - start_handle_y) ** 2
                    )
                    current_dist = math.sqrt(
                        (current_pos.x() - start_handle_x) ** 2 +
                        (current_pos.y() - start_handle_y) ** 2
                    )
                    
                    # Scale size proportionally
                    # text_size is stored as ratio of square_size
                    # Add minimum distance to start_dist to prevent sudden jumps and ensure smooth scaling
                    # Don't clamp current_dist to allow scaling down from maximum
                    min_dist = max(15.0, text_half_width * 0.3)  # At least 30% of text half-width or 15px
                    start_dist = max(start_dist, min_dist)
                    # Allow current_dist to be smaller than min_dist to enable scaling down
                    current_dist = max(current_dist, 1.0)  # Only prevent division by zero, allow smaller values
                    
                    scale = current_dist / start_dist if start_dist > 0 else 1.0
                    start_size_ratio = self._edit_start_params['text_size']
                    new_size_ratio = start_size_ratio * scale
                    # Clamp to reasonable range (0.05 to 0.5 of square_size)
                    new_size_ratio = max(0.05, min(0.5, new_size_ratio))
                    
                    self._annotation_controller.update_text_annotation(
                        annotation.annotation_id,
                        text_size=new_size_ratio
                    )
                
                elif self._edit_mode == "rotate":
                    # Rotate text
                    import math
                    text_x = square_x + self._edit_start_params['text_x'] * self.square_size
                    text_y = square_y + self._edit_start_params['text_y'] * self.square_size
                    
                    # Calculate angle from text center to mouse
                    start_angle = math.degrees(math.atan2(
                        self._edit_start_pos.y() - text_y,
                        self._edit_start_pos.x() - text_x
                    ))
                    current_angle = math.degrees(math.atan2(
                        current_pos.y() - text_y,
                        current_pos.x() - text_x
                    ))
                    
                    delta_angle = current_angle - start_angle
                    new_rotation = (self._edit_start_params['text_rotation'] + delta_angle) % 360
                    
                    self._annotation_controller.update_text_annotation(
                        annotation.annotation_id,
                        text_rotation=new_rotation
                    )
                
                break
    
    def leaveEvent(self, event) -> None:
        """Handle mouse leave events to hide tooltip.
        
        Args:
            event: Leave event.
        """
        QToolTip.hideText()
        super().leaveEvent(event)


class _ChromeDropOverlay(QWidget):
    """Transparent overlay that paints chrome drag-and-drop targets."""

    def __init__(self, board: ChessBoardWidget) -> None:
        super().__init__(board)
        self._board = board
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        if not painter.isActive():
            return
        self._board._paint_chrome_drop_indicator(painter)


class _ChromeDragHint(QWidget):
    """Small drag hint that stays off the 3D OpenGL surface except for the label."""

    def __init__(self, board: ChessBoardWidget, kind: str) -> None:
        super().__init__(board)
        self._board = board
        self._kind = kind
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
        self.hide()

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        if not painter.isActive():
            return
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        board = self._board
        red, green, blue = board._drop_outline_color
        if self._kind == "preview":
            painter.setPen(
                QPen(
                    QColor(red, green, blue, board._drop_outline_border_alpha),
                    board._drop_outline_border_width,
                    Qt.PenStyle.DashLine,
                )
            )
            painter.setBrush(QBrush(QColor(red, green, blue, board._drop_outline_fill_alpha)))
            painter.drawRoundedRect(
                QRectF(self.rect()).adjusted(1, 1, -1, -1),
                board._drop_outline_radius,
                board._drop_outline_radius,
            )
            return
        if self._kind == "source":
            painter.fillRect(self.rect(), QColor(0, 0, 0, board._drop_source_dim_alpha))
            return
        widget_id = board._chrome_drag_widget_id
        if not widget_id:
            return
        label = WIDGET_LABELS.get(widget_id, widget_id)
        painter.setPen(
            QPen(QColor(red, green, blue, board._drop_label_border_alpha), board._drop_label_border_width)
        )
        label_bg = board._drop_label_background
        painter.setBrush(QBrush(QColor(label_bg[0], label_bg[1], label_bg[2], 255)))
        painter.drawRoundedRect(QRectF(self.rect()).adjusted(1, 1, -1, -1), board._drop_label_radius, board._drop_label_radius)
        text = board._drop_label_text_color
        painter.setPen(QPen(QColor(text[0], text[1], text[2])))
        painter.drawText(self.rect(), int(Qt.AlignmentFlag.AlignCenter), label)

