from __future__ import annotations

import json
import os
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

SCHEMA_VERSION = 1
KNOWN_UNITS = {
    None, "bytes", "bytes_total", "count", "frames", "fps", "Hz",
    "ms", "ms_offset", "ms_uncertainty", "s", "bit/s", "Mbit/s",
    "ratio", "score", "label", "state", "bool",
}


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


class EventLogger:
    """Append-only JSONL logger safe for the collector and prompt process."""

    def __init__(self, path: Path, run_id: str):
        self.path = path
        self.run_id = run_id
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()

    def write(
        self,
        event_type: str,
        endpoint: str,
        component: str,
        *,
        frame_id: int | None = None,
        metric_name: str | None = None,
        metric_value: Any = None,
        unit: str | None = None,
        attributes: dict[str, Any] | None = None,
        wall_time_utc: str | None = None,
    ) -> dict[str, Any]:
        record = {
            "schema_version": SCHEMA_VERSION,
            "event_id": str(uuid.uuid4()),
            "run_id": self.run_id,
            "wall_time_utc": wall_time_utc or utc_now(),
            "monotonic_ns": time.monotonic_ns(),
            "source_endpoint": endpoint,
            "source_component": component,
            "event_type": event_type,
            "frame_id": frame_id,
            "metric_name": metric_name,
            "metric_value": metric_value,
            "unit": unit,
            "attributes": attributes or {},
        }
        encoded = json.dumps(record, separators=(",", ":"), ensure_ascii=False)
        with self._lock:
            descriptor = os.open(self.path, os.O_APPEND | os.O_CREAT | os.O_WRONLY)
            try:
                os.write(descriptor, (encoded + "\n").encode("utf-8"))
            finally:
                os.close(descriptor)
        return record


def read_jsonl(path: Path, skipped: list[dict[str, Any]] | None = None) -> list[dict[str, Any]]:
    """Read one JSON object per line.

    Strict by default: a malformed line raises ValueError. Pass a list as
    `skipped` to opt in to leaving malformed lines out instead; each one is
    appended to that list ({"path", "line", "error"}) so callers can report it.
    The file itself is never modified.
    """
    rows: list[dict[str, Any]] = []
    if not path.exists():
        return rows
    with path.open("r", encoding="utf-8") as handle:
        for number, line in enumerate(handle, 1):
            if not line.strip():
                continue
            try:
                row = json.loads(line)
                if not isinstance(row, dict):
                    raise ValueError("JSONL record must be an object")
            except ValueError as error:  # JSONDecodeError is a ValueError
                if skipped is None:
                    raise ValueError(f"{path}:{number}: {error}") from error
                skipped.append({"path": str(path), "line": number, "error": str(error)})
                continue
            row["_line"] = number
            rows.append(row)
    return rows

