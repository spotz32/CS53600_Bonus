from __future__ import annotations

import argparse
import json
import time
from datetime import datetime, timezone
from pathlib import Path

import requests

REQUIRED_LABELS = {
    "Open palm", "Closed fist", "Thumbs up", "Thumbs down", "Peace / V sign",
    "Index pointing up", "OK sign", "Rock horns", "I love you", "Three fingers",
    "Four fingers",
}
REQUIRED_STATES = {"no_hand", "unknown_gesture"}


def main() -> None:
    parser = argparse.ArgumentParser(description="Record a >=90 second integrated demo trace")
    parser.add_argument("--dashboard", default="http://127.0.0.1:8000")
    parser.add_argument("--seconds", type=int, default=90)
    parser.add_argument("--output", type=Path, default=Path("reports/generated/demo_trace.json"))
    args = parser.parse_args()
    if args.seconds < 90:
        raise SystemExit("Integrated validation must last at least 90 seconds")
    samples: list[dict[str, object]] = []
    started = time.monotonic()
    while time.monotonic() - started < args.seconds:
        try:
            status = requests.get(f"{args.dashboard}/api/status", timeout=2).json()
            samples.append({
                "elapsed_s": round(time.monotonic() - started, 3),
                "observed_utc": datetime.now(timezone.utc).isoformat(),
                **status,
            })
            print(f"\r{time.monotonic()-started:5.1f}s {status['state']}: {status['label']:<24}", end="")
        except Exception as error:
            samples.append({"elapsed_s": round(time.monotonic() - started, 3), "error": str(error)})
        time.sleep(0.25)
    labels = {str(row.get("label")) for row in samples if row.get("state") == "recognized"}
    states = {str(row.get("state")) for row in samples}
    summary = {
        "duration_s": round(time.monotonic() - started, 3),
        "sample_count": len(samples),
        "recognized_labels_observed": sorted(labels),
        "states_observed": sorted(states),
        "missing_required_labels": sorted(REQUIRED_LABELS - labels),
        "missing_required_handling_states": sorted(REQUIRED_STATES - states),
        "note": "This trace records system output, not independently verified ground truth.",
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps({"summary": summary, "samples": samples}, indent=2), encoding="utf-8")
    print(f"\nWrote {args.output}")
    print(json.dumps(summary, indent=2))
    if summary["missing_required_labels"] or summary["missing_required_handling_states"]:
        raise SystemExit(2)


if __name__ == "__main__":
    main()

