from __future__ import annotations

GESTURES: tuple[str, ...] = (
    "open_palm",
    "closed_fist",
    "thumbs_up",
    "thumbs_down",
    "peace",
    "pointing_up",
    "ok_sign",
    "rock_horns",
    "i_love_you",
    "three_fingers",
    "four_fingers",
)

UNKNOWN_LABEL = "unknown"
ALL_TRAINING_LABELS = GESTURES + (UNKNOWN_LABEL,)

DISPLAY_NAMES = {
    "open_palm": "Open palm",
    "closed_fist": "Closed fist",
    "thumbs_up": "Thumbs up",
    "thumbs_down": "Thumbs down",
    "peace": "Peace / V sign",
    "pointing_up": "Index pointing up",
    "ok_sign": "OK sign",
    "rock_horns": "Rock horns",
    "i_love_you": "I love you",
    "three_fingers": "Three fingers",
    "four_fingers": "Four fingers",
    "unknown": "Unknown gesture",
}


def validate_label(label: str) -> str:
    normalized = label.strip().lower().replace("-", "_").replace(" ", "_")
    if normalized not in ALL_TRAINING_LABELS:
        expected = ", ".join(ALL_TRAINING_LABELS)
        raise ValueError(f"Unsupported label {label!r}; expected one of: {expected}")
    return normalized

