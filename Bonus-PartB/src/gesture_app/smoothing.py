from __future__ import annotations

from collections import defaultdict, deque
from dataclasses import dataclass


@dataclass(frozen=True)
class SmoothedPrediction:
    label: str
    score: float


class TemporalSmoother:
    def __init__(self, window_ms: int):
        self.window_ms = max(0, int(window_ms))
        self._history: deque[tuple[int, str, float]] = deque()

    def configure(self, window_ms: int) -> None:
        self.window_ms = max(0, int(window_ms))
        self.clear()

    def clear(self) -> None:
        self._history.clear()

    def add(self, timestamp_ms: int, label: str, score: float) -> SmoothedPrediction:
        self._history.append((timestamp_ms, label, score))
        cutoff = timestamp_ms - self.window_ms
        while self._history and self._history[0][0] < cutoff:
            self._history.popleft()
        totals: dict[str, float] = defaultdict(float)
        counts: dict[str, int] = defaultdict(int)
        for _, candidate, candidate_score in self._history:
            totals[candidate] += max(0.0, candidate_score)
            counts[candidate] += 1
        # Rejected low-score poses must count as real unknown votes rather than
        # being overwhelmed solely because their classifier score is low.
        winner = max(totals, key=lambda candidate: (counts[candidate], totals[candidate]))
        return SmoothedPrediction(winner, totals[winner] / counts[winner])

