from __future__ import annotations

import math
from collections import Counter
from typing import Any, Iterable

import numpy as np


def percentile(values: Iterable[float], q: float) -> float | None:
    data = np.asarray(list(values), dtype=float)
    data = data[np.isfinite(data)]
    return float(np.percentile(data, q)) if data.size else None


def stream_metrics(
    frame_times_ms: list[float], frame_bytes: list[int], frame_ids: list[int],
    duration_s: float, stall_threshold_ms: float,
    excluded_intervals_ms: list[tuple[float, float]] | None = None,
) -> dict[str, Any]:
    raw_gaps: list[float] = []
    exclusions = excluded_intervals_ms or []
    for previous, current in zip(frame_times_ms, frame_times_ms[1:]):
        if any(start <= current and end >= previous for start, end in exclusions):
            continue
        raw_gaps.append(current - previous)
    gaps = np.asarray(raw_gaps, dtype=float)
    stalls = gaps[gaps > stall_threshold_ms]
    dropped = 0
    for previous, current in zip(frame_ids, frame_ids[1:]):
        if current > previous + 1:
            dropped += current - previous - 1
    return {
        "frames": len(frame_times_ms),
        "payload_bytes": int(sum(frame_bytes)),
        "payload_mbps": sum(frame_bytes) * 8 / duration_s / 1_000_000 if duration_s > 0 else None,
        "frame_rate_fps": len(frame_times_ms) / duration_s if duration_s > 0 else None,
        "dropped_frames": dropped,
        "interarrival_jitter_ms": float(np.std(gaps, ddof=1)) if gaps.size > 1 else None,
        "gap_p50_ms": percentile(gaps, 50),
        "gap_p95_ms": percentile(gaps, 95),
        "stall_count": int(stalls.size),
        "stall_duration_total_s": float(stalls.sum() / 1000.0),
    }


def confusion_counts(truth: list[str], predicted: list[str], labels: list[str]) -> np.ndarray:
    index = {label: position for position, label in enumerate(labels)}
    matrix = np.zeros((len(labels), len(labels)), dtype=int)
    for expected, actual in zip(truth, predicted):
        if expected in index and actual in index:
            matrix[index[expected], index[actual]] += 1
    return matrix


def class_metrics(matrix: np.ndarray, labels: list[str]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for index, label in enumerate(labels):
        true_positive = int(matrix[index, index])
        false_positive = int(matrix[:, index].sum() - true_positive)
        false_negative = int(matrix[index, :].sum() - true_positive)
        support = int(matrix[index, :].sum())
        precision = true_positive / (true_positive + false_positive) if true_positive + false_positive else None
        recall = true_positive / (true_positive + false_negative) if true_positive + false_negative else None
        if support == 0:
            f1 = None
        elif true_positive == 0:
            f1 = 0.0
        else:
            f1 = 2 * precision * recall / (precision + recall)
        rows.append({"label": label, "precision": precision, "recall": recall, "f1": f1, "support": support})
    return rows


def stable_latency_ms(
    predictions: list[tuple[float, str]], start_ms: float, expected: str, consecutive: int = 3
) -> float | None:
    streak = 0
    for timestamp, label in predictions:
        if timestamp < start_ms:
            continue
        streak = streak + 1 if label == expected else 0
        if streak >= consecutive:
            return timestamp - start_ms
    return None


def reconnection_durations_ms(
    rows: list[dict[str, Any]], failure_events: set[str], connected_event: str
) -> list[float]:
    """Pair the first failure in an outage with the next observed connection event."""
    outage_started: float | None = None
    durations: list[float] = []
    for row in sorted(rows, key=lambda item: float(item["laptop_wall_ms"])):
        event = str(row.get("event", ""))
        timestamp = float(row["laptop_wall_ms"])
        if event in failure_events and outage_started is None:
            outage_started = timestamp
        elif event == connected_event and outage_started is not None:
            durations.append(max(0.0, timestamp - outage_started))
            outage_started = None
    return durations

