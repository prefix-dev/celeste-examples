# Astro site

A static [Astro](https://astro.build) website, built on this computer and served from the device on
`127.0.0.1:4321`. It is a test load for forwarded HTTP applications: ten pages of text, a stylesheet
and scripts, twelve photo-sized images in three responsive WebP widths, and downloads of 1, 10 and
50 MB that do not compress. A page on the site and a script on this computer measure how fast it
all crosses the forward.

`pixi.toml` declares the port:

```toml
[tool.celeste.ports]
site = { port = 4321, protocol = "http" }
```

The device runs `serve.mjs`, a file server on Node's standard library, so it installs `nodejs` and
nothing else. The server sends every file uncompressed with `Cache-Control: no-store`, so each load
moves every byte across the forward again, and runs are comparable.

## Build it

From this directory:

```sh
pixi run build
```

This installs Astro from npm, generates the images and downloads from a fixed seed (the same bytes
on every computer), and builds the site into `dist/`, about 65 MB. `celeste run` ships `dist/` and
`serve.mjs`; without a build it stops because `dist` matches no file. Build again after changing
`src/`.

## Run it

```sh
celeste run --node <device>
```

On a macOS or Windows device, add `--isolation best-effort`.

Once it runs, `run` forwards the port and says where:

```text
celeste: site (4321) at http://127.0.0.1:4321
```

Open it. The footer of every page shows the address it came from and how long the page took to load.

To keep the site running without a terminal, run it detached and forward the port yourself:

```sh
celeste run --node <device> --detach
celeste apps --node <device> port-forward --app astro-site site
```

In the Celeste web app, while the application runs, the device's page lists `astro-site` with its
ports; **Open site** opens the site in a new tab through the fleet, on an origin of its own,
without the CLI. The link needs the `application-pages` feature and a role that may access
applications (operators and up).

## Measure it

Measure the same build in three places and compare:

1. On this computer, with `pixi run start` serving `dist/` locally. This is the baseline: no
   network, no forward.
2. Through `celeste run` or `celeste apps port-forward`, on the address it prints.
3. In the browser through **Open site** in the Celeste web app.

### From a terminal

```sh
pixi run measure http://127.0.0.1:4321 --runs 5
```

Each run requests every file of `dist/` six at a time, as a browser does, then downloads each large
file on its own and checks its SHA-256 digest:

```text
http://127.0.0.1:4321: 52 site files, 3 downloads, 5 runs

run 1  site        52 requests    2.6 MB    156 ms  first byte median     10 ms p95     32 ms  138.2 Mbit/s
run 1  /files/1mb.bin               1.0 MB      7 ms  first byte             1 ms                 1148.6 Mbit/s
run 1  /files/10mb.bin             10.0 MB     58 ms  first byte             3 ms                 1442.7 Mbit/s
run 1  /files/50mb.bin             50.0 MB    211 ms  first byte             2 ms                 1984.6 Mbit/s
```

The `site` row is what a page load feels like: many small requests in parallel, so it follows the
forward's latency, and the first-byte times show how long each request waits. The download rows are
throughput on one connection. The first run also opens the forward's connections; compare later
runs. These numbers are the local baseline from a Linux PC.

For a single number, `curl` reports the rate of one download in bytes per second:

```sh
curl -o /dev/null -w '%{speed_download}\n' http://127.0.0.1:4321/files/50mb.bin
```

### From the browser

Open `/bench/` on the site and press **Run**. The page crawls the site from `/`, loads every page,
stylesheet, script and image it finds six at a time, then downloads the three files and checks
their digests. Each press adds a row, so run it a few times. This is the way to measure **Open
site**, which only a signed-in browser can open.

For single page loads, open the browser's developer tools, check **Disable cache** on the Network
tab and reload `/gallery/`: the bottom line shows the requests, the bytes and when the page loaded.

## What it shows

- Only the declared port is reachable. On a Linux device with strict isolation the server listens
  on the run's own loopback, so the forward is the only way in.
- Ctrl-C stops the application. A page loaded after that fails, and so does a forward that stays
  open in a second terminal, until the application runs again.

`pixi run start` serves the built site on this computer, without a device.
