"""Player Statistics view for detail panel."""

from datetime import date

from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QScrollArea, QFrame,
    QGridLayout, QSizePolicy, QComboBox, QPushButton, QApplication,
    QGraphicsOpacityEffect, QMenu, QTreeWidget, QTreeWidgetItem, QToolButton,
    QSlider,
    QCheckBox,
)
from PyQt6.QtCore import (
    Qt,
    QEvent,
    QPropertyAnimation,
    QEasingCurve,
    QParallelAnimationGroup,
    QAbstractAnimation,
    QTimer,
    QSize,
    QPoint,
)
from PyQt6.QtGui import (
    QColor,
    QFont,
    QFontMetrics,
    QContextMenuEvent,
    QAction,
)
from app.controllers.regex_editor_controller import RegexEditorController
from app.services.database_search_service import DatabaseSearchService
from app.utils.themed_icon import (
    themed_icon_from_svg,
    SVG_REGEX,
    SVG_ZOOM_IN,
    SVG_ZOOM_OUT,
    SVG_MENU_INFO,
)
from app.services.opening_encyclopedia_service import OpeningEncyclopediaService
from app.views.dialogs.opening_encyclopedia_dialog import OpeningEncyclopediaDialog
from app.views.widgets.caret_hover_tips import CaretHoverTips
from app.views.dialogs.regex_editor_dialog import edit_regex
from app.views.style.line_edit import generate_line_edit_stylesheet
from app.views.widgets.regex_syntax import RegexPatternLine, regex_token_colors
from app.views.detail_summary_view import PieChartWidget
from typing import Callable, Dict, Any, Optional, List, Tuple, TYPE_CHECKING
from app.models.database_model import DatabaseModel

from app.models.game_model import GameModel
from app.controllers.game_controller import GameController
from app.utils.font_utils import resolve_font_family, scale_font_size
from app.services.player_stats_service import merged_player_stats_time_series_chart_cfg
from app.views.widgets.hover_detail_popup import HoverDetailTip

from app.views.widgets.kpi_explain_popup import (
    HoverableKpiValueLabel,
    KpiExplainPopup,
    build_kpi_tip,
)

if TYPE_CHECKING:
    from app.controllers.player_stats_controller import PlayerStatsController
    from app.views.widgets.accuracy_distribution_chart_widget import (
        AccuracyDistributionChartWidget,
    )
    from app.views.widgets.player_activity_heatmap_widget import PlayerActivityHeatmapWidget
    from app.views.menus.player_stats_accuracy_distribution_menu import (
        PlayerStatsAccuracyDistributionMenuController,
    )
    from app.views.menus.player_stats_activity_heatmap_menu import (
        PlayerStatsActivityHeatmapMenuController,
    )
    from app.views.menus.player_stats_time_series_menu import PlayerStatsTimeSeriesMenuController
    from app.controllers.database_controller import DatabaseController
    from app.services.player_stats_service import AggregatedPlayerStats
    from app.services.error_pattern_service import ErrorPattern

from app.views.widgets.player_stats_accuracy_over_time_chart_widget import (
    AccuracyOverTimeChartWidget,
)
from app.views.widgets.player_stats_accuracy_vs_progress_chart_widget import (
    AccuracyVsProgressChartWidget,
)
from app.views.widgets.player_stats_move_quality_over_time_chart_widget import (
    MoveQualityOverTimeChartWidget,
)
from app.views.widgets.player_stats_openings_link import _OpeningGamesLink
from app.views.widgets.player_stats_phase_bar_chart_widget import PhaseBarChartWidget
from app.views.widgets.player_stats_time_pressure_chart_widget import TimePressureChartWidget
from app.views.widgets.player_stats_tree_widgets import (
    EndgameTreeItem,
    NoWheelSlider,
    NoWheelTreeWidget,
    OpeningTreeItem,
)
from app.views.widgets.player_stats_view_helpers import (
    _configure_player_stats_trend_subcaption_label,
    _player_stats_section_title_label,
    _qcolor_from_rgb,
)

# Section id -> menu label (Player Stats menu). Order is the default display order.
PLAYER_STATS_MENU_SECTIONS: List[Tuple[str, str]] = [
    ("overview", "Overview"),
    ("activity_heatmap", "Activity heatmap"),
    ("accuracy_distribution", "Accuracy distribution"),
    ("move_accuracy", "Move accuracy"),
    ("performance_by_phase", "Performance by phase"),
    ("accuracy_vs_progress", "Avg. accuracy over game duration"),
    ("clock_habits", "Clock habits"),
    ("time_pressure", "Accuracy under time pressure"),
    ("accuracy_vs_clock", "Accuracy over remaining clock"),
    ("accuracy_progression", "Accuracy progression"),
    ("move_quality_progression", "Move quality progression"),
    ("acpl_phase_progression", "ACPL progression by phase"),
    ("openings", "Openings"),
    ("opening_tree", "Opening tree"),
    ("endgame_tree", "Endgame tree"),
    ("games_by_performance", "Games by performance"),
    ("significant_moves", "Significant moves"),
    ("repeated_position_errors", "Repeated position errors"),
    ("error_patterns", "Error patterns"),
]

# TEMPORARY: horizontal scrollbar / min-width diagnosis. Set False to silence stderr output.
_DEBUG_PLAYER_STATS_HORIZONTAL_SCROLL = False


class DetailPlayerStatsView(QWidget):
    """Player statistics view displaying aggregated player performance."""
    
    def __init__(self, config: Dict[str, Any],
                 database_controller: Optional["DatabaseController"] = None,
                 game_model: Optional[GameModel] = None,
                 game_controller: Optional[GameController] = None,
                 stats_controller: Optional["PlayerStatsController"] = None,
                 database_panel = None) -> None:
        """Initialize the player stats view.
        
        Args:
            config: Configuration dictionary.
            database_controller: Optional DatabaseController for accessing databases.
            game_model: Optional GameModel instance to observe.
            game_controller: Optional GameController for navigation.
            stats_controller: Optional PlayerStatsController for providing statistics data.
            database_panel: Optional DatabasePanel instance for highlighting games.
        """
        super().__init__()
        self.config = config
        self._database_controller = database_controller
        self._game_model: Optional[GameModel] = None
        self._game_controller = game_controller
        self._stats_controller: Optional["PlayerStatsController"] = None
        self._database_panel = database_panel  # For highlighting games in database panel
        self._on_open_pattern_games_in_search_results: Optional[Callable[["ErrorPattern"], None]] = None
        self._on_open_activity_heatmap_day_in_search_results: Optional[Callable[[int], None]] = None
        self._on_open_best_games_in_search_results: Optional[Callable[[], None]] = None
        self._on_open_worst_games_in_search_results: Optional[Callable[[], None]] = None
        self._on_open_brilliant_moves_in_search_results: Optional[Callable[[], None]] = None
        self._on_open_misses_in_search_results: Optional[Callable[[], None]] = None
        self._on_open_blunders_in_search_results: Optional[Callable[[], None]] = None
        self._on_open_pressure_blunders_in_search_results: Optional[Callable[[], None]] = None

        self.current_stats: Optional["AggregatedPlayerStats"] = None
        self.current_patterns: List["ErrorPattern"] = []
        self.current_repeated_position_patterns: List["ErrorPattern"] = []
        
        # Get player stats config
        ui_config = self.config.get('ui', {})
        panel_config = ui_config.get('panels', {}).get('detail', {})
        self.player_stats_config = panel_config.get('player_stats', {})
        self.placeholder_text_no_player = self.player_stats_config.get(
            'placeholder_text_no_player',
            'Select a player to view statistics'
        )
        self.placeholder_text_no_analyzed = self.player_stats_config.get(
            'placeholder_text_no_analyzed',
            'No analyzed games found for this player'
        )
        self.placeholder_text_no_source = self.player_stats_config.get(
            'placeholder_text_no_source',
            'Select a data source above to view player statistics.'
        )
        self.placeholder_text_all_sections_hidden = self.player_stats_config.get(
            'placeholder_text_all_sections_hidden',
            'All player statistics sections are hidden. Use the Player Stats menu to show them again.',
        )
        self.placeholder_text_calculating_stats = self.player_stats_config.get(
            'placeholder_text_calculating_stats',
            'Calculating statistics…',
        )
        self.placeholder_text_bulk_analysis_stats_disabled = self.player_stats_config.get(
            'placeholder_text_bulk_analysis_stats_disabled',
            'Disabled during bulk analysis.',
        )
        self._bulk_analysis_blocks_stats_ui = False
        self._stats_recalculation_ui_pending = False
        self._regex_validation_error = ""

        self._player_stats_section_wrappers: Dict[str, QWidget] = {}
        # Body-only sections add a separate QSpacerItem for bottom spacing; keep a handle so
        # we can collapse that space when the section is hidden (otherwise large gaps remain).
        self._player_stats_section_spacers: Dict[str, Tuple[Any, int]] = {}
        self._bottom_stretch_item: Optional[Any] = None
        self._section_visibility_prefs: Dict[str, bool] = {}
        self._player_stats_menu_actions: Optional[Dict[str, Any]] = None
        self._player_stats_visibility_hint_label: Optional[QLabel] = None
        self._section_visibility_hint_static_text: str = ""
        self._reload_player_stats_section_visibility_prefs()

        self._setup_ui()
        
        # Always create player selection section immediately (not just when stats are available)
        self._create_player_selection_section()
        
        # Initially show placeholder message (but keep player selection visible)
        # Default to "None" source, so show "no source" placeholder
        self._set_disabled_placeholder_visible(True, self.placeholder_text_no_source)
        
        # Connect to models/controllers if provided
        if game_model:
            self.set_game_model(game_model)
        
        if stats_controller:
            self.set_stats_controller(stats_controller)
        
        # Responsive width handling
        self._move_accuracy_widget: Optional[QWidget] = None
        self._pie_chart_widget: Optional[QWidget] = None
        self._move_classification_legend_widget: Optional[QWidget] = None
        self._move_classification_opacity_effect: Optional[QGraphicsOpacityEffect] = None
        self._move_classification_animation: Optional[QParallelAnimationGroup] = None
        self._move_classification_width_animation: Optional[QPropertyAnimation] = None
        self._move_classification_visible: bool = True
        self._move_classification_visibility_pending: bool = False
        self._move_classification_full_width: int = 0
        
        # Error patterns responsive handling
        self._error_patterns_widget: Optional[QWidget] = None
        self._error_pattern_items: List[Dict[str, Any]] = []  # List of {item, button, desc_label, full_text}
        self._repeated_position_errors_widget: Optional[QWidget] = None
        self._repeated_position_error_items: List[Dict[str, Any]] = []
        self._error_pattern_coverage_slider: Optional[QSlider] = None
        self._error_pattern_coverage_value_label: Optional[QLabel] = None
        self._error_pattern_empty_label: Optional[QLabel] = None
        self._error_pattern_cutoff_applying: bool = False
        self._error_pattern_cutoff_pending: Optional[float] = None
        self._error_pattern_cutoff_debounce_ms: int = 150
        self._error_pattern_cutoff_debounce_timer = QTimer(self)
        self._error_pattern_cutoff_debounce_timer.setSingleShot(True)
        self._error_pattern_cutoff_debounce_timer.timeout.connect(
            self._on_error_pattern_coverage_debounce_timeout
        )
        # Top games responsive handling (shares behavior with error patterns buttons)
        self._top_games_widget: Optional[QWidget] = None
        self._top_games_items: List[Dict[str, Any]] = []  # List of {button}
        
        # Openings responsive handling
        self._openings_widget: Optional[QWidget] = None
        # List of per-opening row dicts:
        # {eco_label, name_label, games_label, cpl_label (optional), full_name}
        self._openings_items: List[Dict[str, Any]] = []
        self._openings_grids: List[QGridLayout] = []
        self._openings_eco_col_min: int = 150
        self._openings_name_col_min: int = 100
        self._opening_tree_widget: Optional[QTreeWidget] = None
        self._opening_tree_header_compact: str = "Move / Opening"
        self._opening_tree_header_with_hint: str = "Move / Opening (double-click row to open games)"
        self._endgame_tree_header_compact: str = "Endgame type"
        self._endgame_tree_header_with_hint: str = "Endgame type (double-click row to open games)"
        self._opening_tree_current_height: int = 0
        self._opening_tree_min_height: int = 0
        self._opening_tree_max_height: int = 0
        self._opening_tree_height_step: int = 0
        self._opening_tree_decrease_button: Optional[QToolButton] = None
        self._opening_tree_increase_button: Optional[QToolButton] = None
        self._endgame_tree_widget: Optional[QTreeWidget] = None
        self._endgame_tree_current_height: int = 0
        self._endgame_tree_min_height: int = 0
        self._endgame_tree_max_height: int = 0
        self._endgame_tree_height_step: int = 0
        self._endgame_tree_decrease_button: Optional[QToolButton] = None
        self._endgame_tree_increase_button: Optional[QToolButton] = None
        
        # Get responsive config
        responsive_config = self.player_stats_config.get('responsive', {})
        self.move_classification_collapse_threshold = responsive_config.get('move_classification_collapse_threshold', 500)
        self.error_patterns_collapse_threshold = responsive_config.get('error_patterns_collapse_threshold', 300)
        self.openings_collapse_threshold = responsive_config.get('openings_collapse_threshold', 350)
        self.animation_duration = responsive_config.get('animation_duration_ms', 200)
        # Debounce resize-driven visibility updates to avoid stack overflow (0xc00000fd) when
        # many resizes occur (e.g. during bulk analysis + stats refresh)
        self._resize_debounce_timer = QTimer(self)
        self._resize_debounce_timer.setSingleShot(True)
        self._resize_debounce_timer.timeout.connect(self._on_resize_debounce_timeout)
        self._resize_debounce_ms = 80
        self._updating_visibility = False  # Re-entrancy guard for visibility updates
        self._building_content = False  # True while building stats content (skip resize-driven updates)
        self._pending_stats_content_rebuild = False  # Coalesce rebuilds if re-entered via processEvents while building
        self._ps_ts_context_menu_controller: Optional["PlayerStatsTimeSeriesMenuController"] = None
        self._ps_ah_context_menu_controller: Optional["PlayerStatsActivityHeatmapMenuController"] = None
        self._activity_heatmap_widget: Optional["PlayerActivityHeatmapWidget"] = None
        self._activity_heatmap_subcaption_label: Optional[QLabel] = None
        self._accuracy_distribution_widget: Optional["AccuracyDistributionChartWidget"] = None
        self._ps_ad_context_menu_controller: Optional["PlayerStatsAccuracyDistributionMenuController"] = None

        # Event filter will be installed on scroll_area in _setup_ui

    def _on_player_stats_time_series_settings_changed(self) -> None:
        if not self.current_stats or self._stats_controller is None:
            return
        self._stats_controller.apply_current_time_series_binning()
        if self._ps_ts_context_menu_controller is not None:
            self._ps_ts_context_menu_controller.sync_from_settings()
        QTimer.singleShot(0, self._deferred_build_stats_content)

    def _on_player_stats_activity_heatmap_settings_changed(self) -> None:
        if self._ps_ah_context_menu_controller is not None:
            self._ps_ah_context_menu_controller.sync_from_settings()
        if self._activity_heatmap_widget is not None:
            self._activity_heatmap_widget.refresh_from_settings()
            lbl = self._activity_heatmap_subcaption_label
            if lbl is not None:
                cap = self._activity_heatmap_widget.subcaption_text()
                if not cap:
                    cap = (
                        "No games with usable dates for this view. "
                        "Include partial PGN dates (stand-ins) in settings, or add full Date tags."
                    )
                lbl.setText(cap)
        else:
            QTimer.singleShot(0, self._deferred_build_stats_content)

    def _on_activity_heatmap_day_double_clicked(self, day_ordinal: int) -> None:
        if self._on_open_activity_heatmap_day_in_search_results:
            self._on_open_activity_heatmap_day_in_search_results(day_ordinal)

    def _on_player_stats_accuracy_distribution_settings_changed(self) -> None:
        if self._ps_ad_context_menu_controller is not None:
            self._ps_ad_context_menu_controller.sync_from_settings()
        if self._accuracy_distribution_widget is not None:
            self._accuracy_distribution_widget.refresh_from_settings()
        else:
            QTimer.singleShot(0, self._deferred_build_stats_content)

    def _on_player_stats_error_patterns_settings_changed(self) -> None:
        if not self._error_patterns_widget:
            return
        self._cancel_error_pattern_coverage_debounce()
        cutoff = self._error_pattern_coverage_cutoff()
        slider = getattr(self, "_error_pattern_coverage_slider", None)
        if slider is not None:
            rounded = int(round(cutoff))
            if slider.value() != rounded:
                self._error_pattern_cutoff_applying = True
                try:
                    slider.setValue(rounded)
                finally:
                    self._error_pattern_cutoff_applying = False
        self._apply_error_pattern_coverage_filter(cutoff)

    def _error_pattern_coverage_cutoff(self) -> float:
        from app.services.error_pattern_service import (
            clamp_coverage_cutoff,
            coverage_cutoff_range,
        )

        min_pct, max_pct, default = coverage_cutoff_range(self.config)
        raw = default
        if self._stats_controller is not None:
            try:
                raw = self._stats_controller.get_player_stats_error_patterns().get(
                    "coverage_cutoff", default
                )
            except Exception:
                raw = default
        return clamp_coverage_cutoff(
            raw, min_pct=min_pct, max_pct=max_pct, default=default
        )

    def _visible_error_patterns(self) -> List["ErrorPattern"]:
        from app.services.error_pattern_service import filter_patterns_by_coverage

        return filter_patterns_by_coverage(
            self.current_patterns, self._error_pattern_coverage_cutoff()
        )

    def cleanup(self) -> None:
        """Clean up resources when view is being destroyed."""
        # Controller handles worker cleanup
        pass
    
    def _setup_ui(self) -> None:
        """Setup the player stats UI."""
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        
        # Get layout config
        ui_config = self.config.get('ui', {})
        panel_config = ui_config.get('panels', {}).get('detail', {})
        player_stats_config = panel_config.get('player_stats', {})
        layout_config = player_stats_config.get('layout', {})
        margins = layout_config.get('margins', [10, 10, 10, 10])
        spacing = layout_config.get('spacing', 15)
        
        # Scrollable content area
        self.scroll_area = QScrollArea()
        self.scroll_area.setWidgetResizable(True)
        self.scroll_area.setFrameShape(QFrame.Shape.NoFrame)
        # NOTE: On macOS, applying a new stylesheet during theme switching can reset the
        # scroll-area alignment briefly; we re-assert it again after styling below.
        self.scroll_area.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        
        # Get background color for scroll area - use pane_background from tabs config
        tabs_config = panel_config.get('tabs', {})
        pane_bg = tabs_config.get('pane_background', [40, 40, 45])
        # Apply scrollbar styling using StyleManager
        from app.views.style import StyleManager
        # Get border color offset from config
        scroll_area_config = player_stats_config.get('scroll_area', {})
        border_color_offset = scroll_area_config.get('border_color_offset', 20)
        border_color = [min(255, pane_bg[0] + border_color_offset), min(255, pane_bg[1] + border_color_offset), min(255, pane_bg[2] + border_color_offset)]
        StyleManager.style_scroll_area(
            self.scroll_area,
            self.config,
            pane_bg,
            border_color,
            0  # No border radius
        )
        # Re-assert alignment after styling (macOS can reset it on repolish).
        try:
            self.scroll_area.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        except Exception:
            pass
        
        # Content widget
        self.content_widget = QWidget()
        # Set minimum width to 0 to allow proper shrinking
        self.content_widget.setMinimumWidth(0)
        # Important: keep the widget vertically expanding so that when only the selection header is
        # present (e.g. during recalculation), the content stays anchored at the top of the viewport
        # instead of the whole widget being vertically centered (observed on macOS).
        self.content_widget.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.content_layout = QVBoxLayout(self.content_widget)
        self.content_layout.setContentsMargins(margins[0], margins[1], margins[2], margins[3])
        self.content_layout.setSpacing(spacing)
        try:
            self.content_layout.setAlignment(Qt.AlignmentFlag.AlignTop)
        except Exception:
            pass
        self._ensure_bottom_stretch()
        
        self.scroll_area.setWidget(self.content_widget)
        layout.addWidget(self.scroll_area)
        self._kpi_explain_popup: Optional[KpiExplainPopup] = None
        self._time_pressure_chart: Optional[TimePressureChartWidget] = None
        self.scroll_area.verticalScrollBar().valueChanged.connect(self._hide_hover_popups)
        self.scroll_area.horizontalScrollBar().valueChanged.connect(self._hide_hover_popups)
        
        # Install event filter on scroll area to monitor width changes
        self.scroll_area.installEventFilter(self)
        
        # Disabled state placeholder (matches summary view style)
        # This will be shown when no player is selected, inside the content layout
        placeholder_config = player_stats_config.get('placeholder', {})
        placeholder_text_color = placeholder_config.get('text_color', [150, 150, 150])
        placeholder_font_size = int(scale_font_size(placeholder_config.get('font_size', 14)))
        placeholder_padding = placeholder_config.get('padding', 20)
        
        self.disabled_placeholder = QLabel(self.placeholder_text_no_player)
        self.disabled_placeholder.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.disabled_placeholder.setWordWrap(True)
        self.disabled_placeholder.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.disabled_placeholder.setStyleSheet(f"""
            QLabel {{
                color: rgb({placeholder_text_color[0]}, {placeholder_text_color[1]}, {placeholder_text_color[2]});
                font-size: {placeholder_font_size}pt;
                padding: {placeholder_padding}px;
            }}
        """)
        self.disabled_placeholder.hide()
        # Don't add to main layout - will be added to content_layout after player selection section
    
    def set_game_model(self, game_model: GameModel) -> None:
        """Set the game model to observe."""
        if self._game_model:
            try:
                self._game_model.active_game_changed.disconnect(self._on_active_game_changed)
            except (RuntimeError, TypeError):
                pass
        
        self._game_model = game_model
        if self._game_model:
            self._game_model.active_game_changed.connect(self._on_active_game_changed)
            # Auto-select player from active game if available
            if self._game_model.active_game:
                self._on_active_game_changed(self._game_model.active_game)
    
    def set_stats_controller(self, stats_controller: "PlayerStatsController") -> None:
        """Attach the stats controller supplying data for this view."""
        if self._stats_controller:
            try:
                self._stats_controller.stats_updated.disconnect(self._handle_stats_updated)
                self._stats_controller.stats_unavailable.disconnect(self._handle_stats_unavailable)
                self._stats_controller.stats_recalculation_started.disconnect(
                    self._handle_stats_recalculation_started
                )
                self._stats_controller.bulk_analysis_blocks_stats_recalculation.disconnect(
                    self._handle_bulk_analysis_blocks_stats_changed
                )
                self._stats_controller.players_ready.disconnect(self._on_players_ready)
                self._stats_controller.player_selection_cleared.disconnect(self._on_player_selection_cleared)
                self._stats_controller.source_selection_changed.disconnect(self._on_source_selection_changed)
                self._stats_controller.player_stats_time_series_changed.disconnect(
                    self._on_player_stats_time_series_settings_changed
                )
                self._stats_controller.player_stats_activity_heatmap_changed.disconnect(
                    self._on_player_stats_activity_heatmap_settings_changed
                )
                self._stats_controller.player_stats_accuracy_distribution_changed.disconnect(
                    self._on_player_stats_accuracy_distribution_settings_changed
                )
                self._stats_controller.player_stats_error_patterns_changed.disconnect(
                    self._on_player_stats_error_patterns_settings_changed
                )
            except (RuntimeError, TypeError):
                pass
        
        self._stats_controller = stats_controller
        
        if self._stats_controller:
            # Connect to controller signals
            self._stats_controller.stats_updated.connect(self._handle_stats_updated)
            self._stats_controller.stats_unavailable.connect(self._handle_stats_unavailable)
            self._stats_controller.stats_recalculation_started.connect(self._handle_stats_recalculation_started)
            self._stats_controller.bulk_analysis_blocks_stats_recalculation.connect(
                self._handle_bulk_analysis_blocks_stats_changed
            )
            self._stats_controller.players_ready.connect(self._on_players_ready)
            self._stats_controller.player_selection_cleared.connect(self._on_player_selection_cleared)
            self._stats_controller.source_selection_changed.connect(self._on_source_selection_changed)
            self._stats_controller.player_stats_time_series_changed.connect(
                self._on_player_stats_time_series_settings_changed
            )
            self._stats_controller.player_stats_activity_heatmap_changed.connect(
                self._on_player_stats_activity_heatmap_settings_changed
            )
            self._stats_controller.player_stats_accuracy_distribution_changed.connect(
                self._on_player_stats_accuracy_distribution_settings_changed
            )
            self._stats_controller.player_stats_error_patterns_changed.connect(
                self._on_player_stats_error_patterns_settings_changed
            )
            self._reload_player_stats_section_visibility_prefs()
            
            # Update database controller reference if available
            if not self._database_controller and hasattr(self._stats_controller, '_database_controller'):
                self._database_controller = self._stats_controller._database_controller
            
            # Initialize source selection from controller.
            # The controller often already has this source, so it does not emit
            # source_selection_changed. The combo change still has to unlock Regex.
            source_index = stats_controller.get_source_selection()
            if hasattr(self, 'source_combo'):
                if source_index != self.source_combo.currentIndex():
                    self.source_combo.setCurrentIndex(source_index)
            self._sync_player_regex_enabled()
            
            # Populate player dropdown if selection section already exists and source is not None
            if source_index != 0:
                has_combo_attr = hasattr(self, 'player_combo')
                if has_combo_attr:
                    combo_value = getattr(self, 'player_combo', None)
                    if combo_value is not None:
                        QTimer.singleShot(100, lambda: stats_controller._schedule_dropdown_update())
            if stats_controller.is_bulk_blocking_player_stats():
                self._handle_bulk_analysis_blocks_stats_changed(True)
    
    def _sync_player_stats_activity_label(self) -> None:
        """Small status line under player selection: bulk pause or calculating (no overlay)."""
        lbl = getattr(self, '_player_stats_activity_label', None)
        if lbl is None:
            return
        try:
            src = self.source_combo.currentIndex()
        except RuntimeError:
            return
        if src == 0:
            lbl.hide()
            return
        if self._bulk_analysis_blocks_stats_ui:
            lbl.setText(self.placeholder_text_bulk_analysis_stats_disabled)
            lbl.show()
            return
        if self._stats_recalculation_ui_pending:
            lbl.setText(self.placeholder_text_calculating_stats)
            lbl.show()
            return
        regex_error = getattr(self, "_regex_validation_error", "")
        if regex_error:
            lbl.setText(regex_error)
            lbl.show()
            return
        lbl.hide()

    def _handle_stats_recalculation_started(self) -> None:
        self._regex_validation_error = ""
        self._stats_recalculation_ui_pending = True
        self._sync_player_stats_activity_label()
        # During theme switches the view can briefly show only the header + activity label.
        # Ensure scroll alignment and clamping are applied in that transient state too.
        try:
            QTimer.singleShot(0, self._sync_bottom_stretch)
        except Exception:
            pass

    def _handle_bulk_analysis_blocks_stats_changed(self, blocking: bool) -> None:
        self._bulk_analysis_blocks_stats_ui = bool(blocking)
        if blocking:
            self._stats_recalculation_ui_pending = False
        self._sync_player_stats_activity_label()

    def _on_active_game_changed(self, game) -> None:
        """Handle active game change - auto-select player if available."""
        if not game or self._player_regex_mode():
            return
        
        # Try to auto-select player from active game
        if self._stats_controller and hasattr(self, 'player_combo'):
            # Check if player is in dropdown
            player_name = game.white or game.black
            if player_name:
                # Find and select in combo box
                for i in range(self.player_combo.count()):
                    item_text = self.player_combo.itemText(i)
                    if item_text.startswith(player_name):
                        self.player_combo.setCurrentIndex(i)
                        self._on_player_selected()
                        break
    
    def _handle_stats_updated(self, stats: "AggregatedPlayerStats", 
                              patterns: List["ErrorPattern"],
                              game_summaries: List,
                              repeated_position_patterns: Optional[List["ErrorPattern"]] = None) -> None:
        """Render the stats content when new data is available."""
        self.current_stats = stats
        self.current_patterns = patterns
        self.current_repeated_position_patterns = list(repeated_position_patterns or [])
        self._last_unavailable_reason = ""
        
        self._set_disabled_placeholder_visible(False)
        
        # Defer heavy build to next event-loop tick to avoid deep call stack and stack overflow
        # (0xc00000fd) when updating live during bulk analysis. Signal handler returns immediately.
        QTimer.singleShot(0, self._deferred_build_stats_content)
    
    def _deferred_build_stats_content(self) -> None:
        """Run build on a fresh stack; avoids stack overflow during live updates."""
        if getattr(self, "_building_content", False):
            # A nested event loop (e.g. QApplication.processEvents) can deliver this slot while
            # a build is still running; dropping the second run leaves charts on stale/wrong data.
            self._pending_stats_content_rebuild = True
            return
        self._building_content = True
        try:
            self._build_stats_content()
            self.apply_player_stats_section_visibility_after_build()
            self._sync_player_stats_content_widget_width_to_viewport()
        finally:
            self._building_content = False
        if self._pending_stats_content_rebuild:
            self._pending_stats_content_rebuild = False
            QTimer.singleShot(0, self._deferred_build_stats_content)
        else:
            self._stats_recalculation_ui_pending = False
            self._sync_player_stats_activity_label()
            self._schedule_trend_charts_geometry_refresh()

    def _schedule_trend_charts_geometry_refresh(self) -> None:
        """After a full stats rebuild, nudge layout so time-series charts repaint at final width."""
        sa = getattr(self, "scroll_area", None)
        if sa is None:
            return
        w = sa.widget()
        if w is None:
            return
        try:
            w.updateGeometry()
            w.update()
        except RuntimeError:
            pass
    
    def _handle_stats_unavailable(self, reason: str) -> None:
        """Show appropriate placeholder when stats data is unavailable."""
        if reason == "calculation_cancelled" and not self._stats_recalculation_ui_pending:
            # e.g. player cleared first via player_selection_cleared; avoid clobbering placeholder text.
            self._sync_player_stats_activity_label()
            return

        self._stats_recalculation_ui_pending = False
        self._sync_player_stats_activity_label()
        self.current_stats = None
        self.current_patterns = []
        self.current_repeated_position_patterns = []
        self._last_unavailable_reason = reason or "no_player"
        
        self._clear_content()
        
        placeholder_text = self.placeholder_text_no_player
        if reason == "no_analyzed_games":
            placeholder_text = self.placeholder_text_no_analyzed
        elif reason == "player_not_found":
            placeholder_text = "Player not found in selected database(s)"
        elif reason == "no_database":
            placeholder_text = "No database available"
        elif reason == "calculation_cancelled":
            # Worker was cancelled before a result; keep a neutral message (player/source may already be cleared).
            placeholder_text = self.placeholder_text_no_player
        
        self._set_disabled_placeholder_visible(True, placeholder_text)
    
    def _set_disabled_placeholder_visible(self, visible: bool, text: Optional[str] = None) -> None:
        """Show or hide the disabled placeholder.
        
        Note: This only hides/shows the placeholder label, not the entire content widget.
        The player selection section should always be visible.
        """
        if not hasattr(self, 'disabled_placeholder') or not self.disabled_placeholder:
            return
        
        try:
            if visible:
                if text:
                    self.disabled_placeholder.setText(text)
                # When visible, use Expanding to fill available space
                self.disabled_placeholder.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
                self.disabled_placeholder.show()
            else:
                # When hidden, use Minimum to not reserve space
                self.disabled_placeholder.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Minimum)
                self.disabled_placeholder.hide()
        except RuntimeError:
            pass

    def _reload_player_stats_section_visibility_prefs(self) -> None:
        if self._stats_controller is None:
            self._section_visibility_prefs = {}
            return
        try:
            self._section_visibility_prefs = self._stats_controller.get_player_stats_section_visibility()
        except Exception:
            self._section_visibility_prefs = {}

    def reload_player_stats_section_prefs_from_settings(self) -> None:
        """Reload visibility map from disk (e.g. after app settings load)."""
        self._reload_player_stats_section_visibility_prefs()
        self.apply_player_stats_section_visibility_after_build()
        self._on_player_stats_error_patterns_settings_changed()

    def _player_stats_section_pref_visible(self, section_id: str) -> bool:
        return bool(self._section_visibility_prefs.get(section_id, True))

    def set_player_stats_section_menu_actions(self, actions: Optional[Dict[str, Any]]) -> None:
        """Register menu QAction map (section id -> action) for check-state sync."""
        self._player_stats_menu_actions = actions
        self._sync_player_stats_menu_actions()

    def _sync_player_stats_menu_actions(self) -> None:
        if not self._player_stats_menu_actions:
            return
        for sid, act in self._player_stats_menu_actions.items():
            try:
                act.blockSignals(True)
                act.setChecked(self._player_stats_section_pref_visible(sid))
                act.blockSignals(False)
            except (RuntimeError, TypeError, AttributeError):
                pass

    def set_player_stats_section_visible_from_menu(self, section_id: str, visible: bool) -> None:
        """Menu bar toggle: persist and apply visibility to the current section widget if present."""
        self._section_visibility_prefs[str(section_id)] = bool(visible)
        if self._stats_controller is not None:
            self._stats_controller.set_player_stats_section_visible(str(section_id), bool(visible))
        w = self._player_stats_section_wrappers.get(str(section_id))
        if w:
            w.setVisible(bool(visible))
        self._update_all_sections_hidden_placeholder()

    def set_all_player_stats_sections_visible_from_menu(self, visible: bool) -> None:
        """Set every Player Stats menu section on/off, persist once, refresh wrappers and menu checks."""
        if self._stats_controller is not None:
            cur = dict(self._stats_controller.get_player_stats_section_visibility())
        else:
            cur = dict(self._section_visibility_prefs)
        v = bool(visible)
        for sid, _ in PLAYER_STATS_MENU_SECTIONS:
            cur[str(sid)] = v
            self._section_visibility_prefs[str(sid)] = v
        if self._stats_controller is not None:
            self._stats_controller.set_player_stats_section_visibility_map(cur)
        for _sid, w in list(self._player_stats_section_wrappers.items()):
            try:
                w.setVisible(self._player_stats_section_pref_visible(_sid))
            except RuntimeError:
                pass
        self._update_all_sections_hidden_placeholder()
        self._sync_player_stats_menu_actions()

    def _add_player_stats_section(
        self,
        section_id: str,
        title: str,
        header_font: QFont,
        header_text_color: QColor,
        body: QWidget,
        bottom_spacing_px: int,
    ) -> None:
        """Add header + body in one wrapper for menu-driven show/hide."""
        wrap = QWidget()
        wrap.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        wrap.setProperty("player_stats_section_id", section_id)
        vl = QVBoxLayout(wrap)
        vl.setContentsMargins(0, 0, 0, bottom_spacing_px)
        vl.setSpacing(6)
        header = QLabel(title)
        header.setFont(header_font)
        header.setStyleSheet(
            f"color: rgb({header_text_color.red()}, {header_text_color.green()}, {header_text_color.blue()}); border: none;"
        )
        vl.addWidget(header)
        vl.addWidget(body)
        body_section = body.property("section_name")
        if body_section:
            wrap.setProperty("section_name", body_section)
        self.content_layout.addWidget(wrap)
        self._player_stats_section_wrappers[str(section_id)] = wrap

    def _add_player_stats_section_body_only(
        self,
        section_id: str,
        body: QWidget,
        bottom_spacing_px: int,
    ) -> None:
        """Register for menu visibility and add ``body`` directly (no extra wrapper QWidget).

        Trend blocks include an in-layout section title, subcaption, and chart. Using
        ``_add_player_stats_section`` adds another outer wrapper; that broke width propagation
        for time-series charts in ``QScrollArea``. Titles live inside ``body`` via
        ``_player_stats_section_title_label``.
        """
        body.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        body.setProperty("player_stats_section_id", section_id)
        self.content_layout.addWidget(body)
        # Use an explicit spacer item so we can collapse it when hidden.
        from PyQt6.QtWidgets import QSpacerItem

        h = int(bottom_spacing_px)
        spacer = QSpacerItem(0, h, QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Fixed)
        self.content_layout.addItem(spacer)
        self._player_stats_section_spacers[str(section_id)] = (spacer, h)
        self._player_stats_section_wrappers[str(section_id)] = body

    def apply_player_stats_section_visibility_after_build(self) -> None:
        """Apply saved visibility to wrappers built in this session."""
        for sid, w in list(self._player_stats_section_wrappers.items()):
            try:
                vis = bool(self._player_stats_section_pref_visible(sid))
                try:
                    # Only clamp height when hiding.
                    #
                    # Rationale: Several Player Stats sections (notably the Activity heatmap) have
                    # height-for-width dependent layouts. Their `sizeHint()` can change after the
                    # scroll-area viewport width stabilizes (or after theme/font changes). Clamping
                    # the visible section to an early `sizeHint().height()` can permanently truncate
                    # the content until a later action forces a rebuild.
                    w.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
                    if vis:
                        w.setMaximumHeight(16777215)
                    else:
                        w.setMaximumHeight(0)
                except Exception:
                    pass
                w.setVisible(vis)
                sp = self._player_stats_section_spacers.get(str(sid))
                if sp:
                    spacer, h = sp
                    try:
                        spacer.changeSize(0, h if vis else 0, QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Fixed)
                    except Exception:
                        pass
            except RuntimeError:
                pass
        try:
            self.content_layout.invalidate()
            if hasattr(self, "content_widget") and self.content_widget:
                self.content_widget.updateGeometry()
        except Exception:
            pass
        self._update_all_sections_hidden_placeholder()
        self._sync_player_stats_menu_actions()
        self._ensure_bottom_stretch()
        try:
            self._sync_bottom_stretch()
        except Exception:
            pass

    def _ensure_bottom_stretch(self) -> None:
        """Ensure a bottom spacer exists and is sized appropriately.

        We want top-aligned content when the stats are short (consume slack at bottom),
        but we *do not* want a scrollable blank gap when content is taller than the viewport.
        """
        try:
            from PyQt6.QtWidgets import QSpacerItem

            lay = getattr(self, "content_layout", None)
            if lay is None:
                return

            spacer = getattr(self, "_bottom_stretch_item", None)
            if spacer is None:
                spacer = QSpacerItem(0, 0, QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Expanding)
                lay.addItem(spacer)
                self._bottom_stretch_item = spacer

            self._sync_bottom_stretch()
        except Exception:
            pass

    def _sync_bottom_stretch(self) -> None:
        """Toggle bottom spacer expansion based on content vs viewport height."""
        spacer = getattr(self, "_bottom_stretch_item", None)
        lay = getattr(self, "content_layout", None)
        sa = getattr(self, "scroll_area", None)
        if spacer is None or lay is None or sa is None:
            return
        # Be defensive: during theme switches / restyling some platform styles can reset scroll-area
        # alignment; keep short content pinned to the top when we clamp the content widget height.
        try:
            sa.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        except Exception:
            pass
        # When the disabled placeholder is visible, it should be able to expand and
        # center itself within the viewport. Do not consume slack with the bottom spacer.
        try:
            ph = getattr(self, "disabled_placeholder", None)
            if ph is not None and hasattr(ph, "isVisible") and ph.isVisible():
                expand = False
                spacer.changeSize(0, 0, QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Fixed)
                lay.invalidate()
                if hasattr(self, "content_widget") and self.content_widget:
                    # Allow the content widget to fill the viewport so the placeholder can center.
                    try:
                        self.content_widget.setMinimumHeight(0)
                        self.content_widget.setMaximumHeight(16777215)
                    except Exception:
                        pass
                    self.content_widget.updateGeometry()
                return
        except Exception:
            pass
        try:
            viewport_h = int(sa.viewport().height()) if sa.viewport() else 0
        except Exception:
            viewport_h = 0
        try:
            content_h = int(lay.sizeHint().height())
        except Exception:
            content_h = 0

        # If content is taller than viewport, do not add any scrollable blank gap.
        expand = bool(viewport_h > 0 and content_h > 0 and content_h < viewport_h)
        try:
            spacer.changeSize(
                0,
                0,
                QSizePolicy.Policy.Minimum,
                QSizePolicy.Policy.Expanding if expand else QSizePolicy.Policy.Fixed,
            )
            # With setWidgetResizable(True) Qt will stretch the content widget to viewport height.
            # When content is shorter, we *want* the content widget to fill the viewport so the
            # top section stays pinned at the top even if some platform/style temporarily resets
            # QScrollArea alignment (observed on macOS during theme hot-switching).
            #
            # Extra space is consumed by the bottom spacer, so we still avoid gaps between items.
            if hasattr(self, "content_widget") and self.content_widget:
                try:
                    if expand and content_h > 0:
                        # Fill the viewport; leave maximum unconstrained.
                        self.content_widget.setMinimumHeight(max(0, viewport_h))
                        self.content_widget.setMaximumHeight(16777215)
                    else:
                        self.content_widget.setMinimumHeight(0)
                        self.content_widget.setMaximumHeight(16777215)
                except Exception:
                    pass
            lay.invalidate()
            if hasattr(self, "content_widget") and self.content_widget:
                self.content_widget.updateGeometry()
        except Exception:
            pass

    def _some_player_stats_section_hidden_in_prefs(self) -> bool:
        return any(not self._player_stats_section_pref_visible(sid) for sid, _ in PLAYER_STATS_MENU_SECTIONS)

    def _any_player_stats_section_wrapper_visible(self) -> bool:
        for w in self._player_stats_section_wrappers.values():
            try:
                if w.isVisible():
                    return True
            except RuntimeError:
                continue
        return False

    def _activity_heatmap_has_paint_model(self, stats: "AggregatedPlayerStats") -> bool:
        """True when current heatmap user prefs produce a drawable model (at least one usable date)."""
        from app.services.player_stats_activity_heatmap_layout import (
            build_activity_heatmap_paint_model,
        )

        pairs = list(getattr(stats, "activity_heatmap_per_game_ordinals", None) or [])
        usr = (
            self._stats_controller.get_player_stats_activity_heatmap()
            if self._stats_controller is not None
            else {}
        )
        return (
            build_activity_heatmap_paint_model(pairs, usr, date.today().toordinal())
            is not None
        )

    def _should_show_clock_unavailability_hint(self, stats: "AggregatedPlayerStats") -> bool:
        """True when a clock section is enabled but the selected games have no usable clock data."""
        if not stats or not getattr(stats, "analyzed_games", 0):
            return False
        clock_stats = getattr(stats, "clock_stats", None)
        min_games = int(self.player_stats_config["clock_stats"]["min_games_with_clock"])
        if clock_stats is not None and clock_stats.games_with_clock >= min_games:
            return False
        visibility = (
            self._stats_controller.get_player_stats_section_visibility()
            if self._stats_controller is not None
            else self._section_visibility_prefs
        )
        for section_id in ("clock_habits", "time_pressure", "accuracy_vs_clock"):
            if visibility.get(section_id, True):
                return True
        return False

    def _should_show_time_trends_unavailability_hint(self, stats: "AggregatedPlayerStats") -> bool:
        """True when analyzed games exist but a date-based section is enabled yet has nothing to show."""
        if not stats or not getattr(stats, "analyzed_games", 0):
            return False
        if not self.player_stats_config.get("show_time_trends_unavailability_hint", True):
            return False
        acc = self.player_stats_config.get("accuracy_over_time_chart", {})
        if acc.get("enabled", True) and not (getattr(stats, "accuracy_over_time", None) or []):
            return True
        mq = self.player_stats_config.get("move_quality_over_time_chart", {})
        if mq.get("enabled", True) and not (getattr(stats, "move_quality_over_time", None) or []):
            return True
        ap = self.player_stats_config.get("acpl_phase_over_time_chart", {})
        if ap.get("enabled", True) and not (getattr(stats, "acpl_phase_over_time", None) or []):
            return True
        ah = self.player_stats_config.get("activity_heatmap", {})
        if ah.get("enabled", True) and not self._activity_heatmap_has_paint_model(stats):
            return True
        return False

    def _full_player_stats_hint_text(self) -> str:
        """Section menu hint plus optional time-trends unavailability note."""
        parts: List[str] = []
        section_txt = (getattr(self, "_section_visibility_hint_static_text", None) or "").strip()
        if (
            section_txt
            and self._some_player_stats_section_hidden_in_prefs()
            and self._any_player_stats_section_wrapper_visible()
        ):
            parts.append(section_txt)
        if self.current_stats and self._should_show_clock_unavailability_hint(self.current_stats):
            msg = str(self.player_stats_config["clock_stats"]["unavailable_message"]).strip()
            if msg:
                parts.append(msg)
        if self.current_stats and self._should_show_time_trends_unavailability_hint(self.current_stats):
            msg = self.player_stats_config.get(
                "time_trends_unavailability_message",
                "Some sections are not available for the given data source, as they require games with "
                "move valid Date (tag) information.",
            )
            msg = str(msg).strip()
            if msg:
                parts.append(msg)
        return "\n\n".join(parts)

    def _update_player_stats_visibility_hint(self) -> None:
        """Show hints for hidden sections and/or missing time-based charts (dated games threshold)."""
        lbl = self._player_stats_visibility_hint_label
        if lbl is None:
            return
        if not self.current_stats:
            lbl.hide()
            return
        full = self._full_player_stats_hint_text().strip()
        if not full:
            lbl.hide()
            return
        lbl.setText(full)
        # Ensure the hint label sizes to its wrapped text (no giant empty band).
        # We must base this on the current available width; otherwise QLabel can report a
        # very large height depending on when sizeHint() is queried.
        try:
            lbl.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
            lbl.setMinimumHeight(0)
            lbl.setMaximumHeight(16777215)
            # Compute available width from the scroll area's viewport minus layout margins.
            avail_w = 0
            sa = getattr(self, "scroll_area", None)
            lay = getattr(self, "content_layout", None)
            try:
                if sa is not None and sa.viewport() is not None:
                    avail_w = int(sa.viewport().width())
            except Exception:
                avail_w = 0
            try:
                if avail_w and lay is not None:
                    m = lay.contentsMargins()
                    avail_w = int(avail_w - m.left() - m.right())
            except Exception:
                pass
            if avail_w > 0:
                lbl.setFixedWidth(avail_w)
                # For word-wrapped QLabel the correct height depends on width.
                # `heightForWidth()` is more reliable than `sizeHint()` here.
                try:
                    h = int(lbl.heightForWidth(avail_w))
                except Exception:
                    h = 0
                if h <= 0:
                    lbl.adjustSize()
                    h = int(lbl.sizeHint().height())
                if h > 0:
                    lbl.setFixedHeight(h)
        except Exception:
            pass
        lbl.setVisible(True)

    def _update_all_sections_hidden_placeholder(self) -> None:
        if not self.current_stats:
            return
        if not hasattr(self, "player_combo") or self.player_combo is None:
            return
        if self.player_combo.currentIndex() < 0:
            return
        wrappers = list(self._player_stats_section_wrappers.values())
        if not wrappers:
            return
        if all(not w.isVisible() for w in wrappers):
            self._set_disabled_placeholder_visible(True, self.placeholder_text_all_sections_hidden)
        else:
            self._set_disabled_placeholder_visible(False)
        self._update_player_stats_visibility_hint()

    def _clear_content(self) -> None:
        """Remove calculated sections and leave the player selection in place."""
        self._clear_stats_sections()
    
    def _clear_stats_sections(self) -> None:
        """Clear only the stats sections (coverage banner, overview, phases, patterns).
        
        Keeps the player selection section visible.
        Also removes spacing items to prevent accumulation.
        """
        self._hide_hover_popups()
        self._time_pressure_chart = None
        self._player_stats_section_wrappers.clear()
        self._player_stats_section_spacers.clear()
        self._player_stats_visibility_hint_label = None
        # Clear stored widget references first to prevent access to deleted widgets
        self._move_accuracy_widget = None
        self._pie_chart_widget = None
        self._move_classification_legend_widget = None
        self._openings_widget = None
        self._openings_grids = []
        self._error_patterns_widget = None
        self._error_pattern_items = []
        self._repeated_position_errors_widget = None
        self._repeated_position_error_items = []
        self._error_pattern_coverage_slider = None
        self._error_pattern_coverage_value_label = None
        self._error_pattern_empty_label = None
        self._cancel_error_pattern_coverage_debounce()
        self._activity_heatmap_widget = None
        self._activity_heatmap_subcaption_label = None
        self._accuracy_distribution_widget = None
        self._endgame_tree_widget = None
        self._endgame_tree_decrease_button = None
        self._endgame_tree_increase_button = None

        # Keep bottom stretch item; it is not part of section wrappers.
        
        # Find player selection widget index
        player_selection_index = -1
        for i in range(self.content_layout.count()):
            item = self.content_layout.itemAt(i)
            if item and item.widget():
                widget = item.widget()
                # Check if this is the player selection widget (has player_combo attribute)
                if hasattr(widget, 'player_combo') or (hasattr(self, 'player_selection_widget') and widget == self.player_selection_widget):
                    player_selection_index = i
                    break
        
        # Remove all items (widgets AND spacing) after player selection
        # Keep placeholder (last item) and player selection
        items_to_remove = []
        for i in range(self.content_layout.count() - 1, -1, -1):  # Iterate backwards
            if i <= player_selection_index:
                continue  # Keep player selection and everything before it
            item = self.content_layout.itemAt(i)
            if item:
                widget = item.widget()
                if widget and widget != self.disabled_placeholder:
                    items_to_remove.append(i)
                elif not widget:  # This is a spacing item (QSpacerItem)
                    items_to_remove.append(i)
        
        for i in items_to_remove:
            item = self.content_layout.takeAt(i)
            if item:
                widget = item.widget()
                if widget:
                    try:
                        # Disconnect any signals before deletion to prevent callbacks on deleted widgets
                        # Note: Most widgets don't have signals, but buttons might
                        if hasattr(widget, 'clicked'):
                            try:
                                widget.clicked.disconnect()
                            except (RuntimeError, TypeError):
                                pass
                        # Do not detach the widget from its parent. Detaching a visible widget
                        # turns it into a transient top-level window until deleteLater() runs,
                        # which can show up as "random windows" during nested event loops.
                        widget.hide()
                        widget.deleteLater()
                    except RuntimeError:
                        pass
                del item
    
    
    def _build_stats_content(self) -> None:
        """Build the player statistics content widgets."""
        stats = self.current_stats
        patterns = self.current_patterns
        if not stats:
            return
        
        # Clear existing stats content (but keep player selection section)
        # Find and remove stats sections (everything after player selection)
        # This also clears all stored widget references
        self._clear_stats_sections()

        # The disabled placeholder was originally added right after the player row with stretch
        # factor 1. If it stays there, the layout order is [player, placeholder, …sections…], which
        # breaks QScrollArea width propagation to the stats blocks (trend charts mis-draw X). Keep
        # placeholder at the bottom (after sections) instead.
        if hasattr(self, "disabled_placeholder") and self.disabled_placeholder:
            self.content_layout.removeWidget(self.disabled_placeholder)
        
        # Ensure all widget references are None before creating new widgets
        self._move_accuracy_widget = None
        self._pie_chart_widget = None
        self._move_classification_legend_widget = None
        self._openings_widget = None
        self._openings_grids = []
        self._error_patterns_widget = None
        self._error_pattern_items = []
        self._repeated_position_errors_widget = None
        self._repeated_position_error_items = []
        self._error_pattern_coverage_slider = None
        self._error_pattern_coverage_value_label = None
        self._error_pattern_empty_label = None
        self._cancel_error_pattern_coverage_debounce()
        self._activity_heatmap_widget = None
        self._activity_heatmap_subcaption_label = None
        self._accuracy_distribution_widget = None
        
        # Get config
        ui_config = self.config.get('ui', {})
        panel_config = ui_config.get('panels', {}).get('detail', {})
        player_stats_config = panel_config.get('player_stats', {})
        from app.services.player_stats_time_series_user import player_stats_block_with_time_series_overrides

        time_series_settings = (
            self._stats_controller.get_player_stats_time_series()
            if self._stats_controller is not None
            else {}
        )
        effective_player_stats = player_stats_block_with_time_series_overrides(
            player_stats_config,
            time_series_settings,
        )
        colors_config = player_stats_config.get('colors', {})
        fonts_config = player_stats_config.get('fonts', {})
        layout_config = player_stats_config.get('layout', {})
        widgets_config = player_stats_config.get('widgets', {})
        
        text_color = QColor(*colors_config.get('text_color', [220, 220, 220]))
        header_text_color = QColor(*colors_config.get('header_text', [240, 240, 240]))
        background_color = QColor(*colors_config.get('background', [40, 40, 45]))
        section_bg_color = QColor(*colors_config.get('section_background', [35, 35, 40]))
        border_color = QColor(*colors_config.get('border', [60, 60, 65]))
        
        # Widget styling configuration
        border_radius = widgets_config.get('border_radius', 5)
        section_margins = widgets_config.get('section_margins', [10, 10, 10, 10])
        section_spacing = widgets_config.get('section_spacing', 8)
        grid_spacing = widgets_config.get('grid_spacing', 5)
        row_spacing = widgets_config.get('row_spacing', 5)
        
        header_font = QFont(resolve_font_family(fonts_config.get('header_font_family', 'Helvetica Neue')),
                           int(scale_font_size(fonts_config.get('header_font_size', 14))))
        header_font.setBold(fonts_config.get('header_font_weight', 'bold') == 'bold')
        label_font = QFont(resolve_font_family(fonts_config.get('label_font_family', 'Helvetica Neue')),
                          int(scale_font_size(fonts_config.get('label_font_size', 11))))
        value_font = QFont(resolve_font_family(fonts_config.get('value_font_family', 'Helvetica Neue')),
                          int(scale_font_size(fonts_config.get('value_font_size', 11))))
        
        section_spacing_val = layout_config.get('section_spacing', 20)

        self._player_stats_visibility_hint_label = None
        self._section_visibility_hint_static_text = ""
        hint_cfg = player_stats_config.get("section_visibility_hint")
        placeholder_cfg = player_stats_config.get("placeholder", {})
        show_trends_unavailability_hint = bool(
            player_stats_config.get("show_time_trends_unavailability_hint", True)
        )
        hint_text = ""
        if isinstance(hint_cfg, dict):
            hint_text = str(hint_cfg.get("text", "")).strip()
        self._section_visibility_hint_static_text = hint_text

        hint_color = None
        if isinstance(hint_cfg, dict):
            hint_color = hint_cfg.get("text_color")
        if not isinstance(hint_color, (list, tuple)) or len(hint_color) < 3:
            hint_color = placeholder_cfg.get("text_color", [150, 150, 150])
        hr, hg, hb = int(hint_color[0]), int(hint_color[1]), int(hint_color[2])

        fam = str(fonts_config.get("label_font_family", "Helvetica Neue"))
        hint_fs = int(scale_font_size(fonts_config.get("label_font_size", 11)))
        if isinstance(hint_cfg, dict):
            fam_raw = hint_cfg.get("font_family")
            if isinstance(fam_raw, str) and fam_raw.strip():
                fam = str(fam_raw).strip()
            fs_raw = hint_cfg.get("font_size")
            if fs_raw is not None:
                hint_fs = int(scale_font_size(fs_raw))

        if hint_text or show_trends_unavailability_hint:
            hint_label = QLabel("")
            hint_label.setWordWrap(True)
            hint_label.setMinimumWidth(0)
            # Do not let the hint label soak up vertical slack in the scroll area.
            hint_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
            hint_label.setFont(QFont(resolve_font_family(fam), hint_fs))
            hint_label.setStyleSheet(
                f"color: rgb({hr}, {hg}, {hb}); background: transparent; border: none;"
            )
            self._player_stats_visibility_hint_label = hint_label
            hint_label.hide()
            self.content_layout.addWidget(hint_label)
        
        # Analysis Coverage Banner removed - redundant with "Total Games" in Overview
        
        # Overview Section
        overview_widget = self._create_overview_widget(
            stats, text_color, label_font, value_font,
            section_bg_color, border_color, widgets_config
        )
        overview_widget.setProperty("section_name", "Overview")
        self._add_player_stats_section(
            "overview", "Overview", header_font, header_text_color, overview_widget, section_spacing_val
        )

        ah_cfg = player_stats_config.get("activity_heatmap", {})
        if (
            stats
            and ah_cfg.get("enabled", True)
            and self._activity_heatmap_has_paint_model(stats)
        ):
            from app.views.widgets.player_activity_heatmap_widget import (
                PlayerActivityHeatmapWidget,
            )

            pairs = list(getattr(stats, "activity_heatmap_per_game_ordinals", None) or [])
            ah_wrap = QWidget()
            ah_wrap.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
            ah_layout = QVBoxLayout(ah_wrap)
            ah_layout.setContentsMargins(0, 0, 0, 0)
            ah_layout.setSpacing(6)
            ah_layout.addWidget(
                _player_stats_section_title_label("Activity heatmap", header_font, header_text_color)
            )
            hm = PlayerActivityHeatmapWidget(self.config)
            hm.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
            hm.set_per_game_ordinals(pairs)
            hm.activity_day_double_clicked.connect(self._on_activity_heatmap_day_double_clicked)
            self._activity_heatmap_widget = hm
            cap = hm.subcaption_text() or ""
            ah_sub = QLabel(cap)
            ah_sub_fs = scale_font_size(int(ah_cfg.get("label_font_size", 8)) + 1)
            ah_sub_font = QFont(
                resolve_font_family(player_stats_config.get("fonts", {}).get("label_font_family", "Helvetica Neue")),
                int(ah_sub_fs),
            )
            ah_sub.setFont(ah_sub_font)
            ah_sub.setStyleSheet(
                f"color: rgb({text_color.red()}, {text_color.green()}, {text_color.blue()}); background: transparent;"
            )
            _configure_player_stats_trend_subcaption_label(ah_sub)
            ah_layout.addWidget(ah_sub)
            ah_hint = QLabel("Double-click cell to open games")
            ah_hint_fs = scale_font_size(int(ah_cfg.get("label_font_size", 8)))
            ah_hint_font = QFont(
                resolve_font_family(player_stats_config.get("fonts", {}).get("label_font_family", "Helvetica Neue")),
                int(ah_hint_fs),
            )
            ah_hint.setFont(ah_hint_font)
            tr, tg, tb = text_color.red(), text_color.green(), text_color.blue()
            ah_hint.setStyleSheet(
                f"color: rgba({tr}, {tg}, {tb}, 0.72); background: transparent;"
            )
            _configure_player_stats_trend_subcaption_label(ah_hint)
            ah_layout.addWidget(ah_hint)
            ah_layout.addWidget(hm, stretch=0, alignment=Qt.AlignmentFlag.AlignTop)
            self._activity_heatmap_subcaption_label = ah_sub
            ah_wrap.setProperty("section_name", "Activity heatmap")
            self._add_player_stats_section_body_only(
                "activity_heatmap",
                ah_wrap,
                section_spacing_val,
            )

        # Accuracy Distribution Section (optional)
        accuracy_dist_config = player_stats_config.get('accuracy_distribution', {})
        if accuracy_dist_config.get('enabled', True) and getattr(stats, "accuracy_values", None):
            dist_widget = self._create_accuracy_distribution_widget(stats, text_color)
            dist_widget.setProperty("section_name", "Accuracy Distribution")
            self._add_player_stats_section(
                "accuracy_distribution",
                "Accuracy Distribution",
                header_font,
                header_text_color,
                dist_widget,
                section_spacing_val,
            )

        # Move Accuracy Section
        move_accuracy_widget = self._create_move_accuracy_widget(
            stats, text_color, label_font, value_font,
            section_bg_color, border_color, widgets_config
        )
        self._move_accuracy_widget = move_accuracy_widget
        move_accuracy_widget.setProperty("section_name", "Move Accuracy")
        self._add_player_stats_section(
            "move_accuracy", "Move Accuracy", header_font, header_text_color, move_accuracy_widget, section_spacing_val
        )

        # Performance by Phase Section
        phase_widget = self._create_phase_performance_widget(
            stats, text_color, label_font, value_font,
            section_bg_color, border_color, widgets_config
        )
        phase_widget.setProperty("section_name", "Performance by Phase")
        self._add_player_stats_section(
            "performance_by_phase",
            "Performance by Phase",
            header_font,
            header_text_color,
            phase_widget,
            section_spacing_val,
        )
        
        # Avg. Accuracy over game duration Section (line chart)
        progress_chart_config = player_stats_config.get('accuracy_vs_progress_chart', {})
        if progress_chart_config.get('enabled', True) and getattr(stats, 'accuracy_by_progress', None):
            progress_chart = AccuracyVsProgressChartWidget(self.config)
            opponent_progress = getattr(stats, 'opponent_accuracy_by_progress', None) or []
            progress_chart.set_data(stats.accuracy_by_progress, opponent_data=opponent_progress)
            progress_chart.setProperty("section_name", "Avg. Accuracy over game duration")
            self._add_player_stats_section(
                "accuracy_vs_progress",
                "Avg. Accuracy over game duration",
                header_font,
                header_text_color,
                progress_chart,
                section_spacing_val,
            )

        clock_stats = getattr(stats, "clock_stats", None)
        clock_cfg = player_stats_config["clock_stats"]
        min_clock_games = int(clock_cfg["min_games_with_clock"])
        if clock_stats is not None and clock_stats.games_with_clock >= min_clock_games:
            habits_widget = self._create_clock_habits_widget(
                clock_stats, text_color, header_text_color, label_font, value_font,
                section_bg_color, border_color, widgets_config,
            )
            habits_widget.setProperty("section_name", "Clock habits")
            self._add_player_stats_section(
                "clock_habits", "Clock habits", header_font, header_text_color, habits_widget, section_spacing_val
            )
            pressure_chart_cfg = player_stats_config["time_pressure_chart"]
            if (
                pressure_chart_cfg["enabled"]
                and clock_stats.games_with_remaining >= min_clock_games
                and clock_stats.pressure_bands
            ):
                pressure_widget = TimePressureChartWidget(self.config)
                pressure_widget.set_bands(clock_stats.pressure_bands)
                pressure_widget.setProperty("section_name", "Accuracy under time pressure")
                self._time_pressure_chart = pressure_widget
                self._add_player_stats_section(
                    "time_pressure",
                    "Accuracy under time pressure",
                    header_font,
                    header_text_color,
                    pressure_widget,
                    section_spacing_val,
                )
            clock_chart_cfg = player_stats_config["accuracy_vs_clock_chart"]
            if clock_chart_cfg["enabled"] and clock_stats.accuracy_by_remaining:
                clock_chart = AccuracyVsProgressChartWidget(
                    self.config, chart_config_key="accuracy_vs_clock_chart"
                )
                clock_chart.set_data(
                    clock_stats.accuracy_by_remaining,
                    opponent_data=clock_stats.opponent_accuracy_by_remaining,
                )
                clock_chart.setProperty("section_name", "Accuracy over remaining clock")
                self._add_player_stats_section(
                    "accuracy_vs_clock",
                    "Accuracy over remaining clock",
                    header_font,
                    header_text_color,
                    clock_chart,
                    section_spacing_val,
                )

        over_time_cfg = player_stats_config.get("accuracy_over_time_chart", {})
        over_time_merged = merged_player_stats_time_series_chart_cfg(
            effective_player_stats, "accuracy_over_time_chart"
        )
        over_time_series = getattr(stats, "accuracy_over_time", None) or []
        if (
            over_time_cfg.get("enabled", True)
            and over_time_series
            and getattr(stats, "trends_ordinal_max", 0) > 0
        ):
            ot_wrap = QWidget()
            ot_layout = QVBoxLayout(ot_wrap)
            ot_layout.setContentsMargins(0, 0, 0, 0)
            ot_layout.setSpacing(6)
            ot_layout.addWidget(_player_stats_section_title_label("Accuracy progression", header_font, header_text_color))
            sub = QLabel(getattr(stats, "trends_subcaption", "") or "")
            sub_cap_fs = scale_font_size(over_time_merged.get("subcaption_font_size", 9))
            sub_font = QFont(resolve_font_family(player_stats_config.get("fonts", {}).get("label_font_family", "Helvetica Neue")), int(sub_cap_fs))
            sub.setFont(sub_font)
            sub.setStyleSheet(
                f"color: rgb({text_color.red()}, {text_color.green()}, {text_color.blue()}); background: transparent;"
            )
            _configure_player_stats_trend_subcaption_label(sub)
            ot_layout.addWidget(sub)
            ot_chart = AccuracyOverTimeChartWidget(
                self.config, player_stats_detail_override=effective_player_stats
            )
            ot_chart.set_data(
                list(over_time_series),
                int(getattr(stats, "trends_ordinal_min", 0)),
                int(getattr(stats, "trends_ordinal_max", 0)),
                getattr(stats, "trends_calendar_mode", "") or "",
            )
            ot_layout.addWidget(ot_chart)
            ot_wrap.setProperty("section_name", "Accuracy progression")
            self._add_player_stats_section_body_only(
                "accuracy_progression",
                ot_wrap,
                section_spacing_val,
            )

        mq_cfg = player_stats_config.get("move_quality_over_time_chart", {})
        mq_merged = merged_player_stats_time_series_chart_cfg(
            effective_player_stats, "move_quality_over_time_chart"
        )
        mq_bins = getattr(stats, "move_quality_over_time", None) or []
        mq_ids = getattr(stats, "move_quality_series_ids", None) or []
        if (
            mq_cfg.get("enabled", True)
            and mq_bins
            and mq_ids
            and int(getattr(stats, "move_quality_ordinal_max", 0)) > 0
        ):
            mq_wrap = QWidget()
            mq_layout = QVBoxLayout(mq_wrap)
            mq_layout.setContentsMargins(0, 0, 0, 0)
            mq_layout.setSpacing(6)
            mq_layout.addWidget(_player_stats_section_title_label("Move quality progression", header_font, header_text_color))
            mq_sub = QLabel(getattr(stats, "move_quality_subcaption", "") or "")
            mq_sub_fs = scale_font_size(mq_merged.get("subcaption_font_size", 9))
            mq_sub_font = QFont(
                resolve_font_family(player_stats_config.get("fonts", {}).get("label_font_family", "Helvetica Neue")),
                int(mq_sub_fs),
            )
            mq_sub.setFont(mq_sub_font)
            mq_sub.setStyleSheet(
                f"color: rgb({text_color.red()}, {text_color.green()}, {text_color.blue()}); background: transparent;"
            )
            _configure_player_stats_trend_subcaption_label(mq_sub)
            mq_layout.addWidget(mq_sub)
            mq_chart = MoveQualityOverTimeChartWidget(
                self.config, player_stats_detail_override=effective_player_stats
            )
            mq_chart.set_data(
                list(mq_bins),
                list(getattr(stats, "move_quality_series_labels", None) or []),
                list(mq_ids),
                int(getattr(stats, "move_quality_ordinal_min", 0)),
                int(getattr(stats, "move_quality_ordinal_max", 0)),
                getattr(stats, "move_quality_calendar_mode", "") or "",
            )
            mq_layout.addWidget(mq_chart)
            mq_wrap.setProperty("section_name", "Move quality progression")
            self._add_player_stats_section_body_only(
                "move_quality_progression",
                mq_wrap,
                section_spacing_val,
            )

        ap_cfg = player_stats_config.get("acpl_phase_over_time_chart", {})
        ap_merged = merged_player_stats_time_series_chart_cfg(
            effective_player_stats, "acpl_phase_over_time_chart"
        )
        ap_bins = getattr(stats, "acpl_phase_over_time", None) or []
        ap_ids = getattr(stats, "acpl_phase_series_ids", None) or []
        if (
            ap_cfg.get("enabled", True)
            and ap_bins
            and ap_ids
            and int(getattr(stats, "acpl_phase_ordinal_max", 0)) > 0
        ):
            ap_wrap = QWidget()
            ap_layout = QVBoxLayout(ap_wrap)
            ap_layout.setContentsMargins(0, 0, 0, 0)
            ap_layout.setSpacing(6)
            ap_layout.addWidget(
                _player_stats_section_title_label("ACPL progression by phase", header_font, header_text_color)
            )
            ap_sub = QLabel(getattr(stats, "acpl_phase_subcaption", "") or "")
            ap_sub_fs = scale_font_size(ap_merged.get("subcaption_font_size", 9))
            ap_sub_font = QFont(
                resolve_font_family(player_stats_config.get("fonts", {}).get("label_font_family", "Helvetica Neue")),
                int(ap_sub_fs),
            )
            ap_sub.setFont(ap_sub_font)
            ap_sub.setStyleSheet(
                f"color: rgb({text_color.red()}, {text_color.green()}, {text_color.blue()}); background: transparent;"
            )
            _configure_player_stats_trend_subcaption_label(ap_sub)
            ap_layout.addWidget(ap_sub)
            ap_chart = MoveQualityOverTimeChartWidget(
                self.config,
                chart_style="acpl_phase",
                player_stats_detail_override=effective_player_stats,
            )
            ap_chart.set_data(
                list(ap_bins),
                list(getattr(stats, "acpl_phase_series_labels", None) or []),
                list(ap_ids),
                int(getattr(stats, "acpl_phase_ordinal_min", 0)),
                int(getattr(stats, "acpl_phase_ordinal_max", 0)),
                getattr(stats, "acpl_phase_calendar_mode", "") or "",
            )
            ap_layout.addWidget(ap_chart)
            ap_wrap.setProperty("section_name", "ACPL progression by phase")
            self._add_player_stats_section_body_only(
                "acpl_phase_progression",
                ap_wrap,
                section_spacing_val,
            )

        # Openings Section (Most Played, Worst/Best accuracy grids only)
        if stats and (stats.top_openings or 
                                    stats.worst_accuracy_openings or 
                                    stats.best_accuracy_openings):
            openings_widget = self._create_openings_widget(
                stats, text_color, label_font, value_font,
                section_bg_color, border_color, widgets_config
            )
            openings_widget.setProperty("section_name", "Openings")
            self._add_player_stats_section(
                "openings", "Openings", header_font, header_text_color, openings_widget, section_spacing_val
            )

        # Opening tree Section (separate section, same style as endgame tree)
        if self._stats_controller:
            tree_config = player_stats_config.get('opening_tree', {})
            max_depth = int(tree_config.get('max_depth', 12))
            min_games = int(tree_config.get('min_games', 1))
            opening_tree = self._stats_controller.get_opening_tree(max_depth=max_depth, min_games=min_games)
            if opening_tree.get("children"):
                opening_tree_widget = self._create_opening_tree_section_widget(
                    text_color,
                    label_font,
                    value_font,
                    section_bg_color,
                    border_color,
                    widgets_config,
                    opening_tree_data=opening_tree,
                )
                if opening_tree_widget:
                    opening_tree_widget.setProperty("section_name", "Opening tree")
                    self._add_player_stats_section(
                        "opening_tree",
                        "Opening tree",
                        header_font,
                        header_text_color,
                        opening_tree_widget,
                        section_spacing_val,
                    )

        # Endgame tree Section (below opening tree; grouped, expand to see types)
        accuracy_by_endgame_grouped = getattr(stats, 'accuracy_by_endgame_type_grouped', None)
        if accuracy_by_endgame_grouped:
            endgame_type_widget = self._create_endgame_type_performance_widget(
                stats, text_color, label_font, value_font,
                section_bg_color, border_color, widgets_config
            )
            endgame_type_widget.setProperty("section_name", "Endgame tree")
            self._add_player_stats_section(
                "endgame_tree",
                "Endgame tree",
                header_font,
                header_text_color,
                endgame_type_widget,
                section_spacing_val,
            )

        # Top Games Section (Best/Worst games for this player)
        top_games_widget = self._create_top_games_widget(
            stats, text_color, label_font, value_font,
            section_bg_color, border_color, widgets_config
        )
        top_games_widget.setProperty("section_name", "Top Games")
        self._add_player_stats_section(
            "games_by_performance",
            "Games by Performance",
            header_font,
            header_text_color,
            top_games_widget,
            section_spacing_val,
        )

        # Significant Moves Section (Brilliant, Misses, Blunders)
        significant_widget = self._create_significant_moves_widget(
            stats, text_color, label_font, value_font,
            section_bg_color, border_color, widgets_config
        )
        significant_widget.setProperty("section_name", "Significant Moves")
        self._add_player_stats_section(
            "significant_moves",
            "Significant Moves",
            header_font,
            header_text_color,
            significant_widget,
            section_spacing_val,
        )

        # Repeated Position Errors (not gated by Error Patterns coverage slider)
        repeated_patterns = getattr(self, "current_repeated_position_patterns", None) or []
        if repeated_patterns:
            repeated_widget = self._create_repeated_position_errors_widget(
                repeated_patterns, text_color, label_font, value_font,
                section_bg_color, border_color, widgets_config
            )
            repeated_widget.setProperty("section_name", "Repeated Position Errors")
            self._add_player_stats_section(
                "repeated_position_errors",
                "Repeated Position Errors",
                header_font,
                header_text_color,
                repeated_widget,
                section_spacing_val,
            )

        # Error Patterns Section
        if patterns:
            patterns_widget = self._create_error_patterns_widget(
                patterns, text_color, label_font, value_font,
                section_bg_color, border_color, widgets_config
            )
            patterns_widget.setProperty("section_name", "Error Patterns")
            self._add_player_stats_section(
                "error_patterns",
                "Error Patterns",
                header_font,
                header_text_color,
                patterns_widget,
                section_spacing_val,
            )
        
        if hasattr(self, "disabled_placeholder") and self.disabled_placeholder:
            # Stretch 0: with setWidgetResizable(True) the content widget is at least viewport tall; a
            # trailing stretch or stretch on a hidden placeholder would consume that space as a gap.
            # When visible (no stats / all sections hidden), Expanding size policy lets the label fill.
            self.content_layout.addWidget(self.disabled_placeholder, 0)

        # Ensure excess height is always consumed at the bottom.
        self._ensure_bottom_stretch()
        try:
            self._sync_bottom_stretch()
        except Exception:
            pass
    
    def _create_player_selection_section(self) -> None:
        """Create the player selection section."""
        # Avoid creating duplicate if already exists
        if hasattr(self, 'player_selection_widget') and self.player_selection_widget:
            return
        
        # Get config
        ui_config = self.config.get('ui', {})
        panel_config = ui_config.get('panels', {}).get('detail', {})
        player_stats_config = panel_config.get('player_stats', {})
        selection_config = player_stats_config.get('player_selection', {})
        
        colors_config = player_stats_config.get('colors', {})
        section_bg_color = QColor(*colors_config.get('section_background', [35, 35, 40]))
        border_color = QColor(*colors_config.get('border', [60, 60, 65]))
        text_color = QColor(*colors_config.get('text_color', [220, 220, 220]))
        
        fonts_config = player_stats_config.get('fonts', {})
        label_font = QFont(resolve_font_family(fonts_config.get('label_font_family', 'Helvetica Neue')),
                          int(scale_font_size(fonts_config.get('label_font_size', 11))))
        
        widgets_config = player_stats_config.get('widgets', {})
        border_radius = widgets_config.get('border_radius', 5)
        section_margins = widgets_config.get('section_margins', [10, 10, 10, 10])
        section_spacing = widgets_config.get('section_spacing', 8)
        
        # Create container
        container = QFrame()
        container.setStyleSheet(f"""
            QFrame {{
                background-color: rgb({section_bg_color.red()}, {section_bg_color.green()}, {section_bg_color.blue()});
                border: 1px solid rgb({border_color.red()}, {border_color.green()}, {border_color.blue()});
                border-radius: {border_radius}px;
            }}
        """)
        # Prevent the selection header from soaking up extra vertical space when
        # only a small number of sections are visible.
        container.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        container.setMinimumHeight(0)
        
        layout = QVBoxLayout(container)
        layout.setContentsMargins(section_margins[0], section_margins[1], section_margins[2], section_margins[3])
        layout.setSpacing(section_spacing)
        
        # Get styling configuration first (needed for both comboboxes)
        button_config = player_stats_config.get('button', {})
        font_config = player_stats_config.get('fonts', {})
        
        # Get colors - use text color from view config, input colors from input_widgets config
        combo_text = list(colors_config.get('text_color', [220, 220, 220]))
        input_widgets_config = player_stats_config.get('input_widgets', {})
        combo_bg = input_widgets_config.get('background_color', [30, 30, 35])
        combo_border = input_widgets_config.get('border_color', [60, 60, 65])
        combo_focus = input_widgets_config.get('focus_border_color', [70, 90, 130])
        
        # Get fonts from view config
        font_family = resolve_font_family(font_config.get('label_font_family', 'Helvetica Neue'))
        font_size = scale_font_size(font_config.get('label_font_size', 11))
        
        # Get button height to match button styling
        button_height = button_config.get('height', 28)
        
        # Selection colors from input_widgets config
        selection_bg = input_widgets_config.get('selection_background_color', [70, 90, 130])
        selection_text = input_widgets_config.get('selection_text_color', [240, 240, 240])
        
        from app.views.style import StyleManager
        
        # Calculate label width to ensure alignment
        # Use the longer label text to determine minimum width
        label_font_metrics = QFontMetrics(label_font)
        source_label_text = "Data Source:"
        player_label_text = "Player:"
        # Get label padding from selection config if available
        label_padding = selection_config.get('label_padding', 10)
        label_width = max(
            label_font_metrics.horizontalAdvance(source_label_text),
            label_font_metrics.horizontalAdvance(player_label_text)
        ) + label_padding
        
        selection_row_spacing = selection_config.get('row_spacing', 8)
        
        # Data source combobox (replacing radio buttons for better styling consistency) - MOVED TO TOP
        source_row = QHBoxLayout()
        source_row.setSpacing(selection_row_spacing)
        
        source_label = QLabel("Data Source:")
        source_label.setFont(label_font)
        source_label.setStyleSheet(f"color: rgb({text_color.red()}, {text_color.green()}, {text_color.blue()}); border: none;")
        source_label.setMinimumWidth(label_width)
        source_label.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        source_row.addWidget(source_label)
        
        # Create combobox for data source selection
        self.source_combo = QComboBox()
        self.source_combo.addItem("None")
        self.source_combo.addItem("Active Database")
        self.source_combo.addItem("All Open Databases")
        self.source_combo.addItem("Selected games (Active Database)")
        self.source_combo.addItem("Selected games (All Open Databases)")
        self.source_combo.setCurrentIndex(0)  # Default to "None"
        
        self.source_combo.currentIndexChanged.connect(self._on_source_changed)
        
        # Apply combobox styling using StyleManager (same as player_combo)
        StyleManager.style_comboboxes(
            [self.source_combo],
            self.config,
            combo_text,
            font_family,
            font_size,
            combo_bg,
            combo_border,
            combo_focus,
            selection_bg,
            selection_text,
            border_width=1,
            border_radius=3,
            editable=False
        )
        
        # Set button height to match player combo
        self.source_combo.setMinimumHeight(button_height)
        self.source_combo.setMaximumHeight(button_height)
        
        source_row.addWidget(self.source_combo, 1)  # Use stretch factor like player combo
        source_row.addStretch()
        
        layout.addLayout(source_row)
        
        # Player dropdown row
        player_row = QHBoxLayout()
        player_row.setSpacing(selection_row_spacing)
        
        player_label = QLabel("Player:")
        player_label.setFont(label_font)
        player_label.setStyleSheet(f"color: rgb({text_color.red()}, {text_color.green()}, {text_color.blue()}); border: none;")
        player_label.setMinimumWidth(label_width)
        player_label.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        player_row.addWidget(player_label)
        
        # Player combo box - make non-editable and clickable anywhere to open dropdown
        self.player_combo = QComboBox()
        self.player_combo.currentIndexChanged.connect(self._on_player_selected)
        self.player_combo.activated.connect(self._on_player_activated)  # Fired when user selects from dropdown
        player_row.addWidget(self.player_combo, 1)  # Use stretch factor to make it responsive
        
        # Apply combobox styling using StyleManager
        # StyleManager reads combobox-specific settings (like padding) from centralized config automatically
        StyleManager.style_comboboxes(
            [self.player_combo],
            self.config,
            combo_text,
            font_family,
            font_size,
            combo_bg,
            combo_border,
            combo_focus,
            selection_bg,
            selection_text,
            border_width=1,
            border_radius=3,
            editable=False
        )
        
        # Set button height to match button styling
        self.player_combo.setMinimumHeight(button_height)
        self.player_combo.setMaximumHeight(button_height)

        self._player_pattern_classifier = RegexEditorController(
            self.config,
            case_sensitive=False,
            show_replace=False,
            replacement="",
        )
        self.player_regex_input = RegexPatternLine(
            regex_token_colors(self.config),
            self._player_pattern_classifier.classify,
            object_name="playerRegexPattern",
        )
        self.player_regex_input.setPlaceholderText("Regular expression")
        self.player_regex_input.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.player_regex_input.setVisible(False)
        self.player_regex_input.returnPressed.connect(self._apply_player_regex)
        self._install_player_regex_editor_action()
        self._style_player_regex_input(combo_text, font_family, font_size, combo_bg, combo_border, combo_focus)
        self.player_regex_input.setFixedHeight(int(button_height))
        self.player_regex_input.set_line_metrics(pad_h=self._player_regex_pad_h, border_width=self._player_regex_border_width)
        player_row.addWidget(self.player_regex_input, 1)

        self.player_regex_check = QCheckBox("Regex")
        self.player_regex_check.setToolTip("Match player names with a regular expression.")
        self.player_regex_check.setFont(label_font)
        from app.utils.path_resolver import get_app_resource_path

        StyleManager.style_checkboxes(
            [self.player_regex_check],
            self.config,
            combo_text,
            font_family,
            font_size,
            combo_bg,
            combo_border,
            get_app_resource_path("app/resources/icons/checkmark.svg"),
        )
        self.player_regex_check.toggled.connect(self._on_player_regex_toggled)
        player_row.addWidget(self.player_regex_check)
        self._sync_player_regex_enabled()
        
        # Refresh button removed - dropdown auto-refreshes when databases change
        
        layout.addLayout(player_row)
        
        ph_cfg = player_stats_config.get('placeholder', {})
        act_rgb = ph_cfg.get('text_color', [150, 150, 150])
        act_fs = int(scale_font_size(player_stats_config.get('activity_status_font_size', 10)))
        self._player_stats_activity_label = QLabel()
        self._player_stats_activity_label.setWordWrap(True)
        self._player_stats_activity_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._player_stats_activity_label.setStyleSheet(
            f"color: rgb({int(act_rgb[0])}, {int(act_rgb[1])}, {int(act_rgb[2])});"
            f" font-size: {act_fs}pt; padding: 4px 8px; background: transparent;"
        )
        self._player_stats_activity_label.hide()
        layout.addWidget(self._player_stats_activity_label)
        
        # Store reference to widget
        self.player_selection_widget = container
        
        # Insert at the beginning
        self.content_layout.insertWidget(0, container)
        
        # Add placeholder after player selection (will be shown/hidden as needed)
        self.content_layout.addWidget(self.disabled_placeholder, 0)
        
        # Populate player dropdown if controller is available and source is not None
        # Use QTimer.singleShot to ensure this happens after the UI is fully set up
        if self._stats_controller:
            source_index = self._stats_controller.get_source_selection()
            if source_index != 0:
                QTimer.singleShot(100, lambda: self._stats_controller._schedule_dropdown_update())
    
    def _player_regex_mode(self) -> bool:
        check = getattr(self, "player_regex_check", None)
        return bool(check is not None and check.isChecked())

    def _source_is_none(self) -> bool:
        combo = getattr(self, "source_combo", None)
        if combo is None:
            return True
        try:
            return combo.currentIndex() <= 0
        except RuntimeError:
            return True

    def _sync_player_regex_enabled(self) -> None:
        """A name pattern needs a data source. Until then the field stays inactive."""
        enabled = not self._source_is_none()
        check = getattr(self, "player_regex_check", None)
        field = getattr(self, "player_regex_input", None)
        if check is not None:
            check.setEnabled(enabled)
        if field is not None:
            field.setEnabled(enabled)
        if not enabled:
            self._regex_validation_error = ""

    def _install_player_regex_editor_action(self) -> None:
        editor_cfg = self.config.get("ui", {}).get("dialogs", {}).get("regex_editor", {})
        if not isinstance(editor_cfg, dict):
            editor_cfg = {}
        action_cfg = editor_cfg.get("find_action", {})
        if not isinstance(action_cfg, dict):
            action_cfg = {}
        icon_svg = str(action_cfg.get("icon_svg") or SVG_REGEX)
        tint = action_cfg.get("icon_tint", [200, 200, 200])
        if not isinstance(tint, (list, tuple)) or len(tint) < 3:
            tint = [200, 200, 200]
        px = max(1, int(action_cfg.get("icon_px", 16)))
        icon = QAction(self.player_regex_input)
        icon.setIcon(themed_icon_from_svg(icon_svg, tint))
        icon.setToolTip(str(editor_cfg.get("open_tooltip", "Edit regular expression")))
        icon.triggered.connect(self._open_player_regex_editor)
        icon.setVisible(True)
        self._player_regex_action = icon
        self.player_regex_input.set_editor_action(icon, px)

    def _style_player_regex_input(
        self,
        text_color: List[int],
        font_family: str,
        font_size: float,
        bg_color: List[int],
        border_color: List[int],
        focus_border: List[int],
    ) -> None:
        line_edit = self.config.get("ui", {}).get("styles", {}).get("line_edit", {})
        if not isinstance(line_edit, dict):
            line_edit = {}
        padding = line_edit.get("padding", [8, 4])
        pad_h = int(padding[0]) if isinstance(padding, list) and padding else 8
        border_width = int(line_edit.get("border_width", 1))
        sheet = generate_line_edit_stylesheet(
            self.config,
            text_color,
            font_family,
            font_size,
            bg_color,
            border_color,
            focus_border,
            border_width=border_width,
            border_radius=int(line_edit.get("border_radius", 3)),
            padding=[0, 0],
            hover_border_offset=int(line_edit.get("hover_border_offset", 20)),
            disabled_brightness_factor=float(line_edit.get("disabled_brightness_factor", 0.5)),
        ).replace("QLineEdit", "QPlainTextEdit#playerRegexPattern")
        font = self.player_regex_input.font()
        font.setFamily(font_family)
        font.setPointSizeF(float(font_size))
        self.player_regex_input.set_line_style(sheet, font)
        self._player_regex_pad_h = pad_h
        self._player_regex_border_width = border_width

    def _on_player_regex_toggled(self, checked: bool) -> None:
        """Swap the name list for a pattern field. Stats update when the pattern is applied."""
        self.player_combo.setVisible(not checked)
        self.player_regex_input.setVisible(checked)
        self.player_regex_input.set_highlighting(checked)
        if checked:
            self._apply_player_regex()
            return
        self._regex_validation_error = ""
        if self._stats_controller:
            self._stats_controller.set_player_selection(None)
        self._sync_player_stats_activity_label()

    def _apply_player_regex(self) -> None:
        """Use the pattern for statistics. Invalid patterns stay on the status line."""
        if not self._player_regex_mode() or self._source_is_none():
            return
        pattern = self.player_regex_input.text()
        error = DatabaseSearchService.regex_pattern_error(pattern)
        self._regex_validation_error = error
        if not self._stats_controller:
            self._sync_player_stats_activity_label()
            return
        if error:
            self._stats_controller.set_player_selection(None)
            self._sync_player_stats_activity_label()
            return
        self._stats_controller.set_player_selection(pattern, name_is_regex=True)

    def _open_player_regex_editor(self) -> None:
        if self._source_is_none() or not self.player_regex_input.isEnabled():
            return
        # The selection frame paints a border on every QFrame. Parenting the
        # editor there would draw that border through the dialog.
        result = edit_regex(
            self.config,
            pattern=self.player_regex_input.text(),
            replacement="",
            case_sensitive=False,
            show_replace=False,
            parent=self.window(),
        )
        if result is None:
            return
        self.player_regex_input.setText(result.pattern)
        self.player_regex_input.set_highlighting(True)
        self._apply_player_regex()

    def _on_player_activated(self, index: int) -> None:
        """Handle player selection from dropdown (user clicked on item)."""
        if index < 0:
            return
        self._on_player_selected(index)
    
    def _on_player_selected(self, index: int = -1) -> None:
        """Handle player selection from combo box."""
        if self._player_regex_mode():
            return
        if not self._stats_controller or not hasattr(self, 'player_combo') or not self.player_combo:
            return
        
        # Get selected index if not provided
        if index == -1:
            index = self.player_combo.currentIndex()
        
        if index == -1 or index < 0:
            # Check if there's text in the editable field
            text = self.player_combo.currentText()
            if text and " (" in text:
                # Extract player name from display text
                player_name = text.split(" (")[0].strip()
                if player_name:
                    # Find matching item
                    for i in range(self.player_combo.count()):
                        item_data = self.player_combo.itemData(i)
                        if item_data == player_name:
                            index = i
                            break
                    if index >= 0:
                        # Temporarily disconnect to avoid recursion
                        self.player_combo.currentIndexChanged.disconnect()
                        self.player_combo.setCurrentIndex(index)
                        self.player_combo.currentIndexChanged.connect(self._on_player_selected)
            
            if index == -1 or index < 0:
                # Clear selection - call controller method
                self._stats_controller.set_player_selection(None)
                return
        
        # Get player name from combo box data
        player_name = self.player_combo.itemData(index)
        if not player_name:
            # Fallback: extract from display text
            display_text = self.player_combo.itemText(index)
            if " (" in display_text:
                player_name = display_text.split(" (")[0]
            else:
                player_name = display_text.strip()
        
        # Call controller method to handle player selection
        if player_name:
            self._stats_controller.set_player_selection(player_name)
    
    def _apply_button_styling(self, button: QPushButton, error_pattern_button: bool = False) -> None:
        """Apply standard button styling from config using StyleManager.
        
        Args:
            button: The button to style.
            error_pattern_button: If True, use error_patterns button config instead of default button config.
        """
        ui_config = self.config.get('ui', {})
        detail_config = ui_config.get('panels', {}).get('detail', {})
        player_stats_config = detail_config.get('player_stats', {})
        tabs_config = detail_config.get('tabs', {})
        
        # Get button config - use error_patterns button config if specified, otherwise default button config
        if error_pattern_button:
            error_patterns_config = player_stats_config.get('error_patterns', {})
            button_config = error_patterns_config.get('button', {})
            # Fallback to default button config if error_patterns button config not found
            if not button_config:
                button_config = player_stats_config.get('button', {})
        else:
            button_config = player_stats_config.get('button', {})
        
        # Get base background color from view (pane_background)
        pane_bg = tabs_config.get('pane_background', [40, 40, 45])
        button_height = button_config.get('height', 28)
        border_color = button_config.get('border_color', [60, 60, 65])
        
        # Calculate background offset from button_config if available
        # If button_config has explicit background_color, calculate offset from pane_bg
        button_bg_color = button_config.get('background_color', [50, 50, 55])
        default_background_offset = button_config.get('background_offset', 20)
        background_offset = button_bg_color[0] - pane_bg[0] if button_bg_color[0] > pane_bg[0] else default_background_offset
        
        bg_color_list = [pane_bg[0], pane_bg[1], pane_bg[2]]
        border_color_list = [border_color[0], border_color[1], border_color[2]]
        
        # Calculate minimum width for "View 99999 →" (5 digits) to ensure consistent button widths
        # Get font settings from unified config
        styles_config = ui_config.get('styles', {})
        button_style_config = styles_config.get('button', {})
        from app.utils.font_utils import resolve_font_family, scale_font_size
        font_family = resolve_font_family(button_style_config.get('font_family', 'Helvetica Neue'))
        font_size = scale_font_size(button_style_config.get('font_size', 11))
        button_font = QFont(font_family, int(font_size))
        font_metrics = QFontMetrics(button_font)
        # Calculate width for "View 99999 →" (5 digits) plus padding
        max_text = "View 99999 →"
        text_width = font_metrics.horizontalAdvance(max_text)
        padding = button_style_config.get('padding', 5)
        # Get border width from button config if available, otherwise use default
        border_width = button_config.get('border_width', 1)
        min_button_width = text_width + (padding * 2) + (border_width * 2)
        
        # Apply button styling using StyleManager (uses unified config)
        from app.views.style import StyleManager
        StyleManager.style_buttons(
            [button],
            self.config,
            bg_color_list,
            border_color_list,
            background_offset=background_offset,
            min_height=button_height,
            min_width=min_button_width
        )
        # Set max height manually (StyleManager doesn't support max_height)
        button.setMaximumHeight(button_height)

    @staticmethod
    def _html_escape(s: str) -> str:
        """Escape for use inside HTML content."""
        return (
            s.replace("&", "&amp;")
            .replace("<", "&lt;")
            .replace(">", "&gt;")
            .replace('"', "&quot;")
        )

    def _build_two_line_html(
        self,
        title: str,
        detail: str,
        section_config: Dict[str, Any],
        label_font: QFont,
        value_font: QFont,
        text_color: QColor,
    ) -> str:
        """Build rich-text HTML for the two-line block so the inter-line gap is one fixed margin."""
        fm = QFontMetrics(label_font)
        gap_factor = float(section_config.get("two_line_gap_factor", 0.15))
        gap_px = max(0, int(fm.lineSpacing() * gap_factor))
        r, g, b = text_color.red(), text_color.green(), text_color.blue()
        color = f"rgb({r},{g},{b})"
        font_family = label_font.family()
        size1 = label_font.pointSize() if label_font.pointSize() > 0 else 11
        size2 = value_font.pointSize() if value_font.pointSize() > 0 else 11
        p1 = f'<p style="margin:0; padding:0; font-family:\'{font_family}\'; font-size:{size1}pt; color:{color};">{self._html_escape(title)}</p>'
        if not detail:
            return p1
        margin_top = f"margin-top:{gap_px}px;"
        p2 = f'<p style="margin:0; padding:0; {margin_top} font-family:\'{font_family}\'; font-size:{size2}pt; color:{color};">{self._html_escape(detail)}</p>'
        return p1 + p2

    def _create_two_line_text_column(
        self,
        title_text: str,
        detail_text: str,
        label_font: QFont,
        value_font: QFont,
        text_color: QColor,
        section_config: Dict[str, Any],
        wrap_title: bool = True,
        wrap_detail: bool = False,
    ) -> Tuple[QVBoxLayout, QLabel, QLabel]:
        """Create a single label with two lines (rich text) so the inter-line gap is one fixed CSS margin.
        Row height is capped at two lines so all cards (Games by Performance and Error Patterns) match.
        """
        text_column = QVBoxLayout()
        text_column.setContentsMargins(0, 0, 0, 0)

        fm_title = QFontMetrics(label_font)
        fm_detail = QFontMetrics(value_font)
        gap_factor = float(section_config.get("two_line_gap_factor", 0.15))
        gap_px = max(0, int(fm_title.lineSpacing() * gap_factor))
        two_line_height = fm_title.lineSpacing() + gap_px + fm_detail.lineSpacing()

        html = self._build_two_line_html(
            title_text, detail_text, section_config, label_font, value_font, text_color
        )
        block_label = QLabel()
        block_label.setTextFormat(Qt.TextFormat.RichText)
        block_label.setWordWrap(wrap_title)
        block_label.setText(html)
        block_label.setStyleSheet(
            "border: none; background: transparent; padding: 0; margin: 0;"
        )
        block_label.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        block_label.setFixedHeight(two_line_height)
        text_column.addWidget(block_label)

        return text_column, block_label, block_label
    
    def _create_indicator_item_row(
        self,
        title_text: str,
        detail_text: str,
        indicator_color: List[int],
        label_font: QFont,
        value_font: QFont,
        text_color: QColor,
        bg_color: QColor,
        border_color: QColor,
        section_config: Dict[str, Any],
        button_text: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Create a standardized indicator + two-line-text + button row used by multiple cards."""
        # Layout config
        item_margins = section_config.get("item_margins", [8, 6, 8, 6])
        item_spacing = section_config.get("item_spacing", 8)
        button_column_spacing = section_config.get("button_column_spacing", 8)
        severity_indicator_config = section_config.get("severity_indicator", {})
        indicator_size = severity_indicator_config.get("size", [12, 12])
        indicator_border_radius = severity_indicator_config.get("border_radius", 6)
        indicator_border_width = int(severity_indicator_config.get("border_width", 1))

        # Root item frame
        item = QFrame()
        item.setFrameShape(QFrame.Shape.NoFrame)
        item.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        item.setMinimumWidth(0)
        item.setMaximumWidth(16777215)

        row = QHBoxLayout(item)
        row.setSpacing(button_column_spacing)
        row.setContentsMargins(item_margins[0], item_margins[1], item_margins[2], item_margins[3])
        row.setSizeConstraint(QHBoxLayout.SizeConstraint.SetNoConstraint)

        # Left column: indicator + two-line text
        left_column = QHBoxLayout()
        left_column.setSpacing(item_spacing)
        left_column.setContentsMargins(0, 0, 0, 0)

        indicator = QWidget()
        indicator.setFixedSize(indicator_size[0], indicator_size[1])
        bw = max(0, int(indicator_border_width))
        border_css = (
            f"border: {bw}px solid rgb({border_color.red()}, {border_color.green()}, {border_color.blue()});"
            if bw > 0
            else "border: none;"
        )
        indicator.setStyleSheet(f"""
            QWidget {{
                background-color: rgb({indicator_color[0]}, {indicator_color[1]}, {indicator_color[2]});
                {border_css}
                border-radius: {indicator_border_radius}px;
            }}
        """)
        left_column.addWidget(indicator)

        text_column, title_label, detail_label = self._create_two_line_text_column(
            title_text,
            detail_text,
            label_font,
            value_font,
            text_color,
            section_config,
            wrap_title=True,
            wrap_detail=False,
        )
        text_column.setAlignment(Qt.AlignmentFlag.AlignTop)
        left_column.addLayout(text_column, 1)

        row.addLayout(left_column, 1)

        # Right column: button (optional)
        button: Optional[QPushButton] = None
        if button_text:
            button = QPushButton(button_text)
            self._apply_button_styling(button, error_pattern_button=True)
            button.setSizePolicy(QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Minimum)
            row.addWidget(button, 0, Qt.AlignmentFlag.AlignVCenter)

        return {
            "item": item,
            "button": button,
            "title_label": title_label,
            "detail_label": detail_label,
        }
    
    def _on_source_changed(self, index: int = -1) -> None:
        """Handle data source combobox change."""
        if not self._stats_controller:
            return
        
        # Get selected index if not provided
        if index < 0:
            index = self.source_combo.currentIndex()
        
        # Call controller method to handle source selection.
        # A theme rebuild sets the same source again, and the controller then
        # ignores it. Enable Regex from the combo either way.
        self._stats_controller.set_source_selection(index)
        self._sync_player_regex_enabled()
        self._sync_player_stats_activity_label()
    
    
    def _on_players_ready(self, players_with_analyzed: List[Tuple[str, int, int]]) -> None:
        """Handle players ready from controller signal."""
        # Check if view still exists and combo box is available
        try:
            has_combo_attr = hasattr(self, 'player_combo')
            if not has_combo_attr:
                return
            
            combo_value = getattr(self, 'player_combo', None)
            if combo_value is None:
                return
            
            # Try to access a method to verify the widget is still valid
            try:
                # This will raise RuntimeError if the widget has been deleted
                combo_value.count()
            except RuntimeError:
                return
        except RuntimeError:
            # View might be destroyed
            return
        
        # Temporarily disconnect signal to prevent auto-selection
        try:
            self.player_combo.currentIndexChanged.disconnect()
        except (RuntimeError, TypeError):
            pass
        
        # Store current selection from controller
        current_player = self._stats_controller.get_current_player() if self._stats_controller else None
        current_index = self.player_combo.currentIndex()
        
        # Clear and repopulate dropdown
        try:
            self.player_combo.clear()
        except RuntimeError:
            return
        
        # If no players found, show placeholder and return.
        # A regex selection is not a dropdown name, so a refresh must leave it alone.
        if not players_with_analyzed:
            if self._player_regex_mode():
                self.player_combo.currentIndexChanged.connect(self._on_player_selected)
                return
            # Clear player selection in controller if one was set
            if self._stats_controller and self._stats_controller.get_current_player():
                self._stats_controller.set_player_selection(None)
            # Reconnect signal
            self.player_combo.currentIndexChanged.connect(self._on_player_selected)
            self.player_combo.setCurrentIndex(-1)
            self._stats_recalculation_ui_pending = False
            self._sync_player_stats_activity_label()
            self._clear_stats_sections()
            # Show placeholder indicating no players with at least 2 analyzed games
            placeholder_text = self.player_stats_config.get(
                'placeholder_text_no_analyzed_players',
                'No players with at least 2 analyzed games found in selected database(s).'
            )
            self._set_disabled_placeholder_visible(True, placeholder_text)
            return
        
        # Track if current player still exists and what their new counts are
        current_player_found = False
        current_player_analyzed = 0
        current_player_total = 0
        
        try:
            for player_name, game_count, analyzed_count in players_with_analyzed:
                display_text = f"{player_name} ({analyzed_count} analyzed, {game_count} total)"
                self.player_combo.addItem(display_text, player_name)
                
                if current_player and player_name == current_player and not self._player_regex_mode():
                    current_player_found = True
                    current_player_analyzed = analyzed_count
                    current_player_total = game_count
            
            # Reconnect signal
            self.player_combo.currentIndexChanged.connect(self._on_player_selected)
            
            # Hide placeholder since we have players
            self._set_disabled_placeholder_visible(False)
            
            # Restore selection or update if player still exists
            if current_player_found:
                # Find the index of the current player
                index = self.player_combo.findData(current_player)
                if index != -1:
                    # Temporarily disconnect to avoid triggering selection
                    try:
                        self.player_combo.currentIndexChanged.disconnect()
                    except (RuntimeError, TypeError):
                        pass
                    self.player_combo.setCurrentIndex(index)
                    self.player_combo.currentIndexChanged.connect(self._on_player_selected)
                    
                    # Update the item text silently if counts changed
                    current_text = self.player_combo.currentText()
                    expected_text = f"{current_player} ({current_player_analyzed} analyzed, {current_player_total} total)"
                    if current_text != expected_text:
                        self.player_combo.setItemText(index, expected_text)
            elif current_player and not self._player_regex_mode():
                # Player no longer in list, clear selection
                self.player_combo.setCurrentIndex(-1)
                self._stats_controller.set_player_selection(None) if self._stats_controller else None
                self._stats_recalculation_ui_pending = False
                self._sync_player_stats_activity_label()
                self._set_disabled_placeholder_visible(True, self.placeholder_text_no_player)
                self._clear_stats_sections()
            elif self._player_regex_mode():
                self.player_combo.setCurrentIndex(-1)
            else:
                # No previous selection, ensure combo is empty and show placeholder
                self.player_combo.setCurrentIndex(-1)
                self._set_disabled_placeholder_visible(True, self.placeholder_text_no_player)
        except RuntimeError:
            # View might be destroyed during update
            return
    
    def _on_player_selection_cleared(self) -> None:
        """Handle player selection cleared from controller."""
        if hasattr(self, 'player_combo') and self.player_combo:
            try:
                self.player_combo.currentIndexChanged.disconnect()
            except (RuntimeError, TypeError):
                pass
            self.player_combo.setCurrentIndex(-1)
            self.player_combo.currentIndexChanged.connect(self._on_player_selected)
        self._stats_recalculation_ui_pending = False
        self._sync_player_stats_activity_label()
        self._clear_stats_sections()
        if self._source_is_none():
            self._regex_validation_error = ""
            self._set_disabled_placeholder_visible(True, self.placeholder_text_no_source)
            return
        if self._player_regex_mode() and self._regex_validation_error:
            self._set_disabled_placeholder_visible(False)
            return
        self._set_disabled_placeholder_visible(True, self.placeholder_text_no_player)
    
    def _on_source_selection_changed(self, index: int) -> None:
        """Handle source selection changed from controller."""
        if index == 0:
            # "None" selected - clear player dropdown and stats
            if hasattr(self, 'player_combo') and self.player_combo:
                try:
                    self.player_combo.currentIndexChanged.disconnect()
                except (RuntimeError, TypeError):
                    pass
                self.player_combo.clear()
                self.player_combo.currentIndexChanged.connect(self._on_player_selected)
            self._clear_stats_sections()
            self._set_disabled_placeholder_visible(True, self.placeholder_text_no_source)
        else:
            # Show loading placeholder to prevent layout shift while dropdown is being populated
            loading_text = self.player_stats_config.get(
                'placeholder_text_loading',
                'Loading players...'
            )
            self._set_disabled_placeholder_visible(True, loading_text)
        self._sync_player_regex_enabled()
        self._sync_player_stats_activity_label()
    
    
    def _create_overview_widget(self, stats: "AggregatedPlayerStats",
                               text_color: QColor, label_font: QFont, value_font: QFont,
                               bg_color: QColor, border_color: QColor,
                               widgets_config: Dict[str, Any]) -> QWidget:
        """Create overview statistics widget."""
        border_radius = widgets_config.get('border_radius', 5)
        section_margins = widgets_config.get('section_margins', [10, 10, 10, 10])
        section_spacing = widgets_config.get('section_spacing', 8)
        grid_spacing = widgets_config.get('grid_spacing', 5)
        
        widget = QWidget()
        widget.setStyleSheet(f"""
            QWidget {{
                background-color: rgb({bg_color.red()}, {bg_color.green()}, {bg_color.blue()});
                border: 1px solid rgb({border_color.red()}, {border_color.green()}, {border_color.blue()});
                border-radius: {border_radius}px;
            }}
        """)
        
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(section_margins[0], section_margins[1], section_margins[2], section_margins[3])
        layout.setSpacing(section_spacing)
        
        # Statistics grid
        # Use 3 columns: labels (left), stretch (flexible space), values (right)
        grid = QGridLayout()
        grid.setSpacing(grid_spacing)
        # Make columns responsive to width - label column takes minimum needed, stretch column is flexible, value column fixed
        ui_config = self.config.get('ui', {})
        panel_config = ui_config.get('panels', {}).get('detail', {})
        player_stats_config = panel_config.get('player_stats', {})
        grid_config = player_stats_config.get('grid', {})
        label_col_min_width = grid_config.get('label_column_minimum_width', 150)
        value_col_min_width = grid_config.get('value_column_minimum_width', 100)
        grid.setColumnStretch(0, 0)  # Label column - no stretch, use minimum width
        grid.setColumnStretch(1, 1)  # Stretch column - flexible space between labels and values (will shrink first)
        grid.setColumnStretch(2, 0)  # Value column - no stretch, use minimum width
        # Use preferred width hints instead of minimum widths to allow shrinking when needed
        # The stretch column will collapse first when width is reduced
        grid.setColumnMinimumWidth(0, 0)  # Allow labels to shrink if needed
        grid.setColumnMinimumWidth(1, 0)  # No minimum for stretch column - this will collapse first
        grid.setColumnMinimumWidth(2, 0)  # Allow values to shrink if needed
        
        # Allow widget to expand horizontally to use available space
        # This ensures KPIs can move to the left when width is reduced
        # Overview is a compact KPI block; it should never absorb leftover viewport height.
        widget.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        # Set minimum width to 0 to allow proper shrinking
        widget.setMinimumWidth(0)
        
        # Total Games
        self._add_stat_row(grid, 0, "Total Games:", str(stats.total_games), label_font, value_font, text_color)
        # Win Rate
        self._add_stat_row(grid, 1, "Win Rate:", f"{stats.win_rate:.1f}%", label_font, value_font, text_color)
        # Wins/Draws/Losses
        self._add_stat_row(grid, 2, "Record:", f"{stats.wins}-{stats.draws}-{stats.losses}", label_font, value_font, text_color)
        # Average Accuracy (include per-game min/max if available)
        accuracy = stats.player_stats.accuracy if stats.player_stats.accuracy is not None else 0.0
        min_acc = getattr(stats, "min_accuracy", None)
        max_acc = getattr(stats, "max_accuracy", None)
        if min_acc is not None and max_acc is not None and stats.analyzed_games > 1:
            accuracy_text = f"{accuracy:.1f}% (Min: {min_acc:.1f}%, Max: {max_acc:.1f}%)"
        else:
            accuracy_text = f"{accuracy:.1f}%"
        self._add_stat_row(
            grid, 3, "Average Accuracy:", accuracy_text, label_font, value_font, text_color,
            kpi_id="accuracy", kpi_value=float(accuracy), kpi_display=f"{accuracy:.1f}%",
        )
        # Estimated Elo
        est_elo = stats.player_stats.estimated_elo if stats.player_stats.estimated_elo is not None else 0
        self._add_stat_row(
            grid, 4, "Estimated Elo:", str(est_elo), label_font, value_font, text_color,
            kpi_id="estimated_elo", kpi_value=float(est_elo), kpi_display=str(est_elo),
        )
        # Average CPL (include per-game min/max if available)
        avg_cpl = stats.player_stats.average_cpl if stats.player_stats.average_cpl is not None else 0.0
        min_acpl = getattr(stats, "min_acpl", None)
        max_acpl = getattr(stats, "max_acpl", None)
        if min_acpl is not None and max_acpl is not None and stats.analyzed_games > 1:
            cpl_text = f"{avg_cpl:.1f} (Min: {min_acpl:.1f}, Max: {max_acpl:.1f})"
        else:
            cpl_text = f"{avg_cpl:.1f}"
        self._add_stat_row(
            grid, 5, "Average CPL:", cpl_text, label_font, value_font, text_color,
            kpi_id="average_cpl", kpi_value=float(avg_cpl), kpi_display=f"{avg_cpl:.1f}",
        )
        # Best Move % (include per-game min/max if available)
        best_move_pct = stats.player_stats.best_move_percentage if stats.player_stats.best_move_percentage is not None else 0.0
        min_best = getattr(stats, "min_best_move_pct", None)
        max_best = getattr(stats, "max_best_move_pct", None)
        if min_best is not None and max_best is not None and stats.analyzed_games > 1:
            best_text = f"{best_move_pct:.1f}% (Min: {min_best:.1f}%, Max: {max_best:.1f}%)"
        else:
            best_text = f"{best_move_pct:.1f}%"
        self._add_stat_row(grid, 6, "Best Move %:", best_text, label_font, value_font, text_color)
        # Top 3 Move % (include per-game min/max if available)
        top3_move_pct = stats.player_stats.top3_move_percentage if stats.player_stats.top3_move_percentage is not None else 0.0
        min_top3 = getattr(stats, "min_top3_move_pct", None)
        max_top3 = getattr(stats, "max_top3_move_pct", None)
        if min_top3 is not None and max_top3 is not None and stats.analyzed_games > 1:
            top3_text = f"{top3_move_pct:.1f}% (Min: {min_top3:.1f}%, Max: {max_top3:.1f}%)"
        else:
            top3_text = f"{top3_move_pct:.1f}%"
        self._add_stat_row(grid, 7, "Top 3 Move %:", top3_text, label_font, value_font, text_color)
        # Blunder Rate (include per-game min/max if available)
        blunder_rate = stats.player_stats.blunder_rate if stats.player_stats.blunder_rate is not None else 0.0
        min_blunder = getattr(stats, "min_blunder_rate", None)
        max_blunder = getattr(stats, "max_blunder_rate", None)
        if min_blunder is not None and max_blunder is not None and stats.analyzed_games > 1:
            blunder_text = f"{blunder_rate:.1f}% (Min: {min_blunder:.1f}%, Max: {max_blunder:.1f}%)"
        else:
            blunder_text = f"{blunder_rate:.1f}%"
        self._add_stat_row(
            grid, 8, "Blunder Rate:", blunder_text, label_font, value_font, text_color,
            kpi_id="blunder_rate", kpi_value=float(blunder_rate), kpi_display=f"{blunder_rate:.1f}%",
        )
        clock_stats = getattr(stats, "clock_stats", None)
        clock_cfg = player_stats_config["clock_stats"]
        if clock_stats is not None and clock_stats.games_with_clock >= int(clock_cfg["min_games_with_clock"]):
            labels = clock_cfg["labels"]
            self._add_stat_row(
                grid, 9, f"{labels['games_with_clock']}:", str(clock_stats.games_with_clock),
                label_font, value_font, text_color,
            )
            if clock_stats.critical_accuracy is not None:
                critical_text = f"{clock_stats.critical_accuracy:.1f}%"
                self._add_stat_row(
                    grid, 10, f"{labels['critical_accuracy']}:", critical_text,
                    label_font, value_font, text_color,
                )
        
        # The grid itself has a stretch column between labels and values for flexible spacing
        # The grid widget will expand to fill available space, and the stretch column will shrink when width is reduced
        # Create a widget to hold the grid that can expand
        grid_widget = QWidget()
        # Remove any default styling that might add borders
        grid_widget.setStyleSheet("QWidget { border: none; background: transparent; }")
        grid_widget.setLayout(grid)
        grid_widget.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        # Set minimum width to 0 so it can shrink when needed
        grid_widget.setMinimumWidth(0)
        
        layout.addWidget(grid_widget)  # Grid widget expands to fill available space
        
        return widget

    def _apply_tree_height_control_icons(
        self,
        *,
        decrease_btn: QToolButton,
        increase_btn: QToolButton,
        tint_rgb: List[int],
        zoom_in_svg: str,
        zoom_out_svg: str,
        icon_px: int,
        button_style_cfg: Dict[str, Any],
    ) -> None:
        for b in (decrease_btn, increase_btn):
            b.setText("")
            b.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
            b.setIconSize(QSize(icon_px, icon_px))
            b.setAutoRaise(False)

        # Style: match other Player Stats buttons (hover/pressed/disabled) using config.
        try:
            bg = button_style_cfg.get("background_color", [50, 50, 55])
            hover_bg = button_style_cfg.get("hover_background_color", bg)
            border = button_style_cfg.get("border_color", [60, 60, 65])
            border_w = int(button_style_cfg.get("border_width", 1))
            radius = int(button_style_cfg.get("border_radius", 4))
            pad = button_style_cfg.get("padding", [6, 4])
            pad_h = int(pad[0]) if isinstance(pad, list) and len(pad) >= 1 else 6
            pad_v = int(pad[1]) if isinstance(pad, list) and len(pad) >= 2 else 4
            hover_text = button_style_cfg.get("hover_text_color", tint_rgb)

            bg_rgb = f"rgb({int(bg[0])}, {int(bg[1])}, {int(bg[2])})"
            hover_bg_rgb = f"rgb({int(hover_bg[0])}, {int(hover_bg[1])}, {int(hover_bg[2])})"
            border_rgb = f"rgb({int(border[0])}, {int(border[1])}, {int(border[2])})"
            hover_text_rgb = f"rgb({int(hover_text[0])}, {int(hover_text[1])}, {int(hover_text[2])})"

            ss = "\n".join(
                [
                    "QToolButton {",
                    f"  background-color: {bg_rgb};",
                    f"  border: {border_w}px solid {border_rgb};",
                    f"  border-radius: {radius}px;",
                    f"  padding: {pad_v}px {pad_h}px;",
                    "}",
                    "QToolButton:hover {",
                    f"  background-color: {hover_bg_rgb};",
                    f"  color: {hover_text_rgb};",
                    "}",
                    "QToolButton:pressed {",
                    f"  background-color: {hover_bg_rgb};",
                    "}",
                    "QToolButton:disabled {",
                    "  opacity: 0.45;",
                    "}",
                ]
            )
            decrease_btn.setStyleSheet(ss)
            increase_btn.setStyleSheet(ss)
        except Exception:
            pass

        decrease_btn.setIcon(themed_icon_from_svg(zoom_out_svg, tint_rgb))
        increase_btn.setIcon(themed_icon_from_svg(zoom_in_svg, tint_rgb))

    def _create_top_games_widget(self, stats: "AggregatedPlayerStats",
                                 text_color: QColor, label_font: QFont, value_font: QFont,
                                 bg_color: QColor, border_color: QColor,
                                 widgets_config: Dict[str, Any]) -> QWidget:
        """Create 'Games by Performance' widget with Best/Worst sub-cards and View buttons."""
        widget = QWidget()
        border_radius = widgets_config.get('border_radius', 5)
        section_margins = widgets_config.get('section_margins', [10, 10, 10, 10])
        section_spacing = widgets_config.get('section_spacing', 8)

        widget.setStyleSheet(f"""
            QWidget {{
                background-color: rgb({bg_color.red()}, {bg_color.green()}, {bg_color.blue()});
                border: 1px solid rgb({border_color.red()}, {border_color.green()}, {border_color.blue()});
                border-radius: {border_radius}px;
            }}
        """)

        layout = QVBoxLayout(widget)
        # Match error patterns card: ensure bottom padding is at least top padding
        bottom_margin = max(section_margins[1], section_margins[3])
        layout.setContentsMargins(section_margins[0], section_margins[1], section_margins[2], bottom_margin)
        layout.setSpacing(section_spacing)

        # Store reference for responsive handling
        self._top_games_widget = widget
        self._top_games_items = []

        # Determine how many best/worst games are available (may be less than configured max)
        best_count = 0
        worst_count = 0
        best_min_acc: Optional[float] = None
        best_max_acc: Optional[float] = None
        worst_min_acc: Optional[float] = None
        worst_max_acc: Optional[float] = None

        ui_config = self.config.get('ui', {})
        panel_config = ui_config.get('panels', {}).get('detail', {})
        player_stats_config = panel_config.get('player_stats', {})
        error_patterns_config = player_stats_config.get('error_patterns', {})
        top_games_config = player_stats_config.get('top_games', {})
        max_best = int(top_games_config.get('max_best', 3))
        max_worst = int(top_games_config.get('max_worst', 3))

        if self._stats_controller and stats:
            try:
                best_count, best_min_acc, best_max_acc = self._stats_controller.get_top_best_games_summary(max_best)
                worst_count, worst_min_acc, worst_max_acc = self._stats_controller.get_top_worst_games_summary(max_worst, max_best)
            except Exception:
                best_count = 0
                worst_count = 0
                best_min_acc = best_max_acc = None
                worst_min_acc = worst_max_acc = None

        # Reuse the exact layout pattern of error pattern items, including indicator dots.
        # Best games sub-card
        severity_indicator_config = error_patterns_config.get('severity_indicator', {})
        severity_colors_config = severity_indicator_config.get('colors', {})
        # Use a "low" (typically greenish) severity color for best games
        best_color = severity_colors_config.get('low', [120, 200, 120])
        indicator_size = severity_indicator_config.get('size', [12, 12])
        indicator_border_radius = severity_indicator_config.get('border_radius', 6)

        if best_min_acc is not None and best_max_acc is not None:
            best_detail_text = (
                f"(lowest CPL, Accuracy {best_min_acc:.1f}–{best_max_acc:.1f}%, {best_count} game(s))"
            )
        else:
            best_detail_text = f"(lowest CPL, {best_count} game(s))"
        best_button_text = f"View {best_count} →" if best_count > 0 else "View →"

        best_row_data = self._create_indicator_item_row(
            title_text="Best Games",
            detail_text=best_detail_text,
            indicator_color=best_color,
            label_font=label_font,
            value_font=value_font,
            text_color=text_color,
            bg_color=bg_color,
            border_color=border_color,
            section_config=error_patterns_config,
            button_text=best_button_text,
        )
        best_item = best_row_data["item"]
        best_button = best_row_data["button"]

        if best_count > 0 and self._on_open_best_games_in_search_results:
            best_button.clicked.connect(lambda checked=False: self._on_open_best_games_in_search_results())
        else:
            best_button.setEnabled(False)
        layout.addWidget(best_item)
        # Register for responsive button visibility updates
        self._top_games_items.append({'button': best_button})

        # Worst games sub-card
        # Use the "critical" (red) severity color for worst games
        worst_color = severity_colors_config.get('critical', [255, 100, 100])

        if worst_min_acc is not None and worst_max_acc is not None:
            worst_detail_text = (
                f"(highest CPL, Accuracy {worst_min_acc:.1f}–{worst_max_acc:.1f}%, {worst_count} game(s))"
            )
        else:
            worst_detail_text = f"(highest CPL, {worst_count} game(s))"
        worst_button_text = f"View {worst_count} →" if worst_count > 0 else "View →"

        worst_row_data = self._create_indicator_item_row(
            title_text="Worst Games",
            detail_text=worst_detail_text,
            indicator_color=worst_color,
            label_font=label_font,
            value_font=value_font,
            text_color=text_color,
            bg_color=bg_color,
            border_color=border_color,
            section_config=error_patterns_config,
            button_text=worst_button_text,
        )
        worst_item = worst_row_data["item"]
        worst_button = worst_row_data["button"]

        if worst_count > 0 and self._on_open_worst_games_in_search_results:
            worst_button.clicked.connect(lambda checked=False: self._on_open_worst_games_in_search_results())
        else:
            worst_button.setEnabled(False)
        layout.addWidget(worst_item)
        # Register for responsive button visibility updates
        self._top_games_items.append({'button': worst_button})
        # Add a tiny spacer after the last sub-card so buttons don't visually touch the outer border
        layout.addSpacing(2)

        # Initial responsive update
        QTimer.singleShot(0, self._update_top_games_visibility)

        return widget

    def _clock_time_text(self, seconds: Optional[float]) -> str:
        from app.services.clock_time_service import format_clock_time

        return format_clock_time(seconds, self.config["clock_time"])

    def _create_clock_section_shell(
        self,
        bg_color: QColor,
        border_color: QColor,
        widgets_config: Dict[str, Any],
    ) -> Tuple[QWidget, QVBoxLayout]:
        border_radius = widgets_config["border_radius"]
        section_margins = widgets_config["section_margins"]
        section_spacing = widgets_config["section_spacing"]
        widget = QWidget()
        widget.setStyleSheet(
            f"""
            QWidget {{
                background-color: rgb({bg_color.red()}, {bg_color.green()}, {bg_color.blue()});
                border: 1px solid rgb({border_color.red()}, {border_color.green()}, {border_color.blue()});
                border-radius: {border_radius}px;
            }}
            """
        )
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(
            section_margins[0], section_margins[1], section_margins[2], section_margins[3]
        )
        layout.setSpacing(section_spacing)
        widget.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        widget.setMinimumWidth(0)
        return widget, layout

    def _clock_habits_grid(self, widgets_config: Dict[str, Any], *, indent: bool) -> QGridLayout:
        grid = QGridLayout()
        grid.setSpacing(widgets_config["grid_spacing"])
        grid.setColumnStretch(1, 1)
        if indent:
            grid.setContentsMargins(int(widgets_config["group_indent"]), 0, 0, 0)
        return grid

    def _add_clock_habits_group_header(
        self,
        layout: QVBoxLayout,
        title: str,
        label_font: QFont,
        header_color: QColor,
        border_color: QColor,
        widgets_config: Dict[str, Any],
    ) -> None:
        layout.addSpacing(int(widgets_config["section_spacing"]))
        header = QLabel(title)
        header_font = QFont(label_font)
        header_font.setBold(True)
        header.setFont(header_font)
        header.setStyleSheet(
            f"color: rgb({header_color.red()}, {header_color.green()}, {header_color.blue()}); "
            "border: none; background: transparent;"
        )
        layout.addWidget(header)
        rule = QFrame()
        rule.setFrameShape(QFrame.Shape.HLine)
        rule.setFixedHeight(1)
        rule.setStyleSheet(
            f"background-color: rgb({border_color.red()}, {border_color.green()}, {border_color.blue()}); "
            "border: none;"
        )
        layout.addWidget(rule)

    def _clock_habits_phase_table(
        self,
        clock_stats: Any,
        phase_labels: Dict[str, Any],
        labels: Dict[str, Any],
        text_color: QColor,
        header_color: QColor,
        label_font: QFont,
        value_font: QFont,
        widgets_config: Dict[str, Any],
    ) -> QGridLayout:
        grid = QGridLayout()
        grid.setSpacing(widgets_config["grid_spacing"])
        grid.setContentsMargins(int(widgets_config["group_indent"]), 0, 0, 0)
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1)
        grid.setColumnStretch(2, 1)

        header_font = QFont(label_font)
        header_font.setBold(True)
        headers = (
            (0, "", Qt.AlignmentFlag.AlignLeft),
            (1, str(labels["player_phase_time"]), Qt.AlignmentFlag.AlignRight),
            (2, str(labels["opponent_phase_time"]), Qt.AlignmentFlag.AlignRight),
        )
        for column, text, alignment in headers:
            header = QLabel(text)
            header.setFont(header_font)
            header.setStyleSheet(
                f"color: rgb({header_color.red()}, {header_color.green()}, {header_color.blue()}); "
                "border: none; background: transparent;"
            )
            header.setAlignment(alignment | Qt.AlignmentFlag.AlignVCenter)
            grid.addWidget(header, 0, column)

        for row, phase_id in enumerate(("opening", "middlegame", "endgame"), start=1):
            phase = QLabel(str(phase_labels[phase_id]))
            phase.setFont(label_font)
            phase.setStyleSheet(
                f"color: rgb({text_color.red()}, {text_color.green()}, {text_color.blue()}); "
                "border: none; background: transparent;"
            )
            phase.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
            grid.addWidget(phase, row, 0)

            values = (
                self._clock_time_text(clock_stats.phase_move_seconds[phase_id]),
                self._clock_time_text(clock_stats.opponent_phase_move_seconds[phase_id]),
            )
            for column, text in enumerate(values, start=1):
                value = QLabel(text)
                value.setFont(value_font)
                value.setStyleSheet(
                    f"color: rgb({text_color.red()}, {text_color.green()}, {text_color.blue()}); "
                    "border: none; background: transparent;"
                )
                value.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                grid.addWidget(value, row, column)
        return grid

    def _create_clock_habits_widget(
        self,
        clock_stats: Any,
        text_color: QColor,
        header_color: QColor,
        label_font: QFont,
        value_font: QFont,
        bg_color: QColor,
        border_color: QColor,
        widgets_config: Dict[str, Any],
    ) -> QWidget:
        widget, layout = self._create_clock_section_shell(bg_color, border_color, widgets_config)
        clock_cfg = self.player_stats_config["clock_stats"]
        labels = clock_cfg["labels"]
        phase_labels = clock_cfg["phase_labels"]
        summary = self._clock_habits_grid(widgets_config, indent=False)
        self._add_stat_row(
            summary, 0, f"{labels['median_move_time']}:",
            self._clock_time_text(clock_stats.median_move_seconds),
            label_font, value_font, text_color,
        )
        missing = self.config["clock_time"]["missing_value"]
        fast = clock_stats.fast_move_share
        self._add_stat_row(
            summary, 1, f"{labels['fast_moves']}:",
            missing if fast is None else f"{fast:.1f}%",
            label_font, value_font, text_color,
        )
        long_share = clock_stats.long_think_share
        self._add_stat_row(
            summary, 2, f"{labels['long_thinks']}:",
            missing if long_share is None else f"{long_share:.1f}%",
            label_font, value_font, text_color,
        )
        layout.addLayout(summary)

        self._add_clock_habits_group_header(
            layout,
            str(labels["time_use_by_phase"]),
            label_font,
            header_color,
            border_color,
            widgets_config,
        )
        layout.addLayout(
            self._clock_habits_phase_table(
                clock_stats,
                phase_labels,
                labels,
                text_color,
                header_color,
                label_font,
                value_font,
                widgets_config,
            )
        )

        if clock_stats.accuracy_by_time_control:
            self._add_clock_habits_group_header(
                layout,
                str(labels["accuracy_by_time_control"]),
                label_font,
                header_color,
                border_color,
                widgets_config,
            )
            controls = self._clock_habits_grid(widgets_config, indent=True)
            for row, (tc_label, accuracy, games) in enumerate(clock_stats.accuracy_by_time_control):
                self._add_stat_row(
                    controls, row, f"{tc_label}:", f"{accuracy:.1f}% ({games})",
                    label_font, value_font, text_color,
                )
            layout.addLayout(controls)
        return widget

    def _create_significant_moves_widget(
        self,
        stats: "AggregatedPlayerStats",
        text_color: QColor,
        label_font: QFont,
        value_font: QFont,
        bg_color: QColor,
        border_color: QColor,
        widgets_config: Dict[str, Any],
    ) -> QWidget:
        """Create 'Significant Moves' widget with Brilliant, Misses, and Blunders rows and View buttons."""
        widget = QWidget()
        border_radius = widgets_config.get("border_radius", 5)
        section_margins = widgets_config.get("section_margins", [10, 10, 10, 10])
        section_spacing = widgets_config.get("section_spacing", 8)

        widget.setStyleSheet(
            f"""
            QWidget {{
                background-color: rgb({bg_color.red()}, {bg_color.green()}, {bg_color.blue()});
                border: 1px solid rgb({border_color.red()}, {border_color.green()}, {border_color.blue()});
                border-radius: {border_radius}px;
            }}
        """
        )

        layout = QVBoxLayout(widget)
        bottom_margin = max(section_margins[1], section_margins[3])
        layout.setContentsMargins(
            section_margins[0], section_margins[1], section_margins[2], bottom_margin
        )
        layout.setSpacing(section_spacing)

        ui_config = self.config.get("ui", {})
        panel_config = ui_config.get("panels", {}).get("detail", {})
        player_stats_config = panel_config.get("player_stats", {})
        significant_config = player_stats_config.get("significant_moves", {})
        brilliant_config = significant_config.get("brilliant_moves") or player_stats_config.get("brilliant_moves", {})
        misses_config = significant_config.get("misses", {})
        blunders_config = significant_config.get("blunders", {})

        total_moves = 0
        if stats and getattr(stats, "player_stats", None):
            total_moves = (stats.player_stats.total_moves or 0)

        error_patterns_config = player_stats_config.get("error_patterns", {})
        summary_config = panel_config.get("summary", {})
        summary_colors = summary_config.get("colors", {})

        def add_row(
            title: str,
            stats_count: int,
            list_count: int,
            color_key: str,
            color_fallback: List[int],
            callback: Optional[Callable[[], None]],
        ) -> None:
            pct = (stats_count / total_moves * 100.0) if total_moves > 0 else 0.0
            detail_text = f"{list_count} listed ({pct:.1f}% of moves)"
            color = summary_colors.get(color_key, color_fallback)
            row_data = self._create_indicator_item_row(
                title_text=title,
                detail_text=detail_text,
                indicator_color=color,
                label_font=label_font,
                value_font=value_font,
                text_color=text_color,
                bg_color=bg_color,
                border_color=border_color,
                section_config=error_patterns_config,
                button_text="View →",
            )
            item = row_data["item"]
            button = row_data["button"]
            if list_count > 0 and callback:
                button.setText(f"View {list_count} →")
                button.clicked.connect(lambda checked=False, c=callback: c())
            else:
                button.setEnabled(False)
            layout.addWidget(item)
            layout.addSpacing(2)

        # Brilliant — use aggregated counts for the row label; full scan runs only when the user clicks View.
        stats_brilliant = (stats.player_stats.brilliant_moves or 0) if stats and getattr(stats, "player_stats", None) else 0
        max_brilliant = int(brilliant_config.get("max_moves", 999))
        list_brilliant = min(stats_brilliant, max_brilliant) if max_brilliant > 0 else 0
        add_row("Brilliant Moves", stats_brilliant, list_brilliant, "brilliant", [255, 215, 0], self._on_open_brilliant_moves_in_search_results)

        # Misses
        stats_misses = (stats.player_stats.misses or 0) if stats and getattr(stats, "player_stats", None) else 0
        max_misses = int(misses_config.get("max_moves", 999))
        list_misses = min(stats_misses, max_misses) if max_misses > 0 else 0
        add_row("Misses", stats_misses, list_misses, "miss", [200, 100, 255], self._on_open_misses_in_search_results)

        # Blunders
        stats_blunders = (stats.player_stats.blunders or 0) if stats and getattr(stats, "player_stats", None) else 0
        max_blunders = int(blunders_config.get("max_moves", 999))
        list_blunders = min(stats_blunders, max_blunders) if max_blunders > 0 else 0
        add_row("Blunders", stats_blunders, list_blunders, "blunder", [255, 100, 100], self._on_open_blunders_in_search_results)

        clock_stats = getattr(stats, "clock_stats", None) if stats else None
        clock_cfg = player_stats_config["clock_stats"]
        if clock_stats is not None and clock_stats.games_with_remaining >= int(clock_cfg["min_games_with_clock"]):
            pressure_cfg = significant_config["pressure_blunders"]
            stats_pressure = int(clock_stats.pressure_blunders)
            max_pressure = int(pressure_cfg["max_moves"])
            list_pressure = min(stats_pressure, max_pressure) if max_pressure > 0 else 0
            add_row(
                str(clock_cfg["labels"]["pressure_blunders"]),
                stats_pressure,
                list_pressure,
                "blunder",
                [255, 100, 100],
                self._on_open_pressure_blunders_in_search_results,
            )

        return widget

    def _create_accuracy_distribution_widget(
        self,
        stats: "AggregatedPlayerStats",
        text_color: QColor,
    ) -> QWidget:
        """Chart only (no bordered container), matching accuracy progression time-series layout."""
        from app.views.widgets.accuracy_distribution_chart_widget import (
            AccuracyDistributionChartWidget,
        )

        dist_widget = AccuracyDistributionChartWidget(
            self.config, getattr(stats, "accuracy_values", []), text_color, None
        )
        self._accuracy_distribution_widget = dist_widget
        return dist_widget
    
    def _create_move_accuracy_widget(self, stats: "AggregatedPlayerStats",
                                    text_color: QColor, label_font: QFont, value_font: QFont,
                                    bg_color: QColor, border_color: QColor,
                                    widgets_config: Dict[str, Any]) -> QWidget:
        """Create move accuracy widget with pie chart and percentages for all move classifications."""
        border_radius = widgets_config.get('border_radius', 5)
        section_margins = widgets_config.get('section_margins', [10, 10, 10, 10])
        section_spacing = widgets_config.get('section_spacing', 8)
        grid_spacing = widgets_config.get('grid_spacing', 5)
        
        widget = QWidget()
        widget.setStyleSheet(f"""
            QWidget {{
                background-color: rgb({bg_color.red()}, {bg_color.green()}, {bg_color.blue()});
                border: 1px solid rgb({border_color.red()}, {border_color.green()}, {border_color.blue()});
                border-radius: {border_radius}px;
            }}
        """)
        
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(section_margins[0], section_margins[1], section_margins[2], section_margins[3])
        layout.setSpacing(section_spacing)
        
        player_stats = stats.player_stats
        total_moves = player_stats.total_moves if player_stats.total_moves else 0
        
        if total_moves > 0:
            # Create horizontal layout for pie chart and stats grid
            content_layout = QHBoxLayout()
            content_layout.setSpacing(section_spacing)
            content_layout.setContentsMargins(0, 0, 0, 0)  # No margins to allow full expansion
            
            # Pie chart on the left
            pie_data = {
                'Book Move': player_stats.book_moves if player_stats.book_moves else 0,
                'Brilliant': player_stats.brilliant_moves if player_stats.brilliant_moves else 0,
                'Best Move': player_stats.best_moves if player_stats.best_moves else 0,
                'Good Move': player_stats.good_moves if player_stats.good_moves else 0,
                'Inaccuracy': player_stats.inaccuracies if player_stats.inaccuracies else 0,
                'Mistake': player_stats.mistakes if player_stats.mistakes else 0,
                'Miss': player_stats.misses if player_stats.misses else 0,
                'Blunder': player_stats.blunders if player_stats.blunders else 0,
            }

            ui_config = self.config.get('ui', {})
            panel_config = ui_config.get('panels', {}).get('detail', {})
            player_stats_config = panel_config.get('player_stats', {})
            mcp_opts = player_stats_config.get('move_classification_pie')

            pie_chart = PieChartWidget(
                self.config,
                classification_pie_options=mcp_opts if isinstance(mcp_opts, dict) else None,
            )
            pie_chart.set_data(pie_data)
            pie_chart.set_opponent_data(getattr(stats, 'opponent_move_classification', None))
            # Allow pie chart to expand when legend is hidden
            pie_chart.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
            # Store reference for responsive width handling
            self._pie_chart_widget = pie_chart
            content_layout.addWidget(pie_chart, 1)  # Give it stretch factor
            
            # Statistics grid on the right
            grid = QGridLayout()
            grid.setSpacing(grid_spacing)
            summary_config = panel_config.get('summary', {})
            grid_config = player_stats_config.get('grid', {})
            
            # Get colors from summary config (same as game summary view)
            colors_config = summary_config.get('colors', {})
            
            # Get color indicator size from summary widgets config (same as game summary view)
            summary_widgets_config = summary_config.get('widgets', {})
            color_indicator_size = summary_widgets_config.get('color_indicator_size', [12, 12])
            
            value_col_min_width = grid_config.get('value_column_minimum_width', 100)
            grid.setColumnStretch(0, 0)  # Color indicator + Label column (combined)
            grid.setColumnStretch(1, 0)  # Value column
            grid.setColumnMinimumWidth(0, 0)  # No minimum - let content determine width
            grid.setColumnMinimumWidth(1, value_col_min_width)
            
            row = 0
            # Book Moves
            book_pct = (player_stats.book_moves / total_moves * 100) if player_stats.book_moves else 0.0
            book_color = colors_config.get('book_move', [150, 150, 150])
            self._add_stat_row_with_color(grid, row, "Book Move:", f"{book_pct:.1f}%", book_color, color_indicator_size, border_color, label_font, value_font, text_color)
            row += 1
            
            # Brilliant Moves
            brilliant_pct = (player_stats.brilliant_moves / total_moves * 100) if player_stats.brilliant_moves else 0.0
            brilliant_color = colors_config.get('brilliant', [255, 215, 0])
            self._add_stat_row_with_color(grid, row, "Brilliant:", f"{brilliant_pct:.1f}%", brilliant_color, color_indicator_size, border_color, label_font, value_font, text_color)
            row += 1
            
            # Best Moves
            best_pct = (player_stats.best_moves / total_moves * 100) if player_stats.best_moves else 0.0
            best_color = colors_config.get('best_move', [100, 255, 100])
            self._add_stat_row_with_color(grid, row, "Best Move:", f"{best_pct:.1f}%", best_color, color_indicator_size, border_color, label_font, value_font, text_color)
            row += 1
            
            # Good Moves
            good_pct = (player_stats.good_moves / total_moves * 100) if player_stats.good_moves else 0.0
            good_color = colors_config.get('good_move', [150, 255, 150])
            self._add_stat_row_with_color(grid, row, "Good Move:", f"{good_pct:.1f}%", good_color, color_indicator_size, border_color, label_font, value_font, text_color)
            row += 1
            
            # Inaccuracies
            inaccuracy_pct = (player_stats.inaccuracies / total_moves * 100) if player_stats.inaccuracies else 0.0
            inaccuracy_color = colors_config.get('inaccuracy', [255, 255, 100])
            self._add_stat_row_with_color(grid, row, "Inaccuracy:", f"{inaccuracy_pct:.1f}%", inaccuracy_color, color_indicator_size, border_color, label_font, value_font, text_color)
            row += 1
            
            # Mistakes
            mistake_pct = (player_stats.mistakes / total_moves * 100) if player_stats.mistakes else 0.0
            mistake_color = colors_config.get('mistake', [255, 200, 100])
            self._add_stat_row_with_color(grid, row, "Mistake:", f"{mistake_pct:.1f}%", mistake_color, color_indicator_size, border_color, label_font, value_font, text_color)
            row += 1
            
            # Misses
            miss_pct = (player_stats.misses / total_moves * 100) if player_stats.misses else 0.0
            miss_color = colors_config.get('miss', [200, 100, 255])
            self._add_stat_row_with_color(grid, row, "Miss:", f"{miss_pct:.1f}%", miss_color, color_indicator_size, border_color, label_font, value_font, text_color)
            row += 1
            
            # Blunders
            blunder_pct = (player_stats.blunders / total_moves * 100) if player_stats.blunders else 0.0
            blunder_color = colors_config.get('blunder', [255, 100, 100])
            self._add_stat_row_with_color(grid, row, "Blunder:", f"{blunder_pct:.1f}%", blunder_color, color_indicator_size, border_color, label_font, value_font, text_color)
            
            grid_widget = QWidget()
            grid_widget.setLayout(grid)
            # Set size policy to prevent it from expanding
            grid_widget.setSizePolicy(QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Minimum)
            # Set minimum width to 0 so it can collapse completely
            grid_widget.setMinimumWidth(0)
            
            # Store reference for responsive width handling
            self._move_classification_legend_widget = grid_widget
            
            # Setup opacity effect and animation for responsive width
            self._move_classification_opacity_effect = QGraphicsOpacityEffect(grid_widget)
            grid_widget.setGraphicsEffect(self._move_classification_opacity_effect)
            
            # Setup animation
            self._setup_move_classification_animation()
            
            content_layout.addWidget(grid_widget, 0)  # No stretch - will be hidden when narrow
            
            layout.addLayout(content_layout)
            
            # Update visibility based on initial width (defer to allow layout to complete)
            QTimer.singleShot(0, self._update_move_classification_visibility)
        
        # Set size policy to prevent excessive width usage
        widget.setSizePolicy(QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Minimum)
        
        return widget
    
    def _create_phase_performance_widget(self, stats: "AggregatedPlayerStats",
                                        text_color: QColor, label_font: QFont, value_font: QFont,
                                        bg_color: QColor, border_color: QColor,
                                        widgets_config: Dict[str, Any]) -> QWidget:
        """Create phase performance widget with bar chart and accuracy values."""
        border_radius = widgets_config.get('border_radius', 5)
        section_margins = widgets_config.get('section_margins', [10, 10, 10, 10])
        section_spacing = widgets_config.get('section_spacing', 8)
        grid_spacing = widgets_config.get('grid_spacing', 5)
        
        widget = QWidget()
        widget.setStyleSheet(f"""
            QWidget {{
                background-color: rgb({bg_color.red()}, {bg_color.green()}, {bg_color.blue()});
                border: 1px solid rgb({border_color.red()}, {border_color.green()}, {border_color.blue()});
                border-radius: {border_radius}px;
            }}
        """)
        
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(section_margins[0], section_margins[1], section_margins[2], section_margins[3])
        layout.setSpacing(section_spacing)
        
        # Set size policy to allow shrinking
        widget.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        widget.setMinimumWidth(0)
        
        # Create horizontal layout for bar chart and stats grid
        content_layout = QHBoxLayout()
        content_layout.setSpacing(section_spacing)
        
        # Bar chart on the left
        phase_bar_chart = PhaseBarChartWidget(self.config, text_color, label_font, value_font)
        phase_data = {
            'Opening': stats.opening_stats.accuracy,
            'Middlegame': stats.middlegame_stats.accuracy,
            'Endgame': stats.endgame_stats.accuracy,
        }
        phase_bar_chart.set_data(phase_data)
        phase_bar_chart.set_opponent_data(getattr(stats, "opponent_phase_accuracy", None))
        phase_bar_chart.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        content_layout.addWidget(phase_bar_chart, 1, Qt.AlignmentFlag.AlignTop)
        
        # Phase statistics grid on the right
        grid = QGridLayout()
        grid.setSpacing(grid_spacing)
        ui_config = self.config.get('ui', {})
        panel_config = ui_config.get('panels', {}).get('detail', {})
        player_stats_config = panel_config.get('player_stats', {})
        grid_config = player_stats_config.get('grid', {})
        label_col_min_width = grid_config.get('label_column_minimum_width', 150)
        value_col_min_width = grid_config.get('value_column_minimum_width', 100)
        grid.setColumnStretch(0, 0)
        grid.setColumnStretch(1, 0)
        # Allow columns to shrink - remove fixed minimum widths
        grid.setColumnMinimumWidth(0, 0)
        grid.setColumnMinimumWidth(1, 0)
        
        # Header row
        header_font = QFont(label_font)
        header_font.setBold(True)
        self._add_stat_row(grid, 0, "Phase", "Avg CPL", header_font, header_font, text_color)
        self._add_stat_row(grid, 1, "Opening", f"{stats.opening_stats.average_cpl:.1f}", label_font, value_font, text_color)
        self._add_stat_row(grid, 2, "Middlegame", f"{stats.middlegame_stats.average_cpl:.1f}", label_font, value_font, text_color)
        self._add_stat_row(grid, 3, "Endgame", f"{stats.endgame_stats.average_cpl:.1f}", label_font, value_font, text_color)
        
        grid_widget = QWidget()
        grid_widget.setLayout(grid)
        grid_widget.setSizePolicy(QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Minimum)
        grid_widget.setMinimumWidth(0)
        content_layout.addWidget(grid_widget)
        
        layout.addLayout(content_layout)
        
        return widget
    
    def _create_endgame_type_performance_widget(self, stats: "AggregatedPlayerStats",
                                                text_color: QColor, label_font: QFont, value_font: QFont,
                                                bg_color: QColor, border_color: QColor,
                                                widgets_config: Dict[str, Any]) -> QWidget:
        """Create widget showing accuracy by endgame type: groups (expand to see types), tree view."""
        from PyQt6.QtWidgets import QHeaderView
        from app.views.style import StyleManager
        border_radius = widgets_config.get('border_radius', 5)
        section_margins = widgets_config.get('section_margins', [10, 10, 10, 10])
        section_spacing = widgets_config.get('section_spacing', 8)
        widget = QWidget()
        widget.setStyleSheet(f"""
            QWidget {{
                background-color: rgb({bg_color.red()}, {bg_color.green()}, {bg_color.blue()});
                border: 1px solid rgb({border_color.red()}, {border_color.green()}, {border_color.blue()});
                border-radius: {border_radius}px;
            }}
        """)
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(section_margins[0], section_margins[1], section_margins[2], section_margins[3])
        layout.setSpacing(section_spacing)
        widget.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        widget.setMinimumWidth(0)
        grouped = getattr(stats, 'accuracy_by_endgame_type_grouped', []) or []
        tree_widget = NoWheelTreeWidget(widget)
        # Columns:
        # 0 = Type / Group label
        # 1 = Total games
        # 2 = White games
        # 3 = Black games
        # 4 = Game accuracy (%)
        # 5 = Phase accuracy (%)
        tree_widget.setColumnCount(6)
        tree_widget.setHeaderLabels([
            self._endgame_tree_header_compact,
            "Total",
            "White",
            "Black",
            "Game Acc",
            "Phase Acc",
        ])
        tree_widget.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        header = tree_widget.header()
        header.setStretchLastSection(False)

        # Apply unified tree view styling (overrides default platform look)
        StyleManager.style_tree_views([tree_widget], self.config, style_key="tree_view")
        ui_config = self.config.get('ui', {})
        panel_config = ui_config.get('panels', {}).get('detail', {})
        player_stats_config = panel_config.get('player_stats', {})
        tree_config = player_stats_config.get('endgame_tree', {}) or player_stats_config.get('endgame_type_tree', {})
        show_root_decorations = bool(tree_config.get('show_root_decorations', True))
        alternating_rows = bool(tree_config.get('alternating_row_colors', True))
        tree_widget.setRootIsDecorated(show_root_decorations)
        tree_widget.setAlternatingRowColors(alternating_rows)
        resize_config = tree_config.get('column_resize_modes', {}) or {}
        def _mode_for(key: str, default_mode: QHeaderView.ResizeMode) -> QHeaderView.ResizeMode:
            raw = resize_config.get(key, None)
            if isinstance(raw, str):
                try:
                    mode = getattr(QHeaderView.ResizeMode, raw.strip())
                    if isinstance(mode, QHeaderView.ResizeMode):
                        return mode
                except AttributeError:
                    pass
            return default_mode
        header.setSectionResizeMode(0, _mode_for("endgame_type", QHeaderView.ResizeMode.Stretch))
        header.setSectionResizeMode(1, _mode_for("total", QHeaderView.ResizeMode.ResizeToContents))
        header.setSectionResizeMode(2, _mode_for("white", QHeaderView.ResizeMode.ResizeToContents))
        header.setSectionResizeMode(3, _mode_for("black", QHeaderView.ResizeMode.ResizeToContents))
        header.setSectionResizeMode(4, _mode_for("game_accuracy", QHeaderView.ResizeMode.ResizeToContents))
        header.setSectionResizeMode(5, _mode_for("endgame_accuracy", QHeaderView.ResizeMode.ResizeToContents))
        for (
            group_key,
            group_label,
            group_endgame_accuracy,
            group_game_accuracy,
            group_count,
            group_white,
            group_black,
            types_list,
        ) in grouped:
            group_item = EndgameTreeItem([
                group_label,
                str(group_count),
                str(group_white),
                str(group_black),
                f"{group_game_accuracy:.1f}%" if group_count else "",
                f"{group_endgame_accuracy:.1f}%" if group_count else "",
            ])
            group_item.setData(0, Qt.ItemDataRole.UserRole, ("group", group_key))
            group_item.setData(1, Qt.ItemDataRole.UserRole, int(group_count))
            group_item.setData(2, Qt.ItemDataRole.UserRole, int(group_white))
            group_item.setData(3, Qt.ItemDataRole.UserRole, int(group_black))
            group_item.setData(4, Qt.ItemDataRole.UserRole, float(group_game_accuracy))
            group_item.setData(5, Qt.ItemDataRole.UserRole, float(group_endgame_accuracy))
            for (
                raw_type,
                type_label,
                type_endgame_accuracy,
                type_game_accuracy,
                type_count,
                type_white,
                type_black,
            ) in types_list:
                child_item = EndgameTreeItem([
                    type_label,
                    str(type_count),
                    str(type_white),
                    str(type_black),
                    f"{type_game_accuracy:.1f}%" if type_count else "",
                    f"{type_endgame_accuracy:.1f}%" if type_count else "",
                ])
                child_item.setData(0, Qt.ItemDataRole.UserRole, ("type", raw_type))
                child_item.setData(1, Qt.ItemDataRole.UserRole, int(type_count))
                child_item.setData(2, Qt.ItemDataRole.UserRole, int(type_white))
                child_item.setData(3, Qt.ItemDataRole.UserRole, int(type_black))
                child_item.setData(4, Qt.ItemDataRole.UserRole, float(type_game_accuracy))
                child_item.setData(5, Qt.ItemDataRole.UserRole, float(type_endgame_accuracy))
                group_item.addChild(child_item)
            tree_widget.addTopLevelItem(group_item)
        tree_widget.setSortingEnabled(True)
        tree_widget.sortByColumn(1, Qt.SortOrder.DescendingOrder)
        initial_depth = int(tree_config.get('initial_expand_depth', 0))
        tree_widget.expandToDepth(initial_depth)
        default_height = int(tree_config.get('height', 180))
        self._endgame_tree_min_height = int(tree_config.get('min_height', max(80, default_height // 2)))
        self._endgame_tree_max_height = int(tree_config.get('max_height', max(default_height, default_height * 2)))
        self._endgame_tree_height_step = int(tree_config.get('height_step', 40))
        self._endgame_tree_current_height = default_height
        tree_widget.setFixedHeight(self._endgame_tree_current_height)
        tree_widget.itemDoubleClicked.connect(self._on_endgame_tree_item_double_clicked)
        self._endgame_tree_widget = tree_widget
        layout.addWidget(tree_widget)
        controls_layout = QHBoxLayout()
        controls_layout.setContentsMargins(0, 0, 0, 0)
        controls_layout.addStretch()
        height_step = self._endgame_tree_height_step or 40
        decrease_btn = QToolButton(widget)
        decrease_btn.setToolTip("Decrease endgame tree height")
        increase_btn = QToolButton(widget)
        increase_btn.setToolTip("Increase endgame tree height")
        button_config = player_stats_config.get('button', {})
        btn_height = int(button_config.get('height', 24))
        decrease_btn.setFixedHeight(btn_height)
        increase_btn.setFixedHeight(btn_height)
        decrease_btn.setFixedWidth(btn_height)
        increase_btn.setFixedWidth(btn_height)
        # Use themed icons (configurable).
        controls_cfg = player_stats_config.get("tree_height_controls", {}) if isinstance(player_stats_config.get("tree_height_controls", {}), dict) else {}
        icon_tint = controls_cfg.get("icon_tint_rgb", [text_color.red(), text_color.green(), text_color.blue()])
        icons_cfg = controls_cfg.get("icons", {}) if isinstance(controls_cfg.get("icons", {}), dict) else {}
        zoom_in_svg = str(icons_cfg.get("zoom_in_svg", SVG_ZOOM_IN))
        zoom_out_svg = str(icons_cfg.get("zoom_out_svg", SVG_ZOOM_OUT))
        icon_px = int(controls_cfg.get("icon_size_px", 16))
        self._apply_tree_height_control_icons(
            decrease_btn=decrease_btn,
            increase_btn=increase_btn,
            tint_rgb=icon_tint,
            zoom_in_svg=zoom_in_svg,
            zoom_out_svg=zoom_out_svg,
            icon_px=icon_px,
            button_style_cfg=button_config,
        )
        decrease_btn.clicked.connect(lambda checked=False, step=height_step: self._adjust_endgame_tree_height(-step))
        increase_btn.clicked.connect(lambda checked=False, step=height_step: self._adjust_endgame_tree_height(step))
        controls_layout.addWidget(decrease_btn)
        controls_layout.addWidget(increase_btn)
        layout.addLayout(controls_layout)
        self._endgame_tree_decrease_button = decrease_btn
        self._endgame_tree_increase_button = increase_btn
        self._update_endgame_tree_height_buttons()
        return widget

    def _create_opening_tree_section_widget(
        self,
        text_color: QColor,
        label_font: QFont,
        value_font: QFont,
        bg_color: QColor,
        border_color: QColor,
        widgets_config: Dict[str, Any],
        opening_tree_data: Optional[Dict[str, Any]] = None,
    ) -> Optional[QWidget]:
        """Create standalone Opening tree section (tree + height controls), same style as endgame tree section."""
        if not self._stats_controller:
            return None
        from PyQt6.QtWidgets import QHeaderView
        from app.views.style import StyleManager
        ui_config = self.config.get('ui', {})
        panel_config = ui_config.get('panels', {}).get('detail', {})
        player_stats_config = panel_config.get('player_stats', {})
        tree_config = player_stats_config.get('opening_tree', {})
        max_depth = int(tree_config.get('max_depth', 12))
        min_games = int(tree_config.get('min_games', 1))
        if opening_tree_data is not None:
            opening_tree = opening_tree_data
        else:
            opening_tree = self._stats_controller.get_opening_tree(max_depth=max_depth, min_games=min_games)
        if not opening_tree.get("children"):
            return None
        border_radius = widgets_config.get('border_radius', 5)
        section_margins = widgets_config.get('section_margins', [10, 10, 10, 10])
        section_spacing = widgets_config.get('section_spacing', 8)
        widget = QWidget()
        widget.setStyleSheet(f"""
            QWidget {{
                background-color: rgb({bg_color.red()}, {bg_color.green()}, {bg_color.blue()});
                border: 1px solid rgb({border_color.red()}, {border_color.green()}, {border_color.blue()});
                border-radius: {border_radius}px;
            }}
        """)
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(section_margins[0], section_margins[1], section_margins[2], section_margins[3])
        layout.setSpacing(section_spacing)
        widget.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        widget.setMinimumWidth(0)
        tree_widget = NoWheelTreeWidget(widget)
        # Columns:
        # 0 = Move / opening label
        # 1 = Total games
        # 2 = White games
        # 3 = Black games
        # 4 = Game accuracy (%)
        # 5 = Phase accuracy (%)
        tree_widget.setColumnCount(6)
        tree_widget.setHeaderLabels([
            self._opening_tree_header_compact,
            "Total",
            "White",
            "Black",
            "Game Acc",
            "Phase Acc",
        ])
        show_root_decorations = bool(tree_config.get('show_root_decorations', True))
        alternating_rows = bool(tree_config.get('alternating_row_colors', True))
        tree_widget.setRootIsDecorated(show_root_decorations)
        tree_widget.setAlternatingRowColors(alternating_rows)
        tree_widget.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.MinimumExpanding)
        header = tree_widget.header()
        header.setStretchLastSection(False)
        resize_config = tree_config.get('column_resize_modes', {}) or {}

        def _mode_for(key: str, default_mode: QHeaderView.ResizeMode) -> QHeaderView.ResizeMode:
            raw = resize_config.get(key, None)
            if isinstance(raw, str):
                try:
                    mode = getattr(QHeaderView.ResizeMode, raw.strip())
                    if isinstance(mode, QHeaderView.ResizeMode):
                        return mode
                except AttributeError:
                    pass
            return default_mode

        header.setSectionResizeMode(0, _mode_for("move_opening", QHeaderView.ResizeMode.Stretch))
        header.setSectionResizeMode(1, _mode_for("total", QHeaderView.ResizeMode.ResizeToContents))
        header.setSectionResizeMode(2, _mode_for("white", QHeaderView.ResizeMode.ResizeToContents))
        header.setSectionResizeMode(3, _mode_for("black", QHeaderView.ResizeMode.ResizeToContents))
        header.setSectionResizeMode(4, _mode_for("game_accuracy", QHeaderView.ResizeMode.ResizeToContents))
        header.setSectionResizeMode(5, _mode_for("opening_accuracy", QHeaderView.ResizeMode.ResizeToContents))

        # Apply unified tree view styling (overrides default platform look)
        StyleManager.style_tree_views([tree_widget], self.config, style_key="tree_view")

        def format_label(san: str, node_data: Dict[str, Any]) -> str:
            eco = node_data.get("eco")
            opening_name = node_data.get("opening_name")
            if opening_name and eco:
                return f"{san} – {eco} ({opening_name})"
            if opening_name:
                return f"{san} – {opening_name}"
            if eco:
                return f"{san} – {eco}"
            return san

        def add_children(parent_item: Optional[QTreeWidgetItem], node: Dict[str, Any], path: List[str]) -> None:
            node_children = node.get("children", {})
            sorted_items = sorted(
                node_children.items(),
                key=lambda kv: kv[1].get("games", 0),
                reverse=True,
            )
            for san, child in sorted_items:
                total_games = child.get("games", 0)
                white_games = child.get("white_games", 0)
                black_games = child.get("black_games", 0)
                game_acc_sum = float(child.get("game_accuracy_sum", 0.0) or 0.0)
                game_acc_count = int(child.get("game_accuracy_count", 0) or 0)
                opening_acc_sum = float(child.get("opening_accuracy_sum", 0.0) or 0.0)
                opening_acc_count = int(child.get("opening_accuracy_count", 0) or 0)
                game_acc_text = f"{game_acc_sum / float(game_acc_count):.1f}%" if game_acc_count > 0 else ""
                opening_acc_text = f"{opening_acc_sum / float(opening_acc_count):.1f}%" if opening_acc_count > 0 else ""
                label_text = format_label(san, child)
                item = OpeningTreeItem([
                    label_text,
                    str(total_games),
                    str(white_games),
                    str(black_games),
                    game_acc_text,
                    opening_acc_text,
                ])
                item.setData(1, Qt.ItemDataRole.UserRole, int(total_games))
                item.setData(2, Qt.ItemDataRole.UserRole, int(white_games))
                item.setData(3, Qt.ItemDataRole.UserRole, int(black_games))
                if game_acc_count > 0:
                    item.setData(4, Qt.ItemDataRole.UserRole, float(game_acc_sum / float(game_acc_count)))
                if opening_acc_count > 0:
                    item.setData(5, Qt.ItemDataRole.UserRole, float(opening_acc_sum / float(opening_acc_count)))
                new_path = path + [san]
                item.setData(0, Qt.ItemDataRole.UserRole, new_path)
                if parent_item is None:
                    tree_widget.addTopLevelItem(item)
                else:
                    parent_item.addChild(item)
                add_children(item, child, new_path)

        add_children(None, opening_tree, [])
        tree_widget.expandToDepth(int(tree_config.get('initial_expand_depth', 2)))
        default_height = int(tree_config.get('height', 280))
        self._opening_tree_min_height = int(tree_config.get('min_height', max(80, default_height // 2)))
        self._opening_tree_max_height = int(tree_config.get('max_height', max(default_height, default_height * 2)))
        self._opening_tree_height_step = int(tree_config.get('height_step', 40))
        self._opening_tree_current_height = default_height
        tree_widget.setFixedHeight(self._opening_tree_current_height)
        tree_widget.itemDoubleClicked.connect(self._on_opening_tree_item_double_clicked)
        tree_widget.setSortingEnabled(True)
        tree_widget.sortByColumn(1, Qt.SortOrder.DescendingOrder)
        self._opening_tree_widget = tree_widget
        layout.addWidget(tree_widget)
        controls_layout = QHBoxLayout()
        controls_layout.setContentsMargins(0, 0, 0, 0)
        controls_layout.addStretch()
        height_step = self._opening_tree_height_step or 40
        decrease_btn = QToolButton(widget)
        decrease_btn.setToolTip("Decrease opening tree height")
        increase_btn = QToolButton(widget)
        increase_btn.setToolTip("Increase opening tree height")
        button_config = player_stats_config.get('button', {})
        btn_height = int(button_config.get('height', 24))
        decrease_btn.setFixedHeight(btn_height)
        increase_btn.setFixedHeight(btn_height)
        decrease_btn.setFixedWidth(btn_height)
        increase_btn.setFixedWidth(btn_height)
        # Use themed icons (configurable).
        controls_cfg = player_stats_config.get("tree_height_controls", {}) if isinstance(player_stats_config.get("tree_height_controls", {}), dict) else {}
        icon_tint = controls_cfg.get("icon_tint_rgb", [text_color.red(), text_color.green(), text_color.blue()])
        icons_cfg = controls_cfg.get("icons", {}) if isinstance(controls_cfg.get("icons", {}), dict) else {}
        zoom_in_svg = str(icons_cfg.get("zoom_in_svg", SVG_ZOOM_IN))
        zoom_out_svg = str(icons_cfg.get("zoom_out_svg", SVG_ZOOM_OUT))
        icon_px = int(controls_cfg.get("icon_size_px", 16))
        self._apply_tree_height_control_icons(
            decrease_btn=decrease_btn,
            increase_btn=increase_btn,
            tint_rgb=icon_tint,
            zoom_in_svg=zoom_in_svg,
            zoom_out_svg=zoom_out_svg,
            icon_px=icon_px,
            button_style_cfg=button_config,
        )
        decrease_btn.clicked.connect(lambda checked=False, step=height_step: self._adjust_opening_tree_height(-step))
        increase_btn.clicked.connect(lambda checked=False, step=height_step: self._adjust_opening_tree_height(step))
        controls_layout.addWidget(decrease_btn)
        controls_layout.addWidget(increase_btn)
        layout.addLayout(controls_layout)
        self._opening_tree_decrease_button = decrease_btn
        self._opening_tree_increase_button = increase_btn
        self._update_opening_tree_height_buttons()
        return widget

    def _create_openings_widget(self, stats: "AggregatedPlayerStats",
                               text_color: QColor, label_font: QFont, value_font: QFont,
                               bg_color: QColor, border_color: QColor,
                               widgets_config: Dict[str, Any]) -> QWidget:
        """Create openings widget showing most played, worst, and best accuracy openings.

        Layout:
            - One section for each of: Most Played, Worst Accuracy, Best Accuracy.
            - Each section has a label and a compact grid of rows:
                ECO | Name | Games | CPL (for worst/best).

        Responsiveness:
            - When the view becomes narrow, opening names are hidden via
              _update_openings_visibility(), keeping ECO and numeric data visible.
        """
        border_radius = widgets_config.get('border_radius', 5)
        section_margins = widgets_config.get('section_margins', [10, 10, 10, 10])
        section_spacing = widgets_config.get('section_spacing', 8)
        grid_spacing = widgets_config.get('grid_spacing', 5)
        
        widget = QWidget()
        widget.setStyleSheet(f"""
            QWidget {{
                background-color: rgb({bg_color.red()}, {bg_color.green()}, {bg_color.blue()});
                border: 1px solid rgb({border_color.red()}, {border_color.green()}, {border_color.blue()});
                border-radius: {border_radius}px;
            }}
        """)
        
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(section_margins[0], section_margins[1], section_margins[2], section_margins[3])
        layout.setSpacing(section_spacing)
        
        # Set size policy to allow shrinking when width is reduced
        widget.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        widget.setMinimumWidth(0)  # Allow widget to shrink
        
        # Store reference for responsive width handling
        self._openings_widget = widget
        self._openings_items = []
        self._openings_grids = []
        openings_copy = self.config["ui"]["panels"]["detail"]["player_stats"]["openings"]
        self._openings_tips = CaretHoverTips(
            self.config,
            widget,
            int(openings_copy["tooltip_wrap_width"]),
        )
        self._opening_encyclopedia = OpeningEncyclopediaService.get_instance(self.config)
        
        # Get grid config for column widths
        ui_config = self.config.get('ui', {})
        panel_config = ui_config.get('panels', {}).get('detail', {})
        player_stats_config = panel_config.get('player_stats', {})
        grid_config = player_stats_config.get('grid', {})
        eco_col_min_width = grid_config.get('label_column_minimum_width', 150)
        name_col_min_width = grid_config.get('value_column_minimum_width', 100)
        self._openings_eco_col_min = int(eco_col_min_width)
        self._openings_name_col_min = int(name_col_min_width)

        def _add_openings_section(
            title: str,
            rows: List[Tuple[str, Optional[str], Optional[float], int]],
            show_cpl: bool,
        ) -> None:
            """Add a compact openings section with one row per opening."""
            if not rows:
                return

            section_label = QLabel(title)
            section_label.setFont(label_font)
            section_label.setStyleSheet(
                f"color: rgb({text_color.red()}, {text_color.green()}, {text_color.blue()}); "
                "border: none; background: transparent;"
            )
            section_label.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
            layout.addWidget(section_label)

            grid = QGridLayout()
            grid.setSpacing(grid_spacing)
            # Column layout: 0=ECO, 1=Name, 2=Games, 3=CPL (optional)
            grid.setColumnStretch(0, 0)
            grid.setColumnStretch(1, 1)
            grid.setColumnStretch(2, 0)
            grid.setColumnStretch(3, 0)
            grid.setColumnMinimumWidth(0, eco_col_min_width)
            grid.setColumnMinimumWidth(1, name_col_min_width)
            self._openings_grids.append(grid)

            row_idx = 0
            for eco, opening_name, avg_cpl, count in rows:
                eco_text = eco if eco and eco != "Unknown" else "?"
                # Show name when available; keep empty to allow compact mode to hide it.
                full_name = opening_name or ""
                if not full_name and not (eco and eco != "Unknown"):
                    full_name = "Unknown"
                name_text = full_name
                games_text = f"{count} game" if count == 1 else f"{count} games"
                cpl_text = f"{avg_cpl:.1f} CPL" if (show_cpl and avg_cpl is not None) else ""

                eco_label = QLabel(eco_text)
                eco_label.setFont(value_font)
                eco_label.setStyleSheet(
                    f"color: rgb({text_color.red()}, {text_color.green()}, {text_color.blue()}); "
                    "border: none; background: transparent;"
                )
                eco_label.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)

                name_label = QLabel(name_text)
                name_label.setFont(value_font)
                name_label.setStyleSheet(
                    f"color: rgb({text_color.red()}, {text_color.green()}, {text_color.blue()}); "
                    "border: none; background: transparent;"
                )
                name_label.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
                name_label.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Minimum)
                name_label.setMinimumWidth(0)

                name_row = QWidget()
                name_row.setStyleSheet("background: transparent; border: none;")
                name_layout = QHBoxLayout(name_row)
                name_layout.setContentsMargins(0, 0, 0, 0)
                name_layout.setSpacing(int(openings_copy["name_icon_spacing"]))
                name_layout.addWidget(name_label, 0)
                encyclopedia_btn = self._opening_encyclopedia_button(
                    eco,
                    full_name,
                    text_color,
                    openings_copy,
                )
                if encyclopedia_btn is not None:
                    name_layout.addWidget(encyclopedia_btn, 0, Qt.AlignmentFlag.AlignVCenter)
                name_layout.addStretch(1)

                link_color = openings_copy["link_color"]
                games_label = _OpeningGamesLink(games_text)
                games_label.setFont(value_font)
                games_label.setStyleSheet(
                    f"color: rgb({int(link_color[0])}, {int(link_color[1])}, {int(link_color[2])}); "
                    "border: none; background: transparent; text-decoration: underline;"
                )
                games_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                games_label.setCursor(Qt.CursorShape.PointingHandCursor)
                games_label.clicked.connect(
                    lambda checked_eco=eco, checked_name=opening_name: self._on_opening_summary_games_clicked(
                        checked_eco, checked_name
                    )
                )
                self._openings_tips.attach(
                    games_label,
                    HoverDetailTip(
                        openings_copy["games_tooltip_title"],
                        body=openings_copy["games_tooltip_body"],
                    ),
                )

                cpl_label: Optional[QLabel] = None
                if show_cpl:
                    cpl_label = QLabel(cpl_text)
                    cpl_label.setFont(value_font)
                    cpl_label.setStyleSheet(
                        f"color: rgb({text_color.red()}, {text_color.green()}, {text_color.blue()}); "
                        "border: none; background: transparent;"
                    )
                    cpl_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

                grid.addWidget(eco_label, row_idx, 0)
                grid.addWidget(name_row, row_idx, 1)
                grid.addWidget(games_label, row_idx, 2)
                if cpl_label is not None:
                    grid.addWidget(cpl_label, row_idx, 3)

                # Track row for responsive updates
                self._openings_items.append(
                    {
                        "eco_label": eco_label,
                        "name_label": name_label,
                        "encyclopedia_btn": encyclopedia_btn,
                        "games_label": games_label,
                        "cpl_label": cpl_label,
                        "full_name": full_name,
                    }
                )

                row_idx += 1

            grid_widget = QWidget()
            grid_widget.setLayout(grid)
            grid_widget.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
            layout.addWidget(grid_widget)
            layout.addSpacing(section_spacing)

        # Build sections from AggregatedPlayerStats
        if stats.top_openings:
            top_rows: List[Tuple[str, Optional[str], Optional[float], int]] = [
                (eco, opening_name, None, count) for eco, opening_name, count in stats.top_openings
            ]
            _add_openings_section("Most Played:", top_rows, show_cpl=False)

        if stats.worst_accuracy_openings:
            worst_rows: List[Tuple[str, Optional[str], Optional[float], int]] = [
                (eco, opening_name, avg_cpl, count)
                for eco, opening_name, avg_cpl, count in stats.worst_accuracy_openings
            ]
            _add_openings_section("Worst Accuracy:", worst_rows, show_cpl=True)

        if stats.best_accuracy_openings:
            best_rows: List[Tuple[str, Optional[str], Optional[float], int]] = [
                (eco, opening_name, avg_cpl, count)
                for eco, opening_name, avg_cpl, count in stats.best_accuracy_openings
            ]
            _add_openings_section("Best Accuracy:", best_rows, show_cpl=True)

        layout.addStretch()

        # Update visibility based on initial width (for text blocks)
        QTimer.singleShot(0, self._update_openings_visibility)

        return widget

    def _opening_encyclopedia_button(
        self,
        eco: str,
        opening_name: str,
        text_color: QColor,
        openings_copy: Dict[str, Any],
    ) -> Optional[QToolButton]:
        if not opening_name or not self._opening_encyclopedia.available:
            return None
        if not self._opening_encyclopedia.has_entry(opening_name, eco):
            return None
        button_size = int(openings_copy["encyclopedia_button_size"])
        icon_size = int(openings_copy["encyclopedia_icon_size"])
        button = QToolButton()
        button.setAutoRaise(True)
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.setFixedSize(button_size, button_size)
        button.setIconSize(QSize(icon_size, icon_size))
        tint = (text_color.red(), text_color.green(), text_color.blue())
        button.setIcon(themed_icon_from_svg(SVG_MENU_INFO, tint))
        button.setStyleSheet(
            "QToolButton { background: transparent; border: none; padding: 0px; }"
        )
        button.clicked.connect(
            lambda checked=False, name=opening_name, code=eco: self._open_opening_encyclopedia(name, code)
        )
        self._openings_tips.attach(
            button,
            HoverDetailTip(
                openings_copy["encyclopedia_tooltip_title"],
                body=openings_copy["encyclopedia_tooltip_body"],
            ),
        )
        return button

    def _open_opening_encyclopedia(self, opening_name: str, eco: str) -> None:
        entry = self._opening_encyclopedia.lookup(opening_name, eco)
        if entry is None:
            return
        OpeningEncyclopediaDialog.show_entry(
            self.config,
            entry,
            self._opening_encyclopedia,
            parent=self.window(),
        )

    def _on_opening_summary_games_clicked(self, eco: str, opening_name: Optional[str]) -> None:
        if self._stats_controller is None:
            return
        games_with_sources = self._stats_controller.get_opening_summary_games_with_sources(
            eco, opening_name
        )
        self._open_games_in_search_results_tab(games_with_sources)
    
    def _create_repeated_position_errors_widget(
        self,
        patterns: List["ErrorPattern"],
        text_color: QColor,
        label_font: QFont,
        value_font: QFont,
        bg_color: QColor,
        border_color: QColor,
        widgets_config: Dict[str, Any],
    ) -> QWidget:
        """Create repeated same-position error cards (no coverage slider)."""
        border_radius = widgets_config.get('border_radius', 5)
        section_margins = widgets_config.get('section_margins', [10, 10, 10, 10])
        section_spacing = widgets_config.get('section_spacing', 8)

        widget = QWidget()
        widget.setStyleSheet(f"""
            QWidget {{
                background-color: rgb({bg_color.red()}, {bg_color.green()}, {bg_color.blue()});
                border: 1px solid rgb({border_color.red()}, {border_color.green()}, {border_color.blue()});
                border-radius: {border_radius}px;
            }}
        """)
        widget.setSizePolicy(QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Minimum)
        widget.setMinimumWidth(0)
        widget.setMaximumWidth(16777215)

        layout = QVBoxLayout(widget)
        bottom_margin = max(section_margins[1], section_margins[3])
        layout.setContentsMargins(section_margins[0], section_margins[1], section_margins[2], bottom_margin)
        layout.setSpacing(section_spacing)

        self._repeated_position_errors_widget = widget
        self._repeated_position_error_items = []
        self._error_patterns_label_font = label_font
        self._error_patterns_value_font = value_font
        self._error_patterns_text_color = text_color

        for i, pattern in enumerate(patterns):
            pattern_data = self._create_error_pattern_item(
                pattern, text_color, label_font, value_font, bg_color, border_color, widgets_config
            )
            layout.addWidget(pattern_data['item'])
            self._repeated_position_error_items.append(pattern_data)
            if i == len(patterns) - 1:
                layout.addSpacing(2)

        QTimer.singleShot(0, self._update_error_patterns_visibility)
        return widget

    def _create_error_patterns_widget(self, patterns: List["ErrorPattern"],
                                     text_color: QColor, label_font: QFont, value_font: QFont,
                                     bg_color: QColor, border_color: QColor,
                                     widgets_config: Dict[str, Any]) -> QWidget:
        """Create error patterns widget."""
        border_radius = widgets_config.get('border_radius', 5)
        section_margins = widgets_config.get('section_margins', [10, 10, 10, 10])
        section_spacing = widgets_config.get('section_spacing', 8)
        
        widget = QWidget()
        widget.setStyleSheet(f"""
            QWidget {{
                background-color: rgb({bg_color.red()}, {bg_color.green()}, {bg_color.blue()});
                border: 1px solid rgb({border_color.red()}, {border_color.green()}, {border_color.blue()});
                border-radius: {border_radius}px;
            }}
        """)
        
        # Set size policy to prevent expansion - use Minimum instead of Expanding
        widget.setSizePolicy(QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Minimum)
        widget.setMinimumWidth(0)  # Allow widget to shrink
        widget.setMaximumWidth(16777215)  # Will be constrained by parent
        
        layout = QVBoxLayout(widget)
        # Ensure bottom margin matches top margin for consistent padding
        # Use top margin value for bottom to ensure equal padding
        bottom_margin = max(section_margins[1], section_margins[3])  # Use the larger of top or original bottom
        layout.setContentsMargins(section_margins[0], section_margins[1], section_margins[2], bottom_margin)
        layout.setSpacing(section_spacing)
        
        # Store reference for responsive width handling and HTML rebuild
        self._error_patterns_widget = widget
        self._error_pattern_items = []
        self._error_patterns_label_font = label_font
        self._error_patterns_value_font = value_font
        self._error_patterns_text_color = text_color

        ui_config = self.config.get('ui', {})
        panel_config = ui_config.get('panels', {}).get('detail', {})
        player_stats_config = panel_config.get('player_stats', {})
        error_patterns_config = player_stats_config.get('error_patterns', {})
        slider_cfg = error_patterns_config.get('coverage_slider', {}) if isinstance(
            error_patterns_config.get('coverage_slider'), dict
        ) else {}
        slider_label_text = slider_cfg.get('label', 'Min. share of games')
        slider_tooltip = slider_cfg.get(
            'tooltip',
            'Show patterns that appear in at least this share of relevant games',
        )
        empty_text = slider_cfg.get(
            'empty_text',
            'No patterns at this cutoff. Lower the slider to see less frequent issues.',
        )
        try:
            self._error_pattern_cutoff_debounce_ms = max(
                0, int(slider_cfg.get("debounce_ms", 150))
            )
        except (TypeError, ValueError):
            self._error_pattern_cutoff_debounce_ms = 150

        from app.services.error_pattern_service import coverage_cutoff_range

        min_pct, max_pct, _default = coverage_cutoff_range(self.config)
        cutoff = self._error_pattern_coverage_cutoff()

        slider_row = QWidget()
        slider_row.setStyleSheet("background: transparent; border: none;")
        slider_layout = QHBoxLayout(slider_row)
        slider_layout.setContentsMargins(0, 0, 0, 0)
        slider_layout.setSpacing(8)
        slider_caption = QLabel(str(slider_label_text))
        slider_caption.setFont(label_font)
        slider_caption.setStyleSheet(
            f"color: rgb({text_color.red()}, {text_color.green()}, {text_color.blue()}); "
            "background: transparent; border: none;"
        )
        slider_caption.setToolTip(str(slider_tooltip))
        slider_layout.addWidget(slider_caption)

        slider = NoWheelSlider(Qt.Orientation.Horizontal)
        slider.setMinimum(int(round(min_pct)))
        slider.setMaximum(int(round(max_pct)))
        slider.setValue(int(round(cutoff)))
        slider.setSingleStep(1)
        slider.setPageStep(5)
        slider.setToolTip(str(slider_tooltip))
        groove_color = _qcolor_from_rgb(slider_cfg.get("groove_color"), border_color)
        handle_color = _qcolor_from_rgb(slider_cfg.get("handle_color"), text_color)
        groove = f"rgb({groove_color.red()}, {groove_color.green()}, {groove_color.blue()})"
        handle = f"rgb({handle_color.red()}, {handle_color.green()}, {handle_color.blue()})"
        slider.setStyleSheet(
            f"""
            QSlider {{ background: transparent; border: none; }}
            QSlider::groove:horizontal {{
                height: 4px;
                background: {groove};
                border-radius: 2px;
            }}
            QSlider::handle:horizontal {{
                width: 12px;
                height: 12px;
                margin: -4px 0;
                background: {handle};
                border-radius: 6px;
            }}
            """
        )
        slider_layout.addWidget(slider, 1)
        value_label = QLabel(f"{int(round(cutoff))}%")
        value_label.setFont(value_font)
        value_label.setStyleSheet(
            f"color: rgb({text_color.red()}, {text_color.green()}, {text_color.blue()}); "
            "background: transparent; border: none;"
        )
        value_label.setMinimumWidth(36)
        slider_layout.addWidget(value_label)
        layout.addWidget(slider_row)
        self._error_pattern_coverage_slider = slider
        self._error_pattern_coverage_value_label = value_label

        empty_label = QLabel(str(empty_text))
        empty_label.setFont(label_font)
        empty_label.setWordWrap(True)
        empty_label.setStyleSheet(
            f"color: rgb({text_color.red()}, {text_color.green()}, {text_color.blue()}); "
            "background: transparent; border: none;"
        )
        empty_label.setVisible(False)
        layout.addWidget(empty_label)
        self._error_pattern_empty_label = empty_label

        slider.valueChanged.connect(self._on_error_pattern_coverage_slider_changed)
        slider.sliderReleased.connect(self._on_error_pattern_coverage_slider_released)

        # Add each pattern
        for i, pattern in enumerate(patterns):
            pattern_data = self._create_error_pattern_item(
                pattern, text_color, label_font, value_font, bg_color, border_color, widgets_config
            )
            pattern_widget = pattern_data['item']
            layout.addWidget(pattern_widget)
            self._error_pattern_items.append(pattern_data)
            
            # Add extra spacing after the last item to ensure bottom padding
            if i == len(patterns) - 1:
                # Add explicit spacing to guarantee bottom margin is visible
                layout.addSpacing(2)
        
        self._apply_error_pattern_coverage_filter(cutoff)
        # Update visibility based on initial width
        QTimer.singleShot(0, self._update_error_patterns_visibility)
        
        return widget

    def _on_error_pattern_coverage_slider_changed(self, value: int) -> None:
        if getattr(self, "_error_pattern_cutoff_applying", False):
            return
        label = getattr(self, "_error_pattern_coverage_value_label", None)
        if label is not None:
            label.setText(f"{int(value)}%")
        self._error_pattern_cutoff_pending = float(value)
        delay = int(getattr(self, "_error_pattern_cutoff_debounce_ms", 150) or 0)
        timer = getattr(self, "_error_pattern_cutoff_debounce_timer", None)
        if delay <= 0 or timer is None:
            self._flush_error_pattern_coverage_cutoff()
            return
        timer.stop()
        timer.start(delay)

    def _on_error_pattern_coverage_slider_released(self) -> None:
        if getattr(self, "_error_pattern_cutoff_applying", False):
            return
        self._flush_error_pattern_coverage_cutoff()

    def _on_error_pattern_coverage_debounce_timeout(self) -> None:
        self._flush_error_pattern_coverage_cutoff()

    def _cancel_error_pattern_coverage_debounce(self) -> None:
        timer = getattr(self, "_error_pattern_cutoff_debounce_timer", None)
        if timer is not None:
            timer.stop()
        self._error_pattern_cutoff_pending = None

    def _flush_error_pattern_coverage_cutoff(self) -> None:
        timer = getattr(self, "_error_pattern_cutoff_debounce_timer", None)
        if timer is not None:
            timer.stop()
        pending = self._error_pattern_cutoff_pending
        if pending is None:
            slider = getattr(self, "_error_pattern_coverage_slider", None)
            if slider is None:
                return
            pending = float(slider.value())
        self._error_pattern_cutoff_pending = None
        self._apply_error_pattern_coverage_filter(pending)
        if self._stats_controller is not None:
            try:
                self._stats_controller.update_player_stats_error_patterns(
                    {"coverage_cutoff": float(pending)}
                )
            except Exception:
                pass

    def _apply_error_pattern_coverage_filter(self, cutoff: Optional[float] = None) -> None:
        if cutoff is None:
            cutoff = self._error_pattern_coverage_cutoff()
        shown = 0
        for pattern_data in getattr(self, "_error_pattern_items", []) or []:
            pattern = pattern_data.get("pattern")
            item = pattern_data.get("item")
            coverage = float(getattr(pattern, "game_coverage", 0.0) or 0.0) if pattern is not None else 0.0
            visible = coverage + 1e-9 >= float(cutoff)
            if item is not None:
                try:
                    item.setVisible(visible)
                except RuntimeError:
                    continue
            if visible:
                shown += 1
        empty = getattr(self, "_error_pattern_empty_label", None)
        if empty is not None:
            try:
                empty.setVisible(shown == 0)
            except RuntimeError:
                pass
        label = getattr(self, "_error_pattern_coverage_value_label", None)
        if label is not None:
            try:
                label.setText(f"{int(round(float(cutoff)))}%")
            except RuntimeError:
                pass
        self._update_error_patterns_visibility()
    
    def _create_error_pattern_item(self, pattern: "ErrorPattern",
                                  text_color: QColor, label_font: QFont, value_font: QFont,
                                  bg_color: QColor, border_color: QColor,
                                  widgets_config: Dict[str, Any]) -> QWidget:
        """Create a single error pattern item using the unified row builder."""
        # Get error patterns config
        ui_config = self.config.get('ui', {})
        panel_config = ui_config.get('panels', {}).get('detail', {})
        player_stats_config = panel_config.get('player_stats', {})
        error_patterns_config = player_stats_config.get('error_patterns', {})
        
        severity_indicator_config = error_patterns_config.get('severity_indicator', {})
        severity_colors_config = severity_indicator_config.get('colors', {})
        severity_colors = {
            "critical": severity_colors_config.get('critical', [255, 100, 100]),
            "high": severity_colors_config.get('high', [255, 150, 100]),
            "moderate": severity_colors_config.get('moderate', [255, 200, 100]),
            "low": severity_colors_config.get('low', [200, 200, 100])
        }
        severity_color = severity_colors.get(pattern.severity, severity_colors_config.get('default', [150, 150, 150]))
        
        ref_plies = getattr(pattern, "related_ref_plies", None)
        coverage = float(getattr(pattern, "game_coverage", None) or pattern.percentage or 0.0)
        if ref_plies:
            num_occurrences = len(ref_plies)
            num_games = len(pattern.related_games)
            freq_text = (
                f"({num_occurrences} occurrence{'s' if num_occurrences != 1 else ''} in "
                f"{num_games} game{'s' if num_games != 1 else ''}, {coverage:.1f}%)"
            )
            button_text = f"View {num_occurrences} →" if pattern.related_games else None
        else:
            n_games = len(pattern.related_games or [])
            if n_games:
                freq_text = (
                    f"({n_games} game{'s' if n_games != 1 else ''}, {coverage:.1f}%)"
                )
            else:
                freq_text = f"({pattern.frequency} occurrences, {coverage:.1f}%)"
            button_text = f"View {n_games} →" if n_games else None
        
        row_data = self._create_indicator_item_row(
            title_text=pattern.description,
            detail_text=freq_text,
            indicator_color=severity_color,
            label_font=label_font,
            value_font=value_font,
            text_color=text_color,
            bg_color=bg_color,
            border_color=border_color,
            section_config=error_patterns_config,
            button_text=button_text,
        )
        
        view_button = row_data["button"]
        if view_button and pattern.related_games:
            view_button.clicked.connect(lambda checked, p=pattern: self._on_view_pattern_games(p))
        
        # Return item data for responsive handling (title_label and detail_label are the same block label)
        return {
            'item': row_data["item"],
            'button': view_button,
            'desc_label': row_data["title_label"],
            'freq_label': row_data["detail_label"],
            'full_text': pattern.description,
            'freq_text': freq_text,
            'pattern': pattern,
        }
    
    def _on_view_pattern_games(self, pattern: "ErrorPattern") -> None:
        """Handle click on 'View games' button for a pattern.

        If an open-in-search-results callback is set, opens the pattern's games in a Search Results tab.
        Otherwise falls back to grouping by database and highlighting in the database with the most games.
        """
        if not pattern.related_games:
            return
        if self._on_open_pattern_games_in_search_results:
            self._on_open_pattern_games_in_search_results(pattern)
            return
        if not self._database_panel or not self._stats_controller:
            return
        # Fallback: group games by database, switch to database with most games, highlight
        games_by_database: Dict[DatabaseModel, List[int]] = {}
        for game in pattern.related_games:
            result = self._stats_controller.find_game_in_databases(game, use_all_databases=True)
            if result:
                database, row_index = result
                if database not in games_by_database:
                    games_by_database[database] = []
                games_by_database[database].append(row_index)
        if not games_by_database:
            return
        target_database = max(games_by_database.items(), key=lambda x: len(x[1]))[0]
        target_row_indices = games_by_database[target_database]
        self._stats_controller.highlight_rows(target_database, target_row_indices)

    def _on_endgame_tree_item_double_clicked(self, item) -> None:
        """Open games for the double-clicked endgame type/group row in a Search Results tab."""
        if not item or not self._stats_controller:
            return
        filter_data = item.data(0, Qt.ItemDataRole.UserRole)
        if not filter_data or not isinstance(filter_data, (list, tuple)) or len(filter_data) != 2:
            return
        kind, key = filter_data[0], filter_data[1]
        if kind == "group":
            games_with_sources = self._stats_controller.get_games_for_endgame_filter(group_key=key)
        elif kind == "type":
            games_with_sources = self._stats_controller.get_games_for_endgame_filter(raw_type=key)
        else:
            return
        if not games_with_sources:
            return
        self._open_games_in_search_results_tab(games_with_sources)

    def _open_games_in_search_results_tab(self, games_with_sources: List[Tuple[Any, str]]) -> None:
        """Open a Search Results tab with the given (GameData, source_name) list. Used by opening tree and endgame tree."""
        if not games_with_sources or not self._database_panel:
            return
        main_window = self._database_panel.parent()
        while main_window is not None and not hasattr(main_window, "controller"):
            main_window = main_window.parent()
        if not main_window or not hasattr(main_window, "controller"):
            return
        app_controller = main_window.controller
        if not hasattr(app_controller, "get_search_controller"):
            return
        search_controller = app_controller.get_search_controller()
        if not search_controller:
            return
        search_results_model = search_controller.create_search_results_model(games_with_sources)
        if not hasattr(self._database_panel, "add_search_results_tab"):
            return
        tab_index = self._database_panel.add_search_results_tab(search_results_model)
        tab_widget = getattr(self._database_panel, "tab_widget", None)
        if tab_widget is not None and hasattr(tab_widget, "setCurrentIndex"):
            tab_widget.setCurrentIndex(tab_index)

    def _on_opening_tree_item_double_clicked(self, item) -> None:
        """Open games corresponding to the double-clicked opening tree node in a Search Results tab."""
        if not item or not self._stats_controller:
            return
        san_path = item.data(0, Qt.ItemDataRole.UserRole)
        if not san_path:
            return
        # Resolve games for this opening path
        try:
            games_with_sources = self._stats_controller.get_games_for_opening_path(san_path)
        except Exception:
            return
        if not games_with_sources:
            return
        self._open_games_in_search_results_tab(games_with_sources)

    def _adjust_opening_tree_height(self, delta: int) -> None:
        """Adjust the opening tree height by delta, clamped to configured min/max."""
        if not self._opening_tree_widget:
            return
        if self._opening_tree_height_step <= 0:
            return
        new_height = self._opening_tree_current_height + int(delta)
        # Clamp to min/max
        if self._opening_tree_min_height > 0:
            new_height = max(self._opening_tree_min_height, new_height)
        if self._opening_tree_max_height > 0:
            new_height = min(self._opening_tree_max_height, new_height)
        if new_height == self._opening_tree_current_height:
            return
        self._opening_tree_current_height = new_height
        self._opening_tree_widget.setFixedHeight(new_height)
        self._update_opening_tree_height_buttons()

    def _update_opening_tree_height_buttons(self) -> None:
        """Enable/disable opening tree height buttons when min/max are reached."""
        if not self._opening_tree_widget:
            return
        can_decrease = (
            self._opening_tree_min_height > 0
            and self._opening_tree_current_height > self._opening_tree_min_height
        )
        can_increase = (
            self._opening_tree_max_height > 0
            and self._opening_tree_current_height < self._opening_tree_max_height
        )
        if self._opening_tree_decrease_button is not None:
            self._opening_tree_decrease_button.setEnabled(can_decrease)
        if self._opening_tree_increase_button is not None:
            self._opening_tree_increase_button.setEnabled(can_increase)

    def _adjust_endgame_tree_height(self, delta: int) -> None:
        """Adjust the endgame type tree height by delta, clamped to configured min/max."""
        if not self._endgame_tree_widget:
            return
        if self._endgame_tree_height_step <= 0:
            return
        new_height = self._endgame_tree_current_height + int(delta)
        if self._endgame_tree_min_height > 0:
            new_height = max(self._endgame_tree_min_height, new_height)
        if self._endgame_tree_max_height > 0:
            new_height = min(self._endgame_tree_max_height, new_height)
        if new_height == self._endgame_tree_current_height:
            return
        self._endgame_tree_current_height = new_height
        self._endgame_tree_widget.setFixedHeight(new_height)
        self._update_endgame_tree_height_buttons()

    def _update_endgame_tree_height_buttons(self) -> None:
        """Enable/disable endgame tree height buttons when min/max are reached."""
        if not self._endgame_tree_widget:
            return
        can_decrease = (
            self._endgame_tree_min_height > 0
            and self._endgame_tree_current_height > self._endgame_tree_min_height
        )
        can_increase = (
            self._endgame_tree_max_height > 0
            and self._endgame_tree_current_height < self._endgame_tree_max_height
        )
        if self._endgame_tree_decrease_button is not None:
            self._endgame_tree_decrease_button.setEnabled(can_decrease)
        if self._endgame_tree_increase_button is not None:
            self._endgame_tree_increase_button.setEnabled(can_increase)
    
    def _ensure_kpi_explain_popup(self) -> KpiExplainPopup:
        popup = self._kpi_explain_popup
        if popup is None:
            popup = KpiExplainPopup(self.config, self)
            self._kpi_explain_popup = popup
        return popup

    def _hide_kpi_explain_popup(self, *_args) -> None:
        popup = getattr(self, "_kpi_explain_popup", None)
        if popup is not None:
            popup.hide()

    def _hide_hover_popups(self, *_args) -> None:
        self._hide_kpi_explain_popup()
        chart = getattr(self, "_time_pressure_chart", None)
        if chart is not None:
            chart.hide_hover_popup()

    def hideEvent(self, event) -> None:  # noqa: N802
        self._hide_hover_popups()
        super().hideEvent(event)

    def _add_stat_row(self, grid: QGridLayout, row: int, label_text: str, value_text: str,
                     label_font: QFont, value_font: QFont, text_color: QColor,
                     *, kpi_id: Optional[str] = None, kpi_value: Optional[float] = None,
                     kpi_display: Optional[str] = None) -> None:
        """Add a statistics row to a grid.
        
        Grid has 3 columns: 0=label (left), 1=stretch (flexible), 2=value (right)
        """
        label = QLabel(label_text)
        label.setFont(label_font)
        label.setStyleSheet(f"color: rgb({text_color.red()}, {text_color.green()}, {text_color.blue()}); border: none; background: transparent;")
        label.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        # Set size policy to use preferred width but allow shrinking
        label.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Minimum)
        label.setMinimumWidth(0)  # Allow label to shrink if needed
        grid.addWidget(label, row, 0)
        
        # Column 1 is the stretch column - no widget needed, it's handled by column stretch
        
        tip = None
        if kpi_id is not None and kpi_value is not None:
            tip = build_kpi_tip(
                kpi_id,
                float(kpi_value),
                kpi_display if kpi_display is not None else value_text,
                self.config,
                value_label="Overall",
            )
        if tip is not None:
            value: QLabel = HoverableKpiValueLabel(value_text)
            value.attach_kpi_tip(tip, self._ensure_kpi_explain_popup())
        else:
            value = QLabel(value_text)
        value.setFont(value_font)
        value.setStyleSheet(f"color: rgb({text_color.red()}, {text_color.green()}, {text_color.blue()}); border: none; background: transparent;")
        value.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        # Set size policy to use preferred width but allow shrinking
        value.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Minimum)
        value.setMinimumWidth(0)  # Allow value to shrink if needed
        grid.addWidget(value, row, 2)  # Value in column 2
    
    def _add_stat_row_with_color(self, grid: QGridLayout, row: int, label_text: str, value_text: str,
                                 color: List[int], color_indicator_size: List[int], border_color: QColor,
                                 label_font: QFont, value_font: QFont, text_color: QColor) -> None:
        """Add a statistics row to a grid with a colored circle indicator."""
        # Create a horizontal layout for color indicator and label (close together)
        indicator_label_layout = QHBoxLayout()
        indicator_label_layout.setContentsMargins(0, 0, 0, 0)
        indicator_label_layout.setSpacing(5)  # Small spacing between indicator and label
        
        # Color indicator widget - use QLabel to avoid default widget borders
        color_widget = QLabel()
        color_widget.setFixedSize(color_indicator_size[0], color_indicator_size[1])
        # Ensure color is a valid tuple/list with 3 elements
        color_r = color[0] if isinstance(color, (list, tuple)) and len(color) >= 1 else 150
        color_g = color[1] if isinstance(color, (list, tuple)) and len(color) >= 2 else 150
        color_b = color[2] if isinstance(color, (list, tuple)) and len(color) >= 3 else 150
        color_widget.setStyleSheet(f"""
            QLabel {{
                background-color: rgb({color_r}, {color_g}, {color_b});
                border: none;
                border-radius: {color_indicator_size[0] // 2}px;
            }}
        """)
        color_widget.setText("")  # Empty text, just background color
        indicator_label_layout.addWidget(color_widget)
        
        # Label
        label = QLabel(label_text)
        label.setFont(label_font)
        label.setStyleSheet(f"color: rgb({text_color.red()}, {text_color.green()}, {text_color.blue()}); border: none;")
        label.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        indicator_label_layout.addWidget(label)
        indicator_label_layout.addStretch()  # Push content to the left
        
        # Create a widget to hold the indicator and label layout
        indicator_label_widget = QWidget()
        indicator_label_widget.setLayout(indicator_label_layout)
        # Ensure parent widget has no border that might show through
        indicator_label_widget.setStyleSheet("QWidget { border: none; background: transparent; }")
        grid.addWidget(indicator_label_widget, row, 0, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        
        # Value
        value = QLabel(value_text)
        value.setFont(value_font)
        value.setStyleSheet(f"color: rgb({text_color.red()}, {text_color.green()}, {text_color.blue()}); border: none;")
        value.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        grid.addWidget(value, row, 1)
    
    def _setup_move_classification_animation(self) -> None:
        """Setup animation for move classification legend fade in/out and width change."""
        if not self._move_classification_legend_widget or not self._move_classification_opacity_effect:
            return
        
        # Check if widget is still valid (not deleted)
        try:
            if not hasattr(self._move_classification_legend_widget, 'parent'):
                self._move_classification_legend_widget = None
                return
        except RuntimeError:
            # Widget was deleted
            self._move_classification_legend_widget = None
            return
        
        # Opacity animation
        opacity_animation = QPropertyAnimation(self._move_classification_opacity_effect, b"opacity", self)
        opacity_animation.setDuration(self.animation_duration)
        opacity_animation.setEasingCurve(QEasingCurve.Type.InOutQuad)
        
        # Width animation (to allow pie chart to expand) - animate both min and max width
        self._move_classification_width_animation = QPropertyAnimation(self._move_classification_legend_widget, b"maximumWidth", self)
        self._move_classification_width_animation.setDuration(self.animation_duration)
        self._move_classification_width_animation.setEasingCurve(QEasingCurve.Type.InOutQuad)
        
        # Also animate minimum width to ensure complete collapse
        self._move_classification_min_width_animation = QPropertyAnimation(self._move_classification_legend_widget, b"minimumWidth", self)
        self._move_classification_min_width_animation.setDuration(self.animation_duration)
        self._move_classification_min_width_animation.setEasingCurve(QEasingCurve.Type.InOutQuad)
        
        # Store full width for restoration
        if self._move_classification_full_width <= 0:
            self._move_classification_full_width = max(0, self._move_classification_legend_widget.sizeHint().width())
        
        self._move_classification_animation = QParallelAnimationGroup(self)
        self._move_classification_animation.addAnimation(opacity_animation)
        self._move_classification_animation.addAnimation(self._move_classification_width_animation)
        self._move_classification_animation.addAnimation(self._move_classification_min_width_animation)
        self._move_classification_animation.finished.connect(self._on_move_classification_animation_finished)

    def _player_stats_content_inner_width(self) -> int:
        """Width for children of ``content_layout`` (viewport minus that layout's left/right margins)."""
        sa = getattr(self, "scroll_area", None)
        lay = getattr(self, "content_layout", None)
        if sa is None or lay is None:
            return 0
        vw = sa.viewport().width()
        if vw <= 0:
            return 0
        m = lay.contentsMargins()
        return max(0, vw - m.left() - m.right())

    def _sync_player_stats_content_widget_width_to_viewport(self) -> None:
        """Keep scroll document width equal to the viewport so wide minimumSizeHints cannot force a horizontal bar."""
        cw = getattr(self, "content_widget", None)
        sa = getattr(self, "scroll_area", None)
        if cw is None or sa is None:
            return
        vw = sa.viewport().width()
        if vw <= 0:
            return
        cw.setFixedWidth(vw)
    
    def _update_move_classification_visibility(self) -> None:
        """Update visibility of move classification legend based on available width."""
        if not self._move_classification_legend_widget or not hasattr(self, 'scroll_area'):
            return
        
        # Get current width of the scroll area viewport (actual visible width)
        available_width = self.scroll_area.viewport().width()
        
        # If widget hasn't been laid out yet (width is 0), skip check
        if available_width == 0:
            return
        
        # Estimate minimum width needed for legend
        # Pie chart needs ~200px, legend needs ~250px, spacing ~20px
        # Total: ~470px, use threshold from config
        should_show = available_width >= self.move_classification_collapse_threshold
        
        # Get current state
        animation_running = False
        if self._move_classification_animation:
            animation_running = self._move_classification_animation.state() == QAbstractAnimation.State.Running
        
        is_visible = self._move_classification_visible
        
        # Only update if state changed and animation is not running
        if should_show != is_visible and not animation_running:
            self._set_move_classification_visible(should_show)
    
    def _set_move_classification_visible(self, visible: bool) -> None:
        """Set move classification legend visibility with animation."""
        if not self._move_classification_legend_widget or not self._move_classification_opacity_effect:
            return
        
        # Check if widget is still valid (not deleted)
        try:
            if not hasattr(self._move_classification_legend_widget, 'parent'):
                self._move_classification_legend_widget = None
                return
        except RuntimeError:
            # Widget was deleted
            self._move_classification_legend_widget = None
            return
        
        if not self._move_classification_animation or not self._move_classification_width_animation:
            # No animation - just set visibility and width
            try:
                self._move_classification_legend_widget.setVisible(visible)
                if visible:
                    self._move_classification_legend_widget.setMaximumWidth(16777215)  # QWIDGETSIZE_MAX
                else:
                    self._move_classification_legend_widget.setMaximumWidth(0)
                self._move_classification_visible = visible
            except RuntimeError:
                # Widget was deleted
                self._move_classification_legend_widget = None
            return
        
        if self._move_classification_visible == visible and not self._move_classification_visibility_pending:
            return
        
        self._move_classification_visibility_pending = True
        
        self._move_classification_animation.stop()
        
        try:
            if visible:
                self._move_classification_legend_widget.setVisible(True)
                # Restore full width
                if self._move_classification_full_width <= 0:
                    self._move_classification_full_width = max(0, self._move_classification_legend_widget.sizeHint().width())
            
            # Animate opacity
            current_opacity = self._move_classification_opacity_effect.opacity()
            self._move_classification_animation.animationAt(0).setStartValue(current_opacity)
            self._move_classification_animation.animationAt(0).setEndValue(1.0 if visible else 0.0)
            
            # Animate maximum width
            current_max_width = self._move_classification_legend_widget.maximumWidth()
            end_max_width = self._move_classification_full_width if visible else 0
            if end_max_width <= 0 and visible:
                end_max_width = max(0, self._move_classification_legend_widget.sizeHint().width())
        except RuntimeError:
            # Widget was deleted during operation
            self._move_classification_legend_widget = None
            return
        
        self._move_classification_width_animation.setStartValue(max(0, current_max_width))
        self._move_classification_width_animation.setEndValue(max(0, end_max_width))
        
        # Animate minimum width (to ensure complete collapse)
        current_min_width = self._move_classification_legend_widget.minimumWidth()
        end_min_width = 0 if not visible else self._move_classification_legend_widget.sizeHint().width()
        
        self._move_classification_min_width_animation.setStartValue(current_min_width)
        self._move_classification_min_width_animation.setEndValue(end_min_width)
        
        self._move_classification_animation.start()
    
    def _on_move_classification_animation_finished(self) -> None:
        """Handle move classification animation finished."""
        # Check if widgets are still valid before accessing
        if not self._move_classification_legend_widget:
            return
        try:
            if not hasattr(self._move_classification_legend_widget, 'parent'):
                self._move_classification_legend_widget = None
                return
        except RuntimeError:
            self._move_classification_legend_widget = None
            return
        
        self._move_classification_visible = not (self._move_classification_opacity_effect.opacity() < 0.5)
        self._move_classification_visibility_pending = False
        
        try:
            if not self._move_classification_visible:
                self._move_classification_legend_widget.setVisible(False)
                self._move_classification_legend_widget.setMaximumWidth(0)
                self._move_classification_legend_widget.setMinimumWidth(0)
            else:
                # Restore widths to allow natural sizing
                self._move_classification_legend_widget.setMaximumWidth(16777215)  # QWIDGETSIZE_MAX
                # Let minimum width be determined by content
            
            # Force layout update to redistribute space
            if self._move_accuracy_widget:
                try:
                    # Get the content layout (parent of pie chart and legend)
                    parent = self._move_classification_legend_widget.parent()
                    if parent:
                        layout = parent.layout()
                        if layout:
                            # Invalidate the layout to force recalculation
                            layout.invalidate()
                            parent.updateGeometry()
                            parent.update()
                            # Also update the move accuracy widget
                            if hasattr(self._move_accuracy_widget, 'updateGeometry'):
                                self._move_accuracy_widget.updateGeometry()
                                self._move_accuracy_widget.update()
                            # Force a layout recalculation
                            QApplication.processEvents()
                except RuntimeError:
                    # Widgets were deleted
                    self._move_accuracy_widget = None
                    self._move_classification_legend_widget = None
        except RuntimeError:
            # Widget was deleted during operation
            self._move_classification_legend_widget = None
    
    def _update_error_patterns_visibility(self) -> None:
        """Update error / repeated-position pattern row truncation based on width."""
        self._update_pattern_card_list_visibility(
            self._error_patterns_widget,
            self._error_pattern_items,
        )
        self._update_pattern_card_list_visibility(
            getattr(self, "_repeated_position_errors_widget", None),
            getattr(self, "_repeated_position_error_items", None) or [],
        )

    def _update_pattern_card_list_visibility(
        self,
        section_widget: Optional[QWidget],
        pattern_items: List[Dict[str, Any]],
    ) -> None:
        """Update pattern card visibility and text truncation based on available width."""
        if not section_widget or not hasattr(self, 'scroll_area'):
            return
        
        # Check if widget is still valid (not deleted)
        try:
            if not hasattr(section_widget, 'parent'):
                return
        except RuntimeError:
            return
        
        # Viewport width drives collapse thresholds; inner width matches the content track (layout margins).
        viewport_width = self.scroll_area.viewport().width()
        if viewport_width == 0:
            return
        inner_w = self._player_stats_content_inner_width()
        if inner_w <= 0:
            return

        # Determine if we should show full content or compact
        should_show_full = viewport_width >= self.error_patterns_collapse_threshold

        ui_config = self.config.get('ui', {})
        panel_config = ui_config.get('panels', {}).get('detail', {})
        player_stats_config = panel_config.get('player_stats', {})
        error_patterns_config = player_stats_config.get('error_patterns', {})
        label_font = getattr(self, '_error_patterns_label_font', None)
        value_font = getattr(self, '_error_patterns_value_font', None)
        text_color = getattr(self, '_error_patterns_text_color', None)
        if not label_font or not value_font or not text_color:
            return

        ep_lay = section_widget.layout()
        ep_m = ep_lay.contentsMargins() if ep_lay is not None else None
        ep_lr = (ep_m.left() + ep_m.right()) if ep_m is not None else 0
        row_budget = max(50, inner_w - ep_lr)

        # Update each error pattern item
        for pattern_data in pattern_items:
            button = pattern_data.get('button')
            desc_label = pattern_data.get('desc_label')
            full_text = pattern_data.get('full_text', '')
            freq_text = pattern_data.get('freq_text', '')

            if not desc_label:
                continue

            # Update button visibility with fade
            if button:
                if should_show_full:
                    button.setVisible(True)
                    button.setMaximumWidth(16777215)
                    if hasattr(button, 'graphicsEffect') and button.graphicsEffect():
                        button.graphicsEffect().setOpacity(1.0)
                else:
                    if not hasattr(button, 'graphicsEffect') or not button.graphicsEffect():
                        opacity_effect = QGraphicsOpacityEffect(button)
                        button.setGraphicsEffect(opacity_effect)
                    button.graphicsEffect().setOpacity(0.0)
                    button.setMaximumWidth(0)
                    button.setVisible(False)

            # Update block label content (two-line HTML). Keep title to one line (elide) so row height matches Games cards.
            item = pattern_data.get('item')
            item_margins_config = error_patterns_config.get('item_margins', [8, 6, 8, 6])
            item_margins = item_margins_config[0] + item_margins_config[2]
            severity_indicator_config = error_patterns_config.get('severity_indicator', {})
            indicator_size = severity_indicator_config.get('size', [12, 12])
            indicator_width = indicator_size[0]
            spacing = error_patterns_config.get('item_spacing', 8)
            truncation_config = error_patterns_config.get('truncation', {})
            min_text_width = truncation_config.get('min_text_width', 50)
            # Reserve space for the View button when visible so the title elides to one line.
            # Use the actual widget size hint (instead of a hardcoded pixel guess) to be robust across fonts/themes.
            button_reserve = 0
            if should_show_full and button and button.isVisible():
                try:
                    button_reserve = int(button.sizeHint().width()) + spacing
                except Exception:
                    button_reserve = 90
            estimated_available = max(
                min_text_width,
                row_budget - item_margins - indicator_width - spacing - button_reserve,
            )
            font_metrics = QFontMetrics(label_font)
            title_one_line = font_metrics.elidedText(full_text, Qt.TextElideMode.ElideRight, estimated_available)

            if should_show_full:
                html = self._build_two_line_html(
                    title_one_line, freq_text, error_patterns_config,
                    label_font, value_font, text_color,
                )
                desc_label.setTextFormat(Qt.TextFormat.RichText)
                desc_label.setText(html)
                desc_label.setWordWrap(False)
                # Fixed width keeps rich-text QLabel minimumSizeHint from exceeding the row (horizontal scrollbar).
                desc_label.setFixedWidth(estimated_available)
                desc_label.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
                if item:
                    item.setFixedWidth(row_budget)
                    item.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
            else:
                html = self._build_two_line_html(
                    title_one_line, "", error_patterns_config,
                    label_font, value_font, text_color,
                )
                desc_label.setTextFormat(Qt.TextFormat.RichText)
                desc_label.setText(html)
                desc_label.setWordWrap(False)
                desc_label.setFixedWidth(estimated_available)
                desc_label.setSizePolicy(QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Fixed)
                if item:
                    item.setFixedWidth(row_budget)
                    item.setSizePolicy(QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Minimum)

    def _update_top_games_visibility(self) -> None:
        """Update Games by Performance button visibility based on available width.

        Uses the same collapse threshold and fade-out behavior as error patterns.
        """
        if not self._top_games_widget or not hasattr(self, 'scroll_area'):
            return

        # Check if widget is still valid (not deleted) - can happen after content rebuild during bulk analysis
        try:
            if not hasattr(self._top_games_widget, 'parent'):
                self._top_games_widget = None
                return
        except RuntimeError:
            self._top_games_widget = None
            self._top_games_items = []
            return

        # Get current width of the scroll area viewport
        available_width = self.scroll_area.viewport().width()

        if available_width == 0:
            return

        # Reuse the error patterns collapse threshold for consistent behavior
        should_show_full = available_width >= self.error_patterns_collapse_threshold

        for item_data in self._top_games_items:
            button = item_data.get('button')
            if not button:
                continue
            try:
                # Update button visibility with the same fade pattern as error patterns
                if should_show_full:
                    button.setVisible(True)
                    button.setMaximumWidth(16777215)  # QWIDGETSIZE_MAX
                    if hasattr(button, 'graphicsEffect') and button.graphicsEffect():
                        button.graphicsEffect().setOpacity(1.0)
                else:
                    if not hasattr(button, 'graphicsEffect') or not button.graphicsEffect():
                        opacity_effect = QGraphicsOpacityEffect(button)
                        button.setGraphicsEffect(opacity_effect)
                    button.graphicsEffect().setOpacity(0.0)
                    button.setMaximumWidth(0)
                    button.setVisible(False)
            except RuntimeError:
                # Button was deleted (e.g. content rebuilt before this timer ran)
                continue
    
    def _update_openings_visibility(self) -> None:
        """Update openings rows based on available width (show/hide opening names)."""
        if not self._openings_widget or not hasattr(self, 'scroll_area'):
            return
        
        # Check if widget is still valid (not deleted)
        try:
            if not hasattr(self._openings_widget, 'parent'):
                self._openings_widget = None
                return
        except RuntimeError:
            # Widget was deleted
            self._openings_widget = None
            return
        
        viewport_width = self.scroll_area.viewport().width()
        if viewport_width == 0:
            return
        inner_w = self._player_stats_content_inner_width()
        if inner_w <= 0:
            return

        # Determine whether to show full names or elided (shortened) names
        show_full_names = viewport_width >= self.openings_collapse_threshold

        # QGridLayout column minimums (ECO + name) were forcing ~612px width even when names are elided.
        eco_full = max(0, int(getattr(self, "_openings_eco_col_min", 150)))
        name_full = max(0, int(getattr(self, "_openings_name_col_min", 100)))
        for grid in list(getattr(self, "_openings_grids", [])):
            try:
                if show_full_names:
                    grid.setColumnMinimumWidth(0, eco_full)
                    grid.setColumnMinimumWidth(1, name_full)
                else:
                    narrow_eco = max(28, min(eco_full, inner_w // 6))
                    grid.setColumnMinimumWidth(0, narrow_eco)
                    grid.setColumnMinimumWidth(1, 0)
            except RuntimeError:
                continue

        # Update opening tree header hint and columns based on width (when tree is present)
        if self._opening_tree_widget is not None:
            try:
                header_item = self._opening_tree_widget.headerItem()
                if header_item is not None:
                    if show_full_names:
                        header_item.setText(0, self._opening_tree_header_with_hint)
                    else:
                        header_item.setText(0, self._opening_tree_header_compact)

                # Simple, threshold-driven column visibility:
                # When narrow, keep: 0=Move/Opening, 1=Total, 5=Phase Acc.
                # Hide: 2=White, 3=Black, 4=Game Acc.
                col_count = self._opening_tree_widget.columnCount()
                if show_full_names:
                    # Show all columns when there is enough width.
                    for col in range(col_count):
                        self._opening_tree_widget.setColumnHidden(col, False)
                else:
                    # Narrow view: hide less important numeric columns.
                    for col in range(col_count):
                        if col in (2, 3, 4):
                            self._opening_tree_widget.setColumnHidden(col, True)
                        else:
                            self._opening_tree_widget.setColumnHidden(col, False)
            except RuntimeError:
                # Tree widget may have been deleted
                self._opening_tree_widget = None

        # Update endgame tree header hint and columns based on width (when tree is present)
        if self._endgame_tree_widget is not None:
            try:
                header_item = self._endgame_tree_widget.headerItem()
                if header_item is not None:
                    if show_full_names:
                        header_item.setText(0, self._endgame_tree_header_with_hint)
                    else:
                        header_item.setText(0, self._endgame_tree_header_compact)

                # Same behavior as opening tree:
                # Keep: 0=Endgame type, 1=Total, 5=Phase Acc.
                # Hide: 2=White, 3=Black, 4=Game Acc.
                col_count = self._endgame_tree_widget.columnCount()
                if show_full_names:
                    for col in range(col_count):
                        self._endgame_tree_widget.setColumnHidden(col, False)
                else:
                    for col in range(col_count):
                        if col in (2, 3, 4):
                            self._endgame_tree_widget.setColumnHidden(col, True)
                        else:
                            self._endgame_tree_widget.setColumnHidden(col, False)
            except RuntimeError:
                self._endgame_tree_widget = None
        
        # Update each openings row: truncate or restore the middle (name) column
        for item_data in self._openings_items:
            name_label: Optional[QLabel] = item_data.get("name_label")
            full_name: str = item_data.get("full_name", "")
            if not name_label:
                continue
            if not full_name:
                continue

            if show_full_names:
                # Restore full name
                name_label.setText(full_name)
            else:
                # Elide name text based on available width so ECO and metrics stay visible
                panel_config = self.config.get('ui', {}).get('panels', {}).get('detail', {})
                player_stats_config = panel_config.get('player_stats', {})
                openings_config = player_stats_config.get('openings', {})
                label_column_width = openings_config.get('label_column_width', 120)
                margins_width = openings_config.get('margins_width', 40)
                min_name_width = openings_config.get('min_value_width', 150)
                # Reserve some space for ECO and numeric columns (~140px as heuristic)
                reserved_for_other = label_column_width + margins_width + 140
                encyclopedia_btn = item_data.get("encyclopedia_btn")
                if encyclopedia_btn is not None:
                    reserved_for_other += int(
                        self.config["ui"]["panels"]["detail"]["player_stats"]["openings"][
                            "encyclopedia_button_size"
                        ]
                    )
                max_name_width = max(min_name_width, inner_w - reserved_for_other)

                metrics = QFontMetrics(name_label.font())
                elided = metrics.elidedText(full_name, Qt.TextElideMode.ElideRight, max_name_width)
                name_label.setText(elided)

    def _debug_player_stats_horizontal_scroll_after_resize(self) -> None:
        """TEMPORARY: print why horizontal scrollbar may appear (viewport vs content min widths).

        All output goes to stderr under prefix [PlayerStatsScrollDebug]. Toggle module flag
        ``_DEBUG_PLAYER_STATS_HORIZONTAL_SCROLL`` to disable.
        """
        import sys

        if not _DEBUG_PLAYER_STATS_HORIZONTAL_SCROLL:
            return

        tag = "[PlayerStatsScrollDebug]"
        cw = getattr(self, "content_widget", None)
        sa = getattr(self, "scroll_area", None)
        if cw is None or sa is None:
            print(f"{tag} skip: missing content_widget or scroll_area", file=sys.stderr)
            return

        try:
            vp = sa.viewport()
            vw, vh = vp.width(), vp.height()
            sb = sa.horizontalScrollBar()
            sb_vis = sb.isVisible() if sb is not None else False
            sb_page = sb.pageStep() if sb is not None else 0
            sb_max = sb.maximum() if sb is not None else 0
            sb_val = sb.value() if sb is not None else 0

            cw_min_w = cw.minimumWidth()
            cw_w = cw.width()
            cw_max_w = cw.maximumWidth()
            cw_sh = cw.sizeHint()
            cw_msh = cw.minimumSizeHint()

            print(
                f"{tag} viewport={vw}x{vh}  content_widget: width={cw_w} minW={cw_min_w} maxW={cw_max_w} "
                f"sizeHint.w={cw_sh.width()} minSizeHint.w={cw_msh.width()}",
                file=sys.stderr,
            )
            print(
                f"{tag} horizontalScrollBar: visible={sb_vis} value={sb_val} max={sb_max} pageStep={sb_page}",
                file=sys.stderr,
            )
            print(
                f"{tag} thresholds: move_classification>={getattr(self, 'move_classification_collapse_threshold', '?')} "
                f"error_patterns>={getattr(self, 'error_patterns_collapse_threshold', '?')} "
                f"openings>={getattr(self, 'openings_collapse_threshold', '?')}",
                file=sys.stderr,
            )

            if vw <= 0:
                print(f"{tag} skip widget walk: viewport width is 0 (not laid out yet)", file=sys.stderr)
                return

            widgets: List[QWidget] = [cw]
            try:
                widgets.extend(cw.findChildren(QWidget))
            except RuntimeError:
                print(f"{tag} aborted: content_widget invalid during findChildren", file=sys.stderr)
                return

            rows: List[Tuple[int, str, str, int, int, int, int, str, bool, str]] = []
            for w in widgets:
                try:
                    vis = w.isVisible()
                    min_w = w.minimumWidth()
                    max_w = w.maximumWidth()
                    sh_w = w.sizeHint().width()
                    msh_w = w.minimumSizeHint().width()
                    pol = w.sizePolicy().horizontalPolicy()
                    pol_name = str(pol).split(".")[-1] if pol is not None else "?"
                    eff = max(min_w, msh_w, sh_w)
                    cls = type(w).__name__
                    oname = w.objectName() or ""
                    prop_sec = ""
                    try:
                        sid = w.property("player_stats_section_id")
                        sname = w.property("section_name")
                        if sid:
                            prop_sec = str(sid)
                        elif sname:
                            prop_sec = str(sname)
                    except Exception:
                        prop_sec = ""
                    rows.append((eff, cls, oname, min_w, msh_w, sh_w, max_w, pol_name, vis, prop_sec))
                except RuntimeError:
                    continue

            rows.sort(key=lambda r: r[0], reverse=True)
            over = [r for r in rows if r[0] > vw]
            print(
                f"{tag} widgets with max(minW,minSizeHint.w,sizeHint.w) > viewport_w ({vw}): {len(over)}",
                file=sys.stderr,
            )
            limit = 35
            for i, r in enumerate(over[:limit]):
                eff, cls, oname, min_w, msh_w, sh_w, max_w, pol_name, vis, prop_sec = r
                sec = f" section={prop_sec!r}" if prop_sec else ""
                print(
                    f"{tag}   #{i+1} eff={eff} vis={vis} {cls} name={oname!r}{sec} "
                    f"minW={min_w} mshW={msh_w} shW={sh_w} maxW={max_w} hPolicy={pol_name}",
                    file=sys.stderr,
                )

            # Second pass: top eff overall (even if <= vw) for context
            print(f"{tag} top {limit} by eff (all descendants):", file=sys.stderr)
            for i, r in enumerate(rows[:limit]):
                eff, cls, oname, min_w, msh_w, sh_w, max_w, pol_name, vis, prop_sec = r
                sec = f" section={prop_sec!r}" if prop_sec else ""
                print(
                    f"{tag}   #{i+1} eff={eff} vis={vis} {cls} name={oname!r}{sec} "
                    f"minW={min_w} mshW={msh_w} shW={sh_w} maxW={max_w} hPolicy={pol_name}",
                    file=sys.stderr,
                )
        except Exception as e:
            print(f"{tag} error: {e}", file=sys.stderr)

    def _on_resize_debounce_timeout(self) -> None:
        """Run all visibility updates once after resize has settled (avoids stack overflow from rapid resizes)."""
        if self._updating_visibility:
            return
        self._updating_visibility = True
        try:
            self._sync_player_stats_content_widget_width_to_viewport()
            self._update_move_classification_visibility()
            self._update_top_games_visibility()
            self._update_error_patterns_visibility()
            self._update_openings_visibility()
        finally:
            self._updating_visibility = False
        self._debug_player_stats_horizontal_scroll_after_resize()
        try:
            self._sync_bottom_stretch()
        except Exception:
            pass

    def eventFilter(self, obj: QWidget, event: QEvent) -> bool:
        """Event filter to monitor width changes for responsive layout."""
        if obj == self.scroll_area and event.type() == QEvent.Type.Resize:
            # Skip scheduling while building content to avoid deep stack during live updates
            if getattr(self, '_building_content', False):
                return super().eventFilter(obj, event)
            # Debounce: one coalesced update after resizes settle (avoids 0xc00000fd during bulk analysis)
            self._resize_debounce_timer.stop()
            self._resize_debounce_timer.start(self._resize_debounce_ms)
        elif obj == self.scroll_area and event.type() in {
            QEvent.Type.StyleChange,
            QEvent.Type.Polish,
            QEvent.Type.PolishRequest,
        }:
            # Theme switches trigger repolish; keep the scroll content pinned to the top immediately,
            # so the selection header doesn't momentarily appear centered in the viewport on macOS.
            try:
                self.scroll_area.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
            except Exception:
                pass
            try:
                QTimer.singleShot(0, self._sync_bottom_stretch)
            except Exception:
                pass
        return super().eventFilter(obj, event)
    
    def _ensure_player_stats_time_series_context_menu_controller(self) -> None:
        if self._ps_ts_context_menu_controller is not None:
            return
        from app.views.menus.player_stats_time_series_menu import PlayerStatsTimeSeriesMenuController
        from app.views.style import StyleManager

        def _style_ts_submenu(m: QMenu) -> None:
            StyleManager.style_context_menu(m, self.config)

        self._ps_ts_context_menu_controller = PlayerStatsTimeSeriesMenuController(self, _style_ts_submenu)

    def _ensure_player_stats_activity_heatmap_context_menu_controller(self) -> None:
        if self._ps_ah_context_menu_controller is not None:
            return
        from app.views.menus.player_stats_activity_heatmap_menu import (
            PlayerStatsActivityHeatmapMenuController,
        )
        from app.views.style import StyleManager

        def _style_ah_submenu(m: QMenu) -> None:
            StyleManager.style_context_menu(m, self.config)

        self._ps_ah_context_menu_controller = PlayerStatsActivityHeatmapMenuController(
            self, _style_ah_submenu
        )

    def _ensure_player_stats_accuracy_distribution_context_menu_controller(self) -> None:
        if self._ps_ad_context_menu_controller is not None:
            return
        from app.views.menus.player_stats_accuracy_distribution_menu import (
            PlayerStatsAccuracyDistributionMenuController,
        )
        from app.views.style import StyleManager

        def _style_ad_submenu(m: QMenu) -> None:
            StyleManager.style_context_menu(m, self.config)

        self._ps_ad_context_menu_controller = PlayerStatsAccuracyDistributionMenuController(
            self, _style_ad_submenu
        )

    def contextMenuEvent(self, event: QContextMenuEvent) -> None:
        """Handle context menu event for copying sections or full stats.
        
        Args:
            event: Context menu event.
        """
        if not self.current_stats:
            return
        
        # Find which section was clicked by checking widget geometries
        section_name = None
        click_in_opening_tree = False
        click_in_endgame_tree = False
        
        try:
            if hasattr(self, 'content_widget') and self.content_widget:
                # Get global position
                global_pos = event.globalPos()
                
                # Check all section containers to see if click is within their bounds
                for i in range(self.content_layout.count()):
                    item = self.content_layout.itemAt(i)
                    if item and item.widget():
                        widget = item.widget()
                        section = widget.property("section_name")
                        if section:
                            # Get widget's global geometry
                            widget_global_pos = widget.mapToGlobal(QPoint(0, 0))
                            widget_global_rect = widget.geometry()
                            widget_global_rect.moveTopLeft(widget_global_pos)
                            
                            # Check if click is within this widget's bounds
                            if widget_global_rect.contains(global_pos):
                                section_name = section
                                # Additionally track if click is inside the opening tree widget
                                if section == "Opening tree" and self._opening_tree_widget is not None:
                                    click_in_opening_tree = True
                                # Track if click is inside the endgame type tree widget
                                if section == "Endgame tree" and self._endgame_tree_widget is not None:
                                    try:
                                        tree_global_pos = self._endgame_tree_widget.mapToGlobal(QPoint(0, 0))
                                        tree_global_rect = self._endgame_tree_widget.geometry()
                                        tree_global_rect.moveTopLeft(tree_global_pos)
                                        if tree_global_rect.contains(global_pos):
                                            click_in_endgame_tree = True
                                    except (RuntimeError, AttributeError, TypeError):
                                        click_in_endgame_tree = False
                                break
        except (RuntimeError, AttributeError, TypeError):
            # If detection fails, just show full stats option
            pass
        
        from app.views.menus.player_stats_context_menu import build_player_stats_context_menu

        menu = build_player_stats_context_menu(
            self,
            section_name=section_name,
            click_in_opening_tree=click_in_opening_tree,
            click_in_endgame_tree=click_in_endgame_tree,
        )
        menu.exec(event.globalPos())
    
    def _get_top_games_summary_for_copy(self):
        """Get (best_count, best_min_acc, best_max_acc, worst_count, worst_min_acc, worst_max_acc) for clipboard text."""
        if not self._stats_controller or not self.current_stats:
            return None
        ui_config = self.config.get("ui", {})
        top_games_config = ui_config.get("panels", {}).get("detail", {}).get("player_stats", {}).get("top_games", {})
        max_best = int(top_games_config.get("max_best", 3))
        max_worst = int(top_games_config.get("max_worst", 3))
        try:
            best_count, best_min_acc, best_max_acc = self._stats_controller.get_top_best_games_summary(max_best)
            worst_count, worst_min_acc, worst_max_acc = self._stats_controller.get_top_worst_games_summary(max_worst, max_best)
            return (best_count, best_min_acc, best_max_acc, worst_count, worst_min_acc, worst_max_acc)
        except Exception:
            return None

    def _copy_section_to_clipboard(self, section_name: str) -> None:
        """Copy a specific section to clipboard.
        
        Args:
            section_name: Name of the section to copy.
        """
        if not self.current_stats:
            return
        
        from app.utils.player_stats_text_formatter import PlayerStatsTextFormatter
        current_player = self._stats_controller.get_current_player() if self._stats_controller else None
        top_games_summary = self._get_top_games_summary_for_copy() if section_name == "Top Games" else None

        # Special handling for Opening tree: build summary from controller tree data
        if section_name == "Opening tree":
            opening_tree_summary_lines = self._build_opening_tree_summary_lines()
            if opening_tree_summary_lines:
                title = "Opening tree (first 2 moves)"
                header = [title, "=" * len(title), ""]
                text = "\n".join(header + opening_tree_summary_lines)
            else:
                text = "\n".join([section_name, "=" * len(section_name), ""])
        else:
            text = PlayerStatsTextFormatter.format_section(
                self.current_stats,
                (
                    self._visible_error_patterns()
                    if section_name == "Error Patterns"
                    else (
                        getattr(self, "current_repeated_position_patterns", None) or []
                        if section_name == "Repeated Position Errors"
                        else self.current_patterns
                    )
                ),
                section_name,
                current_player or "Player",
                top_games_summary=top_games_summary,
                clock_time_config=self.config["clock_time"],
            )
        
        if text:
            clipboard = QApplication.clipboard()
            clipboard.setText(text)
            
            if self._stats_controller:
                self._stats_controller.set_status(f"Copied '{section_name}' section to clipboard")
    
    def _build_opening_tree_summary_lines(self) -> List[str]:
        """Build compact text summary lines for the opening tree (first two plies)."""
        lines: List[str] = []
        if not self._stats_controller:
            return lines
        try:
            # Reuse the same config-driven depth and min_games as the UI tree
            ui_config = self.config.get("ui", {})
            panel_config = ui_config.get("panels", {}).get("detail", {})
            player_stats_config = panel_config.get("player_stats", {})
            tree_config = player_stats_config.get("opening_tree", {})
            max_depth = int(tree_config.get("max_depth", 12))
            min_games = int(tree_config.get("min_games", 1))
            opening_tree = self._stats_controller.get_opening_tree(
                max_depth=max_depth, min_games=min_games
            )
            # We only care about the first 2 plies (root moves + replies)
            root_children = opening_tree.get("children", {}) or {}
            if not root_children:
                return lines
            # Sort root moves by total games descending
            sorted_roots = sorted(
                root_children.items(),
                key=lambda kv: kv[1].get("games", 0),
                reverse=True,
            )
            for san_root, root_node in sorted_roots:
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

                # Build label with optional ECO / opening name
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

                # Child replies (second ply)
                child_nodes = root_node.get("children", {}) or {}
                if not child_nodes:
                    continue
                # Sort replies by games descending and limit to a few
                sorted_replies = sorted(
                    child_nodes.items(),
                    key=lambda kv: kv[1].get("games", 0),
                    reverse=True,
                )
                max_replies = 3
                for idx, (san_reply, reply_node) in enumerate(sorted_replies):
                    if idx >= max_replies:
                        break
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
        except Exception:
            lines = []
        return lines
    
    def _copy_full_stats_to_clipboard(self) -> None:
        """Copy the full stats to clipboard."""
        if not self.current_stats:
            return
        
        from app.utils.player_stats_text_formatter import PlayerStatsTextFormatter
        current_player = self._stats_controller.get_current_player() if self._stats_controller else None
        top_games_summary = self._get_top_games_summary_for_copy()
        # Build a compact opening tree summary (first two plies) for text export
        opening_tree_summary_lines: List[str] = self._build_opening_tree_summary_lines()

        text = PlayerStatsTextFormatter.format_full_stats(
            self.current_stats,
            self._visible_error_patterns(),
            current_player or "Player",
            top_games_summary=top_games_summary,
            opening_tree_summary_lines=opening_tree_summary_lines if opening_tree_summary_lines else None,
            section_visibility=self._section_visibility_prefs,
            repeated_position_patterns=getattr(
                self, "current_repeated_position_patterns", None
            )
            or [],
            clock_time_config=self.config["clock_time"],
        )
        
        if text:
            clipboard = QApplication.clipboard()
            clipboard.setText(text)
            
            if self._stats_controller:
                self._stats_controller.set_status("Copied player statistics to clipboard")

    def _export_pdf_report(self) -> None:
        """Export a print-optimized PDF report for the current player stats."""
        if not self.current_stats:
            return

        from PyQt6.QtWidgets import QFileDialog
        from app.services.player_stats_pdf_service import (
            PlayerStatsPDFService,
            default_player_stats_pdf_filename,
        )

        current_player = (
            self._stats_controller.get_current_player() if self._stats_controller else None
        ) or "Player"
        suggested = default_player_stats_pdf_filename(current_player)
        path, _ = QFileDialog.getSaveFileName(
            self,
            "Export PDF Report",
            suggested,
            "PDF Files (*.pdf)",
        )
        if not path:
            return

        profile_name = None
        if self._stats_controller is not None:
            try:
                profile_name = self._stats_controller.get_player_stats_active_profile()
            except Exception:
                profile_name = None

        try:
            opening_tree_data = None
            games_by_performance = None
            significant_moves = None
            if self._stats_controller:
                try:
                    ui_config = self.config.get("ui", {})
                    panel_config = ui_config.get("panels", {}).get("detail", {})
                    player_stats_config = panel_config.get("player_stats", {})
                    tree_config = player_stats_config.get("opening_tree", {})
                    max_depth = int(tree_config.get("max_depth", 12))
                    min_games = int(tree_config.get("min_games", 1))
                    opening_tree_data = self._stats_controller.get_opening_tree(
                        max_depth=max_depth, min_games=min_games
                    )
                except Exception:
                    opening_tree_data = None
                try:
                    top_games_config = (
                        self.config.get("ui", {})
                        .get("panels", {})
                        .get("detail", {})
                        .get("player_stats", {})
                        .get("top_games", {})
                    )
                    max_best = int(top_games_config.get("max_best", 3))
                    max_worst = int(top_games_config.get("max_worst", 3))
                    games_by_performance = (
                        self._stats_controller.get_games_by_performance_for_report(
                            max_best, max_worst
                        )
                    )
                except Exception:
                    games_by_performance = None
                try:
                    ps_cfg = (
                        self.config.get("ui", {})
                        .get("panels", {})
                        .get("detail", {})
                        .get("player_stats", {})
                    )
                    sig_cfg = ps_cfg.get("significant_moves", {}) or {}
                    pdf_cap = int(
                        (ps_cfg.get("pdf_report", {}) or {}).get(
                            "max_significant_moves_per_category", 5
                        )
                    )
                    def _cap(section_key: str, legacy_key: Optional[str] = None) -> int:
                        section = sig_cfg.get(section_key) or (
                            ps_cfg.get(legacy_key, {}) if legacy_key else {}
                        )
                        ui_max = int((section or {}).get("max_moves", 999))
                        return max(0, min(ui_max, pdf_cap))

                    significant_moves = (
                        self._stats_controller.get_significant_moves_for_report(
                            max_brilliant=_cap("brilliant_moves", "brilliant_moves"),
                            max_misses=_cap("misses"),
                            max_blunders=_cap("blunders"),
                            max_pressure_blunders=_cap("pressure_blunders"),
                        )
                    )
                except Exception:
                    significant_moves = None

            PlayerStatsPDFService(self.config).export(
                path,
                stats=self.current_stats,
                patterns=self._visible_error_patterns(),
                player_name=current_player,
                section_visibility=self._section_visibility_prefs,
                profile_name=profile_name,
                top_games_summary=self._get_top_games_summary_for_copy(),
                games_by_performance=games_by_performance,
                significant_moves=significant_moves,
                opening_tree_summary_lines=self._build_opening_tree_summary_lines() or None,
                opening_tree_data=opening_tree_data,
                repeated_position_patterns=getattr(
                    self, "current_repeated_position_patterns", None
                )
                or [],
            )
            if self._stats_controller:
                self._stats_controller.set_status(f"PDF report saved: {path}")
        except Exception as e:
            if self._stats_controller:
                self._stats_controller.set_status(f"PDF export failed: {e}")
            else:
                from app.services.logging_service import LoggingService

                LoggingService.get_instance().error(
                    f"Player stats PDF export failed: {e}", exc_info=e
                )

