from __future__ import annotations

import json
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import psutil
import requests

from .adb import estimate_clock, interface_counters
from .schema import EventLogger, utc_now


def _metric(logger: EventLogger, endpoint: str, name: str, value: Any, unit: str, **attrs: Any):
    logger.write(
        "metric", endpoint, "partc-monitor", metric_name=name,
        metric_value=value, unit=unit, attributes=attrs,
    )


def _iso_from_unix_ms(value: float) -> str:
    return datetime.fromtimestamp(value / 1000.0, timezone.utc).isoformat(
        timespec="milliseconds"
    ).replace("+00:00", "Z")


def monitor(run_dir: Path) -> int:
    config = json.loads((run_dir / "run_config.json").read_text(encoding="utf-8"))
    logger = EventLogger(run_dir / "events.jsonl", config["run_id"])
    stop_file = run_dir / "stop.request"
    planned = float(config["planned_duration_s"])
    phone_serial = config["devices"]["phone"]["serial"]
    glasses_serial = config["devices"]["glasses"]["serial"]
    laptop_interface = config.get("laptop_interface")
    started = time.monotonic()
    deadline = started + planned
    parta_success = partb_success = 0
    partb_predictions = 0
    parta_last_frames: int | None = None
    parta_frame_progress = False
    errors = 0
    last_prediction = 0
    last_recognition_session: str | None = None
    recognition_endpoint = config.get("recognition_runtime", "laptop")
    evaluate_recognition = recognition_endpoint != "none"
    recognition_offset = 0.0
    run_started_wall_ms = datetime.fromisoformat(
        config["started_utc"].replace("Z", "+00:00")
    ).timestamp() * 1000.0
    last_parta_sample = 0.0
    last_interface_sample = 0.0
    logger.write("run_started", "laptop", "partc-monitor", attributes={"planned_duration_s": planned})

    for endpoint, serial in (("phone", phone_serial), ("glasses", glasses_serial)):
        estimate = estimate_clock(serial)
        if estimate:
            if endpoint == "phone": recognition_offset = estimate["offset_ms"]
            logger.write("clock_offset_estimate", endpoint, "adb-midpoint", metric_name="clock_offset_ms", metric_value=estimate["offset_ms"], unit="ms_offset", attributes={"uncertainty_ms": estimate["uncertainty_ms"], "rtt_ms": estimate["rtt_ms"], "phase": "start"})
        else:
            logger.write("metric_unavailable", endpoint, "adb-midpoint", metric_name="clock_offset_ms", unit="ms_offset", attributes={"reason": "ADB unavailable or device date lacks milliseconds", "phase": "start"})

    while time.monotonic() < deadline and not stop_file.exists():
        loop_started = time.monotonic()
        now = time.monotonic()
        if now - last_parta_sample >= float(config.get("parta_poll_s", 1.0)):
            last_parta_sample = now
            try:
                response = requests.get(config["parta_status_url"], timeout=1.5)
                response.raise_for_status()
                status = response.json()
                parta_success += 1
                current_frames = int(status.get("frames", 0))
                if parta_last_frames is not None and current_frames > parta_last_frames:
                    parta_frame_progress = True
                parta_last_frames = current_frames
                logger.write("parta_status", "phone", "parta-relay", metric_name="frames_received", metric_value=status.get("frames"), unit="frames", attributes=status)
            except Exception as error:
                errors += 1
                logger.write("endpoint_error", "phone", "parta-relay", attributes={"error": str(error), "url": config["parta_status_url"]})

        if evaluate_recognition:
            try:
                params: dict[str, Any] = {"after_prediction": last_prediction}
                if last_recognition_session is not None:
                    params["recognition_session_id"] = last_recognition_session
                response = requests.get(config["partb_status_url"], params=params, timeout=1.5)
                response.raise_for_status()
                status = response.json()
                partb_success += 1
                logger.write('recognition_status', recognition_endpoint, 'partb-recognizer',
                             attributes={key: value for key, value in status.items() if key != 'prediction_buffer'})
                buffer = status.get("prediction_buffer")
                if isinstance(buffer, dict):
                    session = str(buffer.get("recognition_session_id", "unknown"))
                    if last_recognition_session is not None and session != last_recognition_session:
                        logger.write(
                            "recognition_session_changed", recognition_endpoint, "partb-recognizer",
                            attributes={"previous_session": last_recognition_session, "new_session": session},
                        )
                        last_prediction = 0
                    first_available = buffer.get("first_available_sequence")
                    if (
                        session == last_recognition_session
                        and first_available is not None
                        and int(first_available) > last_prediction + 1
                    ):
                        logger.write(
                            "prediction_buffer_gap", recognition_endpoint, "partb-recognizer",
                            metric_name="missing_predictions",
                            metric_value=int(first_available) - last_prediction - 1, unit="count",
                            attributes={"after_sequence": last_prediction, "first_available_sequence": first_available},
                        )
                    for prediction in buffer.get("events", []):
                        sequence = int(prediction["prediction_sequence"])
                        recognition_ms = prediction.get("recognition_time_unix_ms")
                        if recognition_ms is not None and recognition_endpoint == "phone":
                            recognition_ms = float(recognition_ms) - recognition_offset
                        last_prediction = max(last_prediction, sequence)
                        if recognition_ms is not None and float(recognition_ms) < run_started_wall_ms:
                            continue
                        if prediction.get("gesture_label") is not None:
                            partb_predictions += 1
                        logger.write(
                            "gesture_prediction", recognition_endpoint, "partb-recognizer",
                            frame_id=sequence,
                            metric_name="gesture_label",
                            metric_value=prediction.get("gesture_label"), unit="label",
                            attributes={
                                "recognition_session_id": session,
                                "state": prediction.get("state"),
                                "raw_label": prediction.get("raw_label"),
                                "raw_score": prediction.get("raw_score"),
                                "score": prediction.get("score"),
                                "last_inference_ms": prediction.get("inference_ms"),
                                "mean_inference_ms": status.get("inference_ms"),
                                "stability": prediction.get("stability"),
                                "recognition_time_unix_ms": recognition_ms,
                            },
                            wall_time_utc=(
                                _iso_from_unix_ms(float(recognition_ms))
                                if recognition_ms is not None else None
                            ),
                        )
                    last_recognition_session = session
                else:
                    sequence = int(status.get("prediction_sequence", status.get("inferences", 0)))
                    if sequence < last_prediction:
                        last_prediction = 0
                    if sequence > last_prediction:
                        last_prediction = sequence
                        recognition_ms = status.get("last_update_unix_ms")
                        if recognition_ms is not None and recognition_endpoint == "phone":
                            recognition_ms = float(recognition_ms) - recognition_offset
                        if recognition_ms is None or float(recognition_ms) >= run_started_wall_ms:
                            if status.get("gesture_label") is not None:
                                partb_predictions += 1
                            logger.write(
                                "gesture_prediction", recognition_endpoint, "partb-recognizer",
                                frame_id=sequence, metric_name="gesture_label",
                                metric_value=status.get("gesture_label"), unit="label",
                                attributes={
                                    "state": status.get("state"), "raw_label": status.get("raw_label"),
                                    "raw_score": status.get("raw_score"), "score": status.get("score"),
                                    "last_inference_ms": status.get("last_inference_ms"),
                                    "mean_inference_ms": status.get("inference_ms"),
                                    "stability": status.get("stability"),
                                    "recognition_time_unix_ms": recognition_ms,
                                    "collection_mode": "latest-status fallback; intermediate predictions may be unavailable",
                                },
                            )
            except Exception as error:
                errors += 1
                logger.write("endpoint_error", recognition_endpoint, "partb-recognizer", attributes={"error": str(error), "url": config["partb_status_url"]})

        now = time.monotonic()
        if now - last_interface_sample >= float(config.get("interface_poll_s", 1.0)):
            last_interface_sample = now
            for endpoint, serial in (("phone", phone_serial), ("glasses", glasses_serial)):
                counters = interface_counters(serial)
                if counters is None:
                    logger.write("metric_unavailable", endpoint, "wlan0", metric_name="interface_bytes", unit="bytes_total", attributes={"reason": "ADB/interface unavailable"})
                else:
                    for name, value in counters.items():
                        _metric(logger, endpoint, f"wlan0_{name}", value, "bytes_total", scope="whole_interface")
            if laptop_interface:
                counters = psutil.net_io_counters(pernic=True).get(laptop_interface)
                if counters:
                    _metric(logger, "laptop", "interface_rx_bytes", counters.bytes_recv, "bytes_total", interface=laptop_interface, scope="whole_interface")
                    _metric(logger, "laptop", "interface_tx_bytes", counters.bytes_sent, "bytes_total", interface=laptop_interface, scope="whole_interface")
                else:
                    logger.write("metric_unavailable", "laptop", "psutil", metric_name="interface_bytes", unit="bytes_total", attributes={"reason": f"interface {laptop_interface!r} not found"})
        remaining = max(0.0, 0.1 - (time.monotonic() - loop_started))
        time.sleep(remaining)

    active_ended = time.monotonic()
    for endpoint, serial in (("phone", phone_serial), ("glasses", glasses_serial)):
        estimate = estimate_clock(serial)
        if estimate:
            logger.write("clock_offset_estimate", endpoint, "adb-midpoint", metric_name="clock_offset_ms", metric_value=estimate["offset_ms"], unit="ms_offset", attributes={"uncertainty_ms": estimate["uncertainty_ms"], "rtt_ms": estimate["rtt_ms"], "phase": "end"})
    elapsed = active_ended - started
    outcome = (
        "failed" if parta_success == 0
        else "partial" if not parta_frame_progress or (evaluate_recognition and (partb_success == 0 or partb_predictions == 0))
        else "completed"
    )
    final = {
        "run_id": config["run_id"], "ended_utc": utc_now(), "actual_duration_s": elapsed,
        "outcome": outcome, "parta_status_samples": parta_success,
        "parta_frame_progress": parta_frame_progress,
        "evaluation_scope": "streaming_and_recognition" if evaluate_recognition else "part_a_streaming_only",
        "partb_status_samples": partb_success if evaluate_recognition else None,
        "partb_prediction_samples": partb_predictions if evaluate_recognition else None, "endpoint_errors": errors,
        "stopped_early": elapsed + 0.5 < planned,
    }
    (run_dir / "run_result.json").write_text(json.dumps(final, indent=2), encoding="utf-8")
    logger.write("run_ended", "laptop", "partc-monitor", metric_name="actual_duration", metric_value=elapsed, unit="s", attributes=final)
    return 0 if outcome != "failed" else 2

