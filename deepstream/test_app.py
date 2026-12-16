import json
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from time import monotonic
from urllib.request import urlopen

from app import DEFAULTS, EFFECTS, SEGMENTATION, Preview, find_camera, validate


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

    def test_first_camera_wins_regardless_of_name(self):
        self.add_node("video0", "Webcam 5500", 0)
        self.add_node("video2", "Reachy Mini", 0)
        self.assertEqual(find_camera(self.root), "/dev/video0")

    def test_skips_metadata_and_sorts_numerically(self):
        self.add_node("video1", "USB metadata", 1)
        self.add_node("video10", "Second camera", 0)
        self.add_node("video2", "First camera", 0)
        self.assertEqual(find_camera(self.root), "/dev/video2")

    def test_missing_camera(self):
        with self.assertRaisesRegex(RuntimeError, "No camera"):
            find_camera(self.root)


class SettingsTest(unittest.TestCase):
    def test_accepts_full_strength_and_zoom(self):
        settings = {"effect": "Neon", "strength": 100, "zoom": 3, "mirror": True}
        self.assertEqual(validate(settings), settings)

    def test_segmentation_requires_a_loaded_model(self):
        for effect in SEGMENTATION:
            with self.subTest(effect=effect), self.assertRaises(ValueError):
                validate(DEFAULTS | {"effect": effect}, EFFECTS)

    def test_segmentation_accepts_zero_opacity(self):
        settings = DEFAULTS | {"effect": "People", "strength": 0}
        self.assertEqual(validate(settings, EFFECTS + SEGMENTATION), settings)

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


class PreviewTest(unittest.TestCase):
    def status(self, frame):
        with ThreadingHTTPServer(("127.0.0.1", 0), Preview) as server:
            server.frame = frame
            server.startup = "Building the TensorRT engine"
            server.started = monotonic() - 5
            thread = Thread(target=server.handle_request, daemon=True)
            thread.start()
            url = f"http://127.0.0.1:{server.server_port}/status"
            with urlopen(url, timeout=3) as response:
                state = json.load(response)
            thread.join(timeout=3)
            return state

    def test_status_explains_the_wait_before_the_first_frame(self):
        self.assertEqual(
            self.status(None),
            {"ready": False, "message": "Building the TensorRT engine", "seconds": 5},
        )

    def test_status_is_ready_after_the_first_frame(self):
        self.assertTrue(self.status(b"jpeg")["ready"])

    def test_browser_can_load_camera_icon(self):
        with ThreadingHTTPServer(("127.0.0.1", 0), Preview) as server:
            thread = Thread(target=server.handle_request, daemon=True)
            thread.start()
            with urlopen(
                f"http://127.0.0.1:{server.server_port}/favicon.ico", timeout=3
            ) as response:
                self.assertEqual(response.headers.get_content_type(), "image/svg+xml")
                self.assertIn(b"<svg", response.read())
            thread.join(timeout=3)
