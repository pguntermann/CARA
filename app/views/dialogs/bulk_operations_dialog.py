"""Bulk operations dialog for database header-tag and PGN cleaning ops."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from PyQt6.QtCore import Qt, QSize, QTimer, QThread, pyqtSignal
from PyQt6.QtGui import (
    QColor,
    QFont,
    QFontMetrics,
    QMouseEvent,
    QShowEvent,
    QResizeEvent,
    QCloseEvent,
)
from PyQt6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QDialog,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QMenu,
    QPushButton,
    QRadioButton,
    QScrollArea,
    QSizePolicy,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from app.controllers.bulk_operations_controller import (
    BulkOperation,
    BulkOperationsController,
    format_bulk_plan_issues,
    validate_bulk_operation_plan,
)
from app.utils.bulk_operation_plan import (
    normalize_plan_name,
    plan_operations_from_dicts,
    plan_operations_to_dicts,
)
from app.models.database_model import DatabaseModel
from app.utils.font_utils import resolve_font_family, scale_font_size
from app.utils.external_open import open_user_manual
from app.utils.path_display_utils import truncate_path_for_display, truncate_text_middle
from app.utils.path_resolver import get_app_resource_path
from app.utils.themed_icon import SVG_MENU_INFO, themed_icon_from_svg
from app.views.dialogs.bulk_operations_editor import _OperationEditorOverlay
from app.views.dialogs.bulk_operations_progress import _ProgressOverlay




class _OperationListRow(QFrame):
    """Clickable operations-list row that reports selection / activation."""

    selected = pyqtSignal(int)
    activated = pyqtSignal(int)

    def __init__(self, index: int, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._index = index
        self.setObjectName("operations_list_row")
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.selected.emit(self._index)
        super().mousePressEvent(event)

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.activated.emit(self._index)
        super().mouseDoubleClickEvent(event)



class _BulkOperationsWorker(QThread):
    """Runs bulk execute off the UI thread so ProcessPool + Qt stay stable."""

    finished_with_result = pyqtSignal(object)
    failed_with_error = pyqtSignal(str)

    def __init__(
        self,
        controller: BulkOperationsController,
        database: DatabaseModel,
        operations: List[BulkOperation],
        has_result: bool,
        has_eco: bool,
        game_indices: Optional[List[int]],
        parent=None,
    ) -> None:
        super().__init__(parent)
        self._controller = controller
        self._database = database
        self._operations = operations
        self._has_result = has_result
        self._has_eco = has_eco
        self._game_indices = game_indices

    def run(self) -> None:  # noqa: N802
        try:
            result = self._controller.execute_bulk_operations(
                self._database,
                self._operations,
                self._has_result,
                self._has_eco,
                self._game_indices,
            )
            self.finished_with_result.emit(result)
        except Exception as exc:
            self.failed_with_error.emit(str(exc))


class BulkOperationsDialog(QDialog):
    """Dialog for bulk header-tag and PGN cleaning operations on databases."""

    @dataclass(frozen=True)
    class _RememberedState:
        operations: Tuple[BulkOperation, ...]
        update_result: bool
        update_eco: bool
        selected_games_scope: bool

    _last_state: Optional["BulkOperationsDialog._RememberedState"] = None

    def __init__(
        self,
        config: Dict[str, Any],
        bulk_operations_controller: BulkOperationsController,
        database: Optional[DatabaseModel],
        selected_game_indices: Optional[List[int]] = None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.config = config
        self.controller = bulk_operations_controller
        self.database = database
        self.selected_game_indices = selected_game_indices if selected_game_indices else []
        self._pending_operations: List[BulkOperation] = []
        self._row_widgets: List[_OperationListRow] = []
        self._selected_operation_index: Optional[int] = None
        self._operation_in_progress = False
        self._worker: Optional[_BulkOperationsWorker] = None

        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Preferred)
        self._load_config()
        self._setup_ui()
        self._apply_styling()
        self._apply_configured_dialog_size()
        self.setWindowTitle("Bulk Operations")
        self._restore_last_state()

    def _load_config(self) -> None:
        dialog_config = self.config.get("ui", {}).get("dialogs", {}).get("bulk_operations", {})
        self.dialog_width = int(dialog_config.get("width", 640))
        self.scroll_area_height = int(dialog_config.get("scroll_area_height", 160))
        self.bg_color = QColor(*dialog_config.get("background_color", [40, 40, 45]))
        self.text_color = QColor(*dialog_config.get("text_color", [200, 200, 200]))
        self.layout_margins = dialog_config.get("layout", {}).get("margins", [25, 25, 25, 25])
        spacing_config = dialog_config.get("spacing", {})
        self.section_spacing = int(spacing_config.get("section", 14))
        self.result_spacing = int(spacing_config.get("result", 8))
        self.bottom_button_top_padding = int(dialog_config.get("bottom_button_top_padding", 25))

        buttons_config = dialog_config.get("buttons", {})
        self.button_width = int(buttons_config.get("width", 120))
        self.button_height = int(buttons_config.get("height", 30))
        self.button_spacing = int(buttons_config.get("spacing", 10))
        self.add_button_icon_svg = str(
            buttons_config.get("add_button_icon_svg", "app/resources/icons/menu_plus.svg")
        )
        self.edit_button_icon_svg = str(
            buttons_config.get("edit_button_icon_svg", "app/resources/icons/pencil.svg")
        )
        self.remove_button_icon_svg = str(
            buttons_config.get("remove_button_icon_svg", "app/resources/icons/menu_trash.svg")
        )
        self.add_button_tooltip = str(buttons_config.get("add_button_tooltip", "Add operation"))
        self.edit_button_tooltip = str(buttons_config.get("edit_button_tooltip", "Edit selected operation"))
        self.remove_button_tooltip = str(
            buttons_config.get("remove_button_tooltip", "Remove selected operation")
        )
        self.clear_button_icon_svg = str(
            buttons_config.get("clear_button_icon_svg", "app/resources/icons/menu_reset.svg")
        )
        self.clear_button_tooltip = str(
            buttons_config.get("clear_button_tooltip", "Clear all operations")
        )
        self.save_button_icon_svg = str(
            buttons_config.get("save_button_icon_svg", "app/resources/icons/save_database.svg")
        )
        self.save_button_tooltip = str(
            buttons_config.get("save_button_tooltip", "Save operations as a named plan")
        )
        self.load_button_icon_svg = str(
            buttons_config.get("load_button_icon_svg", "app/resources/icons/folder_open.svg")
        )
        self.load_button_tooltip = str(
            buttons_config.get("load_button_tooltip", "Load or delete a saved plan")
        )
        self.toolbar_separator_width = int(buttons_config.get("toolbar_separator_width", 1))
        sep_m = buttons_config.get("toolbar_separator_margin", [6, 4, 6, 4])
        self.toolbar_separator_margin = (
            [int(sep_m[0]), int(sep_m[1]), int(sep_m[2]), int(sep_m[3])]
            if isinstance(sep_m, list) and len(sep_m) >= 4
            else [6, 4, 6, 4]
        )
        self.toolbar_icon_px = int(buttons_config.get("remove_button_icon_px", 18))

        labels_config = dialog_config.get("labels", {})
        self.label_font_family = resolve_font_family(labels_config.get("font_family", "Helvetica Neue"))
        self.label_font_size = int(scale_font_size(labels_config.get("font_size", 11)))
        self.label_text_color = QColor(*labels_config.get("text_color", [200, 200, 200]))
        self.label_note_font_size = int(scale_font_size(labels_config.get("note_font_size", 10)))
        tint_cfg = buttons_config.get(
            "remove_button_icon_tint_rgb",
            labels_config.get("text_color", [200, 200, 200]),
        )
        self.toolbar_icon_tint = (
            (int(tint_cfg[0]), int(tint_cfg[1]), int(tint_cfg[2]))
            if isinstance(tint_cfg, list) and len(tint_cfg) >= 3
            else (200, 200, 200)
        )

        inputs_config = dialog_config.get("inputs", {})
        self.input_bg_color = QColor(*inputs_config.get("background_color", [30, 30, 35]))
        self.input_border_color = QColor(*inputs_config.get("border_color", [60, 60, 65]))
        self.input_border_radius = inputs_config.get("border_radius", 3)

        list_cfg = dialog_config.get("operations_list", {})
        self.list_empty_text = str(list_cfg.get("empty_text", "No operations yet"))
        self.list_row_min_height = int(list_cfg.get("row_min_height", 34))
        self.list_spacing = int(list_cfg.get("spacing", 4))
        self.list_margins = list_cfg.get("margins", [8, 8, 8, 8])
        self.list_selected_bg = QColor(
            *list_cfg.get("selected_background_color", [70, 90, 130])
        )
        self.list_selected_radius = int(list_cfg.get("selected_border_radius", 4))
        self.list_row_padding = list_cfg.get("row_padding", [8, 4, 8, 4])

        help_config = dialog_config.get("help", {})
        self.help_enabled = bool(help_config.get("enabled", True))
        self.help_manual_anchor = str(help_config.get("manual_anchor", "bulk-operations"))
        self.help_tooltip = str(help_config.get("tooltip", "Open user manual"))
        self.help_button_size = int(help_config.get("button_size", 22))
        self.help_column_spacing = int(help_config.get("column_spacing", 8))
        self.help_top_offset = int(help_config.get("top_offset", 0))

    def _get_available_tags(self) -> List[str]:
        return self.controller.get_available_tags(self.database)

    def _setup_ui(self) -> None:
        main_layout = QVBoxLayout(self)
        main_layout.setSpacing(0)
        main_layout.setContentsMargins(
            self.layout_margins[0],
            self.layout_margins[1],
            self.layout_margins[2],
            self.layout_margins[3],
        )

        # Target Database — grid keeps name and path left-aligned in column 1.
        db_container = QWidget()
        db_grid = QGridLayout(db_container)
        db_grid.setContentsMargins(0, 0, 0, 0)
        db_grid.setHorizontalSpacing(8)
        db_grid.setVerticalSpacing(2)
        db_grid.setColumnStretch(1, 1)

        self._target_db_label = QLabel("Target Database:")
        self._target_db_label.setFont(QFont(self.label_font_family, self.label_font_size))
        db_grid.addWidget(self._target_db_label, 0, 0, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)

        db_name = "Clipboard"
        db_path = None
        if self.database:
            panel_model = self.controller.database_controller.get_panel_model()
            identifier = panel_model.find_database_by_model(self.database)
            if identifier and identifier != "clipboard":
                db_path = identifier
                db_name = Path(identifier).stem

        self.db_name_label = QLabel(f"<b>{db_name}</b>")
        self.db_name_label.setFont(QFont(self.label_font_family, self.label_font_size))
        self.db_name_label.setWordWrap(False)
        self.db_name_label.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        db_grid.addWidget(self.db_name_label, 0, 1, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)

        path_font = QFont(self.label_font_family, max(8, self.label_font_size - 2))
        path_h = QFontMetrics(path_font).lineSpacing()
        label_w_est = self._target_db_label.fontMetrics().horizontalAdvance("Target Database:")
        help_reserve = 0
        if self.help_enabled:
            help_reserve = max(16, self.help_button_size) + self.help_column_spacing
        if db_path:
            self._db_path_full = db_path
            self._db_name_full = db_name
            self.db_path_label = QLabel(
                truncate_path_for_display(
                    db_path,
                    max(
                        80,
                        self.dialog_width
                        - self.layout_margins[0]
                        - self.layout_margins[2]
                        - label_w_est
                        - help_reserve
                        - 16,
                    ),
                    path_font,
                )
            )
            self.db_path_label.setToolTip(db_path)
            self.db_path_label.setStyleSheet(
                f"color: rgb({self.text_color.red()}, {self.text_color.green()}, {self.text_color.blue()});"
            )
        else:
            self._db_path_full = None
            self._db_name_full = None
            self.db_path_label = QLabel("")
        self.db_path_label.setFont(path_font)
        self.db_path_label.setFixedHeight(path_h)
        self.db_path_label.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        db_grid.addWidget(self.db_path_label, 1, 1, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        self._db_header_container = db_container

        header_row = QHBoxLayout()
        header_row.setContentsMargins(0, 0, 0, 0)
        header_row.setSpacing(self.help_column_spacing if self.help_enabled else 0)
        header_row.addWidget(db_container, 1)
        if self.help_enabled:
            header_row.addWidget(self._build_help_button(), 0, Qt.AlignmentFlag.AlignTop)
        main_layout.addLayout(header_row)
        main_layout.addSpacing(self.section_spacing)

        dialog_config = self.config.get("ui", {}).get("dialogs", {}).get("bulk_operations", {})
        groups_config = dialog_config.get("groups", {})
        # Tighter content margins for compact groups
        content_margins = groups_config.get("content_margins", [12, 14, 12, 12])

        games_group = QGroupBox("Target Games")
        games_layout = QHBoxLayout()
        games_layout.setContentsMargins(
            content_margins[0], content_margins[1], content_margins[2], content_margins[3]
        )
        games_layout.setSpacing(18)
        self.all_games_radio = QRadioButton("All games")
        self.selected_games_radio = QRadioButton("Selected games")
        group = QButtonGroup(self)
        group.addButton(self.all_games_radio)
        group.addButton(self.selected_games_radio)
        if self.selected_game_indices:
            self.selected_games_radio.setChecked(True)
        else:
            self.all_games_radio.setChecked(True)
        games_layout.addWidget(self.all_games_radio)
        games_layout.addWidget(self.selected_games_radio)
        games_layout.addStretch()
        games_group.setLayout(games_layout)
        main_layout.addWidget(games_group)
        main_layout.addSpacing(self.section_spacing)

        operations_group = QGroupBox("Operations")
        operations_layout = QVBoxLayout()
        operations_layout.setContentsMargins(
            content_margins[0], content_margins[1], content_margins[2], content_margins[3]
        )
        operations_layout.setSpacing(10)

        self.operations_scroll = QScrollArea()
        self.operations_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.operations_scroll.setFixedHeight(self.scroll_area_height)
        self.operations_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.operations_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.operations_scroll.setWidgetResizable(True)

        self._list_widget = QWidget()
        self._list_layout = QVBoxLayout(self._list_widget)
        self._list_layout.setContentsMargins(
            int(self.list_margins[0]),
            int(self.list_margins[1]),
            int(self.list_margins[2]),
            int(self.list_margins[3]),
        )
        self._list_layout.setSpacing(self.list_spacing)
        self._list_layout.setAlignment(Qt.AlignmentFlag.AlignTop)
        self._empty_label = QLabel(self.list_empty_text)
        self._empty_label.setFont(QFont(self.label_font_family, self.label_font_size))
        self._list_layout.addWidget(self._empty_label)
        self._list_layout.addStretch(1)
        self.operations_scroll.setWidget(self._list_widget)
        operations_layout.addWidget(self.operations_scroll)

        toolbar = QHBoxLayout()
        toolbar.setContentsMargins(0, 0, 0, 0)
        toolbar.setSpacing(8)
        self.add_operation_button = QPushButton()
        self.add_operation_button.setObjectName("operations_toolbar_add")
        self.add_operation_button.setToolTip(self.add_button_tooltip)
        self.add_operation_button.setAccessibleName("Add operation")
        self.add_operation_button.clicked.connect(self._on_add_clicked)

        self.edit_operation_button = QPushButton()
        self.edit_operation_button.setObjectName("operations_toolbar_edit")
        self.edit_operation_button.setToolTip(self.edit_button_tooltip)
        self.edit_operation_button.setAccessibleName("Edit selected operation")
        self.edit_operation_button.clicked.connect(self._on_edit_selected_clicked)

        self.remove_operation_button = QPushButton()
        self.remove_operation_button.setObjectName("operations_toolbar_remove")
        self.remove_operation_button.setToolTip(self.remove_button_tooltip)
        self.remove_operation_button.setAccessibleName("Remove selected operation")
        self.remove_operation_button.clicked.connect(self._on_remove_selected_clicked)

        self.clear_operations_button = QPushButton()
        self.clear_operations_button.setObjectName("operations_toolbar_clear")
        self.clear_operations_button.setToolTip(self.clear_button_tooltip)
        self.clear_operations_button.setAccessibleName("Clear all operations")
        self.clear_operations_button.clicked.connect(self._on_clear_all_clicked)

        self.save_plan_button = QPushButton()
        self.save_plan_button.setObjectName("operations_toolbar_save")
        self.save_plan_button.setToolTip(self.save_button_tooltip)
        self.save_plan_button.setAccessibleName("Save operations plan")
        self.save_plan_button.clicked.connect(self._on_save_plan_clicked)

        self.load_plan_button = QPushButton()
        self.load_plan_button.setObjectName("operations_toolbar_load")
        self.load_plan_button.setToolTip(self.load_button_tooltip)
        self.load_plan_button.setAccessibleName("Load operations plan")
        self.load_plan_button.clicked.connect(self._on_load_plan_clicked)

        for btn in (
            self.add_operation_button,
            self.edit_operation_button,
            self.remove_operation_button,
            self.clear_operations_button,
            self.save_plan_button,
            self.load_plan_button,
        ):
            btn.setAutoDefault(False)
            btn.setDefault(False)

        toolbar.addWidget(self.add_operation_button)
        toolbar.addWidget(self.edit_operation_button)
        toolbar.addWidget(self.remove_operation_button)

        self._toolbar_separator = self._make_toolbar_separator("operations_toolbar_separator")
        m = self.toolbar_separator_margin
        toolbar.addSpacing(max(0, m[0]))
        toolbar.addWidget(self._toolbar_separator)
        toolbar.addSpacing(max(0, m[2]))

        toolbar.addWidget(self.clear_operations_button)
        toolbar.addStretch(1)

        self._toolbar_plans_separator = self._make_toolbar_separator(
            "operations_toolbar_plans_separator"
        )
        toolbar.addSpacing(max(0, m[0]))
        toolbar.addWidget(self._toolbar_plans_separator)
        toolbar.addSpacing(max(0, m[2]))
        toolbar.addWidget(self.save_plan_button)
        toolbar.addWidget(self.load_plan_button)
        operations_layout.addLayout(toolbar)
        operations_group.setLayout(operations_layout)
        main_layout.addWidget(operations_group)
        main_layout.addSpacing(self.section_spacing)

        smart_group = QGroupBox("Smart Update")
        smart_layout = QVBoxLayout()
        smart_layout.setContentsMargins(
            content_margins[0], content_margins[1], content_margins[2], content_margins[3]
        )
        smart_layout.setSpacing(self.result_spacing)
        self.update_result_check = QCheckBox("Update Result based on last move evaluation")
        self.update_eco_check = QCheckBox("Update ECO code with played opening ECO")
        smart_layout.addWidget(self.update_result_check)
        smart_layout.addWidget(self.update_eco_check)
        smart_group.setLayout(smart_layout)
        main_layout.addWidget(smart_group)

        buttons = QHBoxLayout()
        buttons.setSpacing(self.button_spacing)
        buttons.addStretch()
        self.cancel_button = QPushButton("Cancel")
        self.apply_button = QPushButton("Apply")
        for btn in (self.cancel_button, self.apply_button):
            btn.setAutoDefault(False)
            btn.setDefault(False)
        self.cancel_button.clicked.connect(self._on_cancel_clicked)
        self.apply_button.clicked.connect(self._on_apply_clicked)
        buttons.addWidget(self.cancel_button)
        buttons.addWidget(self.apply_button)
        main_layout.addSpacing(self.bottom_button_top_padding)
        main_layout.addLayout(buttons)

        self._available_tags = self._get_available_tags()
        # Overlays are built on first use. Constructing them during dialog setup
        # parents large widget trees (combos, cards) onto the QDialog before show,
        # which on Windows can force an early native window and title-bar flash.
        self._editor: Optional[_OperationEditorOverlay] = None
        self._progress_overlay: Optional[_ProgressOverlay] = None
        self.controller.progress_updated.connect(self._on_progress_updated)

    def _ensure_editor(self) -> _OperationEditorOverlay:
        if self._editor is None:
            self._editor = _OperationEditorOverlay(
                self.config,
                self._available_tags,
                self.controller.get_add_tag_options(),
                self.controller.get_removable_tags(self.database),
                self,
            )
            self._editor.saved.connect(self._on_editor_saved)
        return self._editor

    def _ensure_progress_overlay(self) -> _ProgressOverlay:
        if self._progress_overlay is None:
            self._progress_overlay = _ProgressOverlay(self.config, self)
            self._progress_overlay.cancel_requested.connect(self._on_progress_cancel_requested)
            self._progress_overlay.accept_requested.connect(self._on_progress_accepted)
            self._progress_overlay.dismiss_requested.connect(self._on_progress_dismissed)
        return self._progress_overlay

    def _make_toolbar_separator(self, object_name: str) -> QFrame:
        sep = QFrame()
        sep.setObjectName(object_name)
        sep.setFrameShape(QFrame.Shape.VLine)
        sep.setFrameShadow(QFrame.Shadow.Plain)
        sep.setLineWidth(1)
        sep.setFixedWidth(max(1, self.toolbar_separator_width))
        sep.setContentsMargins(0, 0, 0, 0)
        return sep

    def _rebuild_operations_list(self) -> None:
        previous_selection = self._selected_operation_index
        while self._list_layout.count():
            item = self._list_layout.takeAt(0)
            w = item.widget()
            if w is not None:
                # Detach immediately — deleteLater alone leaves the old empty
                # label painted under restored rows until the event loop runs.
                w.hide()
                w.setParent(None)
                w.deleteLater()
        self._row_widgets = []
        self._empty_label = None

        label_style = (
            f"QLabel {{ color: rgb({self.label_text_color.red()}, {self.label_text_color.green()}, {self.label_text_color.blue()}); "
            f"font-family: {self.label_font_family}; font-size: {self.label_font_size}pt; background: transparent; }}"
        )

        if not self._pending_operations:
            self._selected_operation_index = None
            self._empty_label = QLabel(self.list_empty_text)
            self._empty_label.setFont(QFont(self.label_font_family, self.label_font_size))
            self._empty_label.setStyleSheet(label_style)
            self._list_layout.addWidget(self._empty_label)
            self._list_layout.addStretch(1)
            self._update_toolbar_enabled()
            return

        pad = self.list_row_padding
        for index, operation in enumerate(self._pending_operations):
            row = _OperationListRow(index)
            row.setMinimumHeight(self.list_row_min_height)
            row_layout = QHBoxLayout(row)
            row_layout.setContentsMargins(int(pad[0]), int(pad[1]), int(pad[2]), int(pad[3]))
            row_layout.setSpacing(0)

            summary = operation.summary()
            summary_label = QLabel(summary)
            summary_label.setObjectName("operations_summary_label")
            summary_label.setProperty("full_summary", summary)
            summary_label.setToolTip(summary)
            summary_label.setWordWrap(False)
            summary_label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
            summary_label.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
            summary_label.setStyleSheet(label_style)
            row_layout.addWidget(summary_label, 1)

            row.selected.connect(self._on_operation_selected)
            row.activated.connect(self._on_edit_clicked)
            self._list_layout.addWidget(row)
            self._row_widgets.append(row)

        self._list_layout.addStretch(1)

        if previous_selection is not None and 0 <= previous_selection < len(self._pending_operations):
            self._selected_operation_index = previous_selection
        elif self._pending_operations:
            self._selected_operation_index = len(self._pending_operations) - 1
        else:
            self._selected_operation_index = None

        self._apply_row_selection_styles()
        self._update_summary_elision()
        self._update_toolbar_enabled()

    def _apply_row_selection_styles(self) -> None:
        sel = self._selected_operation_index
        for index, row in enumerate(self._row_widgets):
            if index == sel:
                row.setStyleSheet(
                    f"QFrame#operations_list_row {{"
                    f" background-color: rgb({self.list_selected_bg.red()}, {self.list_selected_bg.green()}, {self.list_selected_bg.blue()});"
                    f" border-radius: {self.list_selected_radius}px; }}"
                )
            else:
                row.setStyleSheet("QFrame#operations_list_row { background-color: transparent; }")

    def _update_toolbar_enabled(self) -> None:
        busy = self._operation_in_progress
        has_selection = (
            self._selected_operation_index is not None
            and 0 <= int(self._selected_operation_index) < len(self._pending_operations)
        )
        self.add_operation_button.setEnabled(not busy)
        self.edit_operation_button.setEnabled(not busy and has_selection)
        self.remove_operation_button.setEnabled(not busy and has_selection)
        self.clear_operations_button.setEnabled(
            not busy and bool(self._pending_operations)
        )
        self.save_plan_button.setEnabled(not busy and bool(self._pending_operations))
        self.load_plan_button.setEnabled(not busy)

    def _update_summary_elision(self) -> None:
        viewport_w = self.operations_scroll.viewport().width()
        if viewport_w <= 80:
            return
        elide_w = max(40, viewport_w - 24)
        for label in self._list_widget.findChildren(QLabel, "operations_summary_label"):
            full = label.property("full_summary")
            if full:
                label.setText(truncate_text_middle(str(full), elide_w, label.font()))

    def _on_operation_selected(self, index: int) -> None:
        if index < 0 or index >= len(self._pending_operations):
            return
        self._selected_operation_index = index
        self._apply_row_selection_styles()
        self._update_toolbar_enabled()

    def _on_add_clicked(self) -> None:
        self._ensure_editor().open_for_add()

    def _on_edit_selected_clicked(self) -> None:
        if self._selected_operation_index is not None:
            self._on_edit_clicked(int(self._selected_operation_index))

    def _on_remove_selected_clicked(self) -> None:
        if self._selected_operation_index is not None:
            self._on_remove_clicked(int(self._selected_operation_index))

    def _on_edit_clicked(self, index: int) -> None:
        if 0 <= index < len(self._pending_operations):
            self._selected_operation_index = index
            self._apply_row_selection_styles()
            self._update_toolbar_enabled()
            self._ensure_editor().open_for_edit(index, self._pending_operations[index])

    def _on_remove_clicked(self, index: int) -> None:
        if 0 <= index < len(self._pending_operations):
            del self._pending_operations[index]
            if not self._pending_operations:
                self._selected_operation_index = None
            elif index >= len(self._pending_operations):
                self._selected_operation_index = len(self._pending_operations) - 1
            else:
                self._selected_operation_index = index
            self._rebuild_operations_list()
            self._apply_configured_dialog_size()

    def _on_clear_all_clicked(self) -> None:
        """Clear the operations list only (Smart Update / scope unchanged)."""
        if not self._pending_operations or self._operation_in_progress:
            return
        self._pending_operations.clear()
        self._selected_operation_index = None
        self._rebuild_operations_list()
        self._update_toolbar_enabled()
        self._apply_configured_dialog_size()

    def _on_save_plan_clicked(self) -> None:
        """Prompt for a name and store the current operations list in user settings."""
        if self._operation_in_progress or not self._pending_operations:
            return
        from app.services.user_settings_service import UserSettingsService
        from app.views.dialogs.confirmation_dialog import ConfirmationDialog
        from app.views.dialogs.input_dialog import InputDialog
        from app.views.dialogs.message_dialog import MessageDialog

        name, ok = InputDialog.get_text(
            self.config,
            "Save Plan",
            "Plan name:",
            "",
            self,
        )
        if not ok:
            return
        name = normalize_plan_name(name)
        if not name:
            MessageDialog.show_warning(self.config, "Save Plan", "Please enter a plan name.", self)
            return

        settings = UserSettingsService.get_instance()
        plans = settings.get_bulk_operation_plans()
        if name in plans:
            if not ConfirmationDialog.show_confirmation(
                self.config,
                "Overwrite Plan",
                f'A plan named "{name}" already exists. Overwrite it?',
                self,
            ):
                return

        plans[name] = plan_operations_to_dicts(self._pending_operations)
        settings.update_bulk_operation_plans(plans)

    def _on_load_plan_clicked(self) -> None:
        """Show a menu of saved plans (load) and a Delete plan… submenu."""
        if self._operation_in_progress:
            return
        from app.services.user_settings_service import UserSettingsService
        from app.views.style.menu_bar import apply_menu_styling

        settings = UserSettingsService.get_instance()
        plans = settings.get_bulk_operation_plans()
        names = sorted(plans.keys(), key=lambda n: n.casefold())

        menu = QMenu(self)
        apply_menu_styling(menu, self.config)

        if not names:
            empty = menu.addAction("No saved plans")
            empty.setEnabled(False)
        else:
            for name in names:
                action = menu.addAction(name)
                action.triggered.connect(
                    lambda _checked=False, n=name: self._load_named_plan(n)
                )
            menu.addSeparator()
            delete_menu = menu.addMenu("Delete plan…")
            apply_menu_styling(delete_menu, self.config)
            for name in names:
                delete_action = delete_menu.addAction(name)
                delete_action.triggered.connect(
                    lambda _checked=False, n=name: self._delete_named_plan(n)
                )

        button_pos = self.load_plan_button.mapToGlobal(
            self.load_plan_button.rect().bottomLeft()
        )
        menu.exec(button_pos)

    def _load_named_plan(self, name: str) -> None:
        """Replace the operations list with a saved plan (confirm if non-empty)."""
        if self._operation_in_progress:
            return
        from app.services.user_settings_service import UserSettingsService
        from app.views.dialogs.confirmation_dialog import ConfirmationDialog
        from app.views.dialogs.message_dialog import MessageDialog

        plans = UserSettingsService.get_instance().get_bulk_operation_plans()
        raw = plans.get(name)
        if raw is None:
            MessageDialog.show_warning(
                self.config, "Load Plan", f'Plan "{name}" was not found.', self
            )
            return
        operations, error = plan_operations_from_dicts(raw)
        if error:
            MessageDialog.show_warning(self.config, "Load Plan", error, self)
            return

        if self._pending_operations:
            if not ConfirmationDialog.show_confirmation(
                self.config,
                "Load Plan",
                f'Replace the current operations list with "{name}"?',
                self,
            ):
                return

        self._pending_operations = list(operations)
        self._selected_operation_index = (
            len(self._pending_operations) - 1 if self._pending_operations else None
        )
        self._rebuild_operations_list()
        self._update_toolbar_enabled()
        self._apply_configured_dialog_size()

    def _delete_named_plan(self, name: str) -> None:
        """Confirm and remove a named plan from in-memory user settings."""
        from app.services.user_settings_service import UserSettingsService
        from app.views.dialogs.confirmation_dialog import ConfirmationDialog

        if not ConfirmationDialog.show_confirmation(
            self.config,
            "Delete Plan",
            f'Delete saved plan "{name}"?',
            self,
        ):
            return
        settings = UserSettingsService.get_instance()
        plans = settings.get_bulk_operation_plans()
        if name not in plans:
            return
        del plans[name]
        settings.update_bulk_operation_plans(plans)

    def _remember_current_state(self) -> None:
        """Persist plan + Smart Update + game scope for the next dialog open."""
        BulkOperationsDialog._last_state = BulkOperationsDialog._RememberedState(
            operations=tuple(self._pending_operations),
            update_result=bool(self.update_result_check.isChecked()),
            update_eco=bool(self.update_eco_check.isChecked()),
            selected_games_scope=bool(self.selected_games_radio.isChecked()),
        )

    def _restore_last_state(self) -> None:
        """Restore remembered settings (Search-dialog style in-memory recall)."""
        state = BulkOperationsDialog._last_state
        if state is None:
            return
        self._pending_operations = list(state.operations)
        self._selected_operation_index = (
            len(self._pending_operations) - 1 if self._pending_operations else None
        )
        self.update_result_check.setChecked(state.update_result)
        self.update_eco_check.setChecked(state.update_eco)
        if state.selected_games_scope and self.selected_game_indices:
            self.selected_games_radio.setChecked(True)
        elif state.selected_games_scope and not self.selected_game_indices:
            # No current selection available — keep All games.
            self.all_games_radio.setChecked(True)
        else:
            self.all_games_radio.setChecked(True)
        self._rebuild_operations_list()
        self._update_toolbar_enabled()
        self._apply_configured_dialog_size()

    def done(self, result: int) -> None:  # noqa: N802
        self._remember_current_state()
        super().done(result)

    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802
        # Ignore window-close while Apply is running so nested processEvents
        # cannot tear down the dialog mid-pass.
        if self._operation_in_progress:
            event.ignore()
            return
        super().closeEvent(event)

    def _on_progress_accepted(self) -> None:
        """Success Close: clear busy flag, remember plan, then close."""
        self._operation_in_progress = False
        self._remember_current_state()
        self.accept()

    def _on_editor_saved(self, payload: object) -> None:
        edit_index, operation = payload  # type: ignore[misc]
        if edit_index is None:
            self._pending_operations.append(operation)
            self._selected_operation_index = len(self._pending_operations) - 1
        elif 0 <= int(edit_index) < len(self._pending_operations):
            self._pending_operations[int(edit_index)] = operation
            self._selected_operation_index = int(edit_index)
        self._rebuild_operations_list()
        self._apply_configured_dialog_size()

    def _apply_configured_dialog_size(self) -> None:
        self.setFixedWidth(int(self.dialog_width))
        lay = self.layout()
        if lay is None:
            return
        h = lay.sizeHint().height()
        if h > 0:
            self.setFixedHeight(h)

    def _apply_styling(self) -> None:
        from app.views.style import StyleManager

        palette = self.palette()
        palette.setColor(self.backgroundRole(), self.bg_color)
        self.setPalette(palette)
        self.setAutoFillBackground(True)

        dialog_config = self.config.get("ui", {}).get("dialogs", {}).get("bulk_operations", {})
        bg = dialog_config.get("background_color", [40, 40, 45])
        border = dialog_config.get("border_color", [60, 60, 65])

        StyleManager.style_buttons(
            [self.apply_button, self.cancel_button],
            self.config,
            bg,
            border,
            min_width=self.button_width,
            min_height=self.button_height,
        )

        toolbar_buttons = [
            self.add_operation_button,
            self.edit_operation_button,
            self.remove_operation_button,
            self.clear_operations_button,
            self.save_plan_button,
            self.load_plan_button,
        ]
        StyleManager.style_buttons(
            toolbar_buttons,
            self.config,
            bg,
            border,
            min_width=None,
            min_height=self.button_height,
        )
        self.add_operation_button.setIcon(
            themed_icon_from_svg(self.add_button_icon_svg, self.toolbar_icon_tint)
        )
        self.edit_operation_button.setIcon(
            themed_icon_from_svg(self.edit_button_icon_svg, self.toolbar_icon_tint)
        )
        self.remove_operation_button.setIcon(
            themed_icon_from_svg(self.remove_button_icon_svg, self.toolbar_icon_tint)
        )
        self.clear_operations_button.setIcon(
            themed_icon_from_svg(self.clear_button_icon_svg, self.toolbar_icon_tint)
        )
        self.save_plan_button.setIcon(
            themed_icon_from_svg(self.save_button_icon_svg, self.toolbar_icon_tint)
        )
        self.load_plan_button.setIcon(
            themed_icon_from_svg(self.load_button_icon_svg, self.toolbar_icon_tint)
        )
        for btn in toolbar_buttons:
            btn.setText("")
            btn.setIconSize(QSize(self.toolbar_icon_px, self.toolbar_icon_px))
            btn.setFixedSize(self.button_height, self.button_height)
        sep_h = max(8, self.button_height - self.toolbar_separator_margin[1] - self.toolbar_separator_margin[3])
        for sep in (self._toolbar_separator, self._toolbar_plans_separator):
            sep.setFixedHeight(sep_h)
            sep.setStyleSheet(
                f"QFrame#{sep.objectName()} {{"
                f"  background-color: rgb({border[0]}, {border[1]}, {border[2]});"
                "  border: 0px; padding: 0px; margin: 0px;"
                "}"
            )
        self._update_toolbar_enabled()

        input_bg = [self.input_bg_color.red(), self.input_bg_color.green(), self.input_bg_color.blue()]
        input_border = [
            self.input_border_color.red(),
            self.input_border_color.green(),
            self.input_border_color.blue(),
        ]
        StyleManager.style_scroll_area(
            self.operations_scroll,
            self.config,
            input_bg,
            input_border,
            self.input_border_radius,
        )

        groups_config = dialog_config.get("groups", {})
        group_boxes = list(self.findChildren(QGroupBox))
        if group_boxes:
            StyleManager.style_group_boxes(
                group_boxes,
                self.config,
                border_color=groups_config.get("border_color", border),
                border_width=groups_config.get("border_width", 1),
                border_radius=groups_config.get("border_radius", 5),
                bg_color=groups_config.get("background_color"),
                margin_top=groups_config.get("margin_top", 8),
                padding_top=groups_config.get("padding_top", 4),
                title_font_family=resolve_font_family(groups_config.get("title_font_family")),
                title_font_size=scale_font_size(groups_config.get("title_font_size", 11)),
                title_color=groups_config.get("title_color"),
                title_left=groups_config.get("title_left", 10),
                title_padding=groups_config.get("title_padding", [0, 5]),
                content_margins=groups_config.get("content_margins", [12, 14, 12, 12]),
            )

        label_style = (
            f"QLabel {{ color: rgb({self.label_text_color.red()}, {self.label_text_color.green()}, {self.label_text_color.blue()}); "
            f"font-family: {self.label_font_family}; font-size: {self.label_font_size}pt; background: transparent; }}"
        )
        overlay_roots = tuple(
            root for root in (self._editor, self._progress_overlay) if root is not None
        )
        for label in self.findChildren(QLabel):
            if any(root is label or root.isAncestorOf(label) for root in overlay_roots):
                continue
            label.setStyleSheet(label_style)

        radios = [
            r
            for r in self.findChildren(QRadioButton)
            if not any(root is r or root.isAncestorOf(r) for root in overlay_roots)
        ]
        if radios:
            StyleManager.style_radio_buttons(radios, self.config)

        checkmark = get_app_resource_path("app/resources/icons/checkmark.svg")
        dialog_checks = [
            c
            for c in self.findChildren(QCheckBox)
            if not any(root is c or root.isAncestorOf(c) for root in overlay_roots)
        ]
        StyleManager.style_checkboxes(
            dialog_checks,
            self.config,
            [
                self.label_text_color.red(),
                self.label_text_color.green(),
                self.label_text_color.blue(),
            ],
            self.label_font_family,
            self.label_font_size,
            input_bg,
            input_border,
            checkmark,
        )

    def _build_help_button(self) -> QToolButton:
        """Themed manual help button for the dialog header."""
        btn_size = max(16, self.help_button_size)
        icon_size = max(12, btn_size - 6)
        tint = (
            self.label_text_color.red(),
            self.label_text_color.green(),
            self.label_text_color.blue(),
        )
        self.help_button = QToolButton()
        self.help_button.setToolTip(self.help_tooltip)
        self.help_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.help_button.setAutoRaise(True)
        self.help_button.setFixedSize(btn_size, btn_size)
        self.help_button.setIconSize(QSize(icon_size, icon_size))
        self.help_button.setAccessibleName(self.help_tooltip)
        self.help_button.setIcon(themed_icon_from_svg(SVG_MENU_INFO, tint))
        self.help_button.setStyleSheet(
            f"QToolButton {{"
            f"background: transparent; border: none; padding: 0px;"
            f"margin-top: {self.help_top_offset}px;"
            f"}}"
        )
        self.help_button.clicked.connect(self._on_help_clicked)
        return self.help_button

    def _on_help_clicked(self) -> None:
        open_user_manual(
            anchor=self.help_manual_anchor,
            context="bulk_operations.help",
        )

    def showEvent(self, event: QShowEvent) -> None:
        super().showEvent(event)
        self._update_path_label_truncation()
        self._apply_configured_dialog_size()

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        self._update_path_label_truncation()
        self._update_summary_elision()
        if self._editor is not None and self._editor.isVisible():
            self._editor.setGeometry(self.rect())
        if self._progress_overlay is not None and self._progress_overlay.isVisible():
            self._progress_overlay.setGeometry(self.rect())

    def _update_path_label_truncation(self) -> None:
        if getattr(self, "_db_name_full", None) and hasattr(self, "db_name_label"):
            container = getattr(self, "_db_header_container", None)
            if container is not None:
                name_w = max(
                    40,
                    container.width() - self._target_db_label.sizeHint().width() - 8,
                )
                self.db_name_label.setMaximumWidth(name_w)
                name_font = QFont(self.db_name_label.font())
                name_font.setBold(True)
                self.db_name_label.setText(
                    f"<b>{truncate_text_middle(self._db_name_full, name_w, name_font)}</b>"
                )
                self.db_name_label.setToolTip(self._db_name_full)
        if getattr(self, "_db_path_full", None) and getattr(self, "db_path_label", None):
            self.db_path_label.setText(
                truncate_path_for_display(
                    self._db_path_full,
                    max(80, self.db_path_label.width()),
                    self.db_path_label.font(),
                )
            )

    def _on_progress_updated(
        self,
        percent: int,
        message: str,
        games_processed: int,
        games_updated: int,
        games_failed: int,
        games_skipped: int,
        step_label: str,
    ) -> None:
        if self._progress_overlay is None:
            return
        self._progress_overlay.set_step(step_label)
        # Keep the title in sync with work (handoff / wrap-up / per-game status).
        if message in ("Finishing…", "Preparing next step…"):
            self._progress_overlay.set_status(message)
        elif message.startswith("Step "):
            self._progress_overlay.set_status("Running operations…")
        elif message:
            self._progress_overlay.set_status(message)
        self._progress_overlay.set_live_stats(
            games_processed,
            games_updated,
            games_failed,
            games_skipped,
        )
        # Do not processEvents here — the worker/QThread keeps the UI loop free.

    def _on_progress_cancel_requested(self) -> None:
        if self._operation_in_progress:
            self.controller.cancel_operation()

    def _on_progress_dismissed(self) -> None:
        self._operation_in_progress = False
        self._set_controls_enabled(True)
        self.apply_button.setEnabled(True)
        self.cancel_button.setText("Cancel")

    def _on_cancel_clicked(self) -> None:
        if self._operation_in_progress:
            self.controller.cancel_operation()
            if self._progress_overlay is not None:
                self._progress_overlay.set_status("Cancelling…")
            return
        self.reject()

    def _on_apply_clicked(self) -> None:
        if not self.database:
            from app.views.dialogs.message_dialog import MessageDialog
            MessageDialog.show_warning(self.config, "Error", "No database selected", self)
            return
        if self._operation_in_progress:
            return

        has_result = self.update_result_check.isChecked()
        has_eco = self.update_eco_check.isChecked()
        if not self._pending_operations and not has_result and not has_eco:
            from app.views.dialogs.message_dialog import MessageDialog
            MessageDialog.show_warning(
                self.config,
                "Error",
                "Please add at least one operation, or enable Smart Update",
                self,
            )
            return

        from app.views.dialogs.confirmation_dialog import ConfirmationDialog

        plan_issues = validate_bulk_operation_plan(
            list(self._pending_operations),
            has_result,
            has_eco,
        )
        if plan_issues and not ConfirmationDialog.show_confirmation(
            self.config,
            "Conflicting operations",
            format_bulk_plan_issues(plan_issues),
            self,
        ):
            return

        self._set_controls_enabled(False)
        self._operation_in_progress = True
        self.apply_button.setEnabled(False)
        self._ensure_progress_overlay().open_running()
        # Let the overlay paint before starting the worker thread.
        QTimer.singleShot(0, lambda: self._run_operations(has_result, has_eco))

    def _run_operations(self, has_result: bool, has_eco: bool) -> None:
        if self._worker is not None and self._worker.isRunning():
            return
        # Load opening book on the UI thread before the worker (and before any
        # ProcessPool teardown) so Smart Update ECO does not stall after the plan.
        if has_eco:
            try:
                if self._progress_overlay is not None:
                    self._progress_overlay.set_status("Loading opening book…")
                self.controller.ensure_opening_service()
            except Exception as exc:
                self._on_worker_failed(f"Failed to load opening book: {exc}")
                return
            if self._progress_overlay is not None:
                self._progress_overlay.set_status("Running operations…")
        game_indices = None
        if self.selected_games_radio.isChecked():
            game_indices = self.selected_game_indices if self.selected_game_indices else None
        worker = _BulkOperationsWorker(
            self.controller,
            self.database,
            list(self._pending_operations),
            has_result,
            has_eco,
            game_indices,
            self,
        )
        worker.finished_with_result.connect(self._finish_operations)
        worker.failed_with_error.connect(self._on_worker_failed)
        worker.finished.connect(worker.deleteLater)
        self._worker = worker
        worker.start()

    def _on_worker_failed(self, message: str) -> None:
        from app.views.dialogs.message_dialog import MessageDialog
        if self._progress_overlay is not None:
            self._progress_overlay.set_status("Updating database…")
        # Apply any mutations already computed before the failure.
        applied = self.controller.apply_pending_model_updates(self.database)
        if applied > 0 and self.database is not None:
            self.controller.database_controller.mark_database_unsaved(self.database)
        MessageDialog.show_critical(
            self.config,
            "Error",
            f"An error occurred: {message}",
            self,
        )
        self._operation_in_progress = False
        self._ensure_progress_overlay().show_failed(message)
        self._worker = None

    def _finish_operations(self, result) -> None:
        self._worker = None
        if self._progress_overlay is not None:
            self._progress_overlay.set_status("Updating database…")
        # UI-thread model apply (never from the worker — avoids BlockingQueued deadlocks).
        applied = self.controller.apply_pending_model_updates(self.database)

        if not result.success:
            self._operation_in_progress = False
            message = result.error_message or "Operation failed"
            if applied > 0 and self.database is not None:
                self.controller.database_controller.mark_database_unsaved(self.database)
            if message == "Cancelled":
                self._ensure_progress_overlay().show_cancelled()
            else:
                self._ensure_progress_overlay().show_failed(message)
            return

        if (result.games_updated > 0 or applied > 0) and self.database is not None:
            game_indices = None
            if self.selected_games_radio.isChecked():
                game_indices = self.selected_game_indices if self.selected_game_indices else None
            self.controller._refresh_active_game_if_updated(self.database, game_indices)
            self.controller.database_controller.mark_database_unsaved(self.database)

        self._ensure_progress_overlay().show_complete(result)

    def _set_controls_enabled(self, enabled: bool) -> None:
        self.all_games_radio.setEnabled(enabled)
        self.selected_games_radio.setEnabled(enabled)
        self.update_result_check.setEnabled(enabled)
        self.update_eco_check.setEnabled(enabled)
        self.apply_button.setEnabled(enabled)
        self.cancel_button.setEnabled(True)
        has_selection = (
            self._selected_operation_index is not None
            and 0 <= int(self._selected_operation_index) < len(self._pending_operations)
        )
        self.add_operation_button.setEnabled(enabled)
        self.edit_operation_button.setEnabled(enabled and has_selection)
        self.remove_operation_button.setEnabled(enabled and has_selection)
        self.clear_operations_button.setEnabled(
            enabled and bool(self._pending_operations)
        )
        self.operations_scroll.setEnabled(enabled)
