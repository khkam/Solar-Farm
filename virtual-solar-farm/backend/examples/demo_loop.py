"""Deterministic tool integration demonstration, NOT an autonomous AI agent.

Uses a temporary database; never changes the running server or historic files.
Exports the original 23 core-tool examples; verify_story_extension.py covers the
additional story tools. No model/API key needed.
"""
import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from vsf_platform.clock import timestamp
from vsf_platform.config import Settings
from vsf_platform.contracts import TOOLS, validate_args
from vsf_platform.service import Platform


def main():
    examples={}
    Path('var').mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir='var',prefix='tool-loop-') as folder:
        platform=Platform(Settings(database=Path(folder)/'state.sqlite',paused=True))
        def call(role,name,**args):
            response=platform.call(role,name,args)
            assert response['ok'],(name,response)
            examples[name]=dict(role=role,arguments=validate_args(name,args),response=response)
            return response['data']
        try:
            platform.advance_to(timestamp('2026-11-29T10:25:00+08:00'))
            anomaly=next(r for r in call('pe','list_anomalies',plant_id='plant-a',status='open')['items'] if 'INV-09.PV07' in r['targets'])
            targets=anomaly['targets']; iid=anomaly['incident_id']
            call('pe','get_plant_status',plant_id='plant-a')
            call('pe','list_devices',plant_id='plant-a',type='inverter')
            call('pe','get_device_realtime',device_id='INV-09')
            call('pe','get_inverter_strings',inverter_id='INV-09')
            call('pe','rank_strings',plant_id='plant-a')
            call('pe','get_optimizers',string_id='INV-12.PV03')
            window=dict(start_time='2026-11-28T00:00:00+08:00',end_time='2026-11-29T10:25:00+08:00')
            call('pe','query_history',ids=['INV-09.PV07'],metrics=['baseline_ratio'],interval='1h',**window)
            call('pe','get_energy_report',plant_id='plant-a',interval='1d',**window)
            call('pe','estimate_loss',targets=targets,**window)
            call('pe','list_alarms',plant_id='plant-a')
            call('pe','log_step',incident_id=iid,kind='observation',text='Six strings remain below the fixed baseline with adequate irradiance.')
            call('pe','handoff',incident_id=iid,to='ops',type='inspection_request',summary='Inspect the six weak strings.',idempotency_key='demo-handoff')
            call('ops','list_assets',type='drone')
            call('ops','get_weather_forecast',plant_id='plant-a',hours=6)
            drone=call('ops','create_task',type='drone_inspection',targets=targets,incident_id=iid,reason='Inspect weak strings',idempotency_key='demo-inspect')
            platform.advance_to(timestamp('2026-11-29T10:31:00+08:00'))
            inspected=call('ops','get_task',task_id=drone['task_id'])
            assert inspected['result']['finding']=='soiling',inspected
            cleaning=call('ops','create_task',type='robot_cleaning',targets=targets,incident_id=iid,reason='Inspection confirmed soiling',idempotency_key='demo-clean')
            assert cleaning['est_cost']==300
            call('mgr','list_approvals')
            call('mgr','decide_approval',approval_id=cleaning['approval_id'],decision='approve',comment='Confirmed removable soiling and estimated loss reviewed.')
            platform.advance_to(timestamp('2026-11-29T11:10:00+08:00'))
            assert platform._object('tasks',cleaning['task_id'])['status']=='completed'
            assert platform._object('anomalies',anomaly['anomaly_id'])['status']=='closed'
            call('pe','update_incident',incident_id=iid,status='resolved',root_cause={'cause':'soiling','evidence':[drone['task_id'],cleaning['task_id']]})
            call('pe','get_incident',incident_id=iid)
            command=call('pe','propose_command',type='inverter_power_limit',targets=['plant-a'],params={'limit_kw':1000,'until':'2026-11-29T13:00:00+08:00'},reason='Human-approval example only',idempotency_key='demo-proposal')
            call('pe','get_command',command_id=command['command_id'])
            assert set(examples)==set(list(TOOLS)[:23])
            path=Path('agent-tools/response_examples.json'); path.parent.mkdir(exist_ok=True)
            combined=json.loads(path.read_text(encoding='utf-8')) if path.exists() else {}
            combined.update(examples)
            path.write_text(json.dumps(combined,ensure_ascii=False,indent=2),encoding='utf-8')
            print(json.dumps(dict(ok=True,tools=len(examples),incident_id=iid,inspection='soiling',cleaning_cost_myr=300,
                recovery_at='2026-11-29T11:10:00+08:00',incident_status='resolved',examples=str(path)),indent=2))
        finally:
            platform.close(); platform.source.close()


if __name__=='__main__': main()
