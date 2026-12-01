from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

import joblib
import numpy as np
from sklearn.ensemble import RandomForestClassifier
from sklearn.model_selection import GroupShuffleSplit

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from gesture_app.data import classifier_rows, read_records  # noqa: E402
from gesture_app.features import FEATURE_VERSION  # noqa: E402
from gesture_app.labels import ALL_TRAINING_LABELS  # noqa: E402


def parse_args():
    result = argparse.ArgumentParser(description="Train the learned landmark classifier")
    result.add_argument("--data", type=Path, default=ROOT / "data" / "raw")
    result.add_argument("--output", type=Path, default=ROOT / "models" / "gesture_classifier.joblib")
    result.add_argument("--seed", type=int, default=536)
    result.add_argument("--trees", type=int, default=400)
    result.add_argument(
        "--demo-only", action="store_true",
        help="Train on all available samples for a live trial, without held-out evaluation",
    )
    return result.parse_args()


def main() -> None:
    args = parse_args()
    paths = sorted(args.data.rglob("*.jsonl"))
    if not paths:
        raise SystemExit(f"No JSONL recordings found under {args.data}")
    records = read_records(paths)
    features, labels, groups, _ = classifier_rows(records)
    counts = Counter(labels)
    missing = set(ALL_TRAINING_LABELS) - set(counts)
    if missing:
        raise SystemExit(f"Missing usable training labels: {sorted(missing)}")
    unique_groups = sorted(set(groups))
    if len(unique_groups) < 5 and not args.demo_only:
        raise SystemExit("Need at least 5 participant/session groups for leakage-resistant splits. Use --demo-only for an unevaluated live trial.")
    x = np.asarray(features, dtype=np.float32)
    y = np.asarray(labels)
    group_array = np.asarray(groups)

    if args.demo_only:
        train_index = np.arange(len(y))
        val_index = test_index = np.array([], dtype=int)
    else:
        first = GroupShuffleSplit(n_splits=1, test_size=0.20, random_state=args.seed)
        train_val_index, test_index = next(first.split(x, y, group_array))
        second = GroupShuffleSplit(n_splits=1, test_size=0.25, random_state=args.seed + 1)
        inner_train, inner_val = next(
            second.split(x[train_val_index], y[train_val_index], group_array[train_val_index])
        )
        train_index = train_val_index[inner_train]
        val_index = train_val_index[inner_val]
        for name, indices in (("train", train_index), ("validation", val_index), ("test", test_index)):
            present = set(y[indices])
            absent = set(ALL_TRAINING_LABELS) - present
            if absent:
                raise SystemExit(
                    f"{name} split lacks {sorted(absent)}. Collect more participant/session groups; "
                    "do not repair this by randomly splitting adjacent frames."
                )

    estimator = RandomForestClassifier(
        n_estimators=args.trees,
        class_weight="balanced_subsample",
        random_state=args.seed,
        n_jobs=-1,
        min_samples_leaf=2,
    )
    estimator.fit(x[train_index], y[train_index])
    split_groups = {
        "train": sorted(set(group_array[train_index])),
        "validation": sorted(set(group_array[val_index])),
        "test": sorted(set(group_array[test_index])),
    }
    artifact = {
        "artifact_schema": 1,
        "feature_version": FEATURE_VERSION,
        "estimator": estimator,
        "metadata": {
            "created_utc": datetime.now(timezone.utc).isoformat(),
            "seed": args.seed,
            "training_counts": dict(sorted(counts.items())),
            "split_groups": split_groups,
            "data_files": [str(path.relative_to(args.data)) for path in paths],
            "score_calibrated": False,
            "training_mode": "demo_only" if args.demo_only else "group_split",
        },
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    joblib.dump(artifact, args.output)
    split_file = args.output.with_suffix(".splits.json")
    split_file.write_text(json.dumps(split_groups, indent=2), encoding="utf-8")
    print(f"Wrote learned classifier to {args.output}")
    print(f"Wrote immutable group split record to {split_file}")
    if args.demo_only:
        print(f"DEMO ONLY: trained on {len(train_index)} samples from {len(unique_groups)} group(s).")
        print("No held-out data or accuracy estimate. Try the model live using Start-PartB.ps1.")
    else:
        print("No accuracy claim is made. Run scripts/evaluate.py on the held-out test groups.")


if __name__ == "__main__":
    main()

