from types import SimpleNamespace
from examples.watch_events import recipients


def test_optimizer_and_human_approval_routing():
    client=SimpleNamespace(get=lambda path:SimpleNamespace(json=lambda:dict(ok=True,data=dict(approver_role='human',assignee='ops'))))
    assert recipients(dict(type='optimizer.daily_review',data=dict(findings=[{'device_id':'M'}])),client)==['pe']
    assert recipients(dict(type='optimizer.daily_review',data=dict(findings=[])),client)==[]
    event=dict(type='approval.requested',data=dict(approval_id='A',subject=dict(kind='task')))
    assert recipients(event,client)==['human']
    event['data']['approver_role']='mgr'
    assert recipients(event,client)==['mgr']


def test_vendor_and_isolation_routes_keep_owner_informed():
    client=SimpleNamespace(get=lambda path:SimpleNamespace(json=lambda:dict(ok=True,data=dict(assignee='mgr'))))
    for kind in ['vendor_ticket.reply','vendor_ticket.visit','isolation.decided','isolation.expired','module.replacement_completed']:
        roles=recipients(dict(type=kind,data={},incident_id='I'),client)
        assert 'pe' in roles and 'mgr' in roles
    assert recipients(dict(type='isolation.requested',data={}),client)==['mgr']
    assert recipients(dict(type='report.submitted',data={'created_by':'mgr'}),client)==['human']
