from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from gesture_app.landmarker import HandLandmarker  # noqa: E402
from gesture_app.labels import ALL_TRAINING_LABELS  # noqa: E402
from gesture_app.source import MjpegSource  # noqa: E402

SCENARIO_LABELS = ALL_TRAINING_LABELS + ("no_hand", "multiple_hands")


def parser() -> argparse.ArgumentParser:
    result = argparse.ArgumentParser(description="Collect session-grouped Air 2 gesture samples")
    result.add_argument("--phone-ip", required=True)
    result.add_argument("--relay-port", type=int, default=8081)
    result.add_argument("--participant", required=True, help="Anonymous stable ID, e.g. p01")
    result.add_argument("--session", required=True, help="Recording/session ID, e.g. s01")
    result.add_argument("--label", required=True, choices=SCENARIO_LABELS)
    result.add_argument("--seconds", type=float, default=30.0)
    result.add_argument("--sample-fps", type=float, default=3.0)
    result.add_argument("--countdown", type=int, default=3)
    result.add_argument("--save-images", action="store_true")
    result.add_argument("--hand-landmarker", type=Path, default=ROOT / "models" / "hand_landmarker.task")
    return result


def main() -> None:
    args = parser().parse_args()
    if args.seconds <= 0 or not 0.2 <= args.sample_fps <= 30:
        raise SystemExit("--seconds must be positive and --sample-fps must be 0.2..30")
    output_dir = ROOT / "data" / "raw" / args.participant / args.session / args.label
    image_dir = output_dir / "images"
    output_dir.mkdir(parents=True, exist_ok=True)
    if args.save_images:
        image_dir.mkdir(exist_ok=True)
    manifest = output_dir / "samples.jsonl"
    source = MjpegSource(
        f"http://{args.phone_ip}:{args.relay_port}/stream",
        lambda message: print(message, file=sys.stderr),
    )
    landmarker = HandLandmarker(args.hand_landmarker, num_hands=2)
    print(f"Collecting {args.label} for {args.participant}/{args.session} into {manifest}")
    print("Vary distance, roll/yaw/pitch, background, lighting, and both hands across sessions.")
    source.start()
    try:
        for remaining in range(args.countdown, 0, -1):
            print(f"Starting in {remaining}…")
            time.sleep(1)
        started = time.monotonic()
        next_sample = started
        generation = -1
        saved = 0
        with manifest.open("a", encoding="utf-8") as handle:
            while time.monotonic() - started < args.seconds:
                generation, encoded = source.latest_after(generation)
                if encoded is None or time.monotonic() < next_sample:
                    time.sleep(0.01)
                    continue
                next_sample = time.monotonic() + 1.0 / args.sample_fps
                bgr = cv2.imdecode(np.frombuffer(encoded.jpeg, np.uint8), cv2.IMREAD_COLOR)
                if bgr is None:
                    continue
                hands = landmarker.detect(cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB))
                stamp = int(time.time() * 1000)
                image_path = None
                if args.save_images:
                    image_path = image_dir / f"{stamp}.jpg"
                    image_path.write_bytes(encoded.jpeg)
                record: dict[str, object] = {
                    "schema": 1,
                    "participant": args.participant,
                    "session": args.session,
                    "label": args.label,
                    "captured_unix_ms": stamp,
                    "detected_hands": len(hands),
                    "source_url": source.url,
                    "image": str(image_path.relative_to(ROOT)) if image_path else None,
                    "landmarks": None,
                    "handedness": None,
                    "handedness_score": None,
                }
                if len(hands) == 1:
                    record.update(hands[0])
                handle.write(json.dumps(record, separators=(",", ":")) + "\n")
                handle.flush()
                saved += 1
                print(f"\rSaved {saved}; detected hands={len(hands)}", end="", flush=True)
        print(f"\nDone: {saved} samples. Review the manifest before training.")
    finally:
        source.stop()
        landmarker.close()


if __name__ == "__main__":
    main()

