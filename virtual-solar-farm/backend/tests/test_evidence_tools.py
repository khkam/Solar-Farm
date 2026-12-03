import json
from types import SimpleNamespace

import pytest

from vsf_platform.clock import iso,timestamp


def dispatch(platform,tool,args):
    from vsf_platform.evidence_tools import EvidenceTools
    return EvidenceTools.evidence_dispatch(platform,'pe',tool,dict(plant_id='plant-a',**args))[0]


def test_history_search_filters_component_links_and_future(platform,monkeypatch):
    from vsf_platform.service import Fault
    rows={'hist_incidents':[
        dict(incident_id='H1',opened_at='2026-11-28T10:00:00+08:00',targets=json.dumps(['INV-12.PV03.M14']),title='Hot module'),
        dict(incident_id='H2',opened_at='2026-11-30T10:00:00+08:00',targets=json.dumps(['INV-12.PV03.M14']),title='Future')],
        'hist_tasks':[dict(task_id='T1',incident_id='H1',created_at='2026-11-28T11:00:00+08:00',kind='thermal_inspection')]}
    monkeypatch.setattr(platform.source,'history_at',lambda at:rows)
    result=dispatch(platform,'search_history',dict(device_id='INV-12.PV03.M14',limit=1))
    assert result['total']==2 and result['items'][0]['id']=='T1'
    next_page=dispatch(platform,'search_history',dict(device_id='INV-12.PV03.M14',limit=1,cursor=result['next_cursor']))
    assert next_page['items'][0]['id']=='H1'
    assert dispatch(platform,'search_history',dict(query='thermal'))['total']==1
    with pytest.raises(Fault):dispatch(platform,'search_history',dict(device_id='INV-99'))


def test_optimizer_findings_use_only_persisted_visible_review_days(platform):
    from vsf_platform.service import Fault
    hit=dict(comparable=True,hit=True,coverage_minutes=120,joint_coverage_minutes=120,median_power_ratio=.7,median_temperature_delta_c=12)
    platform.db.set_meta('optimizer_review_history',{'INV-12.PV03.M14':[dict(day=day,**hit) for day in ['2026-11-27','2026-11-28','2026-11-30']]})
    platform.db.set_meta('optimizer_review_at',timestamp('2026-11-28T18:00:00+08:00'))
    result=dispatch(platform,'get_optimizer_findings',{})
    assert result['day']=='2026-11-28'
    assert len(result['findings'])==1
    assert result['findings'][0]['consecutive_comparable_days']==2
    assert dispatch(platform,'get_optimizer_findings',dict(day='2026-11-29'))['pending']
    assert dispatch(platform,'get_optimizer_findings',dict(day='2026-11-27'))['findings']==[]
    with pytest.raises(Fault):dispatch(platform,'get_optimizer_findings',dict(day='2026-11-30'))


def test_findings_page_prioritizes_active_evidence_and_preserves_historical_repair(platform,monkeypatch):
    normal=dict(comparable=True,hit=False,coverage_minutes=120,joint_coverage_minutes=0,median_power_ratio=1,median_temperature_delta_c=0)
    hit=dict(normal,hit=True,joint_coverage_minutes=120,median_power_ratio=.7,median_temperature_delta_c=12)
    history={f'INV-12.PV01.M{i:02d}':[dict(day='2026-11-27',**normal),dict(day='2026-11-28',**normal)] for i in range(1,10)}
    identity='INV-12.PV03.M14'
    history[identity]=[dict(day=day,**hit) for day in ['2026-11-27','2026-11-28']]
    platform.db.set_meta('optimizer_review_history',history)
    platform.db.set_meta('optimizer_review_at',timestamp('2026-11-28T18:00:00+08:00'))
    assert dispatch(platform,'get_optimizer_findings',dict(limit=2))['findings'][0]['device_id']==identity
    monkeypatch.setattr(platform.scene,'is_module_replaced',lambda target,at:target==identity,raising=False)
    assert dispatch(platform,'get_optimizer_findings',dict(limit=2))['finding_total']==0
    historical=dispatch(platform,'get_optimizer_findings',dict(day='2026-11-28',limit=2))
    assert historical['findings'][0]['current_resolution']=='module_replaced'


def test_optimizer_ranking_uses_effective_same_time_rows(platform,monkeypatch):
    at=iso(platform.data.last)
    original_latest=platform.data.latest
    monkeypatch.setattr(platform.data,'latest',lambda kind,identity,*a:dict(as_of=at,irradiance_w_m2=600) if kind=='emi' else dict(as_of=at,comparable=True) if kind=='string' else original_latest(kind,identity,*a))
    def optimizers(sid,at=None):
        if sid!='INV-12.PV03':return []
        return [dict(device_id=sid+f'.M{i:02d}',string_id=sid,as_of=iso(platform.data.last),online=True,
                     peer_ratio=ratio,output_power_w=power,temp_c=temp) for i,ratio,power,temp in [(1,1,100,40),(2,1,100,40),(3,.7,70,55),(4,None,None,None)]]
    monkeypatch.setattr(platform,'_optimizers',optimizers)
    result=dispatch(platform,'rank_optimizers',dict(metric='temp_delta_c',limit=2))
    assert result['total']==3
    assert result['items'][0]['device_id']=='INV-12.PV03.M03'
    assert result['items'][0]['temp_delta_c']==15
    assert dispatch(platform,'rank_optimizers',dict(metric='peer_ratio'))['items'][0]['peer_ratio']==.7
    monkeypatch.setattr(platform.data,'latest',lambda *a:dict(as_of=at,irradiance_w_m2=0))
    assert dispatch(platform,'rank_optimizers',dict(metric='peer_ratio'))['items']==[]
