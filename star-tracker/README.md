# Star tracker

Which star is that, right above you?
This example puts the answer on an e-ink display, and draws it again every 3 minutes while the Earth turns.
You set your location and the field of view on a web page, which you open through Celeste.

It shows the stars, the constellations, the Moon in its current phase, the planets and the space station.
It draws what is above the clouds, so also during the day.
The side of the chart tells you whether it's night and how cloudy it is, so you know if going outside makes sense!

The display is a Pimoroni Inky Impression 4" with the six colors of E Ink Spectra 6, on a Raspberry Pi Zero 2 W.
Any other device works too, then you only have the web page.

## Try it on your computer

```sh
pixi run track --place Rotterdam
```

Open <http://127.0.0.1:8378>.

The `ruben-arts` channel is private, so you need access to it and a login: `pixi auth login prefix.dev --oauth --oauth-scope channel:read --oauth-scope offline_access`.

## Run it on a device

Start with an up to date device:

```sh
celeste device update <device>
```

You need Celeste 0.20.0 or later on the device, because older versions give applications no internet.
For the display you also need a prefix-os from 24 December 2026 or later, because that one gives applications access to it.

```sh
celeste run --device <device> --detach track --display --place Rotterdam
```

Leave out `--display` when the device has none.

Did you change the code?
Add `--restart-task`, so the device keeps the environment it already has.
With `--replace` it starts from scratch, which takes a Pi Zero minutes.

Only one application can use the display, so stop [eink-chat](../eink-chat) if it runs on the same device:

```sh
celeste task stop chat --workspace eink-chat --device <device>
```

## Set your location

In Celeste, open the task and go to its **Ports** tab, or forward the port to your computer:

```sh
celeste workspace port-forward track sky --workspace star-tracker --device <device>
```

Search for a place, let your browser tell your location, or type the coordinates.
The field of view goes from 10 degrees, straight up, to 180 degrees, the whole sky.
The narrower you make it, the fainter the stars it shows.
The sky on the page is a preview until you save it.

North is at the top and east is on the left.
That looks wrong, until you hold the chart above your head.

The device forgets these settings when the task starts again, so put your own place and field in the command: `track --display --place Rotterdam --field 90`.

## Give the display some rest

You can change the 3 minutes on the page, to every minute or up to 15 minutes.
A refresh takes 20 seconds, or 11 when you choose paler colors.
[Waveshare](https://spotpear.com/wiki/Raspberry-Pi-Jetson-Nano-Arduino-STM32-4-inch-e-Paper-Ink-Spectra-E6-600x400-Screen-Display.html) sells a panel of the same type and recommends at least 3 minutes between refreshes, so keep it at that for a display that stays on your wall.
The page itself updates every minute.

## Where the sky comes from

The device gets everything from the internet, and none of it needs a key:

| What | Source | How often |
| --- | --- | --- |
| Stars | The Hipparcos catalogue at [NASA HEASARC](https://heasarc.gsfc.nasa.gov/) | When the Earth has turned past the stars it has |
| Sun, Moon and planets | [JPL Horizons](https://ssd.jpl.nasa.gov/horizons/) | Once a day |
| Space station | [wheretheiss.at](https://wheretheiss.at/) | Every 5 minutes |
| Places, clouds and time zones | [Open-Meteo](https://open-meteo.com/), CC BY 4.0 | Every 15 minutes |
| Constellations and star names | [d3-celestial](https://github.com/ofrohn/d3-celestial) by Olaf Frohn | At the start |

When one of them does not answer, the rest of the chart is still drawn and it names the one that is missing.

The device works out itself what is above you, from the time and your location.
That is in `chart.py`, and what it asks the internet is in `sources.py`.
