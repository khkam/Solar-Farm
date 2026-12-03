"""Full stored-row audit, plus effective branch continuity. Never mutates input."""
import argparse
import json
import sqlite3
from pathlib import Path

KEYS = {'inverter_5min':('ts','dev'), 'optimizer_5min':('ts','opt_id'),
        **{t:('ts','dev') for t in ('emi_5min','meter_5min','ess_5min','acd_5min')},
        'weather_obs':('ts',), 'weather_forecast':('issued_at','valid_at')}


def audit(directory):
    directory = Path(directory)
    c = sqlite3.connect((directory/'vsf_data.db').resolve().as_uri()+'?mode=ro',uri=True)
    checks = []
    def check(name, failures, detail=None):
        checks.append(dict(name=name,passed=not failures,failures=int(failures),detail=detail))
    def count(sql):
        return c.execute(sql).fetchone()[0]
    check('SQLite integrity', c.execute('PRAGMA integrity_check').fetchone()[0] != 'ok')
    counts = {}
    for table, keys in KEYS.items():
        counts[table] = count(f'SELECT count(*) FROM {table}')
        cols = ','.join((*keys,'branch'))
        check(table+' unique logical keys',count(f'SELECT count(*) FROM (SELECT {cols} FROM {table} GROUP BY {cols} HAVING count(*)<>1)'))
        time = keys[0]
        check(table+' timestamps and range',count(f"SELECT count(*) FROM {table} WHERE length({time})<>25 OR substr({time},20)<>'+08:00' OR {time}<'2026-09-01' OR {time}>='2026-12-08' OR cast(substr({time},15,2) as int)%5<>0"))
        if table != 'weather_forecast':
            check(table+' branch labels',count(f"SELECT count(*) FROM {table} WHERE branch NOT IN ('main','rain','shading','comm')"))
        if table not in ('optimizer_5min','weather_forecast'):
            expected = 28224 * (12 if table=='inverter_5min' else 1)
            check(table+' complete main grid',abs(count(f"SELECT count(*) FROM {table} WHERE branch='main'")-expected))
    check('asset parent references',count('SELECT count(*) FROM assets a LEFT JOIN assets p ON p.asset_id=a.parent WHERE a.parent IS NOT NULL AND p.asset_id IS NULL'))
    check('asset vendor references',count('SELECT count(*) FROM assets a LEFT JOIN vendors v ON v.vendor_id=a.vendor_id WHERE a.vendor_id IS NOT NULL AND v.vendor_id IS NULL'))
    for kind,n in [('inverter',12),('string',216),('module',4752),('optimizer',396)]:
        check(kind+' topology count',abs(count(f"SELECT count(*) FROM assets WHERE type='{kind}'")-n))
    check('unique non-null serials',count('SELECT count(*) FROM (SELECT serial FROM assets WHERE serial IS NOT NULL GROUP BY serial HAVING count(*)>1)'))
    check('asset install/warranty ordering',count('SELECT count(*) FROM assets WHERE warranty_until<install_date'))
    check('physical numeric domains',count('SELECT count(*) FROM inverter_5min WHERE active_power<0 OR active_power>185.001 OR efficiency<0 OR efficiency>100 OR mppt_power<0'))
    check('weather domains',count('SELECT count(*) FROM weather_obs WHERE cloud_pct NOT BETWEEN 0 AND 100 OR humidity_pct NOT BETWEEN 0 AND 100 OR rain_mm<0 OR gust_m_s<0 OR visibility_km<=0'))
    check('forecast domains',count('SELECT count(*) FROM weather_forecast WHERE rain_prob NOT BETWEEN 0 AND 100 OR cloud_pct NOT BETWEEN 0 AND 100 OR rain_mm<0 OR wind<0 OR valid_at<=issued_at'))
    check('forecast hourly lead1..24',count("SELECT count(*) FROM weather_forecast WHERE (strftime('%s',valid_at)-strftime('%s',issued_at)) NOT BETWEEN 3600 AND 86400 OR (strftime('%s',valid_at)-strftime('%s',issued_at))%3600<>0"))
    check('all hourly forecast issues and full24h horizons',abs(count("SELECT count(*) FROM (SELECT issued_at FROM weather_forecast WHERE branch='main' GROUP BY issued_at HAVING count(*)=24)")-2352))
    check('SOC operating bounds',count('SELECT count(*) FROM ess_5min WHERE battery_soc<12 OR battery_soc>98 OR abs(ch_discharge_power)>500000'))
    # Check EVERY main and branch counter delta, including branch->main fallback at midnight.
    for branch in ('main','rain','shading','comm'):
        branch_literal = "'"+branch+"'"
        sql = f'''WITH effective AS (SELECT ts,active_power,active_cap,reverse_active_cap FROM meter_5min x
            WHERE branch={branch_literal} OR (branch='main' AND NOT EXISTS
              (SELECT 1 FROM meter_5min b WHERE b.ts=x.ts AND b.dev=x.dev AND b.branch={branch_literal}))),
          deltas AS (SELECT *,active_cap-lag(active_cap) OVER(ORDER BY ts) AS de,
           reverse_active_cap-lag(reverse_active_cap) OVER(ORDER BY ts) AS di FROM effective)
          SELECT count(*) FROM deltas WHERE de IS NOT NULL AND
           (abs(de-max(active_power,0)/12)>.003 OR abs(di-max(-active_power,0)/12)>.003)'''
        check(branch+' meter cumulative continuity',count(sql))
    # Main optimizer sums are synchronized to the same measured string/DC timestamp.
    check('optimizer physical conversion',count('SELECT count(*) FROM optimizer_5min WHERE abs(output_power-input_voltage*input_current*.99)>.15 OR output_power<0 OR input_current<0 OR input_voltage<=0'))
    check('optimizer topology membership',count("SELECT count(*) FROM optimizer_5min o LEFT JOIN assets a ON a.asset_id=o.opt_id WHERE a.asset_id IS NULL OR module NOT BETWEEN 1 AND 22 OR opt_id<>('OPT-12-'||substr(string,3)||'-'||printf('%02d',module))"))
    for table in ('hist_tasks','hist_tickets','hist_approvals'):
        check(table+' incident references',count(f'SELECT count(*) FROM {table} h LEFT JOIN hist_incidents i USING(incident_id) WHERE i.incident_id IS NULL'))
    check('history completed ordering',count('SELECT count(*) FROM hist_tasks WHERE done_at<created_at'))
    check('historical sources closed',count("SELECT count(*) FROM hist_incidents WHERE source<>'historical' OR status<>'closed' OR closed_at<opened_at"))
    check('alarm initial text has no future clearing outcome',count("SELECT count(*) FROM alarms WHERE cause LIKE '%self-cleared%'"))
    # A public view evaluated earlier must not reveal final outcomes.
    views = dict(c.execute("SELECT name,sql FROM sqlite_master WHERE type='view'"))
    check('history views mask future completion',sum('CASE' not in views.get('v_'+t,'').upper() for t in ('hist_incidents','hist_tasks','hist_tickets')))
    for inv, start, end in [('INV-03','2026-11-08T10:05','2026-11-08T10:45')]:
        columns=[r[1] for r in c.execute('PRAGMA table_info(inverter_5min)') if r[1] not in ('ts','dev','branch')]
        pred=' OR '.join(k+' IS NOT NULL' for k in columns)
        check('communications NULL every measurement',count(f"SELECT count(*) FROM inverter_5min WHERE dev='{inv}' AND ts>='{start}' AND ts<'{end}' AND ({pred})"))
    check('both drones thermal and rgb',count("SELECT count(*) FROM field_assets WHERE type='drone' AND (capabilities NOT LIKE '%thermal%' OR capabilities NOT LIKE '%rgb%')"))
    c.close()
    truth=sqlite3.connect((directory/'vsf_truth.db').resolve().as_uri()+'?mode=ro',uri=True)
    check('truth integrity',truth.execute('PRAGMA integrity_check').fetchone()[0]!='ok')
    check('no prefabricated interventions',truth.execute('SELECT count(*) FROM interventions').fetchone()[0])
    truth.close()
    return dict(ok=all(r['passed'] for r in checks),table_rows=counts,checks=checks)


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('directory',type=Path)
    parser.add_argument('--report',type=Path)
    args=parser.parse_args()
    result=audit(args.directory)
    if args.report:args.report.write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
    for r in result['checks']:
        print(('PASS' if r['passed'] else 'FAIL')+' '+r['name']+': '+str(r['failures']),flush=True)
    raise SystemExit(0 if result['ok'] else 1)
