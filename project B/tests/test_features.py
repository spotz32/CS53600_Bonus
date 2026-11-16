import numpy as np
import pytest

from gesture_app.features import normalize_landmarks


def hand():
    points = np.zeros((21, 3), dtype=np.float32)
    for index in range(21):
        points[index] = (index * 0.02, -index * 0.03, index * 0.005)
    points[9] = (0.2, -0.5, 0.01)
    return points


def test_translation_and_scale_invariance():
    original = hand()
    changed = original * 3.5 + np.array([10.0, -4.0, 2.0])
    assert np.allclose(
        normalize_landmarks(original, "Right"),
        normalize_landmarks(changed, "Right"),
        atol=1e-5,
    )


def test_left_hand_is_reflected_to_canonical_geometry():
    right = hand()
    left = right.copy()
    left[:, 0] *= -1
    assert np.allclose(
        normalize_landmarks(right, "Right"),
        normalize_landmarks(left, "Left"),
        atol=1e-5,
    )


def test_bad_shape_is_rejected():
    with pytest.raises(ValueError):
        normalize_landmarks([[0, 0, 0]], "Right")


def test_upside_down_pose_retains_direction_information():
    original = hand()
    upside_down = original.copy()
    upside_down[:, :2] *= -1
    upright_features = normalize_landmarks(original, "Right")
    inverted_features = normalize_landmarks(upside_down, "Right")
    assert np.allclose(upright_features[:63], inverted_features[:63], atol=1e-5)
    assert not np.allclose(upright_features[63:], inverted_features[63:], atol=1e-5)
    assert np.allclose(upright_features[63:], -inverted_features[63:], atol=1e-5)

