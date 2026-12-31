"""GLB chess-piece mesh loading."""

from __future__ import annotations

import unittest
from pathlib import Path

from app.services.glb_mesh_loader import load_glb_mesh
from app.utils.path_resolver import get_app_resource_path


class TestGlbMeshLoader(unittest.TestCase):
    def test_loads_pawn_white_mesh(self) -> None:
        path = get_app_resource_path("app/resources/chesspieces_3d/pawn_white.glb")
        mesh = load_glb_mesh(path)
        self.assertGreater(len(mesh.positions), 0)
        self.assertEqual(len(mesh.positions), len(mesh.normals))
        self.assertEqual(len(mesh.uvs) // 2, len(mesh.positions) // 3)
        self.assertGreater(len(mesh.indices), 0)
        self.assertEqual(len(mesh.indices) % 3, 0)
        self.assertGreater(mesh.base_color[0], 0.5)
        self.assertIsNotNone(mesh.normal_png)
        self.assertTrue(mesh.normal_png.startswith(b"\x89PNG"))
        self.assertEqual(len(mesh.tangents), (len(mesh.positions) // 3) * 4)
        self._assert_tangents_perpendicular(mesh)

    def test_loads_knight_white_albedo(self) -> None:
        path = get_app_resource_path("app/resources/chesspieces_3d/knight_white.glb")
        mesh = load_glb_mesh(path, fallback_color=(0.82, 0.82, 0.80))
        self.assertIsNotNone(mesh.albedo_png)
        self.assertTrue(mesh.albedo_png.startswith(b"\x89PNG"))
        self.assertIsNotNone(mesh.normal_png)
        self.assertTrue(mesh.normal_png.startswith(b"\x89PNG"))
        self.assertGreater(len(mesh.uvs), 0)
        self.assertEqual(len(mesh.tangents), (len(mesh.positions) // 3) * 4)
        self._assert_tangents_perpendicular(mesh)

    def _assert_tangents_perpendicular(self, mesh) -> None:
        vertex_count = len(mesh.positions) // 3
        for i in range(vertex_count):
            nx, ny, nz = mesh.normals[i * 3 : i * 3 + 3]
            tx, ty, tz, handed = mesh.tangents[i * 4 : i * 4 + 4]
            self.assertAlmostEqual(nx * tx + ny * ty + nz * tz, 0.0, places=4)
            self.assertAlmostEqual(tx * tx + ty * ty + tz * tz, 1.0, places=4)
            self.assertIn(handed, (1.0, -1.0))

    def test_missing_file_raises(self) -> None:
        with self.assertRaises((OSError, ValueError)):
            load_glb_mesh(Path("missing_piece.glb"))
