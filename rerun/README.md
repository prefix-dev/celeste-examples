# Rerun demo

A simulated rover drives laps of a room, sweeping a lidar that builds an occupancy map, and streams
it all to [Rerun](https://rerun.io) together with the device's own CPU temperature, load and memory.
The `start` task runs the rover, which serves the recording on Rerun's gRPC port 9876, inside the
device only, and `pixi.toml` declares the port:

```toml
[tool.celeste.ports]
stream = { port = 9876, protocol = "http" }
```

The project has two environments, each with its own task. `default` holds the rover and its `start`
task, which `celeste run start` installs and runs on the device. `viewer` holds Rerun's viewer and
its `viewer` task, which runs on this computer; it declares only `rerun-sdk`, the package
conda-forge ships the viewer in, at the version the rover logs with.

## Run it

In one terminal, from this directory, run the rover's `start` task on a device:

```sh
celeste run --device <device> start
```

On a macOS or Windows device, add `--isolation best-effort`.

Once it runs, `run` forwards the stream and says where:

```text
celeste: stream (9876) at http://127.0.0.1:9876
streaming on port 9876; watch it with `pixi run viewer`
```

In a second terminal, from this directory, open the viewer:

```sh
pixi run viewer
```

It connects to `rerun+http://127.0.0.1:9876/proxy`. The rover runs for as long as `run` does: Ctrl-C
in the first terminal stops the task run, and the viewer keeps what it received.

To keep the rover running without a terminal, run it detached and forward the stream when you want
to watch:

```sh
celeste run --device <device> -d --wait-ready start
celeste workspace port-forward start stream --device <device>
```

`celeste task stop start --device <device>` stops it.

When 9876 is already in use on this computer, `run` forwards the stream to another port and names
it; connect with `pixi run -e viewer rerun --connect rerun+http://127.0.0.1:<port>/proxy`.

The first run on a device fetches about 140 MB of packages, most of them Rerun's.

`pixi run start` runs the rover on this computer, without a device, for the same viewer.
