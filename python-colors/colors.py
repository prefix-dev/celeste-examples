"""Print a colorful report about the device this runs on.

Example application for `prefix-os run`: it needs nothing from the device
beyond the environment in pixi.lock and this file.
"""

import colorsys
import os
import platform
import socket
import time

from rich.console import Console
from rich.panel import Panel
from rich.progress import track
from rich.table import Table
from rich.text import Text

# `prefix-os run` forwards output through a pipe, so rich would see no
# terminal and drop the colors. Force them unless NO_COLOR asks otherwise.
console = Console(force_terminal="NO_COLOR" not in os.environ, width=72)


def rainbow(message: str) -> Text:
    """Color each character of `message` along the hue circle."""
    text = Text()
    for index, char in enumerate(message):
        r, g, b = colorsys.hsv_to_rgb(index / max(len(message), 1), 0.8, 1.0)
        text.append(char, style=f"bold #{int(r * 255):02x}{int(g * 255):02x}{int(b * 255):02x}")
    return text


def device_table() -> Table:
    table = Table(show_header=False, box=None, padding=(0, 2))
    table.add_column(style="bold cyan")
    table.add_column(style="white")
    table.add_row("host", socket.gethostname())
    table.add_row("system", f"{platform.system()} {platform.release()}")
    table.add_row("machine", platform.machine())
    table.add_row("python", platform.python_version())
    table.add_row("prefix", os.environ.get("CONDA_PREFIX", "-"))
    table.add_row("cwd", os.getcwd())
    return table


def gradient_bar(width: int = 64) -> Text:
    bar = Text()
    for column in range(width):
        r, g, b = colorsys.hsv_to_rgb(column / width, 1.0, 1.0)
        bar.append(" ", style=f"on #{int(r * 255):02x}{int(g * 255):02x}{int(b * 255):02x}")
    return bar


def main() -> None:
    console.print(Panel(rainbow("Hello from prefix-os!"), expand=False, border_style="magenta"))
    console.print(device_table())
    console.print()
    console.print(gradient_bar())
    console.print()
    for _ in track(range(20), description="[green]warming up the robot...", console=console):
        time.sleep(0.05)
    console.print(":sparkles: [bold green]done[/] :robot:")


if __name__ == "__main__":
    main()
