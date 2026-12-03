#!/usr/bin/env python3
"""Acceptance checks (spec §12) on vsf_data.db, main branch, no overlay."""
import sys, sqlite3, json, math
sys.stdout.reconfigure(encoding='utf-8')
import numpy as np
import warnings
from acceptance import first_run, optimizer_hit
warnings.filterwarnings("ignore", message="All-NaN slice encountered")

DB = sys.argv[1] if len(sys.argv) > 1 else '../out/vsf_data.db'
c = sqlite3.connect(DB)
ok = lambda b: 'PASS' if b else 'FAIL'
res = []

# ---------- load inverter strings
rows = c.execute("SELECT ts, dev, inverter_state, active_power, " +
                 ",".join(f"pv{k}_i" for k in range(1, 19)) +
                 " FROM inverter_5min WHERE branch='main' ORDER BY ts, dev").fetchall()
ts_list = sorted({r[0] for r in rows})
T = len(ts_list); tix = {t: n for n, t in enumerate(ts_list)}
I = np.full((T, 216), np.nan); ST = np.zeros((T, 12)); AC = np.full((T, 12), np.nan)
for r in rows:
    n = tix[r[0]]; inv = int(r[1][4:]) - 1
    ST[n, inv] = r[2] if r[2] is not None else -1
    AC[n, inv] = r[3] if r[3] is not None else np.nan
    I[n, inv * 18:(inv + 1) * 18] = [np.nan if x is None else x for x in r[4:]]
poa = np.array([x[0] for x in c.execute("SELECT radiant_line FROM emi_5min WHERE branch='main' ORDER BY ts")])
days = sorted({t[:10] for t in ts_list}); ND = len(days)
hh = np.array([int(t[11:13]) + int(t[14:16]) / 60 for t in ts_list])
dayi = np.array([days.index(t[:10]) for t in ts_list])

# ---------- energy balance
meter = np.array([x[0] for x in c.execute("SELECT active_power FROM meter_5min WHERE branch='main' ORDER BY ts")])
ess = np.array([x[0] / 1000 for x in c.execute("SELECT ch_discharge_power FROM ess_5min WHERE branch='main' ORDER BY ts")])
load = np.array([x[0] for x in c.execute("SELECT active_power FROM acd_5min WHERE branch='main' ORDER BY ts")])
full = ~np.isnan(AC).any(1)
lhs = np.nansum(AC, 1) * 0.988
err = np.abs(lhs - (meter + ess + load))[full]
scale = np.maximum(lhs[full], 50)
res.append(('能量平衡 每5分钟误差<0.5%（排除通讯中断时段）', ok((err / scale).max() < 0.005), f"max {100 * (err / scale).max():.3f}%"))

# ---------- day_cap vs integral
dc = c.execute("SELECT dev, substr(ts,1,10), max(day_cap), sum(active_power)/12.0 FROM inverter_5min WHERE branch='main' AND active_power IS NOT NULL GROUP BY dev, substr(ts,1,10)").fetchall()
bad = [x for x in dc if abs(x[2] - x[3]) > 0.05 * 1 + 0.001 * x[3] and not (x[0] == 'INV-03' and x[1] == '2026-11-08')]
res.append(('day_cap = 5 分钟加总', ok(not bad), f"{len(dc)} 组, 偏差组 {len(bad)}（INV-03 11/8 通讯中断除外）"))

# ---------- daily export targets
tg = {'2026-11-30': 10500, '2026-12-01': 6200, '2026-12-02': 10787, '2026-12-03': 10564, '2026-12-04': 10940,
      '2026-12-05': 10830, '2026-12-06': 10330}
exp = dict(c.execute("SELECT substr(ts,1,10), sum(active_power)/12.0 FROM meter_5min WHERE branch='main' GROUP BY 1").fetchall())
lines = []
allok = True
for d, v in tg.items():
    dev = (exp[d] - v) / v * 100
    allok &= abs(dev) <= 2
    lines.append(f"{d[5:]} {exp[d]:.0f}/{v} ({dev:+.1f}%)")
res.append(('第1–7天上网量 ±2%（12/5、12/6 为无人清洗世界）', ok(allok), "; ".join(lines)))

# ---------- string rule
comp = (poa >= 300)[:, None] & (np.repeat(ST, 18, axis=1) == 512) & np.isfinite(I)
# Only knowledge published by each interval: historical incidents and alarms.
known = np.zeros_like(comp)
for opened, closed, targets in c.execute("SELECT opened_at, closed_at, targets FROM hist_incidents"):
    indices = []
    for target in json.loads(targets):
        if target.startswith('STR-'):
            _, inv, pv = target.split('-'); indices.append((int(inv)-1)*18+int(pv)-1)
        elif target.startswith('MOD-'):
            _, inv, pv, module = target.split('-'); indices.append((int(inv)-1)*18+int(pv)-1)
        elif target.startswith('INV-') and '..' not in target:
            inv = int(target[4:]); indices.extend(range((inv-1)*18, inv*18))
    active = np.array([opened <= t and (closed is None or t < closed) for t in ts_list])
    known[np.ix_(active, indices)] = True
for dev, opened, closed in c.execute("SELECT dev, raised_at, cleared_at FROM alarms"):
    if dev.startswith('INV-'):
        inv = int(dev[4:]); active = np.array([opened <= t and (closed is None or t < closed) for t in ts_list])
        known[active, (inv-1)*18:inv*18] = True
def p90(v):
    v = np.sort(v[np.isfinite(v)])
    return v[int(math.ceil(.9*len(v)))-1] if len(v) >= 3 else np.nan

# Replay causal detector state while constructing daily references.
ratio = np.full_like(I, np.nan); br = np.full_like(I, np.nan)
daily = np.full((ND,216), np.nan); base = np.full_like(daily, np.nan)
win = (hh >= 10) & (hh < 15)
active = np.zeros(216, bool); low = np.zeros(216,int); high = np.zeros(216,int)
import datetime as dt
previous = None
for d in range(ND):
    for s in range(216):
        base[d,s] = p90(daily[max(0,d-14):d,s])
    indices = np.where(dayi == d)[0]
    for n in indices:
        now = dt.datetime.fromisoformat(ts_list[n])
        if previous is not None and now-previous != dt.timedelta(minutes=5):
            low[:] = 0; high[:] = 0
        known[n] |= active
        peers = I[n,comp[n] & ~known[n]]
        median = np.median(peers) if len(peers) else np.nan
        if median > 0:
            ratio[n] = I[n]/median
            br[n] = ratio[n]/base[d]
        low = np.where(comp[n] & win[n] & (br[n] < .85), low+1, 0)
        high = np.where(comp[n] & win[n] & (br[n] >= .90), high+1, 0)
        active |= low >= 6
        active &= high < 6
        previous = now
    values = np.where(comp[indices] & ~known[indices], ratio[indices], np.nan)
    daily[d] = np.where(np.sum(np.isfinite(values),axis=0) >= 24, np.nanmedian(values,axis=0), np.nan)
triggers = []
for d in range(ND):
    idx = np.where((dayi == d) & win)[0]
    for s in range(216):
        hit = first_run([(ts_list[n], float(br[n,s]) if comp[n,s] else None) for n in idx])
        if hit:
            triggers.append((hit, f"INV-{s // 18 + 1:02d}.PV{s % 18 + 1:02d}", round(float(br[tix[hit],s]), 3)))

grp = {}
for t, s, v in triggers:
    grp.setdefault((t[:10], s[:6]), []).append((t[11:16], s[7:], v))
summ = [f"{d[5:]} {inv}: " + ",".join(sorted({x[1] for x in v})) + f" 首次 {min(x[0] for x in v)}" for (d, inv), v in sorted(grp.items())]
inv09 = [t for t in triggers if t[1].startswith('INV-09')]
first09 = min(inv09)[0] if inv09 else None
expected_old = {'INV-05', 'INV-03', 'INV-11', 'INV-09'}
unexpected = [x for x in triggers if x[1][:6] not in expected_old or (x[1][:6] == 'INV-09' and x[0][:10] != '2026-12-05' and x[0] < '2026-12-05')]
res.append(('组串规则：INV-09 首次触发 = 12/5 10:25', ok(first09 is not None and first09.startswith('2026-12-05T10:25')), f"INV-09 首次 {first09}"))
res.append(('组串规则：9/1–12/4 只对旧故障触发', ok(not [x for x in triggers if x[0] < '2026-12-05' and x[1][:6] not in ('INV-05', 'INV-03', 'INV-11')]), " | ".join(summ)))

# day-5 margin
d5 = days.index('2026-12-04'); d6 = days.index('2026-12-05')
m5 = [np.nanmin(np.where(((dayi == d5) & win)[:, None] & comp, br, np.nan)[:, s]) for s in range(150, 156)]
m6 = [np.nanmedian(np.where(((dayi == d6) & win)[:, None] & comp, br, np.nan)[:, s]) for s in range(150, 156)]
res.append(('第5天最低 baseline_ratio > 0.85；第6天中位约 0.80', ok(min(m5) > 0.85 and abs(np.mean(m6) - 0.80) < 0.03),
            f"12/4 最低 {min(m5):.3f}; 12/5 中位 {np.mean(m6):.3f}"))

# ---------- optimizer daily check (micro-crack)
orows = c.execute("""SELECT o.ts, o.string, o.module, o.output_power, o.temperature, e.radiant_line
  FROM optimizer_5min o JOIN emi_5min e ON e.ts=o.ts AND e.branch='main'
  WHERE o.branch='main' AND o.ts >= '2026-11-20' AND e.radiant_line >= 500""").fetchall()
from collections import defaultdict
by = defaultdict(lambda: defaultdict(dict))
for ts, st, m, p, tmp, rad in orows:
    by[ts][st][m] = (p, tmp)
dd = defaultdict(lambda: defaultdict(list))
for ts, sd in by.items():
    for st, mm in sd.items():
        ps = np.array([mm[k][0] for k in sorted(mm)]); tt = np.array([mm[k][1] for k in sorted(mm)])
        mp, mt = np.median(ps), np.median(tt)
        for j, k in enumerate(sorted(mm)):
            dd[(ts[:10])][(st, k)].append((ps[j] / mp, tt[j] - mt))
flags = {}
for d in sorted(dd):
    npts = max(len(v) for v in dd[d].values())
    interval_minutes = 5 if d >= '2026-11-20' else 15
    if npts * interval_minutes < 120:
        flags[d] = 'n/a'; continue
    hit = [key for key, v in dd[d].items() if optimizer_hit(v, interval_minutes)]
    flags[d] = hit
streak = {}; first = None; prev = []
for d in sorted(flags):
    if flags[d] == 'n/a': continue
    for key in flags[d]:
        if key in prev and first is None:
            first = (d, key)
    prev = flags[d]
desc = ", ".join(f"{d[5:]}:{'—' if v == 'n/a' else ('/'.join(f'{a}-{b}' for a, b in v) or '0')}" for d, v in sorted(flags.items()) if d >= '2026-11-25')
res.append(('优化器：PV03-14 第一次“连续 2 个可比日”= 12/2', ok(first is not None and first[0] == '2026-12-02' and first[1] == ('PV03', 14)),
            f"首次 {first}; 每日命中 {desc}"))

# ---------- nulls
nul = c.execute("SELECT count(*), sum(active_power IS NULL), sum(pv1_i IS NULL) FROM inverter_5min WHERE dev='INV-03' AND branch='main' AND ts>='2026-11-08T10:05' AND ts<'2026-11-08T10:45'").fetchone()
res.append(('通讯中断 11/8 10:05–10:40 为 NULL', ok(nul == (8, 8, 8)), str(nul)))
nulc = c.execute("SELECT count(*), sum(active_power IS NULL) FROM inverter_5min WHERE dev='INV-03' AND branch='comm'").fetchone()
res.append(('comm 分支 12/5 11:20–11:55 为 NULL', ok(nulc == (8, 8)), str(nulc)))

# ---------- rain branch
rr = c.execute("""SELECT sum(w.rain_mm), max(e.radiant_line) FROM weather_obs w JOIN emi_5min e ON e.ts=w.ts AND e.branch='rain'
  WHERE w.branch='rain' AND w.rain_mm>0""").fetchone()
fcr = c.execute("SELECT min(rain_prob), count(*) FROM weather_forecast WHERE branch='rain'").fetchone()
res.append(('rain 分支：小雨约 2 mm，雨中辐照低；08:00 起预报 80%', ok(abs(rr[0] - 2) < 0.2 and fcr[0] == 80), f"雨量 {rr[0]:.2f} mm, 雨中最大辐照 {rr[1]:.0f} W/m², 预报行 {fcr[1]}"))

# ---------- weather rule: rain -> POA < 40% of clear
rain_hi = c.execute("""SELECT count(*) FROM weather_obs w JOIN emi_5min e ON e.ts=w.ts AND e.branch='main'
  WHERE w.branch='main' AND w.rain_mm>0 AND e.radiant_line > 450""").fetchone()[0]
res.append(('下雨时辐照低（雨中 > 450 W/m² 的点数）', ok(rain_hi == 0), str(rain_hi)))

# ---------- INV-11 temp delta
td = c.execute("""SELECT substr(ts,1,10), max(temperature) FROM inverter_5min WHERE dev='INV-11' AND branch='main'
  AND ts BETWEEN '2026-10-26' AND '2026-10-31' GROUP BY 1""").fetchall()
res.append(('INV-11 10/27–29 过温', 'INFO', str(td)))

# ---------- 12/5 demo snapshot
snap = c.execute("SELECT ts, pv1_i, pv7_i, pv8_i, pv12_i, pv7_u, active_power FROM inverter_5min WHERE dev='INV-09' AND branch='main' AND ts IN ('2026-12-05T10:00:00+08:00','2026-12-05T10:30:00+08:00')").fetchall()
res.append(('12/5 INV-09 快照（健康 PV01 vs 目标 PV07/08/12）', 'INFO', str(snap)))

from pathlib import Path
from check_overlay import check_overlay
for branch, recovered, gain, export_gain in check_overlay(DB, Path(DB).with_name('vsf_truth.db'), base[d6]):
    res.append((f'{branch}: six-point recovery, no backfill, inverter/meter cumulative energy', 'PASS',
                f'recovered={recovered}; AC gain={gain:.3f} kWh; export gain={export_gain:.3f} kWh'))

soc = c.execute("SELECT min(battery_soc), max(battery_soc) FROM ess_5min WHERE branch='main'").fetchone()
res.append(('SOC operating limits 12..98%', ok(soc[0]>=12 and soc[1]<=98), str(soc)))

# Healthy weather reference is distinct from faulted/no-intervention export.
import generate as generator
plans = generator.build_plans(); storage = generator.build_ess(); loads = generator.build_load()
calibration = json.loads(c.execute("SELECT value FROM meta WHERE key='calibration'").fetchone()[0])
healthy = []
for day_text, kind, target, factor in calibration:
    if day_text not in tg:
        continue
    index = (dt.date.fromisoformat(day_text)-generator.D0).days
    reference = generator.healthy_ac_total(generator.sun(generator.day(index)), generator.weather_series(index,plans[index]), factor, generator.Noise(index))*.988
    reference -= (loads[index].sum()+storage[index]['p'].sum())/12
    healthy.append((day_text, reference, target, reference-exp[day_text]))
res.append(('Healthy weather reference ±2%, separately measured fault losses',
            ok(all(abs(ref-target)/target<=.02 and loss>0 for _,ref,target,loss in healthy)),
            '; '.join(f'{day}: healthy={ref:.1f}, target={target}, no-intervention={exp[day]:.1f}, loss={loss:.1f} kWh' for day,ref,target,loss in healthy)))

for name, st, info in res:
    print(f"[{st}] {name}\n       {info}")

c.close()
sys.exit(1 if any(status == "FAIL" for _, status, _ in res) else 0)
