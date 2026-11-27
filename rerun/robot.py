"""A rover driving laps of a room, mapping it with a lidar, streamed to Rerun.

The application serves the recording on Rerun's gRPC port 9876, inside the
device only; `prefix-os run` forwards it to this computer, where Rerun's
viewer reads it (`pixi run viewer`).
"""

import math
import os
import time

import numpy as np
import rerun as rr
import rerun.blueprint as rrb

STREAM_PORT = 9876

ROOM = 10.0  # The room is a square from -ROOM to ROOM, in metres.
# Each obstacle's centre and radius, clear of the rover's path.
OBSTACLES = np.array(
    [[3.5, 0.0, 1.2], [-3.5, 0.0, 1.0], [0.0, 6.5, 1.3], [6.5, -6.5, 1.0], [-6.5, 6.0, 0.8], [-5.0, -6.5, 0.9]]
)
RAYS = 180
RANGE = 12.0
RATE = 20  # Steps per second.
GRID = 200  # Cells of the occupancy map along each side.
MAP = ROOM + 0.5  # The map reaches a little past the walls, so they show.
NEAR = 0.8  # An obstacle closer than this, in metres from the rover's centre, is reported.


def pose(t: float) -> tuple[np.ndarray, float]:
    """The rover's position and heading at `t` seconds: a figure eight."""
    x = 6.5 * math.sin(t * 0.25)
    y = 6.5 * math.sin(t * 0.5) / 2
    dx = 6.5 * 0.25 * math.cos(t * 0.25)
    dy = 6.5 * 0.5 * math.cos(t * 0.5) / 2
    return np.array([x, y]), math.atan2(dy, dx)


def scan(position: np.ndarray, heading: float) -> np.ndarray:
    """Angle and distance of `RAYS` rays around the rover to the walls and obstacles."""
    angles = heading + np.linspace(-math.pi, math.pi, RAYS, endpoint=False)
    directions = np.stack([np.cos(angles), np.sin(angles)], axis=1)
    distances = np.full(RAYS, RANGE)
    # The walls, as the lines x = ±ROOM and y = ±ROOM.
    for axis in (0, 1):
        for wall in (-ROOM, ROOM):
            with np.errstate(divide="ignore", invalid="ignore"):
                hit = (wall - position[axis]) / directions[:, axis]
            distances = np.where((hit > 0) & (hit < distances), hit, distances)
    # The obstacles, as circles.
    for cx, cy, radius in OBSTACLES:
        offset = position - np.array([cx, cy])
        b = directions @ offset
        c = offset @ offset - radius * radius
        root = b * b - c
        hit = -b - np.sqrt(np.maximum(root, 0.0))
        distances = np.where((root >= 0) & (hit > 0) & (hit < distances), hit, distances)
    return np.stack([angles, distances], axis=1)


def read(path: str) -> str | None:
    try:
        with open(path) as file:
            return file.read()
    except OSError:
        return None


def device_vitals() -> dict[str, float]:
    """What the device says about itself, where it says it."""
    vitals = {}
    temperature = read("/sys/class/thermal/thermal_zone0/temp")
    if temperature is not None:
        vitals["cpu_temperature"] = int(temperature) / 1000
    if hasattr(os, "getloadavg"):
        vitals["load"] = os.getloadavg()[0]
    meminfo = read("/proc/meminfo")
    if meminfo is not None:
        fields = dict(line.split(":", 1) for line in meminfo.splitlines() if ":" in line)
        total = int(fields["MemTotal"].split()[0])
        available = int(fields["MemAvailable"].split()[0])
        vitals["memory_used_percent"] = 100 * (total - available) / total
    return vitals


def blueprint() -> rrb.Blueprint:
    return rrb.Blueprint(
        rrb.Horizontal(
            rrb.Spatial3DView(name="Rover", origin="/world"),
            rrb.Vertical(
                rrb.Spatial2DView(name="Occupancy map", origin="/map"),
                rrb.TimeSeriesView(name="Rover", origin="/rover/telemetry"),
                rrb.TimeSeriesView(name="Device", origin="/device"),
                rrb.TextLogView(name="Events", origin="/events"),
            ),
            column_shares=[3, 2],
        ),
        collapse_panels=True,
    )


def log_room() -> None:
    corners = [[-ROOM, -ROOM, 0], [ROOM, -ROOM, 0], [ROOM, ROOM, 0], [-ROOM, ROOM, 0], [-ROOM, -ROOM, 0]]
    rr.log("world/room", rr.LineStrips3D([corners], colors=[120, 120, 120], radii=0.05), static=True)
    rr.log(
        "world/obstacles",
        rr.Cylinders3D(
            lengths=np.full(len(OBSTACLES), 1.0),
            radii=OBSTACLES[:, 2],
            centers=np.column_stack([OBSTACLES[:, :2], np.full(len(OBSTACLES), 0.5)]),
            colors=[90, 110, 160],
        ),
        static=True,
    )


def to_cell(points: np.ndarray) -> np.ndarray:
    cells = ((points + MAP) / (2 * MAP) * GRID).astype(int)
    return np.clip(cells, 0, GRID - 1)


def main() -> None:
    rr.init("prefix_os_rover")
    rr.serve_grpc(grpc_port=STREAM_PORT, server_memory_limit="256MiB", default_blueprint=blueprint())
    print(f"streaming on port {STREAM_PORT}; watch it with `pixi run viewer`", flush=True)

    log_room()
    evidence = np.zeros((GRID, GRID), dtype=np.float32)
    trail: list[list[float]] = []
    previous = None
    lap = 0
    start = time.monotonic()
    step = 0
    while True:
        t = step / RATE
        rr.set_time("sim_time", duration=t)
        position, heading = pose(t)
        rays = scan(position, heading)
        hits = position + rays[:, 1:2] * np.stack([np.cos(rays[:, 0]), np.sin(rays[:, 0])], axis=1)
        hit = rays[:, 1] < RANGE

        rr.log(
            "world/rover",
            rr.Transform3D(
                translation=[position[0], position[1], 0.25],
                rotation=rr.RotationAxisAngle(axis=[0, 0, 1], radians=heading),
            ),
        )
        rr.log("world/rover/body", rr.Boxes3D(half_sizes=[0.6, 0.4, 0.25], colors=[230, 120, 40]))
        rr.log("world/rover/heading", rr.Arrows3D(vectors=[[1.2, 0, 0]], colors=[255, 200, 60]))
        distance = rays[hit, 1]
        shade = (255 * (1 - distance / RANGE)).astype(np.uint8)
        rr.log(
            "world/lidar",
            rr.Points3D(
                np.column_stack([hits[hit], np.full(hit.sum(), 0.4)]),
                colors=np.column_stack([255 - shade, shade, np.full_like(shade, 255)]),
                radii=0.06,
            ),
        )
        trail.append([position[0], position[1], 0.02])
        rr.log("world/trail", rr.LineStrips3D([trail[-400:]], colors=[60, 200, 120], radii=0.03))

        # The occupancy map: evidence for every cell a ray ended in, fading
        # slowly, with the rover drawn on it.
        cells = to_cell(hits[hit])
        np.add.at(evidence, (GRID - 1 - cells[:, 1], cells[:, 0]), 1.0)
        evidence *= 0.999
        if step % (RATE // 2) == 0:
            image = np.clip(evidence * 40, 0, 255).astype(np.uint8)
            rgb = np.stack([image, image, image], axis=-1)
            column, row = to_cell(position[None, :])[0]
            row = GRID - 1 - row
            rgb[max(row - 2, 0) : row + 3, max(column - 2, 0) : column + 3] = [230, 120, 40]
            rr.log("map", rr.Image(rgb))

        if previous is not None:
            rr.log("rover/telemetry/speed", rr.Scalars(float(np.linalg.norm(position - previous)) * RATE))
        rr.log("rover/telemetry/nearest_obstacle", rr.Scalars(float(rays[:, 1].min())))
        previous = position

        if step % RATE == 0:
            for name, value in device_vitals().items():
                rr.log(f"device/{name}", rr.Scalars(value))
            if rays[:, 1].min() < NEAR:
                rr.log("events", rr.TextLog(f"obstacle {rays[:, 1].min():.2f} m away", level=rr.TextLogLevel.WARN))
        if int(t * 0.25 / (2 * math.pi)) > lap:
            lap += 1
            rr.log("events", rr.TextLog(f"lap {lap} done", level=rr.TextLogLevel.INFO))

        step += 1
        # Real time: each step waits for its moment, so a slow step catches up.
        delay = start + step / RATE - time.monotonic()
        if delay > 0:
            time.sleep(delay)


if __name__ == "__main__":
    main()
