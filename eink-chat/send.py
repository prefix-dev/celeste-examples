"""A page on this computer that sends a chat message to every device in a Celeste fleet.

The `celeste` CLI does the work: it holds the login, lists the devices, and forwards the chat port of
each one over iroh. A forward only opens when the chat task runs on the device, so that is the check.
"""

import atexit
import io
import json
import re
import signal
import subprocess
import sys
import threading
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from display import decode_photo, render

WORKSPACE = "eink-chat"
TASK = "chat"
PORT_NAME = "messages"
SERVER = "https://celeste.beta.prefix.dev"
CONNECT_TIMEOUT = 30

FILES = {
    "/": ("send.html", "text/html; charset=utf-8"),
    "/style.css": ("style.css", "text/css; charset=utf-8"),
    "/photo.js": ("photo.js", "text/javascript; charset=utf-8"),
}
SIGN_IN_PAGE = re.compile(r"https://[^\s\x1b]+")
# A bare address or part of a link, depending on the version of the CLI.
FORWARD_ADDRESS = re.compile(r"127\.0\.0\.1:\d+")


def celeste(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["celeste", *args], capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=60
    )


def problem(output: str) -> str:
    """What the CLI says went wrong, without its progress and the path of its log."""
    errors = [line.removeprefix("error: ") for line in output.splitlines() if line.startswith("error: ")]
    return errors[0] if errors else (output.strip().splitlines() or ["celeste gave no reason"])[-1]


class Process:
    """A `celeste` command that keeps running, and the first text it prints that matches `wanted`."""

    def __init__(self, wanted: re.Pattern[str], *args: str) -> None:
        self.wanted = wanted
        self.found: str | None = None
        self.output = ""
        self.settled = threading.Event()
        self.process = subprocess.Popen(
            ["celeste", *args],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        )
        # Reads until the end, because a full pipe would stop the command.
        threading.Thread(target=self.read, daemon=True).start()

    def read(self) -> None:
        for line in self.process.stdout:
            self.output += line
            if self.found is None and (match := self.wanted.search(line)):
                self.found = match.group()
                self.settled.set()
        self.settled.set()

    def wait(self, timeout: float) -> str | None:
        """What it printed, or `None` when it ended or `timeout` seconds passed without that."""
        self.settled.wait(timeout)
        return self.found

    @property
    def running(self) -> bool:
        return self.process.poll() is None

    def stop(self) -> None:
        self.process.terminate()


class Device:
    """One device of a fleet, and the forward to its chat task when it runs one."""

    def __init__(self, fleet: dict, device_id: str, name: str) -> None:
        self.fleet = fleet
        self.id = device_id
        self.name = name
        self.forward: Process | None = None
        self.url = ""
        self.state = "connecting"
        self.detail = ""
        self.display = False

    def connect(self) -> None:
        self.forward = Process(
            FORWARD_ADDRESS,
            "workspace", "port-forward", TASK, f"0:{PORT_NAME}", "--workspace", WORKSPACE, "--device", self.id,
        )  # fmt: skip
        address = self.forward.wait(CONNECT_TIMEOUT)
        if address is None:
            self.forward.stop()
            if "no matching run" in self.forward.output:
                self.state = "not-running"
            elif "does not serve that method" in self.forward.output:
                self.state = "unreachable"
                self.detail = "Its Celeste daemon is too old"
            else:
                self.state = "unreachable"
                self.detail = problem(self.forward.output) if self.forward.output else "no answer"
            return
        self.url = f"http://{address}"
        try:
            about = request(f"{self.url}/api/about")
            if about["problem"]:
                self.state = "unreachable"
                self.detail = about["problem"]
                self.forward.stop()
                return
            self.display = about["display"]
            self.state = "running"
            self.detail = "e-ink display" if self.display else "no display"
        except (OSError, ValueError, KeyError):
            self.state = "unreachable"
            self.detail = "Chat runs but does not answer"
            self.forward.stop()

    def send(self, message: dict) -> dict:
        try:
            request(f"{self.url}/api/messages", message)
            return {"id": self.id, "sent": True}
        except urllib.error.HTTPError as refusal:
            return {"id": self.id, "sent": False, "detail": json.load(refusal)["error"]}
        except (OSError, ValueError):
            detail = "Not sent, chat does not answer" if self.forward.running else "Not sent, chat stopped"
            return {"id": self.id, "sent": False, "detail": detail}

    def as_json(self) -> dict:
        return {
            "id": self.id, "name": self.name, "fleet": self.fleet["name"],
            "state": self.state, "detail": self.detail, "display": self.display,
        }  # fmt: skip


def request(url: str, body: dict | None = None) -> dict:
    data = None if body is None else json.dumps(body).encode()
    with urllib.request.urlopen(urllib.request.Request(url, data), timeout=15) as response:
        return json.load(response)


class Chat:
    """The login, the fleets it sees, and the devices connected to."""

    def __init__(self) -> None:
        self.pool = ThreadPoolExecutor(16)
        self.lock = threading.Lock()
        self.login_process: Process | None = None
        self.user: str | None = None
        self.fleets: list[dict] = []
        self.devices: list[Device] = []

    def session(self) -> dict:
        status = celeste("auth", "status")
        user = re.search(r"^User:\s+(\S+)", status.stdout, re.MULTILINE)
        self.user = user.group(1) if user else None
        self.fleets = [
            {"id": match[1], "name": match[2]}
            for match in re.finditer(r"^\s+([0-9a-f-]{36})\s+\S+\s+(.+)$", status.stdout, re.MULTILINE)
        ]
        detail = "" if self.user else problem(status.stderr or status.stdout)
        return {"user": self.user, "fleets": self.fleets, "detail": detail, "server": SERVER}

    def login(self, server: str) -> dict:
        if not server.startswith("https://"):
            raise ValueError("Celeste's address starts with https://")
        if self.login_process:
            self.login_process.stop()
        self.login_process = Process(SIGN_IN_PAGE, "auth", "login", server)
        url = self.login_process.wait(20)
        if url is None:
            self.login_process.stop()
            raise ValueError(problem(self.login_process.output))
        return {"url": url}

    def connect(self, fleet_id: str) -> dict:
        fleets = [fleet for fleet in self.fleets if fleet_id in ("all", fleet["id"])]
        if not fleets:
            raise ValueError("no such fleet")
        with self.lock:
            self.disconnect()
            self.devices = [device for found in self.pool.map(online_devices, fleets) for device in found]
            list(self.pool.map(Device.connect, self.devices))
            return {"devices": [device.as_json() for device in self.devices]}

    def send(self, text: str, speed: str, image: str | None, device_ids: list[str]) -> dict:
        if self.user is None:
            raise ValueError("sign in first")
        message = {"text": text, "from": self.user, "speed": speed, "image": image}
        with self.lock:
            chosen = [d for d in self.devices if d.id in device_ids and d.state == "running"]
            return {"results": list(self.pool.map(lambda device: device.send(message), chosen))}

    def preview(self, text: str, image: str | None) -> bytes:
        """The message as a display shows it, as a PNG."""
        png = io.BytesIO()
        render(text, self.user or "", image and decode_photo(image)).save(png, "PNG")
        return png.getvalue()

    def disconnect(self) -> None:
        for device in self.devices:
            if device.forward:
                device.forward.stop()
        self.devices = []

    def close(self) -> None:
        self.disconnect()
        if self.login_process:
            self.login_process.stop()


def online_devices(fleet: dict) -> list[Device]:
    listed = celeste("device", "list", "--fleet", fleet["id"])
    if listed.returncode:
        raise ValueError(f"{fleet['name']}: {problem(listed.stderr)}")
    # <device id>  <state>  <name>  <endpoint>
    rows = [re.split(r"\s{2,}", line.strip()) for line in listed.stdout.splitlines()]
    return [Device(fleet, row[0], row[2]) for row in rows if len(row) >= 3 and row[1] == "ONLINE"]


class Handler(BaseHTTPRequestHandler):
    chat: Chat

    def do_GET(self) -> None:
        if not self.from_this_page():
            return
        url = urllib.parse.urlsplit(self.path)
        if url.path in FILES:
            name, content_type = FILES[url.path]
            self.reply(200, Path(__file__).with_name(name).read_bytes(), content_type)
        elif url.path == "/api/session":
            self.answer(self.chat.session)
        else:
            self.reply_json(404, {"error": "not found"})

    def do_POST(self) -> None:
        if not self.from_this_page():
            return
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))))
        actions = {
            "/api/login": lambda: self.chat.login(body["server"]),
            "/api/connect": lambda: self.chat.connect(body["fleet"]),
            "/api/send": lambda: self.chat.send(body["text"], body["speed"], body["image"], body["devices"]),
        }
        if self.path == "/preview.png":
            self.reply(200, self.chat.preview(body["text"], body["image"]), "image/png")
        elif action := actions.get(self.path):
            self.answer(action)
        else:
            self.reply_json(404, {"error": "not found"})

    def from_this_page(self) -> bool:
        """Refuses requests other websites make to this port, which would send messages as the user."""
        host = f"127.0.0.1:{self.server.server_port}"
        origin = self.headers.get("Origin")
        if self.headers.get("Host") == host and origin in (None, f"http://{host}"):
            return True
        self.reply_json(403, {"error": "open the page at its own address"})
        return False

    def answer(self, action) -> None:
        try:
            self.reply_json(200, action())
        except FileNotFoundError:
            self.reply_json(500, {"error": "the celeste command is not installed"})
        except (ValueError, KeyError, subprocess.TimeoutExpired) as error:
            self.reply_json(400, {"error": str(error)})

    def reply_json(self, status: int, body: dict) -> None:
        self.reply(status, json.dumps(body).encode(), "application/json")

    def reply(self, status: int, payload: bytes, content_type: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def log_message(self, *_) -> None:
        """Leaves the terminal to the address below."""


if __name__ == "__main__":
    Handler.chat = Chat()
    atexit.register(Handler.chat.close)
    # Ends through atexit too, which stops the forwards.
    signal.signal(signal.SIGTERM, lambda *_: sys.exit())
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    address = f"http://127.0.0.1:{server.server_port}"
    print(f"Fleet chat is at {address}, Ctrl-C stops it.", flush=True)
    webbrowser.open(address)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
