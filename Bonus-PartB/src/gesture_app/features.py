from __future__ import annotations

import math
from collections.abc import Sequence

import numpy as np

FEATURE_VERSION = "canonical-xyz-direction-v2"
LANDMARK_COUNT = 21


def normalize_landmarks(
    landmarks: Sequence[Sequence[float]], handedness: str
) -> np.ndarray:
    """Return canonical hand shape plus image-relative palm/thumb directions.

    MediaPipe image landmarks are centered on the wrist, scaled by palm size,
    rotated so wrist->middle-MCP points upward, and left hands are reflected to
    the same canonical geometry as right hands. Raw handedness is retained in
    collection metadata but deliberately omitted from the classifier features.
    Four extra coordinates retain palm and thumb direction before rotation so
    direction-dependent classes such as thumbs up/down remain distinguishable.
    """
    points = np.asarray(landmarks, dtype=np.float32)
    if points.shape != (LANDMARK_COUNT, 3):
        raise ValueError(f"Expected 21 x/y/z landmarks, got {points.shape}")
    if not np.isfinite(points).all():
        raise ValueError("Landmarks contain NaN or infinity")

    points = points - points[0]
    palm_axis = points[9, :2]
    scale = float(np.linalg.norm(palm_axis))
    if scale < 1e-6:
        raise ValueError("Degenerate landmarks: wrist and middle MCP overlap")
    points /= scale
    directions = points[[9, 4], :2].copy()

    angle = math.atan2(float(palm_axis[1]), float(palm_axis[0]))
    target = -math.pi / 2.0
    rotation = target - angle
    cosine, sine = math.cos(rotation), math.sin(rotation)
    xy = points[:, :2].copy()
    points[:, 0] = cosine * xy[:, 0] - sine * xy[:, 1]
    points[:, 1] = sine * xy[:, 0] + cosine * xy[:, 1]

    if handedness.strip().lower().startswith("left"):
        points[:, 0] *= -1.0
        directions[:, 0] *= -1.0
    return np.concatenate((points.reshape(-1), directions.reshape(-1)))


def landmark_objects_to_xyz(landmarks: Sequence[object]) -> list[list[float]]:
    return [[float(item.x), float(item.y), float(item.z)] for item in landmarks]

