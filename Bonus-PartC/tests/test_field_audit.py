import json
from pathlib import Path

from partc.field_audit import audit


def capture(root: Path, events: str):
    root.mkdir()
    row = {'run_id': 'run', 'runtime': 'phone', 'duration_s': 30}
    (root / 'session.json').write_text(json.dumps({
        'runs': [row], 'scenario': root.name, 'network_type': 'fixture'}))
    folder = root / 'raw' / 'run'
    folder.mkdir(parents=True)
    (folder / 'run_result.json').write_text(json.dumps({
        'outcome': 'completed', 'actual_duration_s': 30, 'stopped_early': False}))
    (folder / 'slot_completed.json').write_text('{}')
    (folder / 'events.jsonl').write_text(events)
    return folder / 'events.jsonl'


def test_malformed_gesture_capture_is_reported_without_partial_certification(tmp_path):
    root = tmp_path / 'gesture'
    path = capture(root, '{"event_type":"ground_truth_ended","metric_value":"unknown"}\nbroken\n')
    before = path.read_bytes()
    result = audit([root], [root])
    assert result['qualifying_duration_s'] == 30
    assert not result['recognition_label_check_complete']
    assert len(result['recognition_event_files_unreadable']) == 1
    assert ':2:' in result['recognition_event_files_unreadable'][0]['error']
    assert path.read_bytes() == before


def test_background_inference_is_not_automatically_a_gesture_accuracy_study(tmp_path):
    root = tmp_path / 'streaming'
    path = capture(root, 'broken\n')
    before = path.read_bytes()
    result = audit([root], [])
    assert result['inference_runs_missing_full_verified_label_coverage'] == []
    assert result['recognition_event_files_unreadable'] == []
    assert result['recognition_scope'] == []
    assert path.read_bytes() == before
