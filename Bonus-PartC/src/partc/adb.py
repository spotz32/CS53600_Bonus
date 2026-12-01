from __future__ import annotations

import re
import subprocess
import time
from pathlib import Path
from typing import Any


def adb_path() -> Path:
    import os

    local = os.environ.get("LOCALAPPDATA")
    if not local:
        return Path("adb")
    return Path(local) / "Android" / "Sdk" / "platform-tools" / "adb.exe"


def run_adb(serial: str, *args: str, timeout: float = 5.0) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [str(adb_path()), "-s", serial, *args],
        text=True,
        encoding='utf-8',
        errors='replace',
        capture_output=True,
        timeout=timeout,
        check=False,
    )


def device_state(serial: str) -> str:
    result = subprocess.run(
        [str(adb_path()), "devices"], text=True, capture_output=True, timeout=5, check=False
    )
    match = re.search(rf"^{re.escape(serial)}\s+(\S+)", result.stdout, re.MULTILINE)
    return match.group(1) if match else "missing"


def device_info(serial: str) -> dict[str, Any]:
    info: dict[str, Any] = {"serial": serial, "adb_state": device_state(serial)}
    if info["adb_state"] != "device":
        return info
    props = {
        "manufacturer": "ro.product.manufacturer",
        "model": "ro.product.model",
        "android": "ro.build.version.release",
        "api": "ro.build.version.sdk",
        "abi": "ro.product.cpu.abilist",
        "build_fingerprint": "ro.build.fingerprint",
    }
    for key, prop in props.items():
        info[key] = run_adb(serial, "shell", "getprop", prop).stdout.strip()
    info["wlan_ipv4"] = run_adb(serial, "shell", "ip", "-4", "addr", "show", "wlan0").stdout
    info["route"] = run_adb(serial, "shell", "ip", "route").stdout.strip()
    return info


def discover_devices(phone_serial: str | None = None, glasses_serial: str | None = None) -> tuple[str, str]:
    response = subprocess.run([str(adb_path()), 'devices', '-l'], text=True,
                              capture_output=True, timeout=5, check=True)
    devices = []
    for line in response.stdout.splitlines():
        match = re.match(r'^(\S+)\s+device\b(.*)', line)
        if match and not match[1].startswith('emulator-'):
            devices.append((match[1], bool(re.search(r'air[_-]?2|ima02|inmo', match[2], re.I))))
    if not glasses_serial:
        candidates = [serial for serial, glasses in devices if glasses and serial != phone_serial]
        if len(candidates) != 1:
            raise ValueError('Connect one authorized Air2 or specify --glasses-serial.')
        glasses_serial = candidates[0]
    if not phone_serial:
        candidates = [serial for serial, glasses in devices if not glasses and serial != glasses_serial]
        if len(candidates) != 1:
            raise ValueError('Connect one authorized phone or specify --phone-serial.')
        phone_serial = candidates[0]
    if phone_serial == glasses_serial:
        raise ValueError('Phone and glasses must be different devices.')
    return phone_serial, glasses_serial


def interface_counters(serial: str, interface: str = "wlan0") -> dict[str, int] | None:
    if device_state(serial) != "device":
        return None
    result: dict[str, int] = {}
    for direction in ("rx", "tx"):
        path = f"/sys/class/net/{interface}/statistics/{direction}_bytes"
        response = run_adb(serial, "shell", "cat", path)
        try:
            result[f"{direction}_bytes"] = int(response.stdout.strip())
        except ValueError:
            # Android may deny sysfs counters while permitting /proc/net/dev.
            fallback = run_adb(serial, 'shell', 'cat', '/proc/net/dev')
            match = re.search(rf'^\s*{re.escape(interface)}:\s*(.+)$', fallback.stdout, re.MULTILINE)
            if match:
                fields = match[1].split()
                if len(fields) >= 9 and fields[0].isdigit() and fields[8].isdigit():
                    return {'rx_bytes': int(fields[0]), 'tx_bytes': int(fields[8])}
            return None
    return result


def estimate_clock(serial: str, samples: int = 7) -> dict[str, float] | None:
    """Estimate device-clock minus laptop-clock with min-RTT midpoint sampling."""
    estimates: list[tuple[float, float]] = []
    if device_state(serial) != "device":
        return None
    for _ in range(samples):
        before = time.time() * 1000.0
        response = run_adb(serial, "shell", "date", "+%s%3N", timeout=3)
        after = time.time() * 1000.0
        value = response.stdout.strip().replace("\r", "")
        if not value.isdigit():
            continue
        device_ms = float(value)
        rtt = after - before
        estimates.append((rtt, device_ms - (before + after) / 2.0))
    if not estimates:
        return None
    rtt, offset = min(estimates, key=lambda item: item[0])
    return {"offset_ms": offset, "uncertainty_ms": rtt / 2.0, "rtt_ms": rtt}

