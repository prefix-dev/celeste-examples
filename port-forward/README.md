# Port-forward demo

A FastAPI dashboard that listens on `127.0.0.1:8080` on the device, a page with a live reading
streamed over a WebSocket, and a JSON `/status` endpoint. The `start` task runs it, and `pixi.toml`
declares the port for the whole workspace:

```toml
[tasks]
start = "python -u app.py"

[tool.celeste.ports]
dashboard = { port = 8080, protocol = "http" }
```

## Run it

From this directory, run the `start` task on a device:

```sh
celeste run --device <device> start
```

On a macOS or Windows device, add `--isolation best-effort`. Options after `start` go to the task,
so put `celeste`'s own options before it.

Once it runs, `run` forwards the port, because it is declared `http`, and says where:

```text
celeste: dashboard (8080) at http://127.0.0.1:8080
```

Open it. The page shows the device's host name and a reading that updates ten times a second.
When 8080 is already in use on this computer, `run` picks a free port and says which.

## Keep it running

Run the task detached; `--wait-ready` returns once it is up:

```sh
celeste run --device <device> -d --wait-ready start
```

Then forward the port from any terminal, for as long as you need it:

```sh
celeste workspace port-forward start dashboard --device <device>
```

`8000:dashboard` listens on local port 8000 instead, and `0:dashboard` on any free one. With several
runs of `start` on the device, pick one with `--run <n>`.

## What it shows

- `celeste workspace status port-forward --device <device>` lists the task runs and the declared
  port with its isolation. On a Linux device with strict isolation it is `isolated`: the server
  listens on the workspace's own loopback, so nothing on the device's network, and no process
  outside the workspace, reaches it. On Windows and macOS, and with best-effort isolation, it is
  `shared-host`.
- Only declared ports are reachable: `celeste workspace port-forward start admin` is refused and
  names the ports the workspace declares.
- Stopping the task run, with Ctrl-C in an attached `run` or `celeste task stop start --device
  <device>` for a detached one, shows `disconnected` on the page.
- `celeste workspace delete port-forward --device <device>` removes the workspace from the device
  and ends the forward too.

Through the fleet, forwarding needs the `app:access` permission, which the fleet gives operators and
admins; `run` asks for it because the port is declared `http`. With a local controller key, use the
device's address as `--device`.

`pixi run start` runs the same server on this computer, without a device.
