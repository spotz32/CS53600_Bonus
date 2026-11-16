import csv
import json
from pathlib import Path

import pandas as pd
import pytest

from partc.analysis import analyze
from partc.schema import EventLogger


def _write_device_csv(path: Path, rows: list[list[object]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(["wall_time_ms", "elapsed_ms", "event", "frame_id", "bytes", "detail"])
        writer.writerows(rows)


@pytest.mark.parametrize("recognition", [True, False])
def test_analysis_produces_tables_and_both_figure_formats(tmp_path: Path, recognition):
    run = tmp_path / "raw" / "synthetic-analysis"
    run.mkdir(parents=True)
    config = {
        "run_id": run.name,
        "scenario": "synthetic-test-only",
        "setting": "fixture",
        "network_type": "synthetic",
        "actual_video_route": "none",
        "planned_duration_s": 30,
        "started_utc": "2026-10-25T12:00:00.000Z",
        "devices": {},
        "software": {},
        "recognition_runtime": "laptop" if recognition else "none",
    }
    (run / "run_config.json").write_text(json.dumps(config), encoding="utf-8")
    (run / "run_result.json").write_text(
        json.dumps({
            "ended_utc": "2026-10-25T12:00:30.000Z",
            "actual_duration_s": 30,
            "outcome": "completed",
        }),
        encoding="utf-8",
    )
    logger = EventLogger(run / "events.jsonl", run.name)
    for endpoint in ("phone", "glasses"):
        logger.write(
            "clock_offset_estimate", endpoint, "synthetic",
            metric_name="clock_offset_ms", metric_value=0, unit="ms_offset",
            attributes={"uncertainty_ms": 1},
            wall_time_utc="2026-10-25T12:00:00.000Z",
        )
    logger.write(
        "ground_truth_started", "operator", "synthetic",
        metric_name="verified_label", metric_value="open_palm", unit="label",
        attributes={"prompt_index": 1},
        wall_time_utc="2026-10-25T12:00:01.000Z",
    )
    for index, timestamp in enumerate(("01.100", "01.200", "01.300"), 1):
        logger.write(
            "gesture_prediction", "laptop", "synthetic", frame_id=index,
            metric_name="gesture_label", metric_value="open_palm", unit="label",
            attributes={"last_inference_ms": 5, "recognition_time_unix_ms": 0},
            wall_time_utc=f"2026-10-25T12:00:{timestamp}Z",
        )
    logger.write(
        "ground_truth_ended", "operator", "synthetic",
        metric_name="verified_label", metric_value="open_palm", unit="label",
        attributes={"prompt_index": 1},
        wall_time_utc="2026-10-25T12:00:02.000Z",
    )
    _write_device_csv(
        run / "device_logs" / "phone-receiver.csv",
        [
            [1792929600100, 100, "FRAME_RECEIVED", 1, 1000, "clock_delta_ms=10;gap_ms=0"],
            [1792929600200, 200, "FRAME_RECEIVED", 2, 1000, "clock_delta_ms=10;gap_ms=100"],
            [1792929600110, 110, "FRAME_DISPLAYED", 1, 1000, "receive_to_display_ms=10;decode_to_display_ms=2"],
            [1792929600210, 210, "FRAME_DISPLAYED", 2, 1000, "receive_to_display_ms=10;decode_to_display_ms=2"],
        ],
    )
    _write_device_csv(
        run / "device_logs" / "glasses-sender.csv",
        [
            [1792929600090, 90, "FRAME_SENT", 1, 1000, "send_ms=1"],
            [1792929600190, 190, "FRAME_SENT", 2, 1000, "send_ms=1"],
        ],
    )

    analyze(tmp_path)

    summary = pd.read_csv(tmp_path / "processed" / "run_summaries.csv").iloc[0]
    assert summary["frames"] == 2
    assert summary["receive_to_display_p50_ms"] == 10
    if recognition:
        assert summary["gesture_macro_f1"] == 1
        assert summary["stable_correct_p50_ms"] == 300
    else:
        assert "gesture_macro_f1" not in summary.index
        assert not (tmp_path / "processed" / "gesture_confusion_matrix.csv").exists()
        assert not (tmp_path / "figures" / "gesture_confusion_matrix.png").exists()
    for name in (
        "throughput_over_time", "latency_distribution", "stalls_failures",
        "gesture_confusion_matrix", "gesture_per_class_f1",
    ):
        if name.startswith("gesture_") and not recognition: continue
        assert (tmp_path / "figures" / f"{name}.png").stat().st_size > 0
        assert (tmp_path / "figures" / f"{name}.pdf").stat().st_size > 0
