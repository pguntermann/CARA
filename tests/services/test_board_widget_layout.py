"""Board widget layout defaults, edits, and side packing."""

from __future__ import annotations

import unittest

from app.services.board_widget_layout import (
    DEFAULT_LAYOUT,
    default_layout,
    is_default_layout,
    move_widget,
    normalize_layout,
    pack_aligned_side,
    pack_side,
    place_widget,
    set_widget_side,
    widgets_on_side,
)


class TestBoardWidgetLayout(unittest.TestCase):
    def test_normalize_fills_missing_widgets_and_rejects_bad_sides(self) -> None:
        layout = normalize_layout(
            {
                "evaluation_bar": {"side": "diagonal", "order": "nope"},
                "material_widget": {"side": "top", "order": 4},
            }
        )
        self.assertEqual(layout["evaluation_bar"]["side"], "left")
        self.assertEqual(layout["evaluation_bar"]["align"], "start")
        self.assertEqual(layout["material_widget"]["side"], "top")
        self.assertEqual(layout["material_widget"]["align"], "start")
        self.assertEqual(layout["turn_indicator"]["align"], "end")
        self.assertEqual(layout["white_clock_widget"]["side"], "bottom")
        self.assertEqual(layout["white_clock_widget"]["align"], "end")
        self.assertEqual(layout["white_clock_widget"]["order"], 0)
        self.assertEqual(layout["black_clock_widget"]["side"], "bottom")
        self.assertEqual(layout["black_clock_widget"]["align"], "end")
        self.assertEqual(layout["black_clock_widget"]["order"], 1)
        self.assertEqual(set(layout), set(DEFAULT_LAYOUT))

    def test_set_side_appends_and_reindexes_the_old_side(self) -> None:
        layout = set_widget_side(default_layout(), "material_widget", "left")
        self.assertEqual(widgets_on_side(layout, "left"), ["evaluation_bar", "material_widget"])
        self.assertEqual(
            widgets_on_side(layout, "right"),
            ["game_tags_widget", "turn_indicator", "castling_rights_widget"],
        )
        self.assertFalse(is_default_layout(layout))

    def test_place_widget_inserts_on_another_side(self) -> None:
        layout = place_widget(default_layout(), "material_widget", "left", 0)
        self.assertEqual(widgets_on_side(layout, "left"), ["material_widget", "evaluation_bar"])
        self.assertEqual(
            widgets_on_side(layout, "right"),
            ["game_tags_widget", "turn_indicator", "castling_rights_widget"],
        )

        layout = place_widget(default_layout(), "material_widget", "left", 1)
        self.assertEqual(widgets_on_side(layout, "left"), ["evaluation_bar", "material_widget"])

    def test_place_widget_reorders_within_a_side(self) -> None:
        layout = place_widget(default_layout(), "game_tags_widget", "right", 0)
        self.assertEqual(
            widgets_on_side(layout, "right"),
            ["game_tags_widget", "material_widget", "turn_indicator", "castling_rights_widget"],
        )
        layout = place_widget(layout, "game_tags_widget", "right", 3)
        self.assertEqual(
            widgets_on_side(layout, "right", "start"),
            ["material_widget", "game_tags_widget"],
        )
        self.assertEqual(
            widgets_on_side(layout, "right", "end"),
            ["turn_indicator", "castling_rights_widget"],
        )

    def test_place_widget_can_attach_to_the_opposite_edge(self) -> None:
        layout = place_widget(default_layout(), "material_widget", "right", 0, "end")
        self.assertEqual(widgets_on_side(layout, "right", "start"), ["game_tags_widget"])
        self.assertEqual(
            widgets_on_side(layout, "right", "end"),
            ["material_widget", "turn_indicator", "castling_rights_widget"],
        )
        layout = place_widget(layout, "evaluation_bar", "top", 0, "end")
        self.assertEqual(layout["evaluation_bar"]["side"], "top")
        self.assertEqual(layout["evaluation_bar"]["align"], "end")

    def test_place_widget_keeps_layout_when_index_matches_current_slot(self) -> None:
        original = default_layout()
        layout = place_widget(original, "game_tags_widget", "right", 1)
        self.assertEqual(layout, normalize_layout(original))

    def test_move_widget_swaps_neighbors_on_the_same_side(self) -> None:
        layout = move_widget(default_layout(), "game_tags_widget", -1)
        self.assertEqual(
            widgets_on_side(layout, "right"),
            ["game_tags_widget", "material_widget", "turn_indicator", "castling_rights_widget"],
        )
        layout = move_widget(layout, "game_tags_widget", -1)
        self.assertEqual(widgets_on_side(layout, "right")[0], "game_tags_widget")

    def test_pack_side_lets_stretch_items_share_leftover_space(self) -> None:
        packed = pack_side(
            200,
            [
                {"widget_id": "material_widget", "along_size": 40, "stretch": False},
                {"widget_id": "evaluation_bar", "along_size": 0, "stretch": True},
                {"widget_id": "castling_rights_widget", "along_size": 30, "stretch": False},
            ],
            gap=10,
        )
        by_id = {item["widget_id"]: item for item in packed}
        self.assertEqual(by_id["material_widget"]["offset"], 0)
        self.assertEqual(by_id["material_widget"]["size"], 40)
        self.assertEqual(by_id["evaluation_bar"]["offset"], 50)
        self.assertEqual(by_id["evaluation_bar"]["size"], 110)
        self.assertEqual(by_id["castling_rights_widget"]["offset"], 170)
        self.assertEqual(by_id["castling_rights_widget"]["size"], 30)

    def test_pack_aligned_side_pins_end_items_to_the_far_edge(self) -> None:
        packed = pack_aligned_side(
            200,
            [{"widget_id": "material_widget", "along_size": 40, "stretch": False}],
            [
                {"widget_id": "turn_indicator", "along_size": 20, "stretch": False},
                {"widget_id": "castling_rights_widget", "along_size": 30, "stretch": False},
            ],
            gap=10,
        )
        by_id = {item["widget_id"]: item for item in packed}
        self.assertEqual(by_id["material_widget"]["offset"], 0)
        self.assertEqual(by_id["turn_indicator"]["offset"], 140)
        self.assertEqual(by_id["castling_rights_widget"]["offset"], 170)

    def test_place_widget_can_attach_to_the_center(self) -> None:
        layout = place_widget(default_layout(), "material_widget", "right", 0, "center")
        self.assertEqual(layout["material_widget"]["align"], "center")
        self.assertEqual(widgets_on_side(layout, "right", "center"), ["material_widget"])
        self.assertEqual(widgets_on_side(layout, "right", "start"), ["game_tags_widget"])
        layout = place_widget(layout, "evaluation_bar", "top", 0, "center")
        self.assertEqual(layout["evaluation_bar"]["side"], "top")
        self.assertEqual(layout["evaluation_bar"]["align"], "center")

    def test_pack_aligned_side_centers_the_middle_group(self) -> None:
        packed = pack_aligned_side(
            300,
            [{"widget_id": "material_widget", "along_size": 40, "stretch": False}],
            [{"widget_id": "castling_rights_widget", "along_size": 30, "stretch": False}],
            gap=10,
            center_items=[{"widget_id": "game_tags_widget", "along_size": 50, "stretch": False}],
        )
        by_id = {item["widget_id"]: item for item in packed}
        self.assertEqual(by_id["material_widget"]["offset"], 0)
        self.assertEqual(by_id["game_tags_widget"]["offset"], 125)
        self.assertEqual(by_id["castling_rights_widget"]["offset"], 270)

        alone = pack_aligned_side(
            200,
            [],
            [],
            gap=10,
            center_items=[{"widget_id": "turn_indicator", "along_size": 20, "stretch": False}],
        )
        self.assertEqual(alone[0]["offset"], 90)

    def test_default_layout_is_recognized(self) -> None:
        self.assertTrue(is_default_layout(None))
        self.assertTrue(is_default_layout(default_layout()))
