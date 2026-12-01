"""Audit measured field coverage across distinct capture folders (never certify a plan)."""
import argparse
from collections import Counter
import json
from pathlib import Path

from .schema import read_jsonl
from .sessions import qualifies


def audit(roots, recognition_roots=None):
    """Check receipts and traces without repairing or filtering any input.

    An explicit recognition_roots list separates gesture evaluation from streaming
    experiments where inference may have been enabled only as background load.
    None preserves the historical behavior of checking every phone-runtime run.
    """
    recognition_roots = (None if recognition_roots is None else
                         {Path(root).resolve() for root in recognition_roots})
    counts, networks = Counter(), set()
    duration = 0
    missing_truth, missing_traces, incomplete = [], [], []
    unreadable_events = []
    seen = set()
    for root in roots:
        root = root.resolve()
        if root in seen:
            raise ValueError('A capture folder was supplied twice')
        seen.add(root)
        config = json.loads((root/'session.json').read_text())
        for row in config['runs']:
            folder = root/'raw'/row['run_id']
            identifier = str(folder)
            path = folder/'run_result.json'
            result = json.loads(path.read_text()) if path.exists() else {}
            if not (folder/'slot_completed.json').exists() or not qualifies(result, row):
                incomplete.append(identifier)
                continue
            counts[config['scenario']] += 1
            networks.add(config['network_type'])
            duration += result['actual_duration_s']
            if not all(list((folder/'device_logs').rglob(f'{endpoint}-*.csv')) for endpoint in ('glasses','phone')):
                missing_traces.append(identifier)
            if row['runtime'] == 'phone' and (recognition_roots is None or root in recognition_roots):
                try:
                    events = read_jsonl(folder/'events.jsonl')
                except ValueError as error:
                    # Do not skip individual records or certify partial label coverage.
                    unreadable_events.append({'run': identifier, 'error': str(error)})
                    continue
                labels = {e.get('metric_value') for e in events
                          if e.get('event_type')=='ground_truth_ended'}
                from .prompts import LABELS
                if not set(LABELS) <= labels:
                    missing_truth.append(identifier)
    return {'completed_runs_per_scenario': dict(counts), 'observed_network_labels': sorted(networks),
        'qualifying_duration_s': duration, 'more_than_one_hour': duration > 3600,
        'multiple_scenarios_with_10_runs_each': len(counts) >= 2 and all(n >= 10 for n in counts.values()),
        'multiple_networks': len(networks) >= 2,
        'incomplete_slots': incomplete, 'runs_missing_device_csv': missing_traces,
        'inference_runs_missing_full_verified_label_coverage': missing_truth,
        'recognition_event_files_unreadable': unreadable_events,
        'recognition_label_check_complete': not unreadable_events and not missing_truth,
        'recognition_scope': 'all phone-runtime runs' if recognition_roots is None else sorted(str(p) for p in recognition_roots),
        'manual_review_required': ['Verify physical contexts against capture notes; network labels alone do not prove location diversity.',
            'Describe the original glasses-to-phone hop as Wi-Fi; Ethernet is the laptop backhaul.',
            'Review trace validity, clock uncertainty, loss injector location/counters, figures and limitations.',
            'Publish the final code with BONUS-PartC only after field evaluation is complete.']}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--roots', type=Path, nargs='+', required=True)
    p.add_argument('--recognition-roots', type=Path, nargs='*', default=None,
                   help='Check gesture labels only in these capture roots; pass no values for a streaming-only audit.')
    p.add_argument('--output', type=Path, required=True)
    args = p.parse_args()
    if args.recognition_roots is not None and not set(p.resolve() for p in args.recognition_roots) <= set(p.resolve() for p in args.roots):
        p.error('--recognition-roots must be a subset of --roots')
    result = audit(args.roots, args.recognition_roots)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2))
    print(json.dumps(result, indent=2))


if __name__ == '__main__':
    main()
