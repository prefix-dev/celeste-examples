"""A desktop on the device, shown in your browser.

Starts a virtual X display (Xvfb), shares it over VNC with x11vnc on
127.0.0.1:5900, and serves noVNC through websockify on 127.0.0.1:6080, which
turns the browser's WebSocket into the VNC connection. The program in
`DESKTOP_APP` (by default `demo.py`) runs on the display.

Everything listens on loopback only. On a device, the ports `pixi.toml`
declares are reached through `celeste run` or `celeste apps port-forward`.

If any process ends, the others are stopped and the application exits, so a
restart policy starts the whole desktop again.
"""

import json
import os
import signal
import subprocess
import sys
import tempfile
from pathlib import Path

GEOMETRY = os.environ.get("DESKTOP_GEOMETRY", "1280x720")
VNC_PORT = 5900
WEB_PORT = 6080
APP = os.environ.get("DESKTOP_APP", f"{sys.executable} -u demo.py").split()

# noVNC reads these on load: connect at once, scale the desktop to the window
# and reconnect when the connection drops.
NOVNC_DEFAULTS = {"autoconnect": True, "resize": "scale", "reconnect": True}


def start_display() -> tuple[subprocess.Popen, str]:
    """Starts Xvfb on the first free display and returns it with its name."""
    read, write = os.pipe()
    xvfb = subprocess.Popen(
        [
            "Xvfb",
            "-displayfd", str(write),
            "-screen", "0", f"{GEOMETRY}x24",
            "-nolisten", "tcp",
            # xorg-xvfb-server's share/X11/xkb/compiled replaces the
            # share/X11/xkb link xkeyboard-config installs, so point Xvfb at
            # the keymaps themselves.
            "-xkbdir", str(Path(sys.prefix, "share", "xkeyboard-config-2")),
        ],
        pass_fds=[write],
    )
    os.close(write)
    with os.fdopen(read) as displayfd:
        number = displayfd.readline().strip()
    if not number:
        raise SystemExit("Xvfb did not start")
    return xvfb, f":{number}"


def web_root() -> Path:
    """A directory with noVNC's files, an index that opens the viewer and our
    defaults, so the forwarded address opens the desktop directly."""
    novnc = Path(sys.prefix, "share", "novnc")
    root = Path(tempfile.mkdtemp(prefix="novnc-"))
    for entry in novnc.iterdir():
        if entry.name != "defaults.json":
            (root / entry.name).symlink_to(entry)
    (root / "defaults.json").write_text(json.dumps(NOVNC_DEFAULTS))
    (root / "index.html").write_text(
        '<!doctype html><meta http-equiv="refresh" content="0; url=vnc.html">'
    )
    return root


def main() -> int:
    stopping = False

    def stop(signum, _frame):
        nonlocal stopping
        stopping = True

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)

    processes = []
    try:
        xvfb, display = start_display()
        processes.append(xvfb)
        env = dict(os.environ, DISPLAY=display)
        processes.append(subprocess.Popen(
            ["x11vnc", "-display", display, "-localhost", "-rfbport", str(VNC_PORT),
             "-forever", "-shared", "-nopw", "-quiet"],
            env=env,
        ))
        processes.append(subprocess.Popen(
            ["websockify", "--web", str(web_root()),
             f"127.0.0.1:{WEB_PORT}", f"127.0.0.1:{VNC_PORT}"],
        ))
        processes.append(subprocess.Popen(APP, env=env))
        print(f"desktop {display} ({GEOMETRY}) at http://127.0.0.1:{WEB_PORT}, "
              f"VNC on 127.0.0.1:{VNC_PORT}", flush=True)

        # Wait until a signal arrives or any process ends.
        while not stopping:
            ended = [p for p in processes if p.poll() is not None]
            if ended:
                print(f"{ended[0].args[0]} exited with {ended[0].returncode}", flush=True)
                return 1
            signal.sigtimedwait([signal.SIGCHLD], 1)
        return 0
    finally:
        for process in reversed(processes):
            if process.poll() is None:
                process.terminate()
        for process in reversed(processes):
            try:
                process.wait(timeout=3)
            except subprocess.TimeoutExpired:
                process.kill()


if __name__ == "__main__":
    sys.exit(main())
