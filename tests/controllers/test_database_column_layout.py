"""Database controller owns column-layout persistence."""

from __future__ import annotations

import unittest

from app.controllers.database_controller import DatabaseController
from app.services.database_table_columns import default_database_table_columns
from app.services.user_settings_service import UserSettingsService


class TestDatabaseColumnLayoutController(unittest.TestCase):
    def setUp(self) -> None:
        self._settings = UserSettingsService.get_instance()
        self._previous_global = self._settings.get_database_table_columns()
        self._previous_by_path = self._settings.get_model().get_database_table_columns_by_path()
        self.controller = DatabaseController({})

    def tearDown(self) -> None:
        self._settings.set_database_table_columns(self._previous_global)
        self._settings.get_model().set_database_table_columns_by_path(self._previous_by_path)

    def test_save_and_restore_global_layout(self) -> None:
        captured = default_database_table_columns()
        captured["columns"]["col_white"]["width"] = 222
        saved = self.controller.save_global_column_layout(captured)
        loaded = self.controller.get_column_layout("clipboard")
        self.assertEqual(saved["columns"]["col_white"]["width"], 222)
        self.assertEqual(loaded["columns"]["col_white"]["width"], 222)

        self.controller.restore_default_column_layout()
        restored = self.controller.get_column_layout("clipboard")
        self.assertNotEqual(restored["columns"]["col_white"]["width"], 222)

    def test_file_override_round_trip(self) -> None:
        path = r"C:\games\sample.pgn"
        captured = default_database_table_columns()
        captured["columns"]["col_black"]["width"] = 188
        self.controller.save_file_column_layout(path, captured)
        self.assertTrue(self.controller.has_file_column_layout(path))
        loaded = self.controller.get_column_layout(path)
        self.assertEqual(loaded["columns"]["col_black"]["width"], 188)
        self.controller.remove_file_column_layout(path)
        self.assertFalse(self.controller.has_file_column_layout(path))
