# PyPI wheels

Run a simulated rover scan without any hardware. Python comes from conda-forge and two
wheels come from PyPI: `orjson` parses the scan using native code for the device, and
`tabulate` formats the report using the same pure Python wheel on every platform.

## Run it

Use Celeste 0.20.1 or newer on both your computer and the device. From this directory, run:

```sh
celeste run --device <device>
```

The device can download the locked wheels directly. To send missing packages from
your computer over the peer connection instead, run this **on the first run**:

```sh
celeste run --device <device> --no-direct-downloads
```

Both routes reuse cached packages. On macOS or Windows, add `--isolation best-effort`.
To try it locally without a device, run `pixi run start`.

The front sensor reports **blocked** at 24 cm. Change `SCAN` in `obstacles.py` and
run again to try other distances. Anything at least 50 cm away is clear.

If you change dependencies, run `pixi lock` and check that each target has wheels.
Celeste does not build source distributions on the device.
