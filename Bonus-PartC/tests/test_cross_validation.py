import json
from pathlib import Path
import sys

import numpy as np
import pytest

from partc.cross_validation import splits, evaluate


def test_grouped_folds_are_disjoint_cover_once_and_repeat():
    groups = np.repeat(np.arange(10), 12)
    labels = np.tile(np.arange(12), 10)
    seen = []
    a = list(splits(labels, groups, 5, 536))
    b = list(splits(labels, groups, 5, 536))
    for (train, test), (_, again) in zip(a, b):
        assert not set(groups[train]) & set(groups[test])
        assert np.array_equal(test, again)
        seen.extend(test)
    assert sorted(seen)==list(range(120))
    with pytest.raises(ValueError): list(splits(labels, groups, 11, 536))


def test_cv_excludes_holdout_and_synthetic_test_frames(tmp_path):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]/'project B/src'))
    from gesture_app.labels import ALL_TRAINING_LABELS
    data = tmp_path/'data'; data.mkdir()
    records = []
    for group in range(4):
        for label in ALL_TRAINING_LABELS:
            for synthetic in (False, True):
                records.append({'participant':'p01','session':f's{group}', 'label':label,
                    'synthetic':synthetic, 'source_group':f'p01/s{group}',
                    'handedness':'Right', 'landmarks':np.random.default_rng(group).random((21,3)).tolist()})
    (data/'samples.jsonl').write_text('\n'.join(json.dumps(r) for r in records))
    output = tmp_path/'cv'
    report = evaluate(data, output, k=3, seeds=[1,2], trees=2, exclude_groups=['p01/s0'])
    assert len(report['folds'])==6
    for fold in report['folds']:
        assert 'p01/s0' not in fold['train_groups']+fold['test_groups']
        assert fold['test_real_frames']==12
        assert fold['train_frames']==48
    assert (output/'fold_scores.pdf').exists()
    with pytest.raises(FileExistsError): evaluate(data, output)


def test_original_only_and_augmented_use_identical_real_test_folds(tmp_path):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]/'project B/src'))
    from gesture_app.labels import ALL_TRAINING_LABELS
    data = tmp_path/'data'; data.mkdir()
    records=[]
    for group in range(3):
        for label in ALL_TRAINING_LABELS:
            for synthetic in (False,True):
                records.append({'participant':'p','session':str(group),'label':label,'synthetic':synthetic,
                    'source_group':f'p/{group}','handedness':'Right',
                    'landmarks':np.random.default_rng(group+int(synthetic)).random((21,3)).tolist()})
    (data/'samples.jsonl').write_text('\n'.join(json.dumps(r) for r in records))
    events=[]
    a=evaluate(data,tmp_path/'original',k=3,seeds=[1],trees=2,jobs=1,include_augmented=False,
               progress=lambda phase,info:events.append(phase))
    b=evaluate(data,tmp_path/'augmented',k=3,seeds=[1],trees=2,jobs=1)
    for original,augmented in zip(a['folds'],b['folds']):
        assert original['test_groups']==augmented['test_groups']
        assert original['test_real_frames']==augmented['test_real_frames']==12
        assert original['train_synthetic_frames']==0
        assert augmented['train_synthetic_frames']==24
        assert original['test_synthetic_frames']==augmented['test_synthetic_frames']==0
    assert events==['start','done']*3
    assert len((tmp_path/'original/completed_folds.jsonl').read_text().splitlines())==3
    from partc.paired_validation import compare
    compare(tmp_path,a,b)
    assert (tmp_path/'paired_fold_comparison.csv').exists()
    assert (tmp_path/'augmentation_comparison.pdf').exists()
    reused=[]
    resumed=evaluate(data,tmp_path/'resumed',k=3,seeds=[1],trees=2,jobs=1,
        include_augmented=False,reuse_from=tmp_path/'original',
        progress=lambda phase,info:reused.append(phase))
    assert reused==['reused']*3
    assert [r['macro_f1'] for r in resumed['folds']]==[r['macro_f1'] for r in a['folds']]


def test_audit_rejects_bad_provenance(tmp_path):
    from partc.paired_validation import audit_data
    data=tmp_path/'data'; data.mkdir()
    output=tmp_path/'output'; output.mkdir()
    (data/'samples.jsonl').write_text(json.dumps({'participant':'p','session':'aug','synthetic':True,
        'source_group':'p/s1','source_sample_id':'missing','label':'open_palm',
        'landmarks':np.ones((21,3)).tolist()}))
    with pytest.raises(ValueError,match='Missing original'):
        audit_data(data,output,k=1,excluded=())
    assert (output/'data_audit.json').exists()


def test_audit_accepts_traceable_derivatives_and_complete_classes(tmp_path):
    from partc.paired_validation import audit_data
    from gesture_app.labels import ALL_TRAINING_LABELS
    data=tmp_path/'data'; data.mkdir()
    output=tmp_path/'output'; output.mkdir()
    rows=[]
    for group in range(2):
        for i,label in enumerate(ALL_TRAINING_LABELS):
            image=tmp_path/f'{group}-{i}.jpg'; image.write_bytes(f'unique-fixture-{group}-{i}'.encode())
            original={'participant':'p','session':str(group),'label':label,'captured_unix_ms':i,
                'image':str(image),'landmarks':np.random.default_rng(group*100+i).random((21,3)).tolist()}
            rows.append(original)
            rows.append({**original,'synthetic':True,'session':f'{group}-aug','source_group':f'p/{group}',
                'source_sample_id':f'p/{group}/{label}/{i}','source_image':str(image)})
    (data/'samples.jsonl').write_text('\n'.join(json.dumps(r) for r in rows))
    result=audit_data(data,output,excluded=(),k=2)
    assert result['errors']==[]
    assert result['counts']['p/0']['real']==12
    assert result['counts']['p/0']['synthetic']==12
