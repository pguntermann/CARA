"""Operation editor overlay for the bulk operations dialog."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from PyQt6.QtCore import Qt, QPoint, QTimer, pyqtSignal
from PyQt6.QtGui import QAction, QColor, QIcon, QPainter
from PyQt6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from app.controllers.regex_editor_controller import RegexEditorController
from app.controllers.bulk_operations_controller import (
    MODE_ADD_TAG,
    MODE_CLEAN,
    MODE_COPY,
    MODE_FIND_REPLACE,
    MODE_LABELS,
    MODE_OVERWRITE,
    MODE_REMOVE_TAGS,
    BulkOperation,
    sanitize_tag_name,
    validate_bulk_operation,
)
from app.utils.bulk_regex_presets import (
    CUSTOM_PRESET_ID,
    find_preset_by_id,
    load_bulk_regex_presets,
    match_preset_id,
)
from app.utils.font_utils import resolve_font_family, scale_font_size
from app.utils.path_resolver import get_app_resource_path
from app.utils.themed_icon import SVG_REGEX, themed_icon_from_svg
from app.views.dialogs.bulk_operations_chip_picker import _PgnTagsChipPickerPopup
from app.views.dialogs.regex_editor_dialog import edit_regex
from app.views.style.line_edit import generate_line_edit_stylesheet
from app.views.widgets.regex_syntax import RegexPatternLine, regex_token_colors
from app.views.delegates.combobox_separator_delegate import (
    apply_combobox_separator_delegate,
)


class _OperationEditorOverlay(QWidget):
    """Dimmed overlay with a spacious form for one operation."""

    saved = pyqtSignal(object)  # BulkOperation
    cancelled = pyqtSignal()

    def __init__(
        self,
        config: Dict[str, Any],
        available_tags: List[str],
        add_tag_options: List[str],
        removable_tags: List[str],
        parent: QWidget,
    ) -> None:
        super().__init__(parent)
        # Hidden before any child widgets exist — parent may already be visible (lazy create).
        self.setVisible(False)
        self.config = config
        self.available_tags = list(available_tags or [])
        self.add_tag_options = list(add_tag_options or [])
        self.removable_tags = list(removable_tags or [])
        self._selected_tags: List[str] = []
        self._tags_popup: Optional[_PgnTagsChipPickerPopup] = None
        self._edit_index: Optional[int] = None
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self._load_config()
        self._setup_ui()
        self._apply_styling()

    def _load_config(self) -> None:
        dialog_config = self.config.get("ui", {}).get("dialogs", {}).get("bulk_operations", {})
        overlay_cfg = dialog_config.get("overlay", {})
        self.overlay_dim = overlay_cfg.get("dim_color", [0, 0, 0, 150])
        self.card_bg = QColor(*overlay_cfg.get("card_background_color", dialog_config.get("background_color", [40, 40, 45])))
        self.card_border = QColor(*overlay_cfg.get("card_border_color", dialog_config.get("border_color", [60, 60, 65])))
        self.card_radius = int(overlay_cfg.get("card_border_radius", 8))
        self.card_width = int(overlay_cfg.get("card_width", 560))
        self.card_margins = overlay_cfg.get("card_margins", [28, 26, 28, 24])
        self.card_spacing = int(overlay_cfg.get("card_spacing", 20))
        self.form_vertical_spacing = int(overlay_cfg.get("form_vertical_spacing", 16))
        self.form_horizontal_spacing = int(overlay_cfg.get("form_horizontal_spacing", 16))
        self.mode_spacing = int(overlay_cfg.get("mode_spacing", 22))
        self.buttons_top_spacing = int(overlay_cfg.get("buttons_top_spacing", 8))
        self.label_min_width = int(overlay_cfg.get("label_min_width", 88))
        regex_option = overlay_cfg.get("regex_option", {})
        if not isinstance(regex_option, dict):
            regex_option = {}
        self.regex_option_font_weight = int(regex_option.get("font_weight", 700))

        labels_config = dialog_config.get("labels", {})
        self.label_font_family = resolve_font_family(labels_config.get("font_family", "Helvetica Neue"))
        self.label_font_size = int(scale_font_size(labels_config.get("font_size", 11)))
        self.label_text_color = QColor(*labels_config.get("text_color", [200, 200, 200]))

        inputs_config = dialog_config.get("inputs", {})
        self.input_font_family = resolve_font_family(inputs_config.get("font_family", "Cascadia Mono"))
        self.input_font_size = scale_font_size(inputs_config.get("font_size", 11))
        self.input_text_color = QColor(*inputs_config.get("text_color", [240, 240, 240]))
        self.input_bg_color = QColor(*inputs_config.get("background_color", [30, 30, 35]))
        self.input_border_color = QColor(*inputs_config.get("border_color", [60, 60, 65]))
        self.input_focus_border_color = QColor(*inputs_config.get("focus_border_color", [70, 90, 130]))
        self.input_border_radius = inputs_config.get("border_radius", 3)
        self.input_padding = inputs_config.get("padding", [8, 6])
        self.input_min_height = int(inputs_config.get("minimum_height", 30))

        buttons_config = dialog_config.get("buttons", {})
        self.button_width = int(buttons_config.get("width", 120))
        self.button_height = int(buttons_config.get("height", 30))
        self.button_spacing = int(buttons_config.get("spacing", 10))
        self.dialog_bg = dialog_config.get("background_color", [40, 40, 45])
        self.dialog_border = dialog_config.get("border_color", [60, 60, 65])

    def _setup_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self.card = QFrame()
        self.card.setObjectName("bulk_operations_editor_card")
        self.card.setFixedWidth(self.card_width)
        card_layout = QVBoxLayout(self.card)
        card_layout.setContentsMargins(
            int(self.card_margins[0]),
            int(self.card_margins[1]),
            int(self.card_margins[2]),
            int(self.card_margins[3]),
        )
        card_layout.setSpacing(self.card_spacing)

        mode_row = QHBoxLayout()
        mode_row.setContentsMargins(0, 0, 0, 0)
        mode_row.setSpacing(self.form_horizontal_spacing)
        self.mode_label = QLabel("Operation")
        self.mode_combo = QComboBox()
        self.mode_combo.addItem(MODE_LABELS[MODE_FIND_REPLACE], MODE_FIND_REPLACE)
        self.mode_combo.addItem(MODE_LABELS[MODE_OVERWRITE], MODE_OVERWRITE)
        self.mode_combo.addItem(MODE_LABELS[MODE_COPY], MODE_COPY)
        self.mode_combo.insertSeparator(self.mode_combo.count())
        self.mode_combo.addItem(MODE_LABELS[MODE_ADD_TAG], MODE_ADD_TAG)
        self.mode_combo.addItem(MODE_LABELS[MODE_REMOVE_TAGS], MODE_REMOVE_TAGS)
        self.mode_combo.insertSeparator(self.mode_combo.count())
        self.mode_combo.addItem(MODE_LABELS[MODE_CLEAN], MODE_CLEAN)
        self.mode_combo.currentIndexChanged.connect(self._on_mode_changed)
        self._mode_row = self._make_field_row(self.mode_label, self.mode_combo)
        card_layout.addWidget(self._mode_row)

        # Field rows in a vertical stack (equal spacing; order rebuilt per mode so
        # hidden fields never sit between two visible ones).
        self._fields_host = QWidget()
        self._fields_layout = QVBoxLayout(self._fields_host)
        self._fields_layout.setContentsMargins(0, 0, 0, 0)
        self._fields_layout.setSpacing(self.form_vertical_spacing)
        self._fields_layout.setAlignment(Qt.AlignmentFlag.AlignTop)

        self.tags_label = QLabel("Tags")
        self.tags_picker_btn = QPushButton()
        self.tags_picker_btn.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.tags_picker_btn.clicked.connect(self._open_tags_picker)
        self._tags_row = self._make_field_row(self.tags_label, self.tags_picker_btn)

        self.tag_name_label = QLabel("Tag name")
        self.tag_name_combo = QComboBox()
        self.tag_name_combo.setEditable(True)
        self.tag_name_combo.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.tag_name_combo.addItems(self.add_tag_options)
        if self.tag_name_combo.lineEdit() is not None:
            self.tag_name_combo.lineEdit().setPlaceholderText("Select or type a new tag…")
            self.tag_name_combo.lineEdit().returnPressed.connect(self._on_save)
        self._tag_name_row = self._make_field_row(self.tag_name_label, self.tag_name_combo)

        self.value_source_label = QLabel("Fill from")
        self.value_source_combo = QComboBox()
        self.value_source_combo.addItem("Fixed value", "fixed")
        self.value_source_combo.addItem("Copy from tag", "copy")
        self.value_source_combo.currentIndexChanged.connect(self._on_value_source_changed)
        self._value_source_row = self._make_field_row(self.value_source_label, self.value_source_combo)

        self.source_label = QLabel("Source")
        self.source_combo = QComboBox()
        self._fill_source_combo(self.available_tags)
        self._source_row = self._make_field_row(self.source_label, self.source_combo)

        self.find_label = QLabel("Find")
        self._pattern_classifier = RegexEditorController(
            self.config,
            case_sensitive=False,
            show_replace=False,
            replacement="",
        )
        self.find_input = RegexPatternLine(regex_token_colors(self.config), self._pattern_classifier.classify)
        self.find_input.setPlaceholderText("Text to find")
        self.find_input.returnPressed.connect(self._on_save)
        self.find_input.textEdited.connect(self._on_find_replace_edited)
        self._install_regex_editor_action()
        self._find_row = self._make_field_row(self.find_label, self.find_input)

        self.replace_label = QLabel("Replace")
        self.replace_input = QLineEdit()
        self.replace_input.setPlaceholderText("Replacement text")
        self.replace_input.returnPressed.connect(self._on_save)
        self.replace_input.textEdited.connect(self._on_find_replace_edited)
        self._replace_row = self._make_field_row(self.replace_label, self.replace_input)

        self.preset_label = QLabel("Preset")
        self.preset_combo = QComboBox()
        self._regex_presets = load_bulk_regex_presets(self.config)
        for preset in self._regex_presets:
            self.preset_combo.addItem(preset.label, preset.id)
            tip = (preset.tooltip or "").strip()
            if tip:
                self.preset_combo.setItemData(
                    self.preset_combo.count() - 1, tip, Qt.ItemDataRole.ToolTipRole
                )
        self.preset_combo.currentIndexChanged.connect(self._on_regex_preset_changed)
        self._preset_row = self._make_field_row(self.preset_label, self.preset_combo)
        self._applying_regex_preset = False

        self.options_label = QLabel("Options")
        options_wrap = QWidget()
        options_layout = QHBoxLayout(options_wrap)
        options_layout.setContentsMargins(0, 0, 0, 0)
        options_layout.setSpacing(22)
        self.regex_check = QCheckBox("Use regex")
        self.regex_check.setToolTip("Match with a regular expression, and open the editor from the Find field.")
        self.regex_check.toggled.connect(self._on_regex_toggled)
        self.case_check = QCheckBox("Case sensitive")
        options_layout.addWidget(self.regex_check, 0, Qt.AlignmentFlag.AlignVCenter)
        options_layout.addWidget(self.case_check, 0, Qt.AlignmentFlag.AlignVCenter)
        options_layout.addStretch(1)
        self._options_row = self._make_field_row(self.options_label, options_wrap)

        self.clean_label = QLabel("Remove")
        clean_wrap = QWidget()
        clean_layout = QVBoxLayout(clean_wrap)
        clean_layout.setContentsMargins(0, 0, 0, 0)
        clean_layout.setSpacing(6)
        clean_row1 = QHBoxLayout()
        clean_row1.setContentsMargins(0, 0, 0, 0)
        clean_row1.setSpacing(18)
        clean_row2 = QHBoxLayout()
        clean_row2.setContentsMargins(0, 0, 0, 0)
        clean_row2.setSpacing(18)
        self.clean_comments_check = QCheckBox("Comments")
        self.clean_variations_check = QCheckBox("Variations")
        self.clean_nonstd_check = QCheckBox("Non-standard tags")
        self.clean_annotations_check = QCheckBox("Annotations")
        clean_row1.addWidget(self.clean_comments_check)
        clean_row1.addWidget(self.clean_variations_check)
        clean_row1.addStretch(1)
        clean_row2.addWidget(self.clean_nonstd_check)
        clean_row2.addWidget(self.clean_annotations_check)
        clean_row2.addStretch(1)
        clean_layout.addLayout(clean_row1)
        clean_layout.addLayout(clean_row2)
        self._clean_row = self._make_field_row(
            self.clean_label, clean_wrap, fixed_height=self.input_min_height * 2 + 8
        )

        self._all_field_rows = [
            self._tags_row,
            self._tag_name_row,
            self._value_source_row,
            self._source_row,
            self._options_row,
            self._preset_row,
            self._find_row,
            self._replace_row,
            self._clean_row,
        ]
        card_layout.addWidget(self._fields_host)
        # Absorb space when fewer rows are shown so the card height stays fixed.
        card_layout.addStretch(1)

        if self.buttons_top_spacing > 0:
            card_layout.addSpacing(self.buttons_top_spacing)

        buttons = QHBoxLayout()
        buttons.setContentsMargins(0, 0, 0, 0)
        buttons.setSpacing(self.button_spacing)
        buttons.addStretch(1)
        self.cancel_btn = QPushButton("Cancel")
        self.save_btn = QPushButton("Add")
        self.cancel_btn.setAutoDefault(False)
        self.cancel_btn.setDefault(False)
        self.save_btn.setAutoDefault(True)
        self.save_btn.setDefault(True)
        self.cancel_btn.clicked.connect(self._on_cancel)
        self.save_btn.clicked.connect(self._on_save)
        buttons.addWidget(self.cancel_btn)
        buttons.addWidget(self.save_btn)
        card_layout.addLayout(buttons)

        root.addWidget(self.card, 0, Qt.AlignmentFlag.AlignCenter)
        # Defer mode layout until after styling + fixed-height lock.

    def _make_field_row(
        self, label: QLabel, field: QWidget, fixed_height: Optional[int] = None
    ) -> QWidget:
        """One label+control row with a consistent control height."""
        row = QWidget()
        row_layout = QHBoxLayout(row)
        row_layout.setContentsMargins(0, 0, 0, 0)
        row_layout.setSpacing(self.form_horizontal_spacing)
        label.setMinimumWidth(self.label_min_width)
        label.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        field.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        row_layout.addWidget(label, 0)
        row_layout.addWidget(field, 1)
        row.setFixedHeight(int(fixed_height) if fixed_height is not None else self.input_min_height)
        return row

    def _fill_source_combo(self, tags: List[str]) -> None:
        current = self.source_combo.currentText() if self.source_combo.count() else ""
        self.source_combo.blockSignals(True)
        self.source_combo.clear()
        self.source_combo.addItems(tags)
        if current and self.source_combo.findText(current) >= 0:
            self.source_combo.setCurrentText(current)
        elif "Date" in tags:
            self.source_combo.setCurrentText("Date")
        elif tags:
            self.source_combo.setCurrentIndex(0)
        self.source_combo.blockSignals(False)

    def _relayout_field_rows(self) -> None:
        """Place only the active rows, in order, with uniform spacing."""
        mode = self._current_mode()
        ordered: List[QWidget] = []
        if mode in (MODE_FIND_REPLACE, MODE_OVERWRITE, MODE_COPY, MODE_REMOVE_TAGS):
            ordered.append(self._tags_row)
        if mode == MODE_ADD_TAG:
            ordered.append(self._tag_name_row)
            ordered.append(self._value_source_row)
            if self.value_source_combo.currentData() == "copy":
                ordered.append(self._source_row)
            else:
                ordered.append(self._replace_row)
        elif mode == MODE_COPY:
            ordered.append(self._source_row)
        elif mode == MODE_FIND_REPLACE:
            ordered.append(self._options_row)
            if self.regex_check.isChecked():
                ordered.append(self._preset_row)
            ordered.extend([self._find_row, self._replace_row])
        elif mode == MODE_OVERWRITE:
            ordered.append(self._replace_row)
        elif mode == MODE_CLEAN:
            ordered.append(self._clean_row)

        while self._fields_layout.count():
            item = self._fields_layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.setParent(self._fields_host)

        ordered_set = set(ordered)
        for row in self._all_field_rows:
            if row not in ordered_set:
                row.hide()
        for row in ordered:
            row.show()
            self._fields_layout.addWidget(row)

    def paintEvent(self, event) -> None:  # noqa: N802
        from PyQt6.QtGui import QPainter

        painter = QPainter(self)
        dim = self.overlay_dim if isinstance(self.overlay_dim, list) else [0, 0, 0, 150]
        a = int(dim[3]) if len(dim) > 3 else 150
        painter.fillRect(self.rect(), QColor(int(dim[0]), int(dim[1]), int(dim[2]), a))
        super().paintEvent(event)

    def _current_mode(self) -> str:
        data = self.mode_combo.currentData()
        return str(data) if data else MODE_FIND_REPLACE

    def _set_mode(self, mode: str) -> None:
        idx = self.mode_combo.findData(mode)
        if idx >= 0:
            self.mode_combo.setCurrentIndex(idx)

    def _on_value_source_changed(self, *_args) -> None:
        if self._current_mode() != MODE_ADD_TAG:
            return
        if self.value_source_combo.currentData() == "fixed":
            self.replace_label.setText("Value")
            self.replace_input.setPlaceholderText("Value to set")
        self._relayout_field_rows()

    def _on_mode_changed(self, *_args) -> None:
        mode = self._current_mode()
        is_overwrite = mode == MODE_OVERWRITE
        is_find = mode == MODE_FIND_REPLACE
        is_add = mode == MODE_ADD_TAG
        is_copy = mode == MODE_COPY

        self.tags_label.setText("Tags")

        if is_overwrite or (is_add and self.value_source_combo.currentData() == "fixed"):
            self.replace_label.setText("Value")
            self.replace_input.setPlaceholderText("Value to set")
        else:
            self.replace_label.setText("Replace")
            self.replace_input.setPlaceholderText("Replacement text")

        if is_add or is_copy:
            self._fill_source_combo(self.available_tags)

        if mode == MODE_REMOVE_TAGS:
            removable = set(self.removable_tags)
            self._selected_tags = [t for t in self._selected_tags if t in removable]
            self._sync_tags_label()

        if not is_find:
            self.case_check.setChecked(False)
            self.regex_check.setChecked(False)
            self._reset_regex_preset_to_custom()

        self._update_find_replace_placeholders()
        self._relayout_field_rows()

    def _on_regex_toggled(self, checked: bool) -> None:
        if not checked:
            self._reset_regex_preset_to_custom()
        self._update_find_replace_placeholders()
        self._sync_regex_editor_action()
        if self._current_mode() == MODE_FIND_REPLACE:
            self._relayout_field_rows()

    def _install_regex_editor_action(self) -> None:
        dialogs = self.config.get("ui", {}).get("dialogs", {})
        editor_cfg = dialogs.get("regex_editor", {})
        if not isinstance(editor_cfg, dict):
            editor_cfg = {}
        action_cfg = editor_cfg.get("find_action", {})
        icon_svg = str(action_cfg.get("icon_svg") or SVG_REGEX)
        tint = action_cfg.get("icon_tint", [200, 200, 200])
        if not isinstance(tint, (list, tuple)) or len(tint) < 3:
            tint = [200, 200, 200]
        px = max(1, int(action_cfg.get("icon_px", 16)))
        source = themed_icon_from_svg(icon_svg, tint)
        icon = QIcon()
        icon.addPixmap(source.pixmap(px, px))
        self._regex_edit_action = QAction(self.find_input)
        self._regex_edit_action.setIcon(icon)
        self._regex_edit_action.setToolTip(str(editor_cfg.get("open_tooltip", "")))
        self._regex_edit_action.triggered.connect(self._open_regex_editor)
        self._regex_edit_action.setVisible(False)
        self.find_input.set_editor_action(self._regex_edit_action, px)

    def _sync_regex_editor_action(self) -> None:
        show = self.regex_check.isChecked() and self._current_mode() == MODE_FIND_REPLACE
        self._regex_edit_action.setVisible(show)
        self.find_input.set_highlighting(show)

    def _open_regex_editor(self) -> None:
        result = edit_regex(
            self.config,
            pattern=self.find_input.text(),
            replacement=self.replace_input.text(),
            case_sensitive=self.case_check.isChecked(),
            parent=self,
        )
        if result is None:
            return
        self.find_input.setText(result.pattern)
        self.replace_input.setText(result.replacement)
        self._on_find_replace_edited()

    def _reset_regex_preset_to_custom(self) -> None:
        self._applying_regex_preset = True
        try:
            idx = self.preset_combo.findData(CUSTOM_PRESET_ID)
            if idx >= 0:
                self.preset_combo.setCurrentIndex(idx)
            self.preset_combo.setToolTip(
                "Choose a starting pattern for common substring keep/extract tasks."
            )
        finally:
            self._applying_regex_preset = False

    def _on_regex_preset_changed(self, *_args) -> None:
        if self._applying_regex_preset:
            return
        preset_id = str(self.preset_combo.currentData() or CUSTOM_PRESET_ID)
        preset = find_preset_by_id(self._regex_presets, preset_id)
        tip = (preset.tooltip if preset else "") or (
            "Choose a starting pattern for common substring keep/extract tasks."
        )
        self.preset_combo.setToolTip(tip)
        if not preset or not preset.id:
            return
        self._applying_regex_preset = True
        try:
            if not self.regex_check.isChecked():
                self.regex_check.setChecked(True)
            self.find_input.setText(preset.find)
            self.replace_input.setText(preset.replace)
        finally:
            self._applying_regex_preset = False
        self.find_input.setFocus()
        select_text = (preset.select_text or "").strip()
        if select_text and select_text in self.find_input.text():
            start = self.find_input.text().find(select_text)
            if start >= 0:
                self.find_input.setSelection(start, len(select_text))

    def _on_find_replace_edited(self, *_args) -> None:
        if self._applying_regex_preset:
            return
        if self.preset_combo.currentData() == CUSTOM_PRESET_ID:
            return
        matched = match_preset_id(
            self._regex_presets, self.find_input.text(), self.replace_input.text()
        )
        if matched == self.preset_combo.currentData():
            return
        self._reset_regex_preset_to_custom()

    def _update_find_replace_placeholders(self) -> None:
        mode = self._current_mode()
        if mode == MODE_FIND_REPLACE and self.regex_check.isChecked():
            self.find_input.setPlaceholderText(r"e.g. (text to keep) or ^.*?(…).*")
            self.replace_input.setPlaceholderText(r"e.g. \1 for the first capture")
            return
        if mode == MODE_OVERWRITE or (
            mode == MODE_ADD_TAG and self.value_source_combo.currentData() == "fixed"
        ):
            self.replace_input.setPlaceholderText("Value to set")
            self.find_input.setPlaceholderText("Text to find")
            return
        self.find_input.setPlaceholderText("Text to find")
        self.replace_input.setPlaceholderText("Replacement text")

    def _tags_for_picker(self) -> List[str]:
        if self._current_mode() == MODE_REMOVE_TAGS:
            return list(self.removable_tags)
        return list(self.available_tags)

    def _sync_tags_label(self) -> None:
        if not self._selected_tags:
            self.tags_picker_btn.setText("Select tags…")
        elif len(self._selected_tags) <= 3:
            self.tags_picker_btn.setText(", ".join(self._selected_tags))
        else:
            self.tags_picker_btn.setText(f"{len(self._selected_tags)} tags selected")
        self.tags_picker_btn.setToolTip(
            ", ".join(self._selected_tags) if self._selected_tags else "Select tags"
        )

    def _open_tags_picker(self) -> None:
        if self._tags_popup is not None and self._tags_popup.isVisible():
            self._tags_popup.close()
            return

        def on_change(tags: List[str]) -> None:
            self._selected_tags = tags
            self._sync_tags_label()

        self._tags_popup = _PgnTagsChipPickerPopup(
            self.config,
            available_tags=self._tags_for_picker(),
            selected_tags=list(self._selected_tags),
            on_change=on_change,
            parent=self,
        )
        dlg_cfg = (self.config.get("ui", {}) or {}).get("dialogs", {}).get("bulk_operations", {})
        tag_picker_cfg = dlg_cfg.get("tag_picker", {}) if isinstance(dlg_cfg.get("tag_picker", {}), dict) else {}
        anchor_gap_y = int(tag_picker_cfg.get("popup_anchor_gap_y", 8))
        p = self.tags_picker_btn.mapToGlobal(QPoint(0, self.tags_picker_btn.height() + anchor_gap_y))
        self._tags_popup.move(p)
        self._tags_popup.show()

    def open_for_add(self) -> None:
        self._edit_index = None
        self.save_btn.setText("Add")
        self._set_mode(MODE_FIND_REPLACE)
        defaults = [t for t in ("White", "Black") if t in self.available_tags]
        self._selected_tags = defaults or (self.available_tags[:1] if self.available_tags else [])
        self._sync_tags_label()
        self.find_input.clear()
        self.replace_input.clear()
        self.case_check.setChecked(False)
        self.regex_check.setChecked(False)
        self._reset_regex_preset_to_custom()
        self.value_source_combo.setCurrentIndex(0)
        self.tag_name_combo.setCurrentIndex(-1)
        self.tag_name_combo.setEditText("")
        if self.tag_name_combo.lineEdit() is not None:
            self.tag_name_combo.lineEdit().setPlaceholderText("Select or type a new tag…")
        for check in (
            self.clean_comments_check,
            self.clean_variations_check,
            self.clean_nonstd_check,
            self.clean_annotations_check,
        ):
            check.setChecked(False)
        self._fill_source_combo(self.available_tags)
        self._on_mode_changed()
        self._show_overlay()
        self._focus_primary_field()

    def open_for_edit(self, index: int, operation: BulkOperation) -> None:
        self._edit_index = index
        self.save_btn.setText("Save")
        self._set_mode(operation.mode)
        self._selected_tags = list(operation.tags)
        self._sync_tags_label()
        self.find_input.setText(operation.find_text)
        self.replace_input.setText(operation.replace_text)
        self.case_check.setChecked(operation.case_sensitive)
        self.regex_check.setChecked(operation.use_regex)
        self._applying_regex_preset = True
        try:
            preset_id = (
                match_preset_id(
                    self._regex_presets, operation.find_text, operation.replace_text
                )
                if operation.use_regex
                else CUSTOM_PRESET_ID
            )
            idx = self.preset_combo.findData(preset_id)
            if idx >= 0:
                self.preset_combo.setCurrentIndex(idx)
            preset = find_preset_by_id(self._regex_presets, preset_id)
            self.preset_combo.setToolTip(
                (preset.tooltip if preset and preset.tooltip else None)
                or "Choose a starting pattern for common substring keep/extract tasks."
            )
        finally:
            self._applying_regex_preset = False
        if operation.mode == MODE_ADD_TAG and operation.tags:
            self.tag_name_combo.setCurrentText(operation.tags[0])
            self.value_source_combo.setCurrentIndex(1 if operation.copy_value_from_source else 0)
        if operation.source_tag:
            self.source_combo.setCurrentText(operation.source_tag)
        self.clean_comments_check.setChecked(operation.remove_comments)
        self.clean_variations_check.setChecked(operation.remove_variations)
        self.clean_nonstd_check.setChecked(operation.remove_non_standard_tags)
        self.clean_annotations_check.setChecked(operation.remove_annotations)
        self._on_mode_changed()
        self._show_overlay()
        self._focus_primary_field()

    def _focus_primary_field(self) -> None:
        """Focus the first field the user should fill for the active mode."""
        mode = self._current_mode()
        if mode == MODE_FIND_REPLACE:
            target: QWidget = self.find_input
        elif mode == MODE_ADD_TAG:
            target = self.tag_name_combo
        elif mode == MODE_CLEAN:
            target = self.clean_comments_check
        elif mode in (MODE_COPY, MODE_REMOVE_TAGS):
            target = self.tags_picker_btn
        else:
            target = self.replace_input
        self.replace_input.clearFocus()
        self.find_input.clearFocus()
        QTimer.singleShot(0, target.setFocus)

    def _show_overlay(self) -> None:
        parent = self.parentWidget()
        if parent is not None:
            self.setGeometry(parent.rect())
        self.save_btn.setDefault(True)
        self.raise_()
        self.show()

    def _on_cancel(self) -> None:
        try:
            if self._tags_popup is not None:
                self._tags_popup.close()
        except Exception:
            pass
        self.save_btn.setDefault(False)
        self.hide()
        self.cancelled.emit()

    def _on_save(self) -> None:
        mode = self._current_mode()
        if mode == MODE_ADD_TAG:
            raw_name = self.tag_name_combo.currentText().strip()
            name = sanitize_tag_name(raw_name)
            copy_from = self.value_source_combo.currentData() == "copy"
            operation = BulkOperation(
                mode=mode,
                tags=(name,) if name else (),
                replace_text="" if copy_from else self.replace_input.text(),
                source_tag=self.source_combo.currentText().strip() if copy_from else "",
                copy_value_from_source=copy_from,
            )
        elif mode == MODE_CLEAN:
            operation = BulkOperation(
                mode=mode,
                remove_comments=self.clean_comments_check.isChecked(),
                remove_variations=self.clean_variations_check.isChecked(),
                remove_non_standard_tags=self.clean_nonstd_check.isChecked(),
                remove_annotations=self.clean_annotations_check.isChecked(),
            )
        elif mode == MODE_REMOVE_TAGS:
            operation = BulkOperation(mode=mode, tags=tuple(self._selected_tags))
        else:
            operation = BulkOperation(
                mode=mode,
                tags=tuple(self._selected_tags),
                find_text=self.find_input.text(),
                replace_text=self.replace_input.text(),
                case_sensitive=self.case_check.isChecked() if mode == MODE_FIND_REPLACE else False,
                use_regex=self.regex_check.isChecked() if mode == MODE_FIND_REPLACE else False,
                source_tag=self.source_combo.currentText().strip() if mode == MODE_COPY else "",
            )
        error = validate_bulk_operation(operation)
        if error:
            from app.views.dialogs.message_dialog import MessageDialog
            MessageDialog.show_warning(self.config, "Error", error, self.window())
            return
        try:
            if self._tags_popup is not None:
                self._tags_popup.close()
        except Exception:
            pass
        self.save_btn.setDefault(False)
        self.hide()
        self.saved.emit((self._edit_index, operation))

    def _style_find_field(self) -> None:
        """Match the shared line-edit look. Padding is applied as viewport margins."""
        line_edit = self.config.get("ui", {}).get("styles", {}).get("line_edit", {})
        if not isinstance(line_edit, dict):
            line_edit = {}
        text_color = line_edit.get("text_color", [200, 200, 200])
        bg_color = line_edit.get("background_color", [45, 45, 50])
        border_color = line_edit.get("border_color", [60, 60, 65])
        focus_border = line_edit.get("focus_border_color", [70, 90, 130])
        family = resolve_font_family(str(line_edit.get("font_family", "Helvetica Neue")))
        size = scale_font_size(line_edit.get("font_size", 11))
        padding = line_edit.get("padding", [8, 4])
        pad_h = int(padding[0]) if isinstance(padding, list) and padding else 8
        border_width = int(line_edit.get("border_width", 1))
        sheet = generate_line_edit_stylesheet(
            self.config,
            text_color,
            family,
            size,
            bg_color,
            border_color,
            focus_border,
            border_width=border_width,
            border_radius=int(line_edit.get("border_radius", 3)),
            padding=[0, 0],
            hover_border_offset=int(line_edit.get("hover_border_offset", 20)),
            disabled_brightness_factor=float(line_edit.get("disabled_brightness_factor", 0.5)),
        ).replace("QLineEdit", "QPlainTextEdit#bulkFindPattern")
        font = self.find_input.font()
        font.setFamily(family)
        font.setPointSizeF(float(size))
        self.find_input.set_line_style(sheet, font)
        self._find_pad_h = pad_h
        self._find_border_width = border_width

    def _apply_styling(self) -> None:
        from app.views.style import StyleManager

        self.card.setStyleSheet(
            f"#bulk_operations_editor_card {{"
            f"  background-color: rgb({self.card_bg.red()}, {self.card_bg.green()}, {self.card_bg.blue()});"
            f"  border: 1px solid rgb({self.card_border.red()}, {self.card_border.green()}, {self.card_border.blue()});"
            f"  border-radius: {self.card_radius}px;"
            f"}}"
        )

        label_style = (
            f"QLabel {{"
            f"color: rgb({self.label_text_color.red()}, {self.label_text_color.green()}, {self.label_text_color.blue()});"
            f"font-family: {self.label_font_family};"
            f"font-size: {self.label_font_size}pt;"
            f"background-color: transparent;"
            f"}}"
        )
        for label in (
            self.mode_label,
            self.tags_label,
            self.tag_name_label,
            self.value_source_label,
            self.source_label,
            self.find_label,
            self.replace_label,
            self.preset_label,
            self.options_label,
            self.clean_label,
        ):
            label.setStyleSheet(label_style)

        text_color = [self.input_text_color.red(), self.input_text_color.green(), self.input_text_color.blue()]
        bg = [self.input_bg_color.red(), self.input_bg_color.green(), self.input_bg_color.blue()]
        border = [self.input_border_color.red(), self.input_border_color.green(), self.input_border_color.blue()]
        dialog_config = self.config.get("ui", {}).get("dialogs", {}).get("bulk_operations", {})
        inputs_config = dialog_config.get("inputs", {})
        selection_bg = inputs_config.get("selection_background_color", [70, 90, 130])
        selection_text = inputs_config.get("selection_text_color", [240, 240, 240])
        focus_border = inputs_config.get("focus_border_color", [0, 120, 212])
        padding = self.input_padding if isinstance(self.input_padding, list) and len(self.input_padding) == 2 else [8, 6]

        StyleManager.style_line_edits(
            [self.replace_input],
            self.config,
            font_family=self.input_font_family,
            font_size=self.input_font_size,
            bg_color=bg,
            padding=padding,
        )
        self._style_find_field()
        for edit in (self.find_input, self.replace_input):
            edit.setFixedHeight(self.input_min_height)
        self.find_input.set_line_metrics(pad_h=self._find_pad_h, border_width=self._find_border_width)

        StyleManager.style_comboboxes(
            [self.mode_combo, self.source_combo, self.value_source_combo, self.preset_combo],
            self.config,
            text_color,
            self.input_font_family,
            self.input_font_size,
            bg,
            border,
            focus_border,
            selection_bg,
            selection_text,
            border_width=1,
            border_radius=self.input_border_radius,
            padding=self.input_padding,
            editable=False,
        )
        # Themed separators for Operation only; items still use QItemDelegate paint
        # so the popup matches the other comboboxes on this dialog.
        apply_combobox_separator_delegate(self.mode_combo, self.config)
        StyleManager.style_comboboxes(
            [self.tag_name_combo],
            self.config,
            text_color,
            self.input_font_family,
            self.input_font_size,
            bg,
            border,
            focus_border,
            selection_bg,
            selection_text,
            border_width=1,
            border_radius=self.input_border_radius,
            padding=self.input_padding,
            editable=True,
        )
        if self.tag_name_combo.lineEdit() is not None:
            self.tag_name_combo.lineEdit().setPlaceholderText("Select or type a new tag…")
        for combo in (
            self.mode_combo,
            self.source_combo,
            self.tag_name_combo,
            self.value_source_combo,
            self.preset_combo,
        ):
            combo.setFixedHeight(self.input_min_height)

        # Tags control: match line-edit height/width; explicit padding so the label stays centered.
        focus = focus_border if isinstance(focus_border, list) and len(focus_border) >= 3 else [70, 90, 130]
        self.tags_picker_btn.setFlat(True)
        self.tags_picker_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.tags_picker_btn.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.tags_picker_btn.setMinimumWidth(0)
        self.tags_picker_btn.setMaximumWidth(16777215)
        self.tags_picker_btn.setFixedHeight(self.input_min_height)
        self.tags_picker_btn.setStyleSheet(
            "QPushButton {"
            f"  background-color: rgb({bg[0]}, {bg[1]}, {bg[2]});"
            f"  color: rgb({text_color[0]}, {text_color[1]}, {text_color[2]});"
            f"  border: 1px solid rgb({border[0]}, {border[1]}, {border[2]});"
            f"  border-radius: {self.input_border_radius}px;"
            "  padding: 0px 8px;"
            "  margin: 0px;"
            f"  font-family: \"{self.label_font_family}\";"
            f"  font-size: {self.label_font_size}pt;"
            "  text-align: left;"
            "}"
            "QPushButton:hover {"
            f"  border: 1px solid rgb({focus[0]}, {focus[1]}, {focus[2]});"
            "}"
            "QPushButton:pressed {"
            f"  background-color: rgb({bg[0]}, {bg[1]}, {bg[2]});"
            "}"
            "QPushButton:focus { outline: none; }"
        )

        StyleManager.style_buttons(
            [self.cancel_btn, self.save_btn],
            self.config,
            self.dialog_bg,
            self.dialog_border,
            min_width=self.button_width,
            min_height=self.button_height,
        )
        self.cancel_btn.setFixedHeight(self.button_height)
        self.save_btn.setFixedHeight(self.button_height)

        StyleManager.style_checkboxes(
            [
                self.case_check,
                self.clean_comments_check,
                self.clean_variations_check,
                self.clean_nonstd_check,
                self.clean_annotations_check,
            ],
            self.config,
            [
                self.label_text_color.red(),
                self.label_text_color.green(),
                self.label_text_color.blue(),
            ],
            self.label_font_family,
            self.label_font_size,
            bg,
            border,
            get_app_resource_path("app/resources/icons/checkmark.svg"),
        )
        StyleManager.style_checkboxes(
            [self.regex_check],
            self.config,
            [
                self.label_text_color.red(),
                self.label_text_color.green(),
                self.label_text_color.blue(),
            ],
            self.label_font_family,
            self.label_font_size,
            bg,
            border,
            get_app_resource_path("app/resources/icons/checkmark.svg"),
            font_weight=self.regex_option_font_weight,
        )
        self._lock_card_height_to_full_form()
        self._on_mode_changed()
        QWidget.setTabOrder(self.mode_combo, self.tags_picker_btn)
        QWidget.setTabOrder(self.tags_picker_btn, self.regex_check)
        QWidget.setTabOrder(self.regex_check, self.case_check)
        QWidget.setTabOrder(self.case_check, self.preset_combo)
        QWidget.setTabOrder(self.preset_combo, self.find_input)
        QWidget.setTabOrder(self.find_input, self.replace_input)
        QWidget.setTabOrder(self.replace_input, self.cancel_btn)
        QWidget.setTabOrder(self.cancel_btn, self.save_btn)

    def _lock_card_height_to_full_form(self) -> None:
        """Pin card height to the tallest mode (Find / Replace) so mode switches don't resize."""
        while self._fields_layout.count():
            item = self._fields_layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.setParent(self._fields_host)
        for row in (
            self._tags_row,
            self._options_row,
            self._preset_row,
            self._find_row,
            self._replace_row,
        ):
            row.show()
            self._fields_layout.addWidget(row)
        for row in (
            self._tag_name_row,
            self._value_source_row,
            self._source_row,
            self._clean_row,
        ):
            row.hide()
        # Preset stays visible so the locked height includes the regex-on form.
        self.card.adjustSize()
        hint_h = int(self.card.sizeHint().height())
        if hint_h > 0:
            self.card.setFixedHeight(hint_h)


