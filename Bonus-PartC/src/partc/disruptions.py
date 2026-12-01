"""Summarize observed fault intervals without removing them from stream metrics."""
from __future__ import annotations

from datetime import datetime


def timestamp(event):
    return datetime.fromisoformat(event['wall_time_utc'].replace('Z', '+00:00')).timestamp() * 1000


def summarize(events, run_end_ms):
    pending = {}
    intervals = []
    for event in sorted(events, key=timestamp):
        method = event.get('attributes', {}).get('method', 'unspecified')
        kind = event.get('event_type')
        if kind == 'disruption_started':
            if method not in pending:
                pending[method] = timestamp(event)
        elif kind == 'disruption_ended' and method in pending:
            intervals.append((method, pending.pop(method), timestamp(event), True))
    intervals.extend((method, start, run_end_ms, False) for method, start in pending.items())
    return [{'method': method, 'start_ms': start, 'end_ms': end,
             'duration_s': max(0, end-start)/1000, 'restored': restored}
            for method, start, end, restored in intervals]
