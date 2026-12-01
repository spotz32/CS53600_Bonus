from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path

from .analysis import analyze
from .collector import monitor
from .prompts import run_prompts
from .runcontrol import active_run, collect_logs, start_run, stop_run
from .validation import validate_dataset
from .schema import EventLogger, read_jsonl

ROOT = Path(__file__).resolve().parents[2]


def parser() -> argparse.ArgumentParser:
    result = argparse.ArgumentParser(description="CS 536 Part C experiment tools")
    commands = result.add_subparsers(dest="command", required=True)
    start = commands.add_parser("start")
    start.add_argument("--run-id", required=True); start.add_argument("--scenario", required=True)
    start.add_argument("--setting", required=True); start.add_argument("--network-type", required=True)
    start.add_argument("--actual-video-route", required=True); start.add_argument("--duration", type=float, required=True)
    start.add_argument("--phone-ip", required=True); start.add_argument("--relay-port", type=int, default=8081)
    start.add_argument("--partb-url", default="http://127.0.0.1:8000")
    start.add_argument("--phone-serial"); start.add_argument("--glasses-serial")
    start.add_argument('--recognition-runtime', choices=['none', 'phone', 'laptop'], default='none')
    start.add_argument('--disruption-method', default='none')
    start.add_argument("--laptop-interface"); start.add_argument("--notes", default="")
    stop = commands.add_parser("stop"); stop.add_argument("--timeout", type=float, default=20)
    collect = commands.add_parser("collect"); collect.add_argument("--run-id")
    monitor_parser = commands.add_parser("monitor"); monitor_parser.add_argument("--run-dir", type=Path, required=True)
    prompt = commands.add_parser("prompt"); prompt.add_argument("--run-id"); prompt.add_argument("--repeats", type=int, default=1); prompt.add_argument("--hold", type=float, default=4); prompt.add_argument("--transition", type=float, default=2); prompt.add_argument("--seed", type=int, default=536)
    validate = commands.add_parser("validate"); validate.add_argument("--issues-csv", type=Path, default=ROOT / "processed" / "validation_issues.csv")
    analysis = commands.add_parser("analyze"); analysis.add_argument("--stall-threshold-ms", type=float, default=500); analysis.add_argument("--max-clock-uncertainty-ms", type=float, default=25)
    commands.add_parser("check")
    mark = commands.add_parser("mark-pause"); mark.add_argument("--kind", choices=["start", "end"], required=True); mark.add_argument("--reason", required=True)
    disruption = commands.add_parser('mark-disruption')
    disruption.add_argument('--kind', choices=['start', 'end'], required=True)
    disruption.add_argument('--method', required=True)
    disruption.add_argument('--notes', default='')
    return result


def main() -> None:
    args = parser().parse_args()
    if args.command == "start":
        path = start_run(ROOT, run_id=args.run_id, scenario=args.scenario, setting=args.setting, network_type=args.network_type, actual_video_route=args.actual_video_route, duration_s=args.duration, phone_ip=args.phone_ip, relay_port=args.relay_port, partb_url=args.partb_url, phone_serial=args.phone_serial, glasses_serial=args.glasses_serial, laptop_interface=args.laptop_interface, notes=args.notes, recognition_runtime=args.recognition_runtime, disruption_method=args.disruption_method)
        print(f"Started {args.run_id}; raw trace: {path}")
    elif args.command == "stop":
        print(f"Stopped and collected: {stop_run(ROOT, args.timeout)}")
    elif args.command == "collect":
        run_dir = ROOT / "raw" / args.run_id if args.run_id else Path(active_run(ROOT)["run_dir"])
        collect_logs(run_dir); print(f"Collected logs into {run_dir}")
    elif args.command == "monitor":
        raise SystemExit(monitor(args.run_dir))
    elif args.command == "prompt":
        run_dir = ROOT / "raw" / args.run_id if args.run_id else Path(active_run(ROOT)["run_dir"])
        run_prompts(run_dir, args.repeats, args.hold, args.transition, args.seed)
    elif args.command == "validate":
        issues = validate_dataset(ROOT); args.issues_csv.parent.mkdir(exist_ok=True)
        with args.issues_csv.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=["run_id", "severity", "message"]); writer.writeheader(); writer.writerows(issues)
        print(json.dumps(issues, indent=2)); raise SystemExit(1 if any(row["severity"] == "error" for row in issues) else 0)
    elif args.command == "analyze":
        analyze(ROOT, args.stall_threshold_ms, args.max_clock_uncertainty_ms); print(f"Wrote {ROOT / 'processed'} and {ROOT / 'figures'}")
    elif args.command == "check":
        _check()
    elif args.command == "mark-pause":
        state = active_run(ROOT); run_dir = Path(state["run_dir"])
        EventLogger(run_dir / "events.jsonl", state["run_id"]).write(f"intentional_pause_{'started' if args.kind == 'start' else 'ended'}", "operator", "partc-cli", attributes={"reason": args.reason})
        print(f"Marked intentional pause {args.kind}: {args.reason}")
    elif args.command == 'mark-disruption':
        state = active_run(ROOT)
        EventLogger(Path(state['run_dir']) / 'events.jsonl', state['run_id']).write(
            'disruption_started' if args.kind == 'start' else 'disruption_ended',
            'operator', 'partc-cli', attributes={'method': args.method, 'notes': args.notes})
        print(f'Marked disruption {args.kind}: {args.method}; retained in stall/failure metrics.')


def _check() -> None:
    matrix_path = ROOT / "config" / "experiment-matrix.json"
    matrix = json.loads(matrix_path.read_text(encoding="utf-8"))
    expected = {
        scenario["id"]: int(scenario.get("runs", matrix.get("runs_per_scenario", 10)))
        for scenario in matrix["scenarios"]
    }
    rows = []
    for path in sorted((ROOT / "raw").glob("*/run_config.json")):
        config = json.loads(path.read_text(encoding="utf-8")); result_path = path.parent / "run_result.json"
        result = json.loads(result_path.read_text(encoding="utf-8")) if result_path.exists() else {}
        events = read_jsonl(path.parent / 'events.jsonl')
        verified_fault = any(event.get('event_type') == 'disruption_started' for event in events)
        rows.append({"run_id": config['run_id'], "scenario": config["scenario"], "duration": float(result.get("actual_duration_s", 0)), "outcome": result.get("outcome", "incomplete"), 'fault_observed': verified_fault})
    total = sum(row["duration"] for row in rows)
    counts = {
        scenario: sum(row["scenario"] == scenario and row["duration"] >= 30 and row["outcome"] == "completed" for row in rows)
        for scenario in expected
    }
    completed_total = sum(row["duration"] for row in rows if row["outcome"] == "completed" and row["duration"] >= 30)
    report = {"qualifying_completed_runs_by_scenario": counts, "required_runs_by_scenario": expected, "total_duration_s_all_attempts": total, "total_duration_s_qualifying_completed": completed_total, "completed_total_exceeds_one_hour": completed_total > 3600, "each_scenario_meets_required_run_count": all(counts[name] >= required for name, required in expected.items()), "failed_or_incomplete_attempts": sum(row["outcome"] != "completed" for row in rows)}
    planned = json.loads((ROOT / 'config/run-plan.json').read_text())['runs']
    observed = {row['run_id']: row for row in rows}
    report['planned_run_status'] = {run['run_id']: observed.get(run['run_id'], {}).get('outcome', 'not_recorded') for run in planned}
    report['unverified_stress_runs'] = [row['run_id'] for row in rows if row['scenario'] in {'wifi_outage','severe_disruption'} and not row['fault_observed']]
    report['course_requirement_note'] = matrix.get('course_requirement_note')
    report['planned_run_ids_complete'] = all(observed.get(run['run_id'], {}).get('outcome') == 'completed' for run in planned)
    print(json.dumps(report, indent=2))
    ready = (report['completed_total_exceeds_one_hour'] and report['each_scenario_meets_required_run_count']
             and report['planned_run_ids_complete'] and not report['unverified_stress_runs'])
    raise SystemExit(0 if ready else 2)


if __name__ == "__main__":
    main()

