"""Run and preserve a real, automated 10/5/5 Part A streaming evaluation."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import time

import psutil
import requests

from .adb import discover_devices, run_adb, device_state
from .analysis import analyze
from .runcontrol import start_run, stop_run, active_run
from .schema import EventLogger, utc_now
from .validation import validate_dataset

PROJECT = Path(__file__).resolve().parents[2]
SENDER = 'edu.purdue.cs536.smartglass.sender'
RECEIVER = 'edu.purdue.cs536.smartglass.receiver'


def plan():
    rows = json.loads((PROJECT/'config/run-plan.json').read_text())['runs']
    severe = [
        ('glasses_wifi_off_60s', 120),
        ('sender_process_interruption_40s', 100),
        ('receiver_process_interruption_40s', 100),
        ('repeated_wifi_disconnects', 100),
        ('sender_process_interruption_90s', 150),
    ]
    for row in rows:
        if row['scenario'] == 'severe_disruption':
            row['disruption_method'], row['intervention_end_s'] = severe[int(row['run_id'][-2:])-1]
    return rows


class Batch:
    def __init__(self, instance: str, phone_ip: str):
        if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_-]{0,50}', instance):
            raise ValueError('Invalid instance name')
        self.root = PROJECT/'instances'/instance
        self.root.mkdir(parents=True, exist_ok=True)
        self.phone, self.air = discover_devices()
        self.phone_ip = phone_ip
        self.instance = instance
        self.manifest_path = self.root/'batch.json'
        if self.manifest_path.exists():
            self.manifest = json.loads(self.manifest_path.read_text())
            if self.manifest.get('state') == 'completed':
                raise RuntimeError('Instance already completed; choose a new instance name.')
        else:
            self.manifest = {'instance': instance, 'evaluation_scope':'part_a_streaming_only',
                             'started_utc':utc_now(), 'state':'preparing', 'runs':[],
                             'phone_serial':self.phone,'glasses_serial':self.air,
                             'actual_video_route':'Air2 -> Windows hotspot WLAN -> phone -> Windows hotspot WLAN -> laptop',
                             'notes':'Automated real-device tests. Physical location and wearer motion not observed. No gesture evaluation. No packet-loss percentage is assumed.'}
        (self.root/'config').mkdir(exist_ok=True)
        for name in ('experiment-matrix.json', 'course-scenarios.json'):
            shutil.copyfile(PROJECT/'config'/name,self.root/'config'/name)
        (self.root/'config/run-plan.json').write_text(json.dumps({'instance':instance,'runs':plan()},indent=2))
        self.save()

    @property
    def relay(self):
        """Host the laptop uses for the phone relay; the phone's Wi-Fi address unless overridden."""
        return getattr(self, 'relay_host', None) or self.phone_ip

    def save(self, **updates):
        self.manifest.update(updates)
        self.manifest['updated_utc'] = utc_now()
        temporary = self.manifest_path.with_suffix('.tmp')
        temporary.write_text(json.dumps(self.manifest,indent=2))
        os.replace(temporary,self.manifest_path)

    def adb(self, serial, *args):
        result = run_adb(serial, *args, timeout=15)
        if result.returncode:
            raise RuntimeError(f'ADB failed on {serial}: {result.stderr or result.stdout}')
        return result.stdout

    def cancel_check(self):
        if (self.root/'cancel.request').exists():
            raise InterruptedError('Batch cancellation requested')

    def sleep(self, seconds):
        deadline = time.monotonic()+seconds
        while time.monotonic()<deadline:
            self.cancel_check()
            time.sleep(min(.5, max(0,deadline-time.monotonic())))

    def start_sender(self):
        self.adb(self.air,'shell','am','force-stop',SENDER)
        self.adb(self.air,'shell','am','start','-n',SENDER+'/.MainActivity',
                 '--es','host',self.phone_ip,'--ei','port','5000','--ei','relay_port','8081',
                 '--ei','rotation','0','--ez','auto_start','true')

    def start_receiver(self):
        self.adb(self.phone,'shell','input','keyevent','KEYCODE_WAKEUP')
        self.adb(self.phone,'shell','wm','dismiss-keyguard')
        self.adb(self.phone,'shell','am','force-stop',RECEIVER)
        self.adb(self.phone,'shell','am','start','-n',RECEIVER+'/.MainActivity',
                 '--ez','auto_start','true','--ez','recognition_enabled','false')

    def ensure_stream(self, restart=False):
        self.cancel_check()
        if device_state(self.air) != 'device' or device_state(self.phone) != 'device':
            raise RuntimeError('Keep both USB devices connected; batch stopped before the next run.')
        self.adb(self.air,'shell','svc','wifi','enable')
        self.adb(self.phone,'shell','svc','wifi','enable')
        deadline = time.monotonic()+90
        previous = None
        if restart:
            self.start_receiver()
            self.sleep(2)
            self.start_sender()
        while time.monotonic()<deadline:
            self.cancel_check()
            try:
                relay = self.relay
                requests.post(f'http://{relay}:8081/recognition/off',timeout=2).raise_for_status()
                status=requests.get(f'http://{relay}:8081/status',timeout=2).json()
                frames=int(status['frames'])
                if previous is not None and frames>previous:
                    return
                previous=frames
            except (requests.RequestException, ValueError, KeyError):
                pass
            self.sleep(2)
        raise RuntimeError('Streaming did not recover within 90 seconds; subsequent runs were not started.')

    def fault(self, method, enable):
        if 'wifi' in method:
            self.adb(self.air,'shell','svc','wifi','disable' if enable else 'enable')
        elif method.startswith('sender_'):
            if enable: self.adb(self.air,'shell','am','force-stop',SENDER)
            else: self.start_sender()
        elif method.startswith('receiver_'):
            if enable: self.adb(self.phone,'shell','am','force-stop',RECEIVER)
            else: self.start_receiver()
        else:
            raise ValueError('Unsupported automatic fault: '+method)

    def adopt(self):
        original = PROJECT/'raw/normal-01'
        target = self.root/'raw/normal-01'
        if target.exists() or not original.exists(): return
        self.save(state='waiting_for_initial_capture', current_run='normal-01')
        state_path=PROJECT/'state/active_run.json'
        if state_path.exists():
            state=active_run(PROJECT)
            if state['run_id'] != 'normal-01': raise RuntimeError('Another capture is active.')
            deadline=time.monotonic()+300
            while not (original/'run_result.json').exists():
                self.cancel_check()
                if not psutil.pid_exists(state['pid']) or time.monotonic()>deadline:
                    raise RuntimeError('Original capture did not finish; preserving it for inspection.')
                self.sleep(1)
            stop_run(PROJECT,60)
        if not (original/'run_result.json').exists():
            raise RuntimeError('Original capture lacks a result; it was not relabeled as completed.')
        target.parent.mkdir(exist_ok=True)
        shutil.copytree(original,target)
        self.record(target, adopted_from=str(original))

    def record(self, directory, **attrs):
        result=json.loads((directory/'run_result.json').read_text())
        self.manifest['runs']=[row for row in self.manifest['runs'] if row['run_id']!=directory.name]
        self.manifest['runs'].append({'run_id':directory.name,**result,**attrs})
        self.save()
        print(f"SAVED {directory.name}: {result['outcome']}, {result['actual_duration_s']:.1f} s",flush=True)

    def run_one(self, row):
        run_id=row['run_id']
        directory=self.root/'raw'/run_id
        if (directory/'run_result.json').exists():
            self.record(directory)
            return
        self.ensure_stream(restart=True)
        start_run(self.root,run_id=run_id,scenario=row['scenario'],
                  setting='Automated normal-use streaming; physical location and wearer motion not recorded',
                  network_type='other',actual_video_route=self.manifest['actual_video_route'],
                  duration_s=row['duration_s'],phone_ip=self.phone_ip,relay_port=8081,
                  partb_url='',phone_serial=self.phone,glasses_serial=self.air,
                  laptop_interface='Local Area Connection* 2',notes=f'Instance {self.instance}. Automated real-device fault: {row["disruption_method"]}.',
                  recognition_runtime='none',disruption_method=row['disruption_method'])
        self.save(state='running',current_run=run_id, current_condition=row['scenario'],current_run_started_utc=utc_now())
        print(f"START {run_id} ({row['duration_s']} s; {row['disruption_method']})",flush=True)
        logger=EventLogger(directory/'events.jsonl',run_id)
        start=time.monotonic()
        applied=False
        restored=False
        next_cycle=60.0
        cycle_on=False
        method=row['disruption_method']
        try:
            while not (directory/'run_result.json').exists():
                self.cancel_check()
                elapsed=time.monotonic()-start
                if elapsed>row['duration_s']+90:
                    raise RuntimeError('Monitor exceeded its expected duration.')
                if method!='none' and elapsed>=row['intervention_start_s'] and not applied:
                    logger.write('disruption_started','operator','automated-adb',attributes={'method':method,'actual_action':'apply','instance':self.instance})
                    self.fault(method,True)
                    applied=True; cycle_on=True; next_cycle=elapsed+5
                    print('FAULT ON '+run_id,flush=True)
                if applied and not restored:
                    if elapsed>=row['intervention_end_s']:
                        self.fault(method,False)
                        logger.write('disruption_ended','operator','automated-adb',attributes={'method':method,'actual_action':'restore requested; recovery measured separately'})
                        restored=True; cycle_on=False
                        print('FAULT RESTORED '+run_id,flush=True)
                    elif method=='repeated_wifi_disconnects' and elapsed>=next_cycle:
                        cycle_on=not cycle_on
                        self.fault(method,cycle_on)
                        logger.write('fault_cycle','glasses','automated-adb',attributes={'method':method,'wifi_enabled':not cycle_on})
                        next_cycle=elapsed+5
                self.sleep(.5)
        finally:
            if applied and not restored:
                try:
                    self.fault(method,False)
                    logger.write('disruption_ended','operator','automated-adb',attributes={'method':method,'restoration':'cleanup after interruption'})
                except Exception as error:
                    logger.write('restoration_error','operator','automated-adb',attributes={'error':str(error)})
            if (self.root/'state/active_run.json').exists():
                stop_run(self.root,60)
        self.record(directory)

    def report(self):
        analyze(self.root)
        issues=validate_dataset(self.root)
        (self.root/'validation.json').write_text(json.dumps(issues,indent=2))
        runs=self.manifest['runs']
        counts={scenario:sum(row.get('outcome')=='completed' and row.get('actual_duration_s',0)>=30
                            for row in runs if row['run_id'].startswith(scenario+'-'))
                for scenario in ('normal','wifi_outage','severe_disruption')}
        total=sum(row.get('actual_duration_s',0) for row in runs)
        text=f'''# {self.instance}: Part A streaming evaluation

Real saved attempts: {len(runs)} / 20. Actual recorded duration: {total/60:.2f} minutes.
Completed counts: {json.dumps(counts)}.

All runs evaluate Part A only, with recognition disabled. Raw logs are under raw/;
processed/ contains metrics and disruption intervals; figures/ contains PNG/PDF charts.
batch.json lists every result and status. No missing observation was fabricated.

The severe tests use controlled prolonged Wi-Fi loss and sender/receiver process
interruptions. They do not establish physical weak-signal conditions or a measured
packet-loss percentage. No user location, gesture, or motion was assumed.

This requested 10/5/5 condition plan is not proof of the course's separate
requirement for 10+ runs per use scenario. Review validation.json and actual results.
'''
        (self.root/'REPORT.md').write_text(text)
        self.save(completed_counts=counts,actual_total_duration_s=total,validation_errors=sum(issue['severity']=='error' for issue in issues))

    def run(self):
        try:
            self.adopt()
            for row in plan(): self.run_one(row)
            self.report()
            self.save(state='completed',ended_utc=utc_now(),current_run=None)
            print('BATCH COMPLETED '+str(self.root),flush=True)
        except Exception as error:
            self.save(state='stopped_with_error',error=str(error))
            try: self.report()
            except Exception as report_error: print('Report error: '+str(report_error),flush=True)
            raise


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--instance',required=True)
    parser.add_argument('--phone-ip',required=True)
    args=parser.parse_args()
    Batch(args.instance,args.phone_ip).run()


if __name__=='__main__': main()
