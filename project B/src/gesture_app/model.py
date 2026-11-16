from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import joblib
import numpy as np

from .features import FEATURE_VERSION, normalize_landmarks
from .labels import GESTURES, UNKNOWN_LABEL


@dataclass(frozen=True)
class Prediction:
    label: str
    score: float


class GestureModel:
    def __init__(self, artifact: dict[str, Any]):
        version = artifact.get("feature_version")
        if version != FEATURE_VERSION:
            raise ValueError(
                f"Model feature version {version!r} does not match {FEATURE_VERSION!r}"
            )
        estimator = artifact.get("estimator")
        if estimator is None or not hasattr(estimator, "predict_proba"):
            raise ValueError("Model artifact has no probability-scoring estimator")
        classes = tuple(str(value) for value in estimator.classes_)
        missing = set(GESTURES) - set(classes)
        if missing:
            raise ValueError(f"Model is missing required gesture classes: {sorted(missing)}")
        if UNKNOWN_LABEL not in classes:
            raise ValueError("Model must be trained with explicit unknown examples")
        self.estimator = estimator
        self.metadata = artifact.get("metadata", {})

    @classmethod
    def load(cls, path: str | Path) -> "GestureModel":
        path = Path(path)
        if not path.is_file():
            raise FileNotFoundError(
                f"Trained classifier not found: {path}. Collect data and run train.py."
            )
        artifact = joblib.load(path)
        if not isinstance(artifact, dict):
            raise ValueError("Unexpected classifier artifact format")
        return cls(artifact)

    def predict(self, landmarks: list[list[float]], handedness: str) -> Prediction:
        features = normalize_landmarks(landmarks, handedness).reshape(1, -1)
        scores = self.estimator.predict_proba(features)[0]
        index = int(np.argmax(scores))
        return Prediction(str(self.estimator.classes_[index]), float(scores[index]))

