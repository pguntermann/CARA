"""3D chessboard camera, square placement, and piece orientation."""

from __future__ import annotations

import unittest

import chess

from app.config.config_loader import ConfigLoader
from app.services.chessboard_3d_scene import (
    arrows_from_config,
    board_3d_config,
    build_arrow_mesh,
    build_board_top_mesh,
    build_disk_mesh,
    build_ribbon_mesh,
    camera_from_config,
    coordinate_labels,
    interpolate_point,
    interpolate_rgb,
    sample_trajectory_segment,
    iter_drawn_pieces,
    piece_model_filename,
    piece_model_matrix,
    piece_yaw_degrees,
    planar_shadow_matrix,
    shadows_from_config,
    square_center,
    trajectories_from_config,
    trajectory_fade_factor,
    square_center_for_square,
    square_centers,
    transform_point,
)


class TestChessBoard3DScene(unittest.TestCase):
    def test_square_centers_cover_the_board(self) -> None:
        squares = square_centers(1.0, flipped=False)
        self.assertEqual(len(squares), 64)
        a1 = square_center(0, 0, 1.0, flipped=False)
        h8 = square_center(7, 7, 1.0, flipped=False)
        self.assertAlmostEqual(a1[0], -3.5)
        self.assertAlmostEqual(a1[2], 3.5)
        self.assertAlmostEqual(h8[0], 3.5)
        self.assertAlmostEqual(h8[2], -3.5)

    def test_flip_mirrors_square_centers(self) -> None:
        a1 = square_center(0, 0, 1.0, flipped=True)
        self.assertAlmostEqual(a1[0], 3.5)
        self.assertAlmostEqual(a1[2], -3.5)

    def test_piece_slide_interpolates_between_squares(self) -> None:
        start = square_center_for_square(chess.E2, 1.0, flipped=False)
        end = square_center_for_square(chess.E4, 1.0, flipped=False)
        mid = interpolate_point(start, end, 0.5)
        self.assertAlmostEqual(start[0], end[0])
        self.assertAlmostEqual(mid[0], start[0])
        self.assertAlmostEqual(mid[2], (start[2] + end[2]) / 2.0)
        self.assertEqual(interpolate_point(start, end, 0.0), start)
        self.assertEqual(interpolate_point(start, end, 1.0), end)

    def test_camera_zoom_stays_within_limits(self) -> None:
        config = ConfigLoader().load()
        camera = camera_from_config(board_3d_config(config))
        start = camera.distance
        camera.zoom(100.0)
        self.assertEqual(camera.distance, camera.min_distance)
        camera.zoom(-100.0)
        self.assertEqual(camera.distance, camera.max_distance)
        camera.distance = start
        camera.rotate(10.0, 0.0)
        self.assertNotEqual(camera.yaw_degrees, 0.0)
        self.assertEqual(camera.framed_distance(1.0), camera.distance)
        self.assertEqual(camera.framed_distance(1.5), camera.distance)
        self.assertAlmostEqual(camera.framed_distance(0.5), camera.distance / 0.5)

    def test_knight_yaw_follows_color_and_flip(self) -> None:
        white_knight = chess.Piece(chess.KNIGHT, chess.WHITE)
        black_knight = chess.Piece(chess.KNIGHT, chess.BLACK)
        self.assertEqual(piece_model_filename(white_knight), "knight_white.glb")
        self.assertEqual(
            piece_yaw_degrees(white_knight, False, 180.0, 180.0, True, 90.0, -90.0),
            180.0,
        )
        self.assertEqual(
            piece_yaw_degrees(black_knight, False, 180.0, 180.0, True, 90.0, -90.0),
            180.0,
        )
        self.assertEqual(
            piece_yaw_degrees(white_knight, True, 180.0, 180.0, True, 90.0, -90.0),
            180.0,
        )
        self.assertEqual(
            piece_yaw_degrees(white_knight, False, 180.0, 180.0, False, 90.0, -90.0),
            90.0,
        )
        self.assertEqual(
            piece_yaw_degrees(black_knight, False, 180.0, 180.0, False, 90.0, -90.0),
            -90.0,
        )
        self.assertEqual(
            piece_yaw_degrees(white_knight, True, 180.0, 180.0, False, 90.0, -90.0),
            270.0,
        )

    def test_coordinate_labels_follow_files_and_flip(self) -> None:
        labels = coordinate_labels(1.0, 0.28, 0.004, flipped=False)
        self.assertEqual(len(labels), 32)
        near_a = next(
            label
            for label in labels
            if label.text == "a" and label.center[2] > 0.0
        )
        near_rank_1 = next(
            label
            for label in labels
            if label.text == "1" and label.center[0] < 0.0
        )
        self.assertAlmostEqual(near_a.center[0], -3.5)
        self.assertGreater(near_a.center[2], 4.0)
        self.assertAlmostEqual(near_rank_1.center[2], 3.5)
        self.assertLess(near_rank_1.center[0], -4.0)

        flipped = coordinate_labels(1.0, 0.28, 0.004, flipped=True)
        flipped_a = next(
            label
            for label in flipped
            if label.text == "a" and label.center[2] < 0.0
        )
        self.assertAlmostEqual(flipped_a.center[0], 3.5)
        self.assertLess(flipped_a.center[2], -4.0)

    def test_planar_shadow_drops_a_point_onto_the_board(self) -> None:
        matrix = planar_shadow_matrix((0.0, -1.0, 0.0), 0.003)
        self.assertIsNotNone(matrix)
        shadowed = transform_point(matrix, (1.5, 2.0, -0.5))
        self.assertAlmostEqual(shadowed[0], 1.5)
        self.assertAlmostEqual(shadowed[1], 0.003)
        self.assertAlmostEqual(shadowed[2], -0.5)

    def test_planar_shadow_follows_the_light_direction(self) -> None:
        matrix = planar_shadow_matrix((1.0, -1.0, 0.0), 0.0)
        self.assertIsNotNone(matrix)
        shadowed = transform_point(matrix, (0.0, 2.0, 0.0))
        self.assertAlmostEqual(shadowed[0], 2.0)
        self.assertAlmostEqual(shadowed[1], 0.0)
        self.assertAlmostEqual(shadowed[2], 0.0)

    def test_planar_shadow_is_skipped_when_light_is_parallel_to_the_board(self) -> None:
        self.assertIsNone(planar_shadow_matrix((1.0, 0.0, 0.0), 0.0))

    def test_board_top_mesh_covers_the_frame_and_stays_above_the_squares(self) -> None:
        mesh = build_board_top_mesh(1.0, 0.28, 0.003)
        xs = mesh.positions[0::3]
        ys = mesh.positions[1::3]
        zs = mesh.positions[2::3]
        self.assertEqual(len(xs), 4)
        self.assertAlmostEqual(min(xs), -4.28)
        self.assertAlmostEqual(max(xs), 4.28)
        self.assertAlmostEqual(min(zs), -4.28)
        self.assertAlmostEqual(max(zs), 4.28)
        self.assertTrue(all(abs(y - 0.003) < 1e-9 for y in ys))
        self.assertTrue(all(n == 1.0 for n in mesh.normals[1::3]))

    def test_shadows_from_config_reads_style_values(self) -> None:
        config = ConfigLoader().load()
        shadows = shadows_from_config(board_3d_config(config))
        self.assertTrue(shadows.enabled)
        self.assertEqual(shadows.color, (0.0, 0.0, 0.0))
        self.assertGreater(shadows.opacity, 0.0)
        self.assertLessEqual(shadows.opacity, 1.0)
        self.assertGreater(shadows.lift, 0.0)

    def test_drawn_pieces_slide_instead_of_staying_on_the_destination(self) -> None:
        board = chess.Board()
        board.push(chess.Move.from_uci("e2e4"))
        pawn = chess.Piece(chess.PAWN, chess.WHITE)
        drawn = list(
            iter_drawn_pieces(
                board,
                [(pawn, chess.E2, chess.E4)],
                0.5,
                1.0,
                flipped=False,
            )
        )
        squares = [
            (piece.piece_type, piece.color, position)
            for piece, position in drawn
            if piece.piece_type == chess.PAWN and piece.color == chess.WHITE
        ]
        e_pawns = [item for item in squares if abs(item[2][0] - 0.5) < 1e-9]
        self.assertEqual(len(e_pawns), 1)
        start = square_center_for_square(chess.E2, 1.0, flipped=False)
        end = square_center_for_square(chess.E4, 1.0, flipped=False)
        mid = interpolate_point(start, end, 0.5)
        self.assertAlmostEqual(e_pawns[0][2][0], mid[0])
        self.assertAlmostEqual(e_pawns[0][2][2], mid[2])

    def test_arrow_mesh_runs_from_start_square_to_end_square(self) -> None:
        start = square_center_for_square(chess.E2, 1.0, flipped=False)
        end = square_center_for_square(chess.E4, 1.0, flipped=False)
        mesh = build_arrow_mesh(start, end, 0.10, 0.22, 0.26, 0.014)
        self.assertIsNotNone(mesh)
        assert mesh is not None
        ys = mesh.positions[1::3]
        self.assertTrue(all(abs(y - 0.014) < 1e-9 for y in ys))
        tip = mesh.positions[12:15]
        self.assertAlmostEqual(tip[0], end[0])
        self.assertAlmostEqual(tip[2], end[2])
        shaft_z = mesh.positions[2]
        self.assertAlmostEqual(shaft_z, start[2], places=5)

    def test_arrow_settings_load_from_theme(self) -> None:
        settings = arrows_from_config(board_3d_config(ConfigLoader().load()))
        self.assertGreater(settings.shaft_width, 0.0)
        self.assertGreater(settings.head_length, 0.0)
        self.assertGreater(settings.lift, 0.0)

    def test_trajectory_ribbon_and_disk_lie_on_the_board_plane(self) -> None:
        start = square_center_for_square(chess.G1, 1.0, flipped=False)
        end = square_center_for_square(chess.F3, 1.0, flipped=False)
        ribbon = build_ribbon_mesh([start, end], 0.08, 0.016)
        disk = build_disk_mesh(start, 0.12, 0.018, 12)
        self.assertIsNotNone(ribbon)
        self.assertIsNotNone(disk)
        assert ribbon is not None
        assert disk is not None
        self.assertTrue(all(abs(y - 0.016) < 1e-9 for y in ribbon.positions[1::3]))
        self.assertTrue(all(abs(y - 0.018) < 1e-9 for y in disk.positions[1::3]))
        hub = disk.positions[0:3]
        first = disk.positions[disk.indices[1] * 3 : disk.indices[1] * 3 + 3]
        second = disk.positions[disk.indices[2] * 3 : disk.indices[2] * 3 + 3]
        edge_a = (first[0] - hub[0], first[2] - hub[2])
        edge_b = (second[0] - hub[0], second[2] - hub[2])
        upward = edge_a[1] * edge_b[0] - edge_a[0] * edge_b[1]
        self.assertGreater(upward, 0.0)

    def test_bezier_trajectory_segment_leaves_the_straight_line(self) -> None:
        points = [
            square_center_for_square(chess.G1, 1.0, flipped=False),
            square_center_for_square(chess.F3, 1.0, flipped=False),
            square_center_for_square(chess.G5, 1.0, flipped=False),
        ]
        straight = sample_trajectory_segment(
            points, 0, use_straight=True, curve_factor=0.3, square_size=1.0, samples=8
        )
        curved = sample_trajectory_segment(
            points, 0, use_straight=False, curve_factor=0.3, square_size=1.0, samples=8
        )
        self.assertEqual(len(straight), 2)
        self.assertEqual(len(curved), 8)
        mid = curved[len(curved) // 2]
        start, end = points[0], points[1]
        line_dx = end[0] - start[0]
        line_dz = end[2] - start[2]
        length = (line_dx ** 2 + line_dz ** 2) ** 0.5
        offset = abs((mid[0] - start[0]) * line_dz - (mid[2] - start[2]) * line_dx) / length
        self.assertGreater(offset, 0.01)

    def test_trajectory_fade_and_theme_scales(self) -> None:
        self.assertEqual(trajectory_fade_factor(0), 0.0)
        self.assertAlmostEqual(trajectory_fade_factor(1), 1.0 / 3.0)
        self.assertEqual(trajectory_fade_factor(3), 1.0)
        self.assertEqual(interpolate_rgb((0, 100, 255), (100, 150, 255), 0.0), (0, 100, 255))
        settings = trajectories_from_config(board_3d_config(ConfigLoader().load()))
        self.assertGreater(settings.lift, 0.0)
        self.assertGreater(settings.line_width_scale, 0.0)
        self.assertGreater(settings.marker_radius_scale, 0.0)
        self.assertGreaterEqual(settings.curve_samples, 2)

    def test_piece_model_matrix_places_and_scales_a_piece(self) -> None:
        matrix = piece_model_matrix(1.5, 0.0, -2.0, 0.0, 2.0)
        placed = transform_point(matrix, (0.5, 0.25, 0.0))
        self.assertAlmostEqual(placed[0], 2.5)
        self.assertAlmostEqual(placed[1], 0.5)
        self.assertAlmostEqual(placed[2], -2.0)
