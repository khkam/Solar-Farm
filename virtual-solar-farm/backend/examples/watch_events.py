"""SSE handoff reference: prints wake-up roles; does not invoke agents or models.

Production runtime must persist checkpoints AND enqueue work atomically before ack.
"""
import json
import os
import time

import httpx
from dotenv import load_dotenv


def recipients(event,client):
    kind=event['type']; data=event['data']; iid=event.get('incident_id')
    def owner():
        if not iid: return []
        result=client.get('/api/v1/incidents/'+iid).json()
        return [result['data']['assignee']] if result.get('ok') else []
    if kind=='anomaly.detected': return ['pe']
    if kind=='optimizer.daily_review': return ['pe'] if data.get('findings') else []
    if kind=='alarm.raised': return ['pe','mgr'] if data.get('severity')=='critical' else ['pe'] if data.get('severity')=='major' else []
    if kind=='alarm.cleared': return owner()
    if kind=='handoff': return [data['to']]
    if kind=='task.completed': return ['ops','pe']
    if kind=='task.failed': return ['ops']
    if kind=='approval.requested':
        approver=data.get('approver_role')
        if not approver and data.get('approval_id'):
            result=client.get('/api/v1/approvals/'+data['approval_id']).json()
            if result.get('ok'):approver=result['data'].get('approver_role')
        # Unknown authority must not silently route an approval to the manager.
        return [approver] if approver in {'human','mgr'} else ['human']
    if kind=='approval.decided': return owner() or (['pe'] if data['subject']['kind']=='command' else ['ops'])
    if kind in {'command.applied','command.verified','command.failed'}: return ['pe']
    if kind=='isolation.requested':return ['mgr']
    if kind=='task.waiting':return ['ops']
    if kind in {'vendor.ticket_updated','vendor.ticket.updated','isolation.updated','vendor_ticket.created','vendor_ticket.reply','vendor_ticket.visit','vendor_ticket.closed','isolation.decided','isolation.expired','module.replacement_completed'}:
        return list(dict.fromkeys(owner()+['ops','pe']))
    if kind=='report.submitted':return ['human']
    if kind in {'report.created','report.updated'}: return owner() or ['mgr']
    if kind=='incident.stale': return ['mgr']
    if kind.startswith('routine.'): return [data['agent']]
    return []


def main():
    load_dotenv()
    base=os.getenv('VSF_BASE_URL','http://127.0.0.1:8001').rstrip('/')
    token=os.environ['VSF_CLIENT_TOKEN']
    since=int(os.getenv('VSF_EVENT_SINCE','0'))
    with httpx.Client(base_url=base,headers={'Authorization':'Bearer '+token},timeout=30) as client:
        while True:
            try:
                with client.stream('GET','/api/v1/events',params={'since':since}) as response:
                    response.raise_for_status()
                    for line in response.iter_lines():
                        if not line.startswith('data: '): continue
                        event=json.loads(line[6:]); roles=recipients(event,client)
                        print(json.dumps(dict(seq=event['seq'],type=event['type'],roles=roles,incident_id=event['incident_id']),ensure_ascii=False),flush=True)
                        since=event['seq']
            except httpx.HTTPError as error:
                print(type(error).__name__+': reconnecting in 2 seconds',flush=True)
                time.sleep(2)


if __name__=='__main__': main()
