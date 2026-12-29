# Python colors demo

A small Pixi project that prints a colorful report about the device it runs on, using Python and
[rich](https://github.com/Textualize/rich). It is locked for `linux-64`, `linux-aarch64`,
`linux-riscv64`, `osx-arm64` and `win-64`, so the same project runs on a Linux device with an
x86-64, ARM64 or RISC-V processor (like a Raspberry Pi or an NVIDIA Jetson), a Mac with Apple
silicon, and a Windows PC.

`pixi.toml` defines the `start` task that prints the report, and tells celeste which project files
to ship:

```toml
[tasks]
start = "python colors.py"

[tool.celeste.files]
include = ["colors.py"]
```

## Run it

From this directory:

```sh
celeste run --device <device> start
```

On a macOS or Windows device, add `--isolation best-effort`. The device downloads the packages for
its own platform from `pixi.lock`; a second run sends nothing new. Output is forced to color even
though `celeste run` forwards it through a pipe; set `NO_COLOR=1` in the environment to turn that
off.

After changing dependencies, run `pixi lock` to update `pixi.lock` for every platform.

`pixi run start` prints the report for this computer, without a device.
