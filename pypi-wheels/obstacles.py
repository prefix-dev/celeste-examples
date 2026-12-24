"""Turn a simulated rover scan into a clearance report."""

import platform

import orjson
from tabulate import tabulate

SCAN = b'{"left": 120, "front": 24, "right": 50, "rear": 87}'
MIN_CLEARANCE_CM = 50


def main() -> None:
    distances = orjson.loads(SCAN)
    rows = [
        (sensor, cm, "blocked" if cm < MIN_CLEARANCE_CM else "clear")
        for sensor, cm in distances.items()
    ]
    print(f"Rover scan on {platform.system()} {platform.machine()}")
    print(tabulate(rows, headers=["Sensor", "Distance (cm)", "Status"]))


if __name__ == "__main__":
    main()
