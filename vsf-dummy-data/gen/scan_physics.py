"""Cross-check every stored branch against energy physics and timed script facts."""
import json
import sqlite3
import sys
from pathlib import Path
import numpy as np
from generate import sun, poa_from, day, D, static_tables


def scan(folder):
    c=sqlite3.connect((Path(folder)/'vsf_data.db').resolve().as_uri()+'?mode=ro',uri=True)
    checks=[]
    def check(name,ok,detail):checks.append(dict(name=name,passed=bool(ok),detail=detail))
    # Every stored inverter record: phase-independent DC and AC conversions.
    cols=','.join(f'pv{i}_u*pv{i}_i' for i in range(1,19)).replace(',', '+')
    dc=c.execute(f'SELECT max(abs(mppt_power-({cols})/1000)/max(mppt_power,30)) FROM inverter_5min WHERE active_power IS NOT NULL').fetchone()[0]
    check('all branches DC from strings',dc<.004,dc)
    ac=c.execute('SELECT max(abs(active_power-mppt_power*efficiency/100)/max(active_power,1)) FROM inverter_5min WHERE active_power>1').fetchone()[0]
    check('all branches inverter efficiency',ac<.001,ac)
    for branch in ('main','rain','shading','comm'):
        def effective(table):
            return f"SELECT * FROM {table} a WHERE branch='{branch}' OR (branch='main' AND NOT EXISTS (SELECT 1 FROM {table} b WHERE b.ts=a.ts AND b.dev=a.dev AND b.branch='{branch}'))"
        balance=c.execute(f'''WITH inv AS ({effective('inverter_5min')}), meter AS ({effective('meter_5min')}),
          p AS (SELECT ts,sum(active_power)*.988 AS ac,count(active_power) AS n FROM inv GROUP BY ts)
          SELECT max(abs(p.ac-m.active_power-e.ch_discharge_power/1000-l.active_power)/max(p.ac,50))
          FROM p JOIN meter m USING(ts) JOIN ess_5min e ON e.ts=p.ts AND e.branch='main'
          JOIN acd_5min l ON l.ts=p.ts AND l.branch='main' WHERE p.n=12''').fetchone()[0]
        check(branch+' effective meter energy balance',balance<.005,balance)
    rows=[]
    for branch in ('main','rain','shading','comm'):
        window='' if branch=='main' else " AND o.ts>='2026-12-05' AND o.ts<'2026-12-06'"
        query=f'''WITH effective AS (SELECT * FROM optimizer_5min o WHERE
          (o.branch='{branch}' OR (o.branch='main' AND NOT EXISTS (SELECT 1 FROM optimizer_5min b
           WHERE b.ts=o.ts AND b.opt_id=o.opt_id AND b.branch='{branch}'))){window})
          SELECT o.ts,o.string,'{branch}',sum(o.output_power),i.mppt_power,
          '''+','.join(f'i.pv{k}_u*i.pv{k}_i' for k in range(1,19))+f'''
          FROM effective o JOIN inverter_5min i ON i.dev='INV-12' AND i.ts=o.ts
          AND i.branch=CASE WHEN EXISTS(SELECT 1 FROM inverter_5min b WHERE b.ts=o.ts AND b.dev='INV-12' AND b.branch='{branch}') THEN '{branch}' ELSE 'main' END
          GROUP BY o.ts,o.string'''
        rows.extend(c.execute(query).fetchall())
    error=max(abs(r[3]-r[5+int(r[1][2:])-1])/max(r[5+int(r[1][2:])-1],1000) for r in rows)
    check('optimizer sum matches physical string (includes telemetry rounding)',error<.006,error)
    total=c.execute("SELECT min(p),max(p),sum(p>=1499) FROM (SELECT ts,sum(active_power)p FROM inverter_5min WHERE branch='main' AND ts>='2026-09-18T11:30' AND ts<'2026-09-18T14:00' GROUP BY ts)").fetchone()
    check('historical curtailment visible',total[1]<=1500.01 and total[2]>0,total)
    # Rain and sensor data for every recorded rainy interval, not a 450W shortcut.
    rain=c.execute("SELECT w.ts,e.radiant_line FROM weather_obs w JOIN emi_5min e ON e.ts=w.ts AND e.branch=w.branch WHERE w.rain_mm>0").fetchall()
    clear={}
    bad=0
    for ts,rad in rain:
        date=ts[:10]
        if date not in clear:
            import datetime as dt
            clear[date]=poa_from(*sun(dt.date.fromisoformat(date)),np.ones(288))
        idx=int(ts[11:13])*12+int(ts[14:16])//5
        bad+=rad>clear[date][idx]*.4+.2
    check('all rainy intervals below40percent clear POA',bad==0,int(bad))
    for date,amount in [('2026-11-22',25),('2026-12-01',1),('2026-12-06',6.5)]:
        value=c.execute("SELECT sum(rain_mm) FROM weather_obs WHERE branch='main' AND substr(ts,1,10)=?",(date,)).fetchone()[0]
        check(date+' scripted rain volume',abs(value-amount)<.2,value)
    # Input assets and historical text must not disagree with the story.
    temp=c.execute("SELECT temperature FROM inverter_5min WHERE branch='main' AND dev='INV-11' AND ts='2026-10-29T14:05:00+08:00'").fetchone()[0]
    check('fan repair cools afterwards',temp<60,temp)
    import generate as g
    from historical_energy import reconcile
    expected=reconcile(c,g,write=False)
    stored=dict(c.execute('SELECT incident_id,loss_kwh FROM hist_incidents'))
    diffs={key:round(stored[key]-value,4) for key,value in expected.items()}
    check('historical losses match seeded counterfactual physical chain',all(abs(v)<.001 for v in diffs.values()),diffs)
    c.close()
    return dict(ok=all(r['passed'] for r in checks),checks=checks)

if __name__=='__main__':
    result=scan(sys.argv[1]);print(json.dumps(result,ensure_ascii=False,indent=2))
    if len(sys.argv)>2:Path(sys.argv[2]).write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
    raise SystemExit(0 if result['ok'] else 1)
