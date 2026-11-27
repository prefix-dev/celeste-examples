"""The synthetic world the camera sees: a room with AprilTags on its walls.

The room owns the ground truth of the demo: where every tag is, where the
camera is at any time, and what the camera's image looks like from there. The
detector only ever sees the rendered images; the localizer compares what it
recovers from the detections against the truth this module provides.

World frame: x east, y north, z up, metres, origin at the floor's centre.
Camera frame: the optical convention ROS uses, x right, y down, z forward.
"""

from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np

# The room is a box; the camera stays inside it, so its walls never occlude
# one another and no tag is ever hidden behind another.
HALF_X, HALF_Y, HEIGHT = 3.0, 2.0, 2.5

# The edge of a tag's black square, which the detector's `size` parameter
# names. The white quiet zone around it is one cell wide on every side.
TAG_SIZE = 0.3
TAG_CELLS = 8  # tag36h11: a 6x6 payload inside a one-cell black border
TEXTURE_CELL = 12  # texture pixels per cell


@dataclass(frozen=True)
class Tag:
    id: int
    center: np.ndarray  # world position of the tag's centre
    normal: np.ndarray  # unit vector out of the tag, into the room
    right: np.ndarray  # unit vector along the tag's top edge, as seen from the front
    up: np.ndarray  # unit vector along the tag's left edge, upwards

    def corners(self, half: float) -> np.ndarray:
        """Top-left, top-right, bottom-right, bottom-left, at `half` from the centre."""
        r, u = self.right * half, self.up * half
        return np.array([self.center - r + u, self.center + r + u, self.center + r - u, self.center - r - u])


@dataclass(frozen=True)
class Intrinsics:
    width: int
    height: int
    f: float

    @property
    def cx(self) -> float:
        return self.width / 2.0

    @property
    def cy(self) -> float:
        return self.height / 2.0

    @property
    def k(self) -> np.ndarray:
        return np.array([[self.f, 0.0, self.cx], [0.0, self.f, self.cy], [0.0, 0.0, 1.0]])


@dataclass(frozen=True)
class Pose:
    """A camera pose: `rotation` maps camera-frame vectors to world-frame ones."""

    rotation: np.ndarray
    position: np.ndarray


def _wall_tags() -> list[Tag]:
    """Seven tags on each long wall and five on each short one, at varied heights."""
    up = np.array([0.0, 0.0, 1.0])
    walls = [
        # (normal into the room, a point on the wall, the along-wall axis, half its length, tag count)
        (np.array([0.0, -1.0, 0.0]), np.array([0.0, HALF_Y, 0.0]), np.array([1.0, 0.0, 0.0]), HALF_X, 7),
        (np.array([0.0, 1.0, 0.0]), np.array([0.0, -HALF_Y, 0.0]), np.array([1.0, 0.0, 0.0]), HALF_X, 7),
        (np.array([-1.0, 0.0, 0.0]), np.array([HALF_X, 0.0, 0.0]), np.array([0.0, 1.0, 0.0]), HALF_Y, 5),
        (np.array([1.0, 0.0, 0.0]), np.array([-HALF_X, 0.0, 0.0]), np.array([0.0, 1.0, 0.0]), HALF_Y, 5),
    ]
    heights = [1.05, 1.55, 1.25, 1.7, 1.15]
    tags: list[Tag] = []
    for normal, origin, axis, half, count in walls:
        right = np.cross(-normal, up)
        for i in range(count):
            along = (i + 0.5) / count * 2.0 * half - half
            center = origin + axis * along + up * heights[(len(tags) + i) % len(heights)]
            tags.append(Tag(len(tags), center, normal, right, up))
    return tags


TAGS = _wall_tags()


def trajectory(t: float) -> Pose:
    """Where the camera is `t` seconds into the flight: a slow, looping path that keeps turning."""
    position = np.array(
        [1.7 * np.sin(0.23 * t), 1.0 * np.sin(0.37 * t + 1.0), 1.35 + 0.15 * np.sin(0.5 * t)]
    )
    yaw = 0.4 * t + 0.6 * np.sin(0.17 * t)
    pitch = 0.08 * np.sin(0.6 * t)
    forward = np.array([np.cos(yaw) * np.cos(pitch), np.sin(yaw) * np.cos(pitch), np.sin(pitch)])
    right = np.cross(forward, [0.0, 0.0, 1.0])
    right /= np.linalg.norm(right)
    down = np.cross(forward, right)
    return Pose(np.column_stack([right, down, forward]), position)


class Renderer:
    """Renders what the camera sees from a pose, as an RGB image.

    The room's surfaces are ray-cast at a quarter of the image's pixels and
    scaled up; the tags are then warped onto the image at full resolution,
    so their edges stay as sharp as a real camera's would be.
    """

    def __init__(self, intrinsics: Intrinsics, seed: int = 0) -> None:
        self.intrinsics = intrinsics
        self._rng = np.random.default_rng(seed)
        dictionary = cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_APRILTAG_36h11)
        side = TAG_CELLS * TEXTURE_CELL
        pad = TEXTURE_CELL
        self._textures = {}
        for tag in TAGS:
            marker = cv2.aruco.generateImageMarker(dictionary, tag.id, side)
            self._textures[tag.id] = cv2.copyMakeBorder(marker, pad, pad, pad, pad, cv2.BORDER_CONSTANT, value=255)
        n = side + 2 * pad
        self._texture_corners = np.float32([[0, 0], [n, 0], [n, n], [0, n]])
        self._quiet_half = TAG_SIZE / 2.0 * (TAG_CELLS + 2) / TAG_CELLS

        # Ray directions in the camera frame for the low-resolution background.
        w, h = intrinsics.width // 2, intrinsics.height // 2
        f = intrinsics.f / 2.0
        u, v = np.meshgrid(np.arange(w) + 0.5 - w / 2.0, np.arange(h) + 0.5 - h / 2.0)
        self._rays = np.stack([u / f, v / f, np.ones_like(u)], axis=-1).reshape(-1, 3)
        self._bg_shape = (h, w)

    def project(self, pose: Pose, points: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """Pixel coordinates of world `points`, and their depth along the optical axis."""
        cam = (points - pose.position) @ pose.rotation
        depth = cam[:, 2]
        pixels = cam[:, :2] / depth[:, None] * self.intrinsics.f + [self.intrinsics.cx, self.intrinsics.cy]
        return pixels, depth

    def visible_tags(self, pose: Pose) -> list[int]:
        """The tags whose whole black square is in front of the camera, facing it, and inside the image."""
        ids = []
        for tag in TAGS:
            if np.dot(pose.position - tag.center, tag.normal) <= 0.0:
                continue
            pixels, depth = self.project(pose, tag.corners(TAG_SIZE / 2.0))
            if np.all(depth > 0.1) and np.all(pixels >= 0) and np.all(pixels < [self.intrinsics.width, self.intrinsics.height]):
                ids.append(tag.id)
        return ids

    def render(self, pose: Pose) -> np.ndarray:
        image = self._background(pose)
        for tag in TAGS:
            self._draw_tag(image, pose, tag)
        # A little sensor noise, so the detector does not see a perfect image.
        noise = self._rng.normal(0.0, 3.0, image.shape[:2]).astype(np.int16)[..., None]
        return np.clip(image.astype(np.int16) + noise, 0, 255).astype(np.uint8)

    def _background(self, pose: Pose) -> np.ndarray:
        d = self._rays @ pose.rotation.T
        p = pose.position
        lo = np.array([-HALF_X, -HALF_Y, 0.0])
        hi = np.array([HALF_X, HALF_Y, HEIGHT])
        with np.errstate(divide="ignore", invalid="ignore"):
            t_axes = np.where(d > 0, (hi - p) / d, (lo - p) / d)
        t_axes = np.where(np.isfinite(t_axes), t_axes, np.inf)
        face = np.argmin(t_axes, axis=1)
        t = t_axes[np.arange(len(face)), face]
        hit = p + d * t[:, None]

        shade = np.empty(len(face))
        colors = np.empty((len(face), 3))
        walls = face < 2
        floor = (face == 2) & (d[:, 2] < 0)
        ceiling = (face == 2) & (d[:, 2] >= 0)
        # Walls: a warm off-white that darkens towards the floor, a little different per wall.
        side = np.where(face == 0, 0.92, 0.82)
        shade[walls] = side[walls] * (0.8 + 0.2 * hit[walls, 2] / HEIGHT)
        colors[walls] = [222, 214, 200]
        # Floor: a checkerboard of half-metre tiles, which shows the camera's motion.
        checker = (np.floor(hit[:, 0] * 2.0) + np.floor(hit[:, 1] * 2.0)) % 2
        shade[floor] = 0.75 + 0.15 * checker[floor]
        colors[floor] = [150, 160, 175]
        shade[ceiling] = 0.97
        colors[ceiling] = [235, 235, 235]
        # Dim with distance, a cheap stand-in for lighting falloff.
        shade *= 1.0 / (1.0 + 0.04 * t)

        small = (colors * shade[:, None]).reshape(*self._bg_shape, 3).astype(np.uint8)
        return cv2.resize(small, (self.intrinsics.width, self.intrinsics.height), interpolation=cv2.INTER_LINEAR)

    def _draw_tag(self, image: np.ndarray, pose: Pose, tag: Tag) -> None:
        if np.dot(pose.position - tag.center, tag.normal) <= 0.0:
            return
        pixels, depth = self.project(pose, tag.corners(self._quiet_half))
        if np.any(depth < 0.1):
            return
        x0, y0 = np.floor(pixels.min(axis=0)).astype(int)
        x1, y1 = np.ceil(pixels.max(axis=0)).astype(int)
        h, w = image.shape[:2]
        x0, y0, x1, y1 = max(x0, 0), max(y0, 0), min(x1, w), min(y1, h)
        if x1 <= x0 or y1 <= y0:
            return
        size = (x1 - x0, y1 - y0)
        homography = cv2.getPerspectiveTransform(self._texture_corners, np.float32(pixels - [x0, y0]))
        texture = cv2.warpPerspective(self._textures[tag.id], homography, size, flags=cv2.INTER_LINEAR, borderValue=0)
        mask = cv2.warpPerspective(np.full_like(self._textures[tag.id], 255), homography, size, flags=cv2.INTER_LINEAR, borderValue=0)
        alpha = (mask.astype(np.float32) / 255.0)[..., None]
        # Paper is not pure white under the room's light.
        tile = (texture.astype(np.float32) * 0.85 + 20.0)[..., None]
        roi = image[y0:y1, x0:x1]
        roi[:] = (roi * (1.0 - alpha) + tile * alpha).astype(np.uint8)
