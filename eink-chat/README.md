# E-ink hello world

Shows "Hello, World!" on an e-ink display attached to a Raspberry Pi Zero 2 W.
The display is a Pimoroni Inky Impression 4" with the six colors of E Ink Spectra 6.

Pimoroni's [inky](https://github.com/pimoroni/inky) library drives it.
Celeste only runs conda packages, and conda-forge doesn't have `inky`, `gpiodevice` or `spidev`.
So `recipes/` builds them, and `pixi.toml` gets them from the `ruben-arts` channel on prefix.dev.

## Run it

The prefix-os image keeps the SPI bus off, so first turn it on:

```sh
pixi run setup-device <device>
```

This runs [`device/on-device.sh`](device/on-device.sh) as root on the device.
It gives every application on the device access to SPI and the GPIO pins.
A reboot undoes it, so run it again after each one.

Now show the image:

```sh
celeste run --device <device>
```

The display flashes through its colors for about half a minute before the image is there.
It keeps the image without power.

The `ruben-arts` channel is private, so you need access to it and a login: `pixi auth login prefix.dev --oauth --oauth-scope channel:read`.

## Change the image

`render()` in [`hello.py`](hello.py) draws it with Pillow.
You don't need the display to see what it looks like:

```sh
pixi run preview
```

This writes `preview.png`.

## Build the packages

```sh
pixi run -m recipes build
pixi run -m recipes upload
```

`spidev` is compiled, and is cross-compiled for the Pi, so this works from macOS too.
To use a channel of your own, change its name in `recipes/pixi.toml` and `pixi.toml`, then run `pixi lock`.
