"""Check the live preview from the computer running Celeste."""

import time
from urllib.request import urlopen


def read_frame(stream):
    if stream.readline().strip() != b"--frame":
        raise ValueError("Expected an MJPEG frame boundary")
    if stream.readline().strip() != b"Content-Type: image/jpeg":
        raise ValueError("Expected a JPEG frame")
    size = int(stream.readline().removeprefix(b"Content-Length: "))
    if stream.readline() != b"\r\n":
        raise ValueError("Expected the end of the frame headers")
    frame = stream.read(size)
    if not frame.startswith(b"\xff\xd8") or not frame.endswith(b"\xff\xd9"):
        raise ValueError("Incomplete JPEG frame")
    if stream.readline() != b"\r\n":
        raise ValueError("Missing frame separator")
    return frame


if __name__ == "__main__":
    with urlopen("http://127.0.0.1:8080/stream", timeout=10) as stream:
        first = read_frame(stream)
        start = time.monotonic()
        changed = False
        for _ in range(60):
            if read_frame(stream) != first:
                changed = True
        if not changed:
            raise RuntimeError("The camera returned the same frame 61 times")
        print(f"Received 61 frames at {60 / (time.monotonic() - start):.1f} fps")
