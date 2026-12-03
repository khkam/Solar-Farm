#!/usr/bin/env python3
"""Reference overlay (spec §10 / §10A) — for the replay service ONLY.

Reads observation rows from vsf_data.db (time-filtered views) and applies the
interventions stored in vsf_truth.db. Never expose this module's truth access
to the platform or to agent MCP tools.

    ov = Overlay('vsf_data.db', 'vsf_truth.db')
    ov.add('cleaning', ['STR-09-07', ..., 'STR-09-12'], '2026-12-05T10:45:00+08:00', source_task_id='T-1')
    row = ov.inverter('INV-09', '2026-12-05T11:00:00+08:00')     # dict, overlay applied
    opt = ov.optimizers('PV03', '2026-12-05T15:30:00+08:00')     # INV-12 only
    m   = ov.meter('2026-12-05T11:00:00+08:00')

Effects are decided by the true faults (table `faults`), not by the script:
cleaning a string without soiling, or replacing a healthy module, changes nothing
and is logged with off_script = 1.
"""
import json, sqlite3, datetime as dt

PCAP, EFF_MAX, NM = 185.0, 0.983, 22

def _eff(dc_kw):
    lf = dc_kw / (PCAP / EFF_MAX)
    return EFF_MAX - 0.07 * min(max((0.3 - lf) / 0.3, 0), 1) ** 2

def _ramp(x, a, b):
    return min(max((x - a) / (b - a), 0.0), 1.0)

def _day_ts(ts):
    d = ts[:10]
    return [f"{d}T{k // 12:02d}:{(k % 12) * 5:02d}:00+08:00" for k in range(288)]


class Overlay:
    def __init__(self, data_db, truth_db):
        self.d = sqlite3.connect(data_db)
        self.t = sqlite3.connect(truth_db)
        self.d.row_factory = sqlite3.Row

    # ---------------------------------------------------------------- state
    def branch(self):
        return self.t.execute("SELECT branch FROM active_branch").fetchone()[0]

    def config(self):
        return json.loads(self.t.execute("SELECT config FROM branches WHERE branch=?", (self.branch(),)).fetchone()[0])

    def faults(self):
        b = self.branch(); out = []
        for fid, scen, kind, targets, s, e, cause, params, brs in self.t.execute("SELECT * FROM faults"):
            if scen == 'historical':
                continue                      # already baked into observations
            if brs != 'all' and b not in brs.split(','):
                continue
            out.append(dict(id=fid, kind=kind, targets=json.loads(targets), start=s, end=e, params=json.loads(params)))
        return out

    def interventions(self, upto):
        q = "SELECT id, kind, targets, effective_at, until, params FROM interventions WHERE effective_at <= ? ORDER BY effective_at, id"
        return [dict(id=r[0], kind=r[1], targets=json.loads(r[2]), at=r[3], until=r[4], params=json.loads(r[5] or '{}'))
                for r in self.t.execute(q, (upto,))]

    # ---------------------------------------------------------------- write
    def add(self, kind, targets, effective_at, until=None, params=None, source_task_id=None):
        """Record an intervention. Returns (id, off_script)."""
        if source_task_id:
            previous = self.t.execute('SELECT id, off_script FROM interventions WHERE source_task_id=? AND kind=?', (source_task_id, kind)).fetchone()
            if previous:
                return tuple(previous)
        off = 1 if not self._has_fault_for(kind, targets, effective_at) else 0
        cur = self.t.execute(
            "INSERT INTO interventions(kind, targets, effective_at, until, params, source_task_id, off_script, created_at) "
            "VALUES (?,?,?,?,?,?,?,?)",
            (kind, json.dumps(targets), effective_at, until, json.dumps(params or {}), source_task_id, off,
             dt.datetime.now(dt.timezone.utc).isoformat()))
        self.t.commit()
        return cur.lastrowid, off

    def reset(self, sim_now='2026-12-05T09:45:00+08:00'):
        self.t.execute("DELETE FROM interventions")
        self.t.execute("UPDATE clock SET sim_now=?, paused=1", (sim_now,))
        self.t.commit()

    def _has_fault_for(self, kind, targets, ts):
        fs = self.faults()
        def hit(k):
            return any(f['kind'] == k and set(targets) & set(f['targets']) and f['start'] <= ts for f in fs)
        if kind == 'cleaning':
            return hit('soiling')
        if kind == 'module_replace':
            return hit('micro_crack')
        if kind == 'isolation':
            return True                       # planned outage is always "valid"; cost shows in data
        return True                           # inspection_result / vendor_reply never change data

    # ---------------------------------------------------------------- physics helpers
    def _poa(self, ts):
        r = self.d.execute("SELECT radiant_line FROM v_emi_5min WHERE ts=?", (ts,)).fetchone()
        return r[0] if r else 0.0

    def _soil_mult(self, string_id, ts):
        for f in self.faults():
            if f['kind'] == 'soiling' and string_id in f['targets'] and f['start'] <= ts:
                return f['params']['daily_multiplier'].get(ts[:10], 1.0)
        return 1.0

    def _crack(self, ts):
        for f in self.faults():
            if f['kind'] == 'micro_crack' and f['start'] <= ts:
                p = f['params']
                r = p['power_ratio_by_day'].get(ts[:10], p['power_ratio_after'])
                tpk = p['temp_delta_peak_by_day'].get(ts[:10], p['temp_delta_peak_after'])
                return f, r, tpk
        return None, 1.0, 0.0

    def _string_factor(self, string_id, ts, ivs):
        """Multiplier on the observed string current at ts."""
        fac = 1.0
        cfg = None
        cleaned = False
        replaced = False
        for iv in ivs:
            # An action completed at the label cannot change that already completed interval.
            if iv['at'] >= ts:
                continue
            if string_id not in iv['targets'] and not any(t.startswith('MOD-' + string_id[4:] + '-') for t in iv['targets']):
                continue
            if iv['until'] and ts >= iv['until'] and iv['kind'] == 'isolation':
                continue
            if iv['kind'] == 'cleaning':
                if cleaned:
                    continue
                cleaned = True
                m = self._soil_mult(string_id, ts)
                if m < 1.0:
                    cfg = cfg or self.config()
                    e = cfg.get('cleaning_effect', {}).get(string_id, 1.0)
                    fac *= (m + (1 - m) * e) / m
            elif iv['kind'] == 'isolation':
                if string_id in iv['targets']:
                    fac = 0.0
                else:                          # a single module bypassed
                    fac *= (NM - 1) / NM
            elif iv['kind'] == 'module_replace':
                if replaced:
                    continue
                f, r, _ = self._crack(ts)
                if f and any(t in f['targets'] for t in iv['targets']):
                    replaced = True
                    reff = 1 - (1 - r) * _ramp(self._poa(ts), 100, 400)
                    fac /= (1 - (1 - reff) / NM)
        return fac

    # ---------------------------------------------------------------- reads
    def inverter(self, dev, ts, _ivs=None):
        r = self.d.execute("SELECT * FROM v_inverter_5min WHERE dev=? AND ts=?", (dev, ts)).fetchone()
        if r is None:
            return None
        row = dict(r)
        if row['active_power'] is None:
            return row
        ivs = _ivs if _ivs is not None else self.interventions(ts)
        if not ivs:
            return row
        inv = int(dev[4:])
        changed = False
        for p in range(1, 19):
            f = self._string_factor(f"STR-{inv:02d}-{p:02d}", ts, ivs)
            if f != 1.0:
                row[f'pv{p}_i'] = round(row[f'pv{p}_i'] * f, 2); changed = True
        if changed:
            dc = sum(row[f'pv{p}_u'] * row[f'pv{p}_i'] for p in range(1, 19)) / 1000
            ac = min(dc * _eff(dc), PCAP)
            row['_delta_ac'] = ac - row['active_power']
            row['mppt_power'] = round(dc, 3); row['active_power'] = round(ac, 3)
        return row

    def inverter_day_cap(self, dev, ts):
        ivs = self.interventions(ts)
        base = self.inverter(dev, ts, ivs)
        if base is None or base['day_cap'] is None or not ivs:
            return base and base['day_cap']
        extra = 0.0
        for t in _day_ts(ts):
            if t > ts: break
            if t < min(i['at'] for i in ivs): continue
            r = self.inverter(dev, t, ivs)
            extra += r.get('_delta_ac', 0.0) * 5 / 60 if r else 0.0
        return round(base['day_cap'] + extra, 2)

    def meter(self, ts):
        r = dict(self.d.execute("SELECT * FROM v_meter_5min WHERE ts=?", (ts,)).fetchone())
        ivs = self.interventions(ts)
        if not ivs:
            return r
        delta = 0.0
        for inv in range(1, 13):
            x = self.inverter(f"INV-{inv:02d}", ts, ivs)
            if x: delta += x.get('_delta_ac', 0.0)
        r['active_power'] = round(r['active_power'] + 0.988 * delta, 3)
        export_delta = import_delta = 0.0
        # Lifetime counters integrate only changed completed intervals, never future rows.
        first = min(iv['at'] for iv in ivs)
        history = self.d.execute('SELECT ts, active_power FROM v_meter_5min WHERE ts>? AND ts<=? ORDER BY ts', (first, ts)).fetchall()
        for point, raw in history:
            point_ivs = self.interventions(point)
            change = 0.0
            for inv in range(1, 13):
                value = self.inverter(f'INV-{inv:02d}', point, point_ivs)
                if value:
                    change += value.get('_delta_ac', 0.0) * .988
            export_delta += (max(raw+change, 0)-max(raw, 0))/12
            import_delta += (max(-raw-change, 0)-max(-raw, 0))/12
        r['active_cap'] = round(r['active_cap'] + export_delta, 3)
        r['reverse_active_cap'] = round(r['reverse_active_cap'] + import_delta, 3)
        return r

    def optimizers(self, string, ts):
        """string = 'PV03' (INV-12). Returns list of dicts, overlay applied."""
        rows = [dict(x) for x in self.d.execute(
            "SELECT * FROM v_optimizer_5min WHERE string=? AND ts=? ORDER BY module", (string, ts))]
        if not rows:
            return rows
        ivs = [iv for iv in self.interventions(ts) if iv['at'] < ts]
        sid = f"STR-12-{string[2:]}"
        for iv in ivs:
            if iv['kind'] == 'isolation' and sid in iv['targets'] and (not iv['until'] or ts < iv['until']):
                for x in rows:
                    x['output_power'] = 0.0; x['input_current'] = 0.0
                return rows
        for iv in ivs:
            if iv['kind'] != 'module_replace':
                continue
            f, _, _ = self._crack(ts)
            for t in iv['targets']:
                if not t.startswith(f"MOD-12-{string[2:]}-") or not f or t not in f['targets']:
                    continue
                m = int(t[-2:])
                others = [x for x in rows if x['module'] != m]
                ps = sorted(x['output_power'] for x in others); ts_ = sorted(x['temperature'] for x in others)
                for x in rows:
                    if x['module'] == m:
                        x['output_power'] = ps[len(ps) // 2]; x['temperature'] = ts_[len(ts_) // 2]
                        x['input_current'] = round(x['output_power'] / 0.99 / x['input_voltage'], 3)
        return rows


if __name__ == '__main__':
    import sys, os, shutil, tempfile
    base = sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.path.dirname(__file__), '..', 'out')
    tmp = tempfile.mkdtemp()
    shutil.copy(os.path.join(base, 'vsf_truth.db'), tmp)
    data = os.path.join(base, 'vsf_data.db')
    dc = sqlite3.connect(data); dc.execute("UPDATE clock SET sim_now='2026-12-05T23:55:00+08:00'"); dc.commit(); dc.close()
    ov = Overlay(data, os.path.join(tmp, 'vsf_truth.db'))
    T = '2026-12-05T11:00:00+08:00'
    print('before cleaning  INV-09 pv7_i/pv1_i', [ov.inverter('INV-09', T)[k] for k in ('pv7_i', 'pv1_i', 'active_power')])
    ov.add('cleaning', [f"STR-09-{p:02d}" for p in range(7, 13)], '2026-12-05T10:45:00+08:00')
    print('after  cleaning  INV-09 pv7_i/pv1_i', [ov.inverter('INV-09', T)[k] for k in ('pv7_i', 'pv1_i', 'active_power')])
    print('off-script clean INV-12 PV03 ->', ov.add('cleaning', ['STR-12-03'], '2026-12-05T10:50:00+08:00'))
    ov.add('isolation', ['STR-12-03'], '2026-12-05T14:00:00+08:00', until='2026-12-05T15:00:00+08:00')
    ov.add('module_replace', ['MOD-12-03-14'], '2026-12-05T15:00:00+08:00')
    print('14:30 PV03 isolated  pv3_i =', ov.inverter('INV-12', '2026-12-05T14:30:00+08:00')['pv3_i'])
    o = ov.optimizers('PV03', '2026-12-05T13:00:00+08:00')[13]; print('13:00 module 14', o['output_power'], o['temperature'])
    o = ov.optimizers('PV03', '2026-12-05T15:30:00+08:00')[13]; print('15:30 module 14', o['output_power'], o['temperature'])
    print('meter 11:00', ov.meter(T)['active_power'])
    dc = sqlite3.connect(data); dc.execute("UPDATE clock SET sim_now='2026-12-05T09:45:00+08:00'"); dc.commit(); dc.close()
    shutil.rmtree(tmp)
