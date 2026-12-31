"""Sanitize and merge helpers for persisted database column layouts."""

from __future__ import annotations

import unittest

from app.services.database_table_columns import (
    merge_dynamic_column_prefs,
    sanitize_layout_for_persist,
)


class TestDatabaseTableColumnsPersist(unittest.TestCase):
    def test_sanitize_hides_system_columns(self) -> None:
        layout = {
            "columns": {
                "col_num": {"visible": True, "width": 40},
                "col_file_num": {"visible": True, "width": 20},
            },
            "column_order": ["col_num", "col_file_num"],
        }
        cleaned = sanitize_layout_for_persist(layout)
        self.assertFalse(cleaned["columns"]["col_file_num"]["visible"])

    def test_merge_keeps_previous_dynamic_headers(self) -> None:
        captured = {
            "columns": {"col_white": {"visible": True, "width": 120}},
            "column_order": ["col_white"],
        }
        previous = {
            "columns": {
                "col_white": {"visible": True, "width": 120},
                "hdr_Annotator": {"visible": True, "width": 90},
            },
            "column_order": ["col_white", "hdr_Annotator"],
        }
        merged = merge_dynamic_column_prefs(captured, previous)
        self.assertIn("hdr_Annotator", merged["columns"])
        self.assertTrue(merged["columns"]["hdr_Annotator"]["visible"])
