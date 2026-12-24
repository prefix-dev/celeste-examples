"""Shows the sky above a place on a web page, and with --display on an e-ink display.

The page is drawn anew every minute and the display every 3, unless the page sets another interval.
It also sets the place and the field of view. It listens on the loopback only: from another computer
you reach it through Celeste, which checks that you may.
"""

import argparse
import io
import json
import threading
import time
from dataclasses import asdict, dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qsl, urlsplit

from chart import FEEDS, SPEEDS, Place, draw_chart, is_available, look_up, show
from sources import FAILURES, find_places

PORT = 8378  # Also in pixi.toml.
MAX_BODY = 10_000
FIELDS = (10, 180)  # The narrowest and widest field of view, in degrees.
INTERVALS = (1, 3, 5, 15)  # Minutes between refreshes of the display.
GREENWICH = Place("Greenwich", 51.4779, 0.0)
DISPLAY_OFF = (
    "Applications cannot use the display on this device. "
    "Update its OS from your computer: celeste device update <device>"
)

FILES = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/style.css": ("style.css", "text/css; charset=utf-8"),
}


@dataclass(frozen=True)
class Settings:
    place: Place
    field: float
    speed: str = SPEEDS[0]
    every: int = 3  # What makers of such panels recommend at least.


def parse_view(values: dict) -> tuple[Place, float]:
    """The place and field of view in what a page sent."""
    name = "".join(c if c.isprintable() else " " for c in str(values["name"])).strip()
    if not 0 < len(name) <= 60:
        raise ValueError("the name of the place is 1 to 60 characters")
    latitude, longitude, field = (float(values[key]) for key in ("latitude", "longitude", "field"))
    # Written so that NaN is refused too.
    if not (-90 <= latitude <= 90 and -180 <= longitude <= 180):
        raise ValueError("latitude is -90 to 90 and longitude -180 to 180")
    if not FIELDS[0] <= field <= FIELDS[1]:
        raise ValueError(f"the field of view is {FIELDS[0]} to {FIELDS[1]} degrees")
    return Place(name, latitude, longitude), field


def parse_settings(values: dict) -> Settings:
    place, field = parse_view(values)
    speed, every = values["speed"], values["every"]
    if speed not in SPEEDS:
        raise ValueError(f"speed is one of {', '.join(SPEEDS)}")
    if every not in INTERVALS:
        raise ValueError(f"every is one of {', '.join(map(str, INTERVALS))} minutes")
    return Settings(place, field, speed, every)


class Handler(BaseHTTPRequestHandler):
    settings: Settings
    changed = threading.Event()
    has_display = False

    def do_GET(self) -> None:
        url = urlsplit(self.path)
        query = dict(parse_qsl(url.query))
        if url.path in FILES:
            name, content_type = FILES[url.path]
            self.reply(200, Path(__file__).with_name(name).read_bytes(), content_type)
        elif url.path == "/api/settings":
            settings = asdict(self.settings)
            display_off = self.has_display and not is_available()
            problems = [DISPLAY_OFF] if display_off else []
            problems += [f"No answer from {feed.problem}" for feed in FEEDS if feed.problem]
            self.reply_json(200, {**settings, "display": self.has_display, "problems": problems})
        elif url.path == "/api/places":
            try:
                self.reply_json(200, {"places": find_places(query.get("name", ""))})
            except FAILURES as error:
                self.reply_json(502, {"error": f"The place search does not answer: {error}"})
        elif url.path == "/sky.png":
            try:
                place, field = parse_view(query)
            except (ValueError, KeyError) as error:
                self.reply_json(400, {"error": f"not a view: {error}"})
                return
            png = io.BytesIO()
            draw_chart(look_up(place, field, time.time())).save(png, "PNG")
            self.reply(200, png.getvalue(), "image/png")
        else:
            self.reply_json(404, {"error": "not found"})

    def do_POST(self) -> None:
        if self.path != "/api/settings":
            self.reply_json(404, {"error": "not found"})
            return
        # Other websites can post to a port forwarded to your computer. Celeste puts the page's own
        # address in X-Forwarded-Host, which those websites cannot set.
        origin = self.headers.get("Origin")
        hosts = (self.headers.get("Host"), self.headers.get("X-Forwarded-Host"))
        if origin is not None and urlsplit(origin).netloc not in hosts:
            self.reply_json(403, {"error": "settings come from this page only"})
            return
        try:
            length = int(self.headers.get("Content-Length", 0))
            if not 0 < length <= MAX_BODY:
                raise ValueError(f"settings are 1 to {MAX_BODY} bytes")
            Handler.settings = parse_settings(json.loads(self.rfile.read(length)))
        except (ValueError, KeyError, TypeError) as error:
            self.reply_json(400, {"error": f"not settings: {error}"})
            return
        print(f"Now above {describe(self.settings)}.")
        self.changed.set()
        self.reply_json(200, {"saved": True})

    def reply_json(self, status: int, body: dict) -> None:
        self.reply(status, json.dumps(body).encode(), "application/json")

    def reply(self, status: int, payload: bytes, content_type: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(payload)

    def log_message(self, *_) -> None:
        """Keeps the task's log to the sky."""


def describe(settings: Settings) -> str:
    place = settings.place
    return f"{place.name} ({place.latitude:.2f}, {place.longitude:.2f}), {settings.field:g} degrees across"


def follow_sky() -> None:
    """Refreshes the display at every interval of the clock, and at once when the settings change."""
    was_available = True
    while True:
        Handler.changed.clear()
        settings = Handler.settings
        if is_available():
            show(draw_chart(look_up(settings.place, settings.field, time.time())), settings.speed)
        elif was_available:
            print(DISPLAY_OFF)
        was_available = is_available()
        interval = 60 * settings.every
        Handler.changed.wait(interval - time.time() % interval)


def find_place(name: str) -> Place:
    try:
        places = find_places(name)
    except FAILURES as error:
        raise SystemExit(f"The place search does not answer: {error}") from None
    if not places:
        raise SystemExit(f"There is no place called {name}.")
    return Place(places[0]["name"], places[0]["latitude"], places[0]["longitude"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--place", help="the city to start with, instead of Greenwich")
    parser.add_argument("--field", type=float, default=120, help="the field of view to start with, in degrees")
    parser.add_argument("--display", action="store_true", help='show the sky on an Inky Impression 4"')
    parser.add_argument("--preview", metavar="PNG", help="write the sky of now to a file and stop")
    args = parser.parse_args()
    if not FIELDS[0] <= args.field <= FIELDS[1]:
        parser.error(f"--field is {FIELDS[0]} to {FIELDS[1]}")

    Handler.settings = Settings(find_place(args.place) if args.place else GREENWICH, args.field)
    if args.preview:
        draw_chart(look_up(Handler.settings.place, args.field, time.time())).save(args.preview)
        raise SystemExit
    Handler.has_display = args.display
    server = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    print(f"Looking up from {describe(Handler.settings)}.")
    if args.display:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        # On the main thread, so a display that fails ends the task instead of going unnoticed.
        follow_sky()
    else:
        server.serve_forever()
