import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from app import DEFAULTS, find_camera, validate


class CameraTest(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)

    def add_node(self, node, name, index):
        path = self.root / node
        path.mkdir()
        (path / "name").write_text(name + "\n")
        (path / "index").write_text(f"{index}\n")

    def test_selects_reachy_capture_node(self):
        self.add_node("video0", "Other webcam", 0)
        self.add_node("video1", "Reachy Mini Camera: Reachy Mini", 1)
        self.add_node("video2", "Reachy Mini Camera: Reachy Mini", 0)
        self.assertEqual(find_camera(self.root), "/dev/video2")

    def test_never_falls_back_to_another_camera(self):
        self.add_node("video0", "Other webcam", 0)
        with self.assertRaisesRegex(RuntimeError, "Reachy Mini"):
            find_camera(self.root)


class SettingsTest(unittest.TestCase):
    def test_accepts_full_strength_and_zoom(self):
        settings = {"effect": "Neon", "strength": 100, "zoom": 3, "mirror": True}
        self.assertEqual(validate(settings), settings)

    def test_rejects_bad_controls(self):
        for bad in [
            {"effect": "Unknown"},
            {"strength": -1},
            {"strength": 101},
            {"zoom": 0},
            {"zoom": float("nan")},
            {"mirror": 1},
            {"other": True},
        ]:
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                validate(DEFAULTS | bad)
