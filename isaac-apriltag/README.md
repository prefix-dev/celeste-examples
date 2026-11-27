# Isaac ROS AprilTag demo

A camera flies around a room whose walls carry 24 AprilTags. The device renders what the camera
sees and publishes it as ROS 2 images.
[Isaac ROS AprilTag](https://prefix.dev/channels/@isaac-forge/lyrical) finds the tags on the
device's GPU (cuAprilTags), and the demo turns the detections back into the camera's position in
the room. The result streams to [Rerun](https://rerun.io) on your computer:

- the camera image, with the detected tag outlines;
- the recovered camera path next to the true one, in 3D;
- position and heading error, tags per frame, and detector latency.

No camera and no model download are needed: the scene is synthetic, so the true pose is known and
the error is measured, not guessed.

The device needs an NVIDIA Jetson with a CUDA 13 GPU running L4T R38.4.0 (like an NVIDIA Jetson
AGX Thor): Isaac ROS from isaac-forge is built for that platform, and the Jetson BSP libraries,
from the private `prefix-dev/nvidia` channel, are pinned to that release; see
[Jetson libraries](#jetson-libraries).

## How it fits together

| File | Responsibility |
| --- | --- |
| `scene.py` | The room, the tag map, the camera's flight path and the renderer (NumPy and OpenCV, no ROS). |
| `detector.launch.py` | The Zenoh router, and `AprilTagNode` in a component container. |
| `localize.py` | Camera pose from tag detections: Kabsch on tag centres with three or more tags, otherwise each tag's own orientation. |
| `app.py` | Entrypoint: starts the detector, publishes `/camera/image` and `/camera/camera_info`, reads `/tag_detections`, and serves Rerun on port 9876. |

The ROS nodes talk through a Zenoh router on the run's loopback, as in the `ros-robot` demo. Only
Rerun's port leaves the device:

```toml
[tool.prefix-os.ports]
stream = { port = 9876, protocol = "http" }
```

## Run it

`prefix-os run` downloads the packages on this computer, so the computer needs read access to the
private `prefix-dev/nvidia` channel (`pixi auth login prefix.dev`).

In one terminal, from this directory, start the demo on the device:

```sh
prefix-os run --node <device>
```

In a second terminal, from this directory, open the viewer, which connects to the forwarded port
9876:

```sh
pixi run viewer
```

`run` prints a summary every three seconds. From a run on a Jetson AGX Thor (2026-11-17):

```text
camera  9.3 Hz, detector  9.3 Hz,  17.0 ms per frame, 2.1 tags per frame, camera found within  1.6 cm
camera  8.8 Hz, detector  8.9 Hz,  26.8 ms per frame, 7.2 tags per frame, camera found within 11.9 cm
camera  9.7 Hz, detector  9.7 Hz,  14.8 ms per frame, 2.7 tags per frame, camera found within  3.6 cm
```

The detector answers every frame within about 20 ms. The camera reaches about 9 of its 15 frames
per second because rendering a 1280×720 frame in NumPy on Thor's CPU takes longer. The position
error is 1–5 cm with two or three tags in view and 9–14 cm with seven to nine; the cause of the
growth is not established.

## Jetson libraries

The prefix-os image installs only `nvidia-l4t-core` and `nvidia-l4t-cuda`. Two things are
missing for Isaac ROS AprilTag. `jetson-l4t-vpi-support`, pinned to the device's
`/etc/nv_tegra_release`, provides both by pulling in smaller packages:

- **Libraries VPI links.** `libapriltag_node.so` links isaac-forge's `vpi` 4.0.5, which needs
  `libnvbufsurface`, `libnvmedia`, `libEGL_nvidia` and `libnvidia-opticalflow` from the BSP. Its
  package does not declare them, so the component fails to load.
- **The PTX JIT.** isaac-forge's `cuapriltags` has GPU code for sm_60 to sm_89 only, as PTX, and
  Thor is sm_110. The driver JIT-compiles it with `libnvidia-ptxjitcompiler`, from
  `nvidia-l4t-3d-core`. Without that library the node loads, answers every frame, and finds no
  tags.

The detector runs with `backends: CUDA` (cuAprilTags). VPI's own backends (`CPU`, `PVA`) need
`libnvpvaumd_core.so` from `nvidia-l4t-pva` and abort at the first frame.

`pixi run start` runs the demo on this computer, without a device, when it meets the same
requirements.
