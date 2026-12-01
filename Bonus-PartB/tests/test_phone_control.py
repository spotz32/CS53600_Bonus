from gesture_app.phone_control import PhoneControl
from gesture_app.web import create_app


class Engine:
    def __init__(self):
        self.calls = []

    def start(self): self.calls.append('start')
    def resume(self): self.calls.append('resume')
    def pause(self): self.calls.append('pause')
    def stop(self): self.calls.append('stop')
    def status(self): return {'state': 'paused', 'label': 'Paused'}


def test_phone_changes_apply_once_and_receiver_restart_is_detected():
    engine = Engine()
    control = PhoneControl(engine, 'http://phone:8081')
    control._apply({'revision': 1, 'enabled': True})
    control._apply({'revision': 1, 'enabled': True})
    assert engine.calls == ['start', 'resume']
    control._apply({'revision': 2, 'enabled': False})
    assert engine.calls[-1] == 'pause'
    control._apply({'revision': 1, 'enabled': True})
    assert engine.calls[-2:] == ['start', 'resume']


def test_dashboard_switch_updates_phone_and_stop_closes_engine(monkeypatch):
    engine = Engine()
    control = PhoneControl(engine, 'http://phone:8081')
    urls = []

    class Response:
        def raise_for_status(self): pass
        def json(self): return {'revision': len(urls), 'enabled': urls[-1].endswith('/on')}

    def post(url, **kwargs):
        urls.append(url)
        return Response()

    monkeypatch.setattr('gesture_app.phone_control.requests.post', post)
    client = create_app(engine, control).test_client()
    assert client.post('/api/start').status_code == 200
    assert urls[-1].endswith('/recognition/on')
    assert client.post('/api/pause').status_code == 200
    assert urls[-1].endswith('/recognition/off')
    assert engine.calls[-1] == 'pause'
    assert client.post('/api/stop').status_code == 200
    assert engine.calls[-1] == 'stop'
    assert client.get('/api/status').json['phone_control_url'] == 'http://phone:8081'
