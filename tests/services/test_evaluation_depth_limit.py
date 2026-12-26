"""Optional max-depth stop for the evaluation engine."""

from __future__ import annotations

import os
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtWidgets import QApplication

from app.services.evaluation_engine_service import EvaluationEngineThread
from app.services.engine_configuration_service import EngineConfigurationService, TaskType
from app.config.config_loader import ConfigLoader


class _FakeUci:
    def __init__(self) -> None:
        self.commands: list[tuple[int, int]] = []

    def is_process_alive(self) -> bool:
        return True

    def start_search(self, depth: int = 0, movetime: int = 0) -> bool:
        self.commands.append((depth, movetime))
        return True

    def stop_search(self) -> bool:
        return True


class TestEvaluationDepthLimit(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._app = QApplication.instance() or QApplication([])

    def _thread(self, max_depth: int) -> EvaluationEngineThread:
        thread = EvaluationEngineThread(Path("engine"), max_depth=max_depth, movetime=0)
        thread.uci = _FakeUci()
        return thread

    def test_zero_depth_starts_an_unlimited_search(self) -> None:
        thread = self._thread(0)
        self.assertTrue(thread._begin_search())
        self.assertEqual(thread.uci.commands, [(0, 0)])
        thread._search_active = True
        thread._handle_bestmove()
        self.assertFalse(thread._stopped_at_max_depth)

    def test_positive_depth_is_sent_to_the_engine(self) -> None:
        thread = self._thread(18)
        self.assertTrue(thread._begin_search())
        self.assertEqual(thread.uci.commands, [(18, 0)])

    def test_bestmove_at_max_depth_stops_until_the_position_changes(self) -> None:
        thread = self._thread(12)
        thread._begin_search()
        thread._current_depth = 12
        reached: list[int] = []
        thread.depth_limit_reached.connect(reached.append)

        thread._handle_bestmove()

        self.assertTrue(thread._stopped_at_max_depth)
        self.assertFalse(thread._search_active)
        self.assertEqual(reached, [12])

    def test_restart_search_starts_the_same_position_again(self) -> None:
        thread = self._thread(8)
        thread.current_fen = "start"
        thread._begin_search()
        thread._stopped_at_max_depth = True
        thread._search_active = False
        thread.restart_search()
        self.assertEqual(thread.uci.commands, [(8, 0), (8, 0)])
        self.assertTrue(thread._search_active)
        self.assertFalse(thread._stopped_at_max_depth)

    def test_bestmove_from_a_stopped_previous_search_is_ignored(self) -> None:
        thread = self._thread(12)
        thread._begin_search()
        thread._discard_next_bestmove = True
        thread._search_active = True
        reached: list[int] = []
        thread.depth_limit_reached.connect(reached.append)

        thread._handle_bestmove()

        self.assertFalse(thread._stopped_at_max_depth)
        self.assertEqual(reached, [])

    def test_evaluation_default_depth_is_25(self) -> None:
        config = ConfigLoader().load()
        service = EngineConfigurationService(config)
        defaults = service.get_recommended_defaults(TaskType.EVALUATION)
        self.assertEqual(defaults["depth"], 25)

    def test_evaluation_depth_is_kept_by_parameter_parsing(self) -> None:
        config = ConfigLoader().load()
        service = EngineConfigurationService(config)
        result = service.validate_parameters(
            TaskType.EVALUATION,
            {"threads": 1, "depth": 16, "movetime": 0},
        )
        depth_warnings = [issue for issue in result.issues if issue.parameter == "depth"]
        self.assertEqual(depth_warnings, [])
