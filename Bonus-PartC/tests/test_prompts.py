from partc.prompts import display_label


def test_open_palm_is_presented_as_stop_without_changing_internal_id():
    assert display_label("open_palm") == "Stop"
    assert display_label("closed_fist") == "Closed fist"
