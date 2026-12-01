"""Audit and run the local 20-seed original/augmented comparison with live progress."""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import hashlib
import json
from pathlib import Path
import platform
import sys
import threading
import time
import traceback

import numpy as np
import psutil

from .cross_validation import evaluate
from .schema import utc_now

PARTC = Path(__file__).resolve().parents[2]  # this part's root folder
sys.path.insert(0, str(PARTC/'partB/src'))
from gesture_app.data import read_records, recording_group
from gesture_app.labels import ALL_TRAINING_LABELS


def write_json(path, value):
    temporary = path.with_suffix('.tmp')
    temporary.write_text(json.dumps(value, indent=2), encoding='utf-8')
    temporary.replace(path)


def audit_data(data, output, excluded=('p01/s01',), k=4):
    print('Auditing provenance, exact duplicates, class coverage and file hashes...', flush=True)
    files = sorted(data.rglob('*.jsonl'))
    records = read_records(files)
    originals = {}
    errors = []
    counts = defaultdict(Counter)
    feature_hashes = defaultdict(set)
    image_hashes = defaultdict(set)
    duplicate_ids = []
    for row in records:
        if row.get('synthetic'):
            continue
        group = recording_group(row)
        if group != f"{row.get('participant')}/{row.get('session')}":
            errors.append(f'Original has inconsistent group: {row["_source"]}:{row["_line"]}')
        identity = f'{group}/{row.get("label")}/{row.get("captured_unix_ms")}'
        if identity in originals:
            duplicate_ids.append(identity)
        originals[identity] = row
    eligible = 0
    for row in records:
        group = recording_group(row)
        synthetic = bool(row.get('synthetic'))
        if synthetic:
            original = originals.get(row.get('source_sample_id'))
            if original is None:
                errors.append(f'Missing original for {row["_source"]}:{row["_line"]}')
            elif (group != recording_group(original) or row.get('label') != original.get('label')
                  or str(row.get('source_image')).replace('\\','/') != str(original.get('image')).replace('\\','/')):
                errors.append(f'Provenance mismatch: {row["_source"]}:{row["_line"]}')
        elif row.get('augmentation') or 'augmentations' in row['_source']:
            errors.append(f'Unmarked synthetic row: {row["_source"]}:{row["_line"]}')
        if row.get('label') not in ALL_TRAINING_LABELS or not row.get('landmarks'):
            continue
        eligible += 1
        kind = 'synthetic' if synthetic else 'real'
        counts[group][kind] += 1
        counts[group][kind+':'+row['label']] += 1
        landmarks = np.asarray(row['landmarks'], dtype=float)
        if landmarks.shape != (21, 3) or not np.isfinite(landmarks).all():
            errors.append(f'Invalid landmarks: {row["_source"]}:{row["_line"]}')
        digest = hashlib.sha256(json.dumps([row['landmarks'],row.get('handedness')], sort_keys=True).encode()).hexdigest()
        feature_hashes[digest].add(group)
        if not synthetic:
            raw_path = Path(str(row.get('image','')).replace('\\','/'))
            # Image paths are stored relative to the Part B root that owns data/raw.
            path = raw_path if raw_path.is_absolute() else data.resolve().parents[1]/raw_path
            if path.is_file():
                image_hashes[hashlib.sha256(path.read_bytes()).hexdigest()].add(group)
            else:
                errors.append(f'Missing original image: {path}')
    cross_features = [sorted(v) for v in feature_hashes.values() if len(v)>1]
    cross_images = [sorted(v) for v in image_hashes.values() if len(v)>1]
    if duplicate_ids:
        errors.append(f'{len(duplicate_ids)} duplicate original sample IDs')
    if cross_features or cross_images:
        errors.append('Exact sample/image duplicates cross recording groups; resolve before validation.')
    development = sorted(g for g,c in counts.items() if g not in excluded and c['real'])
    if len(development) != k:
        errors.append(f'Expected {k} development sessions for leave-one-session-out; found {development}')
    for group in development:
        absent = [label for label in ALL_TRAINING_LABELS if not counts[group]['real:'+label]]
        if absent:
            errors.append(f'{group} lacks real classes: {absent}')
    report = {'created_utc':utc_now(), 'data_root':str(data.resolve()), 'total_records':len(records),
        'eligible_landmark_records':eligible, 'counts':{g:dict(c) for g,c in counts.items()},
        'development_groups':development, 'excluded_groups':list(excluded),
        'duplicate_original_ids':duplicate_ids, 'cross_group_exact_feature_duplicates':cross_features,
        'cross_group_exact_image_duplicates':cross_images, 'errors':errors,
        'data_sha256':{str(p.resolve()):hashlib.sha256(p.read_bytes()).hexdigest() for p in files},
        'limitations':['Exact duplicate checks cannot rule out near-duplicate scenes.',
            'All current groups belong to p01; unseen-person generalization is not measured.',
            'p01/s01 has prior evaluation results and appears in deployed training metadata; it is not an untouched test.',
            'Threshold 0.55 was previously selected using these development sessions; scores are exploratory.',
            f'{k} folds over {len(development)} development sessions repeat the same held-out sessions; seeds vary forest randomness.']}
    write_json(output/'data_audit.json', report)
    if errors:
        raise ValueError('Data audit failed: '+'; '.join(errors[:8]))
    print(f'Audit passed: {eligible:,} eligible rows, {len(development)} development groups; no cross-group exact duplicates.', flush=True)
    return report


def capture_running():
    """Wait for controller cleanup/analysis as well as the current monitor."""
    roots = list((PARTC/'data').glob('*/controller.pid'))
    roots += list((PARTC/'data').glob('*/state/active_run.json'))
    legacy = PARTC/'state/active_run.json'
    if legacy.exists():
        roots.append(legacy)
    for path in roots:
        try:
            pid = int(path.read_text().strip()) if path.suffix=='.pid' else int(json.loads(path.read_text())['pid'])
            process = psutil.Process(pid)
            command = ' '.join(process.cmdline())
            if 'partc.sessions' in command or ('partc.cli' in command and 'monitor' in command):
                return True
        except (psutil.NoSuchProcess, ValueError, KeyError, FileNotFoundError):
            continue
        except psutil.AccessDenied:
            return True
    return False


class Progress:
    def __init__(self, root, total):
        self.root, self.total = root, total
        self.completed = 0
        self.reused = 0
        self.mode = 'starting'
        self.task = 'waiting'
        self.started = time.monotonic()
        self.stop = threading.Event()
        self.thread = threading.Thread(target=self.display, daemon=True)

    def display(self):
        while not self.stop.wait(1):
            elapsed = time.monotonic()-self.started
            measured=self.completed-self.reused
            eta = elapsed/measured*(self.total-self.completed) if measured else None
            filled = int(30*self.completed/self.total)
            bar = '#'*filled+'-'*(30-filled)
            remaining = f'{eta/60:.1f} min' if eta is not None else 'estimating'
            print(f'\r[{bar}] {self.completed}/{self.total} | {self.mode} | {self.task} | elapsed {elapsed/60:.1f} min | ETA {remaining}    ', end='', flush=True)

    def __call__(self, phase, info):
        self.task = f"seed {info['seed']} fold {info['fold']}"
        if phase in ('done','reused'):
            self.completed += 1
            if phase=='reused': self.reused += 1
            print(f"\n{phase}: {self.mode} {self.task}: F1={info['macro_f1']:.4f}, train={info['training_s']:.1f}s", flush=True)
        write_json(self.root/'progress.json', {'state':'running','mode':self.mode,'task':self.task,
                   'completed_fits':self.completed,'reused_fits':self.reused,'total_fits':self.total,'updated_utc':utc_now()})


def compare(root, original, augmented):
    import pandas as pd
    if original['data_sha256'] != augmented['data_sha256']:
        raise AssertionError('Dataset changed between experiments; paired results are invalid.')
    a = {(f['seed'], tuple(f['test_groups'])): f for f in original['folds']}
    b = {(f['seed'], tuple(f['test_groups'])): f for f in augmented['folds']}
    if a.keys()!=b.keys():
        raise AssertionError('Experiments have different fold memberships')
    metrics = ('macro_f1','accuracy','unknown_rejection_rate','known_false_rejection_rate',
               'training_s','classifier_single_frame_p50_ms','classifier_single_frame_p95_ms')
    phone = bool(original['folds'] and 'phone_classifier_p50_ms' in original['folds'][0])
    if phone:
        metrics += ('phone_classifier_p50_ms','phone_classifier_p95_ms','phone_macro_f1','phone_accuracy')
    rows = []
    for key, before in a.items():
        after = b[key]
        assert before['train_groups']==after['train_groups']
        assert before['test_real_frames']==after['test_real_frames']
        assert before['train_synthetic_frames']==0 and after['test_synthetic_frames']==0
        row = {'seed':key[0], 'validation_group':'|'.join(key[1])}
        for metric in metrics:
            row[metric+'_original'] = before[metric]
            row[metric+'_augmented'] = after[metric]
            row[metric+'_delta'] = (after[metric]-before[metric]
                                    if after[metric] is not None and before[metric] is not None else None)
        rows.append(row)
    frame = pd.DataFrame(rows)
    frame.to_csv(root/'paired_fold_comparison.csv', index=False)
    frame.groupby('validation_group').agg({m+'_delta':['mean','std','min','max'] for m in metrics}).to_csv(root/'session_differences.csv')
    seeds = pd.DataFrame(original['seed_scores']).merge(pd.DataFrame(augmented['seed_scores']), on='seed', suffixes=('_original','_augmented'))
    seeds['macro_f1_delta'] = seeds.macro_f1_augmented-seeds.macro_f1_original
    seeds.to_csv(root/'paired_seed_scores.csv', index=False)
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    fig, axes = plt.subplots(1,2,figsize=(12,4))
    axes[0].plot(seeds.seed,seeds.macro_f1_original,'o-',label='Original only')
    axes[0].plot(seeds.seed,seeds.macro_f1_augmented,'o-',label='Original + augmented')
    axes[0].set(xlabel='Forest seed',ylabel='Pooled out-of-fold macro F1'); axes[0].legend()
    for group, block in frame.groupby('validation_group'):
        axes[1].plot(block.seed,block.macro_f1_delta,'o-',label=group)
    axes[1].axhline(0,color='gray'); axes[1].set(xlabel='Forest seed',ylabel='Augmented minus original macro F1'); axes[1].legend()
    fig.tight_layout()
    for suffix in ('png','pdf'): fig.savefig(root/f'augmentation_comparison.{suffix}')
    plt.close(fig)
    if phone:
        fig, ax = plt.subplots(figsize=(9,4))
        for mode in ('original','augmented'):
            values=frame.groupby('seed')[f'phone_classifier_p50_ms_{mode}'].mean()
            ax.plot(values.index,values.values,'o-',label=mode)
        ax.set(xlabel='Forest seed',ylabel='Phone classifier median latency (ms), mean across folds')
        ax.legend(); fig.tight_layout()
        for suffix in ('png','pdf'): fig.savefig(root/f'phone_inference_latency.{suffix}')
        plt.close(fig)
    (root/'REPORT.md').write_text(f'''# Paired augmentation study

Completed {len(seeds)} seeds per experiment, {original['k']} held-out-session folds per seed: {len(a)+len(b)} fits.
Original-only pooled macro F1 mean: {seeds.macro_f1_original.mean():.4f}.
Augmented-training pooled macro F1 mean: {seeds.macro_f1_augmented.mean():.4f}.
Mean paired difference: {seeds.macro_f1_delta.mean():+.4f}.

Each validation fold contains original samples only. All derivatives of its
held-out session are excluded from training. p01/s01 is excluded throughout.
Per-fold/per-class metrics, confusion matrices, predictions and timing are saved
in each experiment directory. Paired tables compare identical seeds and sessions.

These are exploratory results: the fixed threshold 0.55 was selected previously
on these development sessions; p01/s01 was previously evaluated and used in the
deployed model. No new independent final test or unseen-person evaluation was
performed. Seeds repeat the same four held-out sessions; they measure
forest variability, not independent datasets. Do not interpret seed/fold
spread as an independent-sample confidence interval or choose the best seed.
Timing is host Python classifier timing, not Android end-to-end inference.
Original-only experiments precede augmented experiments, so timing may reflect
thermal/order effects. No deployed model was changed.
''', encoding='utf-8')
    if phone:
        with (root/'REPORT.md').open('a',encoding='utf-8') as handle:
            handle.write('\nAdditional phone_* columns measure production GestureForest.predict on the real Android phone via ART app_process. '
                         'These exclude feature normalization, landmark detection, camera, transfer and model load. '
                         'All validation samples are timed three times after 500 warmup predictions. '
                         'Phone/Python probabilities must agree within 1e-10 for every sample. '
                         'This is an isolated classifier benchmark, not foreground-app end-to-end latency. '
                         'USB charging and thermal/JIT state can affect results; battery and thermal snapshots are retained.\n')


def run(data, output, jobs=6, wait_for_capture=True, phone_serial=None, seed_count=5, reuse_from=None, k=4):
    if seed_count < 1: raise ValueError('At least one seed is required')
    total=seed_count*k*2
    output.mkdir(parents=True, exist_ok=False)
    config = {'created_utc':utc_now(),'seeds':list(range(536,536+seed_count)), 'k':k, 'trees':400,
              'threshold':.55,'excluded_groups':['p01/s01'],'jobs':jobs,
              'python':sys.version,'platform':platform.platform(),
              'wait_for_capture':wait_for_capture,
              'phone_serial':phone_serial,
              'timing_note':'Host-only timings; concurrent capture may affect host timings and monitoring responsiveness.' if not wait_for_capture else 'Host-only timings; not phone latency.',
              'order':['original_only','original_plus_augmented']}
    import sklearn
    config['sklearn_version']=sklearn.__version__
    write_json(output/'study_config.json',config)
    print(f'Outputs: {output.resolve()}\n{total} fits: original-only first, augmented second. Ctrl+C stops and retains completed fold checkpoints.',flush=True)
    progress = None
    try:
        while wait_for_capture and capture_running():
            write_json(output/'progress.json',{'state':'waiting_for_capture','updated_utc':utc_now(),'completed_fits':0,'total_fits':total})
            print('\rWaiting for capture controller to finish; training has not started. '+utc_now(),end='',flush=True)
            time.sleep(10)
        print('\nStarting local audit and training.' if not wait_for_capture else '\nCapture controller is idle.',flush=True)
        write_json(output/'progress.json',{'state':'auditing_data','updated_utc':utc_now(),'completed_fits':0,'total_fits':total})
        audit = audit_data(data,output,k=k)
        if reuse_from:
            prior=json.loads((reuse_from/'study_config.json').read_text())
            for key in ('k','trees','threshold','excluded_groups','jobs','phone_serial','sklearn_version'):
                if prior.get(key)!=config.get(key): raise ValueError('Reuse configuration mismatch: '+key)
            if not set(config['seeds'])<=set(prior['seeds']): raise ValueError('Requested seeds differ from prior study')
            old_audit=json.loads((reuse_from/'data_audit.json').read_text())
            if old_audit['data_sha256']!=audit['data_sha256']: raise ValueError('Data changed since prior study')
            config['reused_checkpoint_root']=str(reuse_from.resolve())
            write_json(output/'study_config.json',config)
        phone_benchmark=None
        if phone_serial:
            from .phone_benchmark import build, PhoneBenchmark
            print('Building and transferring Android classifier benchmark...',flush=True)
            phone_benchmark=PhoneBenchmark(phone_serial,build(output/'android_build'),output)
            if reuse_from:
                before=json.loads((reuse_from/'android_build/source_hashes.json').read_text())
                after=json.loads((output/'android_build/source_hashes.json').read_text())
                if before!=after: raise ValueError('Phone evaluator changed; cannot mix timing results')
        progress = Progress(output,total); progress.thread.start()
        reports=[]
        for mode, augmented in [('original_only',False),('original_plus_augmented',True)]:
            progress.mode=mode
            reports.append(evaluate(data,output/mode,k=k,seeds=config['seeds'],trees=400,threshold=.55,
                exclude_groups=['p01/s01'],include_augmented=augmented,jobs=jobs,progress=progress,
                phone_benchmark=phone_benchmark,reuse_from=reuse_from/mode if reuse_from else None))
            if reports[-1]['data_sha256'] != audit['data_sha256']:
                raise AssertionError('Dataset changed since audit; results must not be interpreted as a fixed-data comparison.')
        progress.stop.set(); progress.thread.join()
        compare(output,*reports)
        write_json(output/'progress.json',{'state':'completed','completed_fits':total,'total_fits':total,'updated_utc':utc_now()})
        print(f'\n[##############################] {total}/{total} COMPLETE\nReport: {output / "REPORT.md"}',flush=True)
    except BaseException as error:
        if progress:
            progress.stop.set(); progress.thread.join()
        write_json(output/'progress.json',{'state':'interrupted' if isinstance(error,KeyboardInterrupt) else 'failed',
                   'error':str(error),'updated_utc':utc_now(),'completed_fits':progress.completed if progress else 0,'total_fits':total})
        (output/'error.log').write_text(traceback.format_exc())
        raise


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--data',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--jobs',type=int,default=6)
    parser.add_argument('--no-wait-capture', dest='wait_for_capture', action='store_false')
    parser.add_argument('--phone-serial',help='Run and time each fold on this real Android phone')
    parser.add_argument('--seed-count',type=int,default=5)
    parser.add_argument('--reuse-from',type=Path)
    parser.add_argument('--k',type=int,default=4,help='Held-out-session folds (use 5 when s02-s06 are the development sessions)')
    args=parser.parse_args()
    run(args.data.resolve(),args.output.resolve(),args.jobs,args.wait_for_capture,args.phone_serial,args.seed_count,args.reuse_from,args.k)


if __name__=='__main__': main()
