# VNC desktop

A desktop on the device, shown in your browser. Started by `celeste run`, the application picks
the first of these the device allows:

1. **The device's own screen**, when the application can see display `:0`. It shares it with
   x11vnc and serves the noVNC web client. Only a run without isolation sees `:0`.
2. **The device's own Xfce**, when Xfce is installed on the device. It runs as a fresh login on a
   virtual X display (Xvfb) of the application's own, shared the same way.
3. **A Wayland desktop over RDP** otherwise. Weston, from the environment, serves its desktop over
   RDP, and the page runs IronRDP, Devolutions' RDP client compiled to WebAssembly. A terminal runs
   on the desktop.

`pixi.toml` declares its ports:

```toml
[tool.celeste.ports]
desktop = { port = 6080, protocol = "http" }
vnc = { port = 5900 }
rdp = { port = 3389 }
```

## Run it

From this directory, start the application on a Linux device:

```sh
celeste run --node <device>
```

The first line it prints names what it picked, such as `desktop (rdp) at …`. `run` forwards the
`desktop` port, because it is declared `http`, and says where:

```text
celeste: desktop (6080) at http://127.0.0.1:6080
```

Open it, and the desktop appears in the page, scaled to the window.

With the screen or Xfce, a VNC viewer works too. Forward the `vnc` port and connect the viewer to
it:

```sh
celeste apps --node <device> port-forward --app vnc-desktop 5900:vnc
```

## The RDP desktop

To use a native RDP client, such as Remote Desktop on Windows, keep the application running
(`--detach`) and forward the `rdp` port to a local port other than 3389, which Windows keeps for
itself:

```sh
celeste run --node <device> --detach
celeste apps --node <device> logs --app vnc-desktop     # shows the RDP login
celeste apps --node <device> port-forward --app vnc-desktop 33389:rdp
```

Then connect to `127.0.0.1:33389` as `desktop` with the password from the log, and accept the
certificate warning: the application makes its own certificate every time it starts.

- The browser loads IronRDP from the jsDelivr CDN, pinned to one version and checked against its
  hash, so the browser needs internet access. The device does not.
- The desktop takes the browser window's size when the page connects. Reload the page after
  resizing the window.
- Keys reach the desktop as key positions, not characters, so they follow a US layout.
- IronRDP always logs in. The application makes an account with a new random password every time
  it starts, gives the page the password and prints it.

## Run another program

`DESKTOP_APP` names the program to start on the desktop: by default `demo.py` on an X display and
`weston-terminal` on the RDP desktop. `DESKTOP_GEOMETRY` sets the desktop's size (`1280x720` by
default). Add the program's package to `pixi.toml`.

## What it shows

Every server listens on the device's loopback only, and with strict isolation on a loopback of the
application's own. Nothing on the device's network reaches the desktop; the only way in is a
forward from someone allowed to reach the application's ports. VNC itself has no password here,
and the page carries the RDP password.

The virtual displays belong to the application, not to a monitor plugged into the device, so they
work on devices without a screen. If any of the processes ends, the others are stopped and the
application exits.

## Try it without a device

```sh
pixi run start    # Xvfb with a small demo window, over noVNC
pixi run rdp      # Weston over RDP, with IronRDP in the page
```

Then open http://127.0.0.1:6080.
