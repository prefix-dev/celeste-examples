"""Races the CPU against the GPU at rendering the same Mandelbrot zoom, side by side in the terminal.

Both sides run the same per-pixel escape-time loop, compiled for their processor: Numba spreads it
over every CPU core, and NVRTC compiles it into a CUDA kernel through PyTorch's jiterator. Each
frame is rendered at `SUPERSAMPLE` x `SUPERSAMPLE` pixels per terminal pixel and averaged down, so
the picture on screen is antialiased. Both sides render the same frames in the same order, and the
race ends when the GPU has rendered the last one.
"""

import math
import os
import platform
import signal
import sys
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import TextIO

import numba
import numpy as np
import torch
import torch.nn.functional as F
from rich.console import Console, Group
from rich.table import Table
from rich.text import Text

# The output reaches the terminal through a pipe, so the terminal's size can't be queried.
CONSOLE_WIDTH = 100
CONSOLE_HEIGHT = 50
PANE_COLUMNS = CONSOLE_WIDTH // 2 - 2
# Every terminal row shows two pixels, one in each half of the cell.
PANE_ROWS = 20
SUPERSAMPLE = 32
IMAGE_WIDTH = PANE_COLUMNS * SUPERSAMPLE
IMAGE_HEIGHT = 2 * PANE_ROWS * SUPERSAMPLE

# The zoom heads into Seahorse Valley, which stays detailed all the way down to the limits of float32.
CENTER = (-0.743643887037151, 0.131825904205330)
FIRST_VIEW_WIDTH = 3.2
DEEPEST_ZOOM = 1e5
FRAMES = 1500

# Escaping at a large radius instead of 2 makes the fractional escape time smooth.
ESCAPE_RADIUS_SQUARED = 65536.0
REFRESH_PER_SECOND = 12

GPU_KERNEL = f"""
template <typename T> T escape_time(T x, T y, int iterations) {{
    T zr = 0;
    T zi = 0;
    for (int n = 0; n < iterations; ++n) {{
        T zr2 = zr * zr;
        T zi2 = zi * zi;
        if (zr2 + zi2 > T({ESCAPE_RADIUS_SQUARED})) {{
            return T(n + 1) - log2(log2(zr2 + zi2) * T(0.5));
        }}
        zi = T(2) * zr * zi + y;
        zr = zr2 - zi2 + x;
    }}
    return T(-1);
}}
"""


@numba.njit(fastmath=True, inline="always")
def escape_time(x, y, iterations):
    """The CPU twin of `GPU_KERNEL`, kept in float32 like the GPU."""
    zr = np.float32(0)
    zi = np.float32(0)
    for n in range(iterations):
        zr2 = zr * zr
        zi2 = zi * zi
        if zr2 + zi2 > np.float32(ESCAPE_RADIUS_SQUARED):
            return np.float32(n + 1) - np.log2(np.log2(zr2 + zi2) * np.float32(0.5))
        zi = np.float32(2) * zr * zi + y
        zr = zr2 - zi2 + x
    return np.float32(-1)


@numba.njit(parallel=True, fastmath=True, nogil=True)
def escape_times_cpu(xs, ys, iterations):
    escape_times = np.empty((ys.size, xs.size), np.float32)
    for row in numba.prange(ys.size):
        for column in range(xs.size):
            escape_times[row, column] = escape_time(xs[column], ys[row], iterations)
    return escape_times


@dataclass(frozen=True)
class View:
    """The part of the complex plane one frame shows, and how hard each pixel tries to escape."""

    zoom: float
    xs: np.ndarray
    ys: np.ndarray
    iterations: int


def view(index: int) -> View:
    zoom = DEEPEST_ZOOM ** (index / (FRAMES - 1))
    step = FIRST_VIEW_WIDTH / zoom / IMAGE_WIDTH
    xs = CENTER[0] + (np.arange(IMAGE_WIDTH) + 0.5 - IMAGE_WIDTH / 2) * step
    ys = CENTER[1] - (np.arange(IMAGE_HEIGHT) + 0.5 - IMAGE_HEIGHT / 2) * step
    iterations = int(200 + 160 * math.log10(zoom))
    return View(zoom, xs.astype(np.float32), ys.astype(np.float32), iterations)


def to_pixels(escape_times: torch.Tensor) -> np.ndarray:
    """Colors the escape times and averages them down to one RGB pixel per terminal pixel."""
    phases = torch.tensor([0.5, 0.6, 0.7], device=escape_times.device)[:, None, None]
    escaped = escape_times >= 0
    shade = torch.log2(escape_times.clamp(min=0) + 8) * 0.5
    rgb = (0.5 + 0.5 * torch.cos(2 * math.pi * (shade + phases))) * escaped
    pixels = F.avg_pool2d(rgb[None], SUPERSAMPLE)[0]
    return (pixels * 255).round().to(torch.uint8).permute(1, 2, 0).cpu().numpy()


def render_cpu(index: int) -> np.ndarray:
    frame = view(index)
    return to_pixels(torch.from_numpy(escape_times_cpu(frame.xs, frame.ys, frame.iterations)))


def gpu_renderer() -> Callable[[int], np.ndarray]:
    kernel = torch.cuda.jiterator._create_jit_fn(GPU_KERNEL, iterations=0)

    def render_gpu(index: int) -> np.ndarray:
        frame = view(index)
        xs = torch.from_numpy(frame.xs).cuda()[None, :]
        ys = torch.from_numpy(frame.ys).cuda()[:, None]
        return to_pixels(kernel(xs, ys, iterations=frame.iterations))

    return render_gpu


@dataclass(frozen=True)
class Frame:
    index: int
    pixels: np.ndarray


class Lane:
    """One side of the race, rendering the frames in order on its own thread.

    Only the lane's thread writes `durations` and `latest`; the display reads them.
    """

    def __init__(self, title: str, render: Callable[[int], np.ndarray]):
        self.title = title
        self.render = render
        self.durations: list[float] = []
        self.latest: Frame | None = None

    def run(self, stop: threading.Event) -> None:
        for index in range(FRAMES):
            start = time.perf_counter()
            pixels = self.render(index)
            if stop.is_set():
                return
            self.durations.append(time.perf_counter() - start)
            self.latest = Frame(index, pixels)

    def zoom(self) -> float:
        return view(self.latest.index).zoom if self.latest else 1.0


BLANK = np.zeros((2 * PANE_ROWS, PANE_COLUMNS, 3), np.uint8)
RESET = "\x1b[0m"


def picture_rows(pixels: np.ndarray) -> list[str]:
    """Draws RGB pixels with upper half blocks, so every terminal cell shows one pixel above another."""
    rows = pixels.tolist()
    return [
        "".join(
            f"\x1b[38;2;{r};{g};{b};48;2;{r2};{g2};{b2}m▀" for (r, g, b), (r2, g2, b2) in zip(top, bottom, strict=True)
        )
        + RESET
        for top, bottom in zip(rows[0::2], rows[1::2], strict=True)
    ]


def rule(left: str, label: str, right: str) -> str:
    """A pane's top or bottom border, with the label centered in it."""
    label = f" {label} "
    space = PANE_COLUMNS - len(label)
    return f"{left}{'─' * (space // 2)}{label}{'─' * (space - space // 2)}{right}"


class Display:
    """Redraws the race in place, below whatever was written before it.

    It writes the escape codes itself rather than through rich, whose layout of two pictures costs
    tens of milliseconds while holding the GIL, which starves the thread that feeds the GPU. The
    picture of a pane whose frame hasn't changed since the last draw is skipped over, not rewritten.
    """

    def __init__(self, out: TextIO, cpu: Lane, gpu: Lane):
        self.out = out
        self.cpu = cpu
        self.gpu = gpu
        self.drawn: dict[str, Frame | None] = {}
        self.lines = 0

    def draw(self, elapsed: float) -> None:
        panes = [self.pane(lane, elapsed) for lane in (self.cpu, self.gpu)]
        lines = ["".join(parts) for parts in zip(*panes, strict=True)]
        if result := speedup(self.cpu, self.gpu):
            frames, factor = result
            verdict = f"\x1b[1;32mGPU {factor:,.0f}× faster{RESET} on {frames}, which both have rendered"
        else:
            verdict = f"\x1b[2mWaiting for the CPU's first frame…{RESET}"
        lines.append(verdict + "\x1b[K")
        back = f"\x1b[{self.lines}F" if self.lines else ""
        self.out.write(back + "\n".join(lines) + "\n")
        self.out.flush()
        self.lines = len(lines)

    def pane(self, lane: Lane, elapsed: float) -> list[str]:
        frame = lane.latest
        if lane.title in self.drawn and self.drawn[lane.title] is frame:
            rows = [f"\x1b[{PANE_COLUMNS + 2}C"] * PANE_ROWS
        else:
            rows = [f"│{row}│" for row in picture_rows(frame.pixels if frame else BLANK)]
            self.drawn[lane.title] = frame
        frames = len(lane.durations)
        rate = frames / elapsed if elapsed > 0 else 0.0
        subtitle = f"{frames}/{FRAMES} frames · {rate:.1f} fps · zoom {lane.zoom():,.0f}×"
        return [rule("╭", lane.title, "╮"), *rows, rule("╰", subtitle, "╯")]


def speedup(cpu: Lane, gpu: Lane) -> tuple[str, float] | None:
    """The frames both lanes rendered, and how many times faster the GPU rendered them."""
    both = min(len(cpu.durations), len(gpu.durations))
    if both == 0:
        return None
    frames = "the first frame" if both == 1 else f"the first {both} frames"
    return frames, sum(cpu.durations[:both]) / sum(gpu.durations[:both])


def summary(cpu: Lane, gpu: Lane, elapsed: float) -> Group:
    table = Table(box=None, padding=(0, 2))
    for column in ("", "frames", "fps", "deepest zoom"):
        table.add_column(column, justify="right")
    for name, lane in (("CPU", cpu), ("GPU", gpu)):
        frames = len(lane.durations)
        table.add_row(name, f"{frames}", f"{frames / elapsed:.1f}", f"{lane.zoom():,.0f}×")
    return Group(Text(f"Race over after {elapsed:.1f}s", style="bold"), table)


def main() -> int:
    console = Console(width=CONSOLE_WIDTH, height=CONSOLE_HEIGHT, force_terminal=True, color_system="truecolor")
    if not torch.cuda.is_available():
        console.print("This demo races the CPU against a CUDA GPU, and PyTorch sees no CUDA GPU here.")
        return 1

    properties = torch.cuda.get_device_properties(0)
    console.print(
        Text.assemble(
            ("Mandelbrot zoom race", "bold"),
            f" · {platform.node()} · torch {torch.__version__} · CUDA {torch.version.cuda}",
        )
    )
    console.print(
        f"Every frame is {IMAGE_WIDTH}×{IMAGE_HEIGHT} pixels,"
        f" averaged down {SUPERSAMPLE}×{SUPERSAMPLE} to fit the terminal.",
        style="dim",
    )

    with console.status("Compiling the escape-time loop with Numba for the CPU and NVRTC for the GPU…"):
        render_gpu = gpu_renderer()
        render_cpu(0)
        render_gpu(0)
        torch.cuda.synchronize()

    cpu = Lane(f"CPU · {os.cpu_count()} × {platform.machine()} cores", render_cpu)
    gpu = Lane(f"GPU · {properties.name}, {properties.multi_processor_count} SMs", render_gpu)
    stop = threading.Event()
    for signal_number in (signal.SIGINT, signal.SIGTERM):
        signal.signal(signal_number, lambda *_: stop.set())

    threads = [threading.Thread(target=lane.run, args=(stop,), name=lane.title) for lane in (cpu, gpu)]
    start = time.perf_counter()
    for thread in threads:
        thread.start()
    display = Display(sys.stdout, cpu, gpu)
    sys.stdout.write("\x1b[?25l")
    try:
        while threads[1].is_alive() and not stop.is_set():
            display.draw(time.perf_counter() - start)
            time.sleep(1 / REFRESH_PER_SECOND)
        elapsed = time.perf_counter() - start
        stop.set()
        display.draw(elapsed)
    finally:
        sys.stdout.write("\x1b[?25h")
    for thread in threads:
        thread.join()
    console.print(summary(cpu, gpu, elapsed))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
