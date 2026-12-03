"""Simulated internal workflows; no outbound vendor messages or warranty lookup."""
from datetime import date, datetime, timedelta
import re
from .clock import TZ,iso,timestamp


def check(condition,code,message):
    from .service import require
    require(condition,code,message)


class WorkflowTools:
    def workflow_setup(self):
        for name in ('vendor_tickets','isolations','reports'):
            self.db.write(f'CREATE TABLE IF NOT EXISTS {name}(id TEXT PRIMARY KEY,payload TEXT NOT NULL)')

    def _workflow_target(self,target,module=False):
        match=re.fullmatch(r'(INV-\d{2}\.PV\d{2})(?:\.M(\d{2}))?',target or '')
        check(match is not None,'invalid_argument','Target must be a string or one module ID.')
        string=match[1]
        metadata=self._resource(string,'string')
        if module:check(match[2] is not None,'invalid_argument','One module ID is required; replacing an entire string is unsupported.')
        if match[2]:check(1<=int(match[2])<=metadata['modules'],'invalid_argument','Module position is outside this string.')
        return string

    def _workflow_incident(self,identity,target=None):
        if identity:
            incident=self._object('incidents',identity)
            check(timestamp(incident['created_at'])<=self.now(),'invalid_argument','Incident is not yet visible.')
            if target:
                check(any(target==v or target.startswith(v+'.') or v.startswith(target+'.') for v in incident['targets']),
                      'invalid_argument','Incident does not cover the target.')

    def _workflow_evidence(self,refs,target):
        check(isinstance(refs,list) and 0<len(refs)<=20,'invalid_argument','Provide one to twenty existing evidence references.')
        string=self._workflow_target(target)
        hardware=False
        validated=[]
        for ref in dict.fromkeys(refs):
            check(isinstance(ref,str),'invalid_argument','Evidence references must be IDs.')
            if ref.startswith('task:') or ref.startswith('T-'):
                identity=ref.removeprefix('task:')
                task=self._object('tasks',identity)
                check(task.get('status')=='completed' and task.get('completed_at') and timestamp(task['completed_at'])<=self.now(),
                      'invalid_argument','Task evidence must be completed and visible now.')
                check(string in task.get('targets',[]),'invalid_argument','Task evidence does not cover the target string.')
                result=task.get('result') or {}
                check(task.get('type')=='drone_inspection' and bool(result),'invalid_argument','Use a completed inspection result as task evidence.')
                hardware=hardware or result.get('finding') in {'hotspot','module_hotspot','micro_crack','damaged_module','damaged_connector'}
                validated.append(dict(ref=ref,observed_at=task['completed_at'],finding=result.get('finding')))
            elif ref.startswith('anomaly:') or ref.startswith('ANO-'):
                anomaly=self._object('anomalies',ref.removeprefix('anomaly:'))
                observed=anomaly.get('detected_at') or anomaly['started_at']
                check(timestamp(observed)<=self.now() and string in anomaly['targets'],'invalid_argument','Anomaly evidence is future or unrelated.')
                validated.append(dict(ref=ref,observed_at=observed,finding=anomaly['rule']))
            elif ref.startswith('optimizer:'):
                value=ref[len('optimizer:'):]
                check('@' in value,'invalid_argument','Optimizer evidence format is optimizer:DEVICE@YYYY-MM-DD.')
                identity,day=value.rsplit('@',1)
                check(identity.startswith(string+'.M') and ('.M' not in target or identity==target),'invalid_argument','Optimizer evidence must match the target.')
                observed=day+'T18:00:00+08:00'
                check(timestamp(observed)<=self.now(),'invalid_argument','Optimizer evidence is not yet visible.')
                rows=self.db.get_meta('optimizer_review_history',{}).get(identity,[])
                evidence=next((r for r in rows if r['day']==day),None)
                check(evidence is not None and evidence.get('comparable') and evidence.get('hit'),'invalid_argument','No matching recorded optimizer finding exists.')
                hardware=True
                validated.append(dict(ref=ref,observed_at=observed,finding='optimizer_joint_power_temperature'))
            else:check(False,'invalid_argument','Unknown evidence reference; use completed task, anomaly, or recorded optimizer finding IDs.')
        return validated,hardware

    def workflow_dispatch(self,role,tool,args):
        readers={'get_vendor_ticket':('vendor_tickets','ticket_id'),'get_isolation':('isolations','isolation_id')}
        if tool in readers:
            table,key=readers[tool]
            value=self._object(table,args[key])
            return value,f"{args[key]}: {value['status']}."
        permissions={'create_vendor_ticket':{'ops','human'},'request_isolation':{'ops','human'},
                     'decide_isolation':{'mgr','human'},'complete_module_replacement':{'ops','human'},
                     'submit_report':{'mgr','human'},'list_reports':{'pe','ops','mgr','human'}}
        if tool not in permissions:return None
        check(role in permissions[tool],'not_allowed','This role cannot perform this workflow action.')
        if tool=='create_vendor_ticket':
            target=args['target'];self._workflow_target(target)
            self._workflow_incident(args.get('incident_id'),target)
            evidence,hardware=self._workflow_evidence(args['evidence'],target)
            check(isinstance(args.get('symptom'),str) and bool(args['symptom'].strip()),'invalid_argument','Describe the observed symptom.')
            identity=self._id('vendor_tickets','VT')
            value=dict(ticket_id=identity,target=target,incident_id=args.get('incident_id'),symptom=args['symptom'],evidence=evidence,
                       created_by=role,created_at=iso(self.now()),status='submitted',simulated=True,
                       reply_due_at=iso(self.now()+4*3600),reply=None,visit_at=None,visited_at=None,
                       warranty_decision=None,charge_rm=None,hardware_evidence=hardware,
                       service='Simulated component service; no external message sent.')
            schedule=self.scene.config.get('vendor_schedule',{})
            visit_targets=schedule.get('technician',{}).get('isolate',[])
            from .sqlite_source import public_id
            if hardware and self._workflow_target(target) in [public_id(t) for t in visit_targets]:
                reply=schedule.get('ticket_reply',{}).get('at')
                visit=schedule.get('technician',{}).get('arrive')
                if reply and timestamp(reply)>self.now():value['reply_due_at']=iso(max(self.now()+4*3600,timestamp(reply)))
            self._save('vendor_tickets',value);self._event('vendor_ticket.created',value,value['incident_id'])
            return value,f'{identity}: simulated request submitted; no warranty determination.'
        if tool=='request_isolation':
            target=args['target'];string=self._workflow_target(target)
            check(string==target,'invalid_argument','Isolation targets one whole string, not an individual module.')
            duration=args['duration_minutes']
            check(isinstance(duration,int) and not isinstance(duration,bool) and 1<=duration<=120,'invalid_argument','Isolation duration must be 1–120 minutes.')
            check(bool(args.get('reason','').strip()),'invalid_argument','Isolation reason is required.')
            self._workflow_incident(args.get('incident_id'),target)
            check(not any(i['target']==target and i['status'] in {'pending_approval','active'} for i in self._objects('isolations')),
                  'conflict','A pending or active isolation already exists for this string.')
            observed=self.data.latest('string',target)
            power=observed.get('power_kw') if observed and observed.get('as_of') and self.now()-timestamp(observed['as_of'])<=300 else None
            identity=self._id('isolations','ISO')
            value=dict(isolation_id=identity,target=target,incident_id=args.get('incident_id'),reason=args['reason'],duration_minutes=duration,
                       created_at=iso(self.now()),created_by=role,status='pending_approval',decision=None,started_at=None,expires_at=None,
                       estimated_energy_impact_kwh=power*duration/60 if power is not None else None,
                       impact_assumption='Hold latest observed power constant for the requested duration; estimate, not a forecast.',replacement=None,simulated=True)
            self._save('isolations',value);self._event('isolation.requested',value,value['incident_id'])
            return value,f'{identity}: manager or human approval required before isolation.'
        if tool=='decide_isolation':
            value=self._object('isolations',args['isolation_id'])
            check(args['decision'] in {'approve','reject'},'invalid_argument','Decision must be approve or reject.')
            if value['decision'] is not None:
                check(value['decision']['decision']==args['decision'],'conflict','Isolation already has a different decision.')
                return value,f"{value['isolation_id']}: decision already recorded."
            check(value['status']=='pending_approval','conflict','Isolation is no longer pending.')
            value['decision']=dict(by=role,decision=args['decision'],comment=args.get('comment'),at=iso(self.now()))
            if args['decision']=='approve':
                until=self.now()+value['duration_minutes']*60
                value.update(status='active',started_at=iso(self.now()),expires_at=iso(until))
                self.scene.apply_isolation(value['target'],self.now(),until,value['isolation_id'])
                self.db.set_meta('actions',self.scene.actions)
            else:value['status']='rejected'
            self._save('isolations',value);self._event('isolation.decided',value,value['incident_id'])
            return value,f"{value['isolation_id']}: {value['status']}."
        if tool=='complete_module_replacement':
            value=self._object('isolations',args['isolation_id'])
            string=self._workflow_target(args['module_id'],module=True)
            check(value['target']==string,'invalid_argument','Module must belong to the isolated string.')
            check(value['status']=='active' and timestamp(value['started_at'])<=self.now()<timestamp(value['expires_at']),
                  'conflict','Module replacement requires an active approved isolation.')
            check(value.get('replacement') is None,'conflict','This isolation already has a replacement completion.')
            evidence,hardware=self._workflow_evidence(args['evidence'],args['module_id'])
            module_evidence=any(item['finding'] in {'hotspot','module_hotspot','micro_crack','damaged_module','optimizer_joint_power_temperature'} for item in evidence)
            check(hardware and module_evidence,'invalid_argument','Module replacement needs recorded module evidence, not only low current, soiling, or connector damage.')
            action_id=value['isolation_id']+':module'
            self.scene.apply_module_replace(args['module_id'],self.now(),action_id)
            self.scene.end_isolation(value['isolation_id'],self.now())
            self.db.set_meta('actions',self.scene.actions)
            value.update(status='completed',ended_at=iso(self.now()),replacement=dict(module_id=args['module_id'],completed_at=iso(self.now()),
                completed_by=role,evidence=evidence,simulated=True,charge_rm=None,warranty_decision=None))
            self._save('isolations',value);self._event('module.replacement_completed',value,value['incident_id'])
            return value,'Simulated module replacement recorded; observed recovery still requires verification.'
        if tool=='submit_report':
            self._plant(args['plant_id'])
            requested=date.fromisoformat(args['date'])
            check(requested<=datetime.fromtimestamp(self.now(),TZ).date(),'invalid_argument','Cannot submit a report for a future date.')
            check(isinstance(args.get('content'),str) and bool(args['content'].strip()),'invalid_argument','Report content is required.')
            incident_ids=list(dict.fromkeys(args.get('incident_ids') or []))
            for identity in incident_ids:self._workflow_incident(identity)
            identity=self._id('reports','RPT')
            value=dict(report_id=identity,plant_id=args['plant_id'],date=requested.isoformat(),content=args['content'],incident_ids=incident_ids,
                       created_by=role,created_at=iso(self.now()),status='submitted',data_cutoff=iso(self.now()))
            self._save('reports',value);self._event('report.submitted',dict(report_id=identity,date=value['date'],created_by=role))
            return value,f'{identity}: daily report stored.'
        self._plant(args['plant_id'])
        start=args.get('start_date') or args.get('from');end=args.get('end_date') or args.get('to')
        if start:date.fromisoformat(start)
        if end:date.fromisoformat(end)
        check(not start or not end or start<=end,'invalid_argument','Report date range is reversed.')
        rows=[r for r in self._objects('reports') if r['plant_id']==args['plant_id'] and timestamp(r['created_at'])<=self.now()
              and (not start or r['date']>=start) and (not end or r['date']<=end)]
        return self._page(rows,args),f'{len(rows)} stored reports.'

    def workflow_next_times(self,cursor,target):
        candidates=[]
        for value in self._objects('vendor_tickets'):
            key='reply_due_at' if value['status']=='submitted' else 'visit_at' if value['status']=='visit_scheduled' else None
            if key and value.get(key) and cursor<timestamp(value[key])<=target:candidates.append(timestamp(value[key]))
        for value in self._objects('isolations'):
            if value['status']=='active' and cursor<timestamp(value['expires_at'])<=target:candidates.append(timestamp(value['expires_at']))
        return candidates

    def workflow_progress(self,at):
        for value in self._objects('vendor_tickets'):
            if value['status']=='submitted' and timestamp(value['reply_due_at'])<=at:
                due=timestamp(value['reply_due_at'])
                value['reply']=dict(at=iso(due),simulated=True,text='Hardware evidence received; simulated technician visit scheduled. Warranty and charges undetermined.' if value['hardware_evidence'] else 'Evidence does not establish a hardware defect. Provide a recorded inspection or optimizer finding.')
                value['status']='visit_scheduled' if value['hardware_evidence'] else 'needs_evidence'
                if value['hardware_evidence']:
                    visit=datetime.fromtimestamp(due,TZ).replace(hour=14,minute=0,second=0,microsecond=0)
                    if visit.timestamp()<=due:visit+=timedelta(days=1)
                    value['visit_at']=iso(visit.timestamp())
                    schedule=self.scene.config.get('vendor_schedule',{})
                    from .sqlite_source import public_id
                    targets=[public_id(t) for t in schedule.get('technician',{}).get('isolate',[])]
                    scripted=schedule.get('technician',{}).get('arrive')
                    if self._workflow_target(value['target']) in targets and scripted and timestamp(scripted)>due:
                        value['visit_at']=scripted
                self._save('vendor_tickets',value);self._event('vendor_ticket.reply',value,value['incident_id'],due)
            if value['status']=='visit_scheduled' and timestamp(value['visit_at'])<=at:
                value.update(status='technician_arrived',visited_at=value['visit_at'])
                self._save('vendor_tickets',value);self._event('vendor_ticket.visit',value,value['incident_id'],timestamp(value['visit_at']))
        for value in self._objects('isolations'):
            if value['status']=='active' and timestamp(value['expires_at'])<=at:
                value.update(status='expired',ended_at=value['expires_at'])
                self._save('isolations',value);self._event('isolation.expired',value,value['incident_id'],timestamp(value['expires_at']))
