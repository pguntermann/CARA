"""User settings service for loading and saving user preferences."""

import json
import sys
from pathlib import Path
from typing import Dict, Any, Optional

from app.models.column_profile_model import DEFAULT_PROFILE_NAME
from app.models.user_settings_model import UserSettingsModel
from app.utils.path_resolver import resolve_data_file_path, get_app_root, get_app_resource_path
from app.services.logging_service import LoggingService


class UserSettingsService:
    """Service for managing user settings persistence.
    
    This service handles loading and saving user preferences to a JSON file.
    Settings are stored in the app root directory as user_settings.json.
    
    This is a singleton service - use get_instance() to get the shared instance.
    """
    
    _instance: Optional['UserSettingsService'] = None
    
    def __init__(self, settings_path: Optional[Path] = None) -> None:
        """Initialize the user settings service.
        
        Args:
            settings_path: Path to user_settings.json. If None, uses smart path resolution
                          (app root if writable, otherwise user data directory).
        """
        # Load filenames from config.json
        self._load_config_filenames()
        
        if settings_path is None:
            # Use smart path resolution: check write access to app root,
            # fall back to user data directory if needed
            settings_path, _ = resolve_data_file_path(self._settings_filename)
        
        self.settings_path = settings_path
        self._model: Optional[UserSettingsModel] = None
        self._migration_done = False
        self._bound_board_model = None
        self._board_model_callbacks: Dict[str, Any] = {}
        self._bound_engine_model = None
        self._engine_model_callbacks: Dict[str, Any] = {}
    
    def _load_config_filenames(self) -> None:
        """Load settings filenames from config.json.
        
        Falls back to defaults if config.json is unavailable or doesn't contain the settings.
        """
        try:
            config_path = get_app_resource_path("app/config/config.json")
            if config_path.exists():
                with open(config_path, "r", encoding="utf-8") as f:
                    config = json.load(f)
                
                user_settings_config = config.get("user_settings", {})
                self._settings_filename = user_settings_config.get("filename", "user_settings.json")
                self._template_filename = user_settings_config.get("template_filename", "user_settings.json.template")
                self._recent_pgn_max = int(user_settings_config.get("recent_pgn_databases_max", 15))
                tokens_config = (
                    config.get("ui", {})
                    .get("panels", {})
                    .get("detail", {})
                    .get("ai_chat", {})
                    .get("tokens", {})
                )
                self._max_output_min = int(tokens_config.get("minimum", 256))
                self._max_output_max = int(tokens_config.get("maximum", 16000))
                self._max_output_default = int(tokens_config.get("default", 2000))
            else:
                # Config file doesn't exist, use defaults
                self._settings_filename = "user_settings.json"
                self._template_filename = "user_settings.json.template"
                self._recent_pgn_max = 15
                self._max_output_min = 256
                self._max_output_max = 16000
                self._max_output_default = 2000
        except (json.JSONDecodeError, IOError, KeyError, TypeError, ValueError):
            # Config is corrupted or missing, use defaults
            self._settings_filename = "user_settings.json"
            self._template_filename = "user_settings.json.template"
            self._recent_pgn_max = 15
            self._max_output_min = 256
            self._max_output_max = 16000
            self._max_output_default = 2000
    
    def _get_template_path(self) -> Path:
        """Get the path to the template file (always in app root).
        
        Returns:
            Path to template file in app root directory.
        """
        app_root = get_app_root()
        return app_root / self._template_filename
    
    def _load_template(self) -> Optional[Dict[str, Any]]:
        """Load template file as reference defaults.
        
        Returns:
            Template settings dict if template exists, None otherwise.
        """
        template_path = self._get_template_path()
        if not template_path.exists():
            return None
        
        try:
            with open(template_path, "r", encoding="utf-8") as f:
                return json.load(f)
        except (json.JSONDecodeError, IOError):
            # Template is corrupted or unreadable, ignore it
            return None
    
    def _extract_all_column_names(self, template_settings: Dict[str, Any]) -> set:
        """Extract all unique column names from all profiles in template.
        
        Args:
            template_settings: Template settings dictionary.
            
        Returns:
            Set of all column names found in any profile.
        """
        column_names = set()
        profiles = template_settings.get("moves_list_profiles", {})
        for profile_data in profiles.values():
            columns = profile_data.get("columns", {})
            column_names.update(columns.keys())
        return column_names
    
    def _merge_template_defaults(self, template_settings: Dict[str, Any]) -> None:
        """Merge missing keys from template into current settings.
        
        Only adds missing top-level keys and missing sub-keys within existing sections.
        Does not overwrite existing user settings.
        
        Args:
            template_settings: Settings loaded from template file.
        """
        for key, template_value in template_settings.items():
            if key not in self._settings:
                # Entire section missing - add from template
                self._settings[key] = self._deep_copy(template_value)
            elif isinstance(template_value, dict) and isinstance(self._settings[key], dict):
                # Section exists - merge missing sub-keys recursively
                self._merge_dict_defaults(self._settings[key], template_value)
    
    def _merge_dict_defaults(self, target: Dict[str, Any], source: Dict[str, Any]) -> bool:
        """Recursively merge missing keys from source into target.
        
        Args:
            target: Target dictionary to merge into.
            source: Source dictionary to merge from.
            
        Returns:
            True if any keys were added, False otherwise.
        """
        changed = False
        for key, source_value in source.items():
            if key not in target:
                # Key missing - add from source
                target[key] = self._deep_copy(source_value)
                changed = True
            elif isinstance(source_value, dict) and isinstance(target[key], dict):
                # Both are dicts - recurse
                if self._merge_dict_defaults(target[key], source_value):
                    changed = True
            # If key exists and is not a dict, don't overwrite existing user settings
        return changed
    
    def _migrate_column_profiles(self, current_settings: Dict[str, Any], template_settings: Dict[str, Any]) -> bool:
        """Migrate column profiles to ensure all columns exist with proper structure.
        
        Args:
            current_settings: Current user settings.
            template_settings: Template settings.
            
        Returns:
            True if any changes were made, False otherwise.
        """
        changed = False
        current_profiles = current_settings.get("moves_list_profiles", {})
        template_profiles = template_settings.get("moves_list_profiles", {})
        
        # Ensure default profile exists
        if DEFAULT_PROFILE_NAME not in current_profiles:
            if DEFAULT_PROFILE_NAME in template_profiles:
                current_profiles[DEFAULT_PROFILE_NAME] = self._deep_copy(template_profiles[DEFAULT_PROFILE_NAME])
                changed = True
            else:
                current_profiles[DEFAULT_PROFILE_NAME] = {"columns": {}}
                changed = True
        
        # Extract all column names from template
        all_column_names = self._extract_all_column_names(template_settings)
        
        # Get default profile columns from template for fallback values
        default_profile = template_profiles.get(DEFAULT_PROFILE_NAME, {})
        default_columns = default_profile.get("columns", {})
        
        # Migrate each profile
        for profile_name, profile_data in current_profiles.items():
            if "columns" not in profile_data:
                profile_data["columns"] = {}
                changed = True
            
            # Ensure all columns exist and have width parameters
            for col_name in all_column_names:
                if col_name not in profile_data["columns"]:
                    # Column missing, add from template defaults if available
                    if col_name in default_columns:
                        profile_data["columns"][col_name] = default_columns[col_name].copy()
                    else:
                        # Column exists in template but not in default profile - check other profiles
                        found_col = None
                        for template_profile_data in template_profiles.values():
                            template_cols = template_profile_data.get("columns", {})
                            if col_name in template_cols:
                                found_col = template_cols[col_name]
                                break
                        
                        if found_col:
                            profile_data["columns"][col_name] = found_col.copy()
                        else:
                            # Fallback: use reasonable defaults
                            profile_data["columns"][col_name] = {"visible": False, "width": 100}
                    changed = True
                elif "width" not in profile_data["columns"][col_name]:
                    # Column exists but missing width, add width from template defaults
                    default_col = default_columns.get(col_name, {})
                    if "width" in default_col:
                        profile_data["columns"][col_name]["width"] = default_col["width"]
                    else:
                        profile_data["columns"][col_name]["width"] = 100
                    changed = True
        
        return changed

    def _migrate_player_stats_profiles(
        self, current_settings: Dict[str, Any], template_settings: Dict[str, Any]
    ) -> bool:
        """Ensure Player Stats profile map exists and profiles have required sections.

        Migration goals:
        - If ``player_stats_profiles`` is missing, create it from the template's Default profile.
        - Ensure ``Default`` exists (not removable).
        - Ensure all profiles contain the expected subsections. Missing subsections are
          filled from the template's Default profile.
        """
        changed = False

        tmpl_profiles = template_settings.get("player_stats_profiles", {})
        tmpl_default = tmpl_profiles.get("Default", {}) if isinstance(tmpl_profiles, dict) else {}

        def _tmpl_section(key: str) -> Any:
            if isinstance(tmpl_default, dict) and key in tmpl_default:
                return self._deep_copy(tmpl_default.get(key))
            # No legacy fallback: defaults come from template Default profile only.
            return {}

        profiles = current_settings.get("player_stats_profiles")
        if not isinstance(profiles, dict) or not profiles:
            # Create Default profile from template only.
            profiles = {"Default": self._deep_copy(tmpl_default) if isinstance(tmpl_default, dict) else {}}
            current_settings["player_stats_profiles"] = profiles
            changed = True

        # Ensure active profile key exists and points to something real.
        active = current_settings.get("player_stats_active_profile")
        if not isinstance(active, str) or not active.strip():
            current_settings["player_stats_active_profile"] = "Default"
            changed = True
        else:
            active = active.strip()
            if active not in profiles:
                current_settings["player_stats_active_profile"] = "Default"
                changed = True

        # Ensure profile order list exists.
        order = current_settings.get("player_stats_profile_order")
        if not isinstance(order, list):
            current_settings["player_stats_profile_order"] = []
            changed = True

        # Ensure Default profile exists.
        if "Default" not in profiles or not isinstance(profiles.get("Default"), dict):
            profiles["Default"] = self._deep_copy(tmpl_default) if isinstance(tmpl_default, dict) else {}
            changed = True

        required_keys = [
            "player_stats_section_visibility",
            "player_stats_time_series",
            "player_stats_activity_heatmap",
            "player_stats_accuracy_distribution",
            "player_stats_error_patterns",
        ]

        # Fill missing sections for each profile.
        for _name, pdata in list(profiles.items()):
            if not isinstance(pdata, dict):
                profiles[_name] = {}
                pdata = profiles[_name]
                changed = True
            for k in required_keys:
                if k not in pdata or not isinstance(pdata.get(k), dict):
                    pdata[k] = _tmpl_section(k) if isinstance(_tmpl_section(k), dict) else {}
                    changed = True

        current_settings["player_stats_profiles"] = profiles
        return changed
    
    @classmethod
    def get_instance(cls, settings_path: Optional[Path] = None) -> 'UserSettingsService':
        """Get the singleton instance of UserSettingsService.
        
        Args:
            settings_path: Path to user_settings.json. Only used on first creation.
            
        Returns:
            The singleton UserSettingsService instance.
        """
        if cls._instance is None:
            cls._instance = cls(settings_path)
            # Load settings on first creation (migration is run by MigrationService at startup)
            cls._instance.load()
        return cls._instance
    
    def get_model(self) -> UserSettingsModel:
        """Get the user settings model.
        
        Returns:
            UserSettingsModel instance.
        """
        if self._model is None:
            # Initialize model with empty settings if not loaded yet
            self._model = UserSettingsModel({})
        return self._model
    
    def load(self) -> Dict[str, Any]:
        """Load user settings from file.
        
        Simple loading without migration. Migration is handled separately by migrate().
        
        Returns:
            Loaded settings dictionary. If file doesn't exist, returns empty dict.
        """
        if not self.settings_path.exists():
            # File doesn't exist, start with empty settings
            # Migration will populate from template
            settings = {}
        else:
            try:
                with open(self.settings_path, "r", encoding="utf-8") as f:
                    settings = json.load(f)
            except (json.JSONDecodeError, IOError) as e:
                # File is corrupted or unreadable, start with empty settings
                logging_service = LoggingService.get_instance()
                logging_service.warning(f"Failed to load user settings: {e}. Starting with empty settings.", exc_info=e)
                settings = {}
        
        # Initialize model with loaded settings
        self._model = UserSettingsModel(settings)
        settings_dict = self._model.get_settings()
        
        # Log user settings loaded
        logging_service = LoggingService.get_instance()
        settings_count = len(settings_dict) if isinstance(settings_dict, dict) else 0
        logging_service.info(f"User settings loaded: path={self.settings_path}, {settings_count} setting(s)")
        
        return settings_dict
    
    def migrate(self) -> None:
        """Migrate settings by adding missing keys from template.
        
        This method checks if any model settings are missing in the user settings file
        and migrates them from the template file. Runs once on first access.
        """
        if self._migration_done:
            return
        
        # Load template - it's the source of truth
        template_settings = self._load_template()
        if not template_settings:
            logging_service = LoggingService.get_instance()
            logging_service.error(f"Template file not found at {self._get_template_path()}. Cannot migrate settings.")
            self._migration_done = True
            return
        
        model = self.get_model()
        current_settings = model.get_settings()
        
        # Check what's missing and merge from template
        needs_save = False
        
        # Merge missing top-level sections
        for key, template_value in template_settings.items():
            if key not in current_settings:
                # Entire section missing - add from template
                if key == "moves_list_profiles":
                    model.set_moves_list_profiles(template_value)
                elif key == "active_profile":
                    model.set_active_profile(template_value)
                elif key == "profile_order":
                    model.set_profile_order(template_value)
                elif key == "board_visibility":
                    model.set_board_visibility(template_value)
                elif key == "detail_panel_visibility":
                    model.set_detail_panel_visibility(template_value)
                elif key == "database_table_columns":
                    model.set_database_table_columns(template_value)
                elif key == "database_table_columns_by_path":
                    model.set_database_table_columns_by_path(
                        template_value if isinstance(template_value, dict) else {}
                    )
                elif key == "pgn_visibility":
                    model.set_pgn_visibility(template_value)
                elif key == "game_analysis":
                    model.set_game_analysis(template_value)
                elif key == "game_analysis_settings":
                    model.set_game_analysis_settings(template_value)
                elif key == "manual_analysis":
                    model.set_manual_analysis(template_value)
                elif key == "miniature_boards":
                    model.set_miniature_boards(
                        template_value if isinstance(template_value, dict) else {}
                    )
                elif key == "miniature_board_arrows":
                    model.set_miniature_board_arrows(
                        template_value if isinstance(template_value, dict) else {}
                    )
                elif key == "annotations":
                    model.set_annotations(template_value)
                elif key == "engines":
                    model.set_engines(template_value)
                elif key == "engine_assignments":
                    model.set_engine_assignments(template_value)
                elif key == "ai_models":
                    model.set_ai_models(template_value)
                elif key == "ai_summary":
                    model.set_ai_summary(template_value)
                elif key == "recent_pgn_databases":
                    model.set_recent_pgn_databases(
                        template_value if isinstance(template_value, list) else []
                    )
                else:
                    # Unknown key - add directly via update_from_dict
                    updated_settings = current_settings.copy()
                    updated_settings[key] = self._deep_copy(template_value)
                    model.update_from_dict(updated_settings)
                needs_save = True
                # Refresh current_settings after model update
                current_settings = model.get_settings()
            elif isinstance(template_value, dict) and isinstance(current_settings.get(key), dict):
                # Section exists - merge missing sub-keys recursively
                section_dict = current_settings[key].copy()
                if self._merge_dict_defaults(section_dict, template_value):
                    # Update model with merged section
                    if key == "moves_list_profiles":
                        model.set_moves_list_profiles(section_dict)
                    elif key == "board_visibility":
                        model.set_board_visibility(section_dict)
                    elif key == "detail_panel_visibility":
                        model.set_detail_panel_visibility(section_dict)
                    elif key == "database_table_columns":
                        model.set_database_table_columns(section_dict)
                    elif key == "database_table_columns_by_path":
                        model.set_database_table_columns_by_path(section_dict)
                    elif key == "pgn_visibility":
                        model.set_pgn_visibility(section_dict)
                    elif key == "pgn_notation":
                        model.set_pgn_notation(section_dict)
                    elif key == "game_analysis":
                        model.set_game_analysis(section_dict)
                    elif key == "game_analysis_settings":
                        model.set_game_analysis_settings(section_dict)
                    elif key == "manual_analysis":
                        model.set_manual_analysis(section_dict)
                    elif key == "miniature_boards":
                        model.set_miniature_boards(section_dict)
                    elif key == "miniature_board_arrows":
                        model.set_miniature_board_arrows(section_dict)
                    elif key == "annotations":
                        model.set_annotations(section_dict)
                    elif key == "engine_assignments":
                        model.set_engine_assignments(section_dict)
                    elif key == "ai_models":
                        model.set_ai_models(section_dict)
                    elif key == "ai_summary":
                        model.set_ai_summary(section_dict)
                    elif key == "opening_encyclopedia_dialog":
                        model.set_opening_encyclopedia_dialog(section_dict)
                    needs_save = True
                    # Refresh current_settings after model update
                    current_settings = model.get_settings()
        
        # Special handling for column profiles - ensure all columns exist
        current_settings = model.get_settings()
        if "moves_list_profiles" in current_settings:
            profiles_dict = current_settings["moves_list_profiles"].copy()
            if self._migrate_column_profiles(profiles_dict, template_settings):
                model.set_moves_list_profiles(profiles_dict)
                needs_save = True

        # Special handling for Player Stats profiles - ensure profile map exists and is normalized
        current_settings = model.get_settings()
        ps_settings = current_settings.copy() if isinstance(current_settings, dict) else {}
        if self._migrate_player_stats_profiles(ps_settings, template_settings):
            # Apply via dedicated setters to emit profile-related signals.
            if isinstance(ps_settings.get("player_stats_profiles"), dict):
                model.set_player_stats_profiles(ps_settings["player_stats_profiles"])
            if isinstance(ps_settings.get("player_stats_active_profile"), str):
                model.set_player_stats_active_profile(ps_settings["player_stats_active_profile"])
            if isinstance(ps_settings.get("player_stats_profile_order"), list):
                model.set_player_stats_profile_order(ps_settings["player_stats_profile_order"])
            needs_save = True
        
        # Special handling for AI summary - ensure mutual exclusivity
        current_settings = model.get_settings()
        if "ai_summary" in current_settings:
            ai_summary = current_settings["ai_summary"].copy()
            self._normalize_ai_summary_settings(ai_summary)
            model.set_ai_summary(ai_summary)
        
        # Mark migration as done
        self._migration_done = True
        
        # Save if anything changed
        if needs_save:
            try:
                self.save()
            except Exception as e:
                logging_service = LoggingService.get_instance()
                logging_service.warning(f"Failed to save migrated settings: {e}.", exc_info=e)
    
    def save(self) -> bool:
        """Save current settings state to file.
        
        Persists the current model state to user_settings.json.
        
        Returns:
            True if save was successful, False otherwise.
        """
        try:
            model = self.get_model()
            settings = model.to_dict()

            # Player Stats profiles: do not persist working-state keys automatically.
            # Only the snapshot map under ``player_stats_profiles`` is considered persistent.
            # This prevents accidental overwrites on app exit; saving profiles is explicit.
            try:
                if isinstance(settings.get("player_stats_profiles"), dict):
                    for k in (
                        "player_stats_section_visibility",
                        "player_stats_time_series",
                        "player_stats_activity_heatmap",
                        "player_stats_accuracy_distribution",
                        "player_stats_error_patterns",
                    ):
                        settings.pop(k, None)
            except Exception:
                pass
            
            # Ensure directory exists
            self.settings_path.parent.mkdir(parents=True, exist_ok=True)
            
            # Write to a temporary file first, then rename (atomic operation)
            temp_path = self.settings_path.with_suffix('.tmp')
            with open(temp_path, "w", encoding="utf-8") as f:
                json.dump(settings, f, indent=2, ensure_ascii=False)
            
            # Atomic rename
            temp_path.replace(self.settings_path)
            
            # Log user settings saved
            logging_service = LoggingService.get_instance()
            settings_count = len(settings) if isinstance(settings, dict) else 0
            logging_service.info(f"User settings saved: path={self.settings_path}, {settings_count} setting(s)")
            
            return True
        except IOError as e:
            logging_service = LoggingService.get_instance()
            logging_service.error(f"Failed to save user settings: {e}", exc_info=e)
            return False

    def save_player_stats_profiles_only(self) -> bool:
        """Persist only Player Stats profile-related keys.

        This is used by explicit profile operations (Save / Save As / Remove) so they do not
        incidentally persist unrelated pending settings changes that might be present in the
        in-memory model.

        Keys written (if present in model):
        - ``player_stats_profiles``
        - ``player_stats_active_profile``
        - ``player_stats_profile_order``

        Returns:
            True if save was successful, False otherwise.
        """
        try:
            model = self.get_model()
            cur = model.get_settings()

            # Read existing file content to preserve unrelated keys as-is.
            if self.settings_path.exists():
                try:
                    with open(self.settings_path, "r", encoding="utf-8") as f:
                        on_disk = json.load(f)
                except (json.JSONDecodeError, IOError):
                    on_disk = {}
            else:
                on_disk = {}

            if not isinstance(on_disk, dict):
                on_disk = {}

            for k in ("player_stats_profiles", "player_stats_active_profile", "player_stats_profile_order"):
                if k in cur:
                    on_disk[k] = self._deep_copy(cur[k])

            # Ensure directory exists
            self.settings_path.parent.mkdir(parents=True, exist_ok=True)

            temp_path = self.settings_path.with_suffix(".tmp")
            with open(temp_path, "w", encoding="utf-8") as f:
                json.dump(on_disk, f, indent=2, ensure_ascii=False)
            temp_path.replace(self.settings_path)

            logging_service = LoggingService.get_instance()
            logging_service.info(
                f"Player Stats profiles saved: path={self.settings_path}"
            )
            return True
        except IOError as e:
            logging_service = LoggingService.get_instance()
            logging_service.error(f"Failed to save Player Stats profiles: {e}", exc_info=e)
            return False
    
    def get_settings(self) -> Dict[str, Any]:
        """Get current settings.
        
        Returns:
            Current settings dictionary (read-only access).
        """
        return self.get_model().get_settings()

    def get_opening_encyclopedia_dialog(self) -> Dict[str, Any]:
        """Get Opening Encyclopedia dialog preferences (size, text, miniature board)."""
        return self.get_model().get_opening_encyclopedia_dialog()

    def update_opening_encyclopedia_dialog(self, partial: Dict[str, Any]) -> None:
        """Merge Opening Encyclopedia dialog preferences in memory (saved on exit)."""
        self.get_model().update_opening_encyclopedia_dialog(partial)

    def get_bulk_operation_plans(self) -> Dict[str, Any]:
        """Return named bulk-operation plans (name → operation dicts)."""
        return self.get_model().get_bulk_operation_plans()

    def update_bulk_operation_plans(self, plans: Dict[str, Any]) -> None:
        """Replace named bulk-operation plans in memory (persisted on exit)."""
        self.get_model().set_bulk_operation_plans(plans)

    def get_saved_regexes(self) -> Dict[str, str]:
        """Return named regular expressions (name → pattern)."""
        return self.get_model().get_saved_regexes()

    def update_saved_regexes(self, saved: Dict[str, Any]) -> None:
        """Replace the named regular-expression library in memory (persisted on exit)."""
        self.get_model().set_saved_regexes(saved)

    def get_keyboard_shortcuts(self) -> Dict[str, Any]:
        """Return keyboard shortcut preferences (overrides map)."""
        return self.get_model().get_keyboard_shortcuts()

    def update_keyboard_shortcuts(self, settings: Dict[str, Any]) -> None:
        """Replace keyboard shortcut preferences in memory (persisted on exit)."""
        self.get_model().set_keyboard_shortcuts(settings)

    def get_game_highlight_rules(self) -> Dict[str, Any]:
        """Return game highlight rule preferences (overrides map)."""
        return self.get_model().get_game_highlight_rules()

    def update_game_highlight_rules(self, settings: Dict[str, Any]) -> None:
        """Replace game highlight rule preferences in memory (persisted on exit)."""
        self.get_model().set_game_highlight_rules(settings)

    def get_recent_pgn_databases(self) -> list:
        """Return recent PGN database paths (most recent first)."""
        return self.get_model().get_recent_pgn_databases()

    def add_recent_pgn_database(self, file_path: str) -> None:
        """Push a successfully used PGN path to the front of the recent list (in memory).

        Does not write to disk; persistence happens on application exit via ``save()``.
        """
        import os

        if not file_path or not str(file_path).strip():
            return
        try:
            normalized = str(Path(file_path).expanduser().resolve())
        except OSError:
            normalized = str(Path(file_path).expanduser())

        max_entries = max(1, int(getattr(self, "_recent_pgn_max", 15) or 15))
        current = self.get_recent_pgn_databases()
        key = os.path.normcase(normalized)
        filtered = [p for p in current if os.path.normcase(p) != key]
        filtered.insert(0, normalized)
        self.get_model().set_recent_pgn_databases(filtered[:max_entries])

    def clear_recent_pgn_databases(self) -> None:
        """Clear the recent PGN database list in memory (saved on exit)."""
        self.get_model().set_recent_pgn_databases([])

    def bind_board_model(self, board_model: Any) -> None:
        """Keep in-memory board visibility settings synchronized with the live board model."""
        if board_model is self._bound_board_model or board_model is None:
            return

        if self._bound_board_model is not None:
            self._disconnect_board_model(self._bound_board_model)

        self._bound_board_model = board_model
        self._connect_board_model(board_model)

    def bind_engine_model(self, engine_model: Any) -> None:
        """Keep in-memory engine settings synchronized with the live engine model."""
        if engine_model is self._bound_engine_model or engine_model is None:
            return

        if self._bound_engine_model is not None:
            self._disconnect_engine_model(self._bound_engine_model)

        self._bound_engine_model = engine_model
        self._connect_engine_model(engine_model)

    def _connect_board_model(self, board_model: Any) -> None:
        signal_to_key = {
            "game_info_visibility_changed": "show_game_info",
            "coordinates_visibility_changed": "show_coordinates",
            "turn_indicator_visibility_changed": "show_turn_indicator",
            "material_widget_visibility_changed": "show_material_widget",
            "game_tags_widget_visibility_changed": "show_game_tags_widget",
            "white_clock_widget_visibility_changed": "show_white_clock_widget",
            "black_clock_widget_visibility_changed": "show_black_clock_widget",
            "castling_rights_widget_visibility_changed": "show_castling_rights_widget",
            "evaluation_bar_visibility_changed": "show_evaluation_bar",
            "playedmove_arrow_visibility_changed": "show_playedmove_arrow",
            "bestnextmove_arrow_visibility_changed": "show_bestnextmove_arrow",
            "pv2_arrow_visibility_changed": "show_pv2_arrow",
            "pv3_arrow_visibility_changed": "show_pv3_arrow",
            "bestalternativemove_arrow_visibility_changed": "show_bestalternativemove_arrow",
            "move_classification_icons_visibility_changed": "show_move_classification_icons",
            "hide_other_arrows_during_plan_exploration_changed": "hide_other_arrows_during_plan_exploration",
            "widget_layout_lock_changed": "lock_widget_layout",
        }
        for signal_name, key in signal_to_key.items():
            signal = getattr(board_model, signal_name, None)
            if signal is not None:
                callback = lambda value, setting_key=key: self.update_board_visibility({setting_key: value})
                self._board_model_callbacks[signal_name] = callback
                signal.connect(callback)

    def _disconnect_board_model(self, board_model: Any) -> None:
        signal_to_key = {
            "game_info_visibility_changed": "show_game_info",
            "coordinates_visibility_changed": "show_coordinates",
            "turn_indicator_visibility_changed": "show_turn_indicator",
            "material_widget_visibility_changed": "show_material_widget",
            "game_tags_widget_visibility_changed": "show_game_tags_widget",
            "white_clock_widget_visibility_changed": "show_white_clock_widget",
            "black_clock_widget_visibility_changed": "show_black_clock_widget",
            "castling_rights_widget_visibility_changed": "show_castling_rights_widget",
            "evaluation_bar_visibility_changed": "show_evaluation_bar",
            "playedmove_arrow_visibility_changed": "show_playedmove_arrow",
            "bestnextmove_arrow_visibility_changed": "show_bestnextmove_arrow",
            "pv2_arrow_visibility_changed": "show_pv2_arrow",
            "pv3_arrow_visibility_changed": "show_pv3_arrow",
            "bestalternativemove_arrow_visibility_changed": "show_bestalternativemove_arrow",
            "move_classification_icons_visibility_changed": "show_move_classification_icons",
            "hide_other_arrows_during_plan_exploration_changed": "hide_other_arrows_during_plan_exploration",
            "widget_layout_lock_changed": "lock_widget_layout",
        }
        for signal_name in signal_to_key:
            signal = getattr(board_model, signal_name, None)
            callback = self._board_model_callbacks.get(signal_name)
            if signal is not None:
                try:
                    if callback is not None:
                        signal.disconnect(callback)
                except (TypeError, RuntimeError):
                    pass
        self._board_model_callbacks = {}

    def _connect_engine_model(self, engine_model: Any) -> None:
        engines_callback = lambda: self.update_engines(engine_model.to_dict())
        assignments_callback = lambda: self.update_engine_assignments(engine_model.get_assignments())
        self._engine_model_callbacks = {
            "engines_changed": engines_callback,
            "assignment_changed": assignments_callback,
        }
        engine_model.engines_changed.connect(engines_callback)
        engine_model.assignment_changed.connect(assignments_callback)

    def _disconnect_engine_model(self, engine_model: Any) -> None:
        for signal_name, callback in self._engine_model_callbacks.items():
            signal = getattr(engine_model, signal_name, None)
            if signal is not None:
                try:
                    signal.disconnect(callback)
                except (TypeError, RuntimeError):
                    pass
        self._engine_model_callbacks = {}

    
    def update_board_visibility(self, visibility: Dict[str, Any]) -> None:
        """Update board visibility settings.
        
        Args:
            visibility: Board visibility flags (booleans), string keys such as
                ``game_info_center_mode``, and the ``widget_layout`` map.
        """
        model = self.get_model()
        current = model.get_board_visibility()
        current.update(visibility)
        model.set_board_visibility(current)

    def update_detail_panel_visibility(self, unit_id: str, visible: bool) -> None:
        """Update one detail-panel tab/menu visibility flag (write-on-exit)."""
        self.get_model().update_detail_panel_visibility(str(unit_id), bool(visible))

    def get_database_table_columns(self) -> Dict[str, Any]:
        """Return the global database-table column layout."""
        return self.get_model().get_database_table_columns()

    def set_database_table_columns(self, layout: Dict[str, Any]) -> None:
        """Replace the global database-table column layout (write-on-exit)."""
        self.get_model().set_database_table_columns(layout)

    def get_database_table_columns_for_identifier(
        self, identifier: Optional[str]
    ) -> Dict[str, Any]:
        """Effective layout for a tab: per-path override if present, else global."""
        from app.services.database_table_columns import (
            lookup_database_table_columns_for_path,
        )

        model = self.get_model()
        path = str(identifier or "").strip()
        if path and path not in ("clipboard", "search_results"):
            layout = lookup_database_table_columns_for_path(
                model.get_database_table_columns_by_path(), path
            )
            if layout is not None:
                return layout
        return model.get_database_table_columns()

    def has_database_table_columns_for_path(self, file_path: Optional[str]) -> bool:
        """True if a per-file column layout override exists."""
        from app.services.database_table_columns import (
            lookup_database_table_columns_for_path,
        )

        path = str(file_path or "").strip()
        if not path or path in ("clipboard", "search_results"):
            return False
        return (
            lookup_database_table_columns_for_path(
                self.get_model().get_database_table_columns_by_path(), path
            )
            is not None
        )

    def set_database_table_columns_for_path(
        self, file_path: str, layout: Dict[str, Any]
    ) -> None:
        """Save a per-file column layout override (write-on-exit)."""
        self.get_model().set_database_table_columns_for_path(file_path, layout)

    def remove_database_table_columns_for_path(self, file_path: str) -> bool:
        """Remove a per-file column layout override (write-on-exit)."""
        return self.get_model().remove_database_table_columns_for_path(file_path)

    def remap_database_table_columns_path(self, old_path: str, new_path: str) -> None:
        """Rename a per-file column layout key after Save As / path change."""
        self.get_model().remap_database_table_columns_path(old_path, new_path)
    
    def update_pgn_visibility(self, visibility: Dict[str, bool]) -> None:
        """Update PGN visibility settings.
        
        Args:
            visibility: Dictionary with PGN visibility settings.
        """
        model = self.get_model()
        current = model.get_pgn_visibility()
        current.update(visibility)
        model.set_pgn_visibility(current)
    
    def update_pgn_notation(self, notation: Dict[str, Any]) -> None:
        """Update PGN notation settings.
        
        Args:
            notation: Dictionary with PGN notation settings.
        """
        model = self.get_model()
        current = model.get_pgn_notation()
        current.update(notation)
        model.set_pgn_notation(current)
    
    def update_game_analysis(self, settings: Dict[str, Any]) -> None:
        """Update game analysis settings (menu toggles).
        
        Args:
            settings: Dictionary with game analysis settings.
        """
        model = self.get_model()
        current = model.get_game_analysis()
        current.update(settings)
        model.set_game_analysis(current)
    
    def update_game_analysis_settings(self, settings: Dict[str, Any]) -> None:
        """Update game analysis classification settings.
        
        Args:
            settings: Dictionary with classification settings (assessment_thresholds, brilliant_criteria).
                     If empty dict, clears the section.
        """
        model = self.get_model()
        if not settings:
            # Clear the section if empty dict is passed
            current = model.get_settings()
            if "game_analysis_settings" in current:
                del current["game_analysis_settings"]
                model.update_from_dict(current)
        else:
            current = model.get_game_analysis_settings()
            current.update(settings)
            model.set_game_analysis_settings(current)
    
    def update_manual_analysis(self, settings: Dict[str, Any]) -> None:
        """Update manual analysis settings.

        Args:
            settings: Dictionary with manual analysis settings.
        """
        model = self.get_model()
        current = model.get_manual_analysis()
        current.update(settings)
        model.set_manual_analysis(current)

    def get_miniature_boards(self) -> Dict[str, float]:
        """Return per-surface miniature board scale factors."""
        return self.get_model().get_miniature_boards()

    def update_miniature_board_scale(self, key: str, scale: float) -> None:
        """Update one miniature board surface scale (write-on-exit)."""
        self.get_model().update_miniature_board_scale(str(key), float(scale))

    def set_miniature_boards(self, scales: Dict[str, Any]) -> None:
        """Replace miniature board scale factors (write-on-exit)."""
        self.get_model().set_miniature_boards(scales)

    def get_miniature_board_arrows(self) -> Dict[str, bool]:
        """Return miniature-board arrow visibility flags."""
        return self.get_model().get_miniature_board_arrows()

    def update_miniature_board_arrow(self, key: str, enabled: bool) -> None:
        """Update one miniature-board arrow visibility flag (write-on-exit)."""
        self.get_model().update_miniature_board_arrow(str(key), bool(enabled))

    def set_miniature_board_arrows(self, arrows: Dict[str, Any]) -> None:
        """Replace miniature-board arrow visibility flags (write-on-exit)."""
        self.get_model().set_miniature_board_arrows(arrows)

    def update_annotations(self, settings: Dict[str, Any]) -> None:
        """Update annotation preferences.

        Args:
            settings: Dictionary with annotation settings (preset_colors, text_font_family, text_font_size).
        """
        model = self.get_model()
        current = model.get_annotations()
        current.update(settings)
        model.set_annotations(current)

    def update_player_stats_section_visibility(self, section_id: str, visible: bool) -> None:
        """Update in-memory visibility for one Player Stats section.

        Section ids match ``PLAYER_STATS_MENU_SECTIONS`` in
        ``app.views.detail_player_stats_view`` (e.g. ``move_quality_progression``).

        This updates the in-memory working state only. When Player Stats profiles are enabled,
        these working-state keys are intentionally *not* persisted automatically on exit.
        """
        self.get_model().update_player_stats_section_visibility(section_id, visible)

    def set_player_stats_section_visibility_map(self, visibility: Dict[str, bool]) -> None:
        """Replace the full Player Stats section visibility map in memory.

        Keys are section ids from ``PLAYER_STATS_MENU_SECTIONS`` in ``detail_player_stats_view``.
        This updates the in-memory working state only.
        """
        self.get_model().set_player_stats_section_visibility(visibility)

    def reset_player_stats_settings_from_template(self) -> bool:
        """Apply Player Stats-related keys from ``user_settings.json.template`` and save.

        Updates: ``player_stats_section_visibility``, ``player_stats_time_series``,
        ``player_stats_activity_heatmap``, ``player_stats_accuracy_distribution``,
        ``player_stats_error_patterns``.
        Keys absent from the template are left unchanged.

        Returns:
            True if the template loaded and save succeeded.
        """
        tmpl = self._load_template()
        if not tmpl:
            return False
        model = self.get_model()

        # If profiles exist, prefer resetting the active profile from template Default profile.
        tmpl_profiles = tmpl.get("player_stats_profiles", {})
        tmpl_default = tmpl_profiles.get("Default", {}) if isinstance(tmpl_profiles, dict) else {}
        if isinstance(model.get_settings().get("player_stats_profiles"), dict) and isinstance(tmpl_default, dict):
            if "player_stats_section_visibility" in tmpl_default and isinstance(tmpl_default["player_stats_section_visibility"], dict):
                raw_vis = tmpl_default["player_stats_section_visibility"]
                vis = {str(k): bool(v) for k, v in raw_vis.items() if isinstance(v, bool)}
                model.set_player_stats_section_visibility(vis)
            if "player_stats_time_series" in tmpl_default and isinstance(tmpl_default["player_stats_time_series"], dict):
                model.set_player_stats_time_series(self._deep_copy(tmpl_default["player_stats_time_series"]))
            if "player_stats_activity_heatmap" in tmpl_default and isinstance(tmpl_default["player_stats_activity_heatmap"], dict):
                model.set_player_stats_activity_heatmap(self._deep_copy(tmpl_default["player_stats_activity_heatmap"]))
            if "player_stats_accuracy_distribution" in tmpl_default and isinstance(tmpl_default["player_stats_accuracy_distribution"], dict):
                model.set_player_stats_accuracy_distribution(self._deep_copy(tmpl_default["player_stats_accuracy_distribution"]))
            if "player_stats_error_patterns" in tmpl_default and isinstance(tmpl_default["player_stats_error_patterns"], dict):
                model.set_player_stats_error_patterns(self._deep_copy(tmpl_default["player_stats_error_patterns"]))
        else:
            if "player_stats_section_visibility" in tmpl:
                raw_vis = tmpl["player_stats_section_visibility"]
                if isinstance(raw_vis, dict):
                    vis = {str(k): bool(v) for k, v in raw_vis.items() if isinstance(v, bool)}
                    model.set_player_stats_section_visibility(vis)
            if "player_stats_time_series" in tmpl:
                ts = tmpl["player_stats_time_series"]
                if isinstance(ts, dict):
                    model.set_player_stats_time_series(self._deep_copy(ts))
            if "player_stats_activity_heatmap" in tmpl:
                ah = tmpl["player_stats_activity_heatmap"]
                if isinstance(ah, dict):
                    model.set_player_stats_activity_heatmap(self._deep_copy(ah))
            if "player_stats_accuracy_distribution" in tmpl:
                ad = tmpl["player_stats_accuracy_distribution"]
                if isinstance(ad, dict):
                    model.set_player_stats_accuracy_distribution(self._deep_copy(ad))
            if "player_stats_error_patterns" in tmpl:
                ep = tmpl["player_stats_error_patterns"]
                if isinstance(ep, dict):
                    model.set_player_stats_error_patterns(self._deep_copy(ep))
        return bool(self.save())

    def get_player_stats_default_profile_from_template(self) -> Optional[Dict[str, Any]]:
        """Return the template's Player Stats ``Default`` profile snapshot (deep-copied).

        This is used by higher-level controllers (e.g. PlayerStatsProfileController) to implement
        "Reset to defaults" without those controllers reading the template directly.

        Returns:
            The ``player_stats_profiles["Default"]`` dict from the template if present, otherwise None.
        """
        tmpl = self._load_template()
        if not tmpl:
            return None
        tmpl_profiles = tmpl.get("player_stats_profiles", {})
        if not isinstance(tmpl_profiles, dict):
            return None
        raw = tmpl_profiles.get("Default")
        if not isinstance(raw, dict):
            return None
        return self._deep_copy(raw)

    def update_player_stats_profiles(self, profiles: Dict[str, Any]) -> None:
        """Replace the Player Stats profiles map in memory."""
        self.get_model().set_player_stats_profiles(profiles)

    def update_player_stats_active_profile(self, profile_name: str) -> None:
        """Update active Player Stats profile name in memory."""
        self.get_model().set_player_stats_active_profile(profile_name)

    def update_player_stats_profile_order(self, order: list) -> None:
        """Update Player Stats profile order in memory."""
        self.get_model().set_player_stats_profile_order(order)

    def update_player_stats_time_series(self, partial: Dict[str, Any]) -> None:
        """Merge keys into Player Stats time-series user settings (binning / chart display)."""
        self.get_model().update_player_stats_time_series(partial)

    def update_player_stats_activity_heatmap(self, partial: Dict[str, Any]) -> None:
        """Merge keys into Player Stats activity heatmap user settings."""
        self.get_model().update_player_stats_activity_heatmap(partial)

    def update_player_stats_accuracy_distribution(self, partial: Dict[str, Any]) -> None:
        """Merge keys into Player Stats accuracy distribution chart user settings."""
        self.get_model().update_player_stats_accuracy_distribution(partial)

    def update_player_stats_error_patterns(self, partial: Dict[str, Any]) -> None:
        """Merge keys into Player Stats error-pattern display settings."""
        self.get_model().update_player_stats_error_patterns(partial)

    def update_engines(self, engines: list) -> None:
        """Update engine list.
        
        Args:
            engines: List of engine dictionaries.
        """
        self.get_model().set_engines(engines)
    
    def update_engine_assignments(self, assignments: Dict[str, Optional[str]]) -> None:
        """Update engine assignments.
        
        Args:
            assignments: Dictionary mapping engine roles to engine IDs.
        """
        model = self.get_model()
        current = model.get_engine_assignments()
        current.update(assignments)
        model.set_engine_assignments(current)
    
    def update_ai_model_settings(self, settings: Dict[str, Any]) -> None:
        """Update AI model settings.
        
        Args:
            settings: Dictionary with AI model settings (openai, anthropic).
        """
        model = self.get_model()
        current = model.get_ai_models()
        current.update(settings)
        model.set_ai_models(current)
    
    def update_ai_summary_settings(self, settings: Dict[str, Any]) -> None:
        """Update AI summary provider settings.
        
        Args:
            settings: Dictionary with provider toggles (use_openai_models, use_anthropic_models).
        """
        model = self.get_model()
        current = model.get_ai_summary()
        current.update(settings)
        self._normalize_ai_summary_settings(current)
        model.set_ai_summary(current)
    
    def update_moves_list_profiles(self, profiles: Dict[str, Any]) -> None:
        """Persist the full moves list profile map (replaces the stored dict).

        Callers pass a complete snapshot from ``ColumnProfileModel`` (e.g. ``to_dict()``).
        Merging with ``dict.update()`` was incorrect: removed profile keys would never
        be deleted, so switching profiles later reloaded ghost profiles from settings.

        Args:
            profiles: Full mapping of profile name -> profile data.
        """
        self.get_model().set_moves_list_profiles(profiles)
    
    def update_active_profile(self, profile_name: str) -> None:
        """Update active profile name.
        
        Args:
            profile_name: Name of the active profile.
        """
        self.get_model().set_active_profile(profile_name)

    def _normalize_ai_summary_settings(self, ai_summary_settings: Dict[str, Any]) -> None:
        """Ensure AI summary provider toggles remain mutually exclusive (exactly one)."""
        use_openai = bool(ai_summary_settings.get("use_openai_models", True))
        use_anthropic = bool(ai_summary_settings.get("use_anthropic_models", False))
        use_custom = bool(ai_summary_settings.get("use_custom_models", False))
        
        # Enforce exactly one provider: default to OpenAI if invalid
        if sum([use_openai, use_anthropic, use_custom]) != 1:
            use_openai = True
            use_anthropic = False
            use_custom = False
        
        ai_summary_settings["use_openai_models"] = use_openai
        ai_summary_settings["use_anthropic_models"] = use_anthropic
        ai_summary_settings["use_custom_models"] = use_custom
        try:
            max_output = int(ai_summary_settings.get("max_output_tokens", self._max_output_default))
        except (TypeError, ValueError):
            max_output = self._max_output_default
        ai_summary_settings["max_output_tokens"] = max(
            self._max_output_min,
            min(self._max_output_max, max_output),
        )
    
    def update_profile_order(self, order: list) -> None:
        """Update profile order.
        
        Args:
            order: List of profile names in order.
        """
        self.get_model().set_profile_order(order)
    
    
    def _deep_copy(self, data: Dict[str, Any]) -> Dict[str, Any]:
        """Create a deep copy of a dictionary.
        
        Args:
            data: Dictionary to copy.
            
        Returns:
            Deep copy of the dictionary.
        """
        return json.loads(json.dumps(data))

