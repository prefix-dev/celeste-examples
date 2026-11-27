"""The robot: a Zenoh router, the TurtleBot3 Burger's model and the simulation."""

import sys
from pathlib import Path

from ament_index_python.packages import get_package_share_directory
from launch import LaunchDescription
from launch.actions import ExecuteProcess, TimerAction
from launch_ros.actions import Node

HERE = Path(__file__).resolve().parent

# The router listens on every IPv4 address of the run's network, which inside
# a confined run is its own loopback; that is where a forward connects.
ROUTER = {"ZENOH_CONFIG_OVERRIDE": 'listen/endpoints=["tcp/0.0.0.0:7447"]'}
# The robot's nodes reach each other through the router.
NODES = {"ZENOH_CONFIG_OVERRIDE": 'connect/endpoints=["tcp/127.0.0.1:7447"]'}


def robot_description() -> str:
    urdf = Path(get_package_share_directory("turtlebot3_description")) / "urdf" / "turtlebot3_burger.urdf"
    # The model's only xacro substitution is the namespace, which is empty.
    return urdf.read_text().replace("${namespace}", "")


def generate_launch_description() -> LaunchDescription:
    router = Node(package="rmw_zenoh_cpp", executable="rmw_zenohd", additional_env=ROUTER, output="screen")
    nodes = [
        Node(
            package="robot_state_publisher",
            executable="robot_state_publisher",
            parameters=[{"robot_description": robot_description()}],
            additional_env=NODES,
            output="screen",
        ),
        ExecuteProcess(cmd=[sys.executable, "-u", str(HERE / "sim.py")], additional_env=NODES, output="screen"),
    ]
    # The nodes connect to the router when they start, so it starts first.
    return LaunchDescription([router, TimerAction(period=2.0, actions=nodes)])
