"""Read-only evidence tools over published observations and causal historical records."""
import json
import math
import re
from datetime import date, datetime
from statistics import median

from .clock import TZ, iso, timestamp
from .optimizer_review import consecutive_findings
from .sqlite_source import public_id


HISTORY = {'hist_incidents': ('incident_id','opened_at'), 'hist_tasks': ('task_id','created_at'),
           'hist_tickets': ('ticket_id','opened_at'), 'hist_approvals': ('approval_id','decided_at')}
IDENTITY = re.compile(r'INV-\d{2}(?:\.PV\d{2}(?:\.M\d{2})?)?')


def _identities(row):
    text=json.dumps(row,ensure_ascii=False)
    text=public_id(text)
    text=re.sub(r'OPT-(\d+)-(\d+)-(\d+)',r'INV-\1.PV\2.M\3',text)
    return set(IDENTITY.findall(text))


class EvidenceTools:
    def evidence_dispatch(self,role,tool,args):
        if tool not in {'search_history','get_optimizer_findings','rank_optimizers'}:
            return None
        self._plant(args['plant_id'])
        if tool=='search_history':
            data=EvidenceTools._search_history(self,args)
            return data,f"{data['total']} matching historical records; observations bounded by replay time."
        if tool=='get_optimizer_findings':
            data=EvidenceTools._optimizer_findings(self,args)
            return data,f"{len(data['findings'])} optimizer findings from persisted daily evidence."
        data=EvidenceTools._rank_optimizers(self,args)
        return data,f"{data['total']} comparable optimizer readings ranked by {args['metric']}."

    def _search_history(self,args):
        from .service import require,Fault
        now=self.now()
        try:
            start=timestamp(args['start_time']) if args.get('start_time') else self.source.start
            requested_end=timestamp(args['end_time']) if args.get('end_time') else now
        except (ValueError,TypeError):
            raise Fault('invalid_argument','Use ISO times including timezone.')
        require(requested_end>=start,'invalid_argument','end_time must be at or after start_time.')
        end=min(requested_end,now)
        identity=args.get('device_id')
        if identity:
            if identity in self.resources:
                self._resource(identity)
            else:
                asset_ids={public_id(r['asset_id']) for r in getattr(self.source,'assets',[]) if r.get('asset_id')}
                require(identity in asset_ids,'not_found',f'Resource {identity} does not exist.')
        historical=self.source.history_at(now)
        linked=set()
        if identity:
            for row in historical.get('hist_incidents',[]):
                if row.get('opened_at') and timestamp(row['opened_at'])<=now and any(value==identity or value.startswith(identity+'.') for value in _identities(row)):
                    linked.add(row['incident_id'])
        query=(args.get('query') or '').casefold().strip()
        items=[]
        for table,(id_field,time_field) in HISTORY.items():
            for row in historical.get(table,[]):
                if not row.get(time_field):continue
                at=timestamp(row[time_field])
                if not start<=at<=end:continue
                if identity and row.get('incident_id') not in linked and not any(value==identity or value.startswith(identity+'.') for value in _identities(row)):
                    continue
                if query and query not in json.dumps(row,ensure_ascii=False).casefold():continue
                items.append(dict(id=row[id_field],kind=table.removeprefix('hist_'),time=iso(at),source='historical',record=row))
        items.sort(key=lambda item:(item['time'],item['id']),reverse=True)
        return dict(self._page(items,args),as_of=iso(now),start_time=iso(start),end_time=iso(end))

    def _optimizer_findings(self,args):
        from .service import require,Fault
        now=self.now()
        today=datetime.fromtimestamp(now,TZ).date().isoformat()
        requested=args.get('day')
        if requested:
            try:
                require(date.fromisoformat(requested).isoformat()==requested,'invalid_argument','day must be YYYY-MM-DD.')
            except (ValueError,TypeError):
                raise Fault('invalid_argument','day must be YYYY-MM-DD.')
            require(requested<=today,'invalid_argument','Cannot retrieve a future optimizer review.')
        last_review=self.db.get_meta('optimizer_review_at',0)
        history=self.db.get_meta('optimizer_review_history',{})
        visible={}
        for identity,rows in history.items():
            days={}
            for original in rows:
                row=dict(original)
                evidence_at=row.get('evidence_at') or row['day']+'T18:00:00+08:00'
                if timestamp(evidence_at)>min(now,last_review):continue
                row['evidence_at']=evidence_at
                days[row['day']]=row
            visible[identity]=[days[day] for day in sorted(days)]
        available_days=sorted({row['day'] for rows in visible.values() for row in rows})
        selected=requested or (available_days[-1] if available_days else today)
        findings=[];statistics=[]
        for identity,rows in sorted(visible.items()):
            days=[row for row in rows if row['day']<=selected]
            if not days or days[-1]['day']!=selected:continue
            row=days[-1]
            streak=consecutive_findings(days)
            value=dict(device_id=identity,consecutive_comparable_days=streak,**row)
            repaired=getattr(self.scene,'is_module_replaced',lambda identity,at:False)(identity,now)
            value['current_resolution']='module_replaced' if repaired else None
            statistics.append(value)
            if row.get('hit') and streak>=2 and (requested or not repaired):
                findings.append(value)
        finding_ids={row['device_id'] for row in findings}
        statistics.sort(key=lambda row:(row['device_id'] not in finding_ids,row['device_id']))
        page=self._page(statistics,args)
        # Findings are a bounded subset of the same review page; total records and cursor
        # permit fetching every device without a second unbounded response array.
        page_ids={row['device_id'] for row in page['items']}
        return dict(day=selected,as_of=iso(now),pending=selected not in available_days,
                    findings=[row for row in findings if row['device_id'] in page_ids],finding_total=len(findings),
                    daystats=page['items'],total=page['total'],truncated=page['truncated'],next_cursor=page['next_cursor'],
                    evidence_at=max((r['evidence_at'] for r in statistics),default=None))

    def _rank_optimizers(self,args):
        from .service import require
        metric=args['metric']
        require(metric in {'peer_ratio','temp_delta_c'},'invalid_argument','Unsupported optimizer ranking metric.')
        at=min(self.now(),self.data.last)
        emi=self.data.latest('emi','EMI-01',at) or {}
        items=[]
        comparable=emi.get('as_of')==iso(at) and (emi.get('irradiance_w_m2') or 0)>=500
        if comparable:
            strings=sorted({r['parent_id'] for r in self.resources.values() if r['type']=='optimizer'})
            for sid in strings:
                string=self.data.latest('string',sid,at) or {}
                if string.get('as_of')!=iso(at) or not string.get('comparable'):continue
                rows=[row for row in self._optimizers(sid,at) if row.get('online') and row.get('as_of')==iso(at)
                      and all(isinstance(row.get(key),(int,float)) and math.isfinite(row[key]) for key in ('peer_ratio','output_power_w','temp_c'))]
                for row in rows:
                    peers=[peer['temp_c'] for peer in rows if peer['device_id']!=row['device_id']]
                    if len(peers)<2:continue
                    items.append(dict(row,temp_delta_c=row['temp_c']-median(peers),comparable=True))
        items.sort(key=lambda row:((row[metric] if metric=='peer_ratio' else -row[metric]),row['device_id']))
        return dict(self._page(items,args),metric=metric,as_of=iso(at),irradiance_threshold_w_m2=500)
