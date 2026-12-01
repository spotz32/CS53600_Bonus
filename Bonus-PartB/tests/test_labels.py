from gesture_app.labels import DISPLAY_NAMES, GESTURES


def test_stop_is_the_display_name_for_the_existing_open_palm_class():
    assert "open_palm" in GESTURES
    assert DISPLAY_NAMES["open_palm"] == "Stop"
