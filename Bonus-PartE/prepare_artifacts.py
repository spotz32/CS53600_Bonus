"""Copy existing evidence and render report figures; never write into data/.

Run with the Part C Python environment. No training or raw-log cleaning occurs.
Existing derived summaries retain their original limitations and skipped-record
counts. Every copied source is fingerprinted for traceability.
"""
from pathlib import Path
import hashlib
import json
import shutil

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
OUT = Path(__file__).resolve().parent
EVIDENCE = OUT / 'evidence'
FIGURES = OUT / 'figures' / 'final'


def main():
    EVIDENCE.mkdir(exist_ok=True)
    FIGURES.mkdir(exist_ok=True)
    sources = {
        'heldout_confusion_matrix.csv': 'Bonus-PartB/reports/generated/final_test_s01/confusion_matrix.csv',
        'heldout_metrics.json': 'Bonus-PartB/reports/generated/final_test_s01/metrics.json',
        'rotating_validation.json': 'Bonus-PartB/reports/generated/rotating_validation.json',
        'augmentation_study_report.md': 'Bonus-PartC/data/kfold-5seeds-with-s06/REPORT.md',
        'augmentation_seed_scores.csv': 'Bonus-PartC/data/kfold-5seeds-with-s06/paired_seed_scores.csv',
        'historic_kpis.csv': 'Bonus-PartD/data/capture 4 partD-v2/processed/partd-v2_vs_parta/kpi_by_group.csv',
        'historic_matched_runs.csv': 'Bonus-PartD/data/capture 4 partD-v2/processed/partd-v2_vs_parta/matched_runs.csv',
        'historic_a_run_summaries.csv': 'Bonus-PartC/data/capture 1/processed/run_summaries.csv',
        'historic_d_run_summaries.csv': 'Bonus-PartD/data/capture 4 partD-v2/processed/run_summaries.csv',
        'iphone_kpis.csv': 'Bonus-PartD/data/iphone5g-campus-building-matched-PartD/processed/partd_vs_parta/kpi_by_group.csv',
        'iphone_matched_runs.csv': 'Bonus-PartD/data/iphone5g-campus-building-matched-PartD/processed/partd_vs_parta/matched_runs.csv',
        'iphone_matched_outages.csv': 'Bonus-PartD/data/iphone5g-campus-building-matched-PartD/processed/partd_vs_parta/matched_outages.csv',
        'live_gesture_summary.csv': 'Bonus-PartE/figures/parta_vs_partd/gesture_summary.csv',
        'live_gesture_summary_repeat2.csv': 'Bonus-PartD/data/gesture-repeat2-20261125-comparison/gesture_summary.csv',
        'attwifi_and_gesture_runs.csv': 'Bonus-PartE/figures/parta_vs_partd/streaming_runs.csv',
        'pal30-feasibility.json': 'Bonus-PartD/data/pal30-feasibility.json',
    }
    manifest = []
    for target, source in sources.items():
        src = ROOT / source
        shutil.copyfile(src, EVIDENCE / target)
        manifest.append({'source': source, 'copy': f'evidence/{target}',
                         'bytes': src.stat().st_size,
                         'sha256': hashlib.sha256(src.read_bytes()).hexdigest()})
    captures = [
        'capture 1', 'capture 4 partD-v2', 'attwifi-PartA', 'attwifi-PartD',
        'iphone5g-campus-building-matched-PartA', 'iphone5g-campus-building-matched-PartD',
        'gesture-PartA', 'gesture-PartD',
        'gesture-repeat2-20261125-PartA', 'gesture-repeat2-20261125-PartD',
    ]
    coverage = []
    from partc.sessions import qualifies
    for name in captures:
        root = next(ROOT / part / 'data' / name for part in ('Bonus-PartC', 'Bonus-PartD')
                    if (ROOT / part / 'data' / name).is_dir())
        plan = json.loads((root / 'session.json').read_text())
        rows = []
        for run in plan['runs']:
            folder = root / 'raw' / run['run_id']
            if not (folder / 'slot_completed.json').exists():
                continue
            result = json.loads((folder / 'run_result.json').read_text())
            if not qualifies(result, run):
                continue
            config = json.loads((folder / 'run_config.json').read_text())
            rows.append({'run_id': run['run_id'], 'duration_s': result['actual_duration_s'],
                         'runtime': run['runtime'],
                         'phone': config.get('devices', {}).get('phone', {}).get('model'),
                         'condition': run['condition']})
        # The recorded label stays as recorded; a later correction is reported beside it.
        continuation = root / 'network-continuation.json'
        correction = None
        if continuation.exists():
            note = json.loads(continuation.read_text(encoding='utf-8'))
            correction = {'actual_ssid': note.get('actual_ssid'),
                          'source': f'{root.relative_to(ROOT).as_posix()}/network-continuation.json',
                          'meaning': 'laptop Windows hotspot; AT&T Wi-Fi was only its uplink'}
        coverage.append({'capture': name, 'network': plan['network_type'],
                         'network_correction': correction,
                         'route': plan.get('actual_video_route'),
                         'setting': plan.get('setting'), 'runs': rows,
                         'qualifying_runs': len(rows),
                         'qualifying_duration_s': sum(r['duration_s'] for r in rows)})
    (EVIDENCE / 'capture_coverage.json').write_text(json.dumps(coverage, indent=2) + '\n')
    (EVIDENCE / 'source_manifest.json').write_text(json.dumps(manifest, indent=2) + '\n')

    matrix = pd.read_csv(EVIDENCE / 'heldout_confusion_matrix.csv', index_col=0)
    if matrix.to_numpy().sum() != 1633:
        raise ValueError('Unexpected held-out support; review the source before publishing.')
    labels = ['Stop', 'Fist', 'Thumb up', 'Thumb down', 'Peace', 'Point',
              'OK', 'Horns', 'I love you', 'Three', 'Four', 'Unknown']
    fig, ax = plt.subplots(figsize=(4.6, 4.0), layout='constrained')
    ax.imshow(matrix.to_numpy(), cmap='Blues')
    ax.set(xticks=np.arange(12), yticks=np.arange(12), xticklabels=labels,
           yticklabels=labels, xlabel='Predicted label', ylabel='Recorded label')
    plt.setp(ax.get_xticklabels(), rotation=55, ha='right', fontsize=9)
    plt.setp(ax.get_yticklabels(), fontsize=9)
    for (i, j), value in np.ndenumerate(matrix.to_numpy()):
        if value:
            ax.text(j, i, str(value), ha='center', va='center', fontsize=8,
                    color='white' if value > 75 else 'black')
    fig.savefig(FIGURES / 'heldout_confusion_matrix.pdf')
    fig.savefig(FIGURES / 'heldout_confusion_matrix.png', dpi=180)
    plt.close(fig)

    for src, target in [
        ('Bonus-PartD/data/iphone5g-campus-building-matched-PartD/processed/partd_vs_parta/partd_vs_parta.pdf', 'iphone_comparison.pdf'),
        ('Bonus-PartE/figures/parta_vs_partd/02_hotspot_fps_by_condition.pdf', 'attwifi_comparison.pdf'),
    ]:
        shutil.copyfile(ROOT / src, FIGURES / target)
        manifest.append({'source': src, 'copy': f'figures/final/{target}',
                         'sha256': hashlib.sha256((ROOT / src).read_bytes()).hexdigest()})
    # Inference timing for both independent gesture pairs (same metric definition).
    runs = [('Run 1', pd.read_csv(EVIDENCE / 'live_gesture_summary.csv')),
            ('Run 2', pd.read_csv(EVIDENCE / 'live_gesture_summary_repeat2.csv'))]
    fig, axes = plt.subplots(1, 2, figsize=(4.8, 2.4), layout='constrained')
    width = 0.38
    for ax, metric, title in [(axes[0], 'inference_p50_ms', 'Inference p50 (ms)'),
                              (axes[1], 'inference_p95_ms', 'Inference p95 (ms)')]:
        for offset, build, color in [(-width / 2, 'A', '#4C78A8'), (width / 2, 'D', '#F58518')]:
            values = [float(frame[frame['build'].str.replace(' ', '').str.endswith(build)][metric].iloc[0])
                      for _, frame in runs]
            bars = ax.bar(np.arange(len(runs)) + offset, values, width, color=color,
                          label=f'Part {build}')
            ax.bar_label(bars, fmt='%.0f', fontsize=8)
        ax.set_xticks(np.arange(len(runs)), [name for name, _ in runs])
        ax.set_title(title, fontsize=10)
        ax.set_ylim(0, 115)
        ax.spines[['top', 'right']].set_visible(False)
    axes[0].legend(fontsize=8, frameon=False, loc='upper left', ncols=2)
    fig.savefig(FIGURES / 'live_inference_latency.pdf')
    fig.savefig(FIGURES / 'live_inference_latency.png', dpi=180)
    plt.close(fig)
    historic = pd.read_csv(EVIDENCE / 'historic_kpis.csv')
    fig, axes = plt.subplots(1, 2, figsize=(4.8, 2.6), layout='constrained')
    for ax, group, metric, title, scale in [
        (axes[0], 'normal', 'rendered_fps', 'Normal rendered FPS', 1),
        (axes[1], 'wifi-phone', 'recovery_p50_ms', 'Phone recovery (s)', 1000),
    ]:
        values = historic[historic['group'] == group].set_index('build').loc[
            ['PartA', 'PartD-v2'], metric].to_numpy() / scale
        bars = ax.bar(['A', 'D'], values, color=['#4C78A8', '#F58518'])
        ax.bar_label(bars, fmt='%.2f', fontsize=10)
        ax.set_title(title, fontsize=10)
        ax.set_ylim(0, values.max() * 1.25)
        ax.spines[['top', 'right']].set_visible(False)
    fig.savefig(FIGURES / 'historic_comparison.pdf')
    fig.savefig(FIGURES / 'historic_comparison.png', dpi=180)
    plt.close(fig)
    (EVIDENCE / 'source_manifest.json').write_text(json.dumps(manifest, indent=2) + '\n')
    print('Copied evidence and generated held-out figure. Original inputs were read only.')


if __name__ == '__main__':
    main()
