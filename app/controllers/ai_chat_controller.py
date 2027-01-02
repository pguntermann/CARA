"""AI Chat controller for managing AI conversation and position analysis."""

from dataclasses import dataclass
from typing import Dict, Any, Optional, List, Tuple
from PyQt6.QtCore import QObject, pyqtSignal, QThread
import chess
import chess.pgn
import io

from app.services.ai_chat_prompt_service import AIChatPromptService
from app.services.ai_service import AIService, AIProvider
from app.services.ai_token_usage import AIChatResult, ReplyStats
from app.services.analysis_data_storage_service import AnalysisDataStorageService
from app.services.user_settings_service import UserSettingsService
from app.services.pgn_formatter_service import PgnFormatterService
from app.services.logging_service import LoggingService


@dataclass
class ChatDisplayEntry:
    """One visible chat row, including usage for a reply or error when reported."""

    role: str
    content: str
    stats: Optional[ReplyStats] = None


class AIRequestThread(QThread):
    """Thread for making AI API calls without blocking UI."""
    
    response_received = pyqtSignal(object)  # AIChatResult
    
    def __init__(self, provider: str, model: str, api_key: str,
                 messages: List[Dict[str, str]], system_prompt: Optional[str] = None,
                 token_limit: Optional[int] = None, config: Optional[Dict[str, Any]] = None,
                 base_url_override: Optional[str] = None,
                 timeout_seconds: int = 60) -> None:
        """Initialize the AI request thread.
        
        Args:
            provider: Provider name ("openai", "anthropic", or "custom").
            model: Model ID.
            api_key: API key for the provider (optional for custom).
            messages: List of message dicts.
            system_prompt: Optional system prompt.
            token_limit: Optional token limit.
            config: Configuration dictionary.
            base_url_override: For custom provider, the base URL (e.g. http://localhost:1234/v1).
            timeout_seconds: Request timeout in seconds.
        """
        super().__init__()
        self.provider = provider
        self.model = model
        self.api_key = api_key
        self.messages = messages
        self.system_prompt = system_prompt
        self.token_limit = token_limit
        self.config = config
        self.base_url_override = base_url_override
        self.timeout_seconds = timeout_seconds
    
    def run(self) -> None:
        """Execute the AI request in the background thread."""
        ai_service = AIService(self.config)
        result = ai_service.send_message(
            self.provider,
            self.model,
            self.api_key,
            self.messages,
            self.system_prompt,
            token_limit=self.token_limit,
            base_url_override=self.base_url_override,
            timeout_seconds=self.timeout_seconds
        )
        self.response_received.emit(result)


class AIChatController(QObject):
    """Controller for managing AI chat conversations and position analysis.
    
    This controller orchestrates AI API calls, manages conversation state,
    and handles position change detection.
    """
    
    # Signals
    message_added = pyqtSignal(str, str)  # role, content
    reply_usage_added = pyqtSignal(object)  # ReplyStats for the latest reply or failed reply
    chat_usage_changed = pyqtSignal(object)  # ReplyStats total, or None when empty
    conversation_cleared = pyqtSignal()
    error_occurred = pyqtSignal(str)  # error message
    request_started = pyqtSignal()  # Emitted when request starts
    request_completed = pyqtSignal()  # Emitted when request completes
    
    def __init__(self, config: Dict[str, Any], game_controller, app_controller) -> None:
        """Initialize the AI chat controller.
        
        Args:
            config: Configuration dictionary.
            game_controller: GameController instance for getting game state.
            app_controller: AppController instance for getting FEN.
        """
        super().__init__()
        self.config = config
        self.game_controller = game_controller
        self.app_controller = app_controller
        self.user_settings_service = UserSettingsService.get_instance()
        self.ai_service = AIService(config)
        
        # Conversation state
        self._conversation: List[Dict[str, str]] = []
        self._current_ply: int = -1
        self._last_conversation_ply: Optional[int] = None
        self._move_label_cache: Dict[int, str] = {}
        self._move_lookup_by_notation: Dict[str, int] = {}
        self._played_move_sequence: List[str] = []
        self._request_thread: Optional[AIRequestThread] = None
        self._selected_model: Optional[str] = None  # Format: "OpenAI: gpt-4" or "Anthropic: claude-3-5-sonnet"
        self._stored_pgn: Optional[str] = None  # Store PGN for inclusion in all subsequent system prompts
        tokens_config = config.get('ui', {}).get('panels', {}).get('detail', {}).get('ai_chat', {}).get('tokens', {})
        self._token_min = int(tokens_config.get('minimum', 256))
        self._token_max = int(tokens_config.get('maximum', 16000))
        self._token_default = int(tokens_config.get('default', 2000))
        self._token_limit = self.get_max_output_tokens()
        self._chat_stats: Optional[ReplyStats] = None
        self._last_reply_stats: Optional[ReplyStats] = None
        self._display_entries: List[ChatDisplayEntry] = []
        
        # Connect to game model for position tracking
        if self.game_controller:
            game_model = self.game_controller.get_game_model()
            game_model.active_move_changed.connect(self._on_active_move_changed)
            game_model.active_game_changed.connect(self._on_active_game_changed)
            self._current_ply = game_model.get_active_move_ply()
            self._build_move_label_cache(game_model.active_game)
    
    def _on_active_move_changed(self, ply_index: int) -> None:
        """Handle active move change from game model.
        
        Args:
            ply_index: Ply index of the active move (0 = starting position).
        """
        if ply_index != self._current_ply:
            self._current_ply = ply_index
    
    def _on_active_game_changed(self, game) -> None:
        """Handle active game change from game model.
        
        Args:
            game: GameData instance or None.
        """
        # Clear conversation when game changes
        self._current_ply = -1
        self._build_move_label_cache(game)
        self.clear_conversation()
    
    def clear_conversation(self) -> None:
        """Clear the current conversation."""
        # Cancel any pending request
        if self._request_thread and self._request_thread.isRunning():
            self._request_thread.terminate()
            self._request_thread.wait()
            self._request_thread = None
        
        self._conversation = []
        self._stored_pgn = None  # Clear stored PGN
        self._last_conversation_ply = None
        self._chat_stats = None
        self._last_reply_stats = None
        self._display_entries = []
        self.conversation_cleared.emit()
        self.chat_usage_changed.emit(None)

    def get_display_entries(self) -> Tuple[ChatDisplayEntry, ...]:
        """Return the visible transcript so a rebuilt view can restore it."""
        return tuple(self._display_entries)

    def get_chat_stats(self) -> Optional[ReplyStats]:
        """Return the current chat usage total, if any replies have been counted."""
        return self._chat_stats

    def get_selected_model(self) -> Optional[str]:
        """Return the model currently chosen in the chat view."""
        return self._selected_model

    def _record_display(self, role: str, content: str) -> None:
        self._display_entries.append(ChatDisplayEntry(role, content))
    
    def _get_position_info(self) -> Tuple[str, str, int]:
        """Get current position information.
        
        Returns:
            Tuple of (fen: str, pgn: str, ply_index: int).
        """
        fen = ""
        pgn = ""
        ply_index = 0
        
        if self.app_controller:
            fen = self.app_controller.get_current_fen()
        
        if self.game_controller:
            game_model = self.game_controller.get_game_model()
            ply_index = game_model.get_active_move_ply()
            active_game = game_model.active_game
            if active_game:
                original_pgn = active_game.pgn or ""
                pgn = PgnFormatterService.remove_cara_tags(original_pgn)
        
        return fen, pgn, ply_index
    
    def _pgn_for_prompt(self, pgn: str) -> str:
        """Return the PGN text that belongs in the system prompt."""
        if not pgn:
            return ""
        include_metadata = self.user_settings_service.get_settings().get("ai_summary", {}).get(
            "include_metadata_in_preprompt", True
        )
        if include_metadata:
            return pgn
        try:
            return PgnFormatterService.remove_metadata_tags(pgn)
        except Exception:
            return pgn

    def _analysis_for_prompt(self) -> str:
        """Return the compact analysis table when the user asked to include it."""
        include_analysis_data = self.user_settings_service.get_settings().get("ai_summary", {}).get(
            "include_analysis_data_in_preprompt", False
        )
        if not include_analysis_data or not self.game_controller:
            return ""
        game_model = self.game_controller.get_game_model()
        if not game_model.is_game_analyzed:
            return ""
        active_game = game_model.active_game
        if not active_game:
            return ""
        analysis_json = AnalysisDataStorageService.get_raw_analysis_data(active_game)
        header = self.config["prompts"]["ai_chat"]["analysis_table_header"]
        return AIChatPromptService.compact_analysis_from_json(analysis_json, header)

    def _build_system_prompt(self, pgn: str) -> str:
        """Build the system prompt from fixed game context."""
        return AIChatPromptService.build_system_prompt(
            self.config["prompts"]["ai_chat"],
            self._pgn_for_prompt(pgn),
            self._played_move_sequence,
            self._analysis_for_prompt(),
        )
    
    def get_available_models(self) -> List[str]:
        """Get list of available models with provider prefixes.
        
        Returns:
            List of model strings in format "Provider: model" (e.g., ["OpenAI: gpt-4", "Anthropic: claude-3-5-sonnet"]).
        """
        models: List[str] = []
        ai_settings = self.user_settings_service.get_settings().get("ai_models", {})
        use_openai, use_anthropic, use_custom = self._get_provider_preferences()
        
        if use_openai:
            openai_settings = ai_settings.get("openai", {})
            openai_api_key = openai_settings.get("api_key", "")
            openai_models = openai_settings.get("models", []) or []
            if openai_api_key:
                for model in openai_models:
                    models.append(f"OpenAI: {model}")
        
        if use_anthropic:
            anthropic_settings = ai_settings.get("anthropic", {})
            anthropic_api_key = anthropic_settings.get("api_key", "")
            anthropic_models = anthropic_settings.get("models", []) or []
            if anthropic_api_key:
                for model in anthropic_models:
                    models.append(f"Anthropic: {model}")
        
        if use_custom:
            custom_settings = ai_settings.get("custom", {})
            if not custom_settings.get("enabled", False):
                pass
            else:
                custom_base_url = (custom_settings.get("base_url") or "").strip()
                custom_models = custom_settings.get("models", []) or []
                if custom_base_url and custom_models:
                    for model in custom_models:
                        models.append(f"Custom: {model}")
        
        return models
    
    def get_default_model(self) -> Optional[str]:
        """Get the default model from settings.
        
        Returns:
            Model string in format "Provider: model" or None if not configured.
        """
        ai_settings = self.user_settings_service.get_settings().get("ai_models", {})
        use_openai, use_anthropic, use_custom = self._get_provider_preferences()
        
        # Check OpenAI first
        if use_openai:
            openai_settings = ai_settings.get("openai", {})
            if openai_settings.get("api_key") and openai_settings.get("model"):
                return f"OpenAI: {openai_settings['model']}"
        
        # Check Anthropic
        if use_anthropic:
            anthropic_settings = ai_settings.get("anthropic", {})
            if anthropic_settings.get("api_key") and anthropic_settings.get("model"):
                return f"Anthropic: {anthropic_settings['model']}"
        
        # Check Custom (only if enabled)
        if use_custom:
            custom_settings = ai_settings.get("custom", {})
            if custom_settings.get("enabled", False) and custom_settings.get("base_url", "").strip() and custom_settings.get("model"):
                return f"Custom: {custom_settings['model']}"
        
        return None
    
    def set_selected_model(self, model_string: str) -> None:
        """Set the selected model.
        
        Args:
            model_string: Model string in format "Provider: model" (e.g., "OpenAI: gpt-4").
        """
        self._selected_model = model_string

    def get_max_output_tokens(self) -> int:
        """Return the saved max output token budget, clamped to the configured range."""
        saved = self.user_settings_service.get_settings().get("ai_summary", {}).get(
            "max_output_tokens", self._token_default
        )
        try:
            value = int(saved)
        except (TypeError, ValueError):
            value = self._token_default
        return max(self._token_min, min(self._token_max, value))

    def set_token_limit(self, token_limit: int) -> None:
        """Set the max completion token budget for upcoming requests."""
        clamped = max(self._token_min, min(self._token_max, token_limit))
        self._token_limit = clamped
    
    def _get_model_config(self) -> Tuple[Optional[str], Optional[str], Optional[str], Optional[str]]:
        """Get configured AI model settings.
        
        Returns:
            Tuple of (provider, model, api_key, base_url_override).
            base_url_override is non-None only for custom provider.
            Returns (None, None, None, None) if no model is configured.
        """
        # Use selected model if set, otherwise fall back to default
        model_string = self._selected_model or self.get_default_model()
        
        if not model_string:
            return None, None, None, None
        
        # Parse model string (format: "Provider: model")
        if ":" in model_string:
            parts = model_string.split(":", 1)
            provider_name = parts[0].strip()
            model = parts[1].strip()
        else:
            # Fallback: assume OpenAI if no prefix
            provider_name = "OpenAI"
            model = model_string
        
        ai_settings = self.user_settings_service.get_settings().get("ai_models", {})
        
        if provider_name.lower() == "openai":
            openai_settings = ai_settings.get("openai", {})
            api_key = openai_settings.get("api_key", "")
            if api_key and model:
                return AIProvider.OPENAI, model, api_key, None
        elif provider_name.lower() == "anthropic":
            anthropic_settings = ai_settings.get("anthropic", {})
            api_key = anthropic_settings.get("api_key", "")
            if api_key and model:
                return AIProvider.ANTHROPIC, model, api_key, None
        elif provider_name.lower() == "custom":
            custom_settings = ai_settings.get("custom", {})
            if not custom_settings.get("enabled", False):
                return None, None, None, None
            base_url = (custom_settings.get("base_url") or "").strip()
            api_key = custom_settings.get("api_key", "") or ""
            if base_url and model:
                return AIProvider.CUSTOM, model, api_key, base_url
        
        return None, None, None, None
    
    def _get_provider_preferences(self) -> tuple[bool, bool, bool]:
        """Get provider toggle states from user settings.
        
        Returns:
            Tuple of (use_openai_models, use_anthropic_models, use_custom_models) with enforced exclusivity.
        """
        settings = self.user_settings_service.get_settings()
        ai_summary = settings.get("ai_summary", {})
        use_openai = ai_summary.get("use_openai_models", True)
        use_anthropic = ai_summary.get("use_anthropic_models", False)
        use_custom = ai_summary.get("use_custom_models", False)
        
        # Enforce exactly one provider: if multiple or none True, default to OpenAI
        count = sum([use_openai, use_anthropic, use_custom])
        if count != 1:
            use_openai = True
            use_anthropic = False
            use_custom = False
        
        return use_openai, use_anthropic, use_custom
    
    def _build_move_label_cache(self, game) -> None:
        """Build cache mapping ply indices to move labels for the active game."""
        self._move_label_cache = {}
        self._move_lookup_by_notation = {}
        self._played_move_sequence = []
        if not game or not game.pgn:
            return
        
        try:
            pgn_io = io.StringIO(game.pgn)
            parsed_game = chess.pgn.read_game(pgn_io)
            if parsed_game is None:
                return
            
            board = parsed_game.board()
            ply_index = 0
            for move in parsed_game.mainline_moves():
                is_white_move = board.turn == chess.WHITE
                move_number = board.fullmove_number
                san = board.san(move)
                ply_index += 1
                label = f"Move {move_number}. {san}" if is_white_move else f"Move {move_number}... {san}"
                self._move_label_cache[ply_index] = label
                notation = f"{move_number}.{san}" if is_white_move else f"{move_number}...{san}"
                self._move_lookup_by_notation[notation] = ply_index
                self._played_move_sequence.append(notation)
                board.push(move)
        except Exception as exc:
            logging_service = LoggingService.get_instance()
            logging_service.warning(f"Failed to build move label cache: {exc}", exc_info=exc)

    def move_notation_to_ply_map(self) -> Dict[str, int]:
        """Notations the AI was told to link, mapped to mainline ply."""
        return self._move_lookup_by_notation

    def handle_move_link_click(self, move_notation: str) -> bool:
        """Handle move link clicks from the AI chat view."""
        if not move_notation:
            return False
        ply_index = self._move_lookup_by_notation.get(move_notation)
        if ply_index is None or not self.game_controller:
            return False
        return bool(self.game_controller.navigate_to_ply(ply_index))
    
    def send_message(self, user_message: str) -> bool:
        """Send a user message to the AI.
        
        Args:
            user_message: The user's message text.
            
        Returns:
            True if message was sent successfully, False if there was an error (e.g., no model configured).
        """
        if not user_message.strip():
            return False
        
        # Check if there's already a request in progress
        if self._request_thread and self._request_thread.isRunning():
            return False
        
        # Get model configuration
        provider, model, api_key, base_url_override = self._get_model_config()
        if not provider or not model:
            self._emit_error("Please configure an AI model in AI Model Settings.")
            return False
        if provider != AIProvider.CUSTOM and not api_key:
            self._emit_error("Please configure an AI model in AI Model Settings.")
            return False
        if provider == AIProvider.CUSTOM and not base_url_override:
            self._emit_error("Please configure a custom endpoint base URL in AI Model Settings.")
            return False
        
        # Get position info first (before adding message)
        fen, pgn, ply_index = self._get_position_info()
        
        # Include current position in every user message so model always has current context
        if fen:
            # Parse FEN to get side to move
            try:
                board = chess.Board(fen)
                side_to_move = "White" if board.turn == chess.WHITE else "Black"
                position_context = f"\n\n[Current position: FEN {fen} - {side_to_move} to move]"
            except Exception:
                position_context = f"\n\n[Current position: FEN {fen}]"
            
            user_message_with_context = user_message + position_context
        else:
            user_message_with_context = user_message
        
        # Show separator when this is the first question after a game change, or move changed
        if self._last_conversation_ply is None or self._last_conversation_ply != ply_index:
            separator_label = self._move_label_cache.get(ply_index)
            if separator_label:
                self._record_display("separator", separator_label)
                self.message_added.emit("separator", separator_label)
        
        # Add user message to conversation
        self._conversation.append({"role": "user", "content": user_message_with_context})
        self._record_display("user", user_message)
        self.message_added.emit("user", user_message)  # Emit original message without context for display
        self._last_conversation_ply = ply_index
        
        if len(self._conversation) == 1:
            self._stored_pgn = pgn
        system_prompt = self._build_system_prompt(self._stored_pgn or pgn)
        
        # Log AI request sent
        logging_service = LoggingService.get_instance()
        message_length = len(user_message)
        conversation_length = len(self._conversation)
        logging_service.info(f"AI request sent: provider={provider}, model={model}, message_length={message_length}, conversation_length={conversation_length}, token_limit={self.get_max_output_tokens()}")
        
        # Emit request started signal
        self.request_started.emit()
        
        timeout_seconds = self.user_settings_service.get_settings().get("ai_summary", {}).get("request_timeout_seconds", 60)
        timeout_seconds = max(10, min(600, int(timeout_seconds)))
        
        # Make API call in background thread
        self._request_thread = AIRequestThread(
            provider,
            model,
            api_key or "",
            self._conversation,
            system_prompt,
            token_limit=self.get_max_output_tokens(),
            config=self.config,
            base_url_override=base_url_override,
            timeout_seconds=timeout_seconds
        )
        self._request_thread.response_received.connect(self._on_ai_response)
        self._request_thread.finished.connect(self._on_request_finished)
        self._request_thread.start()
        
        return True
    
    def _on_ai_response(self, result: AIChatResult) -> None:
        """Handle AI response.
        
        Args:
            result: Provider reply, including usage when the server reported it.
        """
        logging_service = LoggingService.get_instance()
        if result.success:
            response_length = len(result.text) if result.text else 0
            logging_service.info(f"AI response received: success=True, response_length={response_length}")
            self._conversation.append({"role": "ai", "content": result.text})
            self._record_display("ai", result.text)
            self.message_added.emit("ai", result.text)
        else:
            logging_service.warning(f"AI response received: success=False, error={result.text}")
            self._emit_error(result.text)
        self._record_reply_stats(result.reply_stats())

    def _emit_error(self, message: str) -> None:
        self._record_display("error", message)
        self.error_occurred.emit(message)

    def _record_reply_stats(self, stats: ReplyStats) -> None:
        """Add reported usage and timing to the current chat total."""
        self._last_reply_stats = stats
        if self._display_entries and self._display_entries[-1].role in ("ai", "error"):
            self._display_entries[-1].stats = stats
        if not stats.has_caption() and not stats.model and not stats.stop_reason:
            return
        self._chat_stats = stats if self._chat_stats is None else self._chat_stats.plus(stats)
        self.reply_usage_added.emit(stats)
        self.chat_usage_changed.emit(self._chat_stats)
    
    def _on_request_finished(self) -> None:
        """Handle request thread completion."""
        self.request_completed.emit()
        self._request_thread = None
    
    def is_request_in_progress(self) -> bool:
        """Check if a request is currently in progress.
        
        Returns:
            True if a request is in progress, False otherwise.
        """
        return self._request_thread is not None and self._request_thread.isRunning()

    def get_request_timeout_seconds(self) -> int:
        """Return the request timeout in seconds (from user settings, clamped 10–600)."""
        timeout = self.user_settings_service.get_settings().get("ai_summary", {}).get("request_timeout_seconds", 60)
        return max(10, min(600, int(timeout)))

    def set_request_timeout_seconds(self, seconds: int) -> None:
        """Save the request timeout in seconds to user settings (clamped 10–600)."""
        seconds = max(10, min(600, int(seconds)))
        self.user_settings_service.update_ai_summary_settings({"request_timeout_seconds": seconds})

