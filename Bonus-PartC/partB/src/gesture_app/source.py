from __future__ import annotations

import threading
import time
from dataclasses import dataclass
from typing import Callable

import requests


@dataclass(frozen=True)
class EncodedFrame:
    jpeg: bytes
    sequence: int | None
    received_monotonic: float


class MjpegSource:
    """Continuously drains MJPEG and retains exactly one newest encoded frame."""

    def __init__(self, url: str, on_error: Callable[[str], None]):
        self.url = url
        self.on_error = on_error
        self._lock = threading.Lock()
        self._latest: EncodedFrame | None = None
        self._generation = 0
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._response: requests.Response | None = None

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="mjpeg-source", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        with self._lock:
            response = self._response
        if response is not None:
            response.close()
        thread = self._thread
        if thread and thread.is_alive():
            thread.join(timeout=2.0)
        with self._lock:
            self._latest = None
            self._generation += 1

    def latest_after(self, generation: int) -> tuple[int, EncodedFrame | None]:
        with self._lock:
            if self._generation == generation:
                return generation, None
            return self._generation, self._latest

    def _publish(self, frame: EncodedFrame) -> None:
        with self._lock:
            self._latest = frame
            self._generation += 1

    def _run(self) -> None:
        backoff = 0.5
        while not self._stop.is_set():
            try:
                with requests.get(
                    self.url,
                    stream=True,
                    timeout=(3.0, 5.0),
                    headers={"Cache-Control": "no-cache"},
                ) as response:
                    with self._lock:
                        self._response = response
                    response.raise_for_status()
                    backoff = 0.5
                    self._consume(response)
            except Exception as error:  # network errors vary by requests/urllib3 version
                if not self._stop.is_set():
                    self.on_error(f"Part A stream unavailable: {error}")
                    self._stop.wait(backoff)
                    backoff = min(5.0, backoff * 2.0)
            finally:
                with self._lock:
                    self._response = None

    def _consume(self, response: requests.Response) -> None:
        buffer = bytearray()
        for chunk in response.iter_content(chunk_size=16 * 1024):
            if self._stop.is_set():
                return
            if not chunk:
                continue
            buffer.extend(chunk)
            while True:
                start = buffer.find(b"\xff\xd8")
                if start < 0:
                    if len(buffer) > 2:
                        del buffer[:-2]
                    break
                end = buffer.find(b"\xff\xd9", start + 2)
                if end < 0:
                    if start:
                        del buffer[:start]
                    break
                jpeg = bytes(buffer[start : end + 2])
                del buffer[: end + 2]
                self._publish(EncodedFrame(jpeg, None, time.monotonic()))

