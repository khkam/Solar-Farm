import json
import pytest
from vsf_platform.clock import iso
from vsf_platform.service import Fault
from vsf_platform.workflow_tools import WorkflowTools


class Harness(WorkflowTools):
    def __init__(self,platform):self.platform=platform
    def __getattr__(self,key):return getattr(self.platform,key)
    def _save(self,kind,value):
        key={'vendor_tickets':'ticket_id','isolations':'isolation_id','reports':'report_id'}[kind]
        self.db.write(f'INSERT OR REPLACE INTO {kind} VALUES(?,?)',(value[key],json.dumps(value)))
        return value


@pytest.fixture
def workflow(platform):
    instance=Harness(platform)
    instance.workflow_setup()
    return instance


def invoke(workflow,role,tool,**args):return workflow.workflow_dispatch(role,tool,args)[0]


def inspection(workflow,finding='soiling',completed=True):
    workflow.platform._save('tasks',dict(task_id='T-EVIDENCE',targets=['INV-09.PV07'],type='drone_inspection',status='completed' if completed else 'in_progress',completed_at=iso(workflow.now()) if completed else None,result={'finding':finding}))
    return ['task:T-EVIDENCE']


def test_vendor_requires_real_completed_relevant_evidence(workflow):
    with pytest.raises(Fault):invoke(workflow,'ops','create_vendor_ticket',target='INV-09.PV07',symptom='broken',evidence=['task:missing'])
    inspection(workflow,completed=False)
    with pytest.raises(Fault):invoke(workflow,'ops','create_vendor_ticket',target='INV-09.PV07',symptom='broken',evidence=['task:T-EVIDENCE'])
    evidence=inspection(workflow)
    ticket=invoke(workflow,'ops','create_vendor_ticket',target='INV-09.PV07',symptom='low current',evidence=evidence)
    assert ticket['simulated'] is True and ticket['status']=='submitted'
    assert ticket.get('reply') is None
    workflow.workflow_progress(workflow.now()+4*3600-1)
    assert workflow._object('vendor_tickets',ticket['ticket_id'])['status']=='submitted'
    workflow.workflow_progress(workflow.now()+4*3600)
    assert workflow._object('vendor_tickets',ticket['ticket_id'])['status']=='needs_evidence'


def test_vendor_hardware_evidence_schedules_future_visit_without_repair(workflow):
    ticket=invoke(workflow,'ops','create_vendor_ticket',target='INV-09.PV07.M14',symptom='hotspot',evidence=inspection(workflow,'hotspot'))
    workflow.workflow_progress(workflow.now()+4*3600)
    updated=workflow._object('vendor_tickets',ticket['ticket_id'])
    assert updated['status']=='visit_scheduled'
    assert updated['visit_at']>updated['reply']['at']
    assert not workflow.scene.actions
    assert updated['warranty_decision'] is None


def test_isolation_requires_approval_and_expires_without_module_replacement(workflow,monkeypatch):
    actions=[]
    monkeypatch.setattr(workflow.scene,'apply_isolation',lambda *args:actions.append(args),raising=False)
    isolation=invoke(workflow,'ops','request_isolation',target='INV-09.PV07',reason='safe repair',duration_minutes=20)
    assert not actions
    with pytest.raises(Fault):invoke(workflow,'ops','decide_isolation',isolation_id=isolation['isolation_id'],decision='approve')
    active=invoke(workflow,'mgr','decide_isolation',isolation_id=isolation['isolation_id'],decision='approve')
    assert active['status']=='active' and len(actions)==1
    workflow.workflow_progress(workflow.now()+1200)
    assert workflow._object('isolations',isolation['isolation_id'])['status']=='expired'
    with pytest.raises(Fault):invoke(workflow,'ops','complete_module_replacement',isolation_id=isolation['isolation_id'],module_id='INV-09.PV07.M14',evidence=inspection(workflow,'hotspot'))


def test_replacement_requires_matching_active_string_and_cannot_repeat(workflow,monkeypatch):
    actions=[]
    monkeypatch.setattr(workflow.scene,'apply_isolation',lambda *args:None,raising=False)
    monkeypatch.setattr(workflow.scene,'apply_module_replace',lambda *args:actions.append(args),raising=False)
    monkeypatch.setattr(workflow.scene,'end_isolation',lambda *args:None,raising=False)
    isolation=invoke(workflow,'ops','request_isolation',target='INV-09.PV07',reason='safe repair',duration_minutes=20)
    invoke(workflow,'human','decide_isolation',isolation_id=isolation['isolation_id'],decision='approve')
    evidence=inspection(workflow,'hotspot')
    with pytest.raises(Fault):invoke(workflow,'ops','complete_module_replacement',isolation_id=isolation['isolation_id'],module_id='INV-09.PV08.M14',evidence=evidence)
    result=invoke(workflow,'ops','complete_module_replacement',isolation_id=isolation['isolation_id'],module_id='INV-09.PV07.M14',evidence=evidence)
    assert result['replacement']['module_id']=='INV-09.PV07.M14' and len(actions)==1
    with pytest.raises(Fault):invoke(workflow,'ops','complete_module_replacement',isolation_id=isolation['isolation_id'],module_id='INV-09.PV07.M14',evidence=evidence)


def test_reports_reject_future_dates_and_keep_author(workflow):
    with pytest.raises(Fault):invoke(workflow,'mgr','submit_report',plant_id='plant-a',date='2026-12-05',content='future',incident_ids=[])
    with pytest.raises(Fault):invoke(workflow,'ops','submit_report',plant_id='plant-a',date='2026-11-29',content='report',incident_ids=[])
    saved=invoke(workflow,'mgr','submit_report',plant_id='plant-a',date='2026-11-29',content='Observed report',incident_ids=[])
    assert saved['created_by']=='mgr'
    result=invoke(workflow,'pe','list_reports',plant_id='plant-a',start_date='2026-11-29',end_date='2026-11-29',limit=50,cursor=None)
    assert result['items'][0]['report_id']==saved['report_id']


def test_evidence_rejects_unrelated_future_and_unknown_optimizer_records(workflow):
    evidence=inspection(workflow,'hotspot')
    with pytest.raises(Fault):invoke(workflow,'ops','create_vendor_ticket',target='INV-09.PV08',symptom='hotspot',evidence=evidence)
    workflow.db.set_meta('optimizer_review_history',{'INV-09.PV07.M14':[dict(day='2026-11-29',hit=True,comparable=True)]})
    with pytest.raises(Fault):invoke(workflow,'ops','create_vendor_ticket',target='INV-09.PV07.M14',symptom='hotspot',evidence=['optimizer:INV-09.PV07.M14@2026-11-29'])
    with pytest.raises(Fault):invoke(workflow,'ops','create_vendor_ticket',target='INV-09.PV07.M14',symptom='hotspot',evidence=['optimizer:INV-09.PV07.M14@2026-11-28'])


def test_vendor_progress_is_exact_once_and_visit_does_not_replace(workflow):
    ticket=invoke(workflow,'ops','create_vendor_ticket',target='INV-09.PV07.M14',symptom='hotspot',evidence=inspection(workflow,'hotspot'))
    due=workflow.now()+4*3600
    assert workflow.workflow_next_times(workflow.now(),due)==[due]
    workflow.workflow_progress(due)
    workflow.workflow_progress(due)
    from vsf_platform.clock import timestamp
    visit=timestamp(workflow._object('vendor_tickets',ticket['ticket_id'])['visit_at'])
    workflow.workflow_progress(visit)
    workflow.workflow_progress(visit)
    events=workflow.db.events_since(0,1000)
    assert sum(e['type']=='vendor_ticket.reply' for e in events)==1
    assert sum(e['type']=='vendor_ticket.visit' for e in events)==1
    assert workflow._object('vendor_tickets',ticket['ticket_id'])['status']=='technician_arrived'
    assert not workflow.scene.actions


def test_rejected_isolation_and_module_target_request_do_not_apply_actions(workflow):
    with pytest.raises(Fault):invoke(workflow,'ops','request_isolation',target='INV-09.PV07.M14',reason='wrong scope',duration_minutes=20)
    with pytest.raises(Fault):invoke(workflow,'ops','request_isolation',target='INV-09.PV07',reason='too long',duration_minutes=121)
    value=invoke(workflow,'ops','request_isolation',target='INV-09.PV07',reason='safe repair',duration_minutes=20)
    rejected=invoke(workflow,'mgr','decide_isolation',isolation_id=value['isolation_id'],decision='reject',comment='Wait for evidence')
    assert rejected['status']=='rejected' and not workflow.scene.actions
    with pytest.raises(Fault):invoke(workflow,'human','decide_isolation',isolation_id=value['isolation_id'],decision='approve')


def test_connector_evidence_does_not_authorize_module_replacement(workflow,monkeypatch):
    monkeypatch.setattr(workflow.scene,'apply_isolation',lambda *args:None,raising=False)
    monkeypatch.setattr(workflow.scene,'apply_module_replace',lambda *args:None,raising=False)
    monkeypatch.setattr(workflow.scene,'end_isolation',lambda *args:None,raising=False)
    value=invoke(workflow,'ops','request_isolation',target='INV-09.PV07',reason='repair',duration_minutes=20)
    invoke(workflow,'mgr','decide_isolation',isolation_id=value['isolation_id'],decision='approve')
    with pytest.raises(Fault):invoke(workflow,'ops','complete_module_replacement',isolation_id=value['isolation_id'],module_id='INV-09.PV07.M14',evidence=inspection(workflow,'damaged_connector'))
