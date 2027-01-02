"""AI Summary/Chat view for detail panel."""

import html
import re
from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLineEdit, QPushButton,
    QScrollArea, QFrame, QSizePolicy, QLabel, QComboBox,
    QMenu, QApplication
)
from PyQt6.QtCore import Qt, QTimer, QEvent
from PyQt6.QtGui import QPalette, QColor, QAction, QContextMenuEvent, QMouseEvent, QTextDocument
from typing import Dict, Any, Optional, List, Tuple

from app.models.game_model import GameModel
from app.controllers.ai_chat_controller import AIChatController
from app.services.ai_token_usage import (
    ReplyStats,
    format_stop_reason,
    format_usage_caption,
)
from app.utils.font_utils import resolve_font_family, scale_font_size
from app.views.widgets.caret_hover_tips import CaretHoverTips
from app.views.widgets.half_move_link import (
    board_is_flipped,
    build_half_move_link_tip,
    half_move_from_ply,
    resolve_linked_ply,
)
from app.views.widgets.hover_detail_popup import HoverDetailTip
from app.views.widgets.move_link_hover import MoveLinkHover, label_move_link
from app.views.widgets.move_link_popup import MoveLinkPopup, MoveLinkTip


class MessageLabel(QLabel):
    """QLabel that shows a custom context menu with enabled Copy (plain text, no HTML)."""

    def __init__(self, text: str, parent_view: Optional[QWidget] = None, parent: Optional[QWidget] = None) -> None:
        super().__init__(text, parent)
        self._parent_view = parent_view
        self._track_move_links = False

    def set_track_move_links(self, enabled: bool) -> None:
        self._track_move_links = bool(enabled)
        self.setMouseTracking(self._track_move_links)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        super().mouseMoveEvent(event)
        if not self._track_move_links:
            return
        hover = getattr(self._parent_view, "_move_link_hover", None)
        if hover is None:
            return
        found = label_move_link(self, event.position().toPoint())
        if found is None:
            hover.hide()
            return
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        notation, rect = found
        hover.update(notation, rect)

    def leaveEvent(self, event) -> None:  # noqa: N802
        if self._track_move_links:
            hover = getattr(self._parent_view, "_move_link_hover", None)
            if hover is not None:
                hover.hide()
            self.unsetCursor()
        super().leaveEvent(event)

    def _copy_plain_text(self) -> None:
        """Copy label content as plain text (strip HTML)."""
        raw = self.text()
        if not raw:
            return
        doc = QTextDocument()
        doc.setHtml(raw)
        plain = doc.toPlainText()
        QApplication.clipboard().setText(plain)

    def contextMenuEvent(self, event: QContextMenuEvent) -> None:
        if not self.text():
            super().contextMenuEvent(event)
            return
        menu = QMenu(self)
        copy_action = QAction("Copy", self)
        copy_action.triggered.connect(self._copy_plain_text)
        menu.addAction(copy_action)
        if self._parent_view and getattr(self._parent_view, "config", None) is not None:
            from app.views.style import StyleManager

            StyleManager.style_context_menu(menu, self._parent_view.config)
        from app.views.style.context_menu import try_wire_context_menu_shared_action_icons

        try_wire_context_menu_shared_action_icons(menu)
        menu.exec(event.globalPosition().toPoint() if hasattr(event, "globalPosition") else event.globalPos())
        event.accept()


class DetailAIChatView(QWidget):
    """AI Summary/Chat view for analyzing chess positions."""
    
    def __init__(self, config: Dict[str, Any],
                 game_model: Optional[GameModel] = None,
                 ai_chat_controller: Optional[AIChatController] = None,
                 moves_list_model=None) -> None:
        """Initialize the AI chat view.
        
        Args:
            config: Configuration dictionary.
            game_model: Optional GameModel to observe for position changes.
            ai_chat_controller: Optional AIChatController for business logic.
        """
        super().__init__()
        self.config = config
        self._game_model: Optional[GameModel] = None
        self._ai_chat_controller: Optional[AIChatController] = None
        self._moves_list_model = moves_list_model
        
        # Load config
        self._load_config()
        self._usage_tips = CaretHoverTips(self.config, self, self.usage_wrap_width)
        
        # Setup UI
        self._setup_ui()
        self._move_link_popup = MoveLinkPopup(config, self)
        self._move_link_hover = MoveLinkHover(
            self,
            self._move_link_popup,
            self._tip_for_notation,
            self._is_board_flipped,
        )
        self.scroll_area.verticalScrollBar().valueChanged.connect(self._move_link_hover.hide)
        self.scroll_area.verticalScrollBar().valueChanged.connect(self._usage_tips.hide)
        
        # Connect to game model if provided
        if game_model:
            self.set_game_model(game_model)
        
        # Connect to controller if provided
        if ai_chat_controller:
            self.set_ai_chat_controller(ai_chat_controller)
    
    def _load_config(self) -> None:
        """Load configuration values from config dictionary."""
        ui_config = self.config.get('ui', {})
        panel_config = ui_config.get('panels', {}).get('detail', {})
        self.chat_config = panel_config.get('ai_chat', {})
        
        # Get styling
        self.background_color = self.chat_config.get('background_color', [40, 40, 45])
        self.text_color = self.chat_config.get('text_color', [200, 200, 200])
        self.font_family = resolve_font_family(self.chat_config.get('font_family', 'Helvetica Neue'))
        self.font_size = scale_font_size(self.chat_config.get('font_size', 11))
        
        separator_config = self.chat_config.get('separator', {})
        default_separator_color = self.chat_config.get('messages', {}).get('system', {}).get('text_color', self.text_color)
        self.separator_line_color = separator_config.get('line_color', default_separator_color)
        self.separator_text_color = separator_config.get('text_color', default_separator_color)
        base_separator_size = separator_config.get('font_size', self.chat_config.get('font_size', 11) - 1)
        self.separator_font_size = scale_font_size(base_separator_size if base_separator_size > 0 else self.font_size)
        
        # Get input config
        input_config = self.chat_config.get('input', {})
        self.input_height = input_config.get('height', 30)
        self.input_padding = input_config.get('padding', 5)
        self.input_bg_color = input_config.get('background_color', [45, 45, 50])
        self.input_text_color = input_config.get('text_color', [200, 200, 200])
        self.input_border_color = input_config.get('border_color', [60, 60, 65])
        self.input_focus_border_color = input_config.get('focus_border_color', [0, 120, 212])
        self.input_border_radius = input_config.get('border_radius', 3)
        self.input_border_width = input_config.get('border_width', 1)
        
        # Get button config
        button_config = self.chat_config.get('button', {})
        self.button_width = button_config.get('width', 80)
        self.button_height = button_config.get('height', 30)
        
        usage_style = self.chat_config['usage']
        self.usage_copy = {
            'reply_title': usage_style['reply_title'],
            'chat_title': usage_style['chat_title'],
            'chat_prefix': usage_style['chat_prefix'],
            'input_label': usage_style['input_label'],
            'cached_label': usage_style['cached_label'],
            'cache_write_label': usage_style['cache_write_label'],
            'cache_share_label': usage_style['cache_share_label'],
            'output_label': usage_style['output_label'],
            'reasoning_label': usage_style['reasoning_label'],
            'duration_label': usage_style['duration_label'],
            'speed_label': usage_style['speed_label'],
            'stop_reason_label': usage_style['stop_reason_label'],
            'model_label': usage_style['model_label'],
            'replies_label': usage_style['replies_label'],
            'duration_format': usage_style['duration_format'],
            'speed_format': usage_style['speed_format'],
            'cache_share_format': usage_style['cache_share_format'],
            'reply_singular': usage_style['reply_singular'],
            'reply_plural': usage_style['reply_plural'],
        }
        self.usage_stop_reasons = dict(usage_style['stop_reasons'])
        self.usage_duration_decimals = int(usage_style['duration_decimals'])
        self.usage_speed_decimals = int(usage_style['speed_decimals'])
        self.usage_cache_share_decimals = int(usage_style['cache_share_decimals'])
        self.usage_font_family = resolve_font_family(usage_style['font_family'])
        self.usage_font_size = scale_font_size(usage_style['font_size'])
        self.usage_text_color = usage_style['text_color']
        self.usage_reply_margin = int(usage_style['reply_margin'])
        self.usage_chat_spacing_before = int(usage_style['chat_spacing_before'])
        self.usage_wrap_width = int(usage_style['wrap_width'])
        self._last_reply_row: Optional[QWidget] = None
        self._last_reply_align = Qt.AlignmentFlag.AlignLeft
        self._chat_stats: Optional[ReplyStats] = None
        
        # Typing indicator state
        message_config = self.chat_config.get('messages', {})
        typing_config = message_config.get('typing_indicator', {})
        self._typing_indicator_opacity = typing_config.get('opacity', 0.6)
        self._typing_indicator_interval = typing_config.get('animation_interval_ms', 500)
        self._typing_indicator_widget: Optional[QWidget] = None
        self._typing_indicator_label: Optional[QLabel] = None
        self._typing_indicator_timer: Optional[QTimer] = None
        self._typing_indicator_dot_state = 0
    
    def _setup_ui(self) -> None:
        """Setup the AI chat UI."""
        layout = QVBoxLayout(self)
        ui_config = self.config.get('ui', {})
        margins = ui_config.get('margins', {}).get('detail_panel', [0, 0, 0, 0])
        layout.setContentsMargins(margins[0], margins[1], margins[2], margins[3])
        layout.setSpacing(0)
        
        # Set background color
        palette = self.palette()
        palette.setColor(QPalette.ColorRole.Window, QColor(*self.background_color))
        self.setPalette(palette)
        self.setAutoFillBackground(True)
        
        # Chat messages area (scrollable)
        self.scroll_area = QScrollArea()
        self.scroll_area.setWidgetResizable(True)
        self.scroll_area.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll_area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll_area.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        
        # Messages container
        self.messages_widget = QWidget()
        self.messages_widget.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.messages_layout = QVBoxLayout(self.messages_widget)
        self.messages_layout.setContentsMargins(10, 10, 10, 10)
        self.messages_layout.setSpacing(10)
        self.messages_layout.addStretch()  # Push messages to top
        
        self.scroll_area.setWidget(self.messages_widget)
        layout.addWidget(self.scroll_area)
        
        # Input area (bottom)
        input_frame = QFrame()
        input_layout = QVBoxLayout(input_frame)
        input_layout.setContentsMargins(10, 10, 10, 10)
        input_layout.setSpacing(8)
        
        # Model selection row frame
        self.model_row_frame = QWidget()
        self.model_layout = QHBoxLayout(self.model_row_frame)
        self.model_layout.setContentsMargins(0, 0, 0, 0)
        self.model_label = QLabel("Model:")
        self.model_layout.addWidget(self.model_label)
        
        self.model_combo = QComboBox()
        self.model_combo.setEditable(False)
        self.model_combo.setFixedHeight(self.button_height)
        self.model_combo.setMinimumWidth(int(self.chat_config['model_combo']['minimum_width']))
        self.model_combo.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.model_layout.addWidget(self.model_combo, 1)  # Stretch so combo uses available width
        self.chat_usage_host = QWidget()
        chat_usage_layout = QHBoxLayout(self.chat_usage_host)
        chat_usage_layout.setContentsMargins(self.usage_chat_spacing_before, 0, 0, 0)
        chat_usage_layout.setSpacing(0)
        self.chat_usage_label = QLabel()
        self.chat_usage_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.chat_usage_label.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Preferred)
        chat_usage_layout.addWidget(self.chat_usage_label)
        self.chat_usage_host.hide()
        self.model_layout.addWidget(self.chat_usage_host)
        self._usage_tips.attach(self.chat_usage_label, self._chat_usage_tip)
        
        input_layout.addWidget(self.model_row_frame)
        
        # Input row
        input_row_layout = QHBoxLayout()
        input_row_layout.setSpacing(10)
        
        # Text input
        self.input_field = QLineEdit()
        self.input_field.setPlaceholderText("Ask about the position...")
        self.input_field.returnPressed.connect(self._on_send_clicked)
        self.input_field.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        input_row_layout.addWidget(self.input_field, alignment=Qt.AlignmentFlag.AlignVCenter)
        
        # Send button
        self.send_button = QPushButton("Send")
        self.send_button.clicked.connect(self._on_send_clicked)
        self.send_button.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        input_row_layout.addWidget(self.send_button, alignment=Qt.AlignmentFlag.AlignVCenter)
        
        input_layout.addLayout(input_row_layout)
        
        layout.addWidget(input_frame)
        
        # Apply styling
        self._apply_styling()
    
    def _apply_styling(self) -> None:
        """Apply styling to chat components."""
        # Apply scrollbar styling to scroll area using StyleManager
        from app.views.style import StyleManager
        # Use background color for scrollbar background, and a slightly lighter color for border
        border_color = [min(255, self.background_color[0] + 20), 
                       min(255, self.background_color[1] + 20), 
                       min(255, self.background_color[2] + 20)]
        StyleManager.style_scroll_area(
            self.scroll_area,
            self.config,
            self.background_color,
            border_color,
            0  # No border radius for this scroll area
        )
        
        # Messages area styling
        messages_style = f"""
            QWidget {{
                background-color: rgb({self.background_color[0]}, {self.background_color[1]}, {self.background_color[2]});
                color: rgb({self.text_color[0]}, {self.text_color[1]}, {self.text_color[2]});
            }}
        """
        self.messages_widget.setStyleSheet(messages_style)
        
        # Input field styling
        input_config = self.chat_config.get('input', {})
        input_bg = input_config.get('background_color', [45, 45, 50])
        input_text = input_config.get('text_color', [200, 200, 200])
        input_border = input_config.get('border_color', [60, 60, 65])
        input_focus = input_config.get('focus_border_color', [0, 120, 212])
        border_radius = input_config.get('border_radius', 3)
        border_width = input_config.get('border_width', 1)
        
        # Apply unified line edit styling using StyleManager
        from app.views.style import StyleManager
        
        # Resolve font family (font_size is already scaled in _load_config, don't scale again)
        resolved_font_family = resolve_font_family(self.font_family)
        
        # Convert padding from single value to [horizontal, vertical] format
        if isinstance(self.input_padding, (int, float)):
            input_padding = [self.input_padding, self.input_padding]
        elif isinstance(self.input_padding, list) and len(self.input_padding) == 1:
            input_padding = [self.input_padding[0], self.input_padding[0]]
        elif isinstance(self.input_padding, list) and len(self.input_padding) >= 2:
            input_padding = [self.input_padding[0], self.input_padding[1]]
        else:
            input_padding = [5, 5]  # Default fallback
        
        # Apply styling
        StyleManager.style_line_edits(
            [self.input_field],
            self.config,
            font_family=resolved_font_family,  # Match original view font
            font_size=self.font_size,  # Already scaled in _load_config, don't scale again
            bg_color=input_bg,  # Match view background color
            border_color=input_border,  # Match view border color
            focus_border_color=input_focus,  # Match view focus border color
            border_width=border_width,  # Match view border width
            border_radius=border_radius,  # Match view border radius
            padding=input_padding  # Preserve existing padding
        )
        
        # Apply button styling using StyleManager
        button_config = self.chat_config.get('button', {})
        button_bg_offset = button_config.get('background_offset', 20)
        button_hover_offset = button_config.get('hover_background_offset', 30)
        button_pressed_offset = button_config.get('pressed_background_offset', 10)
        border_color = button_config.get('border_color', [60, 60, 65])
        
        bg_color_list = [self.background_color[0], self.background_color[1], self.background_color[2]]
        border_color_list = [border_color[0], border_color[1], border_color[2]]
        
        # Use same padding as input field to ensure vertical alignment
        StyleManager.style_buttons(
            [self.send_button],
            self.config,
            bg_color_list,
            border_color_list,
            background_offset=button_bg_offset,
            hover_background_offset=button_hover_offset,
            pressed_background_offset=button_pressed_offset,
            padding=self.input_padding,  # Match input field padding
            min_width=self.button_width,
            min_height=self.button_height
        )
        
        # Set fixed height on both widgets to ensure they match exactly
        # This must be done after styling to override any stylesheet height constraints
        self.input_field.setFixedHeight(self.button_height)
        self.input_field.setMinimumHeight(self.button_height)
        self.input_field.setMaximumHeight(self.button_height)
        
        self.send_button.setFixedHeight(self.button_height)
        self.send_button.setMinimumHeight(self.button_height)
        self.send_button.setMaximumHeight(self.button_height)
        
        # Also add height constraints to stylesheet to ensure they're enforced
        # This ensures the height is maintained even if stylesheet is reapplied
        input_stylesheet = self.input_field.styleSheet()
        if 'height:' not in input_stylesheet and 'min-height:' not in input_stylesheet:
            input_stylesheet = input_stylesheet.replace(
                "QLineEdit {",
                f"QLineEdit {{\nmin-height: {self.button_height}px;\nmax-height: {self.button_height}px;"
            )
            self.input_field.setStyleSheet(input_stylesheet)
        
        # Apply combobox styling using StyleManager
        # StyleManager reads combobox-specific settings (like padding) from centralized config automatically
        # Selection colors - use focus color for selection background (matching other dialogs)
        selection_bg = self.input_focus_border_color
        selection_text = [240, 240, 240]
        
        from app.views.style import StyleManager
        StyleManager.style_comboboxes(
            [self.model_combo],
            self.config,
            self.input_text_color,
            self.font_family,
            self.font_size,
            self.input_bg_color,
            self.input_border_color,
            self.input_focus_border_color,
            selection_bg,
            selection_text,
            border_width=self.input_border_width,
            border_radius=self.input_border_radius,
            editable=False
        )
        
        # Label styling
        label_style = f"""
            QLabel {{
                color: rgb({self.text_color[0]}, {self.text_color[1]}, {self.text_color[2]});
                font-family: "{self.font_family}";
                font-size: {self.font_size}pt;
            }}
        """
        self.model_label.setStyleSheet(label_style)
        self.chat_usage_label.setStyleSheet(self._usage_label_style())
    
    def _usage_label_style(self) -> str:
        color = self.usage_text_color
        return (
            f"color: rgb({color[0]}, {color[1]}, {color[2]});"
            f"font-family: \"{self.usage_font_family}\";"
            f"font-size: {self.usage_font_size}pt;"
            "background: transparent;"
        )
    
    def _show_placeholder(self) -> None:
        """Show placeholder message when no conversation exists."""
        # Don't show placeholder - let the empty chat area speak for itself
        pass
    
    def _format_message_text(self, content: str, role: str) -> str:
        """Format message text with markdown-style bold for AI messages.
        
        Args:
            content: Raw message content.
            role: Message role ("user", "ai", or "system").
            
        Returns:
            Formatted text (HTML for AI messages with bold/linking, plain text for others).
        """
        if role != "ai":
            return content
        
        def _escape_segment(segment: str) -> str:
            return html.escape(segment).replace('\n', '<br>')
        
        link_pattern = re.compile(r'\[\%([^\]]+)\]')
        parts: List[str] = []
        last_index = 0
        ai_config = self.chat_config.get('messages', {}).get('ai', {})
        link_color = ai_config.get('link_color', ai_config.get('text_color', [200, 200, 200]))
        link_color_css = f"rgb({link_color[0]}, {link_color[1]}, {link_color[2]})"
        
        for match in link_pattern.finditer(content):
            segment = content[last_index:match.start()]
            if segment:
                parts.append(_escape_segment(segment))
            move_notation = match.group(1).strip()
            if move_notation:
                safe_move = html.escape(move_notation)
                parts.append(
                    f'<a href="move:{safe_move}" style="color: {link_color_css}; text-decoration: underline;">{safe_move}</a>'
                )
            last_index = match.end()
        
        remaining = content[last_index:]
        if remaining:
            parts.append(_escape_segment(remaining))
        
        formatted = ''.join(parts)
        formatted = re.sub(r'\*\*(.+?)\*\*', r'<b>\1</b>', formatted)
        return formatted
    
    def _add_message(self, role: str, content: str) -> None:
        """Add a message to the chat display.
        
        Args:
            role: Message role ("user", "ai", "system", or "error").
            content: Message content.
        """
        if role == "separator":
            self._add_move_separator(content)
            return
        
        # Style based on role - determine alignment first
        message_config = self.chat_config.get('messages', {})
        user_config = message_config.get('user', {})
        ai_config = message_config.get('ai', {})
        system_config = message_config.get('system', {})
        error_config = message_config.get('error', {})
        
        if role == "user":
            bg_color = user_config.get('background_color', [60, 80, 120])
            text_color = user_config.get('text_color', [240, 240, 240])
            align = Qt.AlignmentFlag.AlignRight
        elif role == "ai":
            bg_color = ai_config.get('background_color', [50, 50, 55])
            text_color = ai_config.get('text_color', [200, 200, 200])
            align = Qt.AlignmentFlag.AlignLeft
        elif role == "error":
            bg_color = error_config.get('background_color', [90, 35, 40])
            text_color = error_config.get('text_color', [255, 200, 200])
            align = Qt.AlignmentFlag.AlignCenter
        else:  # system
            bg_color = system_config.get('background_color', [45, 45, 50])
            text_color = system_config.get('text_color', [150, 150, 150])
            align = Qt.AlignmentFlag.AlignCenter
        
        # Format message text (convert markdown bold for AI messages)
        formatted_content = self._format_message_text(content, role)
        
        # Create message label (MessageLabel provides context menu with enabled Copy)
        message_label = MessageLabel(formatted_content, parent_view=self)
        message_label.setWordWrap(True)
        
        # Enable RichText format for AI messages (to render bold HTML)
        if role == "ai":
            message_label.setTextFormat(Qt.TextFormat.RichText)
        
        message_label.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse | 
            Qt.TextInteractionFlag.LinksAccessibleByMouse
        )
        # Set size policy to allow label to expand and wrap text properly
        message_label.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        # Set maximum width to use full available space (scroll area width minus margins)
        # This ensures text wraps properly while using maximum available space
        if self.scroll_area and self.scroll_area.width() > 0:
            # Use full width minus margins (10px on each side = 20px total)
            max_width = self.scroll_area.width() - 20
            if max_width > 100:
                message_label.setMaximumWidth(max_width)
        else:
            # Default to a large width if scroll area not yet sized (will be updated on resize)
            message_label.setMaximumWidth(1000)
        
        padding = message_config.get('padding', 10)
        border_radius = message_config.get('border_radius', 5)
        margin = message_config.get('margin', 5)
        
        message_style = f"""
            QLabel {{
                background-color: rgb({bg_color[0]}, {bg_color[1]}, {bg_color[2]});
                color: rgb({text_color[0]}, {text_color[1]}, {text_color[2]});
                padding: {padding}px;
                border-radius: {border_radius}px;
                font-family: "{self.font_family}";
                font-size: {self.font_size}pt;
                margin: {margin}px;
            }}
        """
        message_label.setStyleSheet(message_style)
        
        # Create a horizontal layout for each message to control expansion
        message_row = QWidget()
        message_row.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        row_layout = QHBoxLayout(message_row)
        row_layout.setContentsMargins(0, 0, 0, 0)
        row_layout.setSpacing(0)
        
        # Add message label with proper alignment and expansion
        if align == Qt.AlignmentFlag.AlignRight:
            # User messages: stretch before, label expands to use full width
            row_layout.addStretch()
            row_layout.addWidget(message_label, 1)  # Stretch factor 1 to expand
        elif align == Qt.AlignmentFlag.AlignLeft:
            # AI messages: label expands to use full width, no stretch after
            row_layout.addWidget(message_label, 1)  # Stretch factor 1 to expand
        else:  # Center
            row_layout.addStretch()
            row_layout.addWidget(message_label, 1)
            row_layout.addStretch()
        
        if role == "ai":
            message_label.setOpenExternalLinks(False)
            message_label.set_track_move_links(True)
            message_label.linkActivated.connect(self._on_ai_move_link_activated)
        
        # Add message row to messages layout
        self.messages_layout.insertWidget(self.messages_layout.count() - 1, message_row)
        if role in ("ai", "error"):
            self._last_reply_row = message_row
        
        # Update message width after widget is added (scroll area might not be sized yet)
        QTimer.singleShot(100, lambda: self._update_single_message_width(message_label))
        
        # Scroll to bottom
        QTimer.singleShot(50, self._scroll_to_bottom)
    
    def _add_move_separator(self, label: str) -> None:
        """Insert a visual separator describing the current move."""
        separator_widget = QWidget()
        separator_widget.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        layout = QHBoxLayout(separator_widget)
        layout.setContentsMargins(0, 8, 0, 8)
        layout.setSpacing(10)
        
        line_color = self.separator_line_color or self.text_color
        line_style = (
            f"background-color: rgb({line_color[0]}, {line_color[1]}, {line_color[2]});"
            "border: none;"
        )
        
        def _create_line() -> QFrame:
            line = QFrame()
            line.setFixedHeight(1)
            line.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            line.setStyleSheet(line_style)
            return line
        
        left_line = _create_line()
        right_line = _create_line()
        
        label_widget = QLabel(label)
        label_widget.setStyleSheet(
            f"color: rgb({self.separator_text_color[0]}, {self.separator_text_color[1]}, {self.separator_text_color[2]});"
            f"font-family: \"{self.font_family}\";"
            f"font-size: {self.separator_font_size}pt;"
            "font-weight: 600;"
        )
        label_widget.setAlignment(Qt.AlignmentFlag.AlignCenter)
        label_widget.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        
        layout.addWidget(left_line)
        layout.addWidget(label_widget)
        layout.addWidget(right_line)
        
        self.messages_layout.insertWidget(self.messages_layout.count() - 1, separator_widget)
        QTimer.singleShot(50, self._scroll_to_bottom)
    
    def _scroll_to_bottom(self) -> None:
        """Scroll chat to bottom."""
        if self.scroll_area:
            scroll_bar = self.scroll_area.verticalScrollBar()
            scroll_bar.setValue(scroll_bar.maximum())
    
    def _clear_messages(self) -> None:
        """Clear all messages from the chat."""
        self._move_link_hover.hide()
        self._usage_tips.hide()
        # Remove all widgets except the stretch
        while self.messages_layout.count() > 1:
            item = self.messages_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

    def _format_stats_caption(self, stats: ReplyStats, *, include_replies: bool = False) -> str:
        return format_usage_caption(
            stats,
            duration_decimals=self.usage_duration_decimals,
            duration_format=self.usage_copy['duration_format'],
            reply_singular=self.usage_copy['reply_singular'],
            reply_plural=self.usage_copy['reply_plural'],
            include_replies=include_replies,
        )

    def _add_usage_caption(self, message_row: QWidget, stats: ReplyStats, align) -> None:
        """Insert a muted usage caption immediately after the reply or error row."""
        caption = QLabel(self._format_stats_caption(stats))
        caption.setStyleSheet(self._usage_label_style())
        caption.setAlignment(Qt.AlignmentFlag.AlignVCenter)
        caption.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Preferred)
        self._usage_tips.attach(
            caption,
            lambda stats=stats: self._usage_tip(self.usage_copy['reply_title'], stats),
        )
        caption_row = QWidget()
        caption_row.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        row_layout = QHBoxLayout(caption_row)
        row_layout.setContentsMargins(self.usage_reply_margin, 0, self.usage_reply_margin, 0)
        row_layout.setSpacing(0)
        if align == Qt.AlignmentFlag.AlignCenter:
            row_layout.addStretch()
            row_layout.addWidget(caption)
            row_layout.addStretch()
        else:
            row_layout.addWidget(caption)
            row_layout.addStretch()
        insert_at = self.messages_layout.indexOf(message_row) + 1
        if insert_at <= 0:
            insert_at = self.messages_layout.count() - 1
        self.messages_layout.insertWidget(insert_at, caption_row)
        QTimer.singleShot(50, self._scroll_to_bottom)

    def _usage_detail_rows(self, stats: ReplyStats, *, include_replies: bool = False) -> Tuple[Tuple[str, str], ...]:
        rows: List[Tuple[str, str]] = []
        usage = stats.usage
        if usage is not None:
            rows.append((self.usage_copy['input_label'], f"{usage.input_tokens:,}"))
            if usage.cached_tokens is not None:
                rows.append((self.usage_copy['cached_label'], f"{usage.cached_tokens:,}"))
            if usage.cache_write_tokens is not None:
                rows.append((self.usage_copy['cache_write_label'], f"{usage.cache_write_tokens:,}"))
            cache_share = usage.cache_share_percent()
            if cache_share is not None:
                rows.append((
                    self.usage_copy['cache_share_label'],
                    self.usage_copy['cache_share_format'].format(
                        value=f"{cache_share:.{self.usage_cache_share_decimals}f}"
                    ),
                ))
            rows.append((self.usage_copy['output_label'], f"{usage.output_tokens:,}"))
            if usage.reasoning_tokens is not None:
                rows.append((self.usage_copy['reasoning_label'], f"{usage.reasoning_tokens:,}"))
        if stats.duration_seconds is not None:
            rows.append((
                self.usage_copy['duration_label'],
                self.usage_copy['duration_format'].format(
                    value=f"{stats.duration_seconds:.{self.usage_duration_decimals}f}"
                ),
            ))
        speed = stats.output_tokens_per_second()
        if speed is not None:
            rows.append((
                self.usage_copy['speed_label'],
                self.usage_copy['speed_format'].format(
                    value=f"{speed:.{self.usage_speed_decimals}f}"
                ),
            ))
        stop_reason = format_stop_reason(stats.stop_reason, self.usage_stop_reasons)
        if stop_reason:
            rows.append((self.usage_copy['stop_reason_label'], stop_reason))
        if stats.model:
            rows.append((self.usage_copy['model_label'], stats.model))
        if include_replies and stats.reply_count > 0:
            rows.append((self.usage_copy['replies_label'], str(stats.reply_count)))
        return tuple(rows)

    def _usage_tip(self, title: str, stats: ReplyStats, *, include_replies: bool = False) -> HoverDetailTip:
        return HoverDetailTip(title, details=self._usage_detail_rows(stats, include_replies=include_replies))

    def _chat_usage_tip(self) -> HoverDetailTip:
        stats = self._chat_stats
        if stats is None:
            return HoverDetailTip(self.usage_copy['chat_title'])
        return self._usage_tip(self.usage_copy['chat_title'], stats, include_replies=True)
    
    def _on_send_clicked(self) -> None:
        """Handle send button click."""
        if not self._ai_chat_controller:
            return
        
        text = self.input_field.text().strip()
        if not text:
            return
        
        # Clear input
        self.input_field.clear()
        
        # Delegate to controller
        success = self._ai_chat_controller.send_message(text)
        if not success:
            # Controller will emit error signal, but we can also disable input if request in progress
            if self._ai_chat_controller.is_request_in_progress():
                self._set_input_enabled(False)
    
    def _set_input_enabled(self, enabled: bool) -> None:
        """Enable or disable input controls.
        
        Args:
            enabled: True to enable, False to disable.
        """
        self.send_button.setEnabled(enabled)
        self.input_field.setEnabled(enabled)
        
        # Restore focus to input field when re-enabled
        if enabled:
            self.input_field.setFocus()
    
    def set_game_model(self, game_model: GameModel) -> None:
        """Set the game model to observe for position changes.
        
        Args:
            game_model: The GameModel instance to observe.
        """
        if self._game_model:
            # Disconnect from old model
            self._game_model.active_move_changed.disconnect(self._on_active_move_changed)
            self._game_model.active_game_changed.disconnect(self._on_active_game_changed)
        
        self._game_model = game_model
        
        # Connect to model signals
        game_model.active_move_changed.connect(self._on_active_move_changed)
        game_model.active_game_changed.connect(self._on_active_game_changed)
        
        # Initialize with current state
        self._on_active_move_changed(game_model.get_active_move_ply())
    
    def _on_active_move_changed(self, ply_index: int) -> None:
        """Handle active move change from model.
        
        Args:
            ply_index: Ply index of the active move (0 = starting position).
        """
        # Controller handles position change logic
        # This is just for UI updates if needed
        pass
    
    def _on_active_game_changed(self, game) -> None:
        """Handle active game change from model.
        
        Args:
            game: GameData instance or None.
        """
        # Controller handles game change logic
        # This is just for UI updates if needed
        pass
    
    def set_ai_chat_controller(self, controller: AIChatController) -> None:
        """Set the AI chat controller for business logic.
        
        Args:
            controller: AIChatController instance.
        """
        if self._ai_chat_controller is controller:
            return
        
        if self._ai_chat_controller:
            # Disconnect from old controller
            self._ai_chat_controller.message_added.disconnect(self._on_message_added)
            self._ai_chat_controller.conversation_cleared.disconnect(self._on_conversation_cleared)
            self._ai_chat_controller.error_occurred.disconnect(self._on_error_occurred)
            self._ai_chat_controller.request_started.disconnect(self._on_request_started)
            self._ai_chat_controller.request_completed.disconnect(self._on_request_completed)
            self._ai_chat_controller.reply_usage_added.disconnect(self._on_reply_usage_added)
            self._ai_chat_controller.chat_usage_changed.disconnect(self._on_chat_usage_changed)
            try:
                self.model_combo.currentTextChanged.disconnect(self._on_model_changed)
            except (TypeError, RuntimeError):
                pass
        
        self._ai_chat_controller = controller
        
        # Connect to controller signals
        controller.message_added.connect(self._on_message_added)
        controller.conversation_cleared.connect(self._on_conversation_cleared)
        controller.error_occurred.connect(self._on_error_occurred)
        controller.request_started.connect(self._on_request_started)
        controller.request_completed.connect(self._on_request_completed)
        controller.reply_usage_added.connect(self._on_reply_usage_added)
        controller.chat_usage_changed.connect(self._on_chat_usage_changed)
        self.model_combo.currentTextChanged.connect(self._on_model_changed)
        
        # Populate model dropdown
        self._populate_models()
        self._restore_from_controller()
        
        # Install event filter to update message widths when scroll area is resized
        self.scroll_area.installEventFilter(self)

    def _restore_from_controller(self) -> None:
        """Rebuild the visible transcript from the controller after a view rebuild."""
        controller = self._ai_chat_controller
        if controller is None:
            return
        for entry in controller.get_display_entries():
            if entry.role == "error":
                self._on_error_occurred(entry.content)
            else:
                self._on_message_added(entry.role, entry.content)
            if entry.stats is not None:
                self._on_reply_usage_added(entry.stats)
        self._on_chat_usage_changed(controller.get_chat_stats())
        if controller.is_request_in_progress():
            self._on_request_started()
    
    def _on_message_added(self, role: str, content: str) -> None:
        """Handle message added from controller.
        
        Args:
            role: Message role ("user", "ai", or "system").
            content: Message content.
        """
        # Hide typing indicator when any message is added (especially AI responses)
        self._hide_typing_indicator()
        self._add_message(role, content)
        if role == "ai":
            self._last_reply_align = Qt.AlignmentFlag.AlignLeft
    
    def _on_conversation_cleared(self) -> None:
        """Handle conversation cleared from controller."""
        self._hide_typing_indicator()
        self._clear_messages()
        self._last_reply_row = None
        self._on_chat_usage_changed(None)
        # Don't show placeholder - empty chat area is fine
    
    def _on_error_occurred(self, error_message: str) -> None:
        """Handle error from controller.
        
        Args:
            error_message: Error message to display.
        """
        self._hide_typing_indicator()
        self._add_message("error", f"Error: {error_message}")
        self._last_reply_align = Qt.AlignmentFlag.AlignCenter

    def _on_reply_usage_added(self, stats: ReplyStats) -> None:
        """Show the muted usage caption under the latest reply or error."""
        if self._last_reply_row is None or stats is None or not stats.has_caption():
            return
        self._add_usage_caption(self._last_reply_row, stats, self._last_reply_align)

    def _on_chat_usage_changed(self, stats: Optional[ReplyStats]) -> None:
        """Update the chat total on the model row."""
        self._chat_stats = stats
        if stats is None or not stats.has_caption():
            self.chat_usage_label.clear()
            self.chat_usage_host.hide()
            return
        prefix = self.usage_copy['chat_prefix']
        caption = self._format_stats_caption(stats, include_replies=True)
        self.chat_usage_label.setText(f"{prefix} {caption}".strip())
        self.chat_usage_host.show()
    
    def _tip_for_notation(self, notation: str) -> Optional[MoveLinkTip]:
        controller = self._ai_chat_controller
        if controller is None or controller.game_controller is None:
            return None
        ply = resolve_linked_ply(
            notation,
            controller.game_controller.get_move_notation_to_ply_map(),
            controller.move_notation_to_ply_map(),
        )
        if ply is None or ply < 1:
            return None
        move_number, is_white = half_move_from_ply(ply)
        moves = self._moves_list_model.get_all_moves() if self._moves_list_model is not None else []
        return build_half_move_link_tip(moves, move_number, is_white)

    def _is_board_flipped(self) -> bool:
        controller = self._ai_chat_controller
        if controller is None:
            return False
        return board_is_flipped(controller.game_controller)

    def hideEvent(self, event) -> None:  # noqa: N802
        self._move_link_hover.hide()
        self._usage_tips.hide()
        super().hideEvent(event)

    def _on_ai_move_link_activated(self, link: str) -> None:
        """Handle clicks on AI move links."""
        self._move_link_hover.hide()
        if not link or not self._ai_chat_controller:
            return
        if link.startswith("move:"):
            notation = html.unescape(link.split("move:", 1)[1])
            if notation:
                self._ai_chat_controller.handle_move_link_click(notation)
    
    def _on_request_started(self) -> None:
        """Handle request started from controller."""
        self._set_input_enabled(False)
        self._show_typing_indicator()
    
    def _on_request_completed(self) -> None:
        """Handle request completed from controller."""
        self._set_input_enabled(True)
        # Typing indicator will be hidden when message is added, but hide it here too as safety
        self._hide_typing_indicator()
    
    def showEvent(self, event) -> None:
        """Handle show event to update message widths when widget is shown.
        
        Args:
            event: Show event.
        """
        super().showEvent(event)
        # Update message widths after widget is shown (scroll area should be sized now)
        QTimer.singleShot(100, self._update_message_widths)
    
    def _populate_models(self) -> None:
        """Populate the model dropdown with available models."""
        if not self._ai_chat_controller:
            return

        preferred_model = (
            self._ai_chat_controller.get_selected_model()
            or self._ai_chat_controller.get_default_model()
        )
        self.model_combo.blockSignals(True)
        try:
            self.model_combo.clear()
            self.model_combo.setEnabled(True)

            models = self._ai_chat_controller.get_available_models()
            if not models:
                self.model_combo.addItem("No models available")
                self.model_combo.setEnabled(False)
                return

            for model in models:
                self.model_combo.addItem(model)

            if preferred_model:
                index = self.model_combo.findText(preferred_model)
                if index >= 0:
                    self.model_combo.setCurrentIndex(index)
                    self._ai_chat_controller.set_selected_model(preferred_model)
                    return

            if self.model_combo.count() > 0:
                self.model_combo.setCurrentIndex(0)
                self._ai_chat_controller.set_selected_model(self.model_combo.currentText())
        finally:
            self.model_combo.blockSignals(False)
    
    def refresh_model_list(self) -> None:
        """Refresh the model dropdown from current provider settings."""
        self._populate_models()
    
    def _on_model_changed(self, model_string: str) -> None:
        """Handle model selection change.
        
        Args:
            model_string: Selected model string.
        """
        if self._ai_chat_controller and model_string != "No models available":
            self._ai_chat_controller.set_selected_model(model_string)

    def eventFilter(self, obj, event: QEvent) -> bool:
        """Event filter to handle scroll area resize events.
        
        Args:
            obj: Object that received the event.
            event: Event that occurred.
            
        Returns:
            False to allow event to continue processing.
        """
        if obj == self.scroll_area and event.type() == QEvent.Type.Resize:
            # Update max width of all message labels when scroll area is resized
            self._update_message_widths()
        return super().eventFilter(obj, event)
    
    def _update_message_widths(self) -> None:
        """Update maximum width of all message labels based on scroll area width."""
        if not self.scroll_area or self.scroll_area.width() <= 0:
            return
        
        # Use full width minus margins (10px on each side = 20px total)
        max_width = self.scroll_area.width() - 20
        if max_width <= 100:
            return
        
        # Find all QLabel widgets in messages_widget and update their max width
        for widget in self.messages_widget.findChildren(QLabel):
            widget.setMaximumWidth(max_width)
    
    def _update_single_message_width(self, message_label: QLabel) -> None:
        """Update maximum width of a single message label.
        
        Args:
            message_label: The label to update.
        """
        if not self.scroll_area or self.scroll_area.width() <= 0:
            return
        
        # Use full width minus margins (10px on each side = 20px total)
        max_width = self.scroll_area.width() - 20
        if max_width > 100:
            message_label.setMaximumWidth(max_width)
    
    def _show_typing_indicator(self) -> None:
        """Show typing indicator with animated dots."""
        # Remove existing indicator if present
        self._hide_typing_indicator()
        
        # Get AI message config for styling
        message_config = self.chat_config.get('messages', {})
        ai_config = message_config.get('ai', {})
        bg_color = ai_config.get('background_color', [50, 50, 55])
        text_color = ai_config.get('text_color', [200, 200, 200])
        
        # Create typing indicator label
        self._typing_indicator_label = QLabel("●○○")
        self._typing_indicator_label.setWordWrap(False)
        self._typing_indicator_label.setAlignment(Qt.AlignmentFlag.AlignLeft)
        self._typing_indicator_label.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Preferred)
        
        # Apply styling with reduced opacity
        padding = message_config.get('padding', 10)
        border_radius = message_config.get('border_radius', 5)
        margin = message_config.get('margin', 5)
        
        # Calculate opacity-adjusted colors
        bg_r, bg_g, bg_b = bg_color
        text_r, text_g, text_b = text_color
        
        typing_style = f"""
            QLabel {{
                background-color: rgba({bg_r}, {bg_g}, {bg_b}, {int(self._typing_indicator_opacity * 255)});
                color: rgba({text_r}, {text_g}, {text_b}, {int(self._typing_indicator_opacity * 255)});
                padding: {padding}px;
                border-radius: {border_radius}px;
                font-family: "{self.font_family}";
                font-size: {self.font_size}pt;
                margin: {margin}px;
            }}
        """
        self._typing_indicator_label.setStyleSheet(typing_style)
        
        # Create container widget for alignment
        self._typing_indicator_widget = QWidget()
        self._typing_indicator_widget.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        row_layout = QHBoxLayout(self._typing_indicator_widget)
        row_layout.setContentsMargins(0, 0, 0, 0)
        row_layout.setSpacing(0)
        row_layout.addWidget(self._typing_indicator_label, 1)
        
        # Insert into messages layout before stretch
        self.messages_layout.insertWidget(self.messages_layout.count() - 1, self._typing_indicator_widget)
        
        # Set initial dot state
        self._typing_indicator_dot_state = 0
        
        # Start animation timer
        self._typing_indicator_timer = QTimer(self)
        self._typing_indicator_timer.timeout.connect(self._update_typing_dots)
        self._typing_indicator_timer.start(self._typing_indicator_interval)
        
        # Scroll to bottom to show indicator
        QTimer.singleShot(50, self._scroll_to_bottom)
    
    def _hide_typing_indicator(self) -> None:
        """Hide and remove typing indicator."""
        # Stop timer
        if self._typing_indicator_timer:
            self._typing_indicator_timer.stop()
            self._typing_indicator_timer = None
        
        # Remove widget from layout
        if self._typing_indicator_widget:
            self.messages_layout.removeWidget(self._typing_indicator_widget)
            self._typing_indicator_widget.deleteLater()
            self._typing_indicator_widget = None
            self._typing_indicator_label = None
        
        self._typing_indicator_dot_state = 0
    
    def _update_typing_dots(self) -> None:
        """Update typing indicator dots animation."""
        if not self._typing_indicator_label:
            return
        
        # Cycle through dot states: 0="●○○", 1="○●○", 2="○○●"
        self._typing_indicator_dot_state = (self._typing_indicator_dot_state + 1) % 3
        
        if self._typing_indicator_dot_state == 0:
            self._typing_indicator_label.setText("●○○")
        elif self._typing_indicator_dot_state == 1:
            self._typing_indicator_label.setText("○●○")
        else:
            self._typing_indicator_label.setText("○○●")
