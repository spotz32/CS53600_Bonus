from __future__ import annotations

import threading
import time
import uuid
from collections import deque
from dataclasses import asdict, dataclass
from pathlib import Path

import cv2
import numpy as np

from .labels import DISPLAY_NAMES, UNKNOWN_LABEL
from .landmarker import HandLandmarker
from .model import GestureModel
from .smoothing import TemporalSmoother
from .source import MjpegSource


@dataclass
class RuntimeSettings:
    stream_url: str
    recognition_fps: float = 6.0
    confidence_threshold: float = 0.55  # chosen by rotating validation over s02-s05
    smoothing_ms: int = 500
    stale_after_ms: int = 1500


@dataclass
class RuntimeStatus:
    state: str = "stopped"
    label: str = "Stopped"
    score: float | None = None
    message: str = "Configure settings, then press Start."
    inference_ms: float | None = None
    last_inference_ms: float | None = None
    prediction_sequence: int = 0
    raw_label: str | None = None
    raw_score: float | None = None
    gesture_label: str | None = None
    update_hz: float = 0.0
    stability: float | None = None
    frames_seen: int = 0
    inferences: int = 0
    last_update_unix_ms: int | None = None


class RecognitionEngine:
    def __init__(self, settings: RuntimeSettings, asset: Path, model: Path):
        self.settings = settings
        self.asset_path = asset
        self.model_path = model
        self._lock = threading.RLock()
        self._status = RuntimeStatus()
        self._latest_jpeg: bytes | None = None
        self._source: MjpegSource | None = None
        self._landmarker: HandLandmarker | None = None
        self._model: GestureModel | None = None
        self._model_error_message: str | None = None
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._paused = False
        self._smoother = TemporalSmoother(settings.smoothing_ms)
        self._recent_labels: deque[str] = deque(maxlen=20)
        self._inference_times: deque[float] = deque(maxlen=100)
        self._inference_timestamps: deque[float] = deque(maxlen=100)
        self._prediction_events: deque[dict[str, object]] = deque(maxlen=20_000)
        self._recognition_session_id = "not-started"

    def start(self) -> None:
        with self._lock:
            if self._thread and self._thread.is_alive():
                return
            self._recognition_session_id = str(uuid.uuid4())
            self._prediction_events.clear()
            self._stop.clear()
            self._paused = False
            self._status = RuntimeStatus(state="starting", label="Starting", message="Loading models…")
            self._model_error_message = None
            try:
                self._landmarker = HandLandmarker(self.asset_path, num_hands=2)
                self._model = GestureModel.load(self.model_path)
            except Exception as error:
                self._model_error_message = str(error)
                self._close_models()
            self._source = MjpegSource(self.settings.stream_url, self._source_error)
            self._source.start()
            if self._model_error_message:
                self._status = RuntimeStatus(
                    state="model_error", label="Model error",
                    message=self._model_error_message + " Live video can still be checked."
                )
            else:
                self._status = RuntimeStatus(
                    state="disconnected", label="Disconnected", message="Waiting for Part A frames…"
                )
            self._thread = threading.Thread(target=self._run, name="recognition", daemon=True)
            self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        source = self._source
        if source:
            source.stop()
        thread = self._thread
        if thread and thread.is_alive():
            thread.join(timeout=2.0)
        with self._lock:
            self._source = None
            self._thread = None
            self._latest_jpeg = None
            self._model_error_message = None
            self._smoother.clear()
            self._recent_labels.clear()
            self._close_models()
            self._status = RuntimeStatus(
                state="stopped", label="Stopped", message="Recognition stopped; frame cleared."
            )

    def pause(self) -> None:
        with self._lock:
            if not self._thread or not self._thread.is_alive():
                return
            self._paused = True
            self._smoother.clear()
            self._recent_labels.clear()
            self._set_state("paused", "Paused", None, "Recognition paused; live video continues.")

    def resume(self) -> None:
        with self._lock:
            if not self._thread or not self._thread.is_alive():
                return
            self._paused = False
            if self._model_error_message:
                self._set_state(
                    "model_error", "Model error", None, self._model_error_message
                )
            else:
                self._set_state("disconnected", "Disconnected", None, "Waiting for a fresh frame…")

    def configure(self, recognition_fps: float, threshold: float, smoothing_ms: int) -> None:
        if not 0.5 <= recognition_fps <= 30.0:
            raise ValueError("Recognition rate must be between 0.5 and 30 FPS")
        if not 0.0 <= threshold <= 1.0:
            raise ValueError("Confidence threshold must be between 0 and 1")
        if not 0 <= smoothing_ms <= 5000:
            raise ValueError("Smoothing must be between 0 and 5000 ms")
        with self._lock:
            self.settings.recognition_fps = recognition_fps
            self.settings.confidence_threshold = threshold
            self.settings.smoothing_ms = smoothing_ms
            self._smoother.configure(smoothing_ms)

    def status(self) -> dict[str, object]:
        with self._lock:
            result = asdict(self._status)
            result["settings"] = asdict(self.settings)
            result["recognition_session_id"] = self._recognition_session_id
            result["demo_only"] = bool(
                self._model and self._model.metadata.get("training_mode") == "demo_only"
            )
            return result

    def prediction_events(
        self, after_sequence: int, recognition_session_id: str | None
    ) -> dict[str, object]:
        """Return buffered inference results without silently skipping sequence gaps."""
        with self._lock:
            if recognition_session_id != self._recognition_session_id:
                after_sequence = 0
            events = [
                dict(event) for event in self._prediction_events
                if int(event["prediction_sequence"]) > after_sequence
            ]
            return {
                "recognition_session_id": self._recognition_session_id,
                "first_available_sequence": (
                    int(self._prediction_events[0]["prediction_sequence"])
                    if self._prediction_events else None
                ),
                "latest_sequence": (
                    int(self._prediction_events[-1]["prediction_sequence"])
                    if self._prediction_events else 0
                ),
                "events": events,
            }

    def latest_jpeg(self) -> bytes | None:
        with self._lock:
            return self._latest_jpeg

    def _run(self) -> None:
        generation = -1
        next_inference = 0.0
        while not self._stop.is_set():
            source = self._source
            if source is None:
                return
            generation, encoded = source.latest_after(generation)
            if encoded is None:
                with self._lock:
                    if (
                        self._status.state not in {"paused", "model_error"}
                        and self._status.last_update_unix_ms is not None
                        and int(time.time() * 1000) - self._status.last_update_unix_ms
                        > self.settings.stale_after_ms
                    ):
                        self._smoother.clear()
                        self._set_state("disconnected", "Disconnected", None, "No fresh frame.")
                self._stop.wait(0.02)
                continue
            image = cv2.imdecode(np.frombuffer(encoded.jpeg, np.uint8), cv2.IMREAD_COLOR)
            if image is None:
                continue
            with self._lock:
                self._status.frames_seen += 1
                paused = self._paused
                model_error = self._model_error_message
            now = time.monotonic()
            if paused or model_error or now < next_inference:
                if model_error and not paused:
                    with self._lock:
                        self._set_state("model_error", "Model error", None, model_error)
                self._publish_image(image)
                self._stop.wait(0.005)
                continue
            next_inference = now + 1.0 / max(0.5, self.settings.recognition_fps)
            started = time.perf_counter()
            try:
                rgb = cv2.cvtColor(image, cv2.COLOR_BGR2RGB)
                hands = self._landmarker.detect(rgb) if self._landmarker else []
                self._handle_hands(hands)
            except Exception as error:
                with self._lock:
                    self._model_error_message = str(error)
                    self._status.raw_label = None
                    self._status.raw_score = None
                    self._status.gesture_label = None
                    self._status.stability = None
                    self._set_state("model_error", "Model error", None, self._model_error_message)
                    self._smoother.clear()
            elapsed_ms = (time.perf_counter() - started) * 1000.0
            with self._lock:
                self._inference_times.append(elapsed_ms)
                self._inference_timestamps.append(time.monotonic())
                self._status.inference_ms = sum(self._inference_times) / len(self._inference_times)
                self._status.last_inference_ms = elapsed_ms
                self._status.inferences += 1
                self._status.prediction_sequence += 1
                if len(self._inference_timestamps) > 1:
                    duration = self._inference_timestamps[-1] - self._inference_timestamps[0]
                    self._status.update_hz = (
                        (len(self._inference_timestamps) - 1) / duration if duration > 0 else 0.0
                    )
                self._prediction_events.append({
                    "prediction_sequence": self._status.prediction_sequence,
                    "recognition_time_unix_ms": self._status.last_update_unix_ms,
                    "state": self._status.state,
                    "raw_label": self._status.raw_label,
                    "raw_score": self._status.raw_score,
                    "gesture_label": self._status.gesture_label,
                    "score": self._status.score,
                    "stability": self._status.stability,
                    "inference_ms": elapsed_ms,
                })
            self._publish_image(image)

    def _handle_hands(self, hands: list[dict[str, object]]) -> None:
        now_ms = int(time.time() * 1000)
        with self._lock:
            if not hands:
                self._status.raw_label = "no_hand"
                self._status.raw_score = None
                self._status.gesture_label = "no_hand"
                self._status.stability = None
                self._smoother.clear()
                self._recent_labels.clear()
                self._set_state("no_hand", "No hand detected", None, "Show one hand to the camera.")
                return
            if len(hands) > 1:
                self._status.raw_label = "multiple_hands"
                self._status.raw_score = None
                self._status.gesture_label = "multiple_hands"
                self._status.stability = None
                self._smoother.clear()
                self._recent_labels.clear()
                self._set_state(
                    "multiple_hands", "Multiple hands detected", None, "Only one hand is classified."
                )
                return
            hand = hands[0]
            prediction = self._model.predict(
                hand["landmarks"], str(hand["handedness"])
            ) if self._model else None
            if prediction is None:
                self._status.raw_label = None
                self._status.raw_score = None
                self._status.gesture_label = None
                self._status.stability = None
                self._set_state("model_error", "Model error", None, "Classifier unavailable.")
                return
            rejected = (
                prediction.label == UNKNOWN_LABEL
                or prediction.score < self.settings.confidence_threshold
            )
            candidate = UNKNOWN_LABEL if rejected else prediction.label
            self._status.raw_label = prediction.label
            self._status.raw_score = prediction.score
            smooth = self._smoother.add(now_ms, candidate, prediction.score)
            self._recent_labels.append(smooth.label)
            stability = self._recent_labels.count(smooth.label) / len(self._recent_labels)
            self._status.stability = stability
            if smooth.label == UNKNOWN_LABEL:
                self._status.gesture_label = UNKNOWN_LABEL
                self._set_state(
                    "unknown_gesture", "Unknown gesture", prediction.score,
                    "Pose rejected by class/score threshold.",
                )
            else:
                self._status.gesture_label = smooth.label
                self._set_state(
                    "recognized", DISPLAY_NAMES.get(smooth.label, smooth.label), smooth.score,
                    f"Model score (not a calibrated probability): {smooth.score:.3f}",
                )

    def _publish_image(self, image: np.ndarray) -> None:
        with self._lock:
            label = self._status.label
            score = self._status.score
            state = self._status.state
        color = (60, 220, 120) if state == "recognized" else (40, 180, 255)
        cv2.rectangle(image, (0, 0), (image.shape[1], 62), (15, 20, 30), -1)
        cv2.putText(image, label, (14, 28), cv2.FONT_HERSHEY_SIMPLEX, 0.75, color, 2)
        if score is not None:
            cv2.putText(
                image, f"model score {score:.3f}", (14, 53),
                cv2.FONT_HERSHEY_SIMPLEX, 0.52, (230, 230, 230), 1,
            )
        ok, encoded = cv2.imencode(".jpg", image, [cv2.IMWRITE_JPEG_QUALITY, 82])
        if ok:
            with self._lock:
                self._latest_jpeg = encoded.tobytes()

    def _set_state(self, state: str, label: str, score: float | None, message: str) -> None:
        self._status.state = state
        self._status.label = label
        self._status.score = score
        self._status.message = message
        self._status.last_update_unix_ms = int(time.time() * 1000)

    def _source_error(self, message: str) -> None:
        with self._lock:
            if not self._paused:
                self._smoother.clear()
                if self._model_error_message:
                    self._set_state(
                        "model_error", "Model error", None,
                        self._model_error_message + " " + message,
                    )
                else:
                    self._set_state("disconnected", "Disconnected", None, message)

    def _close_models(self) -> None:
        if self._landmarker:
            try:
                self._landmarker.close()
            except Exception:
                pass
        self._landmarker = None
        self._model = None

