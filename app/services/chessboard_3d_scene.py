"""Camera, board mesh, and piece placement for the 3D chessboard."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Dict, Iterable, List, Sequence, Tuple

import chess


Rgb = Tuple[float, float, float]


@dataclass
class OrbitCamera:
    """Orbit camera looking at the board center."""

    yaw_degrees: float
    pitch_degrees: float
    distance: float
    min_distance: float
    max_distance: float
    rotate_sensitivity: float
    zoom_step: float
    wheel_zoom_step: float
    fov_degrees: float
    near_plane: float
    far_plane: float
    min_pitch_degrees: float
    max_pitch_degrees: float

    def rotate(self, dx: float, dy: float) -> None:
        self.yaw_degrees = (self.yaw_degrees + dx * self.rotate_sensitivity) % 360.0
        pitch = self.pitch_degrees + dy * self.rotate_sensitivity
        self.pitch_degrees = max(self.min_pitch_degrees, min(self.max_pitch_degrees, pitch))

    def zoom(self, steps: float, *, wheel: bool = False) -> None:
        delta = self.wheel_zoom_step if wheel else self.zoom_step
        self.distance = max(
            self.min_distance,
            min(self.max_distance, self.distance - steps * delta),
        )

    def eye(self) -> Tuple[float, float, float]:
        yaw = math.radians(self.yaw_degrees)
        pitch = math.radians(self.pitch_degrees)
        cos_pitch = math.cos(pitch)
        return (
            self.distance * math.sin(yaw) * cos_pitch,
            self.distance * math.sin(pitch),
            self.distance * math.cos(yaw) * cos_pitch,
        )


@dataclass(frozen=True)
class MeshBuffers:
    positions: Tuple[float, ...]
    normals: Tuple[float, ...]
    indices: Tuple[int, ...]


@dataclass(frozen=True)
class BoardSquare:
    file_index: int
    rank_index: int
    light: bool
    center: Tuple[float, float, float]


@dataclass(frozen=True)
class CoordinateLabel:
    """One file or rank label lying on the 3D board frame."""

    text: str
    glyph_index: int
    center: Tuple[float, float, float]
    right: Tuple[float, float, float]
    up: Tuple[float, float, float]


_COORDINATE_GLYPHS = "abcdefgh12345678"


def board_3d_config(config: Dict[str, Any]) -> Dict[str, Any]:
    board = (
        config.get("ui", {})
        .get("panels", {})
        .get("main", {})
        .get("board", {})
    )
    section = board.get("board_3d", {})
    return section if isinstance(section, dict) else {}


def rgb_from_config(value: Any, fallback: Sequence[int]) -> Rgb:
    src = value if isinstance(value, (list, tuple)) and len(value) >= 3 else fallback
    return (float(src[0]) / 255.0, float(src[1]) / 255.0, float(src[2]) / 255.0)


def camera_from_config(cfg: Dict[str, Any]) -> OrbitCamera:
    cam = cfg.get("camera", {}) if isinstance(cfg.get("camera"), dict) else {}
    return OrbitCamera(
        yaw_degrees=float(cam["default_yaw_degrees"]),
        pitch_degrees=float(cam["default_pitch_degrees"]),
        distance=float(cam["default_distance"]),
        min_distance=float(cam["min_distance"]),
        max_distance=float(cam["max_distance"]),
        rotate_sensitivity=float(cam["rotate_sensitivity"]),
        zoom_step=float(cam["zoom_step"]),
        wheel_zoom_step=float(cam["wheel_zoom_step"]),
        fov_degrees=float(cam["fov_degrees"]),
        near_plane=float(cam["near_plane"]),
        far_plane=float(cam["far_plane"]),
        min_pitch_degrees=float(cam["min_pitch_degrees"]),
        max_pitch_degrees=float(cam["max_pitch_degrees"]),
    )


def square_centers(square_size: float, flipped: bool) -> List[BoardSquare]:
    squares: List[BoardSquare] = []
    half = 3.5 * square_size
    for rank in range(8):
        for file_index in range(8):
            draw_file = 7 - file_index if flipped else file_index
            draw_rank = 7 - rank if flipped else rank
            x = draw_file * square_size - half
            z = half - draw_rank * square_size
            squares.append(
                BoardSquare(
                    file_index=file_index,
                    rank_index=rank,
                    light=((file_index + rank) % 2 == 1),
                    center=(x, 0.0, z),
                )
            )
    return squares


def square_center(file_index: int, rank_index: int, square_size: float, flipped: bool) -> Tuple[float, float, float]:
    for square in square_centers(square_size, flipped):
        if square.file_index == file_index and square.rank_index == rank_index:
            return square.center
    raise KeyError((file_index, rank_index))


def square_center_for_square(
    square: int,
    square_size: float,
    flipped: bool,
) -> Tuple[float, float, float]:
    """World-space center of a python-chess square."""
    return square_center(
        chess.square_file(square),
        chess.square_rank(square),
        square_size,
        flipped,
    )


def interpolate_point(
    start: Tuple[float, float, float],
    end: Tuple[float, float, float],
    progress: float,
) -> Tuple[float, float, float]:
    """Linear interpolation between two board points."""
    t = max(0.0, min(1.0, float(progress)))
    return (
        start[0] + (end[0] - start[0]) * t,
        start[1] + (end[1] - start[1]) * t,
        start[2] + (end[2] - start[2]) * t,
    )


def build_square_mesh(square_size: float, thickness: float) -> MeshBuffers:
    """Unit square centered at origin, top at y=0, extruded downward."""
    h = square_size / 2.0
    y0 = 0.0
    y1 = -abs(thickness)
    corners = (
        (-h, y0, -h),
        (h, y0, -h),
        (h, y0, h),
        (-h, y0, h),
        (-h, y1, -h),
        (h, y1, -h),
        (h, y1, h),
        (-h, y1, h),
    )
    faces = (
        (0, 1, 2, 3, (0.0, 1.0, 0.0)),
        (4, 7, 6, 5, (0.0, -1.0, 0.0)),
        (0, 4, 5, 1, (0.0, 0.0, -1.0)),
        (3, 2, 6, 7, (0.0, 0.0, 1.0)),
        (0, 3, 7, 4, (-1.0, 0.0, 0.0)),
        (1, 5, 6, 2, (1.0, 0.0, 0.0)),
    )
    positions: List[float] = []
    normals: List[float] = []
    indices: List[int] = []
    for a, b, c, d, normal in faces:
        base = len(positions) // 3
        for idx in (a, b, c, d):
            positions.extend(corners[idx])
            normals.extend(normal)
        indices.extend((base, base + 1, base + 2, base, base + 2, base + 3))
    return MeshBuffers(tuple(positions), tuple(normals), tuple(indices))


def coordinate_labels(
    square_size: float,
    frame_width: float,
    lift: float,
    flipped: bool,
) -> List[CoordinateLabel]:
    """Place file and rank labels on all four frame edges.

    Each edge is oriented for a viewer standing outside that edge, so the
    nearest labels stay upright as the camera orbits the board.
    """
    edge = 4.0 * square_size + frame_width * 0.5
    y = float(lift)
    labels: List[CoordinateLabel] = []
    for file_index in range(8):
        x = square_center(file_index, 0, square_size, flipped)[0]
        text = chr(ord("a") + file_index)
        glyph = _COORDINATE_GLYPHS.index(text)
        labels.append(
            CoordinateLabel(text, glyph, (x, y, edge), (1.0, 0.0, 0.0), (0.0, 0.0, -1.0))
        )
        labels.append(
            CoordinateLabel(text, glyph, (x, y, -edge), (-1.0, 0.0, 0.0), (0.0, 0.0, 1.0))
        )
    for rank_index in range(8):
        z = square_center(0, rank_index, square_size, flipped)[2]
        text = str(rank_index + 1)
        glyph = _COORDINATE_GLYPHS.index(text)
        labels.append(
            CoordinateLabel(text, glyph, (-edge, y, z), (0.0, 0.0, 1.0), (1.0, 0.0, 0.0))
        )
        labels.append(
            CoordinateLabel(text, glyph, (edge, y, z), (0.0, 0.0, -1.0), (-1.0, 0.0, 0.0))
        )
    return labels


def build_coordinate_mesh(labels: Sequence[CoordinateLabel], size: float) -> Tuple[MeshBuffers, Tuple[float, ...]]:
    """Build textured quads for coordinate labels and their atlas UVs."""
    half = float(size) * 0.5
    glyph_count = float(len(_COORDINATE_GLYPHS))
    positions: List[float] = []
    normals: List[float] = []
    uvs: List[float] = []
    indices: List[int] = []
    for label in labels:
        cx, cy, cz = label.center
        rx, ry, rz = label.right
        ux, uy, uz = label.up
        corners = (
            (cx - rx * half - ux * half, cy - ry * half - uy * half, cz - rz * half - uz * half),
            (cx + rx * half - ux * half, cy + ry * half - uy * half, cz + rz * half - uz * half),
            (cx + rx * half + ux * half, cy + ry * half + uy * half, cz + rz * half + uz * half),
            (cx - rx * half + ux * half, cy - ry * half + uy * half, cz - rz * half + uz * half),
        )
        u0 = label.glyph_index / glyph_count
        u1 = (label.glyph_index + 1) / glyph_count
        # GL v=0 samples the top of the atlas image.
        corner_uvs = ((u0, 1.0), (u1, 1.0), (u1, 0.0), (u0, 0.0))
        base = len(positions) // 3
        for corner, uv in zip(corners, corner_uvs):
            positions.extend(corner)
            normals.extend((0.0, 1.0, 0.0))
            uvs.extend(uv)
        indices.extend((base, base + 1, base + 2, base, base + 2, base + 3))
    return MeshBuffers(tuple(positions), tuple(normals), tuple(indices)), tuple(uvs)


def build_frame_mesh(square_size: float, thickness: float, frame_width: float) -> MeshBuffers:
    """Simple rectangular frame around the 8x8 board."""
    inner = 4.0 * square_size
    outer = inner + frame_width
    y0 = 0.0
    y1 = -abs(thickness)
    positions: List[float] = []
    normals: List[float] = []
    indices: List[int] = []

    def add_box(x0: float, x1: float, z0: float, z1: float) -> None:
        corners = (
            (x0, y0, z0),
            (x1, y0, z0),
            (x1, y0, z1),
            (x0, y0, z1),
            (x0, y1, z0),
            (x1, y1, z0),
            (x1, y1, z1),
            (x0, y1, z1),
        )
        faces = (
            (0, 1, 2, 3, (0.0, 1.0, 0.0)),
            (4, 7, 6, 5, (0.0, -1.0, 0.0)),
            (0, 4, 5, 1, (0.0, 0.0, -1.0)),
            (3, 2, 6, 7, (0.0, 0.0, 1.0)),
            (0, 3, 7, 4, (-1.0, 0.0, 0.0)),
            (1, 5, 6, 2, (1.0, 0.0, 0.0)),
        )
        for a, b, c, d, normal in faces:
            base = len(positions) // 3
            for idx in (a, b, c, d):
                positions.extend(corners[idx])
                normals.extend(normal)
            indices.extend((base, base + 1, base + 2, base, base + 2, base + 3))

    add_box(-outer, outer, -outer, -inner)
    add_box(-outer, outer, inner, outer)
    add_box(-outer, -inner, -inner, inner)
    add_box(inner, outer, -inner, inner)
    return MeshBuffers(tuple(positions), tuple(normals), tuple(indices))


_PIECE_FILES = {
    chess.PAWN: "pawn",
    chess.KNIGHT: "knight",
    chess.BISHOP: "bishop",
    chess.ROOK: "rook",
    chess.QUEEN: "queen",
    chess.KING: "king",
}


def piece_model_filename(piece: chess.Piece) -> str:
    color = "white" if piece.color == chess.WHITE else "black"
    return f"{_PIECE_FILES[piece.piece_type]}_{color}.glb"


def piece_yaw_degrees(
    piece: chess.Piece,
    flipped: bool,
    knight_yaw_white_degrees: float,
    knight_yaw_black_degrees: float,
    knights_face_left: bool,
    knight_straight_yaw_white_degrees: float,
    knight_straight_yaw_black_degrees: float,
) -> float:
    """Return the Y rotation that orients a piece on the board."""
    if piece.piece_type != chess.KNIGHT:
        return 180.0 if flipped else 0.0
    if knights_face_left:
        # 2D knights face screen-left in both board orientations.
        return knight_yaw_white_degrees if piece.color == chess.WHITE else knight_yaw_black_degrees
    yaw = (
        knight_straight_yaw_white_degrees
        if piece.color == chess.WHITE
        else knight_straight_yaw_black_degrees
    )
    if flipped:
        yaw += 180.0
    return yaw


def iter_board_pieces(board: chess.Board) -> Iterable[Tuple[chess.Piece, int, int]]:
    for square in chess.SQUARES:
        piece = board.piece_at(square)
        if piece is None:
            continue
        yield piece, chess.square_file(square), chess.square_rank(square)


def look_at_matrix(
    eye: Sequence[float],
    target: Sequence[float] = (0.0, 0.0, 0.0),
    up: Sequence[float] = (0.0, 1.0, 0.0),
) -> List[float]:
    """Return a column-major 4x4 view matrix."""
    ex, ey, ez = float(eye[0]), float(eye[1]), float(eye[2])
    tx, ty, tz = float(target[0]), float(target[1]), float(target[2])
    ux, uy, uz = float(up[0]), float(up[1]), float(up[2])
    fx, fy, fz = tx - ex, ty - ey, tz - ez
    fl = math.sqrt(fx * fx + fy * fy + fz * fz) or 1.0
    fx, fy, fz = fx / fl, fy / fl, fz / fl
    sx = fy * uz - fz * uy
    sy = fz * ux - fx * uz
    sz = fx * uy - fy * ux
    sl = math.sqrt(sx * sx + sy * sy + sz * sz) or 1.0
    sx, sy, sz = sx / sl, sy / sl, sz / sl
    ux = sy * fz - sz * fy
    uy = sz * fx - sx * fz
    uz = sx * fy - sy * fx
    return [
        sx, ux, -fx, 0.0,
        sy, uy, -fy, 0.0,
        sz, uz, -fz, 0.0,
        -(sx * ex + sy * ey + sz * ez),
        -(ux * ex + uy * ey + uz * ez),
        fx * ex + fy * ey + fz * ez,
        1.0,
    ]


def perspective_matrix(fov_degrees: float, aspect: float, near: float, far: float) -> List[float]:
    f = 1.0 / math.tan(math.radians(fov_degrees) / 2.0)
    aspect = max(aspect, 1e-6)
    return [
        f / aspect, 0.0, 0.0, 0.0,
        0.0, f, 0.0, 0.0,
        0.0, 0.0, (far + near) / (near - far), -1.0,
        0.0, 0.0, (2.0 * far * near) / (near - far), 0.0,
    ]


def translation_matrix(x: float, y: float, z: float) -> List[float]:
    return [
        1.0, 0.0, 0.0, 0.0,
        0.0, 1.0, 0.0, 0.0,
        0.0, 0.0, 1.0, 0.0,
        x, y, z, 1.0,
    ]


def scale_matrix(s: float) -> List[float]:
    return [
        s, 0.0, 0.0, 0.0,
        0.0, s, 0.0, 0.0,
        0.0, 0.0, s, 0.0,
        0.0, 0.0, 0.0, 1.0,
    ]


def rotation_y_matrix(degrees: float) -> List[float]:
    rad = math.radians(degrees)
    c, s = math.cos(rad), math.sin(rad)
    return [
        c, 0.0, -s, 0.0,
        0.0, 1.0, 0.0, 0.0,
        s, 0.0, c, 0.0,
        0.0, 0.0, 0.0, 1.0,
    ]


def multiply_matrices(a: Sequence[float], b: Sequence[float]) -> List[float]:
    out = [0.0] * 16
    for col in range(4):
        for row in range(4):
            out[col * 4 + row] = (
                a[0 * 4 + row] * b[col * 4 + 0]
                + a[1 * 4 + row] * b[col * 4 + 1]
                + a[2 * 4 + row] * b[col * 4 + 2]
                + a[3 * 4 + row] * b[col * 4 + 3]
            )
    return out
