"""GLB chess-piece mesh loading."""

from __future__ import annotations

import json
import struct
import tempfile
import unittest
import zlib
from pathlib import Path

from app.services.glb_mesh_loader import load_glb_mesh
from app.utils.path_resolver import get_app_resource_path


def _png_rgba(width: int, height: int, rgba: bytes) -> bytes:
    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    raw = b"".join(b"\x00" + rgba * width for _ in range(height))
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(raw, 9))
        + chunk(b"IEND", b"")
    )


def _write_glb_with_albedo(path: Path) -> None:
    positions = struct.pack("<9f", 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0, 0.0)
    indices = struct.pack("<3H", 0, 1, 2)
    albedo = _png_rgba(1, 1, bytes((200, 40, 40, 255)))
    blob = positions + indices + albedo
    doc = {
        "asset": {"version": "2.0"},
        "buffers": [{"byteLength": len(blob)}],
        "bufferViews": [
            {"buffer": 0, "byteOffset": 0, "byteLength": len(positions), "target": 34962},
            {"buffer": 0, "byteOffset": len(positions), "byteLength": len(indices), "target": 34963},
            {"buffer": 0, "byteOffset": len(positions) + len(indices), "byteLength": len(albedo)},
        ],
        "accessors": [
            {
                "bufferView": 0,
                "componentType": 5126,
                "count": 3,
                "type": "VEC3",
                "max": [1.0, 1.0, 0.0],
                "min": [0.0, 0.0, 0.0],
            },
            {"bufferView": 1, "componentType": 5123, "count": 3, "type": "SCALAR"},
        ],
        "images": [{"bufferView": 2, "mimeType": "image/png", "name": "albedo"}],
        "textures": [{"source": 0}],
        "materials": [{"pbrMetallicRoughness": {"baseColorTexture": {"index": 0}}}],
        "meshes": [{"primitives": [{"attributes": {"POSITION": 0}, "indices": 1, "material": 0}]}],
    }
    json_bytes = json.dumps(doc, separators=(",", ":")).encode("utf-8")
    json_bytes += b" " * ((4 - (len(json_bytes) % 4)) % 4)
    bin_padded = blob + (b"\x00" * ((4 - (len(blob) % 4)) % 4))
    total = 12 + 8 + len(json_bytes) + 8 + len(bin_padded)
    path.write_bytes(
        struct.pack("<4sII", b"glTF", 2, total)
        + struct.pack("<I4s", len(json_bytes), b"JSON")
        + json_bytes
        + struct.pack("<I4s", len(bin_padded), b"BIN\x00")
        + bin_padded
    )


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

    def test_loads_knight_white_without_albedo(self) -> None:
        path = get_app_resource_path("app/resources/chesspieces_3d/knight_white.glb")
        mesh = load_glb_mesh(path, fallback_color=(0.82, 0.82, 0.80))
        self.assertIsNone(mesh.albedo_png)
        self.assertIsNotNone(mesh.normal_png)
        self.assertTrue(mesh.normal_png.startswith(b"\x89PNG"))
        self.assertGreater(len(mesh.uvs), 0)
        self.assertEqual(len(mesh.tangents), (len(mesh.positions) // 3) * 4)
        self._assert_tangents_perpendicular(mesh)

    def test_loads_albedo_when_present(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "albedo.glb"
            _write_glb_with_albedo(path)
            mesh = load_glb_mesh(path)
        self.assertIsNotNone(mesh.albedo_png)
        assert mesh.albedo_png is not None
        self.assertTrue(mesh.albedo_png.startswith(b"\x89PNG"))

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
