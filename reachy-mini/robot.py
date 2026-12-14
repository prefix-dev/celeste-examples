"""Reachy Mini's body.

Pollen Robotics' daemon drives the motors over the robot's USB serial port and serves the SDK on
127.0.0.1:8000. Each move here is a short list of poses the SDK interpolates between.
"""

import random
import subprocess
import time

import numpy as np
from reachy_mini import ReachyMini
from reachy_mini.utils import create_head_pose


def start_daemon(sim: bool) -> subprocess.Popen:
    """Starts the daemon. It finds the robot's serial port itself, wakes the robot up, and puts it
    to sleep again when it stops. `sim` runs a MuJoCo simulation instead of the real robot."""
    command = ["reachy-mini-daemon", "--headless", "--no-media", "--no-preload-datasets"]
    if sim:
        command.append("--sim")
    return subprocess.Popen(command)


# Where the antennas rest, in degrees. At 0 they stand straight up, and an antenna held at top dead
# center strains its servo, so they rest tilted a little outward, the way they droop when Reachy is sad.
ANTENNAS_AT_REST = (-10, 10)


def pose(pitch=0, yaw=0, roll=0, z=0, antennas=ANTENNAS_AT_REST, body=0, seconds=0.4):
    """One key pose: head angles in degrees (positive pitch looks down, positive yaw looks left),
    head height in mm, antenna angles in degrees, body rotation in degrees, and how long it takes
    to get there. Moves may swing the antennas through 0, but no pose should stop there."""
    return dict(pitch=pitch, yaw=yaw, roll=roll, z=z, antennas=antennas, body=body, seconds=seconds)


MOVES = {
    "nod": [pose(pitch=15, seconds=0.25), pose(pitch=-8, seconds=0.25)] * 2,
    "shake": [pose(yaw=20, seconds=0.25), pose(yaw=-20, seconds=0.25)] * 2,
    "tilt": [pose(roll=20, antennas=(20, -20), seconds=0.5), pose(roll=20, seconds=0.6)],
    "look_left": [pose(yaw=35, body=15, seconds=0.6), pose(yaw=35, body=15, seconds=0.6)],
    "look_right": [pose(yaw=-35, body=-15, seconds=0.6), pose(yaw=-35, body=-15, seconds=0.6)],
    "look_up": [pose(pitch=-20, z=10, seconds=0.6), pose(pitch=-20, z=10, seconds=0.6)],
    "happy": [pose(z=8, antennas=(40, 40), seconds=0.2), pose(z=8, antennas=(-40, -40), seconds=0.2)] * 3,
    "sad": [pose(pitch=25, z=-10, antennas=(-70, 70), seconds=1.2), pose(pitch=25, z=-10, antennas=(-70, 70), seconds=0.8)],
    "surprised": [pose(pitch=-10, z=15, antennas=(60, -60), seconds=0.15), pose(pitch=-10, z=15, antennas=(60, -60), seconds=0.8)],
    "dance": [
        pose(roll=15, z=10, antennas=(30, 30), body=25, seconds=0.35),
        pose(roll=-15, antennas=(-30, -30), body=-25, seconds=0.35),
    ]
    * 3,
}


class Robot:
    def __init__(self):
        # The daemon takes a few seconds to wake the robot up.
        for _ in range(60):
            try:
                self.mini = ReachyMini(connection_mode="localhost_only", media_backend="no_media")
                break
            except Exception:
                time.sleep(1)
        else:
            raise RuntimeError("the Reachy Mini daemon did not start; is the robot plugged in?")
        # The daemon wakes the robot with its antennas straight up; take them off top dead center.
        self.go(pose(seconds=1.0))

    def close(self) -> None:
        # Closing the SDK explicitly; left to garbage collection it hangs at interpreter exit.
        self.mini.__exit__(None, None, None)

    def go(self, key: dict) -> None:
        self.mini.goto_target(
            head=create_head_pose(z=key["z"], roll=key["roll"], pitch=key["pitch"], yaw=key["yaw"], mm=True),
            antennas=np.deg2rad(key["antennas"]),
            body_yaw=np.deg2rad(key["body"]),
            duration=key["seconds"],
        )

    def glance(self) -> None:
        """A small, slow look in a random direction, for while Reachy waits."""
        self.go(pose(pitch=random.uniform(-8, 8), yaw=random.uniform(-15, 15), roll=random.uniform(-5, 5),
                     seconds=random.uniform(1.5, 2.5)))

    def act(self, moves: list[str], seconds: float) -> None:
        """Plays the moves one after another while Reachy speaks for `seconds`, wiggles the
        antennas for whatever is left of that time, and returns to the neutral pose."""
        end = time.monotonic() + seconds
        for move in moves:
            for key in MOVES[move]:
                self.go(key)
        while time.monotonic() < end - 0.5:
            self.go(pose(antennas=(15, -15), seconds=0.25))
            self.go(pose(antennas=(-15, 15), seconds=0.25))
        self.go(pose(seconds=0.5))
