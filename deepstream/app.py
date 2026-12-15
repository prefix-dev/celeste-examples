"""Serve the latest DeepStream frame over Celeste's forwarded HTTP port."""

import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Condition, Thread


def find_camera(root=Path("/sys/class/video4linux")):
    for node in sorted(root.glob("video*")):
        if (
            "Reachy Mini" in (node / "name").read_text()
            and (node / "index").read_text().strip() == "0"
        ):
            return f"/dev/{node.name}"
    raise RuntimeError("No Reachy Mini camera found. Check the USB connection.")


class Preview(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path != "/":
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
    print(f"Opening Reachy Mini on {device}")
    pipeline = Gst.parse_launch(
        f"v4l2src device={device} ! image/jpeg,width=1920,height=1080 ! jpegdec ! "
        "nvvideoconvert ! video/x-raw(memory:NVMM),format=NV12,width=640,height=360 ! "
        "nvvideoconvert ! video/x-raw,format=I420 ! jpegenc quality=80 ! "
        "appsink name=preview max-buffers=1 drop=true sync=false"
    )
    sink = pipeline.get_by_name("preview")
    with ThreadingHTTPServer(("127.0.0.1", 8080), Preview) as server:
        server.ready = Condition()
        server.frame = None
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
                if server.frame is None:
                    print("Streaming at http://127.0.0.1:8080")
                with server.ready:
                    server.frame = buffer.extract_dup(0, buffer.get_size())
                    server.ready.notify_all()
        finally:
            pipeline.set_state(Gst.State.NULL)
            server.shutdown()


if __name__ == "__main__":
    main()
