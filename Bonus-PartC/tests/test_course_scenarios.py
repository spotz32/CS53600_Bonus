import json
from pathlib import Path


def test_course_scenario_plan_contains_only_retained_captures():
    root = Path(__file__).resolve().parents[1]
    plan = json.loads((root / "config" / "course-scenarios.json").read_text())

    assert [scenario["id"] for scenario in plan["scenarios"]] == [
        "original_ethernet_backhaul",
        "attwifi",
    ]
    assert [scenario["capture_root"] for scenario in plan["scenarios"]] == [
        "data/capture 1",
        "data/attwifi-PartA",
    ]
    assert plan["planned_total_duration_s"] == sum(
        scenario["runs"] * scenario["duration_s"]
        for scenario in plan["scenarios"]
    )
