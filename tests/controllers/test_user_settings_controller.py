"""UserSettingsController collects window settings without writing disk."""

from __future__ import annotations

import unittest
from types import SimpleNamespace

from app.controllers.user_settings_controller import UserSettingsController


class _Action:
    def __init__(self, checked: bool) -> None:
        self._checked = checked

    def isChecked(self) -> bool:
        return self._checked


class TestUserSettingsControllerCollect(unittest.TestCase):
    def setUp(self) -> None:
        self.controller = UserSettingsController({})

    def test_collect_pgn_visibility_from_view_state(self) -> None:
        window = SimpleNamespace(
            detail_panel=SimpleNamespace(
                pgn_view=SimpleNamespace(
                    _show_metadata=False,
                    _show_comments=True,
                    _show_variations=False,
                    _indent_variations=True,
                    _show_annotations=False,
                    _show_results=True,
                    _show_non_standard_tags=True,
                )
            ),
            controller=SimpleNamespace(
                get_game_controller=lambda: SimpleNamespace(
                    is_navigate_variations_enabled=lambda: False
                )
            ),
        )
        collected = self.controller.collect_pgn_visibility_from_window(window)
        self.assertEqual(
            collected,
            {
                "show_metadata": False,
                "show_comments": True,
                "show_variations": False,
                "indent_variations": True,
                "navigate_variations": False,
                "show_annotations": False,
                "show_results": True,
                "show_non_standard_tags": True,
            },
        )

    def test_collect_game_analysis_preserves_nested_prefs(self) -> None:
        window = SimpleNamespace(
            return_to_first_move_action=_Action(True),
            switch_to_moves_list_action=_Action(False),
            switch_to_summary_action=_Action(True),
            normalized_graph_action=_Action(True),
            brilliant_move_detection_action=_Action(False),
            auto_game_tagging_action=_Action(True),
            update_move_quality_nags_action=_Action(True),
            store_analysis_results_action=_Action(False),
            _settings_service=SimpleNamespace(
                get_settings=lambda: {
                    "game_analysis": {
                        "move_quality_nag_mapping": {"blunder": 4},
                        "auto_game_tagging_enabled_tags": ["Miniature"],
                    }
                }
            ),
        )
        collected = self.controller.collect_game_analysis_from_window(window)
        self.assertTrue(collected["return_to_first_move_after_analysis"])
        self.assertFalse(collected["switch_to_moves_list_at_start_of_analysis"])
        self.assertEqual(collected["move_quality_nag_mapping"], {"blunder": 4})
        self.assertEqual(collected["auto_game_tagging_enabled_tags"], ["Miniature"])

    def test_collect_pgn_notation_from_menu_actions(self) -> None:
        window = SimpleNamespace(
            nag_display_symbols_action=_Action(False),
            nag_display_text_action=_Action(True),
        )
        collected = self.controller.collect_pgn_notation_from_window(window)
        self.assertEqual(
            collected,
            {"use_symbols_for_nags": False, "show_nag_text": True},
        )
