"""Daily optimizer sensor evidence, separate from automatic string anomalies."""
from collections import defaultdict
from statistics import median
from .clock import iso,timestamp
from .data import normalize_device


def summarize_day(samples,interval_seconds):
    if interval_seconds not in (300,900):raise ValueError('Supported observation cadence is 5 or 15 minutes.')
    groups=defaultdict(dict)
    for row in samples:
        if row.get('irradiance_w_m2') is not None and row['irradiance_w_m2']>=500 and row.get('power_ratio') is not None and row.get('temperature_delta_c') is not None:
            groups[row['device_id']][row['ts']]=row
    result={}
    for identity,points in groups.items():
        rows=list(points.values())
        minutes=len(rows)*interval_seconds/60
        joint=sum(r['power_ratio']<.8 and r['temperature_delta_c']>10 for r in rows)*interval_seconds/60
        ratio=median(r['power_ratio'] for r in rows);temperature=median(r['temperature_delta_c'] for r in rows)
        result[identity]=dict(comparable=minutes>=120,coverage_minutes=minutes,joint_coverage_minutes=joint,
            median_power_ratio=ratio,median_temperature_delta_c=temperature,
            hit=minutes>=120 and joint>=120 and ratio<.8 and temperature>10)
    return result


def consecutive_findings(days):
    count=0
    for row in days:
        if row['comparable']:count=count+1 if row['hit'] else 0
    return count


def source_day(source,start,end):
    """Read only bounded observations; branch selection remains in the source adapter."""
    bundle=getattr(source,'bundle',None)
    if bundle is None:return {}
    observations=bundle.rows('optimizer_5min','WHERE ts>=? AND ts<=?',(iso(start),iso(end)))
    irradiance={timestamp(r['ts']):r.get('radiant_line') for r in bundle.rows('emi_5min','WHERE ts>=? AND ts<=?',(iso(start),iso(end)))}
    groups=defaultdict(list)
    for raw in observations:
        at=timestamp(raw['ts'])
        row=normalize_device(raw['opt_id'],46,dict(raw,optimizer_status=1),at)
        if row.get('output_power_w') is not None and row.get('temp_c') is not None:
            groups[at,row['string_id']].append(row)
    times=sorted({at for at,sid in groups})
    intervals=[b-a for a,b in zip(times,times[1:]) if 0<b-a<=900]
    cadence=min(intervals) if intervals else 300
    if cadence not in (300,900):return {}
    samples=[]
    for (at,sid),rows in groups.items():
        # Same-time sibling medians; never use the target's future observations.
        if len(rows)<3:continue
        for row in rows:
            peers=[r for r in rows if r['device_id']!=row['device_id']]
            power=median(r['output_power_w'] for r in peers)
            temperature=median(r['temp_c'] for r in peers)
            samples.append(dict(device_id=row['device_id'],ts=at,power_ratio=row['output_power_w']/power if power>0 else None,
                temperature_delta_c=row['temp_c']-temperature,irradiance_w_m2=irradiance.get(at)))
    return summarize_day(samples,cadence)
