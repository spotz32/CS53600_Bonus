"""Follow the phone's recognition switch without interrupting the Part A stream."""
from __future__ import annotations

import threading

import requests


class PhoneControl:
    def __init__(self, engine, phone_url: str):
        self.engine = engine
        self.url = phone_url.rstrip('/')
        self._revision = None
        self._enabled = None
        self._lock = threading.RLock()
        self._stop = threading.Event()
        self._thread = None

    def start(self):
        self._thread = threading.Thread(target=self._run, name='phone-control', daemon=True)
        self._thread.start()

    def close(self):
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=8)

    def _apply(self, control):
        if control.get('runtime') == 'phone':
            # Current receiver performs inference itself; never start a second laptop model.
            self.engine.stop()
            return
        revision, enabled = control['revision'], control['enabled']
        if revision == self._revision and enabled == self._enabled:
            return
        if enabled:
            self.engine.start()
            self.engine.resume()
        else:
            self.engine.pause()
        self._revision, self._enabled = revision, enabled

    def set_enabled(self, enabled: bool, stop: bool = False):
        with self._lock:
            response = requests.post(self.url + ('/recognition/on' if enabled else '/recognition/off'), timeout=3)
            response.raise_for_status()
            self._apply(response.json())
            if stop:
                self.engine.stop()

    def _run(self):
        while not self._stop.is_set():
            try:
                with self._lock:
                    response = requests.get(self.url + '/recognition', timeout=3)
                    response.raise_for_status()
                    self._apply(response.json())
                    status = self.engine.status()
                    result = requests.post(self.url + '/recognition/result', params={
                        'revision': self._revision,
                        'state': status['state'],
                        'label': status['label'],
                    }, timeout=3)
                    result.raise_for_status()
            except (requests.RequestException, ValueError, KeyError) as error:
                # The phone displays "waiting for laptop" after missing updates.
                # Keep retrying so restarting the receiver needs no laptop restart.
                print(f'Phone recognition control unavailable: {error}', flush=True)
            self._stop.wait(0.5)
