from __future__ import annotations

import random
import time
from pathlib import Path

from .schema import EventLogger

LABELS = [
    "open_palm", "closed_fist", "thumbs_up", "thumbs_down", "peace",
    "pointing_up", "ok_sign", "rock_horns", "i_love_you", "three_fingers",
    "four_fingers", "no_hand", "unknown",
]


def display_label(label: str) -> str:
    """Return a presentation name without changing the model/raw-data class ID."""
    if label == "open_palm":
        return "Stop"
    if label == "no_hand":
        return "No hand"
    if label == "ok_sign":
        return "OK sign"
    return label.replace("_", " ").capitalize()


def run_prompts(run_dir: Path, repeats: int, hold_s: float, transition_s: float, seed: int) -> None:
    run_id = run_dir.name
    logger = EventLogger(run_dir / "events.jsonl", run_id)
    order = LABELS * repeats
    random.Random(seed).shuffle(order)
    print("Prompts are intended actions. Press Enter only after visually verifying the pose.")
    for index, label in enumerate(order, 1):
        if (run_dir / "run_result.json").exists() or (run_dir / "stop.request").exists():
            print("Run ended; stopping gesture prompts.")
            return
        logger.write("transition_started", "operator", "gesture-prompter", metric_name="intended_label", metric_value=label, unit="label", attributes={"prompt_index": index})
        shown = display_label(label)
        print(f"\n[{index}/{len(order)}] Transition, then prepare: {shown}")
        time.sleep(transition_s)
        logger.write("prompt_presented", "operator", "gesture-prompter", metric_name="intended_label", metric_value=label, unit="label", attributes={"prompt_index": index})
        response = input("Press Enter if pose is visibly correct; type s to skip: ").strip().lower()
        if (run_dir / "run_result.json").exists() or (run_dir / "stop.request").exists():
            print("Run ended; this pose was not scored.")
            return
        if response == "s":
            logger.write("prompt_unverified", "operator", "gesture-prompter", metric_name="intended_label", metric_value=label, unit="label", attributes={"prompt_index": index})
            continue
        logger.write("ground_truth_started", "operator", "gesture-prompter", metric_name="verified_label", metric_value=label, unit="label", attributes={"prompt_index": index, "verification": "operator_visual"})
        print(f"Hold {shown} for {hold_s:.1f} seconds…")
        time.sleep(hold_s)
        logger.write("ground_truth_ended", "operator", "gesture-prompter", metric_name="verified_label", metric_value=label, unit="label", attributes={"prompt_index": index, "verification": "operator_visual"})

