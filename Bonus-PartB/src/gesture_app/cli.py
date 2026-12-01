from __future__ import annotations

import argparse
from pathlib import Path

from .engine import RecognitionEngine, RuntimeSettings
from .web import create_app
from .phone_control import PhoneControl


def build_parser() -> argparse.ArgumentParser:
    root = Path(__file__).resolve().parents[2]
    parser = argparse.ArgumentParser(description="CS 536 Part B gesture dashboard")
    parser.add_argument("--phone-ip", required=True, help="Part A phone receiver IPv4 address")
    parser.add_argument("--relay-port", type=int, default=8081)
    parser.add_argument("--host", default="0.0.0.0", help="Dashboard bind address")
    parser.add_argument("--port", type=int, default=8000, help="Dashboard TCP port")
    parser.add_argument("--recognition-fps", type=float, default=6.0)
    parser.add_argument("--confidence-threshold", type=float, default=0.55)
    parser.add_argument("--smoothing-ms", type=int, default=500)
    parser.add_argument("--phone-control", action="store_true", help="Follow the Part A phone recognition switch")
    parser.add_argument("--model", type=Path, default=root / "models" / "gesture_classifier.joblib")
    parser.add_argument("--hand-landmarker", type=Path, default=root / "models" / "hand_landmarker.task")
    return parser


def main() -> None:
    args = build_parser().parse_args()
    stream_url = f"http://{args.phone_ip}:{args.relay_port}/stream"
    settings = RuntimeSettings(
        stream_url=stream_url,
        recognition_fps=args.recognition_fps,
        confidence_threshold=args.confidence_threshold,
        smoothing_ms=args.smoothing_ms,
    )
    engine = RecognitionEngine(settings, args.hand_landmarker, args.model)
    control = PhoneControl(engine, f"http://{args.phone_ip}:{args.relay_port}") if args.phone_control else None
    app = create_app(engine, control)
    if control:
        control.start()
    try:
        app.run(host=args.host, port=args.port, threaded=True, use_reloader=False)
    finally:
        if control:
            control.close()
        engine.stop()


if __name__ == "__main__":
    main()

