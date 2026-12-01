from __future__ import annotations

import csv
import json
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from typing import Any

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import seaborn as sns

from .metrics import (
    class_metrics, confusion_counts, percentile, reconnection_durations_ms,
    stable_latency_ms, stream_metrics,
)
from .prompts import LABELS, display_label
from .schema import read_jsonl
from .disruptions import summarize as disruption_summary


def _epoch_ms(value: str) -> float:
    return datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp() * 1000.0


def _detail(value: str) -> dict[str, str]:
    result: dict[str, str] = {}
    for item in value.split(";"):
        if "=" in item:
            key, candidate = item.split("=", 1)
            result[key.strip()] = candidate.strip()
    return result


def _device_rows(run_dir: Path, endpoint: str, config: dict[str, Any], events: list[dict[str, Any]]) -> list[dict[str, Any]]:
    estimates = [event for event in events if event.get("event_type") == "clock_offset_estimate" and event.get("source_endpoint") == endpoint]
    if not estimates:
        return []
    offset = float(np.mean([event["metric_value"] for event in estimates]))
    start = _epoch_ms(config["started_utc"])
    result_path = run_dir / "run_result.json"
    result = json.loads(result_path.read_text(encoding="utf-8")) if result_path.exists() else {}
    end = _epoch_ms(result.get("ended_utc", config["started_utc"])) if result else start + float(config["planned_duration_s"]) * 1000
    rows: list[dict[str, Any]] = []
    seen: set[tuple[Any, ...]] = set()
    for path in (run_dir / "device_logs").rglob(f"{endpoint}-*.csv"):
        with path.open("r", encoding="utf-8", errors="replace", newline="") as handle:
            for row in csv.DictReader(handle):
                try:
                    wall = int(row["wall_time_ms"])
                    laptop_wall = wall - offset
                except (KeyError, ValueError):
                    continue
                if laptop_wall < start - 1000 or laptop_wall > end + 1000:
                    continue
                key = (wall, row.get("event"), row.get("frame_id"), row.get("bytes"), row.get("detail"))
                if key in seen:
                    continue
                seen.add(key)
                rows.append({
                    **row, "wall_time_ms": wall, "laptop_wall_ms": laptop_wall,
                    "frame_id": int(row["frame_id"]), "bytes": int(row["bytes"]),
                    "details": _detail(row.get("detail", "")),
                })
    return sorted(rows, key=lambda row: row["wall_time_ms"])


def analyze(root: Path, stall_threshold_ms: float = 500.0, max_clock_uncertainty_ms: float = 25.0,
            skip_malformed: bool = False) -> None:
    """Analyze every run under root/raw.

    Strict by default: one malformed events.jsonl line stops the analysis. With
    skip_malformed=True such lines are left out of the analysis and listed in
    processed/skipped_malformed_records.csv; raw files are never changed.
    """
    skipped: list[dict[str, Any]] | None = [] if skip_malformed else None
    processed = root / "processed"
    figures = root / "figures"
    processed.mkdir(exist_ok=True)
    figures.mkdir(exist_ok=True)
    summaries: list[dict[str, Any]] = []
    throughput_rows: list[dict[str, Any]] = []
    prediction_rows: list[dict[str, Any]] = []
    disruption_rows: list[dict[str, Any]] = []
    truth_all: list[str] = []
    predicted_all: list[str] = []
    labels = LABELS
    include_recognition = False

    for run_dir in sorted(path for path in (root / "raw").glob("*") if path.is_dir()):
        if not (run_dir / "run_config.json").exists():
            continue
        config = json.loads((run_dir / "run_config.json").read_text(encoding="utf-8"))
        result = json.loads((run_dir / "run_result.json").read_text(encoding="utf-8")) if (run_dir / "run_result.json").exists() else {}
        events = read_jsonl(run_dir / "events.jsonl", skipped)
        include_recognition = include_recognition or config.get("recognition_runtime", "laptop") != "none"
        duration = float(result.get("actual_duration_s", 0))
        disturbances = disruption_summary(events, _epoch_ms(result.get('ended_utc', config['started_utc'])))
        receiver = _device_rows(run_dir, "phone", config, events)
        sender = _device_rows(run_dir, "glasses", config, events)
        received = [row for row in receiver if row["event"] == "FRAME_RECEIVED"]
        for disturbance in disturbances:
            recovered = next((row['laptop_wall_ms'] for row in received
                              if row['laptop_wall_ms'] >= disturbance['end_ms']), None)
            disturbance['video_recovery_after_restore_ms'] = (
                recovered - disturbance['end_ms'] if disturbance['restored'] and recovered is not None else None)
            disturbance['received_frames_during_disruption'] = sum(
                disturbance['start_ms'] <= row['laptop_wall_ms'] <= disturbance['end_ms'] for row in received) if receiver else None
            disruption_rows.append({'run_id': config['run_id'], 'scenario': config['scenario'], **disturbance})
        sent = [row for row in sender if row["event"] == "FRAME_SENT"]
        displayed = [row for row in receiver if row["event"] == "FRAME_DISPLAYED"]
        pause_intervals = _event_intervals(events, "intentional_pause_started", "intentional_pause_ended")
        base = stream_metrics(
            [row["laptop_wall_ms"] for row in received],
            [row["bytes"] for row in received],
            [row["frame_id"] for row in received], duration, stall_threshold_ms,
            pause_intervals,
        )
        receive_display = [float(row["details"]["receive_to_display_ms"]) for row in displayed if "receive_to_display_ms" in row["details"]]
        inference = [float(event.get("attributes", {}).get("last_inference_ms")) for event in events if event.get("event_type") == "gesture_prediction" and event.get("attributes", {}).get("last_inference_ms") is not None]
        monitor_failures = sum(event.get("event_type") in {"endpoint_error", "collection_error"} for event in events)
        sender_connection_failures = {"STREAM_ERROR", "CONNECT_ERROR", "NETWORK_FAILURE"}
        receiver_connection_failures = {"GLASSES_DISCONNECTED", "RECEIVER_ERROR"}
        other_device_failures = {"START_ERROR", "CAMERA_ERROR", "DECODE_ERROR", "RELAY_ERROR"}
        connection_failures = sum(row["event"] in sender_connection_failures for row in sender) + sum(row["event"] in receiver_connection_failures for row in receiver)
        other_failures = sum(row["event"] in other_device_failures for row in sender + receiver)
        reconnect_durations = (
            reconnection_durations_ms(sender, sender_connection_failures, "CONNECTED")
            + reconnection_durations_ms(receiver, receiver_connection_failures, "GLASSES_CONNECTED")
        )
        summary = {
            "run_id": config["run_id"], "scenario": config["scenario"],
            "setting": config["setting"], "network_type": config["network_type"],
            "actual_video_route": config["actual_video_route"],
            "outcome": result.get("outcome", "incomplete"), "duration_s": duration,
            "disruption_method": config.get('disruption_method', 'none'),
            "recognition_runtime": config.get('recognition_runtime', 'laptop'),
            "observed_prediction_rate_hz": (sum(e.get('event_type') == 'gesture_prediction' for e in events) / duration
                                             if duration > 0 and config.get('recognition_runtime', 'laptop') != 'none' else None),
            "disruption_intervals": len(disturbances),
            "disruption_total_s": sum(row['duration_s'] for row in disturbances),
            "unrestored_disruptions": sum(not row['restored'] for row in disturbances),
            **base,
            "sent_payload_bytes": sum(row["bytes"] for row in sent) if sent else None,
            "sent_payload_mbps": sum(row["bytes"] for row in sent) * 8 / duration / 1_000_000 if sent and duration > 0 else None,
            "rendered_frames": len(displayed) if displayed else None,
            "rendered_fps": len(displayed) / duration if displayed and duration > 0 else None,
            "receive_to_display_p50_ms": percentile(receive_display, 50),
            "receive_to_display_p95_ms": percentile(receive_display, 95),
            "inference_p50_ms": percentile(inference, 50),
            "inference_p95_ms": percentile(inference, 95),
            "monitor_failure_events": monitor_failures,
            "connection_failure_events": connection_failures,
            "device_failure_events": connection_failures + other_failures,
            "failure_events": monitor_failures + connection_failures + other_failures,
            "observed_reconnections": len(reconnect_durations),
            "reconnection_p50_ms": percentile(reconnect_durations, 50),
            "reconnection_p95_ms": percentile(reconnect_durations, 95),
            "capture_to_display_p50_ms": None,
            "clock_combined_uncertainty_ms": None,
            "capture_to_display_status": "unavailable unless both device clock estimates pass uncertainty limit",
        }
        for prefix in ("glasses", "phone"):
            for metric in ("wlan0_rx_bytes", "wlan0_tx_bytes"):
                summary[f"{prefix}_{metric}_delta"] = None
                summary[f"{prefix}_{metric}_mbps"] = None
        for metric in ("interface_rx_bytes", "interface_tx_bytes"):
            summary[f"laptop_{metric}_delta"] = None
            summary[f"laptop_{metric}_mbps"] = None
        offsets: dict[str, tuple[float, float]] = {}
        for endpoint in ("phone", "glasses"):
            candidates = [event for event in events if event.get("event_type") == "clock_offset_estimate" and event.get("source_endpoint") == endpoint]
            if candidates:
                offset_values = [float(event["metric_value"]) for event in candidates]
                transport_uncertainty = max(float(event.get("attributes", {}).get("uncertainty_ms", 999999)) for event in candidates)
                drift_allowance = (max(offset_values) - min(offset_values)) / 2.0
                offsets[endpoint] = (
                    float(np.mean(offset_values)),
                    transport_uncertainty + drift_allowance,
                )
        if set(offsets) == {"phone", "glasses"}:
            summary["clock_combined_uncertainty_ms"] = sum(value[1] for value in offsets.values())
        if set(offsets) == {"phone", "glasses"} and summary["clock_combined_uncertainty_ms"] <= max_clock_uncertainty_ms:
            display_by_id = {row["frame_id"]: row for row in displayed}
            corrected: list[float] = []
            for row in received:
                details = row["details"]
                shown = display_by_id.get(row["frame_id"])
                if shown and "clock_delta_ms" in details and "receive_to_display_ms" in shown["details"]:
                    capture_receive = float(details["clock_delta_ms"]) - (offsets["phone"][0] - offsets["glasses"][0])
                    corrected.append(capture_receive + float(shown["details"]["receive_to_display_ms"]))
            summary["capture_to_display_p50_ms"] = percentile(corrected, 50)
            summary["capture_to_display_status"] = "clock-offset corrected; inspect uncertainty"
        for endpoint, prefix in (("glasses", "glasses"), ("phone", "phone"), ("laptop", "laptop")):
            for metric in ("wlan0_rx_bytes", "wlan0_tx_bytes", "interface_rx_bytes", "interface_tx_bytes"):
                values = [float(event["metric_value"]) for event in events if event.get("event_type") == "metric" and event.get("source_endpoint") == endpoint and event.get("metric_name") == metric and event.get("metric_value") is not None]
                if len(values) >= 2:
                    delta = max(values) - min(values)
                    summary[f"{prefix}_{metric}_delta"] = delta
                    summary[f"{prefix}_{metric}_mbps"] = delta * 8 / duration / 1_000_000 if duration > 0 else None

        if received:
            start_ms = received[0]["wall_time_ms"]
            buckets: dict[int, int] = defaultdict(int)
            for row in received:
                buckets[int((row["wall_time_ms"] - start_ms) // 1000)] += row["bytes"]
            for second, byte_count in sorted(buckets.items()):
                throughput_rows.append({"run_id": config["run_id"], "scenario": config["scenario"], "network_type": config["network_type"], "second": second, "payload_mbps": byte_count * 8 / 1_000_000})

        windows = _truth_windows(events)
        predictions = _predictions(events)
        run_truth: list[str] = []
        run_predicted: list[str] = []
        stable_latencies: list[float] = []
        window_stabilities: list[float] = []
        for window in windows:
            inside = [(timestamp, label, event) for timestamp, label, event in predictions if window["start_ms"] <= timestamp <= window["end_ms"]]
            latency = stable_latency_ms([(t, label) for t, label, _ in inside], window["start_ms"], window["label"], 3)
            if latency is not None:
                stable_latencies.append(latency)
            if inside:
                counts = pd.Series([label for _, label, _ in inside]).value_counts()
                window_stabilities.append(float(counts.iloc[0] / len(inside)))
            for timestamp, label, event in inside:
                truth_all.append(window["label"])
                predicted_all.append(label)
                run_truth.append(window["label"])
                run_predicted.append(label)
                prediction_rows.append({"run_id": config["run_id"], "scenario": config["scenario"], "truth": window["label"], "predicted": label, "timestamp_ms": timestamp, "score": event.get("attributes", {}).get("score"), "inference_ms": event.get("attributes", {}).get("last_inference_ms"), "stable_correct_latency_ms": latency})
        run_matrix = confusion_counts(run_truth, run_predicted, labels)
        run_classes = class_metrics(run_matrix, labels)
        gesture_f1 = [row["f1"] for row in run_classes if row["label"] not in {"unknown", "no_hand"} and row["f1"] is not None]
        summary["gesture_macro_f1"] = float(np.mean(gesture_f1)) if gesture_f1 else None
        unknown_indices = [index for index, expected in enumerate(run_truth) if expected == "unknown"]
        summary["unknown_rejection_rate"] = float(np.mean([run_predicted[index] == "unknown" for index in unknown_indices])) if unknown_indices else None
        no_hand_indices = [index for index, expected in enumerate(run_truth) if expected == "no_hand"]
        summary["no_hand_false_detection_rate"] = float(np.mean([run_predicted[index] != "no_hand" for index in no_hand_indices])) if no_hand_indices else None
        summary["recognition_stability"] = float(np.mean(window_stabilities)) if window_stabilities else None
        summary["stable_correct_p50_ms"] = percentile(stable_latencies, 50)
        summaries.append(summary)

    summary_frame = pd.DataFrame(summaries)
    if not include_recognition:
        summary_frame = summary_frame.drop(columns=[name for name in summary_frame.columns if
            name.startswith(('gesture_', 'inference_', 'stable_correct_')) or name in
            {'unknown_rejection_rate','no_hand_false_detection_rate','recognition_stability'}])
    summary_frame.to_csv(processed / "run_summaries.csv", index=False)
    pd.DataFrame(throughput_rows).to_csv(processed / "throughput_timeseries.csv", index=False)
    if include_recognition:
        pd.DataFrame(prediction_rows).to_csv(processed / "gesture_predictions_scored.csv", index=False)
    pd.DataFrame(disruption_rows, columns=['run_id','scenario','method','start_ms','end_ms','duration_s','restored','video_recovery_after_restore_ms','received_frames_during_disruption']).to_csv(processed / 'disruption_intervals.csv', index=False)
    matrix = confusion_counts(truth_all, predicted_all, labels)
    if include_recognition:
        pd.DataFrame(matrix, index=labels, columns=labels).to_csv(processed / "gesture_confusion_matrix.csv")
    classes = pd.DataFrame(class_metrics(matrix, labels))
    if include_recognition:
        classes.to_csv(processed / "gesture_per_class.csv", index=False)
    _aggregate_runs(summary_frame).to_csv(processed / "scenario_network_summary.csv", index=False)
    _figures(figures, summary_frame, pd.DataFrame(throughput_rows), matrix, classes, labels, include_recognition)
    if skipped is not None:
        pd.DataFrame(skipped, columns=["path", "line", "error"]).to_csv(
            processed / "skipped_malformed_records.csv", index=False)
        if skipped:
            print(f"WARNING: left out {len(skipped)} malformed JSONL record(s); "
                  f"see {processed / 'skipped_malformed_records.csv'}", flush=True)


def _truth_windows(events: list[dict[str, Any]]) -> list[dict[str, Any]]:
    starts: dict[Any, tuple[float, str]] = {}
    windows: list[dict[str, Any]] = []
    for event in sorted(events, key=lambda row: row.get("wall_time_utc", "")):
        index = event.get("attributes", {}).get("prompt_index")
        if event.get("event_type") == "ground_truth_started":
            starts[index] = (_epoch_ms(event["wall_time_utc"]), str(event["metric_value"]))
        elif event.get("event_type") == "ground_truth_ended" and index in starts:
            start, label = starts.pop(index)
            windows.append({"start_ms": start, "end_ms": _epoch_ms(event["wall_time_utc"]), "label": label})
    return windows


def _event_intervals(events: list[dict[str, Any]], start_type: str, end_type: str) -> list[tuple[float, float]]:
    starts: list[float] = []
    intervals: list[tuple[float, float]] = []
    for event in sorted(events, key=lambda row: row.get("wall_time_utc", "")):
        if event.get("event_type") == start_type:
            starts.append(_epoch_ms(event["wall_time_utc"]))
        elif event.get("event_type") == end_type and starts:
            intervals.append((starts.pop(0), _epoch_ms(event["wall_time_utc"])))
    return intervals


def _predictions(events: list[dict[str, Any]]) -> list[tuple[float, str, dict[str, Any]]]:
    result = []
    for event in events:
        if event.get("event_type") != "gesture_prediction":
            continue
        label = event.get("metric_value")
        if label in (None, "multiple_hands"):
            continue
        recognition_ms = event.get("attributes", {}).get("recognition_time_unix_ms")
        timestamp = float(recognition_ms) if recognition_ms else _epoch_ms(event["wall_time_utc"])
        result.append((timestamp, str(label), event))
    return sorted(result)


def _aggregate_runs(frame: pd.DataFrame) -> pd.DataFrame:
    if frame.empty:
        return pd.DataFrame()
    metrics = [
        "payload_mbps", "sent_payload_mbps", "frame_rate_fps",
        "interarrival_jitter_ms", "stall_count", "failure_events",
        "reconnection_p50_ms", "receive_to_display_p50_ms", "inference_p50_ms",
        "gesture_macro_f1", "unknown_rejection_rate",
        "no_hand_false_detection_rate", "recognition_stability",
        "stable_correct_p50_ms", "glasses_wlan0_rx_bytes_mbps",
        "glasses_wlan0_tx_bytes_mbps", "phone_wlan0_rx_bytes_mbps",
        "phone_wlan0_tx_bytes_mbps", "laptop_interface_rx_bytes_mbps",
        "laptop_interface_tx_bytes_mbps",
    ]
    rows = []
    grouping = [c for c in ('scenario', 'network_type', 'recognition_runtime', 'disruption_method') if c in frame.columns]
    for keys, group in frame.groupby(grouping, dropna=False):
        for metric in metrics:
            if metric not in group.columns: continue
            values = pd.to_numeric(group[metric], errors="coerce").dropna()
            rows.append({**dict(zip(grouping, keys)), "metric": metric, "run_count": len(group), "available_run_count": len(values), "median": values.median() if len(values) else None, "p25": values.quantile(.25) if len(values) else None, "p75": values.quantile(.75) if len(values) else None})
    return pd.DataFrame(rows)


def _save(fig: plt.Figure, figures: Path, name: str) -> None:
    fig.tight_layout()
    fig.savefig(figures / f"{name}.png", dpi=180)
    fig.savefig(figures / f"{name}.pdf")
    plt.close(fig)


def _empty(ax: plt.Axes, title: str) -> None:
    ax.set_title(title)
    ax.text(.5, .5, "Unavailable: no qualifying real observations", ha="center", va="center", transform=ax.transAxes)
    ax.set_axis_off()


def _figures(figures: Path, summary: pd.DataFrame, throughput: pd.DataFrame, matrix: np.ndarray, classes: pd.DataFrame, labels: list[str], include_recognition: bool = True) -> None:
    sns.set_theme(style="whitegrid")
    fig, ax = plt.subplots(figsize=(10, 5))
    if throughput.empty: _empty(ax, "Application payload throughput over time")
    else: sns.lineplot(data=throughput, x="second", y="payload_mbps", hue="scenario", units="run_id", estimator=None, alpha=.55, ax=ax); ax.set(title="Application payload throughput over time", xlabel="Elapsed time (s)", ylabel="JPEG payload throughput (Mbit/s)")
    _save(fig, figures, "throughput_over_time")

    fig, ax = plt.subplots(figsize=(8, 5))
    latency = pd.to_numeric(summary.get("receive_to_display_p50_ms", pd.Series(dtype=float)), errors="coerce").dropna()
    if latency.empty: _empty(ax, "Phone receive-to-display latency")
    else: sns.histplot(latency, bins="auto", ax=ax); ax.set(title="Per-run median phone receive-to-display latency", xlabel="Latency (ms)", ylabel="Runs")
    _save(fig, figures, "latency_distribution")

    fig, ax = plt.subplots(figsize=(10, 5))
    if summary.empty: _empty(ax, "Stalls and failures by scenario")
    else:
        melted = summary.melt(id_vars=["scenario", "run_id"], value_vars=["stall_count", "failure_events"], var_name="event", value_name="count")
        sns.barplot(data=melted, x="scenario", y="count", hue="event", estimator="median", errorbar=("pi", 50), ax=ax); ax.tick_params(axis="x", rotation=25); ax.set(title="Median per-run stalls and failures", ylabel="Count")
    _save(fig, figures, "stalls_failures")

    if not include_recognition:
        return

    fig, ax = plt.subplots(figsize=(11, 9))
    if matrix.sum() == 0: _empty(ax, "Gesture confusion matrix")
    else: sns.heatmap(matrix, annot=True, fmt="d", xticklabels=[display_label(label) for label in labels], yticklabels=[display_label(label) for label in labels], cmap="Blues", ax=ax); ax.set(title="Gesture confusion matrix (verified windows only)", xlabel="Predicted", ylabel="Ground truth")
    _save(fig, figures, "gesture_confusion_matrix")

    fig, ax = plt.subplots(figsize=(10, 5))
    available = classes.dropna(subset=["f1"])
    if available.empty: _empty(ax, "Per-class gesture F1")
    else:
        available = available.assign(display_label=available["label"].map(display_label))
        sns.barplot(data=available, x="display_label", y="f1", ax=ax); ax.tick_params(axis="x", rotation=35); ax.set(title="Per-class F1", xlabel="Class", ylabel="F1", ylim=(0, 1))
    _save(fig, figures, "gesture_per_class_f1")

