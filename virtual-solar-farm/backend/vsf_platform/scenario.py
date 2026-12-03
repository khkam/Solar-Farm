"""Private physical facts and actions; never registered as agent tools."""
from .clock import timestamp, iso


class Scene:
    def __init__(self, config, actions=()):
        self.known = config is not None
        self.config = config or {}
        self.faults = []
        self.actions = list(actions)
        for original in self.config.get('faults', []):
            fault = dict(original)
            inv = fault.get('inverter')
            targets = fault.get('targets')
            if targets is None and inv:
                targets = [f'INV-{inv:02d}.PV{s:02d}' for s in fault.get('strings', [fault.get('string',1)])]
            fault['targets'] = targets or []
            fault['_start'] = timestamp(fault['start'])
            fault['_end'] = timestamp(fault['end']) if fault.get('end') else None
            self.faults.append(fault)

    def apply_clean(self, targets, completed_at, action_id):
        if not any(a['id'] == action_id for a in self.actions):
            self.actions.append(dict(id=action_id,type='clean',targets=list(targets),ts=int(completed_at)))

    def apply_limit(self, cap_kw, until, started_at, action_id):
        if not any(a['id'] == action_id for a in self.actions):
            self.actions.append(dict(id=action_id,type='limit',cap_kw=cap_kw,until=until,ts=started_at))

    def apply_isolation(self, target, at, until, source_id):
        if not any(a['id']==source_id for a in self.actions):
            self.actions.append(dict(id=source_id,type='isolation',targets=[target],ts=int(at),until=int(until)))

    def end_isolation(self, source_id, at):
        for action in self.actions:
            if action['id']==source_id and action['type']=='isolation':
                action['until']=min(action['until'],int(at))

    def is_isolated(self,target,at):
        return any(a['type']=='isolation' and target in a['targets'] and a['ts']<=at<a['until'] for a in self.actions)

    def apply_module_replace(self,module_id,at,source_id):
        if not any(a['id']==source_id for a in self.actions):
            self.actions.append(dict(id=source_id,type='module_replace',targets=[module_id],ts=int(at)))

    def is_module_replaced(self,module_id,at):
        return any(a['type']=='module_replace' and module_id in a['targets'] and a['ts']<=at and
                   any(f['type']=='module_hotspot' and module_id in f.get('module_targets',[]) and self._active(f,a['ts']) for f in self.faults)
                   for a in self.actions)

    def power_limit(self, ts):
        limits = [a['cap_kw'] for a in self.actions if a['type']=='limit' and a['ts'] <= ts < a['until']]
        return min(limits) if limits else None

    def intervals(self, start, end):
        cuts={start,end}
        for action in self.actions:
            for value in [action['ts'],action.get('until')]:
                if value is not None and start<value<end:
                    cuts.add(value)
        cuts=sorted(cuts)
        return list(zip(cuts,cuts[1:]))

    def average_factor(self, target, start, end, irradiance=None):
        if end<=start or not self.actions:
            return 1.0
        return sum(self.current_factor(target,(a+b)/2,irradiance)*(b-a) for a,b in self.intervals(start,end))/(end-start)

    def _active(self, fault, ts):
        return fault['_start'] <= ts and (fault['_end'] is None or ts < fault['_end'])

    def current_factor(self, target, ts, irradiance=None):
        if not self.actions:return 1.0
        if self.is_isolated(target,ts):return 0.0
        factor=1.0
        for fault in self.faults:
            if fault['type']=='module_hotspot' and target in fault['targets'] and self._active(fault,ts) and any(self.is_module_replaced(m,ts) for m in fault.get('module_targets',[])):
                values=fault.get('power_ratio_by_day',{})
                ratio=values.get(iso(ts)[:10],fault.get('power_ratio_after',.65))
                activation=min(1,max(0,(irradiance-100)/300)) if irradiance is not None else 1
                factor/=1-(1-ratio)*activation/22
        cleaned = [a['ts'] for a in self.actions if a['type']=='clean' and target in a['targets'] and a['ts'] <= ts]
        if not cleaned:
            return factor
        latest = max(cleaned)
        for fault in self.faults:
            if fault['type'] != 'soiling' or target not in fault['targets'] or not self._active(fault,ts):
                continue
            if latest < fault['_start']:
                continue
            effect=self.config.get('cleaning_effect',{}).get(target,1.0)
            if fault.get('daily_multiplier'):
                values=fault['daily_multiplier']
                applicable=[day for day in values if day<=iso(ts)[:10]]
                multiplier=values[max(applicable)] if applicable else 1.0
                if multiplier>0:
                    factor *= (multiplier+(1-multiplier)*effect)/multiplier
                continue
            base = min(.7, fault.get('loss_ratio', fault.get('rate_per_day',0)*(ts-fault['_start'])/86400))
            remaining = min(.7, fault.get('rate_per_day',0)*max(0,ts-latest)/86400)
            factor *= (1-base+(base-remaining)*effect)/(1-base)
        return factor

    def inspection(self, targets, at):
        if not self.known:
            return None
        active = [f for f in self.faults if set(f['targets']) & set(targets) and self._active(f,at)]
        for kind, finding in [('string_open','damaged_connector'),('module_hotspot','hotspot'),
                              ('shading','shading'),('soiling','soiling')]:
            for fault in active:
                if fault['type'] != kind:
                    continue
                if kind == 'soiling':
                    clean_times = [max([a['ts'] for a in self.actions if a['type']=='clean' and target in a['targets'] and fault['_start']<=a['ts']<=at],default=None) for target in set(targets)&set(fault['targets'])]
                    effects=[self.config.get('cleaning_effect',{}).get(target,1.0) for target in set(targets)&set(fault['targets'])]
                    if clean_times and all(e>=1 for e in effects) and all(t is not None and fault.get('rate_per_day',0)*(at-t)/86400<.08 for t in clean_times):
                        continue
                return dict(finding=finding, coverage=.79 if kind=='soiling' else None,
                            cracks=kind=='module_hotspot', hotspots=1 if kind=='module_hotspot' else 0,
                            image_url=None)
        return dict(finding='no_anomaly',coverage=0,cracks=False,hotspots=0,image_url=None)
