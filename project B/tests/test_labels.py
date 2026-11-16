import pytest

from gesture_app.labels import GESTURES, validate_label


def test_exactly_eleven_counted_gestures():
    assert len(GESTURES) == 11
    assert len(set(GESTURES)) == 11
    assert "unknown" not in GESTURES


def test_label_normalization():
    assert validate_label("Thumbs-Up") == "thumbs_up"
    with pytest.raises(ValueError):
        validate_label("no_hand")

