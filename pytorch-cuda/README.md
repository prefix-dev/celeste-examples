# PyTorch CUDA demo

Races a device's CPU against its NVIDIA GPU at rendering the same Mandelbrot zoom, side by side in
the terminal. Both sides run the same per-pixel loop: Numba compiles it for every CPU core, and
PyTorch's jiterator compiles it into a CUDA kernel. The race ends when the GPU has rendered the last
of 1500 frames, and a summary says how many times faster the GPU was.

The same project runs on any Linux or Windows device with an NVIDIA GPU and a CUDA 13 driver (like
an NVIDIA Jetson Orin Nano, or a PC with a GeForce card). The environment is conda-forge's PyTorch
with CUDA, locked for `linux-64`, `linux-aarch64` and `win-64`; each device downloads the build for
its own platform. `osx-arm64` locks the CPU build so the project resolves everywhere, but the demo
needs a CUDA GPU and says so without one.

## Run it

From this directory:

```sh
prefix-os run --node <device>
```

On a Windows device, add `--isolation best-effort`. The first run sends the device PyTorch and its
CUDA libraries, a few gigabytes; later runs fetch nothing. The output is drawn for a terminal 100
columns wide. Ctrl-C ends the race early and prints the summary of the frames rendered so far.

## What it shows

- One `pixi.toml` and its lock decide everything the device runs, whichever NVIDIA GPU it has: no
  image, no container, no CUDA installed on the device by hand, only the GPU driver.
- On Linux the application runs with strict isolation and still reaches the GPU, through the host
  groups the device gives every application.
- `prefix-os apps --node <device> sbom --app pytorch-cuda` lists the exact packages the run's
  environment holds, PyTorch and the CUDA libraries included.

`pixi run start` runs the race on this computer, without a device; it needs a CUDA GPU.
