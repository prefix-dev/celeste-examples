"""Fiducial localization on the GPU: a synthetic camera, Isaac ROS AprilTag, and Rerun.

A camera flies around a room whose walls carry AprilTags. This process renders
what it sees and publishes it as ROS 2 images; Isaac ROS AprilTag finds the
tags on the GPU; this process then turns the detections back into where the
camera is, and streams the image, the detections, the recovered path and the
ground truth to Rerun on port 9876.

The detector runs in its own process, which `detector.launch.py` starts with
the Zenoh router every node here talks through.
"""

from __future__ import annotations

import array
import os
import signal
import subprocess
import sys
import tempfile
import threading
import time
from collections import deque
from pathlib import Path

HERE = Path(__file__).resolve().parent
STREAM_PORT = 9876
RATE = 15.0  # frames per second the camera publishes
TRAIL = 600  # positions of each path to keep on screen

# ROS reads these when it initializes, so they are set before rclpy loads.
os.environ["RMW_IMPLEMENTATION"] = "rmw_zenoh_cpp"
os.environ["ZENOH_CONFIG_OVERRIDE"] = 'connect/endpoints=["tcp/127.0.0.1:7447"]'
# ROS writes its logs under ROS_HOME, which defaults to a directory in HOME
# that a confined application may not be able to write.
_ros_home = Path(tempfile.gettempdir()) / "isaac-apriltag"
os.environ.setdefault("ROS_HOME", str(_ros_home))
os.environ.setdefault("ROS_LOG_DIR", str(_ros_home / "log"))
Path(os.environ["ROS_LOG_DIR"]).mkdir(parents=True, exist_ok=True)
# cuAprilTags ships PTX only up to sm_89, so on Thor the driver JIT-compiles its
# kernels at start; keep the result where a confined application can write.
os.environ.setdefault("CUDA_CACHE_PATH", str(_ros_home / "cuda-cache"))

import numpy as np  # noqa: E402
import rclpy  # noqa: E402
import rerun as rr  # noqa: E402
import rerun.blueprint as rrb  # noqa: E402
from isaac_ros_apriltag_interfaces.msg import AprilTagDetectionArray  # noqa: E402
from rclpy.executors import ExternalShutdownException, SingleThreadedExecutor  # noqa: E402
from rclpy.node import Node  # noqa: E402
from sensor_msgs.msg import CameraInfo, Image  # noqa: E402

import localize  # noqa: E402
import scene  # noqa: E402

INTRINSICS = scene.Intrinsics(width=1280, height=720, f=700.0)
FRAME_ID = "camera"


def blueprint() -> rrb.Blueprint:
    return rrb.Blueprint(
        rrb.Horizontal(
            rrb.Vertical(
                rrb.Spatial2DView(name="What the camera sees", origin="/camera"),
                rrb.Spatial3DView(name="Where the camera is", origin="/world"),
                row_shares=[1, 1],
            ),
            rrb.Vertical(
                rrb.TimeSeriesView(name="Position error (cm)", origin="/metrics/error_cm"),
                rrb.TimeSeriesView(name="Tags detected", origin="/metrics/tags"),
                rrb.TimeSeriesView(name="Detector", origin="/metrics/detector"),
            ),
            column_shares=[3, 2],
        ),
        collapse_panels=True,
    )


def log_room() -> None:
    hx, hy, h = scene.HALF_X, scene.HALF_Y, scene.HEIGHT
    rr.log(
        "world/room",
        rr.Boxes3D(centers=[[0, 0, h / 2]], half_sizes=[[hx, hy, h / 2]], colors=[150, 150, 150], radii=0.01),
        static=True,
    )
    half = scene.TAG_SIZE / 2
    rr.log(
        "world/tags",
        rr.LineStrips3D(
            [np.vstack([t.corners(half), t.corners(half)[:1]]) for t in scene.TAGS],
            labels=[str(t.id) for t in scene.TAGS],
            colors=[40, 40, 40],
            radii=0.012,
        ),
        static=True,
    )


def log_camera(path: str, pose: scene.Pose, color: list[int]) -> None:
    rr.log(path, rr.Transform3D(translation=pose.position, mat3x3=pose.rotation))
    rr.log(
        f"{path}/frustum",
        rr.Pinhole(
            focal_length=INTRINSICS.f,
            width=INTRINSICS.width,
            height=INTRINSICS.height,
            image_plane_distance=0.4,
            color=color,
        ),
    )


class Demo(Node):
    """Publishes the camera's frames and turns the detector's answers into a pose."""

    def __init__(self) -> None:
        super().__init__("synthetic_camera")
        self.renderer = scene.Renderer(INTRINSICS)
        self.image_pub = self.create_publisher(Image, "/camera/image", 5)
        self.info_pub = self.create_publisher(CameraInfo, "/camera/camera_info", 5)
        self.create_subscription(AprilTagDetectionArray, "/tag_detections", self.on_detections, 5)
        self.info = self._camera_info()
        # What was sent, by stamp, until the detector answers for it.
        self.pending: dict[tuple[int, int], tuple[float, float, scene.Pose]] = {}
        self.lock = threading.Lock()
        self.truth_trail: deque = deque(maxlen=TRAIL)
        self.estimate_trail: deque = deque(maxlen=TRAIL)
        self.sent: deque = deque(maxlen=int(RATE * 2))
        self.answers: deque = deque(maxlen=int(RATE * 2))
        self.errors: deque = deque(maxlen=int(RATE * 2))
        self.latencies: deque = deque(maxlen=int(RATE * 2))
        self.tag_counts: deque = deque(maxlen=int(RATE * 2))

    def _camera_info(self) -> CameraInfo:
        info = CameraInfo()
        info.header.frame_id = FRAME_ID
        info.width, info.height = INTRINSICS.width, INTRINSICS.height
        info.distortion_model = "plumb_bob"
        info.d = [0.0] * 5
        info.k = INTRINSICS.k.flatten().tolist()
        info.r = np.eye(3).flatten().tolist()
        info.p = np.hstack([INTRINSICS.k, np.zeros((3, 1))]).flatten().tolist()
        return info

    def publish_frame(self, t: float) -> None:
        pose = scene.trajectory(t)
        rgb = self.renderer.render(pose)
        stamp = self.get_clock().now().to_msg()

        image = Image()
        image.header.stamp = stamp
        image.header.frame_id = FRAME_ID
        image.width, image.height = INTRINSICS.width, INTRINSICS.height
        image.encoding = "rgb8"
        image.step = INTRINSICS.width * 3
        image.data = array.array("B", rgb.tobytes())
        self.info.header.stamp = stamp

        with self.lock:
            self.pending[(stamp.sec, stamp.nanosec)] = (t, time.monotonic(), pose)
            self.sent.append(time.monotonic())
            # Frames the detector dropped are forgotten after a few seconds.
            while len(self.pending) > RATE * 5:
                self.pending.pop(next(iter(self.pending)))
        self.image_pub.publish(image)
        self.info_pub.publish(self.info)

        rr.set_time("sim_time", duration=t)
        rr.log("camera/image", rr.Image(rgb).compress(jpeg_quality=80))
        log_camera("world/truth", pose, [120, 120, 120])
        self.truth_trail.append(pose.position)
        rr.log("world/truth_path", rr.LineStrips3D([list(self.truth_trail)], colors=[120, 120, 120], radii=0.01))

    def on_detections(self, message: AprilTagDetectionArray) -> None:
        now = time.monotonic()
        stamp = message.header.stamp
        with self.lock:
            sent = self.pending.pop((stamp.sec, stamp.nanosec), None)
        if sent is None:
            return
        t, sent_at, truth = sent
        rr.set_time("sim_time", duration=t)

        observed = {}
        outlines, labels = [], []
        for detection in message.detections:
            p = detection.pose.pose.pose
            position = np.array([p.position.x, p.position.y, p.position.z])
            rotation = localize.quaternion_to_matrix(p.orientation.x, p.orientation.y, p.orientation.z, p.orientation.w)
            observed[detection.id] = (position, rotation)
            corners = [[c.x, c.y] for c in detection.corners]
            outlines.append(corners + corners[:1])
            labels.append(f"{detection.id}  {np.linalg.norm(position):.2f} m")
        rr.log("camera/image/detections", rr.LineStrips2D(outlines, labels=labels, colors=[255, 140, 0], radii=2.5))

        latency_ms = (now - sent_at) * 1000.0
        estimate = localize.locate(observed)
        with self.lock:
            self.answers.append(now)
            self.latencies.append(latency_ms)
            self.tag_counts.append(len(observed))
        rr.log("metrics/tags/detected", rr.Scalars(len(observed)))
        rr.log("metrics/tags/visible", rr.Scalars(len(self.renderer.visible_tags(truth))))
        rr.log("metrics/detector/latency_ms", rr.Scalars(latency_ms))

        if estimate is None:
            rr.log("world/estimate", rr.Clear(recursive=True))
            return
        error_cm = float(np.linalg.norm(estimate.position - truth.position)) * 100.0
        with self.lock:
            self.errors.append(error_cm)
        rr.log("metrics/error_cm/position", rr.Scalars(error_cm))
        rr.log("metrics/error_cm/heading_deg", rr.Scalars(localize.rotation_error_degrees(estimate.rotation, truth.rotation)))
        log_camera("world/estimate", estimate, [255, 140, 0])
        # The tags the estimate rests on, drawn from the estimate to where it puts them.
        rays = [[estimate.position, estimate.position + estimate.rotation @ pos] for pos, _ in observed.values()]
        rr.log("world/sightlines", rr.LineStrips3D(rays, colors=[255, 140, 0, 120], radii=0.004))
        self.estimate_trail.append(estimate.position)
        rr.log("world/estimate_path", rr.LineStrips3D([list(self.estimate_trail)], colors=[255, 140, 0], radii=0.012))

    def summary(self) -> str:
        def rate(times: list[float]) -> float:
            return (len(times) - 1) / (times[-1] - times[0]) if len(times) > 1 and times[-1] > times[0] else 0.0

        with self.lock:
            sent, answered = rate(list(self.sent)), rate(list(self.answers))
            latency = np.median(self.latencies) if self.latencies else float("nan")
            error = np.median(self.errors) if self.errors else float("nan")
            tags = np.mean(self.tag_counts) if self.tag_counts else 0.0
        return f"camera {sent:4.1f} Hz, detector {answered:4.1f} Hz, {latency:5.1f} ms per frame, {tags:3.1f} tags per frame, camera found within {error:4.1f} cm"


def start_detector() -> subprocess.Popen:
    command = ["ros2", "launch", str(HERE / "detector.launch.py")]
    print("starting:", " ".join(command), flush=True)
    return subprocess.Popen(command, start_new_session=True)


def stop_detector(detector: subprocess.Popen) -> None:
    if detector.poll() is not None:
        return
    os.killpg(detector.pid, signal.SIGINT)
    try:
        detector.wait(timeout=5)
    except subprocess.TimeoutExpired:
        os.killpg(detector.pid, signal.SIGKILL)
        detector.wait()


def wait_for_detector(node: Node, detector: subprocess.Popen, executor: SingleThreadedExecutor) -> None:
    """Returns once the AprilTag node subscribes to the camera's images."""
    deadline = time.monotonic() + 60.0
    while node.count_subscribers("/camera/image") == 0:
        if detector.poll() is not None:
            sys.exit(f"the detector exited with status {detector.returncode} before it started")
        if time.monotonic() > deadline:
            sys.exit("the detector did not subscribe to /camera/image within 60 seconds")
        executor.spin_once(timeout_sec=0.5)


def main() -> None:
    detector = start_detector()
    stopping = threading.Event()
    signal.signal(signal.SIGTERM, lambda *_: stopping.set())
    signal.signal(signal.SIGINT, lambda *_: stopping.set())

    rr.init("isaac_apriltag")
    rr.serve_grpc(grpc_port=STREAM_PORT, server_memory_limit="512MiB", default_blueprint=blueprint())
    print(f"streaming on port {STREAM_PORT}; watch it with `pixi run viewer`", flush=True)
    rr.log("world", rr.ViewCoordinates.RIGHT_HAND_Z_UP, static=True)
    log_room()

    rclpy.init(signal_handler_options=rclpy.signals.SignalHandlerOptions.NO)
    node = Demo()
    executor = SingleThreadedExecutor()
    executor.add_node(node)
    try:
        wait_for_detector(node, detector, executor)
        print("detector is up; the camera starts flying", flush=True)
        spinner = threading.Thread(target=executor.spin, daemon=True)
        spinner.start()

        start = time.monotonic()
        frame = 0
        next_summary = start + 3.0
        while not stopping.is_set():
            if detector.poll() is not None:
                sys.exit(f"the detector exited with status {detector.returncode}")
            node.publish_frame(frame / RATE)
            frame += 1
            now = time.monotonic()
            if now >= next_summary:
                print(node.summary(), flush=True)
                next_summary = now + 3.0
            # Keep the rate when rendering is quick enough; otherwise go as fast as it allows.
            stopping.wait(max(0.0, start + frame / RATE - time.monotonic()))
    except (KeyboardInterrupt, ExternalShutdownException):
        pass
    finally:
        print("stopping", flush=True)
        executor.shutdown()
        node.destroy_node()
        rclpy.try_shutdown()
        stop_detector(detector)


if __name__ == "__main__":
    main()
