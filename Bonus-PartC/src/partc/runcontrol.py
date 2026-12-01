from __future__ import annotations

import hashlib
import json
import os
import platform
import re
import subprocess
import sys
import time
import uuid
from pathlib import Path
from typing import Any

import psutil

from .adb import adb_path, device_info, device_state, run_adb, discover_devices
from .schema import EventLogger, utc_now

RUN_ID_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,79}$")
PACKAGES = {
    "glasses": ("edu.purdue.cs536.smartglass.sender", "CS536Sender"),
    "phone": ("edu.purdue.cs536.smartglass.receiver", "CS536Receiver"),
}


def sha256(path: Path) -> str | None:
    if not path.is_file():
        return None
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def git_revision(repo_root: Path) -> dict[str, Any]:
    def git(*args: str) -> str:
        result = subprocess.run(
            ["git", *args], cwd=repo_root, text=True, capture_output=True, check=False
        )
        return result.stdout.strip()

    return {
        "commit": git("rev-parse", "HEAD"),
        "branch": git("branch", "--show-current"),
        "dirty": bool(git("status", "--porcelain")),
    }


def start_run(
    root: Path,
    *,
    run_id: str,
    scenario: str,
    setting: str,
    network_type: str,
    actual_video_route: str,
    duration_s: float,
    phone_ip: str,
    relay_port: int,
    partb_url: str,
    phone_serial: str,
    glasses_serial: str,
    laptop_interface: str | None,
    notes: str,
    recognition_runtime: str = 'none',
    disruption_method: str = 'none',
) -> Path:
    if not RUN_ID_PATTERN.fullmatch(run_id):
        raise ValueError("Run ID must contain only letters, digits, period, underscore, or hyphen")
    if duration_s < 30:
        raise ValueError("Every run must be at least 30 seconds")
    phone_serial, glasses_serial = discover_devices(phone_serial, glasses_serial)
    state_dir = root / "state"
    state_dir.mkdir(exist_ok=True)
    active = state_dir / "active_run.json"
    if active.exists():
        raise RuntimeError(f"Another run is active: {active.read_text(encoding='utf-8')}")
    run_dir = root / "raw" / run_id
    if run_dir.exists():
        raise FileExistsError(f"Run ID already exists and will not be overwritten: {run_dir}")
    # Part C: <part>/partA; Part D embeds this harness in <part>/partC beside <part>/partA.
    part_root = Path(__file__).resolve().parents[2]
    relative = ('partA/phone-receiver/src/main/assets/gesture_forest.bin' if recognition_runtime == 'phone'
                else 'partB/models/gesture_classifier.joblib')
    model_path = next((root / relative for root in (part_root, part_root.parent)
                       if (root / relative).is_file()), part_root / relative)
    config = {
        "schema_version": 1,
        "run_id": run_id,
        "scenario": scenario,
        "setting": setting,
        "network_type": network_type,
        "actual_video_route": actual_video_route,
        "planned_duration_s": duration_s,
        "started_utc": utc_now(),
        "notes": notes,
        "parta_status_url": f"http://{phone_ip}:{relay_port}/status",
        "partb_status_url": (f"http://{phone_ip}:{relay_port}/recognition" if recognition_runtime == 'phone'
                             else partb_url.rstrip("/") + "/api/status"),
        "recognition_runtime": recognition_runtime,
        "evaluation_scope": "part_a_streaming_only" if recognition_runtime == "none" else "streaming_and_recognition",
        "disruption_method": disruption_method,
        "parta_poll_s": 1.0,
        "interface_poll_s": 1.0,
        "laptop_interface": laptop_interface,
        "devices": {
            "phone": device_info(phone_serial),
            "glasses": device_info(glasses_serial),
            "laptop": {
                "hostname": platform.node(), "os": platform.platform(),
                "python": platform.python_version(),
            },
        },
        "software": {
            "git": git_revision(part_root),
            "partb_model_path": str(model_path),
            "partb_model_sha256": sha256(model_path),
            "recognition_runtime": recognition_runtime,
        },
        "measurement_definitions": {
            "glasses_uplink": "wlan0 transmitted bytes at Air 2; whole-interface traffic",
            "phone_downlink": "wlan0 received bytes at phone; whole-interface traffic",
            "phone_uplink": "wlan0 transmitted bytes at phone, including laptop relay",
            "payload": "JPEG bytes recorded by FRAME_SENT/FRAME_RECEIVED",
        },
    }
    # Create the run folder only once its config is complete, so a failure above
    # cannot leave an empty folder that blocks resuming the session.
    run_dir.mkdir(parents=True)
    (run_dir / "run_config.json").write_text(json.dumps(config, indent=2), encoding="utf-8")
    stdout = (run_dir / "monitor.stdout.log").open("w", encoding="utf-8")
    stderr = (run_dir / "monitor.stderr.log").open("w", encoding="utf-8")
    creationflags = 0
    if os.name == "nt":
        creationflags = subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW
    process = subprocess.Popen(
        [sys.executable, "-m", "partc.cli", "monitor", "--run-dir", str(run_dir)],
        cwd=root, stdout=stdout, stderr=stderr, creationflags=creationflags,
    )
    stdout.close()
    stderr.close()
    active.write_text(json.dumps({"run_id": run_id, "run_dir": str(run_dir), "pid": process.pid}, indent=2), encoding="utf-8")
    return run_dir


def active_run(root: Path) -> dict[str, Any]:
    path = root / "state" / "active_run.json"
    if not path.exists():
        raise RuntimeError("No active run")
    return json.loads(path.read_text(encoding="utf-8"))


def stop_run(root: Path, timeout_s: float = 20.0) -> Path:
    state = active_run(root)
    run_dir = Path(state["run_dir"])
    (run_dir / "stop.request").write_text(utc_now(), encoding="utf-8")
    try:
        process = psutil.Process(int(state["pid"]))
        process.wait(timeout=timeout_s)
    except psutil.NoSuchProcess:
        pass
    except psutil.TimeoutExpired as error:
        raise RuntimeError(
            f"Monitor PID {state['pid']} did not stop within {timeout_s:.1f}s; "
            "the stop request and active-run state were retained so stop can be retried"
        ) from error
    collect_logs(run_dir)
    (root / "state" / "active_run.json").unlink(missing_ok=True)
    return run_dir


def collect_logs(run_dir: Path) -> None:
    config = json.loads((run_dir / "run_config.json").read_text(encoding="utf-8"))
    logger = EventLogger(run_dir / "events.jsonl", config["run_id"])
    collection_id = utc_now().replace("-", "").replace(":", "").replace(".", "") + "-" + uuid.uuid4().hex[:8]
    destination = run_dir / "device_logs" / f"collection-{collection_id}"
    destination.mkdir(parents=True)
    for endpoint in ("glasses", "phone"):
        try:
            _collect_endpoint_logs(config, endpoint, destination, logger)
        except Exception as error:
            # A device dropping off ADB after the capture must not abort cleanup; the
            # capture itself is already finalized. Record the gap and keep going.
            logger.write("collection_error", endpoint, "adb",
                         attributes={"reason": f"{type(error).__name__}: {error}"})


def _collect_endpoint_logs(config: dict, endpoint: str, destination: Path, logger: EventLogger) -> None:
    serial = config["devices"][endpoint]["serial"]
    package, tag = PACKAGES[endpoint]
    if device_state(serial) != "device":
        logger.write("collection_error", endpoint, "adb", attributes={"reason": "device unavailable", "serial": serial})
        return
    listing = run_adb(serial, "shell", "run-as", package, "ls", "files/logs")
    if listing.returncode != 0:
        logger.write("collection_error", endpoint, "adb", attributes={"reason": listing.stderr or listing.stdout, "operation": "list private logs"})
    else:
        for name in listing.stdout.split():
            if not re.fullmatch(r"[A-Za-z0-9._-]+\.csv", name):
                continue
            result = run_adb(serial, "exec-out", "run-as", package, "cat", f"files/logs/{name}", timeout=15)
            if result.returncode == 0:
                (destination / f"{endpoint}-{name}").write_text(result.stdout, encoding="utf-8")
    logcat = run_adb(serial, "logcat", "-d", "-s", f"{tag}:I", "*:S", timeout=15)
    (destination / f"{endpoint}-logcat.txt").write_text(logcat.stdout, encoding="utf-8")
    diagnostics = {
        "collected_utc": utc_now(), "device": device_info(serial),
        "connectivity": run_adb(serial, "shell", "dumpsys", "connectivity", timeout=15).stdout,
    }
    (destination / f"{endpoint}-diagnostics.json").write_text(json.dumps(diagnostics, indent=2), encoding="utf-8")
    logger.write("device_logs_collected", endpoint, "adb", attributes={"destination": str(destination)})

