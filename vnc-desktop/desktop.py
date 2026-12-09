"""A desktop on the device, shown in your browser.

Shares an X display over VNC with x11vnc on 127.0.0.1:5900, and serves noVNC
through websockify on 127.0.0.1:6080, which turns the browser's WebSocket into
the VNC connection.

`--display` picks the display:

- none (the default): starts a virtual display (Xvfb) and runs the program in
  `DESKTOP_APP` (by default `demo.py`) on it.
- `:0` or another name: mirrors that existing display, such as the desktop on
  the device's own monitor. The run needs access to its socket in
  /tmp/.X11-unix and to its X authority, so it must not be isolated.
- `session`: starts a virtual display and runs the device's own Xfce session
  on it, as a fresh login for the run's account. It needs Xfce installed on
  the device, not in the environment, and works under strict isolation.
- `wayland`: starts a virtual display and runs the Weston compositor on it,
  so Wayland programs have a desktop. The program in `DESKTOP_APP` (by
  default `weston-terminal`) runs on Weston.
- `rdp`: runs Weston as an RDP server on 127.0.0.1:3389 instead, with no X
  display or VNC, and the program in `DESKTOP_APP` (by default
  `weston-terminal`) on it. `rdp_web.py` serves IronRDP, an RDP client that
  runs in the browser, on 127.0.0.1:6080. The browser loads IronRDP from the
  jsDelivr CDN, so it needs internet access.
- `auto`: mirrors :0 when its socket is visible, which is the case only when
  the run is not isolated. Otherwise it runs `session` when the device has
  Xfce, and `rdp` when it has not.

Everything listens on loopback only. On a device, the ports `pixi.toml`
declares are reached through `celeste run` or `celeste apps port-forward`.

If any process ends, the others are stopped and the application exits, so a
restart policy starts the whole desktop again.
"""

import argparse
import json
import os
import secrets
import signal
import subprocess
import sys
import tempfile
import shutil
from pathlib import Path

GEOMETRY = os.environ.get("DESKTOP_GEOMETRY", "1280x720")
VNC_PORT = 5900
WEB_PORT = 6080
APP = os.environ.get("DESKTOP_APP", f"{sys.executable} -u demo.py").split()
WAYLAND_APP = os.environ.get("DESKTOP_APP", "weston-terminal").split()
RDP_PORT = 3389
RDP_USER = "desktop"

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


# The device's own programs, ahead of the environment's: the session must use
# the device's libraries and D-Bus, not the environment's.
SYSTEM_PATH = "/usr/local/bin:/usr/bin:/bin"


def weston_command(env: dict[str, str], backend: list[str]) -> list[str]:
    """Weston with `backend`'s arguments, and prepares `env` so Wayland
    programs reach it: a runtime directory of the run's own holding the
    compositor's socket."""
    width, height = GEOMETRY.split("x")
    runtime = tempfile.mkdtemp(prefix="desktop-runtime-")
    env["XDG_RUNTIME_DIR"] = runtime
    env["WAYLAND_DISPLAY"] = "wayland-desktop"
    return ["weston", *backend, "--renderer=pixman",
            f"--width={width}", f"--height={height}",
            "--socket=wayland-desktop", "--idle-time=0"]


def rdp_backend(password: str) -> list[str]:
    """Weston's arguments to serve RDP on 127.0.0.1, with a self-signed
    certificate and the account `RDP_USER` with `password`: IronRDP always
    logs in, and Weston checks the login against this account alone."""
    files = Path(tempfile.mkdtemp(prefix="desktop-rdp-"))
    subprocess.run(["winpr-makecert", "-rdp", "-silent", "-path", str(files),
                    "-n", "desktop"], check=True, stdout=subprocess.DEVNULL)
    account = subprocess.run(["winpr-hash", "-u", RDP_USER, "-p", password, "-f", "sam"],
                             check=True, capture_output=True, text=True).stdout
    (files / "sam").write_text(account)
    (files / "weston.ini").write_text(f"[rdp]\nnla-ntlm-db={files / 'sam'}\n")
    return [f"--config={files / 'weston.ini'}", "--backend=rdp",
            "--address=127.0.0.1", f"--port={RDP_PORT}",
            f"--rdp-tls-cert={files / 'desktop.crt'}",
            f"--rdp-tls-key={files / 'desktop.key'}"]


def start_wayland_app(processes: list[subprocess.Popen], backend: list[str],
                      env: dict[str, str]) -> None:
    """Starts Weston with `backend`'s arguments and the program in
    `DESKTOP_APP` on it, adding both to `processes`."""
    wayland_env = dict(env)
    weston = subprocess.Popen(weston_command(wayland_env, backend), env=wayland_env)
    processes.append(weston)
    wait_for_socket(
        Path(wayland_env["XDG_RUNTIME_DIR"], wayland_env["WAYLAND_DISPLAY"]), weston)
    processes.append(subprocess.Popen(WAYLAND_APP, env=wayland_env))


def wait_for_socket(path: Path, process: subprocess.Popen) -> None:
    """Waits until `process` listens on `path`, or fails when it ended."""
    while not path.is_socket():
        if process.poll() is not None:
            raise SystemExit(f"{process.args[0]} exited with {process.returncode}")
        signal.sigtimedwait([signal.SIGCHLD], 0.1)


def missing_for_session() -> list[str]:
    """The programs `session` runs that the device lacks."""
    return [name for name in ("xfce4-session", "dbus-run-session")
            if shutil.which(name, path=SYSTEM_PATH) is None]


def session_command(env: dict[str, str]) -> list[str]:
    """The device's Xfce session in a D-Bus session of its own, and prepares
    `env` for it: the device's programs first, and a writable home and runtime
    directory, since the run's account may have neither."""
    if missing := missing_for_session():
        raise SystemExit(f"--display session needs {', '.join(missing)} "
                         f"in {SYSTEM_PATH} on the device")
    env["PATH"] = f"{SYSTEM_PATH}:{env.get('PATH', '')}"
    home = env.get("HOME", "")
    if not (home and os.access(home, os.W_OK)):
        env["HOME"] = tempfile.mkdtemp(prefix="desktop-home-")
    runtime = env.get("XDG_RUNTIME_DIR", "")
    if not (runtime and os.access(runtime, os.W_OK)):
        env["XDG_RUNTIME_DIR"] = tempfile.mkdtemp(prefix="desktop-runtime-")
    env["XDG_SESSION_TYPE"] = "x11"
    env["XDG_CURRENT_DESKTOP"] = "XFCE"
    return [shutil.which("dbus-run-session", path=SYSTEM_PATH), "--",
            shutil.which("xfce4-session", path=SYSTEM_PATH)]


def shared_display(requested: str | None) -> str | None:
    """The existing display to mirror, or `None` to start a virtual one."""
    if requested in ("session", "wayland", "rdp"):
        return None
    if requested != "auto":
        return requested
    return ":0" if Path("/tmp/.X11-unix/X0").is_socket() else None


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--display", help="display to mirror, 'session', 'wayland', 'rdp' or 'auto'")
    requested = parser.parse_args().display
    shared = shared_display(requested)
    if requested == "auto" and shared is None:
        if missing := missing_for_session():
            print(f"no Xfce session: {', '.join(missing)} not found in "
                  f"{SYSTEM_PATH}", flush=True)
            requested = "rdp"
        else:
            requested = "session"

    stopping = False

    def stop(signum, _frame):
        nonlocal stopping
        stopping = True

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)

    processes = []
    try:
        if requested == "rdp":
            password = secrets.token_urlsafe(24)
            start_wayland_app(processes, rdp_backend(password), dict(os.environ))
            processes.append(subprocess.Popen(
                [sys.executable, "-u", str(Path(__file__).with_name("rdp_web.py")),
                 "--listen", f"127.0.0.1:{WEB_PORT}", "--rdp", f"127.0.0.1:{RDP_PORT}",
                 "--username", RDP_USER],
                env=dict(os.environ, DESKTOP_RDP_PASSWORD=password),
            ))
            print(f"desktop (rdp) at http://127.0.0.1:{WEB_PORT}, "
                  f"RDP on 127.0.0.1:{RDP_PORT}", flush=True)
            # Only someone who may reach the application's ports can use it,
            # through a forward, so the output may name it for RDP clients.
            print(f"RDP login: user {RDP_USER}, password {password}", flush=True)
        else:
            if shared is None:
                xvfb, display = start_display()
                processes.append(xvfb)
                auth = []
            else:
                display = shared
                # The desktop user's own X authority works by default. A display
                # manager's, such as LightDM's, only root may read; x11vnc's
                # `guess` finds it then.
                if "XAUTHORITY" in os.environ:
                    auth = ["-auth", os.environ["XAUTHORITY"]]
                elif os.geteuid() == 0:
                    auth = ["-auth", "guess"]
                else:
                    auth = []
            env = dict(os.environ, DISPLAY=display)
            processes.append(subprocess.Popen(
                ["x11vnc", "-display", display, *auth, "-localhost",
                 "-rfbport", str(VNC_PORT), "-forever", "-shared", "-nopw", "-quiet"],
                env=env,
            ))
            processes.append(subprocess.Popen(
                ["websockify", "--web", str(web_root()),
                 f"127.0.0.1:{WEB_PORT}", f"127.0.0.1:{VNC_PORT}"],
            ))
            if requested == "session":
                session_env = dict(env)
                processes.append(subprocess.Popen(
                    session_command(session_env), env=session_env,
                    start_new_session=True))
            elif requested == "wayland":
                start_wayland_app(processes, ["--backend=x11"], env)
            elif shared is None:
                processes.append(subprocess.Popen(APP, env=env))
            mode = ("mirror" if shared
                    else requested if requested in ("session", "wayland") else "demo")
            print(f"desktop {display} ({mode}) at http://127.0.0.1:{WEB_PORT}, "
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
