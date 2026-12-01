"""Deterministic image derivatives with explicit provenance and split grouping."""
from __future__ import annotations

from copy import deepcopy

import cv2
import numpy as np


def mirror_record(record: dict[str, object]) -> dict[str, object]:
    result = deepcopy(record)
    if result.get('landmarks'):
        result['landmarks'] = [[1.0-x, y, z] for x, y, z in result['landmarks']]
    hand = result.get('handedness')
    if hand in {'Left', 'Right'}:
        result['handedness'] = 'Right' if hand == 'Left' else 'Left'
    return result


def brightness(image: np.ndarray, multiplier: float) -> np.ndarray:
    # convertScaleAbs would reflect negative values; explicit clipping is intentional.
    return np.clip(image.astype(np.float32)*multiplier, 0, 255).astype(np.uint8)


def horizontal_mirror(image: np.ndarray) -> np.ndarray:
    return cv2.flip(image, 1)


def slight_rotation(image: np.ndarray, degrees: float) -> np.ndarray:
    """Rotate with an expanded canvas so the source hand is not cropped away."""
    if not -10 <= degrees <= 10:
        raise ValueError('Only slight rotations within +/-10 degrees are supported')
    height, width = image.shape[:2]
    matrix = cv2.getRotationMatrix2D(((width-1)/2, (height-1)/2), degrees, 1.0)
    cosine, sine = abs(matrix[0, 0]), abs(matrix[0, 1])
    output_width = int(np.ceil(width*cosine+height*sine))
    output_height = int(np.ceil(height*cosine+width*sine))
    matrix[0, 2] += (output_width-width)/2
    matrix[1, 2] += (output_height-height)/2
    return cv2.warpAffine(image, matrix, (output_width, output_height),
                          flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT,
                          borderValue=(16, 16, 16))
