"""Offline planning and explicit execution of paired, repeatable field sessions."""
from __future__ import annotations

import argparse
import hashlib
import json
import math
from pathlib import Path
import random
import re
import subprocess
import time

import requests

from .batch import Batch, PROJECT
from .adb import discover_devices
from .runcontrol import start_run, stop_run
from .schema import EventLogger, read_jsonl, utc_now
from .analysis import analyze
from .validation import validate_dataset

CONDITIONS = ('normal', 'wifi', 'loss', 'loss_wifi')


def make_plan(repeats=1, duration=210, seed=536):
    if repeats < 1 or not math.isfinite(duration) or duration < 150:
        raise ValueError('Use at least one repeat and at least 150 seconds per run.')
    rows = []
    for repeat in range(1, repeats + 1):
        pairs = []
        for condition in CONDITIONS:
            for index in range(10):
                pair = f'r{repeat:02d}-{condition}-{index+1:02d}'
                target = ('glasses', 'phone', 'both')[index % 3] if 'wifi' in condition else None
                # Four glasses, three phone, three simultaneous outages per Wi-Fi block.
                actions = []
                if 'loss' in condition:
                    levels = [1, 3, 5, 10, 20]
                    random.Random(seed + repeat * 100 + index).shuffle(levels)
                    actions += [{'at_s': 30 + 18*i, 'kind': 'loss', 'percent': p}
                                for i, p in enumerate(levels)]
                    actions.append({'at_s': 120, 'kind': 'loss', 'percent': 0})
                if target:
                    for second in (60, 80, 100):
                        actions.extend([{'at_s': second, 'kind': 'wifi', 'target': target, 'enabled': False},
                                        {'at_s': second+5, 'kind': 'wifi', 'target': target, 'enabled': True}])
                pairs.append({'pair_id': pair, 'condition': condition, 'repeat': repeat,
                              'duration_s': duration, 'wifi_target': target,
                              'prompt_seed': seed + index, 'actions': sorted(actions, key=lambda a: a['at_s'])})
        random.Random(seed + repeat).shuffle(pairs)
        # Matched blocks; reverse block order on alternating repetitions to expose order effects.
        for runtime in (('none', 'phone') if repeat % 2 else ('phone', 'none')):
            rows.extend({**pair, 'runtime': runtime, 'run_id': pair['pair_id']+'-'+runtime} for pair in pairs)
    return rows


def prepare(root: Path, *, setting, network, route, scenario, repeats=1, duration=210, seed=536,
            run_ids=None):
    rows = make_plan(repeats, duration, seed)
    if run_ids:
        requested = set(run_ids)
        unknown = requested - {row['run_id'] for row in rows}
        if unknown:
            raise ValueError(f'Run IDs not in generated plan: {sorted(unknown)}')
        rows = [row for row in rows if row['run_id'] in requested]
    root.mkdir(parents=True, exist_ok=False)
    config = {'schema_version': 1, 'created_utc': utc_now(), 'setting': setting,
              'network_type': network, 'actual_video_route': route, 'scenario': scenario,
              'seed': seed, 'runs': rows, 'loss_backend': None,
              'loss_note': 'Configure a dedicated Linux egress interface on the actual video path. '
                           'Example: {"tc_prefix": ["ssh", "router", "sudo", "-n", "tc"], "interface": "eth1"}. '
                           'Management must remain reachable during both Wi-Fi outages. '
                           'Configured loss is not measured end-to-end loss.'}
    (root/'session.json').write_text(json.dumps(config, indent=2), encoding='utf-8')
    return config


class Netem:
    """Only owns handle 536: on an otherwise unshaped, dedicated interface."""
    def __init__(self, config):
        if not config or not config.get('tc_prefix'):
            raise ValueError('Loss runs require loss_backend in session.json; no captures started.')
        self.prefix = config['tc_prefix']
        self.interface = config['interface']
        if not isinstance(self.prefix, list) or not all(isinstance(x, str) for x in self.prefix):
            raise ValueError('tc_prefix must be an argv list')
        if not re.fullmatch(r'[A-Za-z0-9_.-]+', self.interface):
            raise ValueError('Invalid loss interface')
        self.owned = False

    def command(self, *args):
        return subprocess.run([*self.prefix, *args], capture_output=True, text=True,
                              check=True, timeout=20).stdout

    def preflight(self):
        current = self.command('qdisc', 'show', 'dev', self.interface)
        if any(line.strip() and 'qdisc noqueue ' not in line for line in current.splitlines()):
            raise RuntimeError('Loss interface already has a qdisc; use a dedicated unshaped interface.')

    def set(self, percent):
        if not 0 <= percent <= 100:
            raise ValueError('Loss must be between 0 and 100 percent')
        self.command('qdisc', 'change' if self.owned else 'add', 'dev', self.interface,
                     'root', 'handle', '536:', 'netem', 'loss', 'random', str(percent)+'%')
        self.owned = True
        return self.command('-s', 'qdisc', 'show', 'dev', self.interface)

    def clear(self):
        if self.owned:
            self.command('qdisc', 'del', 'dev', self.interface, 'root', 'handle', '536:')
            self.owned = False


class Session(Batch):
    def __init__(self, root, phone_ip, phone_serial=None, glasses_serial=None, interface=None, conditions=None,
                 runtimes=None, run_ids=None, expected_ssid=None, relay_host=None):
        self.root = root.resolve()
        self.config = json.loads((root/'session.json').read_text(encoding='utf-8'))
        fingerprint = hashlib.sha256((root/'session.json').read_bytes()).hexdigest()
        snapshot = root/'executed_plan.sha256'
        if snapshot.exists() and snapshot.read_text() != fingerprint:
            raise RuntimeError('Session plan changed since execution; create a new capture folder.')
        self.fingerprint = fingerprint
        self.phone_ip = phone_ip
        # Where the laptop reaches the phone relay. Defaults to the phone's Wi-Fi address; use
        # 127.0.0.1 with `adb forward tcp:8081 tcp:8081` when the laptop is not on the video network.
        self.relay_host = relay_host
        self.interface = interface
        self.expected_ssid = expected_ssid
        self.conditions = set(conditions or CONDITIONS)
        self.runtimes = set(runtimes or ('none', 'phone'))
        self.run_ids = set(run_ids) if run_ids else None
        if self.run_ids:
            unknown = self.run_ids - {r['run_id'] for r in self.config['runs']}
            if unknown:
                raise ValueError(f'Run IDs not in this plan: {sorted(unknown)}')
            self.conditions = {r['condition'] for r in self.config['runs'] if r['run_id'] in self.run_ids}
        self.loss = None
        if self.conditions & {'loss', 'loss_wifi'}:
            self.loss = Netem(self.config['loss_backend'])
            self.loss.preflight()  # Fail before device actions if selected loss runs are unavailable.
        self.phone, self.air = discover_devices(phone_serial, glasses_serial)

    def current_ssid(self, serial):
        output = self.adb(serial, 'shell', 'dumpsys', 'wifi') or ''
        match = re.search(r'^mWifiInfo\s+SSID:\s*"?([^",]+)"?,\s+BSSID:', output, re.MULTILINE)
        return match.group(1).strip() if match else None

    def require_expected_wifi(self, serial, role, timeout=30):
        if not self.expected_ssid:
            return
        deadline = time.monotonic() + timeout
        observed = None
        while time.monotonic() < deadline:
            self.cancel_check()
            observed = self.current_ssid(serial)
            if observed == self.expected_ssid:
                return
            self.sleep(.5)
        raise RuntimeError(
            f'{role} reconnected to {observed or "no Wi-Fi network"!r}; '
            f'expected {self.expected_ssid!r}. Collection stopped to protect the dataset.')

    def restore_wifi(self, serial, role):
        self.adb(serial, 'shell', 'svc', 'wifi', 'enable')
        self.require_expected_wifi(serial, role)

    def execute_action(self, action, logger):
        logger.write('fault_action_requested', 'operator', 'session-runner', attributes=action)
        if action['kind'] == 'wifi':
            targets = ('glasses', 'phone') if action['target'] == 'both' else (action['target'],)
            for target in targets:
                serial = self.air if target == 'glasses' else self.phone
                self.adb(serial, 'shell', 'svc', 'wifi',
                         'enable' if action['enabled'] else 'disable')
            logger.write('disruption_ended' if action['enabled'] else 'disruption_started',
                         'operator', 'session-runner', attributes={'method': 'wifi_'+action['target'], **action})
            # Restore both radios before waiting; checking the first must not
            # extend the second device's scheduled outage.
            if action['enabled']:
                for target in targets:
                    self.require_expected_wifi(self.air if target == 'glasses' else self.phone, target)
        else:
            stats = self.loss.set(action['percent'])
            logger.write('loss_configuration', 'network', 'netem', attributes={**action, 'tc_stats': stats})
            if action['percent'] == 0:
                logger.write('disruption_ended', 'operator', 'session-runner', attributes={'method': 'variable_netem_loss'})
            elif action['at_s'] == 30:
                logger.write('disruption_started', 'operator', 'session-runner', attributes={'method': 'variable_netem_loss'})

    def run_slot(self, row):
        directory = self.root/'raw'/row['run_id']
        if directory.exists():
            result_path = directory/'run_result.json'
            result = json.loads(result_path.read_text()) if result_path.exists() else {}
            if (directory/'slot_completed.json').exists() and qualifies(result, row):
                return
            raise RuntimeError(f'Preserved incomplete attempt at {directory}; inspect it and prepare a new session to retry.')
        self.ensure_stream(restart=True)
        response = requests.post(f'http://{self.relay}:8081/recognition/'+('on' if row['runtime']=='phone' else 'off'), timeout=10)
        response.raise_for_status()
        if response.json().get('enabled') is not (row['runtime']=='phone'):
            raise RuntimeError('Phone did not confirm the requested recognition state.')
        directory = start_run(self.root, run_id=row['run_id'], scenario=self.config['scenario'],
            setting=self.config['setting'], network_type=self.config['network_type'],
            actual_video_route=self.config['actual_video_route'], duration_s=row['duration_s'],
            phone_ip=self.relay, relay_port=8081, partb_url='', phone_serial=self.phone,
            glasses_serial=self.air, laptop_interface=self.interface, notes=json.dumps(row),
            recognition_runtime=row['runtime'], disruption_method=row['condition'] if row['actions'] else 'none')
        logger = EventLogger(directory/'events.jsonl', row['run_id'])
        # Anchor faults to the monitor's actual start, not launcher/ADB startup time.
        try:
            deadline = time.monotonic()+60
            started = None
            while started is None:
                self.cancel_check()
                events = read_jsonl(directory/'events.jsonl')
                started = next((e for e in events if e['event_type']=='run_started'), None)
                if time.monotonic() > deadline:
                    raise RuntimeError('Monitor did not start')
                self.sleep(.2)
            from datetime import datetime
            start_wall = datetime.fromisoformat(started['wall_time_utc'].replace('Z', '+00:00')).timestamp()
            anchor = time.monotonic() - (time.time()-start_wall)
            pending = list(row['actions'])
            print(f"RUN {row['run_id']}; prompts: python -m partc.sessions prompt --root \"{self.root}\"", flush=True)
            while not (directory/'run_result.json').exists():
                self.cancel_check()
                elapsed = time.monotonic()-anchor
                if elapsed > row['duration_s']+90:
                    raise RuntimeError('Monitor timed out')
                while pending and elapsed >= pending[0]['at_s']:
                    self.execute_action(pending.pop(0), logger)
                self.sleep(.2)
            if pending:
                raise RuntimeError('Capture ended before all scheduled interventions')
        finally:
            # Attempt every cleanup even when another restoration fails.
            errors = []
            for restore in (lambda: self.loss.clear() if self.loss else None,
                            lambda: self.restore_wifi(self.air, 'glasses'),
                            lambda: self.restore_wifi(self.phone, 'phone'),
                            lambda: stop_run(self.root, 60)):
                try:
                    restore()
                except Exception as error:
                    errors.append(str(error))
            if errors:
                logger.write('restoration_error', 'operator', 'session-runner', attributes={'errors': errors})
                raise RuntimeError('Cleanup needs attention: '+ '; '.join(errors))
        result = json.loads((directory/'run_result.json').read_text())
        if not qualifies(result, row):
            raise RuntimeError(f"Incomplete run preserved: {row['run_id']}")
        (directory/'slot_completed.json').write_text(json.dumps({'row': row, 'completed_utc': utc_now()}, indent=2))

    def run(self):
        # A lock also covers preparation and restoration between individual captures.
        lock = PROJECT/'session.lock'
        with lock.open('x') as handle:
            handle.write(str(self.root)+'\n'+utc_now())
        try:
            if (PROJECT/'state/active_run.json').exists() or (self.root/'state/active_run.json').exists():
                raise RuntimeError('A capture is already active; stop/finalize it before resuming.')
            self.require_expected_wifi(self.air, 'glasses', timeout=5)
            self.require_expected_wifi(self.phone, 'phone', timeout=5)
            (self.root/'executed_plan.sha256').write_text(self.fingerprint)
            for row in self.config['runs']:
                if (row['condition'] in self.conditions and row['runtime'] in self.runtimes
                        and (self.run_ids is None or row['run_id'] in self.run_ids)):
                    self.run_slot(row)
            report(self.root)
        finally:
            lock.unlink()


def qualifies(result, row):
    return (result.get('outcome') == 'completed' and not result.get('stopped_early', True)
            and result.get('actual_duration_s', 0) >= row['duration_s']-.5)


def report(root, skip_malformed=False):
    import pandas as pd
    analyze(root, skip_malformed=skip_malformed)
    config = json.loads((root/'session.json').read_text())
    summaries = pd.read_csv(root/'processed/run_summaries.csv')
    if summaries.empty:
        raise ValueError('No captured runs to analyze. The prepared plan is not measurement data.')
    plan = pd.DataFrame(config['runs']).drop(columns=['actions'])
    merged = plan.merge(summaries, on='run_id', how='left', suffixes=('', '_measured'))
    merged.to_csv(root/'processed/session_runs.csv', index=False)
    metrics = [c for c in summaries.select_dtypes('number').columns if c not in ('run_id', 'duration_s')]
    pairs = []
    for pair, block in merged.groupby('pair_id'):
        a = block[block.runtime=='none']; b = block[block.runtime=='phone']
        if len(a)!=1 or len(b)!=1:
            continue
        rows = [a.iloc[0], b.iloc[0]]
        valid = all((root/'raw'/r.run_id/'slot_completed.json').exists() for r in rows)
        pairs.append({'pair_id': pair, 'condition': rows[0]['condition'], 'valid_pair': valid,
                      **{m+'_phone_minus_none': rows[1][m]-rows[0][m] if valid else None for m in metrics}})
    pd.DataFrame(pairs).to_csv(root/'processed/paired_inference_effect.csv', index=False)
    import matplotlib.pyplot as plt
    fig, axes = plt.subplots(1, 3, figsize=(14, 4))
    for ax, metric in zip(axes, ('rendered_fps', 'receive_to_display_p50_ms', 'sent_payload_mbps')):
        for index, condition in enumerate(CONDITIONS):
            values = [p.get(metric+'_phone_minus_none') for p in pairs if p['condition']==condition and p['valid_pair']]
            values = [v for v in values if v is not None and pd.notna(v)]
            ax.scatter([index]*len(values), values)
        ax.axhline(0, color='gray', linewidth=.8)
        ax.set(xticks=range(4), xticklabels=CONDITIONS, title=metric, ylabel='Inference on minus off')
    fig.tight_layout()
    for extension in ('png', 'pdf'):
        fig.savefig(root/'figures'/f'paired_inference_effect.{extension}')
    plt.close(fig)
    issues = validate_dataset(root)
    (root/'processed/validation.json').write_text(json.dumps(issues, indent=2))
    completed = []
    for row in config['runs']:
        path = root/'raw'/row['run_id']
        result = json.loads((path/'run_result.json').read_text()) if (path/'run_result.json').exists() else {}
        if (path/'slot_completed.json').exists() and qualifies(result, row):
            completed.append(row)
    (root/'processed/session_progress.json').write_text(json.dumps({
        'planned': len(config['runs']), 'completed': len(completed),
        'complete': len(completed)==len(config['runs']),
        'missing_or_incomplete': [r['run_id'] for r in config['runs'] if r not in completed],
        'course_note': 'This session covers one declared use scenario. Multiple real settings/networks and verified AI ground truth are still required.'}, indent=2))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='command', required=True)
    prep = sub.add_parser('prepare')
    prep.add_argument('--root', type=Path, required=True)
    for name in ('setting', 'network', 'route', 'scenario'):
        prep.add_argument('--'+name, required=True)
    prep.add_argument('--repeats', type=int, default=1)
    prep.add_argument('--duration', type=float, default=210)
    prep.add_argument('--seed', type=int, default=536)
    prep.add_argument('--run-ids', nargs='+',
                      help='Prepare only these generated run IDs instead of the full plan.')
    run = sub.add_parser('run')
    run.add_argument('--root', type=Path, required=True)
    run.add_argument('--phone-ip', required=True)
    run.add_argument('--phone-serial'); run.add_argument('--glasses-serial')
    run.add_argument('--interface')
    run.add_argument('--conditions', nargs='+', choices=CONDITIONS,
                     help='Run only these conditions; other slots remain pending.')
    run.add_argument('--runtimes', nargs='+', choices=('none', 'phone'),
                     help='Run only these recognition runtimes; other slots remain pending.')
    run.add_argument('--run-ids', nargs='+',
                     help='Run only these planned run IDs (in plan order); other slots remain pending.')
    run.add_argument('--relay-host',
                     help='Host the laptop uses for the phone relay (default: --phone-ip). '
                          'Use 127.0.0.1 with adb forward when the laptop is off the video network.')
    run.add_argument('--expected-ssid',
                     help='Stop unless both devices use this SSID before and after Wi-Fi outages.')
    for name in ('analyze', 'prompt'):
        p = sub.add_parser(name); p.add_argument('--root', type=Path, required=True)
        if name == 'analyze':
            p.add_argument('--skip-malformed', action='store_true',
                           help='Leave malformed events.jsonl lines out of the analysis and list them in '
                                'processed/skipped_malformed_records.csv (default: stop on the first one).')
    args = vars(parser.parse_args()); command = args.pop('command')
    if command == 'prepare':
        config = prepare(**args)
        print(f"Prepared {len(config['runs'])} slots. No devices contacted or captures started.")
    elif command == 'run':
        Session(**args).run()
    elif command == 'analyze':
        report(args['root'], skip_malformed=args['skip_malformed'])
    else:
        from .runcontrol import active_run
        from .prompts import run_prompts
        state = active_run(args['root'])
        config = json.loads((args['root']/'session.json').read_text())
        row = next(r for r in config['runs'] if r['run_id']==state['run_id'])
        run_prompts(Path(state['run_dir']), 2, 4, 2, row['prompt_seed'])


if __name__ == '__main__':
    main()
