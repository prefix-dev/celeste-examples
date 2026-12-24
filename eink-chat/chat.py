"""Receives chat messages on a device, and shows them on its e-ink display with --display.

It listens on the loopback only: messages arrive through Celeste, which carries them over iroh and
checks that whoever sends them may reach this device. They come from the page it serves, opened from
the task's Ports tab in Celeste, or from send.py.
"""

import argparse
import io
import json
import queue
import socket
import threading
import time
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from display import SPEEDS, is_available, render, show

PORT = 8377  # Also in pixi.toml.
MAX_BODY = 4096
MAX_TEXT = 280
MAX_SENDER = 64
DISPLAY_OFF = "The display is off, as after every reboot. Turn it on from your computer: pixi run setup-device <device>"

FILES = {"/": ("chat.html", "text/html; charset=utf-8"), "/style.css": ("style.css", "text/css; charset=utf-8")}

to_display: queue.SimpleQueue[tuple[str, str, str]] = queue.SimpleQueue()
recent: deque[dict] = deque(maxlen=50)


class Handler(BaseHTTPRequestHandler):
    has_display = False

    def do_GET(self) -> None:
        url = urlsplit(self.path)
        if url.path in FILES:
            name, content_type = FILES[url.path]
            self.reply(200, Path(__file__).with_name(name).read_bytes(), content_type)
        elif url.path == "/api/about":
            about = {"host": socket.gethostname(), "display": self.has_display, "problem": self.problem()}
            self.reply_json(200, about)
        elif url.path == "/api/messages":
            self.reply_json(200, {"messages": list(recent)})
        elif url.path == "/preview.png":
            self.preview(parse_qs(url.query))
        else:
            self.reply_json(404, {"error": "not found"})

    def problem(self) -> str | None:
        """Why messages cannot be shown now."""
        return DISPLAY_OFF if self.has_display and not is_available() else None

    def preview(self, query: dict[str, list[str]]) -> None:
        """The message as the display shows it."""
        text, sender = query.get("text", [""])[0][:MAX_TEXT], query.get("from", [""])[0][:MAX_SENDER]
        png = io.BytesIO()
        render(text, sender).save(png, "PNG")
        self.reply(200, png.getvalue(), "image/png")

    def do_POST(self) -> None:
        if self.path != "/api/messages":
            self.reply_json(404, {"error": "not found"})
            return
        # Other websites can post to a port forwarded to your computer. Celeste puts the page's own
        # address in X-Forwarded-Host, which those websites cannot set.
        origin = self.headers.get("Origin")
        hosts = (self.headers.get("Host"), self.headers.get("X-Forwarded-Host"))
        if origin is not None and urlsplit(origin).netloc not in hosts:
            self.reply_json(403, {"error": "messages come from this page only"})
            return
        try:
            length = int(self.headers.get("Content-Length", 0))
            if not 0 < length <= MAX_BODY:
                raise ValueError(f"a message is 1 to {MAX_BODY} bytes")
            message = json.loads(self.rfile.read(length))
            text, sender = clean(message["text"], MAX_TEXT), clean(message["from"], MAX_SENDER)
            speed = message.get("speed", SPEEDS[0])
            if speed not in SPEEDS:
                raise ValueError(f"speed is one of {', '.join(SPEEDS)}")
        except (ValueError, KeyError, TypeError) as error:
            self.reply_json(400, {"error": f"not a message: {error}"})
            return
        if problem := self.problem():
            print(f"Refused a message from {sender}. {problem}")
            self.reply_json(503, {"error": problem})
            return
        print(f"{sender}: {text}")
        recent.append({"text": text, "from": sender, "at": time.time()})
        if self.has_display:
            to_display.put((text, sender, speed))
        self.reply_json(200, {"received": True})

    def reply_json(self, status: int, body: dict) -> None:
        self.reply(status, json.dumps(body).encode(), "application/json")

    def reply(self, status: int, payload: bytes, content_type: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def log_message(self, *_) -> None:
        """Keeps the task's log to the messages."""


def clean(value: object, longest: int) -> str:
    if not isinstance(value, str):
        raise TypeError("text and from are strings")
    # One line without control characters, so a message cannot write to the terminal reading the log.
    value = "".join(c if c.isprintable() else " " for c in value).strip()
    if not 0 < len(value) <= longest:
        raise ValueError(f"expected 1 to {longest} characters")
    return value


def show_messages() -> None:
    while True:
        text, sender, speed = to_display.get()
        # A refresh is slow, so skip to the newest of what arrived meanwhile.
        while not to_display.empty():
            text, sender, speed = to_display.get()
        show(render(text, sender), speed)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--display", action="store_true", help='show messages on an Inky Impression 4"')
    args = parser.parse_args()

    Handler.has_display = args.display
    server = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    print(f"Waiting for messages, {'shown on the display' if args.display else 'printed here'}.")
    if args.display:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        # On the main thread, so a display that fails ends the task instead of going unnoticed.
        show_messages()
    else:
        server.serve_forever()
