import importlib.util
import json
from types import SimpleNamespace

from vsf_platform.clock import timestamp, iso
from vsf_platform.store import Store


def implementation():
    assert importlib.util.find_spec('vsf_platform.field_ops') is not None, 'Field operations must use source assets and observed weather'
    from vsf_platform.field_ops import FieldOpsMixin, forecast_public
    return FieldOpsMixin, forecast_public


def make_ops(tmp_path, weather=None, emi=None):
    cls, _ = implementation()
    now = timestamp('2026-12-05T10:00:00+08:00')
    assets = [dict(asset_id='D-02',type='drone',model='M30T',capabilities='["rgb","thermal"]',home='shed',max_wind_m_s=8),
              dict(asset_id='R-09',type='cleaning_robot',model='Robot',capabilities='["brush"]',home='row-INV-09',max_wind_m_s=None)]
    bundle = SimpleNamespace(rows=lambda table: assets, weather_at=lambda at: weather if weather is not None else [dict(ts=iso(now),rain_mm=0,condition='clear',gust_m_s=3)])
    obj=cls(); obj.db=Store(tmp_path/'field.db')
    obj.source=SimpleNamespace(bundle=bundle,data_dir='bundle')
    obj.resources={'INV-09.PV07':dict(type='string'),'INV-10.PV01':dict(type='string'),'EMI-01':dict(type='emi')}
    obj._objects=lambda table: []
    obj.data=SimpleNamespace(latest=lambda kind,identity,at: emi if emi is not None else dict(time=iso(now),wind_speed_m_s=2))
    return obj, now


def test_source_assets_and_persistent_battery(tmp_path):
    obj, now=make_ops(tmp_path)
    try:
        assets=obj.field_assets()
        assert [a['asset_id'] for a in assets]==['D-02','R-09']
        assert assets[0]['capabilities']==['rgb','thermal']
        assert assets[1]['assigned_rows']==['INV-09.PV07']
        state=obj.db.get_meta('field_asset_state'); state['D-02']['battery']=.12
        obj.db.set_meta('field_asset_state',state)
        assert obj.field_assets()[0]['battery']==.12
        obj._objects=lambda table: [dict(asset_id='D-02',status='in_progress')]
        assert obj.field_assets()[0]['status']=='busy'
        obj.source.bundle=None
        assert obj.field_assets() is None
    finally: obj.db.close()


def test_drone_uses_current_observations_and_blocks_gust_rain_missing_stale(tmp_path):
    obj, now=make_ops(tmp_path)
    task=dict(type='drone_inspection',asset_id='D-02')
    try:
        assert obj.check_drone_start(task,now)==(True,None)
        for row in [dict(ts=iso(now),rain_mm=0,condition='clear',gust_m_s=9),
                    dict(ts=iso(now),rain_mm=.1,condition='light_rain',gust_m_s=2),
                    dict(ts=iso(now-601),rain_mm=0,condition='clear',gust_m_s=2),
                    dict(ts=iso(now+1),rain_mm=0,condition='clear',gust_m_s=2),
                    dict(ts=iso(now),rain_mm=None,condition=None,gust_m_s=2)]:
            obj.source.bundle.weather_at=lambda at: [row]
            allowed,reason=obj.check_drone_start(task,now)
            assert not allowed and reason
        obj.source.bundle.weather_at=lambda at: []
        assert not obj.check_drone_start(task,now)[0]
        assert obj.check_drone_start(dict(type='robot_cleaning'),now)==(True,None)
    finally: obj.db.close()


def test_drone_blocks_unavailable_wind(tmp_path):
    obj,now=make_ops(tmp_path,emi=dict(time='2026-12-05T10:00:00+08:00',wind_speed_m_s=None))
    try:
        assert not obj.check_drone_start(dict(type='drone_inspection',asset_id='D-02'),now)[0]
    finally: obj.db.close()


def test_forecast_normalizes_raw_units_without_internal_fields():
    _,normalize=implementation()
    row=normalize(dict(valid_at='2026-12-05T11:00:00+08:00',issued_at='2026-12-05T08:00:00+08:00',wind=3,cloud_pct=85,rain_prob=80,rain_mm=2,branch='rain',truth='secret'))
    assert row['wind_speed_m_s']==3 and row['cloud_cover']==.85 and row['rain_probability']==.8
    assert row['rain_mm']==2 and row['issued_at'].startswith('2026-12-05T08')
    assert 'branch' not in row and 'truth' not in row


def test_private_weather_provider_and_csv_missing_data(tmp_path):
    obj,now=make_ops(tmp_path)
    task=dict(type='drone_inspection',asset_id='D-02')
    try:
        obj.source.bundle=None
        assert not obj.check_drone_start(task,now)[0]
        obj.source.field_weather_at=lambda at: dict(ts=iso(at),condition='clear',rain_mm=0,wind_speed_m_s=8,gust_m_s=8)
        assert obj.check_drone_start(task,now)==(True,None)
        obj.source.field_weather_at=lambda at: dict(ts=iso(at),condition='clear',rain_mm=0,wind_speed_m_s=float('nan'))
        assert not obj.check_drone_start(task,now)[0]
    finally: obj.db.close()


def test_emi_freshness_is_required_independently_of_weather(tmp_path):
    obj,now=make_ops(tmp_path)
    task=dict(type='drone_inspection',asset_id='D-02')
    try:
        for age in (601,-1):
            obj.data.latest=lambda kind,identity,at: dict(as_of=iso(now-age),wind_speed_m_s=2)
            assert not obj.check_drone_start(task,now)[0]
        obj.data.latest=lambda kind,identity,at: dict(as_of=iso(now-600),wind_speed_m_s=2)
        assert obj.check_drone_start(task,now)==(True,None)
    finally: obj.db.close()


def test_legacy_simulator_checks_only_current_sample(tmp_path):
    obj,now=make_ops(tmp_path)
    task=dict(type='drone_inspection',asset_id='D-02')
    try:
        obj.source.bundle=None; obj.source.data_dir=None
        obj.source.sim=SimpleNamespace(index=lambda at: ('2026-12-05',0),
            day=lambda day: SimpleNamespace(weather=dict(rain_mm_h=[0,20],ws=[2,10])))
        assert obj.check_drone_start(task,now)==(True,None)
        obj.source.sim.index=lambda at: ('2026-12-05',1)
        assert not obj.check_drone_start(task,now)[0]
    finally: obj.db.close()
