"""Compare a Part D replay capture against the Part A baseline (capture 1).

Only runs completed in BOTH captures under the same run_id are compared, so each
Part D run faces the identical fault schedule as its Part A counterpart. The KPIs
are the ones Part D targets (see README.md):

  * outage recovery: recovered outages and video_recovery_after_restore_ms
  * smoothness: frames, frame_rate_fps, rendered_fps, stall time, gap p95
  * cost of 30 FPS: payload_mbps, sender encode_ms, Part D LINK_STATS RTT

Usage (from the Bonus-PartD folder, after both captures have been analyzed):
  .venv/Scripts/python.exe scripts/compare_partd.py \
      --baseline "data/capture 1" --partd "data/capture 3 partD"
"""
from __future__ import annotations

import argparse
import json
import re
from datetime import datetime
from pathlib import Path

import pandas as pd

RUN_METRICS = ['frames', 'frame_rate_fps', 'rendered_fps', 'payload_mbps',
               'stall_count', 'stall_duration_total_s', 'gap_p95_ms',
               'receive_to_display_p50_ms', 'receive_to_display_p95_ms']


def ts(text: str) -> float:
    return datetime.fromisoformat(text.replace('Z', '+00:00')).timestamp() * 1000


def completed_runs(root: Path) -> pd.DataFrame:
    plan = json.loads((root / 'session.json').read_text(encoding='utf-8'))
    rows = []
    for row in plan['runs']:
        run_dir = root / 'raw' / row['run_id']
        if not (run_dir / 'slot_completed.json').exists():
            continue
        rows.append({'run_id': row['run_id'], 'condition': row['condition'],
                     'runtime': row['runtime'], 'wifi_target': row.get('wifi_target') or ''})
    frame = pd.DataFrame(rows, columns=['run_id', 'condition', 'runtime', 'wifi_target'])
    frame['group'] = frame.apply(
        lambda r: r.condition if not r.wifi_target else f'{r.condition}-{r.wifi_target}', axis=1)
    return frame


MALFORMED: list[str] = []  # 'path:line' of every unreadable events.jsonl record left out


def run_window(run_dir: Path) -> tuple[float, float] | None:
    start = end = None
    path = run_dir / 'events.jsonl'
    for number, line in enumerate(path.read_text(encoding='utf-8').splitlines(), 1):
        if not line.strip():
            continue
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            # Interleaved writes left a few truncated lines; skip and report them, never repair.
            MALFORMED.append(f'{path}:{number}')
            continue
        if event['event_type'] == 'run_started':
            start = ts(event['wall_time_utc'])
        elif event['event_type'] == 'run_ended':
            end = ts(event['wall_time_utc'])
    return (start, end) if start and end else None


def sender_stats(run_dir: Path) -> dict:
    """Encode time, tier share and (Part D only) ACK RTT from the glasses CSVs in the run window."""
    window = run_window(run_dir)
    out = {'encode_p50_ms': None, 'encode_p95_ms': None, 'rtt_ewma_p50_ms': None,
           'rtt_ewma_p95_ms': None, 'tier_high_share': None, 'sender_build': 'PartA',
           'sender_variant': '', 'reconnects': 0, 'resume_to_high_p50_ms': None}
    if not window:
        return out
    frames, starts = [], []
    for csv in (run_dir / 'device_logs').rglob('glasses-sender-*.csv'):
        try:
            data = pd.read_csv(csv, dtype={'detail': str})
        except Exception:
            continue
        if not {'wall_time_ms', 'event', 'detail'} <= set(data.columns):
            continue
        data['wall_time_ms'] = pd.to_numeric(data.wall_time_ms, errors='coerce')
        # The runner restarts the app shortly before the monitor's run window opens.
        starts.append(data[(data.event == 'APP_STARTED') & (data.wall_time_ms >= window[0] - 60_000)
                           & (data.wall_time_ms <= window[1])])
        frames.append(data[(data.wall_time_ms >= window[0]) & (data.wall_time_ms <= window[1])])
    if not frames:
        return out
    log = pd.concat(frames).drop_duplicates()
    detail = log['detail'].fillna('')
    started = pd.concat(starts)['detail'].fillna('') if starts else pd.Series(dtype=str)
    if started.str.contains('build=PartD').any() or (log.event == 'LINK_STATS').any():
        out['sender_build'] = 'PartD'
    variants = started.str.extract(r'variant=([\w-]+)')[0].dropna()
    out['sender_variant'] = ';'.join(sorted(set(variants)))
    # Time from each post-failure reconnect until the stream is back at the 30 FPS tier.
    log = log.sort_values('wall_time_ms')
    resume_ms, waiting_since = [], None
    for row in log[log.event.isin(['CONNECTED', 'QUALITY_CHANGED'])].itertuples():
        text = str(row.detail)
        if row.event == 'CONNECTED' and 'after_failure=true' in text:
            if 'tier=HIGH' in text:
                resume_ms.append(0.0)
            else:
                waiting_since = row.wall_time_ms
        elif row.event == 'QUALITY_CHANGED' and waiting_since is not None and re.search(r'->HIGH\b', text):
            resume_ms.append(row.wall_time_ms - waiting_since)
            waiting_since = None
    out['reconnects'] = len(resume_ms) + (waiting_since is not None)
    if resume_ms:
        out['resume_to_high_p50_ms'] = float(pd.Series(resume_ms).median())

    def field(series, name):
        return pd.to_numeric(series.str.extract(re.escape(name) + r'=([0-9.]+)')[0], errors='coerce').dropna()

    sent = detail[log.event == 'FRAME_SENT']
    encode = field(sent, 'encode_ms')
    if len(encode):
        out['encode_p50_ms'], out['encode_p95_ms'] = encode.median(), encode.quantile(.95)
    tiers = sent.str.extract(r'tier=([A-Z]+)')[0].dropna()
    if len(tiers):
        out['tier_high_share'] = (tiers == 'HIGH').mean()
    rtt = field(detail[log.event == 'LINK_STATS'], 'rtt_ewma_ms')
    if len(rtt):
        out['rtt_ewma_p50_ms'], out['rtt_ewma_p95_ms'] = rtt.median(), rtt.quantile(.95)
    return out


def load(root: Path, label: str, run_ids: set[str]) -> tuple[pd.DataFrame, pd.DataFrame]:
    summary_path = root / 'processed' / 'run_summaries.csv'
    if not summary_path.exists():
        raise SystemExit(f'{summary_path} is missing. Analyze the capture first:\n'
                         f'  python -m partc.sessions analyze --root "{root}" --skip-malformed')
    summaries = pd.read_csv(summary_path)
    summaries = summaries[summaries.run_id.isin(run_ids)][['run_id'] + RUN_METRICS]
    sender = pd.DataFrame([{'run_id': r, **sender_stats(root / 'raw' / r)} for r in sorted(run_ids)])
    runs = summaries.merge(sender, on='run_id', how='left').assign(build=label)
    path = root / 'processed' / 'disruption_intervals.csv'
    outages = pd.read_csv(path) if path.exists() else pd.DataFrame(columns=['run_id'])
    outages = outages[outages.run_id.isin(run_ids)].assign(build=label)
    return runs, outages


def markdown(frame: pd.DataFrame) -> str:
    cells = [[str(c) for c in frame.columns]] + [['' if pd.isna(v) else str(v) for v in row]
                                                 for row in frame.itertuples(index=False)]
    rows = ['| ' + ' | '.join(r) + ' |' for r in cells]
    return '\n'.join([rows[0], '|' + '---|' * len(frame.columns)] + rows[1:])


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--baseline', type=Path, required=True)
    parser.add_argument('--partd', type=Path, required=True)
    parser.add_argument('--output', type=Path, help='default: <partd>/processed/partd_vs_parta')
    parser.add_argument('--labels', nargs=2, default=['PartA', 'PartD'], metavar=('BASE', 'NEW'))
    parser.add_argument('--expect-variant', default='',
                        help='warn if new-build sender logs lack this APP_STARTED variant tag')
    args = parser.parse_args()
    base_label, new_label = args.labels
    output = args.output or args.partd / 'processed' / f'{new_label}_vs_{base_label}'.lower()
    output.mkdir(parents=True, exist_ok=True)

    base_plan, partd_plan = completed_runs(args.baseline), completed_runs(args.partd)
    matched = base_plan.merge(partd_plan[['run_id']], on='run_id')
    if matched.empty:
        raise SystemExit('No run_id completed in both captures; nothing to compare.')
    ids = set(matched.run_id)
    base_runs, base_out = load(args.baseline, base_label, ids)
    d_runs, d_out = load(args.partd, new_label, ids)
    groups = matched.set_index('run_id')[['group', 'runtime']]
    runs = pd.concat([base_runs, d_runs]).join(groups, on='run_id')
    outages = pd.concat([base_out, d_out]).join(groups, on='run_id')
    runs.to_csv(output / 'matched_runs.csv', index=False)
    outages.to_csv(output / 'matched_outages.csv', index=False)

    numeric = RUN_METRICS + ['encode_p50_ms', 'encode_p95_ms', 'tier_high_share', 'rtt_ewma_p50_ms',
                             'resume_to_high_p50_ms']
    table = runs.groupby(['group', 'build'])[numeric].median()
    table.insert(0, 'runs', runs.groupby(['group', 'build']).size())
    if not outages.empty:
        recovered = outages.video_recovery_after_restore_ms.notna()
        table = table.join(outages.assign(recovered=recovered).groupby(['group', 'build']).agg(
            outages=('run_id', 'size'), outages_recovered=('recovered', 'sum'),
            recovery_p50_ms=('video_recovery_after_restore_ms', 'median'),
            recovery_p95_ms=('video_recovery_after_restore_ms', lambda s: s.quantile(.95))))
    table = table.round(2)
    table.to_csv(output / 'kpi_by_group.csv')

    wrong_build = sorted(d_runs.loc[d_runs.sender_build != 'PartD', 'run_id'])
    if args.expect_variant:
        wrong_build += sorted(d_runs.loc[~d_runs.sender_variant.str.contains(args.expect_variant, regex=False),
                                         'run_id'])
    stale_base = (sorted(base_runs.loc[base_runs.sender_build != 'PartA', 'run_id'])
                  if base_label == 'PartA' else [])
    lines = [f'# {new_label} vs {base_label} (matched replay)', '',
             f'{base_label}: `{args.baseline}`  ', f'{new_label}: `{args.partd}`  ',
             f'Matched runs: {len(ids)} (same run_id, same fault schedule).', '',
             'Medians per run unless noted. `outages_recovered` counts 5 s Wi-Fi outages after which video resumed.',
             '`stall_*` misses a freeze lasting to the end of a run; use `frames` for glasses outages.',
             '`failure_events` is deliberately omitted (Part D retries faster, so it logs more attempts).', '',
             markdown(table.reset_index()), '']
    lines.append('Build check (glasses sender logs): '
                 + (f'all {new_label} runs show the expected sender build.' if not wrong_build
                    else f'**WARNING: expected sender build/variant not found for {wrong_build}.**')
                 + ('' if not stale_base else f' **WARNING: baseline runs with Part D logs: {stale_base}.**'))
    if wrong_build:
        print('WARNING: expected sender build/variant not found for', wrong_build)
    skipped = []
    for root in (args.baseline, args.partd):
        path = root / 'processed' / 'skipped_malformed_records.csv'
        if path.exists():
            skipped += [f"{row.path}:{row.line}" for row in pd.read_csv(path).itertuples()]
    skipped = sorted(set(skipped) | set(MALFORMED))
    lines += ['', 'Malformed raw JSONL records left out (raw files unchanged): '
              + (', '.join(f'`{item}`' for item in skipped) if skipped else 'none') + '.']
    if skipped:
        print(f'NOTE: {len(skipped)} malformed JSONL record(s) were left out; listed in REPORT.md.')
    (output / 'REPORT.md').write_text('\n'.join(lines), encoding='utf-8')

    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    fig, axes = plt.subplots(1, 3, figsize=(15, 4))
    for ax, metric, title in ((axes[0], 'rendered_fps', 'Rendered FPS per run'),
                              (axes[1], 'frames', 'Frames received per run')):
        runs.boxplot(column=metric, by=['group', 'build'], ax=ax, rot=45)
        ax.set_title(title); ax.set_xlabel('')
    if not outages.empty:
        rec = outages.assign(recovery_s=outages.video_recovery_after_restore_ms / 1000)
        rec.boxplot(column='recovery_s', by=['group', 'build'], ax=axes[2], rot=45)
        axes[2].set_title('Video recovery after Wi-Fi restore (s); unrecovered omitted'); axes[2].set_xlabel('')
    fig.suptitle('')
    fig.tight_layout()
    for ext in ('png', 'pdf'):
        fig.savefig(output / f'partd_vs_parta.{ext}')
    plt.close(fig)
    print(table.to_string())
    print(f'\nWrote {output}')


if __name__ == '__main__':
    main()
