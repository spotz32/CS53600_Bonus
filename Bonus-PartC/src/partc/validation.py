from __future__ import annotations

import csv
import json
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from typing import Any

from .schema import KNOWN_UNITS, read_jsonl

REQUIRED_CONFIG = {
    "run_id", "scenario", "setting", "network_type", "actual_video_route",
    "planned_duration_s", "started_utc", "devices", "software",
}
REQUIRED_EVENT = {
    "schema_version", "event_id", "run_id", "wall_time_utc", "monotonic_ns",
    "source_endpoint", "source_component", "event_type", "frame_id",
    "metric_name", "metric_value", "unit", "attributes",
}


def validate_dataset(root: Path) -> list[dict[str, str]]:
    issues: list[dict[str, str]] = []
    seen_run_ids: set[str] = set()
    for run_dir in sorted(path for path in (root / "raw").glob("*") if path.is_dir()):
        config_path = run_dir / "run_config.json"
        if not config_path.exists():
            issues.append(_issue(run_dir.name, "error", "missing run_config.json"))
            continue
        try:
            config = json.loads(config_path.read_text(encoding="utf-8"))
        except Exception as error:
            issues.append(_issue(run_dir.name, "error", f"invalid run config: {error}"))
            continue
        run_id = str(config.get("run_id", run_dir.name))
        if run_id in seen_run_ids:
            issues.append(_issue(run_id, "error", "duplicate run ID"))
        seen_run_ids.add(run_id)
        for field in sorted(REQUIRED_CONFIG - set(config)):
            issues.append(_issue(run_id, "error", f"missing config field {field}"))
        if run_id != run_dir.name:
            issues.append(_issue(run_id, "error", "directory name differs from run ID"))
        try:
            if float(config.get("planned_duration_s", 0)) < 30:
                issues.append(_issue(run_id, "error", "planned duration is below 30 seconds"))
        except (TypeError, ValueError):
            issues.append(_issue(run_id, "error", "planned duration is not numeric"))
        _validate_iso(config.get("started_utc"), run_id, "started_utc", issues)

        event_ids: set[str] = set()
        units: dict[str, set[str | None]] = defaultdict(set)
        # Report every unreadable line as an error, then keep validating the readable records.
        unreadable: list[dict[str, Any]] = []
        events = read_jsonl(run_dir / "events.jsonl", unreadable)
        for bad in unreadable:
            issues.append(_issue(run_id, "error", f"{bad['path']}:{bad['line']}: unreadable JSONL record ({bad['error']})"))
        if not events:
            issues.append(_issue(run_id, "error", "missing or empty events.jsonl"))
        disruption_events = [event for event in events if event.get('event_type') in {'disruption_started', 'disruption_ended'}]
        if config.get('scenario') in {'wifi_outage', 'severe_disruption'} and not disruption_events:
            issues.append(_issue(run_id, 'warning', 'stress run has no observed disruption markers; planned fault is unverified'))
        active_faults = set()
        for event in disruption_events:
            method = event.get('attributes', {}).get('method')
            if not method:
                issues.append(_issue(run_id, 'error', 'disruption marker missing method'))
            if event['event_type'] == 'disruption_started':
                if method in active_faults:
                    issues.append(_issue(run_id, 'warning', 'duplicate disruption start'))
                active_faults.add(method)
            else:
                if method not in active_faults:
                    issues.append(_issue(run_id, 'warning', 'disruption end without matching start'))
                active_faults.discard(method)
        if active_faults:
            issues.append(_issue(run_id, 'warning', 'disruption was not marked restored before run end'))
        for event in events:
            missing = REQUIRED_EVENT - set(event)
            if missing:
                issues.append(_issue(run_id, "error", f"event line {event['_line']} missing {sorted(missing)}"))
                continue
            if event["run_id"] != run_id:
                issues.append(_issue(run_id, "error", f"event line {event['_line']} has wrong run ID"))
            event_id = event["event_id"]
            if not isinstance(event_id, str) or not event_id:
                issues.append(_issue(run_id, "error", f"invalid event ID at line {event['_line']}"))
            else:
                if event_id in event_ids:
                    issues.append(_issue(run_id, "error", f"duplicate event ID {event_id}"))
                event_ids.add(event_id)
            _validate_iso(event["wall_time_utc"], run_id, f"event line {event['_line']}", issues)
            unit = event["unit"]
            valid_unit = isinstance(unit, (str, type(None))) and unit in KNOWN_UNITS
            if not valid_unit:
                issues.append(_issue(run_id, "error", f"unknown unit {unit!r} at line {event['_line']}"))
            if event["metric_name"] and valid_unit:
                units[str(event["metric_name"])].add(unit)
        for name, observed in units.items():
            if len(observed) > 1:
                issues.append(_issue(run_id, "error", f"metric {name} has inconsistent units {sorted(map(str, observed))}"))

        result_path = run_dir / "run_result.json"
        if not result_path.exists():
            issues.append(_issue(run_id, "warning", "run is incomplete: run_result.json missing"))
        else:
            try:
                result = json.loads(result_path.read_text(encoding="utf-8"))
                if not isinstance(result, dict):
                    raise ValueError("result must be a JSON object")
            except (OSError, json.JSONDecodeError, ValueError) as error:
                issues.append(_issue(run_id, "error", f"invalid run result: {error}"))
                result = {}
            for field in ("run_id", "ended_utc", "actual_duration_s", "outcome"):
                if field not in result:
                    issues.append(_issue(run_id, "error", f"missing run result field {field}"))
            if result.get("run_id") not in {None, run_id}:
                issues.append(_issue(run_id, "error", "run result has wrong run ID"))
            duration = result.get("actual_duration_s")
            if duration is None:
                issues.append(_issue(run_id, "error", "actual duration unavailable"))
            else:
                try:
                    if float(duration) < 30:
                        issues.append(_issue(run_id, "warning", "actual duration is below 30 seconds"))
                except (TypeError, ValueError):
                    issues.append(_issue(run_id, "error", "actual duration is not numeric"))
            if result.get("outcome") not in {"completed", "partial", "failed"}:
                issues.append(_issue(run_id, "error", "run outcome is missing or invalid"))
            if "ended_utc" in result:
                _validate_iso(result["ended_utc"], run_id, "ended_utc", issues)
        _validate_device_csv(run_dir, run_id, issues)
    if not seen_run_ids:
        issues.append(_issue("dataset", "error", "no raw runs found"))
    return issues


def _validate_device_csv(run_dir: Path, run_id: str, issues: list[dict[str, str]]) -> None:
    seen: set[tuple[str, ...]] = set()
    for path in (run_dir / "device_logs").rglob("*.csv"):
        try:
            with path.open("r", encoding="utf-8", errors="replace", newline="") as handle:
                for number, row in enumerate(csv.DictReader(handle), 2):
                    required = ("wall_time_ms", "elapsed_ms", "event", "frame_id", "bytes", "detail")
                    if any(name not in row for name in required):
                        issues.append(_issue(run_id, "error", f"{path.name} has an invalid header"))
                        break
                    endpoint = path.name.split("-", 1)[0]
                    key = (endpoint, *(row.get(name, "") for name in required))
                    if key in seen:
                        issues.append(_issue(run_id, "warning", f"duplicate device record across collected logs at {path.name}:{number}"))
                    seen.add(key)
                    try:
                        int(row["wall_time_ms"])
                        int(row["elapsed_ms"])
                    except ValueError:
                        issues.append(_issue(run_id, "error", f"invalid timestamp {path.name}:{number}"))
        except OSError as error:
            issues.append(_issue(run_id, "error", f"cannot read {path}: {error}"))


def _validate_iso(value: Any, run_id: str, field: str, issues: list[dict[str, str]]) -> None:
    try:
        datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        issues.append(_issue(run_id, "error", f"invalid ISO timestamp in {field}"))


def _issue(run_id: str, severity: str, message: str) -> dict[str, str]:
    return {"run_id": run_id, "severity": severity, "message": message}

