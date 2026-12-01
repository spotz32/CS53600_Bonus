from __future__ import annotations

from pathlib import Path

import numpy as np

from .features import landmark_objects_to_xyz


class HandLandmarker:
    """Small adapter around MediaPipe Tasks, imported lazily for testability."""

    def __init__(self, model_path: str | Path, num_hands: int = 2):
        import mediapipe as mp

        model_path = Path(model_path)
        if not model_path.is_file():
            raise FileNotFoundError(
                f"MediaPipe hand-landmarker asset not found: {model_path}. "
                "Run scripts/Setup-PartB.ps1."
            )
        options = mp.tasks.vision.HandLandmarkerOptions(
            base_options=mp.tasks.BaseOptions(model_asset_path=str(model_path)),
            running_mode=mp.tasks.vision.RunningMode.IMAGE,
            num_hands=num_hands,
            min_hand_detection_confidence=0.5,
            min_hand_presence_confidence=0.5,
            min_tracking_confidence=0.5,
        )
        self._mp = mp
        self._task = mp.tasks.vision.HandLandmarker.create_from_options(options)

    def detect(self, rgb: np.ndarray) -> list[dict[str, object]]:
        image = self._mp.Image(
            image_format=self._mp.ImageFormat.SRGB,
            data=np.ascontiguousarray(rgb),
        )
        result = self._task.detect(image)
        hands: list[dict[str, object]] = []
        for index, landmarks in enumerate(result.hand_landmarks):
            handedness = "Unknown"
            handedness_score = 0.0
            if index < len(result.handedness) and result.handedness[index]:
                category = result.handedness[index][0]
                handedness = str(category.category_name or "Unknown")
                handedness_score = float(category.score or 0.0)
            hands.append(
                {
                    "landmarks": landmark_objects_to_xyz(landmarks),
                    "handedness": handedness,
                    "handedness_score": handedness_score,
                }
            )
        return hands

    def close(self) -> None:
        self._task.close()

