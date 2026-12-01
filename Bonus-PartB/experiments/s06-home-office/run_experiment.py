"""Does adding the home-office session (p01/s06, with augmentations) improve the classifier?

Writes everything into this folder; the production model in ../../models is untouched.

  K-fold  Leave-one-session-out (grouped k-fold; augmentations stay with their source
          session, only real frames are scored). s01 is never used (protocol hold-out).
            old = 4 folds over s02-s05   (reproduces the README rotating validation)
            new = 5 folds over s02-s06
  E1      Home-office test: each s06 take is split at the median timestamp of its REAL
          frames. Frames (real or synthetic) at/after the cutoff are never trained on;
          the real ones are the test set.
            old        = s01-s05
            new_noaug  = s01-s05 + early s06 real frames only
            new        = s01-s05 + early s06 real + early s06 augmentations
  E2      Protocol hold-out s01:  old = s02-s05,  new = s02-s06
  Final   Demo model on s01-s06 + all augmentations -> model/

Same recipe as scripts/train.py (400-tree balanced forest, seed 536, min leaf 2) and
the frozen README threshold 0.55. All training jobs run in parallel processes.
"""
from __future__ import annotations

import json
import os
import sys
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

import joblib
import numpy as np
from joblib import Parallel, delayed
from sklearn.ensemble import RandomForestClassifier
from sklearn.metrics import confusion_matrix, f1_score, precision_recall_fscore_support

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "src"))

from gesture_app.data import classifier_rows, read_records  # noqa: E402
from gesture_app.features import FEATURE_VERSION  # noqa: E402
from gesture_app.labels import ALL_TRAINING_LABELS, GESTURES, UNKNOWN_LABEL  # noqa: E402

THRESHOLD, SEED, TREES = 0.55, 536, 400
NEW = "p01/s06"
WEAK = ("thumbs_down", "pointing_up", "rock_horns", "three_fingers", "four_fingers", "unknown")
OUT = HERE / "results"


def forest(n_jobs):
    return RandomForestClassifier(n_estimators=TREES, class_weight="balanced_subsample",
                                  random_state=SEED, n_jobs=n_jobs, min_samples_leaf=2)


def apply_threshold(classes, proba):
    best = np.argmax(proba, axis=1)
    out = np.asarray([str(classes[i]) for i in best])
    out[(proba[np.arange(len(best)), best] < THRESHOLD) | (out == UNKNOWN_LABEL)] = UNKNOWN_LABEL
    return out


def job(name, x_train, y_train, x_test, n_jobs):
    """Train one forest and return thresholded predictions (models are not shipped back)."""
    start = time.time()
    model = forest(n_jobs).fit(x_train, y_train)
    pred = apply_threshold(model.classes_, model.predict_proba(x_test))
    return name, pred, round(time.time() - start, 1)


def score(truth, pred):
    known, unk = truth != UNKNOWN_LABEL, truth == UNKNOWN_LABEL
    labels = list(ALL_TRAINING_LABELS)
    p, r, f, s = precision_recall_fscore_support(truth, pred, labels=labels, zero_division=0)
    return {
        "frames": int(len(truth)),
        "accuracy": round(float(np.mean(truth == pred)), 4),
        "macro_f1_11_gestures": round(float(f1_score(truth[known], pred[known], labels=list(GESTURES),
                                                     average="macro", zero_division=0)), 4),
        "macro_f1_all_12": round(float(f1_score(truth, pred, labels=labels, average="macro",
                                                zero_division=0)), 4),
        "unknown_rejection_rate": round(float(np.mean(pred[unk] == UNKNOWN_LABEL)), 4) if unk.any() else None,
        "known_false_rejection_rate": round(float(np.mean(pred[known] == UNKNOWN_LABEL)), 4) if known.any() else None,
        "per_class": {l: {"precision": round(float(p[i]), 3), "recall": round(float(r[i]), 3),
                          "f1": round(float(f[i]), 3), "support": int(s[i])}
                      for i, l in enumerate(labels) if s[i]},
    }


def save_confusion(name, truth, pred):
    labels = list(ALL_TRAINING_LABELS)
    m = confusion_matrix(truth, pred, labels=labels)
    lines = ["," + ",".join(labels)] + [labels[i] + "," + ",".join(map(str, row)) for i, row in enumerate(m)]
    (OUT / f"confusion_{name}.csv").write_text("\n".join(lines) + "\n", encoding="utf-8")


def main():
    OUT.mkdir(exist_ok=True)
    (HERE / "model").mkdir(exist_ok=True)
    t0 = time.time()
    paths = sorted((ROOT / "data" / "raw").rglob("*.jsonl"))
    feats, labels, groups, recs = classifier_rows(read_records(paths))
    x, y, g = np.asarray(feats, dtype=np.float32), np.asarray(labels), np.asarray(groups)
    real = np.asarray([not r.get("synthetic") for r in recs])
    t = np.asarray([float(r.get("captured_unix_ms") or 0) for r in recs])
    in_ = lambda *grps: np.isin(g, list(grps))  # noqa: E731
    s = {i: f"p01/s0{i}" for i in range(1, 7)}

    # E1 time split: cutoff = median timestamp of each label's REAL s06 frames; synthetic
    # copies inherit their source timestamp, so they fall on the same side as their source.
    s06_late = np.zeros(len(y), bool)
    for label in set(y[g == NEW]):
        real_t = np.sort(t[(g == NEW) & (y == label) & real])
        cutoff = real_t[len(real_t) // 2]
        s06_late |= (g == NEW) & (y == label) & (t >= cutoff)
    s06_early = (g == NEW) & ~s06_late
    e1_test = s06_late & real
    old_all = in_(s[1], s[2], s[3], s[4], s[5])

    jobs = {}  # name -> (train_mask, test_mask)
    for k, sessions in (("old", (2, 3, 4, 5)), ("new", (2, 3, 4, 5, 6))):
        for held in sessions:
            train = in_(*[s[i] for i in sessions if i != held])
            jobs[f"kfold_{k}_heldout_s0{held}"] = (train, (g == s[held]) & real)
    jobs["E1_old"] = (old_all, e1_test)
    jobs["E1_new_noaug"] = (old_all | (s06_early & real), e1_test)
    jobs["E1_new"] = (old_all | s06_early, e1_test)
    jobs["E2_old"] = (in_(s[2], s[3], s[4], s[5]), (g == s[1]) & real)
    jobs["E2_new"] = (in_(s[2], s[3], s[4], s[5], s[6]), (g == s[1]) & real)

    cpus = os.cpu_count() or 4
    workers = min(len(jobs), max(2, cpus // 2))
    per_job = max(1, cpus // workers)
    print(f"{len(y)} rows ({int(real.sum())} real). Running {len(jobs)} trainings, "
          f"{workers} in parallel x {per_job} threads ...", flush=True)
    done = Parallel(n_jobs=workers, verbose=5)(
        delayed(job)(name, x[tr], y[tr], x[te], per_job) for name, (tr, te) in jobs.items())
    preds = {name: pred for name, pred, _ in done}
    timing = {name: sec for name, _, sec in done}

    results = {"created_utc": datetime.now(timezone.utc).isoformat(), "threshold": THRESHOLD,
               "rows_total": int(len(y)), "rows_real": int(real.sum()),
               "s06_real_frames_by_label": dict(sorted(Counter(y[(g == NEW) & real]).items())),
               "s06_synthetic_frames": int(((g == NEW) & ~real).sum()),
               "train_seconds": timing}
    for name, (_, te) in jobs.items():
        results[name] = score(y[te], preds[name])
        if not name.startswith("kfold"):
            save_confusion(name, y[te], preds[name])

    for k, sessions in (("old", (2, 3, 4, 5)), ("new", (2, 3, 4, 5, 6))):
        names = [f"kfold_{k}_heldout_s0{i}" for i in sessions]
        f1s = [results[n]["macro_f1_11_gestures"] for n in names]
        accs = [results[n]["accuracy"] for n in names]
        truth = np.concatenate([y[jobs[n][1]] for n in names])
        pooled = np.concatenate([preds[n] for n in names])
        results[f"kfold_{k}_summary"] = {
            "folds": len(names),
            "macro_f1_11_mean": round(float(np.mean(f1s)), 4), "macro_f1_11_std": round(float(np.std(f1s)), 4),
            "accuracy_mean": round(float(np.mean(accs)), 4), "accuracy_std": round(float(np.std(accs)), 4),
            "pooled": score(truth, pooled),
        }
        save_confusion(f"kfold_{k}_pooled", truth, pooled)

    print("Final: training demo model on s01-s06 + augmentations ...", flush=True)
    final = forest(-1).fit(x, y)
    artifact = {
        "artifact_schema": 1, "feature_version": FEATURE_VERSION, "estimator": final,
        "metadata": {
            "created_utc": results["created_utc"], "seed": SEED,
            "training_counts": dict(sorted(Counter(labels).items())),
            "split_groups": {"train": sorted(set(groups)), "validation": [], "test": []},
            "data_files": [str(p.relative_to(ROOT / "data" / "raw")) for p in paths],
            "score_calibrated": False, "training_mode": "demo_only",
            "note": "experiment s06-home-office: s01-s06 + augmentations demo model",
        },
    }
    joblib.dump(artifact, HERE / "model" / "gesture_classifier.joblib")
    (HERE / "model" / "gesture_classifier.splits.json").write_text(
        json.dumps(artifact["metadata"]["split_groups"], indent=2), encoding="utf-8")
    results["total_minutes"] = round((time.time() - t0) / 60, 1)
    (OUT / "results.json").write_text(json.dumps(results, indent=2), encoding="utf-8")

    hdr = f"{'':32s} frames   acc  F1-11  F1-12  unkRej knownFR"
    line = lambda n, r: (f"{n:32s} {r['frames']:6d} {r['accuracy']:.3f}  {r['macro_f1_11_gestures']:.3f}  "  # noqa: E731
                         f"{r['macro_f1_all_12']:.3f}  {r['unknown_rejection_rate']}  {r['known_false_rejection_rate']}")
    print("\n" + hdr)
    for n in [k for k in jobs if k.startswith("kfold")] + ["E1_old", "E1_new_noaug", "E1_new", "E2_old", "E2_new"]:
        print(line(n, results[n]))
    for k in ("old", "new"):
        r = results[f"kfold_{k}_summary"]
        print(f"kfold {k} ({r['folds']} folds): macro F1-11 {r['macro_f1_11_mean']:.3f} +/- {r['macro_f1_11_std']:.3f}, "
              f"acc {r['accuracy_mean']:.3f} +/- {r['accuracy_std']:.3f}; pooled: {line('', r['pooled']).strip()}")
    print("\nWeak-class F1 on home-office late half (old / new_noaug / new):")
    for l in WEAK:
        print(f"  {l:14s} " + " / ".join(str(results[n]["per_class"].get(l, {}).get("f1"))
                                        for n in ("E1_old", "E1_new_noaug", "E1_new")))
    print(f"\nTotal {results['total_minutes']} min")


if __name__ == "__main__":
    main()
