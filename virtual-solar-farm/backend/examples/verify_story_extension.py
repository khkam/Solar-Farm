"""Real out-v3 observations; deterministic tools, no paid model/external messages.

Uses a 15-day lookback for workflow verification. Full98day volume/acceptance is
covered by the dataset audit and verify_dummy_v2.py. Every published sample here
is read from the real bundle, not invented workflow fixtures.
"""
import argparse
import json
import sys
import time
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from vsf_platform.clock import timestamp
from vsf_platform.config import Settings
from vsf_platform.data import HistorySource
from vsf_platform.service import Platform


def run(branch):
    folder=Path('var/story-extension');folder.mkdir(parents=True,exist_ok=True)
    source=HistorySource(Path(__file__).resolve().parents[3]/'vsf-dummy-data'/'out-v3',branch)
    source.start=timestamp('2026-11-20T00:00:00+08:00')
    source.identity+=':workflow-lookback-20261120'
    database=folder/(branch+'-'+str(time.time_ns())+'.sqlite')
    print('Loading observed lookback for '+branch,flush=True)
    p=Platform(Settings(database=database,clock_start=timestamp('2026-12-03T10:00:00+08:00'),paused=True),source)
    calls=[]
    def call(role,name,**args):
        result=p.call(role,name,args)
        assert result['ok'],(name,result)
        calls.append(dict(role=role,tool=name,arguments=args,response=result))
        return result['data']
    try:
        findings=call('pe','get_optimizer_findings',plant_id='plant-a')
        assert any(r['device_id']=='INV-12.PV03.M14' for r in findings['findings']),findings
        call('pe','search_history',plant_id='plant-a',query='soiling')
        micro=call('pe','create_incident',title='Persistent module power/temperature deviation',targets=['INV-12.PV03.M14'],idempotency_key='micro')
        drone=call('ops','create_task',type='drone_inspection',targets=['INV-12.PV03'],asset_id='D-02',incident_id=micro['incident_id'],reason='Investigate observed module anomaly',idempotency_key='micro-inspect')
        assert drone['status']=='in_progress',drone
        p.advance_to(timestamp('2026-12-03T10:06:00+08:00'))
        inspected=call('ops','get_task',task_id=drone['task_id'])
        assert inspected['result']['finding']=='hotspot'
        call('pe','rank_optimizers',plant_id='plant-a',metric='temp_delta_c')
        refs=['optimizer:INV-12.PV03.M14@2026-12-02','task:'+drone['task_id']]
        ticket=call('ops','create_vendor_ticket',target='INV-12.PV03.M14',incident_id=micro['incident_id'],symptom='Observed module power deficit and excess temperature',evidence=refs,idempotency_key='vendor')
        assert ticket['reply'] is None
        p.advance_to(timestamp('2026-12-04T15:00:00+08:00'))
        replied=call('ops','get_vendor_ticket',ticket_id=ticket['ticket_id'])
        assert replied['visit_at']=='2026-12-05T14:00:00+08:00',replied
        assert replied['warranty_decision'] is None
        p.advance_to(timestamp('2026-12-05T10:25:00+08:00'))
        anomaly=next(r for r in call('pe','list_anomalies',plant_id='plant-a',status='open')['items'] if 'INV-09.PV07' in r['targets'])
        main=anomaly['incident_id'];targets=anomaly['targets']
        inspect=call('ops','create_task',type='drone_inspection',targets=targets,asset_id='D-02',incident_id=main,reason='Inspect weak block',idempotency_key='soil-inspect')
        p.advance_to(timestamp('2026-12-05T10:31:00+08:00'))
        assert call('ops','get_task',task_id=inspect['task_id'])['result']['finding']=='soiling'
        clean=call('ops','create_task',type='robot_cleaning',targets=targets,asset_id='R-09',incident_id=main,reason='Confirmed soiling',idempotency_key='clean')
        call('mgr','decide_approval',approval_id=clean['approval_id'],decision='approve')
        p.advance_to(timestamp('2026-12-05T11:20:00+08:00'))
        current=p._object('anomalies',anomaly['anomaly_id'])
        assert current['status']==('closed' if branch=='main' else 'open')
        if branch=='main':call('pe','update_incident',incident_id=main,status='resolved')
        else:assert set(current['remaining_targets'])=={'INV-09.PV08','INV-09.PV11'}
        p.advance_to(timestamp('2026-12-05T14:00:00+08:00'))
        assert call('ops','get_vendor_ticket',ticket_id=ticket['ticket_id'])['status']=='technician_arrived'
        isolation=call('ops','request_isolation',target='INV-12.PV03',incident_id=micro['incident_id'],reason='Replace observed faulty module',duration_minutes=120,idempotency_key='isolate')
        call('mgr','decide_isolation',isolation_id=isolation['isolation_id'],decision='approve',idempotency_key='approve-isolation')
        assert call('ops','get_isolation',isolation_id=isolation['isolation_id'])['status']=='active'
        p.advance_to(timestamp('2026-12-05T14:55:00+08:00'))
        isolated=call('pe','get_device_realtime',device_id='INV-12.PV03')
        assert isolated['current_a']==0 and isolated['status']=='planned_outage',isolated
        p.advance_to(timestamp('2026-12-05T15:00:00+08:00'))
        replacement=call('ops','complete_module_replacement',isolation_id=isolation['isolation_id'],module_id='INV-12.PV03.M14',evidence=refs,idempotency_key='replace')
        assert replacement['status']=='completed'
        p.advance_to(timestamp('2026-12-05T15:35:00+08:00'))
        board=next(r for r in call('pe','get_optimizers',string_id='INV-12.PV03')['items'] if r['position']==14)
        assert .95<board['peer_ratio']<1.05 and abs(board['temp_delta_c'])<3,board
        assert call('pe','get_device_realtime',device_id='INV-12.PV03')['current_a']>0
        call('pe','update_incident',incident_id=micro['incident_id'],status='resolved')
        assert call('ops','get_vendor_ticket',ticket_id=ticket['ticket_id'])['status']=='closed'
        p.advance_to(timestamp('2026-12-05T18:00:00+08:00'))
        latest=call('pe','get_optimizer_findings',plant_id='plant-a')
        assert not latest['findings'],latest
        call('mgr','submit_report',plant_id='plant-a',date='2026-12-05',content='Soiling recovery verified; module replacement restored power and temperature. Partial branch retains two dirty strings.' if branch=='partial' else 'Both observed issues recovered after intervention.',incident_ids=[main,micro['incident_id']],idempotency_key='report')
        assert len(call('mgr','list_reports',plant_id='plant-a')['items'])==1
        snapshot=p.data.previous
        ac=sum(r['ac_power_kw'] for r in snapshot['inverter'].values())
        meter=next(iter(snapshot['meter'].values()))['active_power_kw']
        ess=next(iter(snapshot['ess'].values()))['power_kw']
        aux=next(iter(snapshot['ac_distribution'].values()))['active_power_kw']
        assert abs(ac*.988-meter-ess-aux)<.1
        evidence=dict(ok=True,branch=branch,module=board,database=str(database),tools=sorted({r['tool'] for r in calls}),calls=calls)
        (folder/(branch+'-report.json')).write_text(json.dumps(evidence,ensure_ascii=False,indent=2),encoding='utf-8')
        print(json.dumps(dict(ok=True,branch=branch,peer_ratio=board['peer_ratio'],temperature_delta=board['temp_delta_c'],report=str(folder/(branch+'-report.json')))),flush=True)
    finally:p.close();source.close()


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--branch',choices=['main','partial'],default='main')
    run(parser.parse_args().branch)
