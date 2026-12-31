"""Board context menu (mirrors the main Board menubar menu)."""

from __future__ import annotations

from typing import Any, Optional

from PyQt6.QtWidgets import QMenu


def build_board_context_menu(mw: Any, *, parent: Optional[Any] = None) -> QMenu:
    """Build a context menu that mirrors the main 'Board' menu layout.

    Reuses the existing QActions from the menubar so checked states stay in sync.
    """
    menu = QMenu(parent if parent is not None else mw)

    # Style using context menu conventions (font/size/bg from ui.styles.context_menu).
    from app.views.style import StyleManager
    from app.views.style.context_menu import wire_context_menu_icon_retheming

    StyleManager.style_context_menu(menu, mw.config)

    def _add_action_attr(attr: str) -> None:
        act = getattr(mw, attr, None)
        if act is not None:
            menu.addAction(act)

    _add_action_attr("rotate_action")
    _add_action_attr("enable_board_animations_action")
    _add_action_attr("use_3d_board_action")
    _add_action_attr("focus_mode_action")
    menu.addSeparator()

    _add_action_attr("opening_encyclopedia_action")
    menu.addSeparator()

    _add_action_attr("game_info_action")
    _add_action_attr("coordinates_action")
    _add_action_attr("turn_indicator_action")
    _add_action_attr("castling_rights_widget_action")
    _add_action_attr("material_widget_action")
    _add_action_attr("game_tags_widget_action")
    _add_action_attr("white_clock_widget_action")
    _add_action_attr("black_clock_widget_action")
    menu.addSeparator()

    _add_action_attr("evaluation_bar_action")
    _add_action_attr("positional_heatmap_action")
    menu.addSeparator()

    _add_action_attr("playedmove_arrow_action")
    _add_action_attr("bestnextmove_arrow_action")
    _add_action_attr("pv2_arrow_action")
    _add_action_attr("pv3_arrow_action")
    _add_action_attr("bestalternativemove_arrow_action")
    _add_action_attr("move_classification_icons_action")
    menu.addSeparator()

    _add_action_attr("show_annotations_layer_action")
    menu.addSeparator()

    # Submenu: trajectory style
    traj_menu = menu.addMenu("Path trajectory style")
    StyleManager.style_context_menu(traj_menu, mw.config)
    for attr in ("trajectory_style_straight_action", "trajectory_style_bezier_action"):
        act = getattr(mw, attr, None)
        if act is not None:
            traj_menu.addAction(act)

    menu.addSeparator()
    gi_center_menu = menu.addMenu("Game Info center behaviour")
    StyleManager.style_context_menu(gi_center_menu, mw.config)
    for attr in ("game_info_center_in_view_action", "game_info_center_over_board_action"):
        act = getattr(mw, attr, None)
        if act is not None:
            gi_center_menu.addAction(act)

    menu.addSeparator()
    _add_action_attr("lock_widget_layout_action")
    _add_action_attr("reset_widget_layout_action")

    wire_context_menu_icon_retheming(menu, mw)
    return menu

