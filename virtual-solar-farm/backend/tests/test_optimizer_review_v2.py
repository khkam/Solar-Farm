import pytest
from vsf_platform.optimizer_review import summarize_day, consecutive_findings


def samples(n=8,step=900,joint=True):
    return [dict(device_id='OPT',ts=i*step,power_ratio=.7 if joint or i<4 else 1,temperature_delta_c=12 if joint or i>=4 else 0,irradiance_w_m2=600) for i in range(n)]


def test_optimizer_15minute_samples_require_120minutes_and_joint_evidence():
    assert summarize_day(samples(),900)['OPT']['hit']
    assert not summarize_day(samples(7),900)['OPT']['comparable']
    assert not summarize_day(samples(joint=False),900)['OPT']['hit']
    assert not summarize_day(samples(),300)['OPT']['comparable']


def test_optimizer_two_comparable_days_skip_missing_but_normal_breaks():
    hit={'comparable':True,'hit':True}
    missing={'comparable':False,'hit':False}
    normal={'comparable':True,'hit':False}
    assert consecutive_findings([hit,missing,hit])==2
    assert consecutive_findings([hit,normal,hit])==1


def test_optimizer_duplicate_samples_do_not_inflate_coverage():
    assert not summarize_day(samples(4)*2,900)['OPT']['comparable']


def test_daily_review_persists_two_day_evidence_without_duplicate_events(platform,monkeypatch):
    from vsf_platform.clock import timestamp
    from vsf_platform import optimizer_review
    day1=timestamp('2026-11-27T18:00:00+08:00')
    hit=dict(comparable=True,hit=True,coverage_minutes=120,joint_coverage_minutes=120,median_power_ratio=.7,median_temperature_delta_c=12)
    monkeypatch.setattr(optimizer_review,'source_day',lambda source,start,end:{'INV-12.PV03.M10':hit})
    platform._review_optimizers(day1)
    platform._review_optimizers(day1+86400)
    platform._review_optimizers(day1+86400)
    events=[e for e in platform.db.events_since(0,5000) if e['type']=='optimizer.daily_review']
    assert len(events)==2
    assert events[0]['data']['findings']==[]
    assert events[1]['data']['findings'][0]['device_id']=='INV-12.PV03.M10'
    assert events[1]['data']['findings'][0]['consecutive_comparable_days']==2
    assert platform._objects('tasks')==[]
    assert platform._objects('anomalies')==[]


def test_future_daily_review_is_rejected(platform):
    from vsf_platform.clock import timestamp
    from vsf_platform.service import Fault
    with pytest.raises(Fault):platform._review_optimizers(timestamp('2026-11-29T18:00:00+08:00'))
