from collections import Counter
from unittest.mock import Mock

from partc.batch import Batch, plan
from partc import adb


def test_batch_keeps_10_5_5_and_only_automatable_stream_faults():
    rows=plan()
    assert Counter(row['scenario'] for row in rows)=={'normal':10,'wifi_outage':5,'severe_disruption':5}
    assert sum(row['duration_s'] for row in rows)==4200
    assert all(row['intervention_end_s'] < row['duration_s'] for row in rows if row['disruption_method']!='none')
    assert all('weak_signal' not in row['disruption_method'] for row in rows)


def test_wifi_fault_is_restored_and_sender_fault_restarts_only_sender():
    batch=object.__new__(Batch)
    batch.air='air'
    batch.adb=Mock()
    batch.start_sender=Mock()
    batch.fault('glasses_wifi_off_20s',True)
    batch.fault('glasses_wifi_off_20s',False)
    assert batch.adb.call_args_list[0].args==('air','shell','svc','wifi','disable')
    assert batch.adb.call_args_list[1].args==('air','shell','svc','wifi','enable')
    batch.fault('sender_process_interruption_40s',False)
    batch.start_sender.assert_called_once()


def test_android_counter_fallback_uses_actual_proc_values(monkeypatch):
    monkeypatch.setattr(adb,'device_state',lambda serial:'device')
    def run(serial,*args,**kwargs):
        return Mock(stdout=' wlan0: 1234 0 0 0 0 0 0 0 5678 0 0 0 0 0 0 0\n' if args[-1]=='/proc/net/dev' else '')
    monkeypatch.setattr(adb,'run_adb',run)
    assert adb.interface_counters('air')=={'rx_bytes':1234,'tx_bytes':5678}
