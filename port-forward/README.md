# Port-forward demo

A FastAPI dashboard that listens on `127.0.0.1:8080` on the device, a page with a live reading
streamed over a WebSocket, and a JSON `/status` endpoint. `pixi.toml` declares the port:

```toml
[tool.prefix-os.ports]
dashboard = { port = 8080, protocol = "http" }
```

## Run it

From this directory, start the application on a device:

```sh
prefix-os run --node <device>
```

On a macOS or Windows device, add `--isolation best-effort`.

Once it runs, `run` forwards the port, because it is declared `http`, and says where:

```text
prefix-os: dashboard (8080) at http://127.0.0.1:8080
```

Open it. The page shows the device's host name and a reading that updates ten times a second.
When 8080 is already in use on this computer, `run` picks a free port and says which.

To reach it from another terminal, or after `run` ended for an application that keeps running,
forward the port yourself:

```sh
prefix-os apps --node <device> port-forward --app port-forward dashboard
```

`8000:dashboard` listens on local port 8000 instead, and `0:dashboard` on any free one.

## What it shows

- `prefix-os apps --node <device> status --app port-forward` lists the declared port and the
  port isolation. On a Linux device with strict isolation it is `isolated`: the server listens on
  the run's own loopback, so nothing on the device's network, and no other process on the device,
  reaches it. On Windows and macOS, and with best-effort isolation, it is `shared-host`.
- Only declared ports are reachable: `port-forward --app port-forward admin` is refused and
  names the ports the application declares.
- Ctrl-C stops the application; the page shows `disconnected`. With `port-forward` running in a
  second terminal, new connections fail while it keeps listening; run the application again and
  reload the page.
- `prefix-os apps --node <device> delete --app port-forward` ends `port-forward` too.

Through the fleet, forwarding needs the `app:access` permission, which the fleet gives operators and
admins; `run` asks for it because the port is declared `http`. With a local controller key, use the
device's address as `--node`.

`pixi run start` runs the same server on this computer, without a device.
