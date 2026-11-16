"""Repeated grouped k-fold validation of the Part B forest, without deploying a model."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import sys
import time
import shutil

import numpy as np
from sklearn.ensemble import RandomForestClassifier
from sklearn.metrics import accuracy_score, classification_report, confusion_matrix, f1_score
from sklearn.model_selection import StratifiedGroupKFold


def splits(labels, groups, k, seed):
    if k < 2 or k > len(set(groups)):
        raise ValueError(f'k={k} requires at least k independent groups; found {len(set(groups))}. Collect more sessions or lower k.')
    return StratifiedGroupKFold(n_splits=k, shuffle=True, random_state=seed).split(
        np.zeros(len(labels)), labels, groups)


def checkpoint_rows(path):
    if not path.exists(): return []
    rows=[]
    lines=path.read_text(encoding='utf-8').splitlines()
    for index,line in enumerate(lines):
        try: rows.append(json.loads(line))
        except json.JSONDecodeError:
            if index != len(lines)-1: raise
    return rows


def persist_fold(output, metrics, predictions):
    with (output/'completed_folds.jsonl').open('a', encoding='utf-8') as handle:
        handle.write(json.dumps(metrics)+'\n')
    with (output/'predictions_checkpoint.jsonl').open('a', encoding='utf-8') as handle:
        for prediction in predictions: handle.write(json.dumps(prediction)+'\n')


def evaluate(data, output, k=5, seeds=(536, 537, 538), trees=400, threshold=.5,
             group_by='session', exclude_groups=(), include_augmented=True, jobs=-1,
             progress=None, phone_benchmark=None, reuse_from=None):
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]/'project B/src'))
    from gesture_app.data import classifier_rows, read_records
    from gesture_app.labels import ALL_TRAINING_LABELS, UNKNOWN_LABEL
    from gesture_app.features import FEATURE_VERSION
    if not 0 <= threshold <= 1 or trees < 1 or not seeds or len(set(seeds)) != len(seeds):
        raise ValueError('Require threshold in [0,1], positive trees, and distinct seeds.')
    if output.exists():
        raise FileExistsError('Choose a new validation output directory; existing evidence is preserved.')
    paths = sorted(data.rglob('*.jsonl'))
    features, labels, groups, selected = classifier_rows(read_records(paths))
    if not features:
        raise ValueError('No labeled landmark records found; streaming traces are not model training data.')
    x, y, source = np.asarray(features, dtype=np.float32), np.asarray(labels), np.asarray(groups)
    if any('unspecified' in g for g in source):
        raise ValueError('Every recording needs a real participant and session/source_group.')
    g = np.asarray([v.split('/')[0] for v in source]) if group_by == 'participant' else source.copy()
    real = np.asarray([not r.get('synthetic', False) for r in selected])
    keep = ~np.isin(source, exclude_groups)
    # Participant holdouts exclude all sessions and derivatives of that participant.
    if group_by == 'participant':
        keep &= ~np.isin(g, [v.split('/')[0] for v in exclude_groups])
    x, y, g, real = x[keep], y[keep], g[keep], real[keep]
    real_indices = np.flatnonzero(real)
    all_labels = list(ALL_TRAINING_LABELS)
    output.mkdir(parents=True)
    folds, predictions = [], []
    saved={}
    saved_predictions={}
    if reuse_from:
        saved={(r['seed'],r['fold']):r for r in checkpoint_rows(reuse_from/'completed_folds.jsonl')}
        for row in checkpoint_rows(reuse_from/'predictions_checkpoint.jsonl'):
            saved_predictions.setdefault((row['seed'],row['fold']),[]).append(row)
    for seed in seeds:
        for fold, (train_real, test_real) in enumerate(splits(y[real], g[real], k, seed), 1):
            train_groups = set(g[real_indices[train_real]])
            test_groups = set(g[real_indices[test_real]])
            train = np.flatnonzero(np.isin(g, list(train_groups)) & (True if include_augmented else real))
            test = real_indices[test_real]
            assert not train_groups & test_groups
            assert real[test].all()
            if not include_augmented:
                assert real[train].all()
            absent = set(all_labels)-set(y[train])
            if absent:
                raise ValueError(f'Seed {seed}, fold {fold}: training lacks {sorted(absent)}; collect more diverse groups or lower k.')
            old=saved.get((seed,fold)); old_predictions=saved_predictions.get((seed,fold),[])
            if old and len(old_predictions)==len(test):
                valid=(old['train_groups']==sorted(train_groups) and old['test_groups']==sorted(test_groups)
                    and old['train_real_frames']==int(real[train].sum())
                    and old['train_synthetic_frames']==int((~real[train]).sum())
                    and {r['record_index'] for r in old_predictions}==set(map(int,test))
                    and all(r['truth']==str(y[r['record_index']]) and r['group']==str(g[r['record_index']]) for r in old_predictions))
                if not valid: raise ValueError('Checkpoint does not match this fold')
                if phone_benchmark:
                    source=reuse_from/'phone'/f'seed-{seed}-fold-{fold}'
                    if not (source/'summary.json').exists() or 'phone_classifier_p50_ms' not in old:
                        raise ValueError('Missing completed phone benchmark for reused fold')
                    shutil.copytree(source,output/'phone'/source.name)
                old={**old,'reused_from':str(reuse_from.resolve())}
                folds.append(old); predictions.extend(old_predictions)
                persist_fold(output,old,old_predictions)
                if progress: progress('reused',old)
                continue
            if progress:
                progress('start', {'seed': seed, 'fold': fold, 'test_groups': sorted(test_groups)})
            model = RandomForestClassifier(n_estimators=trees, min_samples_leaf=2,
                class_weight='balanced_subsample', random_state=seed, n_jobs=jobs)
            start = time.perf_counter(); model.fit(x[train], y[train]); training_s = time.perf_counter()-start
            model.predict_proba(x[test[:1]])  # warmup excluded
            start = time.perf_counter(); proba = model.predict_proba(x[test]); prediction_s = time.perf_counter()-start
            best = proba.argmax(axis=1)
            predicted = model.classes_[best].copy()
            predicted[proba[np.arange(len(test)), best] < threshold] = UNKNOWN_LABEL
            latency = []
            for index in test[:min(100, len(test))]:
                start = time.perf_counter(); model.predict_proba(x[index:index+1]); latency.append((time.perf_counter()-start)*1000)
            known = y[test] != UNKNOWN_LABEL; unknown = ~known
            metrics = {'seed': seed, 'fold': fold, 'train_groups': sorted(train_groups),
                'test_groups': sorted(test_groups), 'train_frames': len(train), 'test_real_frames': len(test),
                'train_real_frames': int(real[train].sum()),
                'train_synthetic_frames': int((~real[train]).sum()), 'test_synthetic_frames': 0,
                'missing_test_labels': sorted(set(all_labels)-set(y[test])),
                'accuracy': accuracy_score(y[test], predicted),
                'macro_f1': f1_score(y[test], predicted, labels=all_labels, average='macro', zero_division=0),
                'unknown_rejection_rate': float(np.mean(predicted[unknown]==UNKNOWN_LABEL)) if unknown.any() else None,
                'known_false_rejection_rate': float(np.mean(predicted[known]==UNKNOWN_LABEL)) if known.any() else None,
                'training_s': training_s, 'batch_prediction_frames_per_s': len(test)/prediction_s,
                'classifier_single_frame_p50_ms': float(np.percentile(latency, 50)),
                'classifier_single_frame_p95_ms': float(np.percentile(latency, 95)),
                'per_class': classification_report(y[test], predicted, labels=all_labels, output_dict=True, zero_division=0),
                'confusion_matrix': confusion_matrix(y[test], predicted, labels=all_labels).tolist()}
            if phone_benchmark:
                metrics.update(phone_benchmark(model, x[test], y[test], seed, fold, output, threshold))
            folds.append(metrics)
            predictions.extend({'seed': seed, 'fold': fold, 'group': str(g[i]),
                                'record_index': int(i), 'truth': str(y[i]), 'predicted': str(p)}
                               for i, p in zip(test, predicted))
            # Persist each completed fold before beginning the next fit.
            persist_fold(output,metrics,predictions[-len(test):])
            if progress:
                progress('done', metrics)
    report = {'protocol': 'repeated stratified group k-fold; real test frames; synthetic training only',
        'k': k, 'seeds': list(seeds), 'group_by': group_by, 'excluded_groups': list(exclude_groups),
        'threshold_fixed_before_cv': threshold, 'trees': trees, 'feature_version': FEATURE_VERSION,
        'include_augmented_training': include_augmented, 'jobs': jobs,
        'data_sha256': {str(p.resolve()): hashlib.sha256(p.read_bytes()).hexdigest() for p in paths},
        'limitations': ['Repeated folds reuse data; fold spread is not an independent-sample confidence interval.',
            'This evaluates retraining the model recipe; it does not cross-validate the already deployed weights.',
            'Threshold/hyperparameters must be fixed beforehand; use nested CV for tuning.',
            'Classifier timing excludes camera, network, landmark detection and temporal smoothing.',
            'No-hand frames without landmarks are excluded here; evaluate them in field gesture prompts.',
            'Session grouping measures new sessions; participant grouping measures unseen people.',
            'Keep a final test recording untouched and pass it through --exclude-group.'], 'folds': folds}
    report['seed_scores'] = []
    for seed in seeds:
        rows = [r for r in predictions if r['seed']==seed]
        report['seed_scores'].append({'seed': seed, 'macro_f1': f1_score(
            [r['truth'] for r in rows], [r['predicted'] for r in rows],
            labels=all_labels, average='macro', zero_division=0)})
    (output/'report.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
    import pandas as pd
    pd.DataFrame(predictions).to_csv(output/'out_of_fold_predictions.csv', index=False)
    pd.DataFrame([{key: value for key, value in f.items() if not isinstance(value, (list, dict))}
                  for f in folds]).to_csv(output/'fold_metrics.csv', index=False)
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    fig, ax = plt.subplots(figsize=(8, 4))
    for seed in seeds:
        subset = [f for f in folds if f['seed']==seed]
        ax.plot([f['fold'] for f in subset], [f['macro_f1'] for f in subset], 'o-', label=str(seed))
    ax.set(xlabel='Held-out group fold', ylabel='Macro F1 (including unknown)', ylim=(0, 1))
    ax.legend(title='Seed'); fig.tight_layout()
    for extension in ('png', 'pdf'):
        fig.savefig(output/f'fold_scores.{extension}')
    plt.close(fig)
    return report


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--data', type=Path, required=True); p.add_argument('--output', type=Path, required=True)
    p.add_argument('--k', type=int, default=5); p.add_argument('--seeds', type=int, nargs='+', default=[536,537,538])
    p.add_argument('--trees', type=int, default=400); p.add_argument('--threshold', type=float, default=.5)
    p.add_argument('--group-by', choices=['session','participant'], default='session')
    p.add_argument('--exclude-group', dest='exclude_groups', action='append', default=[])
    p.add_argument('--original-only', dest='include_augmented', action='store_false')
    p.add_argument('--jobs', type=int, default=-1)
    args = vars(p.parse_args()); evaluate(**args)


if __name__ == '__main__':
    main()
