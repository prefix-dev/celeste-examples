# VNC desktop

A desktop on the device, shown in your browser. The application starts a virtual X display
(Xvfb), shares it over VNC with x11vnc, and serves the noVNC web client through websockify, which
carries the browser's WebSocket to the VNC server. A small window with the device's name, a clock
and a button runs on the display, so you can see that clicks reach the device.

`pixi.toml` declares both ports:

```toml
[tool.celeste.ports]
desktop = { port = 6080, protocol = "http" }
vnc = { port = 5900 }
```

## Run it

From this directory, start the application on a Linux device:

```sh
celeste run --node <device>
```

`run` forwards the `desktop` port, because it is declared `http`, and says where:

```text
celeste: desktop (6080) at http://127.0.0.1:6080
```

Open it, and the desktop appears in the page, scaled to the window.

To use a VNC viewer instead, forward the `vnc` port and connect the viewer to it:

```sh
celeste apps --node <device> port-forward --app vnc-desktop 5900:vnc
```

## Run another program

`DESKTOP_APP` names the program to start on the display, and `DESKTOP_GEOMETRY` the display's size
(`1280x720` by default). Add the program's package to `pixi.toml`.

## What it shows

Every server listens on the device's loopback only, and with strict isolation on a loopback of the
application's own. Nothing on the device's network reaches the desktop; the only way in is a
forward from someone allowed to reach the application's ports. VNC itself has no password here.

The display belongs to the application, not to a monitor plugged into the device, so it works on
devices without a screen. If any of the processes ends, the others are stopped and the application
exits.

## Try it without a device

```sh
pixi run start
```

Then open http://127.0.0.1:6080.
