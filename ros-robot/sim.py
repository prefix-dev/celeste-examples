"""A TurtleBot3 Burger in a small room, simulated as a ROS 2 node.

It drives as `/cmd_vel` says, and wanders the room on its own when nobody has
driven it for a moment. It publishes what a real Burger does: odometry, the
odom→base_footprint transform, its wheels' joint states and a 360° scan from
its lidar, plus the room's map and, where the host says, the device's CPU
temperature.
"""

import math
from pathlib import Path

import numpy as np
import rclpy
from geometry_msgs.msg import TransformStamped, Twist
from nav_msgs.msg import OccupancyGrid, Odometry
from rclpy.node import Node
from rclpy.qos import DurabilityPolicy, QoSProfile, ReliabilityPolicy
from sensor_msgs.msg import JointState, LaserScan, Temperature
from tf2_ros import StaticTransformBroadcaster, TransformBroadcaster

ROOM = 2.0  # The room spans -ROOM to ROOM metres on each axis.
# Each obstacle's centre and radius, in metres.
OBSTACLES = np.array([[0.8, 0.7, 0.25], [-0.9, 0.9, 0.2], [-0.7, -0.8, 0.3], [1.0, -1.0, 0.18]])
RADIUS = 0.105  # The Burger's footprint.
WHEEL_SEPARATION = 0.160
WHEEL_RADIUS = 0.033
MAX_LINEAR = 0.22
MAX_ANGULAR = 2.84
RATE = 30  # Simulation steps per second.
SCAN_EVERY = 6  # Steps between scans: 5 Hz, as the Burger's LDS-01 scans.
RAYS = 360
RANGE_MIN, RANGE_MAX = 0.12, 3.5
SCAN_OFFSET = -0.032  # The lidar sits this far behind the footprint's centre.
MANUAL_HOLD = 1.0  # Seconds a /cmd_vel keeps the robot under manual control.
RESOLUTION = 0.05  # Metres per map cell.


def free(x: float, y: float) -> bool:
    """Whether the robot fits at (x, y)."""
    if abs(x) > ROOM - RADIUS or abs(y) > ROOM - RADIUS:
        return False
    distances = np.hypot(OBSTACLES[:, 0] - x, OBSTACLES[:, 1] - y)
    return bool(np.all(distances > OBSTACLES[:, 2] + RADIUS))


def cast(x: float, y: float, angles: np.ndarray) -> np.ndarray:
    """Distances from (x, y) along `angles` to the walls and obstacles."""
    directions = np.stack([np.cos(angles), np.sin(angles)], axis=1)
    position = np.array([x, y])
    distances = np.full(len(angles), np.inf)
    for axis in (0, 1):
        for wall in (-ROOM, ROOM):
            with np.errstate(divide="ignore", invalid="ignore"):
                hit = (wall - position[axis]) / directions[:, axis]
            distances = np.where((hit > 0) & (hit < distances), hit, distances)
    for cx, cy, radius in OBSTACLES:
        offset = position - np.array([cx, cy])
        b = directions @ offset
        c = offset @ offset - radius * radius
        root = b * b - c
        hit = -b - np.sqrt(np.maximum(root, 0.0))
        distances = np.where((root >= 0) & (hit > 0) & (hit < distances), hit, distances)
    return distances


def quaternion(yaw: float) -> tuple[float, float, float, float]:
    return 0.0, 0.0, math.sin(yaw / 2), math.cos(yaw / 2)


class Sim(Node):
    def __init__(self) -> None:
        super().__init__("turtlebot3_sim")
        self.x, self.y, self.yaw = -1.4, 0.0, 0.0
        self.left = self.right = 0.0  # Wheel angles.
        self.command = Twist()
        self.commanded_at = None
        self.step = 0

        latched = QoSProfile(
            depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL, reliability=ReliabilityPolicy.RELIABLE
        )
        self.odom = self.create_publisher(Odometry, "odom", 10)
        self.joints = self.create_publisher(JointState, "joint_states", 10)
        self.scan = self.create_publisher(LaserScan, "scan", 10)
        self.map = self.create_publisher(OccupancyGrid, "map", latched)
        self.temperature = self.create_publisher(Temperature, "device/cpu_temperature", 10)
        self.transforms = TransformBroadcaster(self)
        self.static = StaticTransformBroadcaster(self)
        self.create_subscription(Twist, "cmd_vel", self.on_command, 10)

        self.publish_static()
        self.create_timer(1 / RATE, self.tick)
        self.create_timer(1.0, self.publish_temperature)
        self.get_logger().info("the TurtleBot3 Burger is in its room; drive it on /cmd_vel")

    def on_command(self, twist: Twist) -> None:
        self.command = twist
        self.commanded_at = self.get_clock().now()

    def publish_static(self) -> None:
        now = self.get_clock().now().to_msg()
        map_to_odom = TransformStamped()
        map_to_odom.header.stamp = now
        map_to_odom.header.frame_id = "map"
        map_to_odom.child_frame_id = "odom"
        map_to_odom.transform.rotation.w = 1.0
        self.static.sendTransform(map_to_odom)

        cells = int(round(2 * ROOM / RESOLUTION)) + 2
        grid = OccupancyGrid()
        grid.header.stamp = now
        grid.header.frame_id = "map"
        grid.info.resolution = RESOLUTION
        grid.info.width = grid.info.height = cells
        grid.info.origin.position.x = grid.info.origin.position.y = -ROOM - RESOLUTION
        grid.info.origin.orientation.w = 1.0
        centres = (np.arange(cells) + 0.5) * RESOLUTION - ROOM - RESOLUTION
        xs, ys = np.meshgrid(centres, centres)
        occupied = (np.abs(xs) >= ROOM) | (np.abs(ys) >= ROOM)
        for cx, cy, radius in OBSTACLES:
            occupied |= np.hypot(xs - cx, ys - cy) <= radius
        grid.data = np.where(occupied, 100, 0).astype(np.int8).ravel().tolist()
        self.map.publish(grid)

    def manual(self) -> bool:
        if self.commanded_at is None:
            return False
        held = (self.get_clock().now() - self.commanded_at).nanoseconds / 1e9
        return held < MANUAL_HOLD

    def wander(self, ranges: np.ndarray) -> tuple[float, float]:
        """Drive forward, turning towards open space when something is ahead."""
        ahead = np.concatenate([ranges[-35:], ranges[:36]])
        left, right = ranges[30:90].mean(), ranges[270:330].mean()
        if ahead.min() < 0.4:
            return 0.0, 1.5 if left > right else -1.5
        return 0.18, float(np.clip((left - right) * 0.6, -0.8, 0.8))

    def tick(self) -> None:
        now = self.get_clock().now()
        dt = 1 / RATE
        scan_angles = self.yaw + np.radians(np.arange(RAYS))
        scan_x = self.x + SCAN_OFFSET * math.cos(self.yaw)
        scan_y = self.y + SCAN_OFFSET * math.sin(self.yaw)
        ranges = cast(scan_x, scan_y, scan_angles)

        if self.manual():
            linear, angular = self.command.linear.x, self.command.angular.z
        else:
            linear, angular = self.wander(ranges)
        linear = float(np.clip(linear, -MAX_LINEAR, MAX_LINEAR))
        angular = float(np.clip(angular, -MAX_ANGULAR, MAX_ANGULAR))

        yaw = self.yaw + angular * dt
        x = self.x + linear * math.cos(yaw) * dt
        y = self.y + linear * math.sin(yaw) * dt
        if not free(x, y):
            # It turns in place against a wall rather than passing through it.
            x, y, linear = self.x, self.y, 0.0
        self.x, self.y, self.yaw = x, y, math.atan2(math.sin(yaw), math.cos(yaw))
        self.left += (linear - angular * WHEEL_SEPARATION / 2) / WHEEL_RADIUS * dt
        self.right += (linear + angular * WHEEL_SEPARATION / 2) / WHEEL_RADIUS * dt

        stamp = now.to_msg()
        orientation = quaternion(self.yaw)
        transform = TransformStamped()
        transform.header.stamp = stamp
        transform.header.frame_id = "odom"
        transform.child_frame_id = "base_footprint"
        transform.transform.translation.x, transform.transform.translation.y = self.x, self.y
        (
            transform.transform.rotation.x,
            transform.transform.rotation.y,
            transform.transform.rotation.z,
            transform.transform.rotation.w,
        ) = orientation
        self.transforms.sendTransform(transform)

        odom = Odometry()
        odom.header.stamp = stamp
        odom.header.frame_id = "odom"
        odom.child_frame_id = "base_footprint"
        odom.pose.pose.position.x, odom.pose.pose.position.y = self.x, self.y
        (
            odom.pose.pose.orientation.x,
            odom.pose.pose.orientation.y,
            odom.pose.pose.orientation.z,
            odom.pose.pose.orientation.w,
        ) = orientation
        odom.twist.twist.linear.x, odom.twist.twist.angular.z = linear, angular
        self.odom.publish(odom)

        joints = JointState()
        joints.header.stamp = stamp
        joints.name = ["wheel_left_joint", "wheel_right_joint"]
        joints.position = [self.left, self.right]
        self.joints.publish(joints)

        if self.step % SCAN_EVERY == 0:
            scan = LaserScan()
            scan.header.stamp = stamp
            scan.header.frame_id = "base_scan"
            scan.angle_min, scan.angle_max = 0.0, math.radians(RAYS - 1)
            scan.angle_increment = math.radians(1)
            scan.scan_time = SCAN_EVERY / RATE
            scan.range_min, scan.range_max = RANGE_MIN, RANGE_MAX
            # Readings beyond the lidar's range are reported as infinity.
            readings = np.where(ranges > RANGE_MAX, np.inf, ranges)
            scan.ranges = readings.astype(np.float32).tolist()
            self.scan.publish(scan)
        if self.step % (RATE * 5) == 0:
            self.publish_static()
        self.step += 1

    def publish_temperature(self) -> None:
        path = Path("/sys/class/thermal/thermal_zone0/temp")
        try:
            millidegrees = int(path.read_text())
        except (OSError, ValueError):
            return
        reading = Temperature()
        reading.header.stamp = self.get_clock().now().to_msg()
        reading.header.frame_id = "base_link"
        reading.temperature = millidegrees / 1000
        self.temperature.publish(reading)


def main() -> None:
    rclpy.init()
    node = Sim()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        node.destroy_node()
        rclpy.try_shutdown()


if __name__ == "__main__":
    main()
