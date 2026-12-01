import json
import subprocess
import types
from pathlib import Path

import pytest

from partc import runcontrol


def _arguments(**overrides):
    values = dict(
        run_id="r01-normal-01-none", scenario="unit", setting="unit test", network_type="none",
        actual_video_route="none", duration_s=150, phone_ip="127.0.0.1", relay_port=8081,
        partb_url="", phone_serial="PHONE", glasses_serial="GLASSES", laptop_interface=None,
        notes="{}", recognition_runtime="none", disruption_method="none",
    )
    values.update(overrides)
    return values


@pytest.fixture
def stubbed(monkeypatch):
    """Replace adb, git and the monitor launch; everything else in start_run runs for real."""
    calls = {"git": [], "launched": []}
    monkeypatch.setattr(runcontrol, "discover_devices", lambda phone, glasses: (phone, glasses))
    monkeypatch.setattr(runcontrol, "device_info", lambda serial: {"serial": serial})
    monkeypatch.setattr(runcontrol, "git_revision",
                        lambda path: calls["git"].append(Path(path)) or {"commit": "", "branch": "", "dirty": False})

    def fake_popen(args, **kwargs):
        calls["launched"].append(args)
        return types.SimpleNamespace(pid=4242)

    monkeypatch.setattr(runcontrol, "subprocess", types.SimpleNamespace(
        Popen=fake_popen, run=subprocess.run,
        CREATE_NEW_PROCESS_GROUP=getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0),
        CREATE_NO_WINDOW=getattr(subprocess, "CREATE_NO_WINDOW", 0)))
    return calls


def test_start_run_writes_config_and_records_code_revision(tmp_path, stubbed):
    run_dir = runcontrol.start_run(tmp_path, **_arguments())

    config = json.loads((run_dir / "run_config.json").read_text(encoding="utf-8"))
    assert config["run_id"] == "r01-normal-01-none"
    assert config["devices"]["phone"] == {"serial": "PHONE"}
    assert "git" in config["software"]
    # The revision is read from the harness's own part folder (regression: undefined repo_root).
    assert stubbed["git"] == [Path(runcontrol.__file__).resolve().parents[2]]
    assert len(stubbed["launched"]) == 1
    active = json.loads((tmp_path / "state" / "active_run.json").read_text(encoding="utf-8"))
    assert active["pid"] == 4242 and Path(active["run_dir"]) == run_dir


def test_failed_start_leaves_no_run_folder_so_the_session_can_resume(tmp_path, stubbed, monkeypatch):
    def broken(serial):
        raise RuntimeError("adb unavailable")

    monkeypatch.setattr(runcontrol, "device_info", broken)
    with pytest.raises(RuntimeError, match="adb unavailable"):
        runcontrol.start_run(tmp_path, **_arguments())
    assert not (tmp_path / "raw" / "r01-normal-01-none").exists()
    # A retry with working devices now succeeds instead of hitting "already exists".
    monkeypatch.setattr(runcontrol, "device_info", lambda serial: {"serial": serial})
    assert (runcontrol.start_run(tmp_path, **_arguments()) / "run_config.json").exists()
