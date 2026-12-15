"""Serve the latest DeepStream frame over Celeste's forwarded HTTP port."""

import io
import json
import os
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Condition, Thread

ICON = b"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32">
<rect width="32" height="32" rx="7" fill="#101413"/>
<path fill="#b7fa74" d="M4 10h6l2-3h8l2 3h6v15H4z"/>
<circle cx="16" cy="17" r="5" fill="#101413"/>
</svg>"""
EFFECTS = ["Original", "Neon", "Thermal", "Kaleidoscope", "Pixelate"]
DEFAULTS = {"effect": "Original", "strength": 100, "zoom": 1, "mirror": False}


def validate(settings):
    if (
        not isinstance(settings, dict)
        or settings.keys() != DEFAULTS.keys()
        or settings["effect"] not in EFFECTS
        or type(settings["strength"]) is not int
        or not 0 <= settings["strength"] <= 100
        or type(settings["zoom"]) not in (int, float)
        or not 1 <= settings["zoom"] <= 3
        or type(settings["mirror"]) is not bool
    ):
        raise ValueError("Invalid camera settings")
    return settings


def make_renderer():
    os.environ["CUDA_PATH"] = sys.prefix
    import cupy as cp
    import numpy as np
    from PIL import Image

    kernel = cp.RawKernel(Path("effects.cu").read_text(), "render")
    width, height = 640, 360
    src = cp.empty((height, width, 4), dtype=cp.uint8)
    dst = cp.empty_like(src)

    def render(data, settings):
        src.set(np.frombuffer(data, np.uint8).reshape(src.shape))
        kernel(
            ((width + 15) // 16, (height + 15) // 16),
            (16, 16),
            (
                src,
                dst,
                np.int32(width),
                np.int32(height),
                np.int32(EFFECTS.index(settings["effect"])),
                np.float32(settings["strength"] / 100),
                np.float32(settings["zoom"]),
                np.int32(settings["mirror"]),
            ),
        )
        jpeg = io.BytesIO()
        Image.fromarray(dst.get()).convert("RGB").save(jpeg, "JPEG", quality=80)
        return jpeg.getvalue()

    return render


def find_camera(root=Path("/sys/class/video4linux")):
    nodes = root.glob("video[0-9]*")
    for node in sorted(nodes, key=lambda path: int(path.name[5:])):
        if (node / "index").read_text().strip() == "0":
            return f"/dev/{node.name}"
    raise RuntimeError("No camera found. Check the USB connection.")


def camera_input(gst, device):
    source = gst.ElementFactory.make("v4l2src")
    source.props.device = device
    try:
        if source.set_state(gst.State.READY) == gst.StateChangeReturn.FAILURE:
            raise RuntimeError(f"Cannot open {device}. Check camera access.")
        modes = source.get_static_pad("src").query_caps(None)
    finally:
        source.set_state(gst.State.NULL)

    # Prefer smooth preview modes up to 1080p. Some webcams only offer lower rates.
    for limits in (",width=[1,1920],height=[1,1080],framerate=[30/1,60/1]", ""):
        for media, decoder in (
            ("image/jpeg", "jpegdec"),
            ("video/x-raw", "videoconvert"),
        ):
            caps = media + limits
            if modes.can_intersect(gst.Caps.from_string(caps)):
                return f"v4l2src device={device} ! {caps} ! {decoder}"
    raise RuntimeError(f"{device} does not advertise MJPEG or raw video")


class Preview(BaseHTTPRequestHandler):
    def reply(self, content_type, data):
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def do_POST(self):
        if self.path != "/settings":
            return self.send_error(404)
        if self.headers.get_content_type() != "application/json":
            return self.send_error(415)
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= 512:
                raise ValueError
            self.server.settings = validate(json.loads(self.rfile.read(size)))
        except ValueError:
            return self.send_error(400, "Invalid camera settings")
        self.reply("application/json", b"{}")

    def do_GET(self):
        if self.path == "/favicon.ico":
            return self.reply("image/svg+xml", ICON)
        if self.path == "/":
            return self.reply(
                "text/html; charset=utf-8", Path("index.html").read_bytes()
            )
        if self.path == "/settings":
            state = {
                "settings": self.server.settings,
                "effects": EFFECTS,
                "defaults": DEFAULTS,
            }
            return self.reply("application/json", json.dumps(state).encode())
        if self.path != "/stream":
            self.send_error(404)
            return
        self.send_response(200)
        self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=frame")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        previous = None
        try:
            while True:
                with self.server.ready:
                    if not self.server.ready.wait_for(
                        lambda last=previous: self.server.frame is not last, 10
                    ):
                        return
                    previous = self.server.frame
                self.wfile.write(b"--frame\r\nContent-Type: image/jpeg\r\n")
                self.wfile.write(f"Content-Length: {len(previous)}\r\n\r\n".encode())
                self.wfile.write(previous)
                self.wfile.write(b"\r\n")
        except (BrokenPipeError, ConnectionResetError):
            return  # The viewer closed the stream.


def main():
    import gi

    gi.require_version("Gst", "1.0")
    from gi.repository import Gst

    # Scan in-process because the external GStreamer plugin loader fails on Thor.
    os.environ["GST_REGISTRY_FORK"] = "no"
    Gst.init(None)
    device = find_camera()
    render = make_renderer()
    print(f"Opening camera on {device}")
    # Orin's default surface copies require EGL even on a headless device.
    converter = "nvvideoconvert compute-hw=GPU copy-hw=GPU nvbuf-memory-type=nvbuf-mem-cuda-device"
    pipeline = Gst.parse_launch(
        f"{camera_input(Gst, device)} ! aspectratiocrop aspect-ratio=16/9 ! "
        f"{converter} ! video/x-raw(memory:NVMM),format=NV12,width=640,height=360 ! "
        f"{converter} ! video/x-raw,format=RGBA ! "
        "appsink name=preview max-buffers=1 drop=true sync=false"
    )
    sink = pipeline.get_by_name("preview")
    with ThreadingHTTPServer(("127.0.0.1", 8080), Preview) as server:
        server.ready = Condition()
        server.frame = None
        server.settings = DEFAULTS
        Thread(target=server.serve_forever, daemon=True).start()
        try:
            pipeline.set_state(Gst.State.PLAYING)
            while True:
                sample = sink.emit("try-pull-sample", 10 * Gst.SECOND)
                if sample is None:
                    error = pipeline.get_bus().pop_filtered(Gst.MessageType.ERROR)
                    if error:
                        message, debug = error.parse_error()
                        raise RuntimeError(f"{message.message}\n{debug}")
                    raise RuntimeError("No camera frame received within 10 seconds")
                buffer = sample.get_buffer()
                frame = render(
                    buffer.extract_dup(0, buffer.get_size()), server.settings
                )
                if server.frame is None:
                    print("Streaming at http://127.0.0.1:8080")
                with server.ready:
                    server.frame = frame
                    server.ready.notify_all()
        finally:
            pipeline.set_state(Gst.State.NULL)
            server.shutdown()


if __name__ == "__main__":
    main()
