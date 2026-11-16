from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path

import joblib
import numpy as np
from sklearn.metrics import classification_report, confusion_matrix, f1_score

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from gesture_app.data import classifier_rows, read_records, recording_group  # noqa: E402
from gesture_app.labels import ALL_TRAINING_LABELS, GESTURES, UNKNOWN_LABEL  # noqa: E402


def parse_args():
    result = argparse.ArgumentParser(description="Evaluate held-out Part B recordings")
    result.add_argument("--data", type=Path, default=ROOT / "data" / "raw")
    result.add_argument("--model", type=Path, default=ROOT / "models" / "gesture_classifier.joblib")
    result.add_argument("--output", type=Path, default=ROOT / "reports" / "generated")
    result.add_argument("--threshold", type=float, default=0.55)
    result.add_argument(
        "--split", choices=["validation", "test"], default="test",
        help="Tune the threshold on validation; report the frozen threshold on test once.",
    )
    return result.parse_args()


def main() -> None:
    args = parse_args()
    artifact = joblib.load(args.model)
    if artifact.get("metadata", {}).get("training_mode") == "demo_only":
        raise SystemExit("Demo-only model has no held-out test split. Live trials are supported; independent accuracy is not available.")
    estimator = artifact["estimator"]
    test_groups = set(artifact["metadata"]["split_groups"][args.split])
    if args.split == "validation":
        args.output = args.output / "validation"
    records = read_records(sorted(args.data.rglob("*.jsonl")))
    features, labels, groups, selected = classifier_rows(records)
    # Score only real recordings; synthetic derivatives would re-count the same frames.
    indices = [
        index for index, group in enumerate(groups)
        if group in test_groups and not selected[index].get("synthetic")
    ]
    if not indices:
        raise SystemExit("No rows match the model's held-out test groups")
    x = np.asarray([features[index] for index in indices], dtype=np.float32)
    truth = np.asarray([labels[index] for index in indices])
    probabilities = estimator.predict_proba(x)
    best = np.argmax(probabilities, axis=1)
    predicted = np.asarray([str(estimator.classes_[index]) for index in best])
    scores = probabilities[np.arange(len(best)), best]
    predicted[(scores < args.threshold) | (predicted == UNKNOWN_LABEL)] = UNKNOWN_LABEL

    ordered = list(ALL_TRAINING_LABELS)
    matrix = confusion_matrix(truth, predicted, labels=ordered)
    report = classification_report(
        truth, predicted, labels=ordered, output_dict=True, zero_division=0
    )
    known_mask = truth != UNKNOWN_LABEL
    unknown_mask = truth == UNKNOWN_LABEL
    no_hand_records = [
        row for row in records
        if row.get("label") == "no_hand"
        and recording_group(row) in test_groups
        and not row.get("synthetic")
    ]
    no_hand_false = sum(int(row.get("detected_hands", 0)) > 0 for row in no_hand_records)
    summary = {
        "threshold": args.threshold,
        "split": args.split,
        "split_groups": sorted(test_groups),
        "test_samples": int(len(truth)),
        "macro_f1_11_gestures": float(
            f1_score(truth[known_mask], predicted[known_mask], labels=list(GESTURES), average="macro", zero_division=0)
        ),
        "macro_f1_all_including_unknown": float(
            f1_score(truth, predicted, labels=ordered, average="macro", zero_division=0)
        ),
        "unknown_rejection_rate": float(np.mean(predicted[unknown_mask] == UNKNOWN_LABEL)) if unknown_mask.any() else None,
        "known_false_rejection_rate": float(np.mean(predicted[known_mask] == UNKNOWN_LABEL)) if known_mask.any() else None,
        "no_hand_frames": len(no_hand_records),
        "no_hand_false_detections": no_hand_false,
        "no_hand_false_detection_rate": no_hand_false / len(no_hand_records) if no_hand_records else None,
        "score_is_calibrated_probability": False,
        "classification_report": report,
    }
    args.output.mkdir(parents=True, exist_ok=True)
    (args.output / "metrics.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    with (args.output / "confusion_matrix.csv").open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(["truth/predicted", *ordered])
        for label, row in zip(ordered, matrix):
            writer.writerow([label, *row.tolist()])
    with (args.output / "predictions.csv").open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(["participant", "session", "truth", "predicted", "model_score"])
        for source_index, expected, actual, score in zip(indices, truth, predicted, scores):
            row = selected[source_index]
            writer.writerow([row.get("participant"), row.get("session"), expected, actual, float(score)])
    print(json.dumps(summary, indent=2))
    print(f"Reports written under {args.output}")


if __name__ == "__main__":
    main()

