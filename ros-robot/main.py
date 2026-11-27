"""Starts the simulated robot: a Zenoh router and the robot's ROS 2 nodes.

Every node talks to the others through the Zenoh router on port 7447, so the
robot needs no multicast discovery inside the device, and one forwarded port
carries all of it to RViz2 on another computer.
"""

import os
import sys
import tempfile
from pathlib import Path

here = Path(__file__).resolve().parent
env = dict(os.environ)
env["RMW_IMPLEMENTATION"] = "rmw_zenoh_cpp"
# ROS writes its logs under ROS_HOME, which defaults to a directory in HOME
# that a confined application may not be able to write.
ros_home = Path(tempfile.gettempdir()) / "ros-robot"
env.setdefault("ROS_HOME", str(ros_home))
env.setdefault("ROS_LOG_DIR", str(ros_home / "log"))
Path(env["ROS_LOG_DIR"]).mkdir(parents=True, exist_ok=True)

command = ["ros2", "launch", str(here / "robot.launch.py")]
print("starting:", " ".join(command), flush=True)
if sys.platform == "win32":
    import subprocess

    sys.exit(subprocess.call(command, env=env))
os.execvpe(command[0], command, env)
