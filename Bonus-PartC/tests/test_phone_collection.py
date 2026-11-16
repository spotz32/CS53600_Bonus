import json
import time
from partc import collector
from partc.schema import utc_now, read_jsonl


def test_phone_prediction_buffer_is_clock_corrected_and_not_counted_twice(tmp_path, monkeypatch):
    config = {'run_id':'fixture', 'planned_duration_s':0.25, 'started_utc':utc_now(),
              'devices':{'phone':{'serial':'phone'},'glasses':{'serial':'air'}},
              'parta_status_url':'http://phone/status', 'partb_status_url':'http://phone/recognition',
              'recognition_runtime':'phone', 'parta_poll_s':0, 'interface_poll_s':100}
    (tmp_path/'run_config.json').write_text(json.dumps(config))
    phone_time = time.time()*1000 + 2000
    counts = {'frames':0}

    class Response:
        def __init__(self, value): self.value = value
        def raise_for_status(self): pass
        def json(self): return self.value

    def get(url, params=None, **kwargs):
        if url.endswith('/status'):
            counts['frames'] += 1
            return Response({'frames':counts['frames']})
        events = [] if params.get('after_prediction') else [
            {'prediction_sequence':1,'recognition_time_unix_ms':phone_time,
             'gesture_label':'open_palm','state':'recognized','inference_ms':25}]
        return Response({'prediction_buffer':{'recognition_session_id':'test-session',
                                              'first_available_sequence':1,'events':events}})
    monkeypatch.setattr(collector.requests, 'get', get)
    monkeypatch.setattr(collector, 'estimate_clock', lambda serial: {'offset_ms':2000,'uncertainty_ms':1,'rtt_ms':2})
    monkeypatch.setattr(collector, 'interface_counters', lambda serial: None)
    collector.monitor(tmp_path)
    events = read_jsonl(tmp_path/'events.jsonl')
    predictions = [event for event in events if event['event_type']=='gesture_prediction']
    assert len(predictions)==1
    assert predictions[0]['source_endpoint']=='phone'
    assert predictions[0]['attributes']['recognition_time_unix_ms']==phone_time-2000
    assert json.loads((tmp_path/'run_result.json').read_text())['outcome']=='completed'


def test_streaming_only_completes_without_contacting_part_b(tmp_path, monkeypatch):
    config = {'run_id':'streaming-fixture','planned_duration_s':0.25,'started_utc':utc_now(),
              'devices':{'phone':{'serial':'phone'},'glasses':{'serial':'air'}},
              'parta_status_url':'http://phone/status','recognition_runtime':'none',
              'parta_poll_s':0,'interface_poll_s':100}
    (tmp_path/'run_config.json').write_text(json.dumps(config))
    count = 0
    class Response:
        def raise_for_status(self): pass
        def json(self): return {'frames':count}
    def get(url, **kwargs):
        nonlocal count
        assert url == config['parta_status_url']
        count += 1
        return Response()
    monkeypatch.setattr(collector.requests,'get',get)
    monkeypatch.setattr(collector,'estimate_clock',lambda serial:None)
    monkeypatch.setattr(collector,'interface_counters',lambda serial:None)
    collector.monitor(tmp_path)
    result=json.loads((tmp_path/'run_result.json').read_text())
    assert result['outcome']=='completed'
    assert result['evaluation_scope']=='part_a_streaming_only'
    assert result['partb_status_samples'] is None
    assert not any(e['event_type']=='gesture_prediction' for e in read_jsonl(tmp_path/'events.jsonl'))
