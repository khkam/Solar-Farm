import csv
from pathlib import Path
import pytest

from vsf_platform.analytics import evaluate
from vsf_platform.clock import timestamp
from vsf_platform.data import HistorySource, DataEngine
from vsf_platform.store import Store


def test_rule_requires_six_contiguous_eligible_points():
    start = timestamp('2026-11-29T10:00:00+08:00')
    rows = [dict(string_id='INV-09.PV07', ts=start+i*300, comparable=True, baseline_ratio=.8) for i in range(6)]
    assert evaluate(rows)[0]['started_at'] == start
    assert evaluate(rows[:-1]) == []
    rows[2]['ts'] -= 300
    assert evaluate(rows) == []
    rows[2]['ts'] += 300
    rows[3]['comparable'] = False
    assert evaluate(rows) == []
    for row in rows:
        row.update(comparable=True, baseline_ratio=.85)
    assert evaluate(rows) == []


def test_csv_source_and_published_data_exclude_future(tmp_path):
    directory = tmp_path / 'input' / 'history'
    directory.mkdir(parents=True)
    t0 = timestamp('2026-11-29T10:00:00+08:00')
    with (directory / 'inverter_5min.csv').open('w', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=['collectTime','devName','inverter_state','active_power','pv1_u','pv1_i'])
        writer.writeheader()
        for i, power in enumerate([100, 101, 999]):
            writer.writerow(dict(collectTime=(t0+i*300)*1000, devName='INV-01', inverter_state=512,
                                 active_power=power, pv1_u=800, pv1_i=10))
    source = HistorySource(directory.parent)
    store = Store(tmp_path / 'data.sqlite')
    try:
        data = DataEngine(store, source)
        data.publish_until(t0+300)
        latest = data.latest('inverter', 'INV-01')
        assert latest['ac_power_kw'] == 101
        assert latest['as_of'] == '2026-11-29T10:05:00+08:00'
        assert latest['dc_power_kw'] is None
        assert store.read('SELECT max(ts) AS last FROM inverter_5m')[0]['last'] == t0+300
        data.publish_until(t0+300)
        assert store.read('SELECT count(*) AS n FROM inverter_5m')[0]['n'] == 2
    finally:
        store.close()


def test_offline_is_null_not_zero():
    from vsf_platform.data import normalize_device
    row = normalize_device('INV-03', 1, {'inverter_state':45056, 'active_power':None}, 1000)
    assert row['online'] is False
    assert row['ac_power_kw'] is None
    meter=normalize_device('METER-01',17,{'active_power':1000,'active_power_a':300,'active_power_b':300,'active_power_c':400},1000,power_unit='W')
    assert meter['active_power_kw']==1
    assert sum(meter['active_power_phase_kw'].values())==1


def test_explicit_normalized_offline_and_meter_watts():
    from vsf_platform.data import normalize_device
    row=normalize_device('INV-01',1,{'online':False,'state_code':512,'ac_power_kw':12},1000)
    assert row['online'] is False
    assert row['ac_power_kw'] is None


def test_cleaning_gain_starts_at_completion_and_keeps_meter_phases_consistent(tmp_path):
    import json
    directory=tmp_path/'input'/'history'
    directory.mkdir(parents=True)
    t0=timestamp('2026-11-29T10:00:00+08:00')
    for kind,base in [
        ('inverter',dict(devName='INV-01',inverter_state=512,active_power=6,mppt_power=6.4,pv1_u=800,pv1_i=8,day_cap=10,total_cap=100)),
        ('meter',dict(devName='METER-01',active_power=5,active_power_a=5/3,active_power_b=5/3,active_power_c=5/3,active_cap=100,reverse_active_cap=0))]:
        with (directory/f'{kind}_5min.csv').open('w',newline='') as stream:
            writer=csv.DictWriter(stream,fieldnames=['collectTime',*base])
            writer.writeheader()
            for i in range(4):
                writer.writerow(dict(collectTime=(t0+i*300)*1000,**base))
    (directory.parent/'scenario.json').write_text(json.dumps({'faults':[dict(type='soiling',targets=['INV-01.PV01'],start='2026-11-26T06:00:00+08:00',loss_ratio=.2)]}))
    source=HistorySource(directory.parent,cache_dir=tmp_path/'cache')
    store=Store(tmp_path/'state.sqlite')
    try:
        data=DataEngine(store,source)
        data.publish_until(t0)
        data.scene.apply_clean(['INV-01.PV01'],t0+600,'T-1')
        data.publish_until(t0+600)
        assert data.latest('inverter','INV-01')['ac_power_kw']==7.5
        assert data.latest('inverter','INV-01')['energy_today_kwh']==10
        data.publish_until(t0+900)
        assert abs(data.latest('inverter','INV-01')['energy_today_kwh']-10.125)<1e-8
        meter=data.latest('meter','METER-01')
        assert abs(sum(meter['active_power_phase_kw'].values())-meter['active_power_kw'])<1e-8
    finally:
        source.close()
        store.close()


@pytest.mark.parametrize('bad_time,second_power',[(1795917600000,999),(1795917600001,100)])
def test_conflicting_duplicates_and_unaligned_points_are_rejected(tmp_path,bad_time,second_power):
    folder=tmp_path/'input'/'history'; folder.mkdir(parents=True)
    (folder/'inverter_5min.csv').write_text('collectTime,devName,inverter_state,active_power\n1795917600000,INV-01,512,100\n'
        +f'{bad_time},INV-01,512,{second_power}\n')
    with pytest.raises(ValueError):
        HistorySource(folder.parent,cache_dir=tmp_path/'cache')


def test_import_rejects_device_missing_from_topology(tmp_path):
    folder=tmp_path/'input'/'history'; folder.mkdir(parents=True)
    (folder/'inverter_5min.csv').write_text('collectTime,devName,inverter_state,active_power\n1795917600000,INV-99,512,100\n')
    with pytest.raises(ValueError): HistorySource(folder.parent,cache_dir=tmp_path/'cache')
