"""Shared platform operations. Role policy is enforced here as well as at HTTP ingress."""
import base64
import copy
import hashlib
import json
import math
import re
import threading
import time
from collections import Counter, defaultdict
from datetime import datetime, timedelta
from statistics import mean, median

from jsonschema.exceptions import ValidationError

from .analytics import evaluate
from .clock import SimClock, TZ, iso, timestamp
from .contracts import ROLES, TOOLS, validate_args
from .data import DataEngine, HistorySource, STATES, TABLES, TYPE_IDS, fs, normalize_device
from .scenario import Scene
from .store import Store
from .checkpoint import DatabaseLease
from .comparison_metrics import device_comparison, plant_comparison
from . import optimizer_review
from .evidence_tools import EvidenceTools
from .workflow_tools import WorkflowTools
from .field_ops import FieldOpsMixin, forecast_public


class Fault(Exception):
    def __init__(self,code,message,hint='Check the request and retry.'):
        self.code,self.message,self.hint=code,message,hint


def require(condition,code,message,hint='Check the request and retry.'):
    if not condition:
        raise Fault(code,message,hint)


def rounded(value,key=''):
    if isinstance(value,dict):
        return {k:rounded(v,k) for k,v in value.items()}
    if isinstance(value,list):
        return [rounded(item,key) for item in value]
    if isinstance(value,float):
        digits=0 if key.endswith('_v') or key in {'cost','est_cost','loss_value','revenue','revenue_today','revenue_total','est_loss_value'} else 2 if any(s in key for s in ['ratio','current','efficiency','soc','soh','coverage']) else 1
        return round(value,digits)
    return value


class Platform(EvidenceTools,WorkflowTools,FieldOpsMixin):
    def __init__(self,settings,source=None):
        self.lease=DatabaseLease(settings.database)
        try:
            self._initialize(settings,source)
        except BaseException:
            if hasattr(self,'db'):
                try:self.db.close()
                except Exception:pass
            self.lease.close()
            raise

    def _initialize(self,settings,source):
        self.settings=settings
        self.lock=threading.RLock()
        self.db=Store(settings.database)
        self.workflow_setup()
        for table in ['incidents','tasks','commands','approvals','anomalies','alarms','tool_calls']:
            self.db.write(f'CREATE TABLE IF NOT EXISTS {table}(id TEXT PRIMARY KEY,payload TEXT NOT NULL)')
        self.db.write('CREATE TABLE IF NOT EXISTS idempotency(role TEXT,tool TEXT,key TEXT,fingerprint TEXT,result TEXT,PRIMARY KEY(role,tool,key))')
        self.db.write('CREATE TABLE IF NOT EXISTS incident_timeline(id INTEGER PRIMARY KEY AUTOINCREMENT,incident_id TEXT,ts INTEGER,payload TEXT)')
        self.source=source or HistorySource(settings.data_dir,settings.scenario)
        if self.db.get_meta('source_identity') not in {None,self.source.identity}:
            self.db.close()
            raise Fault('conflict','Dataset changed; reset the platform or select a separate database before replay.')
        self.db.set_meta('source_identity',self.source.identity)
        self.scene=Scene(self.source.scene_config,self.db.get_meta('actions',[]))
        current=self.db.get_meta('sim_now',settings.clock_start)
        if self.db.get_meta('last_ts',current)>current:
            self.db.close()
            raise Fault('conflict','Published time exceeds persisted clock; reset this inconsistent database.')
        require(self.source.start<=current<=self.source.end,'invalid_argument','Clock start is outside the input data range.')
        self.clock=SimClock(current,settings.speed,paused=True)
        self.data=DataEngine(self.db,self.source,self.scene)
        self.data.publish_until(current)
        self.position=current
        self.resources=self._resources()
        self._sync_alarms(current,initial=True)
        with self.db.transaction():
            self.db.set_meta('sim_now',current)
            if getattr(self.source,'bundle',None) is not None:
                first=int(datetime.fromtimestamp(self.source.start,TZ).replace(hour=18,minute=0,second=0,microsecond=0).timestamp())
                last=self.db.get_meta('optimizer_review_at',first-86400)
                for review_at in range(max(first,last+86400),current+1,86400):
                    self._review_optimizers(review_at)
            for role in ROLES: self._event('routine.startup',dict(agent=role),at=current)
        self.clock.set(paused=settings.paused)

    def _resources(self):
        plant=self.source.plant
        station=plant['station']
        modules=plant['array']['modules_per_string']
        resources={}
        for dev in self.source.topology.dev_list():
            name=dev['devName']; tid=dev['devTypeId']
            kind=next(k for k,v in TYPE_IDS.items() if tid==v)
            parent=None
            if tid==46:
                _,inv,string,module=name.split('-')
                parent=f'INV-{inv}.PV{string}'
                name=f'{parent}.M{module}'
            resources[name]=dict(device_id=name,name=name,type=kind,type_id=tid,plant_id='plant-a',parent_id=parent,
                serial=dev['esnCode'],model=dev['model'],software_version=dev['softwareVersion'],
                rated_power_kw=plant['inverter']['rated_kw'] if tid==1 else plant['ess']['max_kw'] if tid==41 else None,
                string_count=self.source.sim.SPI if tid==1 else None,optimizer_count=dev.get('optimizerNumber') or 0,
                latitude=station['latitude'],longitude=station['longitude'],scene_position=None,
                source=dict(dev_id=dev['id'],dev_dn=dev['devDn']))
            if tid==1:
                for pv in range(1,self.source.sim.SPI+1):
                    sid=f'{name}.PV{pv:02d}'
                    resources[sid]=dict(string_id=sid,inverter_id=name,device_id=sid,type='string',plant_id='plant-a',parent_id=name,
                        mppt=(pv+1)//2,modules=modules,module_wp=plant['module']['pmax_w'],optimizer_count=modules if dev.get('optimizerNumber') else 0)
        return resources

    def now(self):
        if getattr(self,'_at',None) is not None:
            return self._at
        return min(int(self.clock.now()),self.source.end)

    def _objects(self,kind):
        return [json.loads(row['payload']) for row in self.db.read(f'SELECT payload FROM {kind} ORDER BY id')]

    def _object(self,kind,identity):
        rows=self.db.read(f'SELECT payload FROM {kind} WHERE id=?',(identity,))
        require(bool(rows),'not_found',f'{kind}: {identity} does not exist.')
        return json.loads(rows[0]['payload'])

    def _save(self,kind,value):
        field={'incidents':'incident_id','tasks':'task_id','commands':'command_id','approvals':'approval_id','anomalies':'anomaly_id','alarms':'alarm_id','tool_calls':'id','vendor_tickets':'ticket_id','isolations':'isolation_id','reports':'report_id'}[kind]
        self.db.write(f'INSERT OR REPLACE INTO {kind} VALUES(?,?)',(value[field],json.dumps(value,allow_nan=False)))
        return value

    def _id(self,kind,prefix):
        return f'{prefix}-{self.db.read(f"SELECT count(*) AS n FROM {kind}")[0]["n"]+1:04d}'

    def _event(self,kind,data,incident_id=None,at=None):
        return self.db.emit(self.now() if at is None else at,kind,data,incident_id)

    def _step(self,incident_id,kind,data,at=None):
        at=self.now() if at is None else at
        self.db.write('INSERT INTO incident_timeline(incident_id,ts,payload) VALUES(?,?,?)',
                      (incident_id,at,json.dumps(dict(kind=kind,**data))))
        incident=self._object('incidents',incident_id)
        incident['updated_at']=iso(at)
        self._save('incidents',incident)

    def _resource(self,identity,kind=None):
        require(identity in self.resources,'not_found',f'Resource {identity} does not exist.','Use list_devices or get_inverter_strings to discover IDs.')
        value=self.resources[identity]
        require(kind is None or value['type']==kind,'invalid_argument',f'{identity} is not a {kind}.')
        return value

    def _plant(self,plant_id):
        require(plant_id=='plant-a','not_found',f'Plant {plant_id} does not exist.')

    def _page(self,items,args):
        cursor=args.get('cursor'); offset=0
        if cursor:
            try:
                offset=int(base64.urlsafe_b64decode(cursor.encode()).decode())
                require(offset>=0,'invalid_argument','Cursor must be a returned next_cursor.')
            except (ValueError,UnicodeError):
                raise Fault('invalid_argument','Invalid pagination cursor.')
        limit=args.get('limit') or 50
        following=offset+limit
        return dict(items=items[offset:following],next_cursor=base64.urlsafe_b64encode(str(following).encode()).decode() if following<len(items) else None,
                    total=len(items),truncated=following<len(items))

    def _realtime(self,identity):
        meta=self._resource(identity)
        if meta['type']=='optimizer':
            row=next((r for r in self._optimizers(meta['parent_id']) if r['device_id']==identity),None)
        else:
            row=self.data.latest(meta['type'],identity)
        require(row is not None,'upstream_unavailable',f'No observed data is available for {identity}.')
        row=copy.deepcopy(row)
        if meta['type'] in {'inverter','meter','ess','ac_distribution','emi'}:
            row.update(device_comparison(self,meta['type'],identity,row))
        row['data_age_s']=max(0,self.now()-timestamp(row['as_of']))
        return row

    def _optimizers(self,string_id,at=None):
        self._resource(string_id,'string')
        at=self.data.last if at is None else min(at,self.data.last)
        rows=[normalize_device(name,46,raw,at) for name,raw in self.source.optimizer_snapshot(at,string_id).items()]
        rows=[r for r in rows if r['string_id']==string_id]
        total=sum(r['output_power_w'] or 0 for r in rows)
        inverter,pv=string_id.split('.PV')
        raw=self.source.snapshot(at).get(inverter)
        original_current=float(raw[1].get(f'pv{int(pv)}_i') or 0) if raw else None
        string=self.data.latest('string',string_id,at)
        factor=string['current_a']/original_current if string and string.get('current_a') is not None and original_current else 1
        for row in rows:
            identity=row['device_id']
            if not self.scene.is_module_replaced(identity,at):continue
            actions=[a['ts'] for a in self.scene.actions if a['type']=='module_replace' and identity in a['targets'] and a['ts']<=at]
            fraction=min(1,max(0,(at-max(at-300,min(actions)))/300))
            peers=[r for r in rows if r['device_id']!=identity and not self.scene.is_module_replaced(r['device_id'],at)]
            for key in ('output_power_w','temp_c'):
                values=[r[key] for r in peers if r.get(key) is not None]
                if values and row.get(key) is not None:row[key]+=fraction*(median(values)-row[key])
        adjusted_total=sum(r['output_power_w'] or 0 for r in rows)
        optimizer_scale=total*factor/adjusted_total if adjusted_total else factor
        midnight=int(datetime.fromtimestamp(at,TZ).replace(hour=0,minute=0,second=0,microsecond=0).timestamp())
        gains=self.db.read('SELECT gain FROM effect_energy WHERE id=? AND ts BETWEEN ? AND ? ORDER BY ts DESC LIMIT 1',(string_id,midnight,at))
        gain=gains[0]['gain'] if gains else 0
        for row in rows:
            share=row['output_power_w']/total if total and row['output_power_w'] is not None else 1/max(1,len(rows))
            if row['energy_today_kwh'] is not None: row['energy_today_kwh']+=gain*share
            for key in ['output_power_w','input_current_a','output_current_a']:
                if row[key] is not None:
                    row[key]*=optimizer_scale
            if row.get('input_voltage_v') and row.get('output_power_w') is not None:
                row['input_current_a']=row['output_power_w']/.99/row['input_voltage_v']
        for row in rows:
            peers=[r['output_power_w'] for r in rows if r is not row and r['output_power_w'] is not None]
            center=median(peers) if peers else None
            row['peer_ratio']=row['output_power_w']/center if center and row['output_power_w'] is not None else None
            temperatures=[r['temp_c'] for r in rows if r is not row and r.get('temp_c') is not None]
            row['temp_delta_c']=row['temp_c']-median(temperatures) if temperatures and row.get('temp_c') is not None else None
            emi=self.data.latest('emi','EMI-01',at) or {}
            row['comparable']=bool(string and string.get('comparable') and row.get('online') and row.get('as_of')==emi.get('as_of') and (emi.get('irradiance_w_m2') or 0)>=500)
        return rows

    def plant_info(self):
        station=self.source.plant['station']
        counts=Counter(r['type'] for r in self.resources.values())
        return dict(plant_id='plant-a',name=station['stationName'],address=station['stationAddr'],latitude=station['latitude'],longitude=station['longitude'],
                    capacity_kwp=self.source.sim.S*self.source.plant['array']['modules_per_string']*self.source.plant['module']['pmax_w']/1000,
                    grid_connection_date=station['cod'],grid_connection_state='connected',contact_person='Demo Ops',contact_method=None,
                    timezone='Asia/Kuala_Lumpur',tariff_per_kwh=station['tariff_per_kwh'],currency=station['currency'],device_counts=dict(counts),
                    source={'plant_code':station['stationCode']})

    def _plant_status(self):
        rows=[]
        for name,meta in self.resources.items():
            if meta['type']=='inverter':
                row=self.data.latest('inverter',name)
                if row: rows.append(row)
        power_complete=len(rows)==self.source.sim.N and len({r.get('as_of') for r in rows})==1 and all(r.get('online') and r.get('ac_power_kw') is not None for r in rows)
        def total(key):
            if key=='ac_power_kw' and not power_complete:return None
            values=[r[key] for r in rows if r.get(key) is not None and (key!='energy_today_kwh' or r['as_of'][:10]==iso(self.now())[:10])]
            return sum(values) if values else None
        emi=self.data.latest('emi','EMI-01') or {}
        meter=self.data.latest('meter','METER-01') or {}
        observed=[timestamp(r['as_of']) for r in [*rows,emi,meter] if r.get('as_of')]
        as_of=min(observed) if observed else self.data.last
        age=max(0,self.now()-as_of)
        for row,fields in [(emi,['irradiation_today_kwh_m2']),(meter,['export_energy_today_kwh','import_energy_today_kwh'])]:
            if row.get('as_of','')[:10]!=iso(self.now())[:10]:
                row.update({field:None for field in fields})
        info=self.plant_info(); tariff=info['tariff_per_kwh']
        energy=total('energy_today_kwh'); rad=emi.get('irradiation_today_kwh_m2')
        health='disconnected' if age>600 or not any(r.get('online') for r in rows) else 'faulty' if any(r.get('state') in {'fault','derating','dc_switch_off'} for r in rows) or any(a['status']=='active' and a['severity'] in {'major','critical'} for a in self._objects('alarms')) else 'healthy'
        report=self._energy(dict(start_time=datetime.fromtimestamp(self.now(),TZ).replace(day=1,hour=0,minute=0,second=0,microsecond=0).isoformat(),end_time=iso(self.now()),interval='1mo'))
        result=dict(plant_id='plant-a',as_of=iso(as_of),data_age_s=age,health=health,
                    grid_connection_state='connected' if meter.get('online') and any(r.get('online') for r in rows) else 'disconnected',
                    ac_power_kw=total('ac_power_kw'),export_power_kw=meter.get('active_power_kw'),irradiance_w_m2=emi.get('irradiance_w_m2'),
                    energy_today_kwh=energy,energy_month_kwh=sum(r['energy_kwh'] or 0 for r in report['items']) if any(r['energy_kwh'] is not None for r in report['items']) else None,energy_total_kwh=total('energy_total_kwh'),
                    on_grid_energy_today_kwh=meter.get('export_energy_today_kwh'),consumption_today_kwh=meter.get('import_energy_today_kwh'),
                    revenue_today=energy*tariff if energy is not None else None,revenue_total=total('energy_total_kwh')*tariff if total('energy_total_kwh') is not None else None,
                    performance_ratio_today=energy/(rad*info['capacity_kwp']) if energy is not None and rad else None,
                    inverters_by_state=dict(Counter(r['state'] for r in rows)),open_alarms=sum(a['status']=='active' for a in self._objects('alarms')),
                    open_incidents=sum(i['status'] not in {'closed','resolved'} for i in self._objects('incidents')))
        result.update(plant_comparison(self,result,info['capacity_kwp']))
        pr_eligible=power_complete and all(r.get('state_code')==512 for r in rows) and emi.get('as_of')==rows[0].get('as_of') and (emi.get('irradiance_w_m2') or 0)>=300
        if not pr_eligible:result['delta']['pr_delta']=None
        result['pr_comparable']=pr_eligible
        return result

    def _range(self,args):
        try:
            start,end=timestamp(args['start_time']),timestamp(args['end_time'])
        except (ValueError,TypeError):
            raise Fault('invalid_argument','Use ISO times including timezone.')
        require(end>=start,'invalid_argument','end_time must be at or after start_time.')
        return start,min(end,self.data.last)

    def _history(self,args):
        start,end=self._range(args)
        step={'5m':300,'15m':900,'1h':3600,'1d':86400}[args['interval']]
        require(step>=3600 or timestamp(args['end_time'])-start<=31*86400,'invalid_argument','Fine-grained queries are limited to 31 days.','Use interval 1h or 1d for three months.')
        window=args.get('window'); bounds=None
        if window:
            require(bool(re.fullmatch(r'(?:[01]\d|2[0-3]):[0-5]\d-(?:[01]\d|2[0-3]):[0-5]\d',window)),'invalid_argument','window must be HH:MM-HH:MM.')
            bounds=window.split('-'); require(bounds[0]<bounds[1],'invalid_argument','Daily window must not cross midnight.')
        require(len(args['ids'])*len(args['metrics'])<=48,'invalid_argument','Too many requested series for a bounded response.')
        result=[]; total=0
        for identity in args['ids']:
            kind=self._resource(identity)['type']
            rows=self.data.series(kind,identity,start,end) if kind!='optimizer' else [(t,next((r for r in self._optimizers(identity.rsplit('.M',1)[0],t) if r['device_id']==identity),{})) for t in range((start+299)//300*300,end+1,300)]
            for metric in args['metrics']:
                require(any(metric in r for _,r in rows) or not rows,'invalid_argument',f'{identity} has no metric {metric}.')
                bins=defaultdict(list)
                for ts,row in rows:
                    moment=datetime.fromtimestamp(ts,TZ).strftime('%H:%M')
                    if bounds and not bounds[0]<=moment<bounds[1]: continue
                    if args.get('comparable_only') and not row.get('comparable'): continue
                    value=row.get(metric)
                    require(value is None or isinstance(value,(int,float)) and not isinstance(value,bool),'invalid_argument',f'{metric} is not a numeric metric.')
                    bucket=(ts+28800)//step*step-28800
                    bins[bucket].append(value)
                points=[]
                for bucket,values in sorted(bins.items()):
                    valid=[v for v in values if v is not None]
                    mode=args.get('agg') or 'avg'
                    value=None if not valid else {'avg':mean,'min':min,'max':max,'last':lambda v:v[-1],'sum':sum}[mode](valid)
                    points.append([iso(bucket),value])
                valid=[p[1] for p in points if p[1] is not None]
                total+=len(points)
                result.append(dict(id=identity,metric=metric,points=points,statistics=dict(count=len(valid),min=min(valid) if valid else None,max=max(valid) if valid else None,avg=mean(valid) if valid else None)))
        budget=max(1,48//max(1,len(result)))
        for series in result:
            points=series['points']
            if len(points)>budget:
                indices=sorted({round(i*(len(points)-1)/max(1,budget-1)) for i in range(budget)})
                series['points']=[points[i] for i in indices]
        return dict(interval=args['interval'],agg=args.get('agg') or 'avg',window=window,series=result,total=total,truncated=total>48,sampling='bounded_preview' if total>48 else 'complete')

    def _energy(self,args):
        start,end=self._range(args)
        buckets={}
        capacity=self.plant_info()['capacity_kwp']; tariff=self.source.plant['station']['tariff_per_kwh']
        def bucket_at(ts):
            moment=datetime.fromtimestamp(ts,TZ); interval=args['interval']
            bucket=moment.replace(minute=0,second=0,microsecond=0) if interval=='1h' else moment.replace(hour=0,minute=0,second=0,microsecond=0)
            if interval in {'1mo','1y'}: bucket=bucket.replace(day=1)
            if interval=='1y': bucket=bucket.replace(month=1)
            key=bucket.isoformat()
            return buckets.setdefault(key,dict(time=key,energy_kwh=None,on_grid_kwh=None,consumption_kwh=None,irradiation_kwh_m2=None,
                theoretical_kwh=None,performance_ratio=None,specific_yield_kwh_kwp=None,revenue=None))
        mappings={'inverter':[('energy_today_kwh','energy_kwh',True,None)],
                  'emi':[('irradiation_today_kwh_m2','irradiation_kwh_m2',True,None)],
                  'meter':[('export_energy_total_kwh','on_grid_kwh',False,'export_energy_today_kwh'),
                           ('import_energy_total_kwh','consumption_kwh',False,'import_energy_today_kwh')]}
        for resource,meta in self.resources.items():
            kind=meta['type']
            if kind not in mappings: continue
            prior=self.data.latest(kind,resource,start-1)
            for ts,row in self.data.series(kind,resource,start,end):
                for field,output,daily,fallback in mappings[kind]:
                    value=row.get(field)
                    if value is None: continue
                    same_day=prior and prior['as_of'][:10]==row['as_of'][:10]
                    if prior and prior.get(field) is not None and (not daily or same_day):
                        delta=value-prior[field]
                    elif daily: delta=value
                    else: delta=row.get(fallback)
                    if delta is not None:
                        bucket=bucket_at(ts)
                        bucket[output]=(bucket[output] or 0)+max(0,delta)
                prior=row
        for value in buckets.values():
            energy=value['energy_kwh']; rad=value['irradiation_kwh_m2']
            value['specific_yield_kwh_kwp']=energy/capacity if energy is not None else None
            value['revenue']=energy*tariff if energy is not None else None
            value['theoretical_kwh']=rad*capacity if rad is not None else None
            value['performance_ratio']=energy/(rad*capacity) if energy is not None and rad else None
        return dict(**self._page([buckets[k] for k in sorted(buckets)],args),interval=args['interval'],as_of=iso(self.data.last))

    def _loss(self,args):
        start,end=self._range(args)
        actual=expected=0
        for target in args['targets']:
            meta=self._resource(target)
            targets=[target] if meta['type']=='string' else [sid for sid,m in self.resources.items() if m['type']=='string' and m['parent_id']==target]
            require(bool(targets),'not_supported','Loss estimation requires strings or inverters in v1.')
            for sid in targets:
                for ts,row in self.data.series('string',sid,start,end):
                    if not row.get('comparable') or row['power_kw'] is None: continue
                    ratio=row.get('peer_ratio') if args.get('method')!='baseline' else row.get('baseline_ratio')
                    if ratio is None or ratio<=0:
                        baseline=self.data.baselines.get(sid,1)
                        peers=[p['i'] for p in self.db.read('SELECT current_a AS i FROM string_5m WHERE ts=? AND comparable=1 AND current_a IS NOT NULL',(ts,))]
                        peer=median(peers) if peers else None
                        estimated=(peer or 0)*(baseline if args.get('method')=='baseline' else 1)*row['voltage_v']/1000
                    else:
                        estimated=row['power_kw']/ratio
                    actual+=row['power_kw']/12
                    expected+=max(row['power_kw'],estimated)/12
        lost=max(0,expected-actual)
        return dict(expected_kwh=expected,actual_kwh=actual,loss_kwh=lost,loss_value=lost*self.source.plant['station']['tariff_per_kwh'],
                    loss_per_day_kwh=lost/max((end-start)/86400,1),method=args.get('method') or 'peer_median',assumptions=['Only observed comparable points are included.','Peer-current estimates are not fault diagnoses.'])

    def call(self,role,tool,args):
        with self.lock:
            started=time.perf_counter()
            def audit(ok):
                try: json.dumps(args,allow_nan=False)
                except (ValueError,TypeError): recorded={'invalid_payload':True}
                else: recorded=args
                self._save('tool_calls',dict(id=self._id('tool_calls','CALL'),ts=self.now(),agent=role,tool=tool,args=recorded,ok=ok,
                    latency_ms=round((time.perf_counter()-started)*1000,2),incident_id=args.get('incident_id') if isinstance(args,dict) else None))
            try:
                require(tool in TOOLS,'not_found',f'Tool {tool} does not exist.')
                require(role=='human' or role in ROLES and tool in ROLES[role],'not_allowed',f'{role} cannot call {tool}.')
                try:
                    args=validate_args(tool,args)
                except ValidationError as exc:
                    raise Fault('invalid_argument',exc.message[:240],'Check the tool input schema; optional arguments may be null.')
                self.advance_to(self.now())
                key=args.get('idempotency_key')
                fingerprint=hashlib.sha256(json.dumps(args,sort_keys=True,allow_nan=False).encode()).hexdigest()
                with self.db.transaction():
                    if key:
                        stored=self.db.read('SELECT * FROM idempotency WHERE role=? AND tool=? AND key=?',(role,tool,key))
                        if stored:
                            require(stored[0]['fingerprint']==fingerprint,'conflict','Idempotency key was already used for different arguments.')
                            return json.loads(stored[0]['result'])
                    data,summary=self._dispatch(role,tool,args)
                    result=rounded(dict(ok=True,summary=summary,as_of=data.get('as_of',iso(self.now())),data=data))
                    if isinstance(data,dict) and 'truncated' in data:
                        result.update(truncated=data['truncated'],total=data['total'])
                    if key:
                        self.db.write('INSERT INTO idempotency VALUES(?,?,?,?,?)',(role,tool,key,fingerprint,json.dumps(result)))
                    iid=data.get('incident_id') or args.get('incident_id')
                    if iid and tool!='log_step':
                        metadata=dict(agent=role,tool_call=dict(method=tool,path=None,params=args,response_summary=summary))
                        self._step(iid,'action',metadata)
                        self._step(iid,'observation',dict(agent=role,text=summary))
                        self._event('incident.step',dict(agent=role,kind='observation',text=summary),iid)
                    audit(True)
                return result
            except Fault as error:
                with self.db.transaction(): audit(False)
                return dict(ok=False,error=dict(code=error.code,message=error.message,hint=error.hint))
            except (ValueError,TypeError) as error:
                with self.db.transaction(): audit(False)
                return dict(ok=False,error=dict(code='invalid_argument',message=str(error)[:240],hint='Check IDs, numeric values and timezone-aware times.'))

    def _dispatch(self,role,tool,args):
        if 'plant_id' in args: self._plant(args['plant_id'])
        for dispatch in (self.evidence_dispatch,self.workflow_dispatch):
            response=dispatch(role,tool,args)
            if response is not None:return response
        if tool=='create_incident':
            value=self.create_incident(args,role)
            return value,f"{value['incident_id']}: investigation opened."
        if tool=='get_plant_status':
            result=self._plant_status(); return result,f'Plant output is {result["ac_power_kw"]} kW; {result["open_incidents"]} open incidents.'
        if tool=='list_devices':
            rows=[r for r in self.resources.values() if r['type']!='string' and (not args['type'] or r['type']==args['type'])]
            if args['state']:
                rows=[r for r in rows if (self.data.latest(r['type'],r['device_id']) or {}).get('state')==args['state']]
            return self._page(rows,args),f'Found {len(rows)} matching devices.'
        if tool=='get_device_realtime':
            result=self._realtime(args['device_id']); return result,f'{args["device_id"]} telemetry as of {result["as_of"]}.'
        if tool=='get_inverter_strings':
            self._resource(args['inverter_id'],'inverter')
            rows=[self._realtime(sid) for sid,r in self.resources.items() if r['type']=='string' and r['inverter_id']==args['inverter_id']]
            return dict(items=rows),f'{len(rows)} strings; {sum(r["status"]=="low" for r in rows)} below baseline.'
        if tool=='rank_strings':
            metric=args['metric'] or 'baseline_ratio'
            rows=[self.data.latest('string',sid) for sid,r in self.resources.items() if r['type']=='string']
            rows=[r for r in rows if r and r.get(metric) is not None]
            rows.sort(key=lambda r:r[metric],reverse=args['order']=='desc')
            return self._page(rows,args),f'Ranked {len(rows)} strings by {metric}.'
        if tool=='get_optimizers':
            rows=self._optimizers(args['string_id']); return dict(items=rows),f'{len(rows)} optimizer observations available.'
        if tool=='query_history':
            result=self._history(args); return result,f'{len(result["series"])} observed series; {result["total"]} aggregated points.'
        if tool=='get_energy_report':
            result=self._energy(args); return result,f'{len(result["items"])} energy periods through {iso(self.data.last)}.'
        if tool=='estimate_loss':
            result=self._loss(args); return result,f'Estimated loss {result["loss_kwh"]:.1f} kWh ({result["loss_value"]:.0f} MYR).'
        if tool in {'list_alarms','list_anomalies'}:
            rows=self._objects('alarms' if tool=='list_alarms' else 'anomalies')
            for field in ['status','severity','device_id']:
                if args.get(field): rows=[r for r in rows if r.get(field)==args[field]]
            for field,op in [('start_time',lambda a,b:a>=b),('end_time',lambda a,b:a<=b)]:
                if args.get(field): rows=[r for r in rows if op(timestamp(r.get('raised_at',r.get('started_at'))),timestamp(args[field]))]
            return self._page(rows,args),f'{len(rows)} matching records.'
        if tool=='get_weather_forecast': return self._weather(args),f'Forecast for {args["hours"] or 6} hours; unknown fields are null.'
        if tool=='list_assets':
            rows=[r for r in self._assets() if not args['type'] or r['type']==args['type']]
            return self._page(rows,args),f'{len(rows)} field assets matched.'
        if tool=='get_incident': return self.incident(args['incident_id']),f'Incident {args["incident_id"]} and its evidence.'
        if tool=='update_incident':
            incident=self._object('incidents',args['incident_id'])
            if args.get('status') in {'resolved','closed'} and role!='human':
                require(not any(a['incident_id']==incident['incident_id'] and a['status']=='open' for a in self._objects('anomalies')),
                        'conflict','Detected anomaly has not passed its observed recovery window.','Read fresh comparable telemetry before resolving the incident.')
                self._verify_module_repairs(incident['incident_id'])
            for field,value in args.items():
                if field!='incident_id' and value is not None: incident[field]=value
            incident['updated_at']=iso(self.now())
            if incident['status']=='resolved': incident['resolved_at']=iso(self.now())
            self._save('incidents',incident); self._step(incident['incident_id'],'status',dict(agent=role,status=incident['status']))
            self._event('incident.updated',dict(title=incident['title'],status=incident['status'],assignee=incident['assignee']),incident['incident_id'])
            return self.incident(incident['incident_id']),f'Updated {incident["incident_id"]}: {incident["status"]}.'
        if tool=='log_step':
            self._object('incidents',args['incident_id']); self._step(args['incident_id'],'step',dict(agent=role,step_kind=args['kind'],text=args['text']))
            self._event('incident.step',dict(agent=role,kind=args['kind'],text=args['text']),args['incident_id'])
            return dict(incident_id=args['incident_id'],agent=role,recorded=True),'Recorded one incident step.'
        if tool=='handoff':
            incident=self._object('incidents',args['incident_id']); incident['assignee']=args['to']; self._save('incidents',incident)
            payload=dict(**{'from':role,'to':args['to']},type=args['type'],summary=args['summary'],payload=args['payload'])
            self._step(args['incident_id'],'handoff',payload); self._event('handoff',payload,args['incident_id'])
            return dict(incident_id=args['incident_id'],assignee=args['to']),f'Handed {args["incident_id"]} to {args["to"]}.'
        if tool=='create_task':
            task=self._create_task(role,args); return task,f'{task["task_id"]}: {task["status"]}.'
        if tool=='get_task': return self._object('tasks',args['task_id']),f'Task {args["task_id"]} status and observed result.'
        if tool=='propose_command':
            command=self._propose_command(role,args); return command,f'{command["command_id"]} requires human approval.'
        if tool=='get_command': return self._object('commands',args['command_id']),f'Command {args["command_id"]} status.'
        if tool=='list_approvals':
            rows=[r for r in self._objects('approvals') if r['status']==(args['status'] or 'pending')]
            return self._page(rows,args),f'{len(rows)} {args["status"] or "pending"} approvals.'
        if tool=='decide_approval':
            approval=self._decide(role,args); return approval,f'{approval["approval_id"]}: {approval["status"]}.'
        raise Fault('not_found',f'Unknown tool {tool}.')

    def _verify_module_repairs(self,incident_id):
        work=[r for r in self._objects('isolations') if r.get('incident_id')==incident_id]
        incident_targets=self._object('incidents',incident_id)['targets']
        declared=[t for t in incident_targets if '.M' in t]
        require(not any(r['status'] in {'pending_approval','active'} for r in work),'conflict','Maintenance is still pending or isolated; recovery has not been observed.')
        for record in work:
            repair=record.get('replacement')
            if not repair:continue
            for target in set([repair['module_id'],*declared]):
                try:observed=self._realtime(target)
                except Fault:observed={}
                good=observed.get('comparable') and observed.get('as_of') and timestamp(observed['as_of'])>timestamp(repair['completed_at']) and self.now()-timestamp(observed['as_of'])<=300
                good=good and .9<=(observed.get('peer_ratio') or 0)<=1.1 and observed.get('temp_delta_c') is not None and abs(observed['temp_delta_c'])<3
                require(good,'conflict','Module recovery needs fresh comparable post-repair power and temperature evidence for the original target.')
            if any(record['target']==t or record['target'].startswith(t+'.') for t in incident_targets if '.M' not in t):
                boards=self._optimizers(record['target'])
                known=len(boards)==self._resource(record['target'],'string')['modules'] and all(b.get('comparable') and b.get('peer_ratio') is not None and b.get('temp_delta_c') is not None for b in boards)
                require(known and not any(b['peer_ratio']<.8 and b['temp_delta_c']>10 for b in boards),'conflict','Another module is still abnormal or evidence is incomplete on the investigated string.')
        for record in work:
            repair=record.get('replacement')
            if not repair:continue
            for ticket in self._objects('vendor_tickets'):
                if ticket.get('incident_id')==incident_id and ticket['status']!='closed' and (repair['module_id']==ticket['target'] or repair['module_id'].startswith(ticket['target']+'.')):
                    ticket.update(status='closed',closed_at=iso(self.now()),resolution='Observed post-replacement power and temperature recovery verified.')
                    self._save('vendor_tickets',ticket);self._event('vendor_ticket.closed',ticket,incident_id)

    def incident(self,identity):
        incident=self._object('incidents',identity)
        incident['linked']={kind:[v[field] for v in self._objects(kind) if v.get('incident_id')==identity]
            for kind,field in [('tasks','task_id'),('commands','command_id'),('approvals','approval_id'),('vendor_tickets','ticket_id'),('isolations','isolation_id')]}
        timeline=self.db.read('SELECT ts,payload FROM incident_timeline WHERE incident_id=? ORDER BY id DESC LIMIT 50',(identity,))
        incident['timeline']=[dict(time=iso(r['ts']),**json.loads(r['payload'])) for r in reversed(timeline)]
        incident['metrics']={}
        return incident

    def create_incident(self,args,role='human'):
        require(isinstance(args.get('title'),str) and bool(args['title'].strip()),'invalid_argument','Incident title is required.')
        targets=args.get('targets') or []
        for target in targets: self._resource(target)
        identity=self._id('incidents','INC')
        incident=dict(incident_id=identity,title=args['title'],status='open',trigger=args.get('trigger'),targets=targets,
            assignee=args.get('assignee') or 'pe',hypotheses=[],root_cause=None,est_loss_kwh=None,est_loss_value=None,
            created_at=iso(self.now()),updated_at=iso(self.now()),resolved_at=None)
        self._save('incidents',incident)
        self._step(identity,'status',dict(agent=role,status='open'))
        self._event('incident.created',dict(title=incident['title'],status='open',assignee=incident['assignee']),identity)
        return incident

    def _assets(self):
        configured=self.field_assets()
        if configured is None:configured=(self.scene.config or {}).get('assets')
        rows=copy.deepcopy(configured) if configured is not None else [dict(asset_id='D-01',type='drone',battery=.64),dict(asset_id='D-02',type='drone',battery=.86),
            *[dict(asset_id=f'R-{n:02d}',type='cleaning_robot',battery=.9) for n in range(1,self.source.sim.N+1)],dict(asset_id='CREW-A',type='crew',battery=None)]
        busy={t['asset_id'] for t in self._objects('tasks') if t['status']=='in_progress'}
        for row in rows:
            row['status']='busy' if row['asset_id'] in busy else row.get('status','available')
            row.setdefault('location',None)
            row.setdefault('assigned_rows',[sid for sid,m in self.resources.items() if m['type']=='string' and sid.startswith('INV-'+row['asset_id'][2:]+'.')] if row['type']=='cleaning_robot' else [])
        return rows

    def _weather(self,args):
        hours=args.get('hours') or 6
        rows=[]
        for i in range(hours):
            at=self.now()+i*3600
            if not self.source.data_dir:
                date,index=self.source.sim.index(at)
                weather=self.source.sim.day(date).weather
                rain=weather['rain_mm_h'][index:min(index+60,len(weather['rain_mm_h']))]
                cloud=weather['cloud'][index:min(index+60,len(weather['cloud']))]
                probability=.9 if rain.max()>2 else .35 if cloud.mean()>.6 else .08
                value=dict(time=iso(at),rain_probability=probability,cloud_cover=float(cloud.mean()),irradiance_forecast_w_m2=None,wind_speed_m_s=None)
            else:
                forecast=next((v for v in self.source.forecast if timestamp(v['time'])//3600==at//3600 and (not v.get('issued_at') or timestamp(v['issued_at'])<=self.now())),None)
                value=forecast or dict(time=iso(at),rain_probability=None,cloud_cover=None,irradiance_forecast_w_m2=None,wind_speed_m_s=None)
            rows.append(forecast_public(value))
        return dict(items=rows,as_of=iso(self.now()))

    def _benefit(self,targets,cost):
        day=datetime.fromtimestamp(self.now(),TZ).replace(hour=0,minute=0,second=0,microsecond=0)
        start,end=int((day-timedelta(days=1)).timestamp()),int(day.timestamp())-1
        coverage={target:len({ts for ts,row in self.data.series('string',target,start,end)
                             if row.get('comparable') and row.get('peer_ratio') is not None and row.get('power_kw') is not None})
                  for target in targets}
        tariff=self.source.plant['station'].get('tariff_per_kwh')
        available=bool(targets) and all(n>=24 for n in coverage.values()) and isinstance(tariff,(int,float)) and math.isfinite(tariff) and tariff>0
        estimate=self._loss(dict(targets=targets,start_time=iso(start),end_time=iso(end),method='peer_median')) if available else None
        loss=estimate['loss_value'] if estimate and estimate['actual_kwh']>0 else None
        method='previous_complete_day_loss'
        current_end=None
        current_loss=0
        if available:
            for target in targets:
                recent=self.data.series('string',target,self.now()-1800,min(self.now(),self.data.last))[-6:]
                valid=len(recent)==6 and 0<=self.now()-recent[-1][0]<300 and all(b[0]-a[0]==300 for a,b in zip(recent,recent[1:]))
                valid=valid and all(row.get('comparable') and row.get('baseline_ratio') is not None for ts,row in recent)
                if not valid:break
                severity=max(0,1-median(row['baseline_ratio'] for ts,row in recent))
                historical=self._loss(dict(targets=[target],start_time=iso(start),end_time=iso(end),method='peer_median'))
                current_loss+=historical['expected_kwh']*severity*tariff
            else:
                loss=current_loss
                method='current_deficit_historical_weather'
                current_end=iso(recent[-1][0])
        return dict(cost=cost,loss_per_day=loss,payback_days=cost/loss if loss and loss>0 else None,
            projection_method=method,current_evidence_end=current_end,
            horizon_days=30,projected_30d_benefit=30*loss if loss is not None else None,
            evidence_start=iso(start),evidence_end=iso(end),observed_points=coverage,
            assumptions=['Project the latest six consecutive comparable baseline deficits over prior-day healthy comparable energy when available; otherwise repeat prior-day loss for 30 days.',
                         'Historical observed irradiance is the weather proxy; no future observations are used.',
                         'Assume full removal of the measured recoverable loss and unchanged tariff.',
                         'At least 120 minutes of comparable evidence per target is required.'])

    def _approval(self,kind,subject,role,cost,incident_id,targets):
        identity=self._id('approvals','APR')
        benefit=self._benefit(targets,cost) if kind=='task' else None
        projected=benefit.get('projected_30d_benefit') if benefit else None
        eligible=kind=='task' and cost<=300 and projected is not None and math.isfinite(projected) and projected>=cost
        value=dict(approval_id=identity,subject=dict(kind=kind,id=subject),requested_by=role,
            approver_role='mgr' if eligible else 'human',summary=f'{kind} {subject} requests approval.',
            cost=cost,benefit=benefit,status='pending',decision=None,
            policy=dict(manager_limit=300,minimum_benefit=cost,horizon_days=30,manager_eligible=eligible),
            created_at=iso(self.now()),incident_id=incident_id)
        self._save('approvals',value)
        self._event('approval.requested',dict(approval_id=identity,subject=value['subject'],summary=value['summary'],approver_role=value['approver_role'],decision=None),incident_id)
        return identity

    def _create_task(self,role,args):
        require(args['type']!='crew_visit','not_supported','Crew visits and physical repairs are not implemented in v1.','Record the repair requirement on the incident and escalate to a human.')
        require(self.scene.known,'not_supported','This dataset has no matching field scenario.','Provide scenario.json with field facts before requesting simulated inspections or cleaning.')
        targets=list(dict.fromkeys(args['targets']))
        parents={self._resource(target,'string')['inverter_id'] for target in targets}
        require(len(parents)==1,'invalid_argument','A field task must target one inverter only.')
        if args.get('incident_id'): self._object('incidents',args['incident_id'])
        asset_type='drone' if args['type']=='drone_inspection' else 'cleaning_robot'
        assets=self._assets()
        asset=next((a for a in assets if a['asset_id']==args.get('asset_id')),None) if args.get('asset_id') else next((a for a in assets if a['type']==asset_type and a['status']=='available' and (not a['assigned_rows'] or set(targets)<=set(a['assigned_rows']))),None)
        require(asset is not None,'conflict','No matching field asset is available.')
        require(asset['type']==asset_type,'invalid_argument','Asset type does not match task type.')
        require(not asset['assigned_rows'] or set(targets)<=set(asset['assigned_rows']),'invalid_argument','Robot does not serve all target strings.')
        scheduled=timestamp(args['scheduled_for']) if args.get('scheduled_for') else self.now()
        require(scheduled>=self.now(),'invalid_argument','scheduled_for is in the past.')
        require(asset['status']=='available' or scheduled>self.now(),'conflict','Selected asset is not available.')
        require(asset['battery'] is None or asset['battery']>=.2,'conflict','Selected asset has insufficient battery.')
        identity=self._id('tasks','T')
        cost=50*len(targets) if args['type']=='robot_cleaning' else 0
        task=dict(task_id=identity,type=args['type'],targets=targets,asset_id=asset['asset_id'],incident_id=args.get('incident_id'),reason=args['reason'],
            priority=args.get('priority') or 'medium',scheduled_for=iso(scheduled),est_cost=cost,currency='MYR',
            status='pending_approval' if cost else 'queued',eta=None,started_at=None,completed_at=None,result=None,progress=0,
            created_by=role,created_at=iso(self.now()),approval_id=None)
        self._save('tasks',task)
        if cost:
            task['approval_id']=self._approval('task',identity,role,cost,args.get('incident_id'),targets)
            self._save('tasks',task)
        else:
            self._start_task(task,self.now())
        return self._object('tasks',identity)

    def _start_task(self,task,at):
        if timestamp(task['scheduled_for'])>at: return
        allowed,reason=self.check_drone_start(task,at)
        if not allowed:
            changed=task.get('waiting_reason')!=reason
            task.update(status='queued',waiting_reason=reason)
            self._save('tasks',task)
            if changed:self._event('task.waiting',task,task.get('incident_id'),at)
            return
        task.pop('waiting_reason',None)
        asset=next(a for a in self._assets() if a['asset_id']==task['asset_id'])
        if asset['status']!='available': return
        duration=360 if task['type']=='drone_inspection' else 240+90*len(task['targets'])
        task.update(status='in_progress',started_at=iso(at),eta=iso(at+duration),progress=0)
        self._save('tasks',task)
        self._event('task.started',task,task['incident_id'],at)

    def _propose_command(self,role,args):
        require(args['type']=='inverter_power_limit' and args['targets']==['plant-a'],'not_supported','Only all-plant power limits are supported in v1.')
        if args.get('incident_id'): self._object('incidents',args['incident_id'])
        params=args['params']
        require((params.get('limit_kw') is None)!=(params.get('limit_ratio') is None),'invalid_argument','Specify exactly one of limit_kw or limit_ratio.')
        require(params.get('until') is not None,'invalid_argument','Power limits require an expiry time.')
        until=timestamp(params['until']); require(until>self.now(),'invalid_argument','Power-limit expiry must be in the future.')
        cap=params.get('limit_kw') if params.get('limit_kw') is not None else params['limit_ratio']*self.source.sim.N*self.source.plant['inverter']['rated_kw']
        require(cap<=self.source.sim.N*self.source.plant['inverter']['rated_kw'],'invalid_argument','Power limit exceeds rated AC capacity.')
        identity=self._id('commands','CMD')
        command=dict(command_id=identity,type=args['type'],targets=args['targets'],params=dict(limit_kw=cap,until=iso(until)),
            reason=args['reason'],incident_id=args.get('incident_id'),expected_effect=args.get('expected_effect'),status='pending_approval',verification=None,
            created_by=role,created_at=iso(self.now()),approval_id=None)
        self._save('commands',command)
        command['approval_id']=self._approval('command',identity,role,0,args.get('incident_id'),args['targets'])
        self._save('commands',command)
        return command

    def _decide(self,role,args):
        approval=self._object('approvals',args['approval_id'])
        require(role==approval['approver_role'] or role=='human','not_allowed','This approval requires '+approval['approver_role']+'.')
        if approval['status']!='pending':
            require(approval['decision'] is not None and approval['decision']['decision']==args['decision'],'conflict','Approval has already been decided or expired.')
            return approval
        kind=approval['subject']['kind']; table='tasks' if kind=='task' else 'commands'
        if role=='mgr' and args['decision']=='approve':
            projected=(approval.get('benefit') or {}).get('projected_30d_benefit')
            require(kind=='task' and approval['cost']<=300 and isinstance(projected,(int,float)) and math.isfinite(projected) and projected>=approval['cost'],
                'not_allowed','Manager approval requires cost <= RM300 and documented 30-day benefit >= cost; request human approval.')
        subject=self._object(table,approval['subject']['id'])
        if kind=='command' and args['decision']=='approve':
            require(timestamp(subject['params']['until'])>self.now(),'conflict','Command expiry has already passed.')
        approval.update(status='approved' if args['decision']=='approve' else 'rejected',decision=dict(by=role,decision=args['decision'],comment=args.get('comment'),decided_at=iso(self.now())))
        self._save('approvals',approval)
        self._event('approval.decided',dict(approval_id=approval['approval_id'],subject=approval['subject'],summary=approval['summary'],decision=approval['decision']),approval['incident_id'])
        if kind=='task':
            subject['status']='queued' if args['decision']=='approve' else 'cancelled'
            self._save(table,subject)
            if args['decision']=='approve': self._start_task(subject,self.now())
        elif args['decision']=='approve':
            self.scene.apply_limit(subject['params']['limit_kw'],timestamp(subject['params']['until']),self.now(),subject['command_id'])
            self.db.set_meta('actions',self.scene.actions)
            subject.update(status='applied',applied_at=iso(self.now()))
            self._save(table,subject)
            self._event('command.applied',subject,subject['incident_id'])
        else:
            subject['status']='rejected'; self._save(table,subject)
        return approval

    def _progress(self,at):
        self.workflow_progress(at)
        for command in self._objects('commands'):
            if command['status']=='applied' and timestamp(command['params']['until'])<=at:
                command.update(status='failed',verification=dict(checked_at=iso(at),ok=False,observed=None,reason='Control expired before complete fresh telemetry verified it.'))
                self._save('commands',command); self._event('command.failed',command,command['incident_id'],at)
        for approval in self._objects('approvals'):
            if approval['status']=='pending' and timestamp(approval['created_at'])+7200<=at:
                approval['status']='expired'; self._save('approvals',approval)
                table='tasks' if approval['subject']['kind']=='task' else 'commands'
                subject=self._object(table,approval['subject']['id'])
                subject['status']='cancelled' if table=='tasks' else 'failed'
                self._save(table,subject)
                self._event('approval.decided',dict(approval_id=approval['approval_id'],subject=approval['subject'],summary=approval['summary'],decision='expired'),approval['incident_id'],at)
        for task in self._objects('tasks'):
            if task['status']=='in_progress' and timestamp(task['eta'])<=at:
                completed=timestamp(task['eta'])
                if task['type']=='robot_cleaning':
                    self.scene.apply_clean(task['targets'],completed,task['task_id'])
                    self.db.set_meta('actions',self.scene.actions)
                    result=dict(cleaned=True,strings=task['targets'])
                else:
                    result=self.scene.inspection(task['targets'],timestamp(task['started_at']))
                task.update(status='completed' if result is not None else 'failed',completed_at=iso(completed),result=result,progress=1)
                self._save('tasks',task)
                self._event('task.completed' if result is not None else 'task.failed',task,task['incident_id'],completed)
                if task['incident_id']: self._step(task['incident_id'],'link',dict(task_id=task['task_id'],status=task['status']),completed)
            elif task['status']=='in_progress':
                task['progress']=min(1,(at-timestamp(task['started_at']))/(timestamp(task['eta'])-timestamp(task['started_at'])))
                self._save('tasks',task)
            elif task['status']=='queued': self._start_task(task,at)

    def _detect(self,at):
        rows=[dict(string_id=r['id'],ts=r['ts'],baseline_ratio=r['baseline_ratio'],comparable=bool(r['comparable'])) for r in self.db.read(
            'SELECT id,ts,baseline_ratio,comparable FROM string_5m WHERE ts BETWEEN ? AND ?',(at-1500,at))]
        grouped=defaultdict(list)
        for hit in evaluate(rows): grouped[hit['targets'][0].split('.')[0]].append(hit)
        for inverter,hits in grouped.items():
            targets=[h['targets'][0] for h in hits]
            open_records=[a for a in self._objects('anomalies') if a['status']=='open']
            covered={t for a in open_records for t in a['targets']}
            targets=[t for t in targets if t not in covered]
            if not targets: continue
            record=next((a for a in open_records if a['targets'][0].startswith(inverter+'.') and at-timestamp(a.get('detected_at',self._object('incidents',a['incident_id'])['created_at']))<=1800),None)
            if record:
                record['targets']=sorted(set(record['targets']+targets)); self._save('anomalies',record)
                incident=self._object('incidents',record['incident_id']); incident['targets']=record['targets']; self._save('incidents',incident)
                continue
            anomaly_id=self._id('anomalies','ANO')
            incident=self.create_incident(dict(title=f'{inverter} strings below baseline',targets=targets,trigger=dict(kind='anomaly',id=anomaly_id)))
            anomaly=dict(anomaly_id=anomaly_id,rule='string_below_baseline',targets=targets,started_at=iso(min(h['started_at'] for h in hits)),
                detected_at=iso(at),ended_at=None,metric='baseline_ratio',value=min(h['value'] for h in hits),threshold=.85,status='open',incident_id=incident['incident_id'])
            self._save('anomalies',anomaly); self._event('anomaly.detected',anomaly,incident['incident_id'],at)
        recovered={h['targets'][0] for h in evaluate(rows,recovery=True)}
        relapsed={h['targets'][0] for h in evaluate(rows)}
        for anomaly in self._objects('anomalies'):
            if anomaly['status']!='open':continue
            confirmed=(set(anomaly.get('recovered_targets',[]))|recovered)-relapsed
            confirmed=sorted(set(anomaly['targets'])&confirmed)
            remaining=sorted(set(anomaly['targets'])-set(confirmed))
            if confirmed!=anomaly.get('recovered_targets',[]):
                anomaly.update(recovered_targets=confirmed,remaining_targets=remaining,recovery_evidence_at=iso(at))
                self._save('anomalies',anomaly)
                self._event('anomaly.recovery_progress',dict(anomaly_id=anomaly['anomaly_id'],recovered_targets=confirmed,
                    remaining_targets=remaining,evidence_at=iso(at)),anomaly['incident_id'],at)
            if not remaining:
                anomaly.update(status='closed',ended_at=iso(at)); self._save('anomalies',anomaly)
                self._step(anomaly['incident_id'],'status',dict(agent='platform',anomaly_id=anomaly['anomaly_id'],status='recovered'),at)
                self._event('incident.updated',dict(status='recovery_observed',anomaly_id=anomaly['anomaly_id']),anomaly['incident_id'],at)

    def _review_optimizers(self,at):
        require(at<=self.now(),'invalid_argument','Optimizer review cannot use future observations.')
        if self.db.get_meta('optimizer_review_at',0)>=at:return
        day=datetime.fromtimestamp(at,TZ).replace(hour=0,minute=0,second=0,microsecond=0)
        evidence=optimizer_review.source_day(self.source,int(day.timestamp()),at)
        history=self.db.get_meta('optimizer_review_history',{})
        findings=[]
        for identity in sorted(set(history)|set(evidence)):
            observed=evidence.get(identity,dict(comparable=False,hit=False,coverage_minutes=0,joint_coverage_minutes=0,
                median_power_ratio=None,median_temperature_delta_c=None))
            rows=history.setdefault(identity,[])
            rows.append(dict(day=day.date().isoformat(),**observed))
            count=optimizer_review.consecutive_findings(rows)
            if observed['hit'] and count>=2 and not self.scene.is_module_replaced(identity,at):
                findings.append(dict(device_id=identity,consecutive_comparable_days=count,**observed))
        self.db.set_meta('optimizer_review_history',history)
        self.db.set_meta('optimizer_review_at',at)
        self._event('optimizer.daily_review',dict(day=day.date().isoformat(),evidence_at=iso(at),
            reviewed_devices=len(evidence),findings=findings,
            rule='At least 120 minutes joint power ratio <0.8 and temperature delta >10 C at irradiance >=500; two comparable days.'),at=at)

    def _sync_alarms(self,at,initial=False):
        def raised_time(a):
            return int(a['raiseTime']/1000) if a.get('raiseTime') else timestamp(a['raised_at'])
        def cleared_time(a):
            return int(a['clearTime']/1000) if a.get('clearTime') else timestamp(a['cleared_at']) if a.get('cleared_at') else None
        if self.source.data_dir:
            active=[a for a in self.source.alarms if raised_time(a)<=at]
        else:
            active=fs.alarms_at(self.source.sim,at)
        keys=set()
        for raw in active:
            source_id=raw.get('alarmId',raw.get('alarm_id'))
            raised=raised_time(raw)
            clear=cleared_time(raw)
            is_active=clear is None or clear>at
            device=raw.get('devName',raw.get('device_id'))
            key=hashlib.sha256(f'{source_id}:{device}:{raised}'.encode()).hexdigest()[:12]
            identity='ALM-'+key
            if is_active: keys.add(identity)
            current=next((a for a in self._objects('alarms') if a['alarm_id']==identity),None)
            value=dict(alarm_id=identity,source_alarm_id=source_id,code=source_id,name=raw.get('alarmName',raw.get('name')),
                severity={1:'critical',2:'major',3:'minor',4:'warning'}.get(raw.get('lev'),raw.get('severity','warning')),
                device_id=device,device_type='inverter',raised_at=iso(raised),cleared_at=None if is_active else iso(clear),status='active' if is_active else 'cleared',
                cause=raw.get('alarmCause',raw.get('cause')),repair_suggestion=raw.get('repairSuggestion',raw.get('repair_suggestion')),
                incident_id=current.get('incident_id') if current else None)
            if not current or current['status']!=value['status']:
                if not initial and is_active and value['severity'] in {'major','critical'}:
                    recent=next((i for i in self._objects('incidents') if i['status'] not in {'resolved','closed'} and at-timestamp(i['created_at'])<=1800
                        and any(t==device or t.startswith(device+'.') for t in i['targets'])),None)
                    incident=recent or self.create_incident(dict(title=value['name'],targets=[device],trigger=dict(kind='alarm',id=identity)))
                    value['incident_id']=incident['incident_id']
                self._save('alarms',value)
                if not initial: self._event('alarm.raised' if is_active else 'alarm.cleared',value,value['incident_id'],at)
        for alarm in self._objects('alarms'):
            if alarm['status']=='active' and alarm['alarm_id'] not in keys:
                alarm.update(status='cleared',cleared_at=iso(at)); self._save('alarms',alarm)
                if not initial: self._event('alarm.cleared',alarm,alarm['incident_id'],at)

    def advance_to(self,target):
        with self.lock:
            target=min(int(target),self.source.end)
            require(target>=self.position,'conflict','Backward time requires a reset.')
            if target>self.clock.now(): self.clock.set(at=target)
            cursor=self.position
            try:
                while cursor<target:
                    candidates=[target,*self.workflow_next_times(cursor,target)]
                    if self.data.last+300<=target: candidates.append(self.data.last+300)
                    for task in self._objects('tasks'):
                        key='eta' if task['status']=='in_progress' else 'scheduled_for' if task['status']=='queued' else None
                        if key and cursor<timestamp(task[key])<=target: candidates.append(timestamp(task[key]))
                    for approval in self._objects('approvals'):
                        deadline=timestamp(approval['created_at'])+7200
                        if approval['status']=='pending' and cursor<deadline<=target: candidates.append(deadline)
                    for command in self._objects('commands'):
                        deadline=timestamp(command['params']['until'])
                        if command['status']=='applied' and cursor<deadline<=target: candidates.append(deadline)
                    point=min(candidates); self._at=point
                    with self.db.transaction():
                        self._progress(point)
                        if point%300==0 and point>self.data.last:
                            before=self.data.previous['string']
                            self.data.publish(point,_transaction_open=True)
                            self._detect(point); self._sync_alarms(point)
                            for sid,value in self.data.previous['string'].items():
                                if before.get(sid,{}).get('status')!=value['status']:
                                    self._event('string.status_changed',dict(string_id=sid,**{'from':before.get(sid,{}).get('status'),'to':value['status']},baseline_ratio=value['baseline_ratio']),at=point)
                            plant_kw=sum(r['ac_power_kw'] or 0 for r in self.data.previous['inverter'].values())
                            self._event('telemetry.tick',dict(plant_ac_kw=plant_kw,irradiance_w_m2=(self.data.previous['emi'].get('EMI-01') or {}).get('irradiance_w_m2'),speed=self.clock.speed),at=point)
                            for command in self._objects('commands'):
                                if command['status']=='applied' and point>timestamp(command['applied_at']):
                                    observed=list(self.data.previous['inverter'].values())
                                    if len(observed)!=self.source.sim.N or not all(r['online'] and r['ac_power_kw'] is not None for r in observed):
                                        continue
                                    ok=plant_kw<=command['params']['limit_kw']*1.02
                                    command.update(status='verified' if ok else 'failed',verification=dict(checked_at=iso(point),ok=ok,observed=dict(ac_power_kw=plant_kw)))
                                    self._save('commands',command); self._event('command.verified' if ok else 'command.failed',command,command['incident_id'],point)
                        if cursor//3600<point//3600: self._event('routine.hourly',dict(agent='pe'),at=point)
                        moment=datetime.fromtimestamp(point,TZ)
                        daily=int(moment.replace(hour=18,minute=0,second=0,microsecond=0).timestamp())
                        weekly=int(moment.replace(hour=9,minute=0,second=0,microsecond=0).timestamp())
                        if cursor<daily<=point:
                            self._review_optimizers(daily)
                            self._event('routine.daily',dict(agent='mgr'),at=daily)
                        if moment.weekday()==0 and cursor<weekly<=point: self._event('routine.weekly',dict(agent='mgr'),at=weekly)
                        for incident in self._objects('incidents'):
                            if incident['status'] not in {'resolved','closed'} and point-timestamp(incident['updated_at'])>=1800 and point-timestamp(incident.get('last_stale_at',incident['updated_at']))>=1800:
                                incident['last_stale_at']=iso(point); self._save('incidents',incident)
                                self._event('incident.stale',dict(agent='mgr',title=incident['title']),incident['incident_id'],point)
                        self.db.set_meta('sim_now',point)
                    cursor=point
                self.position=target
                if target>=self.source.end: self.clock.set(paused=True)
            except Exception:
                # A rolled-back tick must not leave an uncommitted scene or telemetry in memory.
                self.clock.set(paused=True)
                self.position=self.db.get_meta('sim_now',self.position)
                self.scene=Scene(self.source.scene_config,self.db.get_meta('actions',[]))
                self.data=DataEngine(self.db,self.source,self.scene)
                raise
            finally:
                self._at=None

    def close(self):
        try:self.db.close()
        finally:self.lease.close()
