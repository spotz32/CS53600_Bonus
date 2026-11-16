from __future__ import annotations

import time
import requests

from flask import Flask, Response, jsonify, render_template, request

from .engine import RecognitionEngine


def create_app(engine: RecognitionEngine, phone_control=None) -> Flask:
    app = Flask(__name__, template_folder="templates")

    @app.get("/")
    def index():
        return render_template("index.html")

    @app.get("/api/status")
    def status():
        payload = engine.status()
        payload["phone_control_url"] = phone_control.url if phone_control else None
        if "after_prediction" in request.args:
            try:
                after = int(request.args["after_prediction"])
            except ValueError:
                return jsonify({"error": "after_prediction must be an integer"}), 400
            payload["prediction_buffer"] = engine.prediction_events(
                after, request.args.get("recognition_session_id")
            )
        return jsonify(payload)

    @app.post("/api/start")
    def start():
        if phone_control:
            phone_control.set_enabled(True)
        else:
            engine.start()
        return jsonify(engine.status())

    @app.post("/api/stop")
    def stop():
        if phone_control:
            phone_control.set_enabled(False, stop=True)
        else:
            engine.stop()
        return jsonify(engine.status())

    @app.post("/api/pause")
    def pause():
        if phone_control:
            phone_control.set_enabled(False)
        else:
            engine.pause()
        return jsonify(engine.status())

    @app.post("/api/resume")
    def resume():
        if phone_control:
            phone_control.set_enabled(True)
        else:
            engine.resume()
        return jsonify(engine.status())

    @app.errorhandler(requests.RequestException)
    def control_error(error):
        return jsonify({"error": f"Phone control unavailable: {error}"}), 503

    @app.post("/api/settings")
    def settings():
        payload = request.get_json(force=True)
        try:
            engine.configure(
                float(payload["recognition_fps"]),
                float(payload["confidence_threshold"]),
                int(payload["smoothing_ms"]),
            )
        except (KeyError, TypeError, ValueError) as error:
            return jsonify({"error": str(error)}), 400
        return jsonify(engine.status())

    @app.get("/video")
    def video():
        def frames():
            previous: bytes | None = None
            while True:
                jpeg = engine.latest_jpeg()
                if jpeg and jpeg != previous:
                    previous = jpeg
                    yield b"--frame\r\nContent-Type: image/jpeg\r\n\r\n" + jpeg + b"\r\n"
                time.sleep(0.03)

        return Response(frames(), mimetype="multipart/x-mixed-replace; boundary=frame")

    return app

