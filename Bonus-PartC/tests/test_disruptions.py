from partc.disruptions import summarize


def event(kind, second, method='wifi'):
    return {'event_type': kind, 'wall_time_utc': f'2026-11-14T12:00:{second:02}.000Z',
            'attributes': {'method': method}}


def test_outage_is_measured_and_unrestored_loss_kept():
    events = [event('disruption_started', 10), event('disruption_ended', 30),
              event('disruption_started', 40, 'weak_signal')]
    end = 1794657660000  # 2026-11-14 12:01:00 UTC
    rows = summarize(events, end)
    assert rows[0]['duration_s'] == 20
    assert rows[0]['restored'] is True
    assert rows[1]['duration_s'] == 20
    assert rows[1]['restored'] is False


def test_unmatched_end_does_not_invent_an_outage():
    assert summarize([event('disruption_ended', 30)], 0) == []


def test_plan_has_exact_user_requested_allocation():
    import json
    from pathlib import Path
    from collections import Counter
    root = Path(__file__).resolve().parents[1]
    runs = json.loads((root/'config/run-plan.json').read_text())['runs']
    assert Counter(run['scenario'] for run in runs) == {'normal':10,'wifi_outage':5,'severe_disruption':5}
    assert len({run['run_id'] for run in runs}) == 20
    assert sum(run['duration_s'] for run in runs) > 3600
