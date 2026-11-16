from gesture_app.web import create_app


class FakeEngine:
    def __init__(self):
        self.requested = None

    def status(self):
        return {"state": "recognized", "prediction_sequence": 4}

    def prediction_events(self, after_sequence, recognition_session_id):
        self.requested = (after_sequence, recognition_session_id)
        return {
            "recognition_session_id": "session-b",
            "first_available_sequence": 4,
            "latest_sequence": 4,
            "events": [{"prediction_sequence": 4, "gesture_label": "open_palm"}],
        }


def test_status_can_return_prediction_events_after_sequence():
    engine = FakeEngine()
    client = create_app(engine).test_client()

    response = client.get(
        "/api/status?after_prediction=3&recognition_session_id=session-a"
    )

    assert response.status_code == 200
    assert engine.requested == (3, "session-a")
    assert response.get_json()["prediction_buffer"]["events"][0]["prediction_sequence"] == 4


def test_status_rejects_noninteger_prediction_sequence():
    response = create_app(FakeEngine()).test_client().get(
        "/api/status?after_prediction=bad"
    )
    assert response.status_code == 400
