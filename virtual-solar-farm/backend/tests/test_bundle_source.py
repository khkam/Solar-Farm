import json
import sqlite3
from datetime import datetime, timedelta

import pytest

from vsf_platform.clock import timestamp
from vsf_platform.data import HistorySource, DataEngine
from vsf_platform.scenario import Scene
from vsf_platform.store import Store


def test_baseline_daily_median_coverage_and_prior_14_days():
    from vsf_platform.baseline import historical_baselines
    now = timestamp('2026-12-05T12:00:00+08:00')
    midnight = timestamp('2026-12-05T00:00:00+08:00')
    rows = []
    for ago, ratio, count in [(15, 50, 24), (14, .9, 24), (13, 1, 24), (2, 1.1, 24), (1, 99, 23), (0, 80, 24)]:
        rows += [dict(id='S', ts=midnight-ago*86400+8*3600+i*300, peer_ratio=ratio) for i in range(count)]
    assert historical_baselines(rows, now) == {'S': 1.1}
    assert historical_baselines(rows[-47:], now) == {}
    # Repeated timestamps cannot manufacture coverage.
    duplicate = [dict(id='X', ts=midnight-ago*86400, peer_ratio=1) for ago in (1,2,3) for _ in range(24)]
    assert historical_baselines(duplicate, now) == {}


def test_daily_soiling_and_partial_effect_are_idempotent():
    start = timestamp('2026-12-05T11:00:00+08:00')
    config = dict(cleaning_effect={'INV-09.PV08': 0, 'INV-09.PV07': 1}, faults=[dict(
        type='soiling', targets=['INV-09.PV07','INV-09.PV08'], start='2026-12-02T00:00:00+08:00',
        daily_multiplier={'2026-12-04': .87, '2026-12-05': .80, '2026-12-06': .79})])
    scene = Scene(config)
    scene.apply_clean(['INV-09.PV07','INV-09.PV08'],start,'A')
    scene.apply_clean(['INV-09.PV07','INV-09.PV08'],start+60,'A')
    scene.apply_clean(['INV-09.PV07','INV-09.PV08'],start+300,'B')
    assert scene.current_factor('INV-09.PV07',start-1) == 1
    assert scene.current_factor('INV-09.PV07',start+600) == pytest.approx(1/.8)
    assert scene.current_factor('INV-09.PV08',start+600) == 1
    assert len(scene.actions) == 2


def bundle(tmp_path):
    db = sqlite3.connect(tmp_path/'vsf_data.db')
    db.executescript('''CREATE TABLE inverter_5min(ts TEXT, dev TEXT, inverter_state INTEGER, active_power REAL,
        mppt_power REAL, pv1_u REAL, pv1_i REAL, day_cap REAL, branch TEXT);
        CREATE TABLE emi_5min(ts TEXT, dev TEXT, radiant_line REAL, branch TEXT);
        CREATE TABLE weather_forecast(issued_at TEXT, valid_at TEXT, cloud_pct REAL, rain_prob REAL, rain_mm REAL, wind REAL, branch TEXT);''')
    for t, value in [('10:00',8),('10:05',8),('10:10',999)]:
        at=f'2026-12-05T{t}:00+08:00'
        db.execute('INSERT INTO inverter_5min VALUES(?,?,?,?,?,?,?,?,?)',(at,'INV-01',512,value,value,1000,value,5,'main'))
        db.execute('INSERT INTO emi_5min VALUES(?,?,?,?)',(at,'EMI-01',300,'main'))
    db.commit(); db.close()


def test_sqlite_adapter_is_read_only_and_publication_bounded(tmp_path):
    bundle(tmp_path)
    source = HistorySource(tmp_path, 'main')
    store = Store(tmp_path/'state.sqlite')
    try:
        with pytest.raises(sqlite3.OperationalError):
            source.bundle.connection.execute('DELETE FROM inverter_5min')
        engine = DataEngine(store,source)
        engine.publish_until(timestamp('2026-12-05T10:05:00+08:00'))
        assert engine.latest('inverter','INV-01')['ac_power_kw'] == 8
        assert engine.latest('string','INV-01.PV01')['comparable'] is True
        assert len(engine.series('inverter','INV-01',source.start,source.end)) == 2
        assert 'branch' not in json.dumps(engine.latest('inverter','INV-01'))
    finally:
        source.close(); store.close()


def test_bundle_declared_array_orientation_is_used_for_comparisons(tmp_path):
    bundle(tmp_path)
    with sqlite3.connect(tmp_path/'vsf_data.db') as db:
        db.executescript("CREATE TABLE meta(key TEXT,value TEXT); INSERT INTO meta VALUES('array_azimuth_deg','0');")
    source=HistorySource(tmp_path,'main')
    try:
        assert source.plant['array']['azimuth_deg']==0
    finally:source.close()


def test_engine_daily_cache_preserves_coverage_and_restart(tmp_path):
    source=HistorySource()
    store=Store(tmp_path/'cached.sqlite')
    now=timestamp('2026-11-29T12:00:00+08:00')
    midnight=timestamp('2026-11-29T00:00:00+08:00')
    try:
        engine=DataEngine(store,source)
        for ago,ratio in [(14,.95),(13,1),(1,1.05)]:
            for i in range(24):
                store.write('INSERT INTO string_5m VALUES(?,?,?,?,?,?,?,?)',('S',midnight-ago*86400+8*3600+i*300,'{}',ratio,None,1,10,800))
        engine._baselines(now)
        assert engine.baselines['S']==1.05
        assert len(store.read('SELECT * FROM baseline_daily'))==3
        engine=DataEngine(store,source)
        engine._baselines(now)
        assert engine.baselines['S']==1.05
    finally:
        source.close(); store.close()


def test_bundle_clean_completion_does_not_change_completed_interval(tmp_path):
    bundle(tmp_path)
    source=HistorySource(tmp_path,'main')
    store=Store(tmp_path/'effective.sqlite')
    try:
        at=timestamp('2026-12-05T10:05:00+08:00')
        scene=Scene({'faults':[dict(type='soiling', targets=['INV-01.PV01'], start='2026-12-02T00:00:00+08:00',daily_multiplier={'2026-12-05':.8})]})
        engine=DataEngine(store,source,scene)
        engine.publish_until(at-300)
        scene.apply_clean(['INV-01.PV01'],at,'CLEAN')
        engine.publish_until(at)
        assert engine.latest('string','INV-01.PV01')['current_a']==8
        assert engine.latest('inverter','INV-01')['energy_today_kwh']==5
    finally:
        source.close(); store.close()


def test_weather_selects_branch_before_latest_limit(tmp_path):
    bundle(tmp_path)
    db=sqlite3.connect(tmp_path/'vsf_data.db')
    db.execute('CREATE TABLE weather_obs(ts TEXT, condition TEXT, branch TEXT)')
    for branch,condition in [('rain','rain'),('shading','cloudy'),('main','sunny')]:
        db.execute('INSERT INTO weather_obs VALUES(?,?,?)',('2026-12-05T10:00:00+08:00',condition,branch))
    db.commit();db.close()
    source=HistorySource(tmp_path,'partial')
    try:
        assert source.weather_at(timestamp('2026-12-05T10:05:00+08:00'))[0]['condition']=='sunny'
    finally: source.close()


def test_historical_ticket_preserves_known_replies_without_future_outcome(tmp_path):
    bundle(tmp_path)
    db=sqlite3.connect(tmp_path/'vsf_data.db')
    db.execute('CREATE TABLE hist_tickets(ticket_id TEXT, opened_at TEXT, closed_at TEXT, replies TEXT, status TEXT)')
    replies=[dict(ts='2026-12-05T09:00:00+08:00',text='Received'),dict(ts='2026-12-05T11:00:00+08:00',text='Repaired')]
    db.execute('INSERT INTO hist_tickets VALUES(?,?,?,?,?)',('T','2026-12-05T08:00:00+08:00','2026-12-05T12:00:00+08:00',json.dumps(replies),'closed'))
    db.commit();db.close()
    source=HistorySource(tmp_path,'main')
    try:
        ticket=source.history_at(timestamp('2026-12-05T10:00:00+08:00'))['hist_tickets'][0]
        assert ticket['closed_at'] is None and ticket['status']=='open'
        assert json.loads(ticket['replies'])==replies[:1]
        assert source.history_at(timestamp('2026-12-05T07:00:00+08:00'))['hist_tickets']==[]
    finally: source.close()


def test_observed_recovery_clears_causal_anomaly_exclusion(tmp_path):
    bundle(tmp_path)
    db=sqlite3.connect(tmp_path/'vsf_data.db')
    for i in range(2,19):
        db.execute(f'ALTER TABLE inverter_5min ADD COLUMN pv{i}_i REAL DEFAULT 10')
        db.execute(f'ALTER TABLE inverter_5min ADD COLUMN pv{i}_u REAL DEFAULT 1000')
    db.execute('DELETE FROM inverter_5min');db.execute('DELETE FROM emi_5min')
    start=timestamp('2026-12-05T10:00:00+08:00')
    from vsf_platform.clock import iso
    for i in range(13):
        db.execute('INSERT INTO inverter_5min(ts,dev,inverter_state,active_power,mppt_power,pv1_i,pv1_u,branch) VALUES(?,?,?,?,?,?,?,?)',
                   (iso(start+i*300),'INV-01',512,100,110,8 if i<6 else 10,1000,'main'))
        db.execute('INSERT INTO emi_5min VALUES(?,?,?,?)',(iso(start+i*300),'EMI-01',500,'main'))
    db.commit();db.close()
    source=HistorySource(tmp_path,'main');store=Store(tmp_path/'state.sqlite')
    try:
        engine=DataEngine(store,source)
        engine.baseline_day=timestamp('2026-12-05T00:00:00+08:00')
        engine.baselines={'INV-01.PV01':1}
        engine.publish_until(start+5*300)
        assert engine.latest('string','INV-01.PV01')['known_abnormal']
        engine.publish_until(start+11*300)
        assert not engine.latest('string','INV-01.PV01')['known_abnormal']
        engine.publish_until(start+12*300)
        assert engine.latest('string','INV-01.PV01')['reference_eligible']
    finally: source.close();store.close()
