# Fleet chat on e-ink

You have a fleet full of devices, and none of them ever hears that you love them.
This example sends a message to all of them at once, and shows it on an e-ink display where there is one.

It has two parts:

- `chat` runs on a device and waits for messages. It also has a page of its own, to chat with only that device.
- `send` is a small page on your computer. It signs in to Celeste, finds the devices that run `chat` and sends them your message.

Messages go through a port that Celeste forwards, so over an iroh connection that it authorizes.
The devices open no port on their network.

Every sender has their own fingerprint as the background, drawn from their Celeste username.
You can send an image too: take a photo with your webcam or phone, or choose a file.
Add a filter to it, and your message becomes the caption.
Your browser scales it to the display, and the device draws it with dots of its six colors.

Browsers only allow the camera on a page with https or on your own computer, so through Celeste or a forwarded port.

The display is a Pimoroni Inky Impression 4" with the six colors of E Ink Spectra 6, on a Raspberry Pi Zero 2 W.

Pimoroni's [inky](https://github.com/pimoroni/inky) library drives it.
Celeste only runs conda packages, and conda-forge doesn't have `inky`, `gpiodevice` or `spidev`.
So `recipes/` builds them, and `pixi.toml` gets them from the `ruben-arts` channel on prefix.dev.

## Start chat on your devices

On a device without a display, messages end up in the log of the task:

```sh
celeste run --device <device> --detach chat
celeste task logs chat --workspace eink-chat --device <device>
```

On a macOS or Windows device, add `--isolation best-effort` before `chat`.

With the display it takes one more step, because the prefix-os image keeps the SPI bus off:

```sh
pixi run setup-device <device>
```

This runs [`device/on-device.sh`](device/on-device.sh) as root on the device.
It gives every application on the device access to SPI and the GPIO pins.
A reboot undoes it, so run it again after each one.
`chat` comes back by itself after a reboot, but it refuses messages until you did, and the page tells you so.

Now start chat with the display:

```sh
celeste run --device <device> --detach chat --display
```

A Pi Zero needs about two minutes to start it the first time.
After a change to the code, add `--restart-task` before `chat` and it's back in a second.
Only use `--display` on a device that has this display, it takes over the GPIO pins the display uses.

The display flashes through its colors for 20 seconds before a message is there.
You can bring that down to 11 seconds on the page, but the colors get paler, most of all blue and green.
When more messages arrive in that time, it skips to the newest.

The `ruben-arts` channel is private, so you need access to it and a login: `pixi auth login prefix.dev --oauth --oauth-scope channel:read --oauth-scope offline_access`.
Without `offline_access` that login stops working after an hour.

## Chat with one device in Celeste

Open the device in Celeste, go to the `chat` task run and its Ports tab, and click **Open messages**.
You need the operator role, and the fleet needs the feature "Open ports in the browser".

The page also shows the last 50 messages.
You can show one of them on the display again, or remove it from the list.
Removing it doesn't change what is on the display.

The messages and their images are in `messages.db` on the device, so they're still there after a crash or after `--restart-task`.
Starting `chat` while nothing runs in the workspace, or with `--replace`, gives it a fresh folder, and that deletes them.

If your fleet doesn't have "Open ports in the browser", forward the port to your computer and open the address it prints:

```sh
celeste workspace port-forward chat messages --workspace eink-chat --device <device>
```

## Send to the whole fleet

```sh
pixi run send
```

This opens the page in your browser.
Pick a fleet, or all of them, and send.
Only devices that run `chat` get the message.

The device trusts the name that comes with a message.
Celeste checks who can reach the device, but not that the name is theirs.

## Change the image

`render()` in [`display.py`](display.py) draws it with Pillow.
You don't need the display to see your own fingerprint:

```sh
pixi run preview "I love you" --sender <name>
```

This writes `preview.png`.
To show it on the display without chat, run `celeste run --device <device> hello "I love you" --sender <name>`.

## Build the packages

```sh
pixi run -m recipes build
pixi run -m recipes upload
```

`spidev` is compiled, and is cross-compiled for the Pi, so this works from macOS too.
To use a channel of your own, change its name in `recipes/pixi.toml` and `pixi.toml`, then run `pixi lock`.
