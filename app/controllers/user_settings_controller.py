"""Apply and collect main-window user settings.

The main window stays responsible for composing widgets and wiring signals.
This controller loads persisted settings onto those widgets and collects
window/view state before persistence.
"""

from __future__ import annotations

from typing import Any, Dict, Optional

from PyQt6.QtCore import QTimer


class UserSettingsController:
    """Apply persisted settings to the main window and collect them on save."""

    def __init__(self, config: dict[str, Any]) -> None:
        self.config = config

    def set_config(self, config: dict[str, Any]) -> None:
        self.config = config

    def apply_to_window(self, window: Any) -> None:
        """Load user settings and apply them to the UI.
        
        Settings are loaded in the same order as they appear in the menu structure.
        """
        # Get singleton service instance (all components use the same instance)
        from app.services.user_settings_service import UserSettingsService
        settings_service = UserSettingsService.get_instance()
        settings = settings_service.get_settings()
        
        # Store settings service reference for saving later
        window._settings_service = settings_service

        # Detail tabs + related top-level menus (View → Show/Hide)
        window._apply_detail_panel_visibility()

        if hasattr(window, "detail_panel"):
            psv = getattr(window.detail_panel, "player_stats_view", None)
            if psv:
                # Menubar is built before detail_panel; wire Player Stats toggles once the view exists.
                actions = getattr(window, "_player_stats_section_actions", None)
                if actions:
                    window.controller.get_menu_options_sync_controller().bind_player_stats(
                        view=psv,
                        section_actions=actions,
                    )
                else:
                    psv.reload_player_stats_section_prefs_from_settings()

                # Initialize Player Stats working state from the active profile snapshot.
                # The working-state keys are not persisted on exit; profiles are the source of truth.
                try:
                    from app.services.user_settings_service import UserSettingsService

                    active_ps_profile = (
                        UserSettingsService.get_instance().get_model().get_player_stats_active_profile()
                    )
                    window.controller.get_player_stats_profile_controller().set_active_profile(
                        active_ps_profile
                    )
                except Exception:
                    pass

        if hasattr(window, "_sync_player_stats_time_series_menu_from_settings"):
            window._sync_player_stats_time_series_menu_from_settings()
        if hasattr(window, "_sync_player_stats_activity_heatmap_menu_from_settings"):
            window._sync_player_stats_activity_heatmap_menu_from_settings()
        if hasattr(window, "_sync_player_stats_accuracy_distribution_menu_from_settings"):
            window._sync_player_stats_accuracy_distribution_menu_from_settings()

        # First-run welcome message: only set a pending flag here.
        # The actual dialog is shown in `showEvent()` so the main window
        # appears first.
        ui_settings = settings.get("ui", {}) if isinstance(settings.get("ui", {}), dict) else {}
        welcome_shown = bool(ui_settings.get("welcome_shown", False))
        if not welcome_shown:
            welcome_cfg = window.config.get("ui", {}).get("welcome_dialog", {})
            window._welcome_dialog_title = welcome_cfg.get("title", "Welcome to CARA")
            window._welcome_dialog_message = welcome_cfg.get(
                "message",
                'Hi!<br><br>Thanks for installing CARA. On this first start, start with <a href="manual://getting-started">Getting Started</a> (engines, analysis, and navigating moves).',
            )
            window._welcome_dialog_pending = True
        
        # Update controller with settings service (should already be the same instance)
        window.controller.user_settings_service = settings_service
        # Reload settings in game analysis controller
        window.controller.game_analysis_controller.user_settings_service = settings_service
        window.controller.game_analysis_controller.reload_settings()
        
        board_model = window.controller.get_board_controller().get_board_model()
        board_visibility = settings.get("board_visibility", {})
        
        # Load annotation layer visibility
        show_annotations_layer = board_visibility.get("show_annotations_layer", True)
        if window.controller and window.controller.get_annotation_controller():
            annotation_model = window.controller.get_annotation_controller().get_annotation_model()
            # Set visibility (this will emit signal if changed)
            annotation_model.set_show_annotations(show_annotations_layer)
            # Connect signal to update menu (only connect once)
            try:
                annotation_model.annotations_visibility_changed.disconnect(window._on_annotations_layer_visibility_changed)
            except (TypeError, RuntimeError):
                pass  # Not connected yet, that's fine
            annotation_model.annotations_visibility_changed.connect(window._on_annotations_layer_visibility_changed)
            # Update menu state
            if hasattr(window, 'show_annotations_layer_action'):
                window.show_annotations_layer_action.setChecked(show_annotations_layer)
        
        # Annotation moves list highlight: wire annotation model to moves list and load toggle state
        annotations_settings = settings.get("annotations", {})
        highlight_annotated_moves = annotations_settings.get("highlight_annotated_moves_in_list", False)
        if hasattr(window, 'detail_panel') and hasattr(window.detail_panel, 'moveslist_model'):
            moveslist_model = window.detail_panel.moveslist_model
            annotation_controller = window.controller.get_annotation_controller() if window.controller else None
            if annotation_controller:
                moveslist_model.set_annotation_model(annotation_controller.get_annotation_model())
            moveslist_model.set_highlight_annotated_moves(highlight_annotated_moves)
        if hasattr(window, 'highlight_annotated_moves_action'):
            window.highlight_annotated_moves_action.setChecked(highlight_annotated_moves)
        
        # ===== BOARD MENU SETTINGS (in menu order) =====
        use_3d_board = bool(board_visibility.get("use_3d_board", False))
        board_model.set_use_3d_board(use_3d_board)
        if hasattr(window, "_update_use_3d_board_action_state"):
            window._update_use_3d_board_action_state(use_3d_board)

        # Show Game Info
        show_game_info = board_visibility.get("show_game_info", True)
        board_model.set_show_game_info(show_game_info)
        window._update_game_info_action_state(show_game_info)
        
        # Show Coordinates
        show_coordinates = board_visibility.get("show_coordinates", True)
        board_model.set_show_coordinates(show_coordinates)
        window._update_coordinates_action_state(show_coordinates)
        
        # Show Turn Indicator
        show_turn_indicator = board_visibility.get("show_turn_indicator", True)
        board_model.set_show_turn_indicator(show_turn_indicator)
        window._update_turn_indicator_action_state(show_turn_indicator)

        # Show Castling Rights
        show_castling_rights_widget = board_visibility.get("show_castling_rights_widget", True)
        if hasattr(board_model, "set_show_castling_rights_widget"):
            board_model.set_show_castling_rights_widget(show_castling_rights_widget)
        window._update_castling_rights_widget_action_state(show_castling_rights_widget)
        
        # Show Material
        show_material_widget = board_visibility.get("show_material_widget", False)
        board_model.set_show_material_widget(show_material_widget)
        window._update_material_widget_action_state(show_material_widget)

        # Show Game Tags
        show_game_tags_widget = board_visibility.get("show_game_tags_widget", True)
        board_model.set_show_game_tags_widget(show_game_tags_widget)
        window._update_game_tags_widget_action_state(show_game_tags_widget)

        show_white_clock_widget = board_visibility.get("show_white_clock_widget", True)
        board_model.set_show_white_clock_widget(show_white_clock_widget)
        window._update_white_clock_widget_action_state(show_white_clock_widget)

        show_black_clock_widget = board_visibility.get("show_black_clock_widget", True)
        board_model.set_show_black_clock_widget(show_black_clock_widget)
        window._update_black_clock_widget_action_state(show_black_clock_widget)
        
        board_model.set_widget_layout(board_visibility.get("widget_layout"))
        board_model.set_lock_widget_layout(bool(board_visibility.get("lock_widget_layout", False)))
        window._update_lock_widget_layout_action_state(board_model.lock_widget_layout)

        # Show Evaluation Bar
        show_evaluation_bar = board_visibility.get("show_evaluation_bar", False)
        board_model.set_show_evaluation_bar(show_evaluation_bar)
        window._update_evaluation_bar_action_state(show_evaluation_bar)
        # If evaluation bar is visible, start evaluation (this handles the case where
        # the app starts with the bar already visible from saved settings)
        if show_evaluation_bar:
            # Use a small delay to ensure board model is fully initialized
            QTimer.singleShot(100, window._start_evaluation_if_bar_visible)

        focus_mode = bool(board_visibility.get("focus_mode", False))
        board_model.set_focus_mode(focus_mode)
        if hasattr(window, "_update_focus_mode_action_state"):
            window._update_focus_mode_action_state(focus_mode)
        
        # Show Played Move
        show_playedmove_arrow = board_visibility.get("show_playedmove_arrow", True)
        board_model.set_show_playedmove_arrow(show_playedmove_arrow)
        window._update_playedmove_arrow_action_state(show_playedmove_arrow)
        
        # Show Best Next Move
        show_bestnextmove_arrow = board_visibility.get("show_bestnextmove_arrow", True)
        board_model.set_show_bestnextmove_arrow(show_bestnextmove_arrow)
        window._update_bestnextmove_arrow_action_state(show_bestnextmove_arrow)
        
        # Show Next Best Move (PV2)
        show_pv2_arrow = board_visibility.get("show_pv2_arrow", True)
        board_model.set_show_pv2_arrow(show_pv2_arrow)
        window._update_pv2_arrow_action_state(show_pv2_arrow)
        
        # Show Next Best Move (PV3)
        show_pv3_arrow = board_visibility.get("show_pv3_arrow", True)
        board_model.set_show_pv3_arrow(show_pv3_arrow)
        window._update_pv3_arrow_action_state(show_pv3_arrow)
        
        # Show Best Alternative Move
        show_bestalternativemove_arrow = board_visibility.get("show_bestalternativemove_arrow", True)
        board_model.set_show_bestalternativemove_arrow(show_bestalternativemove_arrow)
        window._update_bestalternativemove_arrow_action_state(show_bestalternativemove_arrow)
        
        # Show Move Classification Icons
        show_move_classification_icons = board_visibility.get("show_move_classification_icons", False)
        board_model.set_show_move_classification_icons(show_move_classification_icons)
        window._update_move_classification_icons_action_state(show_move_classification_icons)
        
        # Show Annotations Layer (already loaded above, just ensure signal is connected)
        # Signal connection is done above in the annotation layer loading section
        
        # Path trajectory style
        use_straight_lines = board_visibility.get("use_straight_lines")
        if use_straight_lines is None:
            # Fallback to config default
            positional_plans_config = window.config.get('ui', {}).get('panels', {}).get('main', {}).get('board', {}).get('positional_plans', {})
            use_straight_lines = positional_plans_config.get('use_straight_lines', False)
        if hasattr(window, 'trajectory_style_straight_action') and hasattr(window, 'trajectory_style_bezier_action'):
            window.trajectory_style_straight_action.setChecked(use_straight_lines)
            window.trajectory_style_bezier_action.setChecked(not use_straight_lines)

        enable_board_animations = board_visibility.get("enable_board_animations", True)
        if hasattr(window, "enable_board_animations_action"):
            window.enable_board_animations_action.setChecked(bool(enable_board_animations))
        if hasattr(window, "main_panel") and hasattr(window.main_panel, "chessboard_view"):
            chessboard = getattr(window.main_panel.chessboard_view, "chessboard", None)
            if chessboard is not None and hasattr(chessboard, "set_board_animations_enabled"):
                chessboard.set_board_animations_enabled(bool(enable_board_animations))
        
        game_info_center_mode = board_visibility.get("game_info_center_mode", "center_over_board")
        if game_info_center_mode not in ("center_in_view", "center_over_board"):
            game_info_center_mode = "center_over_board"
        if hasattr(window, "main_panel"):
            window.main_panel.set_game_info_center_mode(game_info_center_mode)
        window._sync_game_info_center_menu_actions(game_info_center_mode)
        
        # ===== PGN MENU SETTINGS (in menu order) =====
        # Load PGN visibility settings
        pgn_visibility = settings.get("pgn_visibility", {})
        show_metadata = pgn_visibility.get("show_metadata", True)
        show_comments = pgn_visibility.get("show_comments", True)
        show_variations = pgn_visibility.get("show_variations", True)
        indent_variations = pgn_visibility.get("indent_variations", True)
        navigate_variations = pgn_visibility.get("navigate_variations", True)
        show_annotations = pgn_visibility.get("show_annotations", True)
        show_results = pgn_visibility.get("show_results", True)
        show_non_standard_tags = pgn_visibility.get("show_non_standard_tags", False)
        
        # Load PGN notation settings
        pgn_notation = settings.get("pgn_notation", {})
        use_symbols_for_nags = pgn_notation.get("use_symbols_for_nags", True)
        show_nag_text = pgn_notation.get("show_nag_text", False)
        
        # Update NAG display menu actions
        if hasattr(window, 'nag_display_symbols_action') and hasattr(window, 'nag_display_text_action'):
            window.nag_display_symbols_action.setChecked(use_symbols_for_nags)
            window.nag_display_text_action.setChecked(not use_symbols_for_nags)
        
        if hasattr(window, 'detail_panel') and hasattr(window.detail_panel, 'pgn_view'):
            pgn_view = window.detail_panel.pgn_view
            if hasattr(pgn_view, 'set_show_metadata'):
                pgn_view.set_show_metadata(show_metadata)
            if hasattr(pgn_view, 'set_show_comments'):
                pgn_view.set_show_comments(show_comments)
            if hasattr(pgn_view, 'set_show_variations'):
                pgn_view.set_show_variations(show_variations)
            if hasattr(pgn_view, 'set_indent_variations'):
                pgn_view.set_indent_variations(indent_variations)
            if hasattr(pgn_view, 'set_navigate_variations_enabled'):
                pgn_view.set_navigate_variations_enabled(navigate_variations)
            if hasattr(pgn_view, 'set_show_annotations'):
                pgn_view.set_show_annotations(show_annotations)
            if hasattr(pgn_view, 'set_show_results'):
                pgn_view.set_show_results(show_results)
            if hasattr(pgn_view, 'set_show_non_standard_tags'):
                pgn_view.set_show_non_standard_tags(show_non_standard_tags)
            # Refresh PGN display if there's current text
            if hasattr(pgn_view, '_current_pgn_text') and pgn_view._current_pgn_text:
                pgn_view.set_pgn_text(pgn_view._current_pgn_text)
        
        # Update menu toggle states
        window.show_metadata_action.setChecked(show_metadata)
        window.show_comments_action.setChecked(show_comments)
        window.show_variations_action.setChecked(show_variations)
        if hasattr(window, 'indent_variations_action'):
            window.indent_variations_action.setChecked(indent_variations)
        if hasattr(window, 'navigate_variations_action'):
            window.navigate_variations_action.setChecked(navigate_variations)
        window.show_annotations_action.setChecked(show_annotations)
        window.show_results_action.setChecked(show_results)
        window.show_non_standard_tags_action.setChecked(show_non_standard_tags)
        
        # ===== GAME ANALYSIS MENU SETTINGS (in menu order) =====
        game_analysis_settings = settings.get("game_analysis", {})
        
        # Normalized Evaluation Graph
        normalized_graph = game_analysis_settings.get("normalized_evaluation_graph", False)
        if hasattr(window, 'normalized_graph_action'):
            window.normalized_graph_action.setChecked(normalized_graph)
            # Apply setting to evaluation graph widget
            window._update_evaluation_graph_mode(normalized_graph)
        
        # Brilliant Move Detection
        brilliant_move_detection = game_analysis_settings.get("brilliant_move_detection", False)
        if hasattr(window, 'brilliant_move_detection_action'):
            window.brilliant_move_detection_action.setChecked(brilliant_move_detection)
        # Pass setting to game analysis controller
        if hasattr(window.controller, 'game_analysis_controller'):
            window.controller.game_analysis_controller.set_brilliant_move_detection(brilliant_move_detection)

        # Auto Tag Games (default ON)
        auto_game_tagging = game_analysis_settings.get("auto_game_tagging", True)
        if hasattr(window, "auto_game_tagging_action"):
            window.auto_game_tagging_action.setChecked(auto_game_tagging)
        if hasattr(window.controller, "game_analysis_controller"):
            window.controller.game_analysis_controller.set_auto_game_tagging(auto_game_tagging)

        # Enabled auto-tags (default: all)
        enabled_auto_tags = game_analysis_settings.get("auto_game_tagging_enabled_tags", None)
        try:
            from app.services.game_auto_tagging_service import AUTO_TAGS
        except Exception:
            AUTO_TAGS = ()  # type: ignore
        if enabled_auto_tags is None or not isinstance(enabled_auto_tags, list):
            enabled_auto_tags = list(AUTO_TAGS)
        enabled_cf = {str(t).casefold() for t in enabled_auto_tags if str(t).strip()}
        # Sync menu checks if present
        try:
            if hasattr(window, "auto_game_tagging_tag_actions") and isinstance(window.auto_game_tagging_tag_actions, dict):
                for t, act in window.auto_game_tagging_tag_actions.items():
                    try:
                        act.blockSignals(True)
                        act.setChecked(str(t).casefold() in enabled_cf)
                    finally:
                        act.blockSignals(False)
        except Exception:
            pass
        # Enable submenu only if auto-tagging enabled
        try:
            if hasattr(window, "select_auto_tags_menu") and window.select_auto_tags_menu:
                window.select_auto_tags_menu.setEnabled(bool(auto_game_tagging))
        except Exception:
            pass
        if hasattr(window.controller, "game_analysis_controller"):
            window.controller.game_analysis_controller.set_auto_game_tagging_enabled_tags(
                [t for t in list(AUTO_TAGS) if str(t).casefold() in enabled_cf]
            )

        # Update move quality NAGs in PGN (default OFF)
        update_move_quality_nags = game_analysis_settings.get(
            "update_move_quality_nags_in_pgn", False
        )
        if hasattr(window, "update_move_quality_nags_action"):
            window.update_move_quality_nags_action.setChecked(bool(update_move_quality_nags))
        if hasattr(window.controller, "game_analysis_controller"):
            window.controller.game_analysis_controller.set_update_move_quality_nags(
                bool(update_move_quality_nags)
            )
        
        # Return to PLY 0 after analysis completes
        return_to_first_move = game_analysis_settings.get("return_to_first_move_after_analysis", False)
        if hasattr(window, 'return_to_first_move_action'):
            window.return_to_first_move_action.setChecked(return_to_first_move)
        
        # Switch to Moves List at the start of Analysis
        switch_to_moves_list = game_analysis_settings.get("switch_to_moves_list_at_start_of_analysis", True)
        if hasattr(window, 'switch_to_moves_list_action'):
            window.switch_to_moves_list_action.setChecked(switch_to_moves_list)
        
        # Switch to Game Summary after Analysis
        switch_to_summary = game_analysis_settings.get("switch_to_summary_after_analysis", False)
        if hasattr(window, 'switch_to_summary_action'):
            window.switch_to_summary_action.setChecked(switch_to_summary)
        
        # Store Analysis results in PGN Tag
        store_analysis_results = game_analysis_settings.get("store_analysis_results_in_pgn_tag", False)
        if hasattr(window, 'store_analysis_results_action'):
            window.store_analysis_results_action.setChecked(store_analysis_results)
        
        # ===== MANUAL ANALYSIS MENU SETTINGS (in menu order) =====
        manual_analysis_settings = settings.get("manual_analysis", {})
        
        # Enable miniature preview
        enable_miniature_preview = manual_analysis_settings.get("enable_miniature_preview", True)
        manual_analysis_controller = window.controller.get_manual_analysis_controller()
        if manual_analysis_controller:
            manual_analysis_model = manual_analysis_controller.get_analysis_model()
            if manual_analysis_model:
                manual_analysis_model.enable_miniature_preview = enable_miniature_preview
        if hasattr(window, 'enable_miniature_preview_action'):
            window.enable_miniature_preview_action.setChecked(enable_miniature_preview)

        # Miniature preview move arrow (Show Move Arrow)
        move_arrow = bool(
            manual_analysis_settings.get("miniature_preview_show_move_arrow", True)
        )
        if manual_analysis_controller:
            manual_analysis_model = manual_analysis_controller.get_analysis_model()
            if manual_analysis_model:
                manual_analysis_model.miniature_preview_show_move_arrow = move_arrow
        if hasattr(window, "miniature_preview_move_arrow_action"):
            window.miniature_preview_move_arrow_action.setChecked(move_arrow)

        # Show W/D/L probabilities (default on)
        show_wdl_probabilities = manual_analysis_settings.get("show_wdl_probabilities", True)
        if manual_analysis_controller:
            manual_analysis_model = manual_analysis_controller.get_analysis_model()
            if manual_analysis_model:
                manual_analysis_model.show_wdl_probabilities = show_wdl_probabilities
        if hasattr(window, "show_wdl_probabilities_action"):
            window.show_wdl_probabilities_action.setChecked(show_wdl_probabilities)

        # Miniature board scales (View → Miniature Boards).
        from app.utils.miniature_board_scales import MANUAL_ANALYSIS
        from app.services.user_settings_service import UserSettingsService

        mini_scales = UserSettingsService.get_instance().get_miniature_boards()
        ma_scale = float(mini_scales.get(MANUAL_ANALYSIS, 1.25))
        if manual_analysis_controller:
            manual_analysis_model = manual_analysis_controller.get_analysis_model()
            if manual_analysis_model:
                manual_analysis_model.miniature_preview_scale_factor = ma_scale
        window._sync_miniature_board_scale_menu(mini_scales)
        window._sync_miniature_board_arrow_menu()
        # Apply explorer/summary arrow prefs into live views after widgets exist.
        try:
            from app.utils.miniature_board_arrows import (
                GAME_SUMMARY_BEST_ALTERNATIVE,
                GAME_SUMMARY_PLAYED,
                OPENING_EXPLORER as ARROWS_OPENING_EXPLORER,
            )

            arrow_prefs = UserSettingsService.get_instance().get_miniature_board_arrows()
            window._apply_miniature_board_arrow(
                ARROWS_OPENING_EXPLORER, bool(arrow_prefs.get(ARROWS_OPENING_EXPLORER, True))
            )
            window._apply_miniature_board_arrow(
                GAME_SUMMARY_PLAYED, bool(arrow_prefs.get(GAME_SUMMARY_PLAYED, True))
            )
            window._apply_miniature_board_arrow(
                GAME_SUMMARY_BEST_ALTERNATIVE,
                bool(arrow_prefs.get(GAME_SUMMARY_BEST_ALTERNATIVE, True)),
            )
        except Exception:
            pass
        
        # Max number of pieces to explore
        max_pieces = manual_analysis_settings.get("max_pieces_to_explore", 1)
        if manual_analysis_controller:
            manual_analysis_controller.set_max_pieces_to_explore(max_pieces)
        if hasattr(window, 'max_pieces_1_action'):
            window.max_pieces_1_action.setChecked(max_pieces == 1)
            window.max_pieces_2_action.setChecked(max_pieces == 2)
            window.max_pieces_3_action.setChecked(max_pieces == 3)
        
        # Max Exploration depth
        max_depth = manual_analysis_settings.get("max_exploration_depth", 2)
        if manual_analysis_controller:
            manual_analysis_controller.set_max_exploration_depth(max_depth)
        if hasattr(window, 'max_depth_2_action'):
            window.max_depth_2_action.setChecked(max_depth == 2)
            window.max_depth_3_action.setChecked(max_depth == 3)
            window.max_depth_4_action.setChecked(max_depth == 4)
        
        # Hide other arrows during plan exploration
        hide_other_arrows_during_plan_exploration = board_visibility.get("hide_other_arrows_during_plan_exploration", False)
        board_model.set_hide_other_arrows_during_plan_exploration(hide_other_arrows_during_plan_exploration)
        if hasattr(window, 'hide_other_arrows_during_plan_exploration_action'):
            window.hide_other_arrows_during_plan_exploration_action.setChecked(hide_other_arrows_during_plan_exploration)
        
        # ===== AI SUMMARY MENU SETTINGS =====
        ai_summary_settings = settings.get("ai_summary", {})
        use_openai = ai_summary_settings.get("use_openai_models", True)
        use_anthropic = ai_summary_settings.get("use_anthropic_models", False)
        use_custom = ai_summary_settings.get("use_custom_models", False)
        if sum([use_openai, use_anthropic, use_custom]) != 1:
            use_openai = True
            use_anthropic = False
            use_custom = False
        if hasattr(window, 'ai_summary_use_openai_action'):
            window.ai_summary_use_openai_action.setChecked(use_openai)
        if hasattr(window, 'ai_summary_use_anthropic_action'):
            window.ai_summary_use_anthropic_action.setChecked(use_anthropic)
        if hasattr(window, 'ai_summary_use_custom_action'):
            window.ai_summary_use_custom_action.setChecked(use_custom)
        
        # Include Analysis Data in Pre-Prompt toggle
        include_analysis_data = ai_summary_settings.get("include_analysis_data_in_preprompt", False)
        if hasattr(window, 'ai_summary_include_analysis_action'):
            window.ai_summary_include_analysis_action.setChecked(include_analysis_data)
        
        include_metadata = ai_summary_settings.get("include_metadata_in_preprompt", True)
        if hasattr(window, 'ai_summary_include_metadata_action'):
            window.ai_summary_include_metadata_action.setChecked(include_metadata)
        
        # ===== ENGINES MENU SETTINGS =====
        # Load engines settings
        engines_data = settings.get("engines", [])
        engine_model = window.controller.get_engine_controller().get_engine_model()
        engine_model.load_engines(engines_data)
        
        # Load engine assignments
        assignments_data = settings.get("engine_assignments", {})
        engine_model.load_assignments(assignments_data)
        
        window._update_engines_menu()

        # Apply any persisted keyboard-shortcut overrides after menus/settings are ready.
        try:
            from app.services.keyboard_shortcuts_service import KeyboardShortcutsService

            KeyboardShortcutsService.get_instance().reapply()
        except Exception:
            pass
    
    def collect_pgn_visibility_from_window(self, window: Any) -> Optional[Dict[str, Any]]:
        """Collect PGN visibility settings from the PGN view."""
        if not (hasattr(window, "detail_panel") and hasattr(window.detail_panel, "pgn_view")):
            return None
        pgn_view = window.detail_panel.pgn_view
        if not hasattr(pgn_view, "_show_metadata"):
            return None
        return {
            "show_metadata": pgn_view._show_metadata,
            "show_comments": pgn_view._show_comments if hasattr(pgn_view, "_show_comments") else True,
            "show_variations": pgn_view._show_variations if hasattr(pgn_view, "_show_variations") else True,
            "indent_variations": pgn_view._indent_variations if hasattr(pgn_view, "_indent_variations") else True,
            "navigate_variations": (
                window.controller.get_game_controller().is_navigate_variations_enabled()
                if hasattr(window, "controller")
                else True
            ),
            "show_annotations": pgn_view._show_annotations if hasattr(pgn_view, "_show_annotations") else True,
            "show_results": pgn_view._show_results if hasattr(pgn_view, "_show_results") else True,
            "show_non_standard_tags": (
                pgn_view._show_non_standard_tags if hasattr(pgn_view, "_show_non_standard_tags") else False
            ),
        }

    def collect_pgn_notation_from_window(self, window: Any) -> Optional[Dict[str, Any]]:
        """Collect PGN notation settings from menu actions."""
        if not (
            hasattr(window, "nag_display_symbols_action")
            and hasattr(window, "nag_display_text_action")
        ):
            return None
        return {
            "use_symbols_for_nags": window.nag_display_symbols_action.isChecked(),
            "show_nag_text": window.nag_display_text_action.isChecked(),
        }

    def collect_game_analysis_from_window(self, window: Any) -> Optional[Dict[str, Any]]:
        """Collect game-analysis menu settings, preserving nested in-memory prefs."""
        if not hasattr(window, "return_to_first_move_action"):
            return None
        game_analysis_settings = {
            "return_to_first_move_after_analysis": window.return_to_first_move_action.isChecked()
            if hasattr(window, "return_to_first_move_action")
            else False,
            "switch_to_moves_list_at_start_of_analysis": window.switch_to_moves_list_action.isChecked()
            if hasattr(window, "switch_to_moves_list_action")
            else True,
            "switch_to_summary_after_analysis": window.switch_to_summary_action.isChecked()
            if hasattr(window, "switch_to_summary_action")
            else False,
            "normalized_evaluation_graph": window.normalized_graph_action.isChecked()
            if hasattr(window, "normalized_graph_action")
            else False,
            "brilliant_move_detection": window.brilliant_move_detection_action.isChecked()
            if hasattr(window, "brilliant_move_detection_action")
            else False,
            "auto_game_tagging": window.auto_game_tagging_action.isChecked()
            if hasattr(window, "auto_game_tagging_action")
            else True,
            "update_move_quality_nags_in_pgn": window.update_move_quality_nags_action.isChecked()
            if hasattr(window, "update_move_quality_nags_action")
            else False,
            "store_analysis_results_in_pgn_tag": window.store_analysis_results_action.isChecked()
            if hasattr(window, "store_analysis_results_action")
            else False,
        }
        try:
            settings_service = getattr(window, "_settings_service", None)
            if settings_service is None:
                from app.services.user_settings_service import UserSettingsService

                settings_service = UserSettingsService.get_instance()
            current_ga = settings_service.get_settings().get("game_analysis", {}) or {}
            if "move_quality_nag_mapping" in current_ga:
                game_analysis_settings["move_quality_nag_mapping"] = current_ga[
                    "move_quality_nag_mapping"
                ]
            if "auto_game_tagging_enabled_tags" in current_ga:
                game_analysis_settings["auto_game_tagging_enabled_tags"] = current_ga[
                    "auto_game_tagging_enabled_tags"
                ]
        except Exception:
            pass
        return game_analysis_settings

    def collect_ai_summary_from_window(self, window: Any) -> Optional[Dict[str, Any]]:
        """Collect AI summary provider toggles from menu actions."""
        if not hasattr(window, "ai_summary_use_openai_action"):
            return None
        return {
            "use_openai_models": window.ai_summary_use_openai_action.isChecked(),
            "use_anthropic_models": window.ai_summary_use_anthropic_action.isChecked()
            if hasattr(window, "ai_summary_use_anthropic_action")
            else False,
            "use_custom_models": window.ai_summary_use_custom_action.isChecked()
            if hasattr(window, "ai_summary_use_custom_action")
            else False,
        }

    def collect_and_save_from_window(self, window: Any) -> None:
        """Save current user settings to file.
        
        Collects settings from views and delegates to controller
        to persist all settings to disk.
        """
        pgn_visibility_settings = self.collect_pgn_visibility_from_window(window)
        pgn_notation_settings = self.collect_pgn_notation_from_window(window)
        game_analysis_settings = self.collect_game_analysis_from_window(window)
        ai_summary_settings = self.collect_ai_summary_from_window(window)

        settings_service = getattr(window, "_settings_service", None)
        if settings_service is None:
            from app.services.user_settings_service import UserSettingsService

            settings_service = UserSettingsService.get_instance()

        if ai_summary_settings is not None:
            settings_service.update_ai_summary_settings(ai_summary_settings)
        if pgn_notation_settings:
            settings_service.update_pgn_notation(pgn_notation_settings)

        window.controller.save_user_settings(pgn_visibility_settings, game_analysis_settings)
