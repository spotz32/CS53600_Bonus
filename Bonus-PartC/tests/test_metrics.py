import numpy as np

from partc.metrics import (
    class_metrics, reconnection_durations_ms, stable_latency_ms, stream_metrics,
)


def test_stream_metrics_drops_jitter_and_stalls():
    result = stream_metrics(
        [0, 100, 210, 900], [1000, 1000, 1000, 1000], [1, 2, 4, 5],
        duration_s=1.0, stall_threshold_ms=500,
    )
    assert result["frames"] == 4
    assert result["dropped_frames"] == 1
    assert result["stall_count"] == 1
    assert result["stall_duration_total_s"] == 0.69
    assert result["payload_mbps"] == 0.032
    assert result["interarrival_jitter_ms"] is not None


def test_intentional_pause_is_not_a_stall_or_jitter_sample():
    result = stream_metrics(
        [0, 100, 5000, 5100], [1, 1, 1, 1], [1, 2, 3, 4], 6, 500,
        excluded_intervals_ms=[(150, 4900)],
    )
    assert result["stall_count"] == 0
    assert result["gap_p95_ms"] == 100


def test_missing_class_metrics_are_unavailable_not_zero():
    rows = class_metrics(np.zeros((2, 2), dtype=int), ["a", "b"])
    assert rows[0]["precision"] is None
    assert rows[0]["recall"] is None
    assert rows[0]["f1"] is None
    assert rows[0]["support"] == 0


def test_supported_but_completely_missed_class_has_zero_f1():
    rows = class_metrics(np.array([[0, 2], [0, 0]]), ["a", "b"])
    assert rows[0]["recall"] == 0
    assert rows[0]["f1"] == 0


def test_stable_latency_requires_consecutive_predictions():
    predictions = [(100, "a"), (150, "b"), (200, "a"), (250, "a"), (300, "a")]
    assert stable_latency_ms(predictions, 100, "a", 3) == 200
    assert stable_latency_ms(predictions, 100, "a", 4) is None


def test_reconnection_pairs_one_outage_with_next_connection():
    rows = [
        {"laptop_wall_ms": 100, "event": "NETWORK_FAILURE"},
        {"laptop_wall_ms": 150, "event": "CONNECT_ERROR"},
        {"laptop_wall_ms": 400, "event": "CONNECTED"},
        {"laptop_wall_ms": 500, "event": "CONNECTED"},
    ]
    assert reconnection_durations_ms(
        rows, {"NETWORK_FAILURE", "CONNECT_ERROR"}, "CONNECTED"
    ) == [300]

