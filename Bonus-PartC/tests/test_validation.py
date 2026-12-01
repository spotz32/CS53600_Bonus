import json
from pathlib import Path

from partc.schema import EventLogger
from partc.validation import validate_dataset


def config(run_id: str):
    return {
        "run_id": run_id, "scenario": "synthetic-test-only", "setting": "fixture",
        "network_type": "synthetic", "actual_video_route": "none",
        "planned_duration_s": 30, "started_utc": "2026-10-25T12:00:00.000Z",
        "devices": {}, "software": {},
    }


def test_failed_run_is_retained_and_validated(tmp_path: Path):
    run = tmp_path / "raw" / "synthetic-failed-run"
    run.mkdir(parents=True)
    (run / "run_config.json").write_text(json.dumps(config(run.name)), encoding="utf-8")
    (run / "run_result.json").write_text(json.dumps({"run_id": run.name, "ended_utc": "2026-10-25T12:00:30.000Z", "actual_duration_s": 30, "outcome": "failed"}), encoding="utf-8")
    EventLogger(run / "events.jsonl", run.name).write("endpoint_error", "phone", "synthetic-fixture", attributes={"synthetic": True})
    issues = validate_dataset(tmp_path)
    assert not [issue for issue in issues if issue["severity"] == "error"]


def test_missing_result_is_reported_instead_of_zero_filled(tmp_path: Path):
    run = tmp_path / "raw" / "synthetic-incomplete"
    run.mkdir(parents=True)
    (run / "run_config.json").write_text(json.dumps(config(run.name)), encoding="utf-8")
    EventLogger(run / "events.jsonl", run.name).write("run_started", "laptop", "synthetic-fixture")
    issues = validate_dataset(tmp_path)
    assert any("incomplete" in issue["message"] for issue in issues)


def test_duplicate_event_id_is_an_error(tmp_path: Path):
    run = tmp_path / "raw" / "synthetic-duplicate"
    run.mkdir(parents=True)
    (run / "run_config.json").write_text(json.dumps(config(run.name)), encoding="utf-8")
    logger = EventLogger(run / "events.jsonl", run.name)
    event = logger.write("run_started", "laptop", "synthetic-fixture")
    with (run / "events.jsonl").open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(event) + "\n")
    issues = validate_dataset(tmp_path)
    assert any("duplicate event ID" in issue["message"] for issue in issues)


def test_recollected_device_records_are_reported(tmp_path: Path):
    run = tmp_path / "raw" / "synthetic-recollection"
    run.mkdir(parents=True)
    (run / "run_config.json").write_text(json.dumps(config(run.name)), encoding="utf-8")
    (run / "run_result.json").write_text(
        json.dumps({"run_id": run.name, "ended_utc": "2026-10-25T12:00:30.000Z", "actual_duration_s": 30, "outcome": "completed"}),
        encoding="utf-8",
    )
    EventLogger(run / "events.jsonl", run.name).write(
        "run_started", "laptop", "synthetic-fixture"
    )
    row = "wall_time_ms,elapsed_ms,event,frame_id,bytes,detail\n1,1,FRAME_SENT,1,10,synthetic\n"
    for collection in ("collection-a", "collection-b"):
        destination = run / "device_logs" / collection
        destination.mkdir(parents=True)
        (destination / "glasses-sender.csv").write_text(row, encoding="utf-8")

    issues = validate_dataset(tmp_path)

    assert any("duplicate device record" in issue["message"] for issue in issues)


def test_invalid_result_json_is_reported_without_crashing(tmp_path: Path):
    run = tmp_path / "raw" / "synthetic-invalid-result"
    run.mkdir(parents=True)
    (run / "run_config.json").write_text(json.dumps(config(run.name)), encoding="utf-8")
    (run / "run_result.json").write_text("{not-json", encoding="utf-8")
    EventLogger(run / "events.jsonl", run.name).write(
        "run_started", "laptop", "synthetic-fixture"
    )

    issues = validate_dataset(tmp_path)

    assert any("invalid run result" in issue["message"] for issue in issues)

