from collections import Counter
import json
from unittest.mock import Mock

import pytest

from partc.sessions import make_plan, prepare, Netem, Session, qualifies


def test_paired_blocks_are_exact_replicas_and_cover_devices():
    rows = make_plan(2)
    assert len({r['run_id'] for r in rows}) == 160
    for repeat in (1, 2):
        block = [r for r in rows if r['repeat']==repeat]
        assert Counter((r['runtime'], r['condition']) for r in block) == {
            (runtime, condition): 10 for runtime in ('none','phone')
            for condition in ('normal','wifi','loss','loss_wifi')}
        for pair in {r['pair_id'] for r in block}:
            a, b = [r for r in block if r['pair_id']==pair]
            assert a['actions'] == b['actions']
            assert a['prompt_seed'] == b['prompt_seed']
        for condition in ('wifi','loss_wifi'):
            assert Counter(r['wifi_target'] for r in block if r['runtime']=='none' and r['condition']==condition) == {'glasses':4,'phone':3,'both':3}
    assert rows[0]['runtime']=='none' and rows[80]['runtime']=='phone'
    assert make_plan(seed=1) == make_plan(seed=1)
    assert make_plan(seed=1) != make_plan(seed=2)


def test_prepare_is_offline_and_preserves_existing_directory(tmp_path, monkeypatch):
    monkeypatch.setattr('partc.sessions.discover_devices', Mock(side_effect=AssertionError('device contact')))
    root = tmp_path/'capture 1'
    prepare(root, setting='desk', network='wifi', route='local', scenario='office')
    assert len(json.loads((root/'session.json').read_text())['runs'])==80
    assert not (root/'raw').exists()
    with pytest.raises(FileExistsError):
        prepare(root, setting='desk', network='wifi', route='local', scenario='office')


def test_prepare_can_select_a_small_generated_run_set(tmp_path):
    root = tmp_path/'selected'
    selected = ['r01-normal-01-none', 'r01-wifi-01-none']
    config = prepare(root, setting='desk', network='wifi', route='local', scenario='office',
                     duration=150, run_ids=selected)
    assert [row['run_id'] for row in config['runs']] == selected
    assert all(row['duration_s'] == 150 for row in config['runs'])
    with pytest.raises(ValueError, match='Run IDs not in generated plan'):
        prepare(tmp_path/'bad', setting='desk', network='wifi', route='local',
                scenario='office', run_ids=['not-a-run'])


@pytest.mark.parametrize('duration', [30, 0, float('nan'), float('inf')])
def test_short_or_nonfinite_plans_rejected(duration):
    with pytest.raises(ValueError):
        make_plan(duration=duration)


def test_wifi_both_and_netem_do_real_actions():
    runner = object.__new__(Session)
    runner.air, runner.phone = 'air', 'phone'
    runner.adb = Mock(); runner.loss = Mock(); runner.expected_ssid = None
    logger = Mock()
    runner.execute_action({'kind':'wifi','target':'both','enabled':False}, logger)
    assert [c.args for c in runner.adb.call_args_list] == [
        ('air','shell','svc','wifi','disable'), ('phone','shell','svc','wifi','disable')]
    runner.execute_action({'kind':'loss','percent':10,'at_s':30}, logger)
    runner.loss.set.assert_called_once_with(10)


def test_expected_ssid_guard_rejects_wrong_reconnect():
    runner = object.__new__(Session)
    runner.expected_ssid = 'GAVINPURDUE 7734'
    runner.adb = Mock(return_value='mWifiInfo SSID: "attwifi", BSSID: 00:11:22:33:44:55, RSSI: -40')
    runner.cancel_check = Mock()
    runner.sleep = Mock()
    with pytest.raises(RuntimeError, match='attwifi.*GAVINPURDUE 7734'):
        runner.require_expected_wifi('phone', 'phone', timeout=0.001)


def test_expected_ssid_guard_accepts_quoted_and_unquoted_wifi_info():
    runner = object.__new__(Session)
    runner.expected_ssid = 'GAVINPURDUE 7734'
    runner.cancel_check = Mock(); runner.sleep = Mock()
    for line in ('mWifiInfo SSID: GAVINPURDUE 7734, BSSID: 00:11:22:33:44:55',
                 'mWifiInfo SSID: "GAVINPURDUE 7734", BSSID: 00:11:22:33:44:55'):
        runner.adb = Mock(return_value=line)
        runner.require_expected_wifi('device', 'device', timeout=0.1)


def test_netem_refuses_existing_shape_and_only_deletes_owned_qdisc():
    backend = Netem({'tc_prefix':['tc'], 'interface':'test0'})
    backend.command = Mock(return_value='qdisc fq_codel 0: root')
    with pytest.raises(RuntimeError): backend.preflight()
    backend.clear()
    assert backend.command.call_count==1
    backend.command.return_value='qdisc noqueue 0: root'
    backend.preflight(); backend.set(10); backend.set(0); backend.clear()
    assert backend.command.call_args.args == ('qdisc','del','dev','test0','root','handle','536:')
    assert not backend.owned


def test_early_or_failed_run_never_counts():
    row = {'duration_s':210}
    assert qualifies({'outcome':'completed','actual_duration_s':210,'stopped_early':False}, row)
    assert not qualifies({'outcome':'completed','actual_duration_s':40,'stopped_early':True}, row)
    assert not qualifies({'outcome':'partial','actual_duration_s':210,'stopped_early':False}, row)


def test_cleanup_attempts_all_devices_after_failure(tmp_path, monkeypatch):
    from partc.schema import EventLogger
    runner = object.__new__(Session)
    runner.root=tmp_path; runner.config={'scenario':'office','setting':'desk','network_type':'wifi','actual_video_route':'local'}
    runner.phone_ip='test'; runner.phone='phone'; runner.air='air'; runner.interface=None
    runner.expected_ssid=None
    runner.loss=Mock(); runner.loss.clear.side_effect=RuntimeError('lost injector')
    runner.ensure_stream=Mock(); runner.cancel_check=Mock(side_effect=InterruptedError('cancel'))
    runner.adb=Mock()
    row = make_plan()[0]
    folder = tmp_path/'raw'/row['run_id']; folder.mkdir(parents=True)
    # Directory must be created by the mocked launcher, not pre-exist at slot entry.
    folder.rmdir()
    def launch(*args, **kwargs):
        folder.mkdir()
        return folder
    monkeypatch.setattr('partc.sessions.start_run', launch)
    response = Mock(); response.json.return_value={'enabled':False}
    monkeypatch.setattr('partc.sessions.requests.post', Mock(return_value=response))
    stop = Mock(); monkeypatch.setattr('partc.sessions.stop_run', stop)
    with pytest.raises(RuntimeError, match='Cleanup needs attention'):
        runner.run_slot(row)
    assert runner.adb.call_count==2
    stop.assert_called_once()
    assert not (folder/'slot_completed.json').exists()


def test_session_report_and_audit_do_not_count_unrecorded_slots(tmp_path):
    from test_analysis import test_analysis_produces_tables_and_both_figure_formats
    from partc.sessions import report
    from partc.field_audit import audit
    import pandas as pd
    test_analysis_produces_tables_and_both_figure_formats(tmp_path, True)
    row = {'run_id':'synthetic-analysis','pair_id':'fixture','runtime':'phone',
           'condition':'normal','duration_s':30,'actions':[]}
    missing = {**row, 'run_id':'missing-baseline','runtime':'none'}
    (tmp_path/'session.json').write_text(json.dumps({'runs':[row,missing],
        'scenario':'synthetic-test-only','network_type':'synthetic'}))
    report(tmp_path)
    pair = pd.read_csv(tmp_path/'processed/paired_inference_effect.csv').iloc[0]
    assert not pair['valid_pair']
    assert pd.isna(pair['rendered_fps_phone_minus_none'])
    result = audit([tmp_path])
    assert result['qualifying_duration_s']==0
    assert len(result['incomplete_slots'])==2
    assert (tmp_path/'figures/paired_inference_effect.pdf').exists()
    with pytest.raises(ValueError, match='twice'): audit([tmp_path,tmp_path])


def test_resume_skips_only_qualified_receipted_slots(tmp_path):
    runner = object.__new__(Session); runner.root=tmp_path
    row = make_plan()[0]
    folder = tmp_path/'raw'/row['run_id']; folder.mkdir(parents=True)
    (folder/'run_result.json').write_text(json.dumps({
        'outcome':'completed','actual_duration_s':210,'stopped_early':False}))
    with pytest.raises(RuntimeError, match='incomplete attempt'): runner.run_slot(row)
    (folder/'slot_completed.json').write_text('{}')
    runner.run_slot(row)  # No device preparation occurs for a successful slot.
