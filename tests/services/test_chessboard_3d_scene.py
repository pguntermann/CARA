"""3D chessboard camera, square placement, and piece orientation."""

from __future__ import annotations

import unittest

import chess

from app.config.config_loader import ConfigLoader
from app.services.chessboard_3d_scene import (
    board_3d_config,
    camera_from_config,
    coordinate_labels,
    interpolate_point,
    piece_model_filename,
    piece_yaw_degrees,
    square_center,
    square_center_for_square,
    square_centers,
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
