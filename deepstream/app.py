"""Serve the latest DeepStream frame over Celeste's forwarded HTTP port."""

import io
import json
import os
import shutil
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Condition, Thread
from time import monotonic

ICON = b"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32">
<rect width="32" height="32" rx="7" fill="#101413"/>
<path fill="#b7fa74" d="M4 10h6l2-3h8l2 3h6v15H4z"/>
<circle cx="16" cy="17" r="5" fill="#101413"/>
</svg>"""
EFFECTS = ["Original", "Neon", "Thermal", "Kaleidoscope", "Pixelate"]
SEGMENTATION = ["People", "Mask"]
VIDEO = Path("video.mp4")
MODELS = Path("models")
# nvinfer loads and builds the engine under this name, whatever the GPU.
ENGINE = "people.onnx_b1_gpu0_fp16.engine"
DEFAULTS = {"effect": "Original", "strength": 100, "zoom": 1, "mirror": False}


def validate(settings, effects=EFFECTS):
    if (
        not isinstance(settings, dict)
        or settings.keys() != DEFAULTS.keys()
        or settings["effect"] not in effects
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
                np.int32(
                    0
                    if settings["effect"] in SEGMENTATION
                    else EFFECTS.index(settings["effect"])
                ),
                np.float32(settings["strength"] / 100),
                np.float32(settings["zoom"]),
                np.int32(settings["mirror"]),
            ),
        )
        jpeg = io.BytesIO()
        Image.fromarray(dst.get()).convert("RGB").save(jpeg, "JPEG", quality=80)
        return jpeg.getvalue()

    return render


def gpu_arch():
    import cupy as cp

    # "87" on Orin, "110" on Thor: an engine only runs on the GPU it was built on.
    return cp.cuda.Device(0).compute_capability


def restore_engine(arch, models=MODELS):
    built = models / ENGINE
    saved = models / f"people.sm{arch}.engine"
    built.unlink(missing_ok=True)  # It may have been built for another GPU.
    if not saved.is_file():
        return False
    shutil.copyfile(saved, built)
    return True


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


def video_input(path):
    # clocksync plays the file at its own frame rate instead of as fast as possible.
    return (
        f"filesrc location={path} ! qtdemux ! h264parse ! avdec_h264 ! "
        "videoconvert ! clocksync name=video"
    )


def seek_to_start(gst, pipeline):
    # Segment seeks post SEGMENT_DONE instead of ending the stream, so it can loop.
    seek = gst.Event.new_seek(
        1.0,
        gst.Format.TIME,
        gst.SeekFlags.SEGMENT,
        gst.SeekType.SET,
        0,
        gst.SeekType.NONE,
        0,
    )
    # Send it once from the source. A pipeline seek would go through every appsink.
    if not pipeline.get_by_name("video").get_static_pad("src").send_event(seek):
        raise RuntimeError(f"Cannot loop {VIDEO}")


def next_sample(gst, pipeline, output, timeout):
    bus = pipeline.get_bus()
    for _ in range(timeout * 10):
        sample = output.emit("try-pull-sample", gst.SECOND // 10)
        if sample is not None:
            return sample
        message = bus.pop_filtered(gst.MessageType.ERROR | gst.MessageType.SEGMENT_DONE)
        if message is None:
            continue
        if message.type == gst.MessageType.ERROR:
            error, debug = message.parse_error()
            raise RuntimeError(f"{error.message}\n{debug}")
        seek_to_start(gst, pipeline)
    raise RuntimeError(f"No frame received within {timeout} seconds")


class Preview(BaseHTTPRequestHandler):
    def log_request(self, code="-", size="-"):
        if self.path != "/status":  # The page polls this every second at startup.
            super().log_request(code, size)

    def reply(self, content_type, data, headers=()):
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        for name, value in headers:
            self.send_header(name, value)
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
            self.server.settings = validate(
                json.loads(self.rfile.read(size)), self.server.effects
            )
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
                "effects": self.server.effects,
                "defaults": DEFAULTS,
            }
            return self.reply("application/json", json.dumps(state).encode())
        if self.path == "/status":
            state = {
                "ready": self.server.frame is not None,
                "message": self.server.startup,
                "seconds": int(monotonic() - self.server.started),
            }
            return self.reply("application/json", json.dumps(state).encode())
        if self.path == "/engine":
            # nvinfer has finished writing the file once frames arrive.
            if self.server.frame is None or not self.server.engine.is_file():
                return self.send_error(404, "No TensorRT engine is ready")
            return self.reply(
                "application/octet-stream",
                self.server.engine.read_bytes(),
                [("X-Engine-Arch", self.server.arch)],
            )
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
                        lambda last=previous: self.server.frame is not last,
                        300 if previous is None else 10,
                    ):
                        return
                    previous = self.server.frame
                self.wfile.write(b"--frame\r\nContent-Type: image/jpeg\r\n")
                self.wfile.write(f"Content-Length: {len(previous)}\r\n\r\n".encode())
                self.wfile.write(previous)
                self.wfile.write(b"\r\n")
        except (BrokenPipeError, ConnectionResetError):
            return  # The viewer closed the stream.


def camera_pipeline(source, segmentation):
    # Orin's default surface copies require EGL even on a headless device.
    converter = "nvvideoconvert compute-hw=GPU copy-hw=GPU nvbuf-memory-type=nvbuf-mem-cuda-device"
    capture = (
        f"{source} ! aspectratiocrop aspect-ratio=16/9 ! "
        f"{converter} ! video/x-raw(memory:NVMM),format=NV12,width=640,height=360 ! "
    )
    output = (
        f"{converter} ! video/x-raw,format=RGBA,width=640,height=360 ! "
        "appsink max-buffers=1 drop=true sync=false name="
    )
    if not segmentation:
        return capture + output + "preview"

    # Keep the original frames independent of the model's 192 x 192 mask.
    return (
        capture + "tee name=frames ! queue ! " + output + "preview "
        "frames. ! queue leaky=downstream max-size-buffers=1 ! mux.sink_0 "
        "nvstreammux name=mux width=640 height=360 live-source=true batch-size=1 nvbuf-memory-type=2 ! "
        "nvinfer config-file-path=models/people.txt ! "
        "nvsegvisual name=visual width=192 height=192 batch-size=1 original-background=true alpha=0.65 ! "
        + output
        + "segmented"
    )


def main():
    import gi

    gi.require_version("Gst", "1.0")
    from gi.repository import Gst

    # Scan in-process because the external GStreamer plugin loader fails on Thor.
    os.environ["GST_REGISTRY_FORK"] = "no"
    Gst.init(None)
    use_video = VIDEO.is_file()
    if use_video:
        source = video_input(VIDEO)
        print(f"Playing {VIDEO} instead of the camera")
    else:
        device = find_camera()
        source = camera_input(Gst, device)
        print(f"Opening camera on {device}")
    render = make_renderer()
    segmentation = Path("models/people.onnx").is_file()
    pipeline = Gst.parse_launch(camera_pipeline(source, segmentation))
    sink = pipeline.get_by_name("preview")
    visual = pipeline.get_by_name("visual")
    segmented = pipeline.get_by_name("segmented")
    with ThreadingHTTPServer(("127.0.0.1", 8080), Preview) as server:
        server.ready = Condition()
        server.frame = None
        server.effects = EFFECTS
        server.settings = DEFAULTS
        server.started = monotonic()
        server.startup = "Starting the video" if use_video else "Starting the camera"
        server.engine = MODELS / ENGINE
        server.arch = gpu_arch()
        if segmentation:
            if restore_engine(server.arch):
                server.startup = "Loading the saved engine"
                print(
                    f"Loading the saved PP-HumanSeg engine for sm{server.arch}."
                )
            else:
                server.startup = "Building the TensorRT engine"
                print(
                    f"Building the PP-HumanSeg TensorRT engine for sm{server.arch}. "
                    "This can take several minutes.\n"
                    "Run save_engine.py once it streams to skip this next time."
                )
            server.effects = EFFECTS + SEGMENTATION
            server.settings = DEFAULTS | {"effect": "People", "strength": 65}
        Thread(target=server.serve_forever, daemon=True).start()
        try:
            pipeline.set_state(Gst.State.PLAYING)
            while True:
                settings = server.settings
                use_mask = settings["effect"] in SEGMENTATION
                if use_mask:
                    visual.props.original_background = settings["effect"] == "People"
                    visual.props.alpha = settings["strength"] / 100
                output = segmented if use_mask else sink
                timeout = 300 if segmentation and server.frame is None else 10
                sample = next_sample(Gst, pipeline, output, timeout)
                buffer = sample.get_buffer()
                frame = render(buffer.extract_dup(0, buffer.get_size()), settings)
                if server.frame is None:
                    if use_video:  # The file is only seekable once it is playing.
                        seek_to_start(Gst, pipeline)
                    print("Streaming at http://127.0.0.1:8080")
                with server.ready:
                    server.frame = frame
                    server.ready.notify_all()
        finally:
            pipeline.set_state(Gst.State.NULL)
            server.shutdown()


if __name__ == "__main__":
    main()
