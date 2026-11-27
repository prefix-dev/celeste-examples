"""The detector: a Zenoh router and Isaac ROS AprilTag in a component container."""

from launch import LaunchDescription
from launch.actions import TimerAction
from launch_ros.actions import ComposableNodeContainer, Node
from launch_ros.descriptions import ComposableNode

ROUTER = {"ZENOH_CONFIG_OVERRIDE": 'listen/endpoints=["tcp/127.0.0.1:7447"]'}
NODES = {"ZENOH_CONFIG_OVERRIDE": 'connect/endpoints=["tcp/127.0.0.1:7447"]'}


def generate_launch_description() -> LaunchDescription:
    router = Node(package="rmw_zenoh_cpp", executable="rmw_zenohd", additional_env=ROUTER, output="screen")
    container = ComposableNodeContainer(
        package="rclcpp_components",
        executable="component_container_mt",
        name="apriltag_container",
        namespace="",
        additional_env=NODES,
        output="screen",
        composable_node_descriptions=[
            ComposableNode(
                package="isaac_ros_apriltag",
                plugin="nvidia::isaac_ros::apriltag::AprilTagNode",
                name="apriltag",
                parameters=[{"size": 0.3, "max_tags": 64, "tile_size": 4, "tag_family": "tag36h11", "backends": "CUDA"}],
                remappings=[("image", "/camera/image"), ("camera_info", "/camera/camera_info")],
            )
        ],
    )
    return LaunchDescription([router, TimerAction(period=2.0, actions=[container])])
