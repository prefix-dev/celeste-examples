"""Recovers the camera's pose in the room from the tags the detector saw.

The detector reports each tag's pose in the camera frame. The room's map says
where each tag hangs in the world. Together they pin down where the camera
must be: with three or more tags, the rigid transform that best carries the
tags' detected centres onto their mapped ones (Kabsch); with fewer, each
tag's own detected orientation.
"""

from __future__ import annotations

import numpy as np

from scene import TAGS, Pose

# A tag's frame as cuAprilTags reports it, seen from the front: x to the tag's
# left, y up, z into the wall (an upright tag facing the camera comes back
# rotated 180 degrees about the optical axis). In world terms, for each mapped tag:
TAG_ROTATIONS = {tag.id: np.column_stack([-tag.right, tag.up, -tag.normal]) for tag in TAGS}
TAG_CENTERS = {tag.id: tag.center for tag in TAGS}


def quaternion_to_matrix(x: float, y: float, z: float, w: float) -> np.ndarray:
    n = np.sqrt(x * x + y * y + z * z + w * w)
    x, y, z, w = x / n, y / n, z / n, w / n
    return np.array(
        [
            [1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
            [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
            [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)],
        ]
    )


def _kabsch(camera_points: np.ndarray, world_points: np.ndarray) -> np.ndarray | None:
    """The rotation that best maps camera-frame points onto world-frame ones, if they span a plane."""
    a = camera_points - camera_points.mean(axis=0)
    b = world_points - world_points.mean(axis=0)
    u, s, vt = np.linalg.svd(a.T @ b)
    if s[1] < 1e-3 * max(s[0], 1e-9):  # (nearly) collinear: rotation about that line is unknown
        return None
    d = np.sign(np.linalg.det(vt.T @ u.T))
    return vt.T @ np.diag([1.0, 1.0, d]) @ u.T


def _average_rotation(rotations: list[np.ndarray]) -> np.ndarray:
    u, _, vt = np.linalg.svd(sum(rotations))
    return u @ np.diag([1.0, 1.0, np.sign(np.linalg.det(u @ vt))]) @ vt


def locate(detections: dict[int, tuple[np.ndarray, np.ndarray]]) -> Pose | None:
    """The camera's world pose from `{tag id: (position, rotation)}`, both in the camera frame.

    Tags the map does not know are ignored; `None` when no known tag was seen.
    """
    known = {i: d for i, d in detections.items() if i in TAG_CENTERS}
    if not known:
        return None
    ids = sorted(known)
    camera_points = np.array([known[i][0] for i in ids])
    world_points = np.array([TAG_CENTERS[i] for i in ids])

    rotation = _kabsch(camera_points, world_points) if len(ids) >= 3 else None
    if rotation is None:
        rotation = _average_rotation([TAG_ROTATIONS[i] @ known[i][1].T for i in ids])
    position = (world_points - camera_points @ rotation.T).mean(axis=0)
    return Pose(rotation, position)


def rotation_error_degrees(a: np.ndarray, b: np.ndarray) -> float:
    cos = (np.trace(a.T @ b) - 1.0) / 2.0
    return float(np.degrees(np.arccos(np.clip(cos, -1.0, 1.0))))
