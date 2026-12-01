from gesture_app.smoothing import TemporalSmoother


def test_weighted_vote_and_expiry():
    smoother = TemporalSmoother(500)
    assert smoother.add(1000, "open_palm", 0.8).label == "open_palm"
    assert smoother.add(1100, "closed_fist", 0.2).label == "open_palm"
    assert smoother.add(1700, "closed_fist", 0.9).label == "closed_fist"


def test_clear_removes_old_prediction():
    smoother = TemporalSmoother(1000)
    smoother.add(1000, "open_palm", 0.99)
    smoother.clear()
    assert smoother.add(1001, "unknown", 0.3).label == "unknown"

