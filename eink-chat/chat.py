"""Receives chat messages on a device, and shows them on its e-ink display with --display.

It listens on the loopback only: messages arrive through Celeste, which carries them over iroh and
checks that whoever sends them may reach this device. They come from the page it serves, opened from
the task's Ports tab in Celeste, or from send.py.
"""

import argparse
import base64
import io
import json
import queue
import re
import secrets
import socket
import sqlite3
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

from PIL import Image

from display import SPEEDS, decode_photo, is_available, render, show

PORT = 8377  # Also in pixi.toml.
MAX_BODY = 1_000_000  # Mostly the image, a JPEG that fits the display.
MAX_TEXT = 280
MAX_SENDER = 64
MAX_MESSAGES = 50
# Next to the code, the only place on the device where a task may keep files.
DATABASE = Path(__file__).with_name("messages.db")
DISPLAY_OFF = "The display is off, as after every reboot. Turn it on from your computer: pixi run setup-device <device>"
GONE = "That message is no longer there."

FILES = {
    "/": ("chat.html", "text/html; charset=utf-8"),
    "/style.css": ("style.css", "text/css; charset=utf-8"),
    "/photo.js": ("photo.js", "text/javascript; charset=utf-8"),
}

to_display: queue.SimpleQueue[tuple[str, str, Image.Image | None, str]] = queue.SimpleQueue()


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
            self.reply_json(200, {"messages": recent_messages()})
        elif (message := find(url.path.removeprefix("/images/"))) and message["image"]:
            self.reply(200, message["image"], "image/jpeg")
        else:
            self.reply_json(404, {"error": "not found"})

    def problem(self) -> str | None:
        """Why messages cannot be shown now."""
        return DISPLAY_OFF if self.has_display and not is_available() else None

    def do_POST(self) -> None:
        on_message = re.fullmatch(r"/api/messages/([0-9a-f]+)/(show|remove)", self.path)
        if not on_message and self.path not in ("/api/messages", "/preview.png"):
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
            speed = message.get("speed", SPEEDS[0])
            if speed not in SPEEDS:
                raise ValueError(f"speed is one of {', '.join(SPEEDS)}")
            if on_message:
                message_id, action = on_message.groups()
                if action == "show":
                    self.show_again(message_id, speed)
                else:
                    self.remove(message_id)
                return
            preview = self.path == "/preview.png"
            encoded = message.get("image")
            photo = None if encoded is None else decode_photo(encoded)
            # An image needs no text, and a preview shows a message that is not finished.
            text = clean(message["text"], MAX_TEXT, may_be_empty=preview or photo is not None)
            sender = clean(message["from"], MAX_SENDER, may_be_empty=preview)
        except (ValueError, KeyError, TypeError, AttributeError) as error:
            self.reply_json(400, {"error": f"not a message: {error}"})
            return
        if preview:
            # The message as the display shows it.
            png = io.BytesIO()
            render(text, sender, photo).save(png, "PNG")
            self.reply(200, png.getvalue(), "image/png")
            return
        if problem := self.problem():
            print(f"Refused a message from {sender}. {problem}")
            self.reply_json(503, {"error": problem})
            return
        print(f"{sender}: {'[image] ' if photo else ''}{text}")
        remember(text, sender, encoded)
        if self.has_display:
            to_display.put((text, sender, photo, speed))
        self.reply_json(200, {"received": True})

    def show_again(self, message_id: str, speed: str) -> None:
        message = find(message_id)
        if message is None:
            self.reply_json(404, {"error": GONE})
        elif not self.has_display:
            self.reply_json(400, {"error": "This device has no display."})
        elif problem := self.problem():
            self.reply_json(503, {"error": problem})
        else:
            image = message["image"]
            photo = decode_photo(base64.b64encode(image).decode()) if image else None
            print(f"Showing the message from {message['sender']} again.")
            to_display.put((message["text"], message["sender"], photo, speed))
            self.reply_json(200, {"shown": True})

    def remove(self, message_id: str) -> None:
        with database() as db:
            removed = db.execute("DELETE FROM messages WHERE id = ?", (message_id,)).rowcount
        if removed:
            self.reply_json(200, {"removed": True})
        else:
            self.reply_json(404, {"error": GONE})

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


@contextmanager
def database() -> Iterator[sqlite3.Connection]:
    """The recent messages, in a transaction. Every request has a thread, so also its own connection."""
    db = sqlite3.connect(DATABASE)
    db.row_factory = sqlite3.Row
    try:
        # Overwrites what is deleted, so a removed photo is really gone from the file.
        db.execute("PRAGMA secure_delete = ON")
        with db:
            yield db
    finally:
        db.close()


def create_table() -> None:
    with database() as db:
        db.execute(
            "CREATE TABLE IF NOT EXISTS messages"
            " (number INTEGER PRIMARY KEY, id TEXT UNIQUE, text TEXT, sender TEXT, at REAL, image BLOB)"
        )


def recent_messages() -> list[dict]:
    """The oldest first, with only whether there is an image."""
    with database() as db:
        rows = db.execute("SELECT id, text, sender, at, image IS NOT NULL AS image FROM messages ORDER BY number")
        return [
            {"id": row["id"], "text": row["text"], "from": row["sender"], "at": row["at"], "image": bool(row["image"])}
            for row in rows
        ]


def find(message_id: str) -> sqlite3.Row | None:
    with database() as db:
        return db.execute("SELECT text, sender, image FROM messages WHERE id = ?", (message_id,)).fetchone()


def remember(text: str, sender: str, encoded: str | None) -> None:
    image = base64.b64decode(encoded) if encoded else None
    with database() as db:
        db.execute(
            "INSERT INTO messages (id, text, sender, at, image) VALUES (?, ?, ?, ?, ?)",
            (secrets.token_hex(8), text, sender, time.time(), image),
        )
        db.execute(
            "DELETE FROM messages WHERE number NOT IN (SELECT number FROM messages ORDER BY number DESC LIMIT ?)",
            (MAX_MESSAGES,),
        )


def clean(value: object, longest: int, may_be_empty: bool) -> str:
    if not isinstance(value, str):
        raise TypeError("text and from are strings")
    # One line without control characters, so a message cannot write to the terminal reading the log.
    value = "".join(c if c.isprintable() else " " for c in value).strip()
    if not value and not may_be_empty or len(value) > longest:
        raise ValueError(f"expected 1 to {longest} characters")
    return value


def show_messages() -> None:
    while True:
        text, sender, photo, speed = to_display.get()
        # A refresh is slow, so skip to the newest of what arrived meanwhile.
        while not to_display.empty():
            text, sender, photo, speed = to_display.get()
        show(render(text, sender, photo), speed)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--display", action="store_true", help='show messages on an Inky Impression 4"')
    args = parser.parse_args()

    create_table()
    Handler.has_display = args.display
    server = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    print(f"Waiting for messages, {'shown on the display' if args.display else 'printed here'}.")
    if args.display:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        # On the main thread, so a display that fails ends the task instead of going unnoticed.
        show_messages()
    else:
        server.serve_forever()
