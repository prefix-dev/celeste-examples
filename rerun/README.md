# Rerun demo

A simulated rover drives laps of a room, sweeping a lidar that builds an occupancy map, and streams
it all to [Rerun](https://rerun.io) together with the device's own CPU temperature, load and memory.
The application serves the recording on Rerun's gRPC port 9876, inside the device only, and
`pixi.toml` declares it:

```toml
[tool.prefix-os.ports]
stream = { port = 9876, protocol = "http" }
```

The project has two environments. `default` is the rover, which `prefix-os run` installs on the
device. `viewer` is Rerun's viewer, which runs on this computer; it declares only `rerun-sdk`, the
package conda-forge ships the viewer in, at the version the rover logs with.

## Run it

In one terminal, from this directory, start the rover on a device:

```sh
prefix-os run --node <device>
```

On a macOS or Windows device, add `--isolation best-effort`.

Once it runs, `run` forwards the stream and says where:

```text
prefix-os: stream (9876) at http://127.0.0.1:9876
streaming on port 9876; watch it with `pixi run viewer`
```

In a second terminal, from this directory, open the viewer:

```sh
pixi run viewer
```

It connects to `rerun+http://127.0.0.1:9876/proxy`. The rover runs for as long as `run` does: Ctrl-C
in the first terminal stops it, and the viewer keeps what it received.

When 9876 is already in use on this computer, `run` forwards the stream to another port and names
it; connect with `pixi run -e viewer rerun --connect rerun+http://127.0.0.1:<port>/proxy`.

The first run on a device fetches about 140 MB of packages, most of them Rerun's.

`pixi run start` runs the rover on this computer, without a device, for the same viewer.
