"""Hold out one session as an untouched test set; tune the threshold by rotating validation.

Protocol:
  1. The --test-group session (default p01/s01) is never used for training or tuning.
  2. For each remaining session V: train on the other remaining sessions (with their
     synthetic augmentations) and score the REAL frames of V.
  3. Pool all rotation predictions; pick the threshold with the best all-label macro F1
     whose unknown rejection rate is at least --min-unknown-rejection.
  4. Train the final evaluated model on all non-test sessions and save it with
     split_groups.test = [test group], so `evaluate.py --split test` reports it once.
"""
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
from sklearn.metrics import f1_score

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from gesture_app.data import classifier_rows, read_records  # noqa: E402
from gesture_app.features import FEATURE_VERSION  # noqa: E402
from gesture_app.labels import ALL_TRAINING_LABELS, GESTURES, UNKNOWN_LABEL  # noqa: E402


def parse_args():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--data", type=Path, default=ROOT / "data" / "raw")
    p.add_argument("--test-group", default="p01/s01")
    p.add_argument("--output", type=Path, default=ROOT / "models" / "gesture_classifier_eval.joblib")
    p.add_argument("--report", type=Path, default=ROOT / "reports" / "generated" / "rotating_validation.json")
    p.add_argument("--min-unknown-rejection", type=float, default=0.90)
    p.add_argument("--seed", type=int, default=536)
    p.add_argument("--trees", type=int, default=400)
    return p.parse_args()


def forest(args):
    return RandomForestClassifier(n_estimators=args.trees, class_weight="balanced_subsample",
                                  random_state=args.seed, n_jobs=-1, min_samples_leaf=2)


def apply_threshold(classes, proba, threshold):
    best = np.argmax(proba, axis=1)
    predicted = np.asarray([str(classes[i]) for i in best])
    scores = proba[np.arange(len(best)), best]
    predicted[(scores < threshold) | (predicted == UNKNOWN_LABEL)] = UNKNOWN_LABEL
    return predicted


def metrics(truth, predicted):
    known, unknown = truth != UNKNOWN_LABEL, truth == UNKNOWN_LABEL
    return {
        "frames": int(len(truth)),
        "accuracy": float(np.mean(truth == predicted)),
        "macro_f1_11_gestures": float(f1_score(truth[known], predicted[known], labels=list(GESTURES),
                                               average="macro", zero_division=0)),
        "macro_f1_all_including_unknown": float(f1_score(truth, predicted, labels=list(ALL_TRAINING_LABELS),
                                                         average="macro", zero_division=0)),
        "unknown_rejection_rate": float(np.mean(predicted[unknown] == UNKNOWN_LABEL)) if unknown.any() else None,
        "known_false_rejection_rate": float(np.mean(predicted[known] == UNKNOWN_LABEL)) if known.any() else None,
    }


def main():
    args = parse_args()
    paths = sorted(args.data.rglob("*.jsonl"))
    features, labels, groups, selected = classifier_rows(read_records(paths))
    x = np.asarray(features, dtype=np.float32)
    y = np.asarray(labels)
    g = np.asarray(groups)
    real = np.asarray([not row.get("synthetic") for row in selected])

    all_groups = sorted(set(g))
    if args.test_group not in all_groups:
        raise SystemExit(f"Test group {args.test_group} not found in {all_groups}")
    dev_groups = [str(group) for group in all_groups if group != args.test_group]
    if len(dev_groups) < 3:
        raise SystemExit("Need at least 3 non-test sessions to rotate validation")
    for group in all_groups:
        absent = set(ALL_TRAINING_LABELS) - set(y[(g == group) & real])
        if absent:
            raise SystemExit(f"{group} lacks real frames for {sorted(absent)}")

    thresholds = [round(t, 2) for t in np.arange(0.20, 0.851, 0.05)]
    pooled_truth, pooled_proba, folds = [], [], []
    for val in dev_groups:
        train_mask = np.isin(g, [d for d in dev_groups if d != val])
        val_mask = (g == val) & real
        model = forest(args).fit(x[train_mask], y[train_mask])
        proba = model.predict_proba(x[val_mask])
        pooled_truth.append(y[val_mask])
        pooled_proba.append(proba)
        fold = {"validation_group": val, "train_groups": [d for d in dev_groups if d != val],
                "by_threshold": {str(t): metrics(y[val_mask], apply_threshold(model.classes_, proba, t))
                                 for t in thresholds}}
        folds.append(fold)
        print(f"fold validate={val}: done ({int(val_mask.sum())} real frames)", flush=True)
    classes = model.classes_  # identical label set in every fold (all labels present everywhere)
    truth = np.concatenate(pooled_truth)
    proba = np.concatenate(pooled_proba)
    pooled = {str(t): metrics(truth, apply_threshold(classes, proba, t)) for t in thresholds}

    eligible = [t for t in thresholds
                if pooled[str(t)]["unknown_rejection_rate"] >= args.min_unknown_rejection]
    if not eligible:
        raise SystemExit("No threshold meets the unknown-rejection requirement")
    chosen = max(eligible, key=lambda t: pooled[str(t)]["macro_f1_all_including_unknown"])

    print(f"\n{'thr':>5} {'acc':>6} {'F1-11':>6} {'F1-all':>6} {'unkRej':>6} {'falseRej':>8}")
    for t in thresholds:
        m = pooled[str(t)]
        mark = "  <= chosen" if t == chosen else ""
        print(f"{t:5.2f} {m['accuracy']:6.3f} {m['macro_f1_11_gestures']:6.3f} "
              f"{m['macro_f1_all_including_unknown']:6.3f} {m['unknown_rejection_rate']:6.3f} "
              f"{m['known_false_rejection_rate']:8.3f}{mark}")
    print("\nper-fold at chosen threshold:")
    for fold in folds:
        m = fold["by_threshold"][str(chosen)]
        print(f"  validate {fold['validation_group']}: acc={m['accuracy']:.3f} "
              f"F1-11={m['macro_f1_11_gestures']:.3f}")

    # Final evaluated model: all non-test sessions; the test session stays untouched.
    final_mask = np.isin(g, dev_groups)
    final = forest(args).fit(x[final_mask], y[final_mask])
    split_groups = {"train": dev_groups, "validation": dev_groups, "test": [args.test_group]}
    artifact = {
        "artifact_schema": 1,
        "feature_version": FEATURE_VERSION,
        "estimator": final,
        "metadata": {
            "created_utc": datetime.now(timezone.utc).isoformat(),
            "seed": args.seed,
            "training_counts": dict(sorted(Counter(y[final_mask]).items())),
            "split_groups": split_groups,
            "data_files": [str(path.relative_to(args.data)) for path in paths],
            "score_calibrated": False,
            "training_mode": "group_split",
            "validation_protocol": "rotating leave-one-session-out over non-test sessions",
            "selected_threshold": chosen,
        },
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    joblib.dump(artifact, args.output)
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps({
        "test_group_untouched": args.test_group, "development_groups": dev_groups,
        "selection_rule": f"max all-label macro F1 with unknown rejection >= {args.min_unknown_rejection}",
        "selected_threshold": chosen, "pooled_validation": pooled, "folds": folds,
    }, indent=2), encoding="utf-8")
    print(f"\nSelected threshold {chosen}. Final model (trained on {dev_groups}) -> {args.output}")
    print(f"Now report the untouched test once:\n  evaluate.py --model {args.output} --split test --threshold {chosen}")


if __name__ == "__main__":
    main()
