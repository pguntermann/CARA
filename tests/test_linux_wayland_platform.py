"""Frozen Linux Wayland sessions prefer the xcb Qt platform plugin."""

from __future__ import annotations

import os
import sys
import unittest
from unittest.mock import patch

import cara


class TestLinuxWaylandPlatform(unittest.TestCase):
    def test_wayland_session_type_is_detected(self) -> None:
        with patch.dict(os.environ, {"XDG_SESSION_TYPE": "wayland", "WAYLAND_DISPLAY": ""}, clear=False):
            self.assertTrue(cara._linux_session_is_wayland())

    def test_wayland_display_is_detected_without_session_type(self) -> None:
        with patch.dict(os.environ, {"XDG_SESSION_TYPE": "", "WAYLAND_DISPLAY": "wayland-0"}, clear=False):
            self.assertTrue(cara._linux_session_is_wayland())

    def test_x11_session_is_not_treated_as_wayland(self) -> None:
        with patch.dict(os.environ, {"XDG_SESSION_TYPE": "x11", "WAYLAND_DISPLAY": ""}, clear=False):
            self.assertFalse(cara._linux_session_is_wayland())

    def test_frozen_kde_wayland_prefers_xcb(self) -> None:
        env = {
            "XDG_SESSION_TYPE": "wayland",
            "XDG_CURRENT_DESKTOP": "KDE",
            "WAYLAND_DISPLAY": "wayland-0",
        }
        with patch.object(sys, "frozen", True, create=True), patch.object(
            sys, "platform", "linux"
        ), patch.dict(os.environ, env, clear=False), patch(
            "ctypes.util.find_library", return_value="libxkbcommon-x11.so.0"
        ):
            os.environ.pop("QT_QPA_PLATFORM", None)
            cara._configure_linux_frozen_runtime()
            self.assertEqual(os.environ.get("QT_QPA_PLATFORM"), "xcb")

    def test_existing_platform_override_is_preserved(self) -> None:
        env = {
            "XDG_SESSION_TYPE": "wayland",
            "XDG_CURRENT_DESKTOP": "GNOME",
            "WAYLAND_DISPLAY": "wayland-0",
            "QT_QPA_PLATFORM": "wayland",
        }
        with patch.object(sys, "frozen", True, create=True), patch.object(
            sys, "platform", "linux"
        ), patch.dict(os.environ, env, clear=False), patch(
            "ctypes.util.find_library", return_value="libxkbcommon-x11.so.0"
        ):
            cara._configure_linux_frozen_runtime()
            self.assertEqual(os.environ.get("QT_QPA_PLATFORM"), "wayland")


if __name__ == "__main__":
    unittest.main()
