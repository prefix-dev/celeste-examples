"""Races pure Python, Mojo on the CPU and Mojo on the GPU at rendering the same Mandelbrot zoom.

All three lanes run the same per-pixel escape-time loop in float64: `escape_time` below in CPython on
one core, `escape_times` in escape.mojo on the CPU (cpu.mojo: SIMD, every core but two) and on the
GPU (gpu.mojo: one thread per pixel). `mojo run` compiles each Mojo lane in memory, so the device
needs no C compiler. Every lane renders in its own process and times its own frames, so the GIL slows
none of them. They render the same frames in the same order; each frame is rendered at `SUPERSAMPLE` x
`SUPERSAMPLE` points per terminal pixel, then colored and averaged down to RGB pixels by the lane
itself, so this process only draws them. The race ends when every Mojo lane has
rendered the last frame. A Mojo lane that can't run here, such as the GPU lane on a machine without a
GPU Mojo supports, says why in its pane and sits the race out.
"""

import math
import multiprocessing
import os
import platform
import signal
import subprocess
import sys
import tempfile
import threading
import time
from array import array
from dataclasses import dataclass
from multiprocessing.connection import Connection
from typing import TextIO

# The output reaches the terminal through a pipe, so the terminal's size can't be queried. Three
# panes of PANE_COLUMNS plus their borders fill 99 of 100 columns.
PANE_COLUMNS = 31
# Every terminal row shows two pixels, one in each half of the cell.
PANE_ROWS = 16
SUPERSAMPLE = 4
IMAGE_WIDTH = PANE_COLUMNS * SUPERSAMPLE
IMAGE_HEIGHT = 2 * PANE_ROWS * SUPERSAMPLE

# The zoom heads into Seahorse Valley, which stays detailed down to the limits of float64.
CENTER = (-0.743643887037151, 0.131825904205330)
FIRST_VIEW_WIDTH = 3.2
DEEPEST_ZOOM = 1e12
FRAMES = 4000

# Escaping at a large radius instead of 2 makes the fractional escape time smooth.
ESCAPE_RADIUS_SQUARED = 65536.0
REFRESH_PER_SECOND = 10

# The Mojo CPU lane leaves one core to the Python lane and one to this process.
CPU_WORKERS = max(1, (os.cpu_count() or 1) - 2)


def escape_time(x: float, y: float, iterations: int) -> float:
    """Smooth escape time of `x + iy`, or -1 for points that never escape. The Python twin of the Mojo loop."""
    zr = 0.0
    zi = 0.0
    for n in range(iterations):
        zr2 = zr * zr
        zi2 = zi * zi
        if zr2 + zi2 > ESCAPE_RADIUS_SQUARED:
            return n + 1 - math.log2(math.log2(zr2 + zi2) * 0.5)
        zi = 2.0 * zr * zi + y
        zr = zr2 - zi2 + x
    return -1.0


@dataclass(frozen=True)
class View:
    """The part of the complex plane one frame shows, and how hard each point tries to escape."""

    zoom: float
    step: float
    iterations: int


def view(index: int) -> View:
    zoom = DEEPEST_ZOOM ** (index / (FRAMES - 1))
    return View(zoom, FIRST_VIEW_WIDTH / zoom / IMAGE_WIDTH, int(200 + 160 * math.log10(zoom)))


def escape_times_python(index: int) -> array:
    """Escape times of every point of frame `index`, row by row, in pure Python."""
    frame = view(index)
    width, height, step = IMAGE_WIDTH, IMAGE_HEIGHT, frame.step
    times = array("d")
    for j in range(height):
        y = CENTER[1] - (j + 0.5 - height / 2.0) * step
        for i in range(width):
            times.append(escape_time(CENTER[0] + (i + 0.5 - width / 2.0) * step, y, frame.iterations))
    return times


def render_python(index: int) -> bytes:
    """The RGB pixels of frame `index`, rendered and colored in pure Python."""
    return to_pixels(escape_times_python(index))


PIXELS = PANE_COLUMNS * 2 * PANE_ROWS


class MojoRenderer:
    """One Mojo lane's process, `mojo run <source>`, serving one frame per request (see escape.mojo).

    The process runs in its own process group, out of reach of Ctrl-C, and exits when `close` closes
    its standard input. After `start`, `name` names the hardware it renders on, or `unavailable` says
    why it can't render here.
    """

    def __init__(self, source: str):
        here = os.path.dirname(os.path.abspath(__file__))
        mojo = os.path.join(sys.prefix, "bin", "mojo")
        # Mojo finds its standard library through MODULAR_HOME, which environment activation sets.
        env = {"MODULAR_HOME": os.path.join(sys.prefix, "share", "max"), **os.environ}
        self.errors = tempfile.TemporaryFile()
        self.process = subprocess.Popen(
            [mojo, "run", os.path.join(here, source)],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=self.errors,
            env=env,
            process_group=0,
        )
        self.reply = bytearray(8 + 3 * PIXELS)
        self.name = ""
        self.unavailable: str | None = None

    def start(self) -> None:
        """Waits for the lane to compile and report whether it can render."""
        status, _, detail = self.process.stdout.readline().decode().strip().partition(" ")
        if status == "ready":
            self.name = detail
            return
        self.unavailable = detail or self.compile_error()
        self.close()

    def compile_error(self) -> str:
        self.errors.seek(0)
        lines = [line.strip() for line in self.errors.read().decode(errors="replace").splitlines() if line.strip()]
        if any("'double' is not supported" in line for line in lines):
            return "this GPU has no float64 arithmetic"
        return lines[-1] if lines else f"mojo exited with status {self.process.wait()}"

    def render(self, index: int) -> tuple[float, bytes]:
        """Seconds the lane spent rendering and coloring frame `index`, and the frame's RGB pixels."""
        frame = view(index)
        request = array(
            "d", [IMAGE_WIDTH, IMAGE_HEIGHT, *CENTER, frame.step, frame.iterations, CPU_WORKERS, SUPERSAMPLE]
        )
        self.process.stdin.write(request.tobytes())
        self.process.stdin.flush()
        reply = memoryview(self.reply)
        done = 0
        while done < len(self.reply):
            got = self.process.stdout.readinto(reply[done:])
            if not got:
                raise EOFError("the Mojo lane exited")
            done += got
        return array("d", self.reply[:8])[0], bytes(self.reply[8:])

    def close(self) -> None:
        if self.process.stdin and not self.process.stdin.closed:
            self.process.stdin.close()
        try:
            self.process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            self.process.kill()
            self.process.wait()


@dataclass(frozen=True)
class Frame:
    index: int
    pixels: bytes


class Lane:
    """One side of the race. Only the lane's own thread writes `durations` and `latest`; the display reads them."""

    def __init__(self, name: str, title: str, unavailable: str | None = None):
        self.name = name
        self.title = title
        self.unavailable = unavailable
        self.durations: list[float] = []
        self.latest: Frame | None = None
        self.done_at: float | None = None

    def finish(self, index: int, duration: float, pixels: bytes) -> None:
        self.durations.append(duration)
        self.latest = Frame(index, pixels)
        if index == FRAMES - 1:
            self.done_at = time.perf_counter()

    def racing_time(self, start: float, now: float) -> float:
        """Seconds the lane has been racing: until its last frame, or until `now` while it hasn't finished."""
        return (self.done_at or now) - start

    def rate(self, start: float, now: float) -> str:
        seconds = self.racing_time(start, now)
        fps = len(self.durations) / seconds if seconds > 0 else 0.0
        return f"{fps:.1f}" if fps < 10 else f"{fps:.0f}"

    def zoom(self) -> float:
        return view(self.latest.index).zoom if self.latest else 1.0


def run_mojo(lane: Lane, renderer: MojoRenderer, stop: threading.Event) -> None:
    for index in range(FRAMES):
        if stop.is_set():
            return
        try:
            duration, pixels = renderer.render(index)
        except (EOFError, OSError):
            stop.set()
            return
        lane.finish(index, duration, pixels)


def python_worker(connection: Connection) -> None:
    """Renders every frame in its own process and sends each one back as soon as it's done."""
    # Ctrl-C reaches the whole process group; the parent decides when this process stops.
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    for index in range(FRAMES):
        start = time.perf_counter()
        pixels = render_python(index)
        connection.send((index, time.perf_counter() - start, pixels))


def receive_python(lane: Lane, connection: Connection) -> None:
    try:
        while True:
            index, duration, pixels = connection.recv()
            lane.finish(index, duration, pixels)
    except (EOFError, OSError):
        return


PHASES = (0.5, 0.6, 0.7)
RESET = "\x1b[0m"


def color(escape_time: float) -> tuple[float, float, float]:
    if escape_time < 0:
        return (0.0, 0.0, 0.0)
    shade = math.log2(escape_time + 8) * 0.5
    return tuple(0.5 + 0.5 * math.cos(2 * math.pi * (shade + phase)) for phase in PHASES)


def to_pixels(escape_times: array) -> bytes:
    """Colors the escape times and averages them down to one RGB pixel per terminal pixel, row by row.

    `color_pixel` in escape.mojo is its Mojo twin.
    """
    colors = [color(t) for t in escape_times]
    scale = 255 / (SUPERSAMPLE * SUPERSAMPLE)
    pixels = bytearray()
    for row in range(2 * PANE_ROWS):
        for column in range(PANE_COLUMNS):
            r = g = b = 0.0
            for dy in range(SUPERSAMPLE):
                base = (row * SUPERSAMPLE + dy) * IMAGE_WIDTH + column * SUPERSAMPLE
                for cr, cg, cb in colors[base : base + SUPERSAMPLE]:
                    r += cr
                    g += cg
                    b += cb
            pixels += bytes((int(r * scale + 0.5), int(g * scale + 0.5), int(b * scale + 0.5)))
    return bytes(pixels)


BLANK = bytes(3 * PIXELS)


def picture_rows(pixels: bytes) -> list[str]:
    """Draws RGB pixels with upper half blocks, so every terminal cell shows one pixel above another."""
    stride = 3 * PANE_COLUMNS
    rows = []
    for top in range(0, len(pixels), 2 * stride):
        upper = pixels[top : top + stride]
        lower = pixels[top + stride : top + 2 * stride]
        cells = (
            f"\x1b[38;2;{upper[i]};{upper[i + 1]};{upper[i + 2]};48;2;{lower[i]};{lower[i + 1]};{lower[i + 2]}m▀"
            for i in range(0, stride, 3)
        )
        rows.append("".join(cells) + RESET)
    return rows


def message_rows(text: str) -> list[str]:
    """`text` wrapped and centered in an otherwise empty pane."""
    lines, line = [], ""
    for word in text.split():
        if line and len(line) + 1 + len(word) > PANE_COLUMNS - 2:
            lines.append(line)
            line = word
        else:
            line = f"{line} {word}".strip()
    lines.append(line)
    lines = [line[: PANE_COLUMNS - 2] for line in lines[:PANE_ROWS]]
    top = (PANE_ROWS - len(lines)) // 2
    rows = [""] * top + lines + [""] * (PANE_ROWS - top - len(lines))
    return [f"\x1b[2m{row:^{PANE_COLUMNS}}{RESET}" for row in rows]


def rule(left: str, label: str, right: str) -> str:
    """A pane's top or bottom border, with the label centered in it."""
    label = f" {label[: PANE_COLUMNS - 2]} " if label else ""
    space = PANE_COLUMNS - len(label)
    return f"{left}{'─' * (space // 2)}{label}{'─' * (space - space // 2)}{right}"


SUPERSCRIPTS = str.maketrans("0123456789", "⁰¹²³⁴⁵⁶⁷⁸⁹")


def magnification(zoom: float) -> str:
    """`zoom` as `123×`, or as `1.2×10⁹` once the digits would no longer fit under a pane."""
    if zoom < 1000:
        return f"{zoom:.0f}×"
    exponent = math.floor(math.log10(zoom))
    mantissa = round(zoom / 10**exponent, 1)
    if mantissa >= 10:
        mantissa, exponent = 1.0, exponent + 1
    return f"{mantissa:.1f}×10{str(exponent).translate(SUPERSCRIPTS)}"


class Display:
    """Redraws the race in place, below whatever was written before it.

    A pane whose frame hasn't changed since the last draw is skipped over rather than rewritten.
    """

    def __init__(self, out: TextIO, python: Lane, mojo_lanes: list[Lane]):
        self.out = out
        self.python = python
        self.lanes = [python, *mojo_lanes]
        self.drawn: dict[str, Frame | None] = {}
        self.lines = 0

    def draw(self, start: float, now: float) -> None:
        panes = [self.pane(lane, start, now) for lane in self.lanes]
        lines = ["".join(parts) for parts in zip(*panes)]
        factors = [
            f"\x1b[1;32m{lane.name} {factor:,.0f}×{RESET}"
            for lane in self.lanes[1:]
            if (factor := speedup(self.python, lane)) is not None
        ]
        if factors:
            verdict = " · ".join(factors) + " faster than Python on the frames it has rendered"
        else:
            verdict = f"\x1b[2mWaiting for Python's first frame…{RESET}"
        lines.append(verdict + "\x1b[K")
        back = f"\x1b[{self.lines}F" if self.lines else ""
        self.out.write(back + "\n".join(lines) + "\n")
        self.out.flush()
        self.lines = len(lines)

    def pane(self, lane: Lane, start: float, now: float) -> list[str]:
        frame = lane.latest
        if lane.title in self.drawn and self.drawn[lane.title] is frame:
            rows = [f"\x1b[{PANE_COLUMNS + 2}C"] * PANE_ROWS
        elif lane.unavailable:
            rows = [f"│{row}│" for row in message_rows(f"unavailable: {lane.unavailable}")]
            self.drawn[lane.title] = frame
        else:
            rows = [f"│{row}│" for row in picture_rows(frame.pixels if frame else BLANK)]
            self.drawn[lane.title] = frame
        frames = len(lane.durations)
        subtitle = "" if lane.unavailable else f"{frames} · {lane.rate(start, now)} fps · {magnification(lane.zoom())}"
        return [rule("╭", lane.title, "╮"), *rows, rule("╰", subtitle, "╯")]


def speedup(python: Lane, lane: Lane) -> float | None:
    """How many times faster `lane` rendered the frames both it and the Python lane have rendered."""
    both = min(len(python.durations), len(lane.durations))
    if both == 0:
        return None
    return sum(python.durations[:both]) / sum(lane.durations[:both])


def summary(python: Lane, lanes: list[Lane], start: float, now: float) -> str:
    lines = [
        f"\x1b[1mRace over after {now - start:.1f}s{RESET}",
        f"{'':>10}{'frames':>8}{'finished':>10}{'fps':>8}{'deepest zoom':>16}{'vs Python':>12}",
    ]
    for lane in [python, *lanes]:
        if lane.unavailable:
            lines.append(f"{lane.name:>10}  unavailable: {lane.unavailable}")
            continue
        frames = len(lane.durations)
        factor = "" if lane is python or (f := speedup(python, lane)) is None else f"{f:,.0f}×"
        finished = f"{lane.racing_time(start, now):.1f}s" if lane.done_at else "–"
        row = f"{frames:>8}{finished:>10}{lane.rate(start, now):>8}{magnification(lane.zoom()):>16}{factor:>12}"
        lines.append(f"{lane.name:>10}{row}")
    return "\n".join(lines) + "\n"


def main() -> int:
    out = sys.stdout
    out.write(f"\x1b[1mMandelbrot zoom race{RESET} · {platform.node()} · {platform.machine()}\n")
    out.write(
        f"\x1b[2mEvery frame is {IMAGE_WIDTH}×{IMAGE_HEIGHT} points in float64, averaged down to fit the terminal.{RESET}\n"
    )
    out.write("\x1b[2mCompiling cpu.mojo and gpu.mojo…\x1b[0m")
    out.flush()
    renderers = {"cpu": MojoRenderer("cpu.mojo"), "gpu": MojoRenderer("gpu.mojo")}
    try:
        for renderer in renderers.values():
            renderer.start()
            if not renderer.unavailable:
                renderer.render(0)
    except KeyboardInterrupt:
        # The lanes run in their own process group, so Ctrl-C reached only this process.
        for renderer in renderers.values():
            renderer.process.kill()
            renderer.process.wait()
        out.write("\r\x1b[KInterrupted while compiling.\n")
        return 130
    out.write("\r\x1b[K")

    python = Lane("Python", f"Python {platform.python_version()} · 1 core")
    mojo_lanes = [
        Lane("Mojo CPU", f"Mojo · {CPU_WORKERS} CPU cores", renderers["cpu"].unavailable),
        Lane("Mojo GPU", f"Mojo · {renderers['gpu'].name or 'GPU'}", renderers["gpu"].unavailable),
    ]
    stop = threading.Event()
    for signal_number in (signal.SIGINT, signal.SIGTERM):
        signal.signal(signal_number, lambda *_: stop.set())

    # Spawn rather than fork, which copies the parent's threads and pipes into the worker.
    context = multiprocessing.get_context("spawn")
    receiver, sender = context.Pipe(duplex=False)
    worker = context.Process(target=python_worker, args=(sender,), daemon=True)
    worker.start()
    sender.close()
    threading.Thread(target=receive_python, args=(python, receiver), daemon=True).start()
    racers = [
        threading.Thread(target=run_mojo, args=(lane, renderer, stop))
        for lane, renderer in zip(mojo_lanes, renderers.values())
        if not lane.unavailable
    ]
    start = time.perf_counter()
    for thread in racers:
        thread.start()
    display = Display(out, python, mojo_lanes)
    out.write("\x1b[?25l")
    try:
        while any(thread.is_alive() for thread in racers) and not stop.is_set():
            display.draw(start, time.perf_counter())
            time.sleep(1 / REFRESH_PER_SECOND)
        end = time.perf_counter()
        stop.set()
        for thread in racers:
            thread.join()
        display.draw(start, end)
    finally:
        out.write("\x1b[?25h")
        worker.terminate()
        worker.join()
        for renderer in renderers.values():
            renderer.close()
    out.write(summary(python, mojo_lanes, start, end))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
