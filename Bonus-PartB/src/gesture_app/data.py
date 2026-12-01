from __future__ import annotations

import json
from collections.abc import Iterable
from pathlib import Path

from .features import normalize_landmarks
from .labels import ALL_TRAINING_LABELS


def recording_group(record: dict[str, object]) -> str:
    """Keep synthetic derivatives with the original recording in every split."""
    source = record.get("source_group")
    if isinstance(source, str) and source:
        return source
    return f"{record.get('participant', 'unspecified')}/{record.get('session', 'unspecified')}"


def read_records(paths: Iterable[Path]) -> list[dict[str, object]]:
    records: list[dict[str, object]] = []
    for path in paths:
        with path.open("r", encoding="utf-8") as handle:
            for line_number, line in enumerate(handle, 1):
                if not line.strip():
                    continue
                try:
                    record = json.loads(line)
                except json.JSONDecodeError as error:
                    raise ValueError(f"{path}:{line_number}: {error}") from error
                record["_source"] = str(path)
                record["_line"] = line_number
                records.append(record)
    return records


def classifier_rows(records: Iterable[dict[str, object]]):
    features, labels, groups, selected = [], [], [], []
    for record in records:
        label = str(record.get("label", ""))
        landmarks = record.get("landmarks")
        if label not in ALL_TRAINING_LABELS or not landmarks:
            continue
        handedness = str(record.get("handedness", "Unknown"))
        features.append(normalize_landmarks(landmarks, handedness))
        labels.append(label)
        groups.append(recording_group(record))
        selected.append(record)
    return features, labels, groups, selected

