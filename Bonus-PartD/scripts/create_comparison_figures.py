"""Create the compact Part A/Part D comparison figure set used by Part E.

The older capture processes occasionally interleaved two append-only JSONL writes.
This script preserves those raw files, skips malformed records, and reports the
skip count beside the derived tables.  Every plotted run must have a completion
receipt.

Network: the `attwifi-*` streaming captures and the `gesture-*` captures all ran on
the laptop's Windows Mobile Hotspot (SSID GAVINPURDUE 7734, AT&T Wi-Fi as the
laptop's backhaul).  The folder names and the inherited session metadata say
"AT&T Wi-Fi"; the device diagnostics and each capture's network-continuation.json
are authoritative.  The two run types differ in recognition state (off for
streaming, on for gestures), not in network.

Matched outage runs: if the phone and the glasses ended a run on different Wi-Fi
networks (the phone rejoined PAL3.0 or attwifi after an outage), the run's video
path no longer existed, so that run_id is left out of the outage medians for BOTH
builds and is drawn as a hollow marker.  The reason is written to streaming_runs.csv.
"""
from __future__ import annotations

import argparse
import re
from collections import Counter
from datetime import datetime
import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd


REPO = Path(__file__).resolve().parents[1]  # the Bonus-PartD folder
KNOWN = [
    "open_palm", "closed_fist", "thumbs_up", "thumbs_down", "peace",
    "pointing_up", "ok_sign", "rock_horns", "i_love_you",
    "three_fingers", "four_fingers",
]
LABELS = KNOWN + ["unknown", "no_hand"]
COLORS = {"Part A": "#4C78A8", "Part D": "#F58518"}


def epoch_ms(text: str) -> float:
    return datetime.fromisoformat(text.replace("Z", "+00:00")).timestamp() * 1000


def tolerant_events(path: Path) -> tuple[list[dict], int]:
    rows, malformed = [], 0
    with path.open(encoding="utf-8") as handle:
        for line in handle:
            if not line.strip():
                continue
            try:
                value = json.loads(line)
            except json.JSONDecodeError:
                malformed += 1
                continue
            if isinstance(value, dict):
                rows.append(value)
            else:
                malformed += 1
    return rows, malformed


def connected_ssid(run: Path, device: str) -> str | None:
    """SSID the device was connected to when logs were collected at the end of the run."""
    for path in sorted((run / "device_logs").glob(f"*/{device}-diagnostics.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue

        def strings(value):
            if isinstance(value, str):
                yield value
            elif isinstance(value, dict):
                for item in value.values():
                    yield from strings(item)
            elif isinstance(value, list):
                for item in value:
                    yield from strings(item)

        text = "\n".join(strings(data))
        # Android 14 phone: "TransportInfo: <SSID: "X""; Android 9 glasses: "SSID: "X"]}".
        found = re.findall(r'TransportInfo: <SSID: "([^"]+)"', text) or re.findall(r'SSID: "([^"]+)"\]\}', text)
        if found:
            return found[0]
    return None


def completed_runs(root: Path, build: str, topology: str, recognition: str) -> list[dict]:
    plan = json.loads((root / "session.json").read_text(encoding="utf-8"))
    rows = []
    for planned in plan["runs"]:
        run = root / "raw" / planned["run_id"]
        if not (run / "slot_completed.json").exists():
            continue
        events, malformed = tolerant_events(run / "events.jsonl")
        statuses = []
        for event in events:
            if event.get("event_type") != "parta_status":
                continue
            value = event.get("metric_value")
            try:
                statuses.append((epoch_ms(event["wall_time_utc"]), float(value)))
            except (KeyError, TypeError, ValueError):
                continue
        statuses.sort()
        if len(statuses) < 2:
            continue
        elapsed = (statuses[-1][0] - statuses[0][0]) / 1000
        fps = (statuses[-1][1] - statuses[0][1]) / elapsed if elapsed > 0 else np.nan
        phone_ssid, glasses_ssid = connected_ssid(run, "phone"), connected_ssid(run, "glasses")
        rows.append({
            "root": str(root.relative_to(REPO)), "run_id": planned["run_id"],
            "build": build, "topology": topology, "recognition": recognition,
            "condition": planned["condition"], "rendered_fps": fps,
            "status_window_s": round(elapsed, 1),
            "phone_ssid_after_run": phone_ssid, "glasses_ssid_after_run": glasses_ssid,
            "malformed_jsonl_records": malformed,
        })
    return rows


def mark_split_networks(streams: pd.DataFrame) -> pd.DataFrame:
    """Leave a matched run_id out of the medians for BOTH builds if, in either build, the
    phone and glasses ended that run on different networks (the video path was gone)."""
    streams = streams.copy()
    split = (streams.phone_ssid_after_run.notna() & streams.glasses_ssid_after_run.notna()
             & (streams.phone_ssid_after_run != streams.glasses_ssid_after_run))
    streams["excluded_from_medians"] = False
    streams["exclusion_reason"] = ""
    for row in streams[split].itertuples():
        reason = (f"{row.build}: phone ended on {row.phone_ssid_after_run}, "
                  f"glasses on {row.glasses_ssid_after_run}")
        same_pair = (streams.topology == row.topology) & (streams.recognition == row.recognition) \
            & (streams.run_id == row.run_id)
        streams.loc[same_pair, "excluded_from_medians"] = True
        streams.loc[same_pair, "exclusion_reason"] = reason
    return streams


def f1_rows(truth: list[str], predicted: list[str]) -> pd.DataFrame:
    result = []
    for label in LABELS:
        tp = sum(t == label and p == label for t, p in zip(truth, predicted))
        fp = sum(t != label and p == label for t, p in zip(truth, predicted))
        fn = sum(t == label and p != label for t, p in zip(truth, predicted))
        support = sum(t == label for t in truth)
        precision = tp / (tp + fp) if tp + fp else np.nan
        recall = tp / (tp + fn) if tp + fn else np.nan
        f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
        result.append({"label": label, "precision": precision, "recall": recall,
                       "f1": f1, "support": support})
    return pd.DataFrame(result)


def gesture_run(root: Path, build: str) -> tuple[dict, pd.DataFrame, list[float]]:
    plan = json.loads((root / "session.json").read_text(encoding="utf-8"))
    planned = plan["runs"][0]
    run = root / "raw" / planned["run_id"]
    if not (run / "slot_completed.json").exists():
        raise RuntimeError(f"Gesture capture is incomplete: {run}")
    result = json.loads((run / "run_result.json").read_text(encoding="utf-8"))
    events, malformed = tolerant_events(run / "events.jsonl")
    starts, windows, predictions, inference = {}, [], [], []
    for event in sorted(events, key=lambda row: row.get("wall_time_utc", "")):
        kind = event.get("event_type")
        attrs = event.get("attributes") or {}
        index = attrs.get("prompt_index")
        if kind == "ground_truth_started":
            starts[index] = (epoch_ms(event["wall_time_utc"]), str(event.get("metric_value")))
        elif kind == "ground_truth_ended" and index in starts:
            start, label = starts.pop(index)
            windows.append((start, epoch_ms(event["wall_time_utc"]), label))
        elif kind == "gesture_prediction" and event.get("metric_value") not in (None, "multiple_hands"):
            when = attrs.get("recognition_time_unix_ms")
            predictions.append((float(when) if when else epoch_ms(event["wall_time_utc"]),
                                str(event["metric_value"])))
            if attrs.get("last_inference_ms") is not None:
                inference.append(float(attrs["last_inference_ms"]))
    truth, guessed = [], []
    for start, end, label in windows:
        for when, prediction in predictions:
            if start <= when <= end:
                truth.append(label)
                guessed.append(prediction)
    classes = f1_rows(truth, guessed)
    known_f1 = classes.loc[classes.label.isin(KNOWN), "f1"].mean()
    unknown = classes.loc[classes.label == "unknown", "recall"].iloc[0]
    no_hand = classes.loc[classes.label == "no_hand", "recall"].iloc[0]
    summary = {
        "build": build, "capture": str(root.relative_to(REPO)),
        "duration_s": result["actual_duration_s"], "prompt_windows": len(windows),
        "scored_predictions": len(truth), "prediction_rate_hz": len(predictions) / result["actual_duration_s"],
        "inference_p50_ms": float(np.percentile(inference, 50)),
        "inference_p95_ms": float(np.percentile(inference, 95)),
        "known_gesture_macro_f1": known_f1, "unknown_rejection_rate": unknown,
        "no_hand_correct_rate": no_hand, "malformed_jsonl_records": malformed,
    }
    classes.insert(0, "build", build)
    return summary, classes, inference


def save(fig: plt.Figure, output: Path, stem: str) -> None:
    fig.tight_layout()
    for extension in ("png", "pdf"):
        fig.savefig(output / f"{stem}.{extension}", dpi=220, bbox_inches="tight")
    plt.close(fig)


def annotate_bars(ax: plt.Axes, decimals: int = 1, inside: bool = False) -> None:
    """Label each bar with its value; inside=True writes it near the bar's base so
    scattered run markers above the median cannot hide it."""
    for patch in ax.patches:
        value = patch.get_height()
        x = patch.get_x() + patch.get_width() / 2
        if inside:
            ax.annotate(f"{value:.{decimals}f}", (x, 0), xytext=(0, 6), textcoords="offset points",
                        ha="center", fontsize=10, color="white", fontweight="bold")
        else:
            ax.annotate(f"{value:.{decimals}f}", (x, value),
                        xytext=(0, 4), textcoords="offset points", ha="center", fontsize=9)


def markdown_table(frame: pd.DataFrame) -> str:
    values = [[str(column) for column in frame.columns]]
    values += [["" if pd.isna(value) else str(value) for value in row]
               for row in frame.itertuples(index=False, name=None)]
    header = "| " + " | ".join(values[0]) + " |"
    rule = "|" + "---|" * len(values[0])
    body = ["| " + " | ".join(row) + " |" for row in values[1:]]
    return "\n".join([header, rule, *body])


def make_figures(streams: pd.DataFrame, gestures: pd.DataFrame,
                 classes: pd.DataFrame, output: Path) -> None:
    plt.rcParams.update({"font.size": 10, "axes.titlesize": 12, "axes.labelsize": 10})

    # 1. Same laptop hotspot; streaming runs (recognition off) vs gesture runs (recognition on).
    normal = streams[(streams.condition == "normal") | streams.run_id.str.contains("normal")]
    contexts = ["Streaming runs\nrecognition off", "Gesture runs\nrecognition on"]
    normal = normal.assign(context=normal.recognition.map({"off": contexts[0], "on": contexts[1]}))
    fig, ax = plt.subplots(figsize=(8.2, 4.8))
    width = 0.34
    x = np.arange(len(contexts))
    for offset, build in zip((-width / 2, width / 2), ("Part A", "Part D")):
        values = [normal[(normal.context == context) & (normal.build == build)].rendered_fps.median()
                  for context in contexts]
        ax.bar(x + offset, values, width, color=COLORS[build], label=build)
        for position, context in zip(x + offset, contexts):
            points = normal[(normal.context == context) & (normal.build == build)].rendered_fps
            ax.scatter(np.full(len(points), position), points, color="black", s=20, zorder=3)
    ax.set_xticks(x, contexts); ax.set_ylabel("Rendered frames per second")
    ax.set_title("Laptop hotspot (AT&T backhaul): streaming vs gesture runs")
    ax.text(0.5, -0.23, "Dots are completed runs; bars are medians. Same network; recognition state and run type differ.",
            transform=ax.transAxes, ha="center", fontsize=9)
    ax.legend(frameon=False); ax.grid(axis="y", alpha=.25)
    annotate_bars(ax)
    save(fig, output, "01_fps_streaming_vs_gesture_runs")

    # 2. Part A/D behavior under the matched fault schedule (streaming runs, recognition off).
    direct = streams[streams.recognition == "off"].copy()
    labels = ["Normal", "Wi-Fi outages"]
    fig, ax = plt.subplots(figsize=(8.2, 4.8))
    x = np.arange(2); width = .34
    for offset, build in zip((-width / 2, width / 2), ("Part A", "Part D")):
        values = []
        for condition in ("normal", "wifi"):
            kept = direct[(direct.build == build) & (direct.condition == condition) & ~direct.excluded_from_medians]
            values.append(kept.rendered_fps.median())
        ax.bar(x + offset, values, width, color=COLORS[build], label=build)
        for position, condition in zip(x + offset, ("normal", "wifi")):
            group = direct[(direct.build == build) & (direct.condition == condition)]
            jitter = np.linspace(-.035, .035, len(group)) if len(group) > 1 else np.zeros(len(group))
            excluded = group.excluded_from_medians.to_numpy()
            positions = np.full(len(group), position) + jitter
            ax.scatter(positions[~excluded], group.rendered_fps[~excluded], color="black", s=18, zorder=3)
            ax.scatter(positions[excluded], group.rendered_fps[excluded], facecolors="none",
                       edgecolors="black", s=26, zorder=3)
    ax.set_xticks(x, labels); ax.set_ylabel("Rendered frames per second")
    ax.set_title("Laptop hotspot (AT&T backhaul): matched normal and outage runs")
    if direct.excluded_from_medians.any():
        ax.text(0.5, -0.16, "Hollow markers: matched runs left out of the medians because the phone "
                "ended on a different Wi-Fi network than the glasses.",
                transform=ax.transAxes, ha="center", fontsize=8.5)
    ax.legend(frameon=False); ax.grid(axis="y", alpha=.25); annotate_bars(ax, inside=True)
    save(fig, output, "02_hotspot_fps_by_condition")

    # 3. Inference latency in the matched live-gesture protocol.
    fig, ax = plt.subplots(figsize=(7.2, 4.6))
    x = np.arange(2); width = .33
    ax.bar(x - width / 2, gestures.inference_p50_ms, width, label="p50", color="#72B7B2")
    ax.bar(x + width / 2, gestures.inference_p95_ms, width, label="p95", color="#E45756")
    ax.set_xticks(x, gestures.build); ax.set_ylabel("Inference time (ms)")
    ax.set_title("Live phone inference latency on the hotspot path")
    ax.legend(frameon=False); ax.grid(axis="y", alpha=.25); annotate_bars(ax, 0)
    save(fig, output, "03_live_inference_latency")

    # 4. Application-level recognition KPIs.
    metrics = ["known_gesture_macro_f1", "unknown_rejection_rate", "no_hand_correct_rate"]
    names = ["Known-gesture\nmacro F1", "Unknown\nrejection", "No-hand\ncorrect"]
    fig, ax = plt.subplots(figsize=(8.2, 4.8))
    x = np.arange(3); width = .34
    for offset, (_, row) in zip((-width / 2, width / 2), gestures.iterrows()):
        ax.bar(x + offset, [row[m] for m in metrics], width,
               label=row.build, color=COLORS[row.build])
    ax.set_xticks(x, names); ax.set_ylim(0, 1.08); ax.set_ylabel("Score")
    ax.set_title("Live gesture quality under the matched prompt protocol")
    ax.legend(frameon=False); ax.grid(axis="y", alpha=.25); annotate_bars(ax, 3)
    save(fig, output, "04_live_gesture_summary")

    # 5. Every gesture/category, rather than only the aggregate.
    display = {name: name.replace("_", " ").title() for name in LABELS}
    display["open_palm"] = "Stop"
    x = np.arange(len(LABELS)); width = .38
    fig, ax = plt.subplots(figsize=(12.5, 5.2))
    for offset, build in zip((-width / 2, width / 2), ("Part A", "Part D")):
        indexed = classes[classes.build == build].set_index("label")
        ax.bar(x + offset, [indexed.loc[label, "f1"] for label in LABELS], width,
               label=build, color=COLORS[build])
    ax.set_xticks(x, [display[label] for label in LABELS], rotation=38, ha="right")
    ax.set_ylim(0, 1.08); ax.set_ylabel("F1 score")
    ax.set_title("Live per-class F1: Part A versus Part D")
    ax.legend(frameon=False); ax.grid(axis="y", alpha=.25)
    save(fig, output, "05_live_per_class_f1")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path,
                        default=REPO / "figures" / "parta_vs_partd")
    args = parser.parse_args()
    output = args.output.resolve(); output.mkdir(parents=True, exist_ok=True)

    # All four captures used the laptop's Windows hotspot; see the module docstring.
    hotspot = "Laptop hotspot (AT&T Wi-Fi backhaul)"
    streams = []
    for root, build, topology, recognition in (
        (REPO / "data" / "attwifi-PartA", "Part A", hotspot, "off"),
        (REPO / "data" / "attwifi-PartD", "Part D", hotspot, "off"),
        (REPO / "data" / "gesture-PartA", "Part A", hotspot, "on"),
        (REPO / "data" / "gesture-PartD", "Part D", hotspot, "on"),
    ):
        streams.extend(completed_runs(root, build, topology, recognition))
    stream_frame = mark_split_networks(pd.DataFrame(streams))

    summaries, class_frames = [], []
    for root, build in ((REPO / "data" / "gesture-PartA", "Part A"),
                        (REPO / "data" / "gesture-PartD", "Part D")):
        summary, class_frame, _ = gesture_run(root, build)
        summaries.append(summary); class_frames.append(class_frame)
    gesture_frame = pd.DataFrame(summaries)
    class_frame = pd.concat(class_frames, ignore_index=True)

    stream_frame.to_csv(output / "streaming_runs.csv", index=False)
    gesture_frame.to_csv(output / "gesture_summary.csv", index=False)
    exported_classes = class_frame.rename(columns={"label": "internal_label"})
    exported_classes.insert(2, "label", exported_classes.internal_label.map(
        lambda label: "Stop" if label == "open_palm" else label.replace("_", " ").title()))
    exported_classes.to_csv(output / "gesture_per_class.csv", index=False)
    make_figures(stream_frame, gesture_frame, class_frame, output)

    malformed = stream_frame.groupby(["root", "build"]).malformed_jsonl_records.sum().reset_index()
    excluded = stream_frame[stream_frame.excluded_from_medians][
        ["root", "run_id", "build", "condition", "rendered_fps", "status_window_s", "exclusion_reason"]]
    notes = [
        "# Part A versus Part D figure set", "",
        "Five report-ready comparisons are supplied as PNG and PDF.", "",
        "- Network: every capture here used the laptop's Windows Mobile Hotspot (SSID GAVINPURDUE 7734)",
        "  with AT&T Wi-Fi as the laptop's backhaul. The `attwifi-*` folder names and their session",
        "  metadata say \"AT&T Wi-Fi\"; device diagnostics and `network-continuation.json` show the hotspot.",
        "- Streaming runs (`attwifi-*`) use recognition off (2 normal and 8 outage runs per build).",
        "- Gesture runs (`gesture-*`) use recognition on (the first 300-second verified-prompt pair; the second",
        "  pair is summarized in `Bonus-PartD/data/gesture-repeat2-20261125-comparison/`).",
        "- Rendered FPS here is the status-sampled estimate: change in displayed frames between the first and",
        "  last readable relay status sample (`status_window_s`).",
        "- A matched run_id is left out of the medians for both builds if, in either build, the phone and the",
        "  glasses ended the run on different Wi-Fi networks; such runs are hollow markers in figure 02.",
        "- Gesture prediction samples within a held pose are correlated; support counts are not independent trials.",
        "- Malformed JSONL records caused by concurrent legacy writers were skipped only in derived analysis; raw files were not edited.",
        "", "## Runs left out of the outage medians", "",
        markdown_table(excluded) if len(excluded) else "None.", "",
        "## Malformed records skipped", "",
        markdown_table(malformed), "", "## Gesture summary", "",
        markdown_table(gesture_frame.round(4)), "",
    ]
    (output / "README.md").write_text("\n".join(notes), encoding="utf-8")
    print(gesture_frame.round(4).to_string(index=False))
    print(f"\nWrote five PNG/PDF figures and CSV tables to {output}")


if __name__ == "__main__":
    main()
