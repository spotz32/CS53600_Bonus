"""Malformed events.jsonl lines: strict by default, explicit opt-in to skip and report."""
import csv
import json
from pathlib import Path

import pandas as pd
import pytest

from partc.analysis import analyze
from partc.schema import EventLogger, read_jsonl
from partc.validation import validate_dataset

TRUNCATED = ':"wifi","target":"glasses","enabled":false}}'  # same shape as the real damaged line


def _synthetic_run(root: Path) -> Path:
    run = root / "raw" / "r01-wifi-01-none"
    run.mkdir(parents=True)
    (run / "run_config.json").write_text(json.dumps({
        "run_id": run.name, "scenario": "unit", "setting": "fixture", "network_type": "synthetic",
        "actual_video_route": "none", "planned_duration_s": 30,
        "started_utc": "2026-10-25T12:00:00.000Z", "devices": {}, "software": {},
        "recognition_runtime": "none"}), encoding="utf-8")
    (run / "run_result.json").write_text(json.dumps({
        "ended_utc": "2026-10-25T12:00:30.000Z", "actual_duration_s": 30, "outcome": "completed"}),
        encoding="utf-8")
    logger = EventLogger(run / "events.jsonl", run.name)
    logger.write("disruption_started", "operator", "unit", attributes={"method": "wifi_glasses"},
                 wall_time_utc="2026-10-25T12:00:05.000Z")
    with (run / "events.jsonl").open("a", encoding="utf-8") as handle:
        handle.write(TRUNCATED + "\n")
    logger.write("disruption_ended", "operator", "unit", attributes={"method": "wifi_glasses"},
                 wall_time_utc="2026-10-25T12:00:10.000Z")
    device = run / "device_logs" / "phone-receiver.csv"
    device.parent.mkdir(parents=True)
    with device.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(["wall_time_ms", "elapsed_ms", "event", "frame_id", "bytes", "detail"])
        writer.writerow([1792929600100, 100, "FRAME_RECEIVED", 1, 1000, "clock_delta_ms=10;gap_ms=0"])
        writer.writerow([1792929611000, 11000, "FRAME_RECEIVED", 2, 1000, "clock_delta_ms=10;gap_ms=100"])
    return run


def test_read_jsonl_is_strict_unless_skipping_is_requested(tmp_path):
    run = _synthetic_run(tmp_path)
    with pytest.raises(ValueError, match=r"events\.jsonl:2"):
        read_jsonl(run / "events.jsonl")
    skipped = []
    rows = read_jsonl(run / "events.jsonl", skipped)
    assert [row["event_type"] for row in rows] == ["disruption_started", "disruption_ended"]
    assert [(Path(item["path"]).name, item["line"]) for item in skipped] == [("events.jsonl", 2)]
    assert TRUNCATED in (run / "events.jsonl").read_text(encoding="utf-8")  # raw file untouched


def test_analyze_stops_by_default_and_reports_skipped_lines_when_asked(tmp_path):
    _synthetic_run(tmp_path)
    with pytest.raises(ValueError):
        analyze(tmp_path)
    analyze(tmp_path, skip_malformed=True)
    skipped = pd.read_csv(tmp_path / "processed" / "skipped_malformed_records.csv")
    assert skipped.line.tolist() == [2]
    outages = pd.read_csv(tmp_path / "processed" / "disruption_intervals.csv")
    assert len(outages) == 1 and outages.restored.all()  # the readable start/end pair survives


def test_validation_reports_unreadable_line_and_still_checks_the_rest(tmp_path):
    _synthetic_run(tmp_path)
    issues = validate_dataset(tmp_path)
    messages = [issue["message"] for issue in issues]
    assert any("events.jsonl:2: unreadable JSONL record" in message for message in messages)
    assert not any("missing or empty events.jsonl" in message for message in messages)
