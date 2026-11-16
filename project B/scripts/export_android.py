"""Export the trained forest without changing its learned thresholds or leaf scores."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import shutil
import struct
import sys

import joblib
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
from gesture_app.features import FEATURE_VERSION, normalize_landmarks
from gesture_app.data import read_records, classifier_rows


def write_text(handle, value):
    encoded = str(value).encode('ascii')
    handle.write(struct.pack('>H', len(encoded)))
    handle.write(encoded)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--model', type=Path, default=ROOT / 'models/gesture_classifier.joblib')
    parser.add_argument('--assets', type=Path, default=ROOT.parent / 'project A/phone-receiver/src/main/assets')
    parser.add_argument('--fixtures', type=Path, help='Optional binary parity fixtures using saved raw landmarks')
    args = parser.parse_args()
    artifact = joblib.load(args.model)
    if artifact['feature_version'] != FEATURE_VERSION:
        raise SystemExit('Retrain the classifier with the current feature version before exporting.')
    forest = artifact['estimator']
    if forest.n_features_in_ != 67:
        raise SystemExit('Android classifier requires the 67 direction-aware features.')
    args.assets.mkdir(parents=True, exist_ok=True)
    output = args.assets / 'gesture_forest.bin'
    with output.open('wb') as handle:
        handle.write(struct.pack('>ii', 0x43535246, 1))
        write_text(handle, FEATURE_VERSION)
        handle.write(struct.pack('>?ii', artifact['metadata'].get('training_mode') == 'demo_only', 67, len(forest.classes_)))
        for label in forest.classes_: write_text(handle, label)
        handle.write(struct.pack('>i', len(forest.estimators_)))
        for estimator in forest.estimators_:
            tree = estimator.tree_
            handle.write(struct.pack('>i', tree.node_count))
            for node in range(tree.node_count):
                handle.write(struct.pack('>iiid', int(tree.children_left[node]), int(tree.children_right[node]), int(tree.feature[node]), float(tree.threshold[node])))
                if tree.children_left[node] == -1:
                    values = tree.value[node, 0].astype(np.float64)
                    values /= values.sum()
                    handle.write(values.astype('>f8').tobytes())
    shutil.copyfile(ROOT / 'models/hand_landmarker.task', args.assets / 'hand_landmarker.task')
    metadata = {'feature_version': FEATURE_VERSION, 'classes': list(map(str, forest.classes_)),
                'trees': len(forest.estimators_), 'training': artifact['metadata']}
    (args.assets / 'gesture_model_metadata.json').write_text(json.dumps(metadata, indent=2), encoding='utf-8')
    print(f'Exported {len(forest.estimators_)} trees and {len(forest.classes_)} classes to {output}')
    if args.fixtures:
        records = read_records(sorted((ROOT / 'data/raw').rglob('*.jsonl')))
        features, _, _, rows = classifier_rows(records)
        scores = forest.predict_proba(np.asarray(features, dtype=np.float32))
        args.fixtures.parent.mkdir(parents=True, exist_ok=True)
        with args.fixtures.open('wb') as handle:
            handle.write(struct.pack('>ii', len(rows), len(forest.classes_)))
            for row, feature, score in zip(rows, features, scores):
                handle.write(np.asarray(row['landmarks'], dtype='>f4').tobytes())
                write_text(handle, row['handedness'])
                handle.write(np.asarray(feature, dtype='>f4').tobytes())
                handle.write(np.asarray(score, dtype='>f8').tobytes())
        print(f'Wrote {len(rows)} Python-to-Java parity fixtures to {args.fixtures}')


if __name__ == '__main__':
    main()
