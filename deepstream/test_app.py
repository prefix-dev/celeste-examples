import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from app import find_camera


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
