"""Acceptance of interventions against a temporary, isolated copy of demo rows."""
import json
import sqlite3
import tempfile
from pathlib import Path
import numpy as np
from generate import DATA_SCHEMA, views_sql
from overlay import Overlay
from acceptance import first_run


def check_overlay(data_path, truth_path, baseline):
    results = []
    with tempfile.TemporaryDirectory() as directory:
        data, truth = Path(directory)/'data.db', Path(directory)/'truth.db'
        source = sqlite3.connect(f'file:{Path(data_path).resolve().as_posix()}?mode=ro', uri=True)
        dest = sqlite3.connect(data)
        dest.executescript(DATA_SCHEMA)
        for table in ('inverter_5min','meter_5min','emi_5min','ess_5min','acd_5min'):
            rows = source.execute(f"SELECT * FROM {table} WHERE branch='main' AND ts>='2026-12-05' AND ts<'2026-12-06'").fetchall()
            dest.executemany(f"INSERT INTO {table} VALUES ({','.join('?'*len(rows[0]))})",rows)
        dest.execute("INSERT INTO clock VALUES (1,'2026-12-05T23:55:00+08:00',1,1,'main')")
        dest.executescript(views_sql()); dest.commit(); dest.close(); source.close()
        source = sqlite3.connect(f'file:{Path(truth_path).resolve().as_posix()}?mode=ro',uri=True)
        dest = sqlite3.connect(truth); source.backup(dest); source.close(); dest.close()
        ov = Overlay(data,truth)
        try:
            for branch in ('main','partial'):
                ov.t.execute('DELETE FROM interventions')
                ov.t.execute('UPDATE active_branch SET branch=?',(branch,)); ov.t.commit()
                ov.add('cleaning',[f'STR-09-{p:02d}' for p in range(7,13)],'2026-12-05T10:45:00+08:00',source_task_id=branch)
                series = {p:[] for p in range(7,13)}
                delta_ac = 0.0
                balance_error = 0.0
                for ts, poa in ov.d.execute('SELECT ts,radiant_line FROM emi_5min ORDER BY ts').fetchall():
                    raw = dict(ov.d.execute("SELECT * FROM inverter_5min WHERE ts=? AND dev='INV-09'",(ts,)).fetchone())
                    effective = ov.inverter('INV-09',ts)
                    change = effective['active_power']-raw['active_power']
                    if ts <= '2026-12-05T10:45:00+08:00':
                        assert change == 0, 'Action changed a completed past interval'
                    delta_ac += change/12
                    currents = []
                    for row in ov.d.execute('SELECT * FROM inverter_5min WHERE ts=?',(ts,)):
                        if row['inverter_state'] == 512 and poa >= 300:
                            currents.extend(row[f'pv{p}_i'] for p in range(1,19) if not (row['dev']=='INV-09' and 7<=p<=12))
                    median = np.median(currents) if currents else np.nan
                    for p in series:
                        value = effective[f'pv{p}_i']/median/baseline[(9-1)*18+p-1] if median>0 else None
                        series[p].append((ts,value))
                recovered = {p:first_run(points,recovery=True) for p,points in series.items()}
                expected = {7,9,10,12} if branch=='partial' else set(range(7,13))
                assert {p for p,t in recovered.items() if t} == expected, recovered
                assert all(recovered[p]=='2026-12-05T11:15:00+08:00' for p in expected), recovered
                final = '2026-12-05T23:55:00+08:00'
                raw_cap = ov.d.execute("SELECT day_cap FROM inverter_5min WHERE dev='INV-09' AND ts=?",(final,)).fetchone()[0]
                assert abs(ov.inverter_day_cap('INV-09',final)-raw_cap-delta_ac)<.02
                meter = ov.meter(final)
                raw_meter = ov.d.execute('SELECT active_cap FROM meter_5min WHERE ts=?',(final,)).fetchone()[0]
                assert abs(meter['active_cap']-raw_meter-.988*delta_ac)<.02
                assert delta_ac > 0
                results.append((branch, recovered, delta_ac, meter['active_cap']-raw_meter))
        finally:
            ov.d.close(); ov.t.close()
    return results
