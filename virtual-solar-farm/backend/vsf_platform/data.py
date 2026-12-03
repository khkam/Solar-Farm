"""Immutable source data, bounded publication and normalized effective observations."""
import csv
import gzip
import hashlib
import json
import math
import sqlite3
import sys
from collections import defaultdict
from contextlib import closing, nullcontext
from datetime import datetime
from pathlib import Path
from statistics import median

from .clock import TZ, iso, timestamp
from .config import ROOT
from .scenario import Scene
from .baseline import historical_baselines

MOCK = ROOT / 'mock-northbound'
if str(MOCK) not in sys.path:
    sys.path.insert(0,str(MOCK))
from vsf_sim.engine import Simulator
from vsf_sim import fusionsolar as fs

TABLES = {'inverter':'inverter_5m','string':'string_5m','emi':'emi_5m','meter':'meter_5m',
          'ess':'ess_5m','ac_distribution':'acd_5m','optimizer':'optimizer_5m'}
TYPE_IDS = {'inverter':1,'emi':10,'meter':17,'ess':41,'optimizer':46,'ac_distribution':60010}
STATES = {40960:'no_irradiance',256:'starting',512:'grid_connected',513:'limited',514:'derating',
          768:'fault',774:'dc_switch_off',45056:'comm_lost'}


def number(value):
    if value is None or value == '' or str(value).lower() in {'nan','null','none'}:
        return None
    try:
        value = float(value)
    except (TypeError,ValueError):
        return None
    return value if math.isfinite(value) else None


def normalize_device(device_id, type_id, raw, ts, *, power_unit='kW'):
    def n(public, source=None, scale=1):
        if public in raw:
            return number(raw[public])
        value = number(raw.get(source or public))
        return None if value is None else value*scale
    state = int(number(raw.get('inverter_state',raw.get('state_code'))) or 40960)
    online = state != 45056 if type_id==1 else any(number(v) is not None for v in raw.values() if not isinstance(v,(dict,list)))
    if 'online' in raw:
        online=online and (raw['online'] is True or str(raw['online']).lower()=='true')
    def phases(suffix, names):
        return {p:n(p+'_'+suffix) for p in names}
    data = dict(device_id=device_id,as_of=iso(ts),data_age_s=0,online=online)
    if type_id==1:
        mapping = {'ac_power_kw':('active_power',1),'reactive_power_kvar':('reactive_power',1),
                   'dc_power_kw':('mppt_power',1),'efficiency':('efficiency',.01),
                   'internal_temp_c':('temperature',1),'power_factor':('power_factor',1),
                   'grid_frequency_hz':('elec_freq',1),'energy_today_kwh':('day_cap',1),
                   'energy_total_kwh':('total_cap',1),'dc_energy_total_kwh':('mppt_total_cap',1)}
        data.update({key:n(key,source,scale) for key,(source,scale) in mapping.items()})
        # A raw efficiency field is percent; the normalized spelling is the same.
        if 'efficiency' in raw and number(raw['efficiency']) is not None and 'active_power' in raw:
            data['efficiency'] = number(raw['efficiency'])/100
        data.update(state=STATES.get(state,'unknown'),state_code=state,load_ratio=(data['ac_power_kw']/185 if data['ac_power_kw'] is not None else None),
                    grid_voltage_v=raw.get('grid_voltage_v',phases('u',['ab','bc','ca','a','b','c'])),
                    grid_current_a=raw.get('grid_current_a',phases('i',['a','b','c'])),
                    power_limit_kw=None,started_at=iso(number(raw['open_time'])/1000) if number(raw.get('open_time')) else None,
                    stopped_at=iso(number(raw['close_time'])/1000) if number(raw.get('close_time')) else None,
                    mppt=[dict(mppt=i,energy_total_kwh=n(f'mppt_{i}_cap'),strings=[f'{device_id}.PV{2*i-1:02d}',f'{device_id}.PV{2*i:02d}']) for i in range(1,10)])
    elif type_id==10:
        data.update(irradiance_w_m2=n('irradiance_w_m2','radiant_line'),
                    irradiation_today_kwh_m2=n('irradiation_today_kwh_m2','radiant_total',1/3.6),
                    ambient_temp_c=n('ambient_temp_c','temperature'),module_temp_c=n('module_temp_c','pv_temperature'),
                    wind_speed_m_s=n('wind_speed_m_s','wind_speed'),wind_direction_deg=n('wind_direction_deg','wind_direction'))
    elif type_id==17:
        scale=.001 if power_unit=='W' else 1
        data.update(active_power_kw=n('active_power_kw','active_power',scale),active_power_phase_kw=raw.get('active_power_phase_kw',{p:(number(raw.get(f'active_power_{p}'))*scale if number(raw.get(f'active_power_{p}')) is not None else None) for p in ['a','b','c']}),
                    reactive_power_kvar=n('reactive_power_kvar','reactive_power'),power_factor=n('power_factor'),
                    voltage_v=raw.get('voltage_v',phases('u',['ab','bc','ca','a','b','c'])), current_a=raw.get('current_a',phases('i',['a','b','c'])),
                    export_energy_total_kwh=n('export_energy_total_kwh','active_cap'),import_energy_total_kwh=n('import_energy_total_kwh','reverse_active_cap'),
                    export_energy_today_kwh=None,import_energy_today_kwh=None)
    elif type_id==41:
        power=n('power_kw','ch_discharge_power',.001)
        data.update(power_kw=power,mode=None if power is None else ('charging' if power>0 else 'discharging' if power<0 else 'idle'),
                    soc=n('soc','battery_soc',.01),soh=n('soh','battery_soh',.01),capacity_kwh=1000,max_power_kw=500,
                    charge_energy_total_kwh=n('charge_energy_total_kwh','charge_cap'),
                    discharge_energy_total_kwh=n('discharge_energy_total_kwh','discharge_cap'),active_dispatch=None)
    elif type_id==46:
        parts=device_id.split('-')
        sid=f'INV-{parts[1]}.PV{parts[2]}' if device_id.startswith('OPT-') else device_id.rsplit('.M',1)[0]
        position=int(parts[3]) if device_id.startswith('OPT-') else int(device_id.rsplit('.M',1)[1])
        data.update(device_id=f'{sid}.M{position:02d}',string_id=sid,position=position,
                    status={0:'offline',1:'normal',2:'faulty',3:'disconnected'}.get(int(n('optimizer_status') or 0),'offline'),
                    input_voltage_v=n('input_voltage_v','input_voltage'),input_current_a=n('input_current_a','input_current'),
                    output_voltage_v=n('output_voltage_v','output_voltage'),output_current_a=n('output_current_a','output_current'),
                    output_power_w=n('output_power_w','output_power'),temp_c=n('temp_c','temperature'),
                    energy_today_kwh=n('energy_today_kwh','day_cap'),peer_ratio=None)
    elif type_id==60010:
        data.update(voltage_v=n('voltage_v','ac_voltage'),current_a=n('current_a','ac_current'),frequency_hz=n('frequency_hz','ac_frequency'),
                    active_power_kw=n('active_power_kw','active_power'),feeders=[])
    if not online:
        for key,value in list(data.items()):
            if isinstance(value,(float,int)) and not isinstance(value,bool) and key not in {'state_code','data_age_s'}:
                data[key]=None
        for key in ['grid_voltage_v','grid_current_a','voltage_v','current_a','active_power_phase_kw']:
            if isinstance(data.get(key),dict): data[key]={p:None for p in data[key]}
        for mppt in data.get('mppt',[]): mppt['energy_total_kwh']=None
    return data


class HistorySource:
    def __init__(self, data_dir=None, scenario='demo', cache_dir=None):
        self.data_dir=Path(data_dir) if data_dir else None
        is_bundle=self.data_dir is not None and (self.data_dir/'vsf_data.db').exists()
        self.sim=Simulator('demo' if is_bundle else scenario)
        self.plant=self.sim.plant
        self.topology=fs.Topology(self.sim)
        self.scene_config=self.sim.scn if not self.data_dir else None
        self.identity='reference-v1:'+scenario
        self.index=None
        self.forecast=[]
        self.alarms=[]
        self.bundle=None
        if is_bundle:
            from .sqlite_source import SQLiteBundle
            self.bundle=SQLiteBundle(self.data_dir,scenario)
            for attr in ('start','end','identity','scene_config','forecast','alarms','branch','assets'):
                setattr(self,attr,getattr(self.bundle,attr))
            if 'meta' in self.bundle.tables:
                orientation=self.bundle.connection.execute("SELECT value FROM meta WHERE key='array_azimuth_deg'").fetchone()
                if orientation is not None:
                    self.plant['array']['azimuth_deg']=float(orientation[0])
            return
        if self.data_dir:
            config=self.data_dir/'plant.json'
            if config.exists():
                self.sim=Simulator(scenario,plant_path=config)
                self.plant=self.sim.plant
                self.topology=fs.Topology(self.sim)
            scene=self.data_dir/'scenario.json'
            self.scene_config=json.loads(scene.read_text(encoding='utf-8')) if scene.exists() else None
            for filename,attr in [('weather_forecast.json','forecast'),('alarms.json','alarms')]:
                if (self.data_dir/filename).exists():
                    setattr(self,attr,json.loads((self.data_dir/filename).read_text(encoding='utf-8')))
            files=sorted((self.data_dir/'history').glob('*_5min.csv*'))
            if not files:
                raise ValueError('Expected history/*_5min.csv or .csv.gz')
            fingerprint=hashlib.sha256('|'.join(f'{f.resolve()}:{f.stat().st_size}:{f.stat().st_mtime_ns}' for f in files).encode()).hexdigest()[:16]
            sidecars=[self.data_dir/name for name in ['plant.json','scenario.json','weather_forecast.json','alarms.json']]
            self.identity=hashlib.sha256((fingerprint+''.join(p.read_text(encoding='utf-8') for p in sidecars if p.exists())).encode()).hexdigest()
            cache=Path(cache_dir or 'var/source-cache')
            cache.mkdir(parents=True,exist_ok=True)
            path=cache/f'{self.identity[:16]}.sqlite'
            self.index=sqlite3.connect(path,check_same_thread=False)
            self.index.execute('CREATE TABLE IF NOT EXISTS raw(kind TEXT,id TEXT,ts INTEGER,payload TEXT,PRIMARY KEY(kind,id,ts))')
            self.index.execute('CREATE INDEX IF NOT EXISTS raw_ts ON raw(ts,kind)')
            self.index.executescript('''CREATE TRIGGER IF NOT EXISTS reject_conflicting_duplicate BEFORE UPDATE ON raw
                WHEN OLD.payload<>NEW.payload BEGIN SELECT RAISE(ABORT,'Conflicting duplicate observation'); END;''')
            complete=self.index.execute('PRAGMA user_version').fetchone()[0]
            if not complete:
                known={(next(k for k,v in TYPE_IDS.items() if v==d['devTypeId']),d['devName']) for d in self.topology.dev_list()}
                known|={('optimizer',f'INV-{name.split("-")[1]}.PV{name.split("-")[2]}.M{name.split("-")[3]}') for kind,name in list(known) if kind=='optimizer'}
                for file in files:
                    kind=file.name.split('_5min')[0]
                    if kind not in TYPE_IDS:
                        self.index.close(); self.index=None
                        raise ValueError(f'Unsupported telemetry filename: {file.name}')
                    opener=gzip.open if file.suffix=='.gz' else open
                    batch=[]
                    with opener(file,'rt',encoding='utf-8-sig',newline='') as stream:
                        for raw in csv.DictReader(stream):
                            name=raw.get('devName') or raw.get('device_id') or raw.get('string_id')
                            if not name:
                                raise ValueError(f'{file.name}: device_id/devName is required')
                            if (kind,name) not in known:
                                self.index.close(); self.index=None
                                raise ValueError(f'{file.name}: {name} is not in plant topology')
                            if raw.get('collectTime'):
                                value=float(raw['collectTime'])/1000
                            else:
                                parsed=datetime.fromisoformat(raw.get('as_of') or raw.get('localTime',''))
                                if parsed.tzinfo is None:
                                    if raw.get('as_of'): raise ValueError('as_of must include a timezone')
                                    parsed=parsed.replace(tzinfo=TZ)
                                value=parsed.timestamp()
                            if not math.isfinite(value) or value%300!=0:
                                self.index.close(); self.index=None
                                raise ValueError(f'{file.name}: sample times must align to five-minute boundaries')
                            ts=int(value)
                            batch.append((kind,name,ts,json.dumps(raw,sort_keys=True)))
                            if len(batch)>=5000:
                                self._insert_raw(batch); batch=[]
                        self._insert_raw(batch)
                self.index.execute('PRAGMA user_version=1')
                self.index.commit()
            self.start,self.end=self.index.execute('SELECT min(ts),max(ts) FROM raw WHERE kind="inverter"').fetchone()
            if self.start is None:
                raise ValueError('No inverter observations supplied')
        else:
            self.start=self.sim.midnight(self.sim.epoch)
            # Reference data extends through the action-verification window, not only 10:30.
            self.end=timestamp('2026-11-30T23:55:00+08:00')

    def _insert_raw(self,batch):
        try:
            self.index.executemany('INSERT INTO raw VALUES(?,?,?,?) ON CONFLICT(kind,id,ts) DO UPDATE SET payload=excluded.payload',batch)
        except sqlite3.IntegrityError as error:
            self.index.close(); self.index=None
            raise ValueError('Conflicting duplicate device/time observations in input history') from error

    def snapshot(self, ts, *, optimizers=False):
        if ts<self.start or ts>self.end:
            return {}
        if self.bundle:
            return self.bundle.snapshot(ts,optimizers)
        if self.index:
            clause='' if optimizers else ' AND kind != "optimizer"'
            return {name:(TYPE_IDS[kind],json.loads(raw)) for kind,name,raw in self.index.execute('SELECT kind,id,payload FROM raw WHERE ts=?'+clause,(ts,))}
        return {d['devName']:(d['devTypeId'],fs.device_items(self.sim,self.topology,d,ts)) for d in self.topology.devices
                if optimizers or d['devTypeId']!=46}

    def optimizer_snapshot(self, ts, string_id=None):
        if self.bundle:
            result={name:row for name,(tid,row) in self.bundle.snapshot(ts,True).items() if tid==46}
            prefix=string_id.replace('INV-','OPT-').replace('.PV','-')+'-' if string_id else ''
            return {name:row for name,row in result.items() if name.startswith(prefix)}
        if self.index:
            rows=self.index.execute('SELECT id,payload FROM raw WHERE kind="optimizer" AND ts=?',(ts,))
            result={name:json.loads(raw) for name,raw in rows}
        else:
            prefix=string_id.replace('INV-','OPT-').replace('.PV','-')+'-' if string_id else 'OPT-'
            result={d['devName']:fs.device_items(self.sim,self.topology,d,ts) for d in self.topology.devices if d['devTypeId']==46 and d['devName'].startswith(prefix)}
        return result

    def known_exclusions(self,ts):
        return self.bundle.known_exclusions(ts) if self.bundle else set()

    def weather_at(self,ts):
        return self.bundle.weather_at(ts) if self.bundle else []

    def history_at(self,ts):
        return self.bundle.history_at(ts) if self.bundle else {}

    def close(self):
        if self.bundle:
            self.bundle.close()
        if self.index:
            self.index.close()


class DataEngine:
    def __init__(self, store, source, scene=None):
        self.db,self.source=store,source
        self.scene=scene or Scene(source.scene_config)
        self.last=store.get_meta('last_ts',None)
        self.baselines={}
        self.baseline_day=None
        store.write('CREATE TABLE IF NOT EXISTS baseline_daily(id TEXT,day INTEGER,ratio REAL,n INTEGER,PRIMARY KEY(id,day))')
        self.baseline_cached_until=store.get_meta('baseline_cached_until',None)
        self.previous={kind:{} for kind in TABLES}
        for kind,table in TABLES.items():
            extra=',peer_ratio REAL,baseline_ratio REAL,comparable INTEGER,current_a REAL,voltage_v REAL' if kind=='string' else ''
            store.write(f'CREATE TABLE IF NOT EXISTS {table}(id TEXT,ts INTEGER,payload TEXT{extra},PRIMARY KEY(id,ts))')
            store.write(f'CREATE INDEX IF NOT EXISTS {table}_ts ON {table}(ts)')
            if self.last is not None:
                self.previous[kind]={r['id']:json.loads(r['payload']) for r in store.read(f'SELECT id,payload FROM {table} WHERE ts=?',(self.last,))}
        self.gains=store.get_meta('energy_gains',{})
        store.write('CREATE TABLE IF NOT EXISTS effect_energy(id TEXT,ts INTEGER,gain REAL,PRIMARY KEY(id,ts))')

    def _effective_inverter(self,name,row,item,at,interval_mean=False):
        voltage={i:number(item.get(f'pv{i}_u')) if row['online'] else None for i in range(1,self.source.sim.SPI+1)}
        original={i:number(item.get(f'pv{i}_i')) if row['online'] else None for i in voltage}
        def factor(i):
            target=f'{name}.PV{i:02d}'
            irradiance=getattr(self,'current_irradiance',None)
            return self.scene.average_factor(target,at-300,at,irradiance) if interval_mean else self.scene.current_factor(target,at,irradiance)
        current={i:(value*factor(i) if value is not None else None) for i,value in original.items()}
        base_power=sum(voltage[i]*value/1000 for i,value in original.items() if value is not None and voltage[i] is not None)
        clean_power=sum(voltage[i]*value/1000 for i,value in current.items() if value is not None and voltage[i] is not None)
        base_dc=row['dc_power_kw']; base_ac=row['ac_power_kw']
        wiring=base_dc/base_power if base_dc and base_power else 1
        dc=None if base_dc is None else base_dc+(clean_power-base_power)*wiring
        ac=None if base_ac is None else base_ac*(dc/base_dc) if base_dc else base_ac
        ceiling=self.source.plant['inverter']['rated_kw']
        cap=self.scene.power_limit(at)
        state=row['state_code']
        if cap is not None:
            ceiling=min(ceiling,cap/self.source.sim.N)
        scale=1
        if ac is not None and ac>ceiling and (cap is not None or clean_power>base_power):
            scale=ceiling/ac; ac=ceiling
            if cap is not None: state=513
        if scale!=1:
            current={i:value*scale if value is not None else None for i,value in current.items()}
            if dc is not None: dc*=scale
        return dict(voltage=voltage,original=original,current=current,dc=dc,ac=ac,state=state,wiring=wiring)

    def _baselines(self,ts):
        local=datetime.fromtimestamp(ts,TZ)
        day=local.replace(hour=0,minute=0,second=0,microsecond=0)
        if self.baseline_day==day.timestamp():
            return
        self.baseline_day=int(day.timestamp())
        # Finalize each complete day once. Raw observations remain available in full.
        start=max(self.baseline_day-14*86400,self.baseline_cached_until or self.baseline_day-14*86400)
        daily=defaultdict(dict)
        for row in self.db.read('SELECT id,ts,peer_ratio FROM string_5m WHERE ts>=? AND ts<? AND comparable=1 AND peer_ratio IS NOT NULL',
                                (start,self.baseline_day)):
            midnight=int(datetime.fromtimestamp(row['ts'],TZ).replace(hour=0,minute=0,second=0,microsecond=0).timestamp())
            daily[row['id'],midnight][row['ts']]=row['peer_ratio']
        batch=[(sid,day,median(samples.values()),len(samples)) for (sid,day),samples in daily.items()]
        if batch:
            # Use Store.write here so direct publish() also commits its daily cache.
            for values in batch:
                self.db.write('INSERT OR REPLACE INTO baseline_daily VALUES(?,?,?,?)',values)
        self.baseline_cached_until=self.baseline_day
        self.db.set_meta('baseline_cached_until',self.baseline_day)
        values=defaultdict(list)
        for row in self.db.read('SELECT id,ratio FROM baseline_daily WHERE day>=? AND day<? AND n>=24',
                                (self.baseline_day-14*86400,self.baseline_day)):
            values[row['id']].append(row['ratio'])
        self.baselines={sid:sorted(samples)[math.ceil(.9*len(samples))-1] for sid,samples in values.items() if len(samples)>=3}

    def publish_until(self,ts):
        end=min(int(ts)//300*300,self.source.end)
        start=self.source.start if self.last is None else self.last+300
        with self.db.transaction():
            for point in range(start,end+1,300):
                self.publish(point,_transaction_open=True)

    def publish(self,ts,_transaction_open=False):
        raw=self.source.snapshot(ts)
        self._baselines(ts)
        normalized={kind:{} for kind in TABLES}
        for name,(tid,item) in raw.items():
            if tid==46:
                continue
            kind=next((k for k,v in TYPE_IDS.items() if v==tid),None)
            if kind:
                normalized[kind][name]=normalize_device(name,tid,item,ts,power_unit=self.source.plant['meter'].get('active_power_unit','kW'))
        self.current_irradiance=next(iter(normalized['emi'].values()),{}).get('irradiance_w_m2')
        effective={name:self._effective_inverter(name,row,raw[name][1],ts,interval_mean=bool(self.source.bundle)) for name,row in normalized['inverter'].items()}
        exclusions=self.source.known_exclusions(ts)
        # Only prior published evidence may remove an abnormal peer; never consult Scene.
        exclusions.update(sid for sid,row in self.previous['string'].items() if row.get('known_abnormal'))
        emi=next(iter(normalized['emi'].values()),{})
        irradiance=emi.get('irradiance_w_m2')
        currents=[]
        for name,row in normalized['inverter'].items():
            if row['online'] and effective[name]['state']==512 and irradiance is not None and irradiance>=300 and name not in exclusions:
                currents.extend(value for i,value in effective[name]['current'].items() if f'{name}.PV{i:02d}' not in exclusions and not self.scene.is_isolated(f'{name}.PV{i:02d}',ts-.001) and not self.scene.is_isolated(f'{name}.PV{i:02d}',ts-300))
        currents=[i for i in currents if i is not None]
        peer=median(currents) if currents else None
        emi=next(iter(normalized['emi'].values()),{})
        irradiance=emi.get('irradiance_w_m2')
        day=iso(ts)[:10]
        previous_ts=self.last if self.last is not None else ts
        elapsed=(ts-previous_ts)/3600
        if self.last is not None and iso(self.last)[:10]!=day:
            self.gains={key:value for key,value in self.gains.items() if key.startswith('total:')}
        delta_energy_ac=0
        effect_gains=[]
        for name,row in normalized['inverter'].items():
            item=raw[name][1]
            instant=effective[name]
            base_ac=row['ac_power_kw']; base_dc=row['dc_power_kw']
            samples=[((b-a)/3600,self._effective_inverter(name,row,item,(a+b)/2)) for a,b in self.scene.intervals(previous_ts,ts)]
            energy_gain=sum((sample['ac']-base_ac)*duration for duration,sample in samples if sample['ac'] is not None and base_ac is not None)
            dc_gain=sum((sample['dc']-base_dc)*duration for duration,sample in samples if sample['dc'] is not None and base_dc is not None)
            row.update(state_code=instant['state'],state=STATES.get(instant['state'],'unknown'))
            strings=[]
            mppt_delta=defaultdict(float)
            for i in range(1,self.source.sim.SPI+1):
                sid=f'{name}.PV{i:02d}'
                previous=self.previous['string'].get(sid,{})
                voltage=instant['voltage'][i]
                base_current=instant['original'][i]
                current=instant['current'][i]
                power=None if current is None or voltage is None else current*voltage/1000
                planned_outage=self.scene.is_isolated(sid,ts-.001) or self.scene.is_isolated(sid,ts-300)
                comparable=row['online'] and row['state_code']==512 and irradiance is not None and irradiance>=300 and not planned_outage
                ratio=current/peer if comparable and current is not None and peer is not None and peer>0 else None
                baseline=self.baselines.get(sid)
                norm=ratio/baseline if ratio is not None and baseline and baseline>0 else None
                eligible=comparable and norm is not None and 10<=datetime.fromtimestamp(ts,TZ).hour<15
                contiguous=previous.get('as_of')==iso(ts-300)
                low_run=(previous.get('low_run',0) if contiguous else 0)+1 if eligible and norm<.85 else 0
                recovery_run=(previous.get('recovery_run',0) if contiguous else 0)+1 if eligible and norm>=.90 else 0
                known_abnormal=(previous.get('known_abnormal',False) or low_run>=6) and recovery_run<6
                reference_eligible=comparable and name not in exclusions and sid not in exclusions and not known_abnormal
                status='planned_outage' if planned_outage else 'no_data' if current is None else 'zero' if comparable and current<.1 else 'low' if norm is not None and norm<.85 else 'normal'
                lost=max(0,peer-current)*voltage/1000/12 if current is not None and peer is not None and voltage is not None and row['state_code']==512 else 0
                prior_loss=previous.get('est_loss_today_kwh',0) if previous.get('as_of','')[:10]==day else 0
                gain=0 if power is None else sum(voltage*(sample['current'][i]-base_current)/1000*duration for duration,sample in samples)
                gain_key=f'{day}:{sid}'
                self.gains[gain_key]=self.gains.get(gain_key,0)+gain
                mppt_delta[(i+1)//2]+=gain*instant['wiring']
                if self.gains[gain_key]!=0:
                    effect_gains.append((sid,ts,self.gains[gain_key]*instant['wiring']))
                string=dict(string_id=sid,inverter_id=name,mppt=(i+1)//2,modules=22,module_wp=580,voltage_v=voltage,current_a=current,power_kw=power,
                            peer_ratio=ratio,baseline_ratio=norm,status=status,low_since=(previous.get('low_since') or iso(ts)) if status=='low' else None,
                            est_loss_today_kwh=prior_loss+lost,optimizer_count=22 if name=='INV-12' else 0,comparable=comparable,
                            reference_eligible=reference_eligible,known_abnormal=known_abnormal,low_run=low_run,recovery_run=recovery_run,
                            as_of=iso(ts),data_age_s=0)
                normalized['string'][sid]=string
                strings.append(string)
            row['dc_power_kw']=instant['dc']
            row['ac_power_kw']=instant['ac']
            cap=self.scene.power_limit(ts)
            if cap is not None and row['ac_power_kw'] is not None:
                row['power_limit_kw']=cap/self.source.sim.N
            delta_energy_ac+=energy_gain
            total_key=f'total:{name}'
            today_key=f'{day}:{name}'
            self.gains[total_key]=self.gains.get(total_key,0)+energy_gain
            self.gains[today_key]=self.gains.get(today_key,0)+energy_gain
            if base_ac and row['grid_current_a']:
                row['grid_current_a']={p:(v*row['ac_power_kw']/base_ac if v is not None else None) for p,v in row['grid_current_a'].items()}
            if row['dc_energy_total_kwh'] is not None:
                dc_key=f'total:dc:{name}'
                self.gains[dc_key]=self.gains.get(dc_key,0)+dc_gain
                row['dc_energy_total_kwh']+=self.gains[dc_key]
            if row['dc_power_kw'] and row['ac_power_kw'] is not None:
                row['efficiency']=row['ac_power_kw']/row['dc_power_kw']
            if row['reactive_power_kvar'] is not None and base_ac:
                row['reactive_power_kvar']*=row['ac_power_kw']/base_ac
            for mppt in row['mppt']:
                key=f'total:mppt:{name}:{mppt["mppt"]}'
                self.gains[key]=self.gains.get(key,0)+mppt_delta[mppt['mppt']]
                if mppt['energy_total_kwh'] is not None:
                    mppt['energy_total_kwh']+=self.gains[key]
            for key,gain_key in [('energy_today_kwh',today_key),('energy_total_kwh',total_key)]:
                if row[key] is not None:
                    row[key]+=self.gains[gain_key]
            row['load_ratio']=None if row['ac_power_kw'] is None else row['ac_power_kw']/self.source.plant['inverter']['rated_kw']
            row['strings_summary']=dict(total=len(strings),normal=sum(s['status']=='normal' for s in strings),low=sum(s['status']=='low' for s in strings),zero=sum(s['status']=='zero' for s in strings))
        delta=sum((r.get('ac_power_kw') or 0)-(number(raw[name][1].get('active_power',raw[name][1].get('ac_power_kw'))) or 0) for name,r in normalized['inverter'].items())
        for name,meter in normalized['meter'].items():
            base=meter['active_power_kw']
            adjusted=base+delta*(1-self.source.plant['meter']['loss_frac']) if base is not None else None
            meter['active_power_kw']=adjusted
            if base is not None:
                meter['active_power_phase_kw']={p:(value+(adjusted-base)/3 if value is not None else None) for p,value in meter['active_power_phase_kw'].items()}
            for direction,field in [('export','export_energy_total_kwh'),('import','import_energy_total_kwh')]:
                sign=1 if direction=='export' else -1
                average=(base+delta_energy_ac*(1-self.source.plant['meter']['loss_frac'])/elapsed) if elapsed and base is not None else base
                energy_delta=(max(0,sign*average)-max(0,sign*base))*elapsed if base is not None else 0
                key=f'total:{name}:{direction}'
                today=f'{day}:{name}:{direction}'
                self.gains[key]=self.gains.get(key,0)+energy_delta
                self.gains[today]=self.gains.get(today,0)+energy_delta
                if meter[field] is not None:
                    meter[field]+=self.gains[key]
                    origin_key=f'origin:{day}:{name}:{direction}'
                    if origin_key not in self.gains:
                        midnight=int(datetime.fromtimestamp(ts,TZ).replace(hour=0,minute=0,second=0,microsecond=0).timestamp())
                        base_start=self.source.snapshot(midnight).get(name)
                        self.gains[origin_key]=number(base_start[1].get('active_cap' if direction=='export' else 'reverse_active_cap')) if base_start else None
                    origin=self.gains[origin_key]
                    meter[f'{direction}_energy_today_kwh']=meter[field]-origin if origin is not None else None
        with (nullcontext() if _transaction_open else self.db.transaction()):
            if effect_gains:
                self.db.writer.submit(self.db.connection.executemany,'INSERT OR REPLACE INTO effect_energy VALUES(?,?,?)',effect_gains).result()
            for kind,rows in normalized.items():
                table=TABLES[kind]
                batch=[]
                for name,row in rows.items():
                    values=(name,ts,json.dumps(row,allow_nan=False))
                    if kind=='string':
                        values+=(row['peer_ratio'] if row['reference_eligible'] else None,row['baseline_ratio'],int(row['comparable']),row['current_a'],row['voltage_v'])
                    batch.append(values)
                if batch:
                    placeholders=','.join('?' for _ in batch[0])
                    self.db.writer.submit(self.db.connection.executemany,f'INSERT OR REPLACE INTO {table} VALUES({placeholders})',batch).result()
            self.db.set_meta('last_ts',ts)
            self.db.set_meta('energy_gains',self.gains)
        self.previous=normalized
        self.last=ts

    def latest(self,kind,resource_id,at=None):
        if kind not in TABLES:
            return None
        at=self.last if at is None else min(at,self.last or at)
        rows=self.db.read(f'SELECT payload FROM {TABLES[kind]} WHERE id=? AND ts<=? ORDER BY ts DESC LIMIT 1',(resource_id,at))
        return json.loads(rows[0]['payload']) if rows else None

    def series(self,kind,resource_id,start,end):
        end=min(end,self.last or end)
        return [(row['ts'],json.loads(row['payload'])) for row in self.db.read(f'SELECT ts,payload FROM {TABLES[kind]} WHERE id=? AND ts BETWEEN ? AND ? ORDER BY ts',(resource_id,start,end))]

    def close(self):
        self.source.close()
