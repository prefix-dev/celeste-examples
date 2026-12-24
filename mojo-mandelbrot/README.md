# Mojo Mandelbrot demo

Races pure Python, [Mojo](https://www.modular.com/mojo) on the CPU and Mojo on the GPU at
rendering the same Mandelbrot zoom, side by side in the terminal. All three lanes run the same
per-pixel escape-time loop in float64 and dive into Seahorse Valley down to 10¹²×:

- **Python**: `escape_time` in `race.py`, plain CPython on one core.
- **Mojo CPU**: `cpu.mojo`, eight points per SIMD instruction, spread over every core but two.
- **Mojo GPU**: `gpu.mojo`, one GPU thread per point.

Each lane renders and colors its frames itself and times them, and a summary says how many times
faster each Mojo lane was than Python on the frames they have in common. The race ends when every
Mojo lane has rendered the last of 4000 frames, usually while Python is still near the start.

`race.py` starts each Mojo lane with `mojo run` and asks it for one frame at a time over its
standard streams (`escape.mojo` holds the shared loop and the protocol). `mojo run` compiles in
memory, so the device needs nothing beyond `pixi.lock`: no C compiler, no linker. Every lane runs in
its own process, so the GIL slows none of them.

The GPU lane needs a GPU that Mojo supports with float64 arithmetic (like the one in an NVIDIA
Jetson AGX Thor). Elsewhere its pane says why it can't run and the race goes on without it; Apple
GPUs, for example, have no float64.

Mojo and its GPU support come from Modular's conda channel as `max-core`, which publishes builds for
`linux-64`, `linux-aarch64` and `osx-arm64`. There is no Windows build.

## Run it

From this directory:

```sh
celeste run --device <device> start
```

On a macOS device, add `--isolation best-effort`. The first run sends the device the Mojo toolchain,
several hundred megabytes. Each run then spends a few seconds compiling the Mojo lanes before the
race starts. The output is drawn for a terminal 100 columns wide with truecolor support. Ctrl-C ends
the race early and prints the summary of the frames rendered so far.

## What it shows

On a Jetson AGX Thor, Mojo is roughly 100–140× faster than Python on 12 CPU cores and 250–320× on
the GPU, measured on the shallow frames Python gets through. Deeper in, the two Mojo lanes run neck
and neck: rendering in float64 at the same time, Thor's GPU and its CPU cores finish within about a
second of each other, and either may win. Each is faster when it has the device to itself.

The frames agree pixel for pixel at shallow zoom. Deeper in, tiny rounding differences between the
lanes grow at the chaotic edge of the set, so the lanes draw the same shapes with slightly different
speckle there.

`pixi run start` runs the race on this computer, without a device.
