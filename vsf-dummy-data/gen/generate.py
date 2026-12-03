#!/usr/bin/env python3
"""Virtual Solar Farm — dummy data generator (spec v1, rev 28).

python generate.py [outdir]
Produces vsf_data.db (platform-visible) and vsf_truth.db (replay service only).
Deterministic: seed 20261205.
"""
import sys, os, json, math, sqlite3, datetime as dt
import numpy as np

SEED = 20261205
D0 = dt.date(2026, 9, 1)
NDAYS = 98
NT = 288
NI, NS, NM = 12, 18, 22
NSTR = NI * NS
VREF, IREF = 905.0, 14.1          # string Vmp / Imp at STC (22 x 580 W)
PCAP = 185.0                      # kW AC per inverter
DERATE = 0.88                     # wiring + mismatch + IAM + ageing + baseline dust
EFF_MAX = 0.983
LAT, LON, TZH = 3.03, 101.58, 8
TILT = math.radians(12.0)
KWP = NI * NS * NM * 0.58

OUT = sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.path.dirname(__file__), '..', 'out')

def day(i):
    return D0 + dt.timedelta(days=i)

def di_of(m, d):
    return (dt.date(2026, m, d) - D0).days

MIN = np.arange(NT) * 5                     # minute of day
HOUR = MIN / 60.0

def tsstr(date, k):
    return f"{date.isoformat()}T{k // 12:02d}:{(k % 12) * 5:02d}:00+08:00"

def tidx(h, m=0):
    return (h * 60 + m) // 5

def ramp(x, a, b):
    """0 below a, 1 above b, linear between."""
    return np.clip((x - a) / (b - a), 0, 1)

# ------------------------------------------------------------------ sun
def sun(date):
    doy = date.timetuple().tm_yday
    h = HOUR - 2.5 / 60  # midpoint of the completed five-minute interval
    g = 2 * math.pi / 365 * (doy - 1 + (h - 12) / 24)
    eqt = 229.18 * (0.000075 + 0.001868 * np.cos(g) - 0.032077 * np.sin(g)
                    - 0.014615 * np.cos(2 * g) - 0.040849 * np.sin(2 * g))
    decl = (0.006918 - 0.399912 * np.cos(g) + 0.070257 * np.sin(g) - 0.006758 * np.cos(2 * g)
            + 0.000907 * np.sin(2 * g) - 0.002697 * np.cos(3 * g) + 0.00148 * np.sin(3 * g))
    tst = h * 60 + eqt + 4 * LON - 60 * TZH
    ha = np.radians(tst / 4 - 180)
    lat = math.radians(LAT)
    cz = np.sin(lat) * np.sin(decl) + np.cos(lat) * np.cos(decl) * np.cos(ha)
    cz = np.clip(cz, -1, 1)
    sz = np.sqrt(1 - cz ** 2)
    az_s = np.arctan2(np.sin(ha), np.cos(ha) * np.sin(lat) - np.tan(decl) * np.cos(lat))  # from south
    caoi = cz * math.cos(TILT) - sz * math.sin(TILT) * np.cos(az_s)  # north-facing, az_s measured from south
    ghi = np.where(cz > 0.02, 1098 * cz * np.exp(-0.057 / np.maximum(cz, 0.02)), 0.0)
    rb = np.where(cz > 0.05, np.clip(caoi, 0, None) / np.maximum(cz, 0.05), 0.0)
    rb = np.minimum(rb, 3.0)
    return ghi, rb

def poa_from(ghi, rb, kt):
    bf = np.clip((kt - 0.2) / 0.6, 0, 1) * 0.85
    return ghi * kt * (bf * rb + (1 - bf) * (1 + math.cos(TILT)) / 2)

# ------------------------------------------------------------------ weather plan
# kinds: clear, pm_cumulus, pm_storm, cloudy, overcast, rain, haze
TARGET_BY_KIND = {'clear': (10800, 350), 'haze': (9800, 300), 'pm_cumulus': (9900, 400),
                  'pm_storm': (9000, 500), 'cloudy': (7800, 500), 'overcast': (5600, 400),
                  'rain': (4600, 500)}
SCRIPT_TARGET = {  # healthy expected export (kWh), spec §5
    (11, 30): 10500, (12, 1): 6200, (12, 2): 10800, (12, 3): 10600, (12, 4): 11000,
    (12, 5): 10900, (12, 6): 10400}

def build_plans():
    rng = np.random.default_rng([SEED, 999])
    plans = []
    for i in range(NDAYS):
        d = day(i)
        p = {'kind': None, 'rain': [], 'wind': (1, 3), 'haze': False, 'mist': False,
             'hot': 0.0, 'hum_night': None, 'dusty': False, 'target': None, 'false_alarm': None}
        r = rng.random(); r2 = rng.random(); r3 = rng.random(); r4 = rng.random()
        if d.month in (9, 10):
            if r < 0.48:
                st = 13.5 + 3 * r2
                p['kind'] = 'pm_storm'; p['rain'] = [(st, st + 0.8 + r3, 3 + 12 * r4, 'thunderstorm')]
            elif r < 0.75:
                p['kind'] = 'pm_cumulus'
            elif r < 0.9:
                p['kind'] = 'clear'
            else:
                p['kind'] = 'haze'; p['haze'] = True
            p['wind'] = (1, 4)
        else:  # November+ : NE monsoon
            if r < 0.36:
                st = 14 + 2.5 * r2
                p['kind'] = 'pm_storm'; p['rain'] = [(st, st + 1 + r3, 4 + 10 * r4, 'thunderstorm')]
            elif r < 0.52:
                p['kind'] = 'overcast' if r2 < 0.5 else 'rain'
                if p['kind'] == 'rain':
                    p['rain'] = [(9.5 + 2 * r3, 12 + 2 * r3, 6 + 8 * r4, 'heavy_rain'),
                                 (15, 16.5, 2 + 2 * r4, 'light_rain')]
                else:
                    p['rain'] = [(15, 16, 1 + r4, 'light_rain')]
            elif r < 0.8:
                p['kind'] = 'pm_cumulus'
            else:
                p['kind'] = 'cloudy'
            p['wind'] = (1, 4)
        plans.append(p)

    def setp(m, dd, **kw):
        plans[di_of(m, dd)].update(kw)
    # --- fixed days from spec §4A / §9
    setp(9, 9, kind='pm_cumulus', rain=[])
    setp(9, 18, kind='clear', rain=[], wind=(1, 2), target=11300)
    for dd in range(2, 7):
        setp(10, dd, kind='clear', rain=[], wind=(4, 6), dusty=True)
    for dd in (15, 16, 17):
        setp(10, dd, kind='pm_cumulus', rain=[], wind=(0.5, 1.5))
    for dd in (27, 28, 29):
        setp(10, dd, kind='clear', rain=[], wind=(0.5, 1.5), hot=1.5, target=11200)
    setp(11, 8, kind='pm_cumulus', rain=[])
    setp(11, 12, kind='pm_cumulus', rain=[], false_alarm=(14, 17))   # forecast rain, none falls
    for dd in (20, 21):
        setp(11, dd, kind='clear', rain=[], wind=(2, 3))
    setp(11, 22, kind='rain', rain=[(13.0, 15.5, 25.0, 'heavy_rain')], wind=(2, 5), target=6400, gust=10)
    setp(11, 23, kind='pm_cumulus', rain=[])
    setp(11, 24, kind='pm_cumulus', rain=[])
    for dd in (25, 26, 28, 29):
        setp(11, dd, kind='pm_cumulus', rain=[], wind=(1, 3))
    setp(11, 27, kind='rain', rain=[(8.5, 11.5, 9.0, 'heavy_rain'), (14, 16, 3.0, 'light_rain')], wind=(1, 3))
    # --- script week
    setp(11, 30, kind='clear', rain=[], wind=(1, 2))
    setp(12, 1, kind='overcast', rain=[(14.0, 15.5, 1.0, 'light_rain')], wind=(1, 2))
    setp(12, 2, kind='clear', rain=[], wind=(3, 4), dusty=True)
    setp(12, 3, kind='pm_cumulus', rain=[], wind=(2, 3))
    setp(12, 4, kind='haze', rain=[], wind=(1, 2), haze=True, hum_night=95)
    setp(12, 5, kind='d6', rain=[], wind=(1.5, 2.5), mist=True)
    setp(12, 6, kind='d7', rain=[(16.0, 17.0, 6.5, 'thunderstorm')], wind=(1, 3), gust=9)
    setp(12, 7, kind='d8', rain=[(14.0, 15.5, 2.5, 'light_rain')], wind=(1, 3), target=7400)
    for i, p in enumerate(plans):
        d = day(i)
        if (d.month, d.day) in SCRIPT_TARGET:
            p['target'] = SCRIPT_TARGET[(d.month, d.day)]
        if p['target'] is None:
            mu, sd = TARGET_BY_KIND[p['kind']]
            p['target'] = float(mu + sd * np.random.default_rng([SEED, i, 7]).standard_normal())
    return plans

def rain_branch(p):
    q = dict(p)
    q['rain'] = [(11 + 20 / 60, 12.5, 2.0, 'light_rain')]
    q['wind'] = (2.5, 3.5)
    return q

def weather_series(i, p):
    """Returns raw clear-sky-index (before turbidity k), rain mm per 5 min, etc."""
    d = day(i)
    interval_hour = HOUR - 2.5 / 60
    rng = np.random.default_rng([SEED, i, 1])
    z = rng.standard_normal((6, NT))
    # AR(1) cloud noise
    ar = np.zeros(NT); a = 0.85
    for t in range(1, NT):
        ar[t] = a * ar[t - 1] + math.sqrt(1 - a * a) * z[0, t]
    pm = ramp(interval_hour, 12.5, 13.5) * (1 - ramp(interval_hour, 17, 18))
    kind = p['kind']
    if kind in ('clear', 'haze', 'd6'):
        kt = 1.0 + 0.015 * ar
        if kind == 'd6':   # local cumulus after 14:00
            kt -= pm * ramp(interval_hour, 14, 14.5) * np.clip(0.12 + 0.12 * ar, 0, 0.35)
    elif kind == 'pm_cumulus':
        kt = 1.0 + 0.015 * ar - pm * np.clip(0.22 + 0.2 * ar, 0, 0.6)
    elif kind == 'pm_storm':
        kt = 1.0 + 0.015 * ar - pm * np.clip(0.18 + 0.18 * ar, 0, 0.5)
    elif kind == 'cloudy':
        kt = 0.72 + 0.12 * ar
    elif kind == 'overcast':
        kt = 0.52 + 0.04 * ar
    elif kind == 'rain':
        kt = 0.62 + 0.12 * ar
    elif kind == 'd7':   # 12/6 clear 10-15, storm 16:00
        kt = 1.0 + 0.015 * ar - ramp(interval_hour, 15.0, 15.5) * np.clip(0.2 + 0.15 * ar, 0, 0.5)
    elif kind == 'd8':   # 12/7 am cloudy, pm light rain
        kt = 0.74 + 0.1 * ar
    kt = np.clip(kt, 0.08, 1.04)
    if p['mist']:
        kt = kt * (0.55 + 0.45 * ramp(interval_hour, 8.0, 9.0))
    rain = np.zeros(NT)
    for (s, e, mm, typ) in p['rain']:
        ks, ke = int(round(s * 12)) + 1, int(round(e * 12)) + 1
        n = max(ke - ks, 1)
        shape = np.sin(np.linspace(0.15, math.pi - 0.15, n)) ** 1.5
        rain[ks:ks + n] += mm * shape / shape.sum()
        # clouds build up 30 min before rain and stay dense during it
        build = ramp(interval_hour, s - 0.5, s) * (1 - ramp(interval_hour, e, e + 0.75))
        dense = 0.18 if typ in ('heavy_rain', 'thunderstorm') else 0.3
        kt = kt * (1 - build) + np.minimum(kt, dense + 0.05 * np.abs(z[1])) * build
    # ambient temperature
    base = 28.5 + 4.5 * np.sin((interval_hour - 9.0) / 24 * 2 * math.pi) + 0.6 * np.sin((interval_hour - 9) / 12 * 2 * math.pi)
    base += p['hot']
    if d.month == 12 or (d.month == 11 and d.day > 15):
        base -= 0.6
    if kind in ('overcast', 'rain', 'd8'):
        base -= 2.2
    rained = np.zeros(NT)
    for (s, e, mm, typ) in p['rain']:
        rained = np.maximum(rained, ramp(interval_hour, s - 0.3, s + 0.2) * (1 - ramp(interval_hour, e + 1, e + 3)))
    amb = base - 3.0 * rained + 0.25 * z[2]
    # wind
    lo, hi = p['wind']
    wbase = lo + (hi - lo) * (0.5 + 0.5 * np.sin((interval_hour - 9) / 24 * 2 * math.pi))
    wind = np.clip(wbase + 0.35 * z[3], 0.2, None)
    for (s, e, mm, typ) in p['rain']:
        if typ in ('thunderstorm', 'heavy_rain'):
            wind += 2.5 * ramp(interval_hour, s - 0.4, s) * (1 - ramp(interval_hour, s + 0.6, s + 1.2))
    wdir0 = 225 if d.month in (9, 10) else 45
    wdir = (wdir0 + 25 * np.sin(interval_hour / 5) + 12 * z[4]) % 360
    gust = wind * (1.45 + 0.15 * np.abs(z[5]))
    if p.get('gust'):
        for (s, e, mm, typ) in p['rain']:
            m = ramp(interval_hour, s - 0.3, s) * (1 - ramp(interval_hour, s + 0.7, s + 1.2))
            gust = np.maximum(gust, p['gust'] * m)
    # humidity
    hum = 78 - 17 * np.sin((interval_hour - 8.5) / 24 * 2 * math.pi) + 2 * z[2] * 0.5
    if d.month >= 11:
        hum += 4
    hum = np.maximum(hum, 70 + 25 * rained)
    if kind in ('overcast', 'rain', 'd8'):
        hum += 6
    if p.get('hum_night'):   # 12/4 evening dew
        hum = np.where(interval_hour >= 20, np.maximum(hum, p['hum_night'] + 0.8 * np.abs(z[2])), hum)
    if p['mist']:            # 12/5 morning dew carried over
        hum = np.where(interval_hour < 8.5, np.maximum(hum, 95 + 0.8 * np.abs(z[2])), hum)
    hum = np.clip(hum, 45, 99)
    # visibility
    vis = 16 + 3 * np.tanh(z[3] * 0.3)
    if p['haze']:
        vis = 8 + 0.8 * z[4] * 0.5
    if p['dusty']:
        vis = vis - 3
    if p['mist']:
        vis = np.where(interval_hour < 9, 3 + 6 * ramp(interval_hour, 7.5, 9), vis)
    vis = np.where(rain > 0, np.minimum(vis, 5 - 2 * np.minimum(rain, 1.5)), vis)
    vis = np.clip(vis, 1, 20)
    return dict(kt=kt, rain=rain, amb=amb, wind=wind, wdir=wdir, gust=gust, hum=hum, vis=vis,
                haze=p['haze'], mist=p['mist'])

def condition(cloud, rain_mm, haze, mist, hour, rain_typ_heavy):
    out = []
    for c, r, h, hv in zip(cloud, rain_mm, hour, rain_typ_heavy):
        if r > 0:
            out.append(hv if hv else 'light_rain')
        elif mist and h < 9:
            out.append('haze')
        elif haze and c < 30:
            out.append('haze')
        elif c < 20: out.append('clear')
        elif c < 50: out.append('partly_cloudy')
        elif c < 80: out.append('cloudy')
        else: out.append('overcast')
    return out

# ------------------------------------------------------------------ static plant randomness
RS = np.random.default_rng([SEED, 0])
DIFF_I = 1 + 0.01 * np.clip(RS.standard_normal(NSTR), -1.5, 1.5)
DIFF_V = 1 + 0.004 * np.clip(RS.standard_normal(NSTR), -1.5, 1.5)
MOD_W = 1 + 0.012 * np.clip(RS.standard_normal((NS, NM)), -2, 2)      # INV-12 module diffs
MOD_V = 1 + 0.005 * np.clip(RS.standard_normal((NS, NM)), -2, 2)
MOD_T = 0.6 * np.clip(RS.standard_normal((NS, NM)), -2, 2)

def sidx(inv, pv):  # 1-based names
    return (inv - 1) * NS + (pv - 1)

# ------------------------------------------------------------------ faults (truth)
D = lambda m, d: di_of(m, d)
MAIN_SOIL = {D(12, 2): .967, D(12, 3): .91, D(12, 4): .87, D(12, 5): .80, D(12, 6): .79, D(12, 7): .785}
MAIN_STR = [sidx(9, p) for p in range(7, 13)]
INV03_SOIL = {D(10, 2): .965, D(10, 3): .93, D(10, 4): .895, D(10, 5): .87, D(10, 6): .82}
INV03_STR = [sidx(3, p) for p in range(1, 7)]
INV07_STR = [sidx(7, p) for p in range(10, 16)]
CRACK_R = {D(11, 25): .97, D(11, 26): .94, D(11, 27): .91, D(11, 28): .88, D(11, 29): .84,
           D(11, 30): .79, D(12, 1): .75, D(12, 2): .70}
CRACK_T = {D(11, 25): 2, D(11, 26): 4, D(11, 27): 6, D(11, 28): 8, D(11, 29): 9.5,
           D(11, 30): 11, D(12, 1): 12, D(12, 2): 14}
CRACK_STR = sidx(12, 3)
CRACK_MOD = 14

def crack_params(i):
    if i < D(11, 25):
        return 1.0, 0.0
    if i in CRACK_R:
        return CRACK_R[i], CRACK_T[i]
    return 0.65, 18.0

def fault_mult(i, branch, poa):
    m = np.ones((NSTR, NT))
    # main soiling
    if i in MAIN_SOIL:
        v = MAIN_SOIL[i]
        if branch == 'shading' and i == D(12, 5):
            v = np.full(NT, .80)
            v = v + (0.98 - 0.80) * ramp(HOUR, 14.5, 15.5)
        for s in MAIN_STR:
            m[s] *= v
    # INV-03 October soiling, cleaned 10/6 14:00
    if D(10, 2) <= i:
        for s in INV03_STR:
            if i in INV03_SOIL:
                if i == D(10, 6):
                    m[s] *= np.where(HOUR < 14, INV03_SOIL[i], 0.99)
                else:
                    m[s] *= INV03_SOIL[i]
            else:
                m[s] *= 0.99
    # INV-07 November soiling; 11/22 13:00 heavy rain removes ~40%; cleaned 11/24 10:30
    if D(11, 20) <= i:
        if i == D(11, 20): v = np.full(NT, .975)
        elif i == D(11, 21): v = np.full(NT, .945)
        elif i == D(11, 22): v = .905 + (0.943 - 0.905) * ramp(HOUR, 13.0, 15.5)
        elif i == D(11, 23): v = np.full(NT, .938)
        elif i == D(11, 24): v = np.where(HOUR < 10.5, .932, 0.99)
        else: v = np.full(NT, 0.99)
        for s in INV07_STR:
            m[s] *= v
    # INV-02 PV01-02 morning shading 10/15-17 07:40-08:50 (tree, trimmed 10/17 pm)
    if i in (D(10, 15), D(10, 16), D(10, 17)):
        sh = ramp(HOUR, 7 + 35 / 60, 7 + 45 / 60) * (1 - ramp(HOUR, 8 + 45 / 60, 8 + 55 / 60))
        for s in (sidx(2, 1), sidx(2, 2)):
            m[s] *= 1 - 0.56 * sh
    # INV-05 PV14 open circuit 9/9 10:00 - 9/10 11:00
    if i == D(9, 9):
        m[sidx(5, 14)] *= np.where(HOUR >= 10, 0, 1)
    if i == D(9, 10):
        m[sidx(5, 14)] *= np.where(HOUR < 11, 0, 1)
    # micro-crack: string loses (1-r)/22
    r, _ = crack_params(i)
    reff = 1 - (1 - r) * ramp(poa, 100, 400)
    m[CRACK_STR] *= 1 - (1 - reff) / NM
    return m

def inverter_caps(i):
    cap = np.full((NI, NT), PCAP)
    state513 = np.zeros((NI, NT), bool)
    if i == D(9, 18):
        w = (HOUR >= 11.5) & (HOUR < 14.0)
        cap[:, w] = 1500 / NI
        state513[:, w] = True
    derate = {D(10, 27): (11.5, 15.0), D(10, 28): (11.0, 15.5), D(10, 29): (11.0, 14.0)}
    if i in derate:
        a, b = derate[i]
        w = (HOUR >= a) & (HOUR < b)
        cap[10, w] = 100.0
    return cap, state513

def null_mask(i, branch):
    nm = np.zeros((NI, NT), bool)
    if i == D(11, 8):
        nm[2, tidx(10, 5):tidx(10, 45)] = True          # 10:05-10:40
    if branch == 'comm' and i == D(12, 5):
        nm[2, tidx(11, 20):tidx(12, 0)] = True          # 11:20-11:55
    return nm

# ------------------------------------------------------------------ ESS (independent of PV)
def build_ess():
    soc = 15.0; soh = 98.6
    out = []
    for i in range(NDAYS):
        rng = np.random.default_rng([SEED, i, 3])
        p = np.zeros(NT); s = np.zeros(NT)
        cc = np.zeros(NT); dc = np.zeros(NT); ccum = dcum = 0.0
        for t in range(NT):
            h = HOUR[t]
            want = 250.0 if 10.5 < h <= 14.5 else (-300.0 if 19.0 < h <= 22.0 else 0.0)
            if want > 0 and soc >= 98.0: want = 0.0
            if want < 0 and soc <= 12.0: want = 0.0
            if want != 0:
                want += rng.normal(0, 0.8)
            e = want * 5 / 60
            e = min(e, (98.0-soc)*10/0.95) if e > 0 else max(e, -(soc-12.0)*10*0.95)
            want = e * 12
            if e > 0:
                soc = min(100.0, soc + e * 0.95 / 1000 * 100); ccum += e
            elif e < 0:
                soc = max(0.0, soc + e / 0.95 / 1000 * 100); dcum += -e
            p[t] = want; s[t] = soc; cc[t] = ccum; dc[t] = dcum
        soh -= 0.0006
        out.append(dict(p=p, soc=s, cc=cc, dc=dc, soh=soh))
    return out

def build_load():
    out = []
    for i in range(NDAYS):
        rng = np.random.default_rng([SEED, i, 4])
        base = np.where((HOUR >= 6.5) & (HOUR < 19.0), 4.0, 2.5)
        out.append(base + rng.uniform(-0.3, 0.3, NT))
    return out

# ------------------------------------------------------------------ day simulation
class Noise:
    def __init__(self, i):
        rng = np.random.default_rng([SEED, i, 2])
        self.nI = np.clip(rng.standard_normal((NSTR, NT)), -3, 3)
        self.nV = np.clip(rng.standard_normal((NSTR, NT)), -3, 3)
        self.tinv = rng.standard_normal((NI, NT))
        self.q = rng.standard_normal((NI, NT))
        self.f = rng.standard_normal((NI, NT))
        self.emi = rng.standard_normal(NT)
        self.tm = rng.standard_normal((NS, NM, NT))
        self.mv = rng.standard_normal((NS, NM, NT))
        self.mp = rng.standard_normal((NS, NM, NT))
        self.meter = rng.standard_normal((4, NT))

def eff_curve(lf):
    return EFF_MAX - 0.07 * np.clip((0.3 - lf) / 0.3, 0, 1) ** 2

def strings(poa, tmod, nz):
    on = poa > 3
    I = IREF * DERATE * poa / 1000 * DIFF_I[:, None] * (1 + 0.005 * nz.nI)
    V = (VREF * (1 - 0.003 * (tmod - 25)) * (1 + 0.035 * np.log(np.maximum(poa, 30) / 1000))
         * DIFF_V[:, None] * (1 + 0.0015 * nz.nV))
    I = np.where(on, np.maximum(I, 0), 0.0)
    V = np.where(on, V, 0.0)
    return V, I

def ac_from(V, I, cap):
    dc = (V * I).reshape(NI, NS, NT).sum(1) / 1000.0
    lf = dc / (PCAP / EFF_MAX)
    eff = eff_curve(lf)
    ac = dc * eff
    over = ac > cap
    fac = np.where(over, cap / np.maximum(ac, 1e-9), 1.0)
    return dc, eff, ac, fac

def healthy_ac_total(sunv, w, k, nz):
    ghi, rb = sunv
    kte = np.minimum(w['kt'] * k, 1.0)
    kte = np.where(w['rain'] > 0, np.minimum(kte, 0.35), kte)
    poa = poa_from(ghi, rb, kte)
    tmod = w['amb'] + 0.03 * poa
    V, I = strings(poa, tmod, nz)
    dc, eff, ac, fac = ac_from(V, I, np.full((NI, NT), PCAP))
    return (ac * fac).sum() * 5 / 60

def simulate(i, plan, k, branch, ess, load, nz):
    d = day(i)
    sunv = sun(d)
    ghi, rb = sunv
    w = weather_series(i, plan)
    kte = np.minimum(w['kt'] * k, 1.0)
    kte = np.where(w['rain'] > 0, np.minimum(kte, 0.35), kte)
    poa = poa_from(ghi, rb, kte)
    tmod = w['amb'] + 0.03 * poa
    V, I = strings(poa, tmod, nz)
    I = I * fault_mult(i, branch, poa)
    cap, s513 = inverter_caps(i)
    dc, eff, ac, fac = ac_from(V, I, cap)
    I = I * np.repeat(fac, NS, axis=0)
    dc = dc * fac; ac = np.minimum(ac, cap)
    lf = dc / (PCAP / EFF_MAX)
    tinv = w['amb'][None, :] + 5 + 13 * lf + 0.4 * nz.tinv
    if i in (D(10, 27), D(10, 28), D(10, 29)):
        fixed_at = 14.0 if i == D(10, 29) else 99
        extra = 33 * np.clip(lf[9] / 0.6, 0, 1) * (HOUR < fixed_at)
        tinv[10] += extra
        if i == D(10, 29):
            tinv[10] -= 3 * ramp(HOUR, 14, 15) * np.clip(lf[10], 0, 1)
    # clear-sky reference (for weather condition + baselines)
    poa_clean = poa_from(ghi, rb, np.full(NT, 0.75))
    ratio_cs = np.where(poa_clean > 20, poa / np.maximum(poa_clean, 1), np.nan)
    cloud = np.where(np.isnan(ratio_cs), np.nan, np.clip((1 - np.minimum(kte / 0.75, 1.0)) / 0.8 * 100, 0, 100))
    # at night carry cloud from raw kt
    cloud = np.where(np.isnan(cloud), np.clip((1 - np.minimum(w['kt'], 1)) / 0.8 * 100, 0, 100), cloud)
    return dict(w=w, poa=poa, tmod=tmod, V=V, I=I, dc=dc, ac=ac, eff=eff, lf=lf, tinv=tinv,
                s513=s513, nm=null_mask(i, branch), cloud=cloud, ghi=ghi, k=k)

# ------------------------------------------------------------------ row builders
def r1(x): return None if x is None else round(float(x), 1)
def r2(x): return None if x is None else round(float(x), 2)
def r3(x): return None if x is None else round(float(x), 3)

def rows_inverter(i, S, nz, branch):
    d = day(i); out = []
    daycap = np.cumsum(S['ac'], axis=1) * 5 / 60
    for inv in range(NI):
        for t in range(NT):
            ts = tsstr(d, t)
            key = (ts, f"INV-{inv + 1:02d}")
            if S['nm'][inv, t]:
                out.append(key + (None,) * (9 + 36) + (branch,))
                continue
            on = S['poa'][t] > 3
            state = (513 if S['s513'][inv, t] else 512) if on else 2
            us = [r1(S['V'][inv * NS + p, t]) for p in range(NS)]
            is_ = [r2(S['I'][inv * NS + p, t]) for p in range(NS)]
            ap = S['ac'][inv, t]
            q = 1.5 * nz.q[inv, t] if on else 0.0
            pf = 1.0 if not on else min(1.0, ap / math.sqrt(ap * ap + q * q) if ap > 0 else 1.0)
            out.append(key + (state, r3(ap), r3(q), r3(pf), r2(50 + 0.015 * nz.f[inv, t]),
                              r2(S['eff'][inv, t] * 100 if on else 0), r1(S['tinv'][inv, t]),
                              r3(S['dc'][inv, t]), r2(daycap[inv, t])) + tuple(us) + tuple(is_) + (branch,))
    return out

def rows_optimizer(i, S, nz, branch):
    d = day(i); out = []
    step = 1 if i >= D(11, 20) else 3
    r, tpk = crack_params(i)
    poa = S['poa']
    reff = 1 - (1 - r) * ramp(poa, 100, 400)
    tdel = tpk * ramp(poa, 100, 500)
    for p in range(NS):
        s = sidx(12, p + 1)
        P = S['V'][s] * S['I'][s]                      # W
        wts = np.repeat(MOD_W[p][:, None], NT, axis=1).copy()
        if p + 1 == 3:
            wts[CRACK_MOD - 1] *= reff
        wts *= (1 + 0.004 * nz.mp[p])
        Pm = P[None, :] * wts / wts.sum(0)[None, :]
        vin = (41.1 * (1 - 0.003 * (S['tmod'] - 25)) * (1 + 0.035 * np.log(np.maximum(poa, 30) / 1000)))[None, :] * MOD_V[p][:, None] * (1 + 0.002 * nz.mv[p])
        tm = S['tmod'][None, :] + MOD_T[p][:, None] + 0.5 * nz.tm[p]
        if p + 1 == 3:
            tm[CRACK_MOD - 1] += tdel
        for t in range(0, NT, step):
            if poa[t] <= 5:
                continue
            ts = tsstr(d, t)
            for m in range(NM):
                pw = Pm[m, t]
                out.append((ts, f"OPT-12-{p + 1:02d}-{m + 1:02d}", f"PV{p + 1:02d}", m + 1,
                            r1(pw), r2(vin[m, t]), r3(pw / 0.99 / vin[m, t]), r1(tm[m, t]), branch))
    return out

def rows_emi(i, S, nz, branch):
    d = day(i); w = S['w']; out = []
    rad = np.maximum(S['poa'] * (1 + 0.006 * nz.emi), 0)
    tot = np.cumsum(rad) * 300 / 1e6
    for t in range(NT):
        out.append((tsstr(d, t), 'EMI-01', r1(rad[t]), r3(tot[t]), r1(w['amb'][t]), r1(S['tmod'][t]),
                    r1(w['wind'][t]), int(round(w['wdir'][t])) % 360, 1, branch))
    return out

def rows_weather(i, S, plan, branch):
    d = day(i); w = S['w']; out = []
    heavy = []
    for t in range(NT):
        typ = None
        for (s, e, mm, ty) in plan['rain']:
            if s - 0.01 <= HOUR[t] < e + 0.01 and w['rain'][t] > 0:
                typ = ty
        if typ == 'light_rain': typ = None
        heavy.append(typ)
    cond = condition(S['cloud'], w['rain'], w['haze'], w['mist'], HOUR, heavy)
    for t in range(NT):
        out.append((tsstr(d, t), cond[t], int(round(S['cloud'][t])), r2(w['rain'][t]), int(round(w['hum'][t])),
                    r1(w['vis'][t]), r1(w['gust'][t]), 'met_api', branch))
    return out

def rows_meter_ess_acd(i, S, ess, load, nz, cum, branch):
    d = day(i); out_m, out_e, out_a = [], [], []
    tot_ac = S['ac'].sum(0)
    e = ess[i]; L = load[i]
    pm = tot_ac * 0.988 - L - e['p']
    act, rev = cum
    for t in range(NT):
        ts = tsstr(d, t)
        P = pm[t]
        if P > 0: act += P * 5 / 60
        else: rev += -P * 5 / 60
        pf = 0.995 + 0.003 * math.tanh(nz.meter[0, t])
        U = [11000 + 35 * nz.meter[j, t] for j in range(1, 4)]
        Ia = abs(P) * 1000 / (math.sqrt(3) * 11000 * pf)
        out_m.append((ts, 'METER-01', r3(P), r3(pf), r1(U[0]), r1(U[1]), r1(U[2]),
                      r2(Ia * 1.002), r2(Ia * 0.999), r2(Ia * 0.999), r3(act), r3(rev), branch))
        out_e.append((ts, 'ESS-01', r1(e['p'][t] * 1000), r2(e['soc'][t]), r2(e['soh']), r3(e['cc'][t]),
                      r3(e['dc'][t]), 2 if e['p'][t] != 0 else 1, branch))
        out_a.append((ts, 'ACD-01', r3(L[t]), branch))
    return out_m, out_e, out_a, (act, rev)

# ------------------------------------------------------------------ schema
DATA_SCHEMA = """
PRAGMA journal_mode=OFF; PRAGMA synchronous=OFF;
CREATE TABLE inverter_5min (ts TEXT NOT NULL, dev TEXT NOT NULL, inverter_state INTEGER, active_power REAL,
  reactive_power REAL, power_factor REAL, elec_freq REAL, efficiency REAL, temperature REAL, mppt_power REAL,
  day_cap REAL, {pvu}, {pvi}, branch TEXT NOT NULL DEFAULT 'main');
CREATE TABLE optimizer_5min (ts TEXT NOT NULL, opt_id TEXT NOT NULL, string TEXT, module INTEGER,
  output_power REAL, input_voltage REAL, input_current REAL, temperature REAL, branch TEXT NOT NULL DEFAULT 'main');
CREATE TABLE emi_5min (ts TEXT NOT NULL, dev TEXT NOT NULL, radiant_line REAL, radiant_total REAL, temperature REAL,
  pv_temperature REAL, wind_speed REAL, wind_direction INTEGER, run_state INTEGER, branch TEXT NOT NULL DEFAULT 'main');
CREATE TABLE meter_5min (ts TEXT NOT NULL, dev TEXT NOT NULL, active_power REAL, power_factor REAL, ab_u REAL, bc_u REAL,
  ca_u REAL, a_i REAL, b_i REAL, c_i REAL, active_cap REAL, reverse_active_cap REAL, branch TEXT NOT NULL DEFAULT 'main');
CREATE TABLE ess_5min (ts TEXT NOT NULL, dev TEXT NOT NULL, ch_discharge_power REAL, battery_soc REAL, battery_soh REAL,
  charge_cap REAL, discharge_cap REAL, run_state INTEGER, branch TEXT NOT NULL DEFAULT 'main');
CREATE TABLE acd_5min (ts TEXT NOT NULL, dev TEXT NOT NULL, active_power REAL, branch TEXT NOT NULL DEFAULT 'main');
CREATE TABLE weather_obs (ts TEXT NOT NULL, condition TEXT, cloud_pct INTEGER, rain_mm REAL, humidity_pct INTEGER,
  visibility_km REAL, gust_m_s REAL, source TEXT, branch TEXT NOT NULL DEFAULT 'main');
CREATE TABLE weather_forecast (issued_at TEXT NOT NULL, valid_at TEXT NOT NULL, cloud_pct INTEGER, rain_prob INTEGER,
  rain_mm REAL, wind REAL, branch TEXT NOT NULL DEFAULT 'main');
CREATE TABLE alarms (alarm_id TEXT PRIMARY KEY, dev TEXT, alarm_name TEXT, cause TEXT, level TEXT, raised_at TEXT,
  cleared_at TEXT, status TEXT);
CREATE TABLE device_baseline (day TEXT NOT NULL, dev TEXT NOT NULL, metric TEXT NOT NULL, baseline REAL, window TEXT,
  n_days INTEGER, computed_at TEXT, PRIMARY KEY(day, dev, metric));
CREATE TABLE assets (asset_id TEXT PRIMARY KEY, type TEXT, model TEXT, serial TEXT, vendor_id TEXT, parent TEXT,
  install_date TEXT, warranty_until TEXT, attrs TEXT);
CREATE TABLE vendors (vendor_id TEXT PRIMARY KEY, name TEXT, category TEXT, contact_channel TEXT,
  avg_response_hours REAL, sla_hours REAL);
CREATE TABLE field_assets (asset_id TEXT PRIMARY KEY, type TEXT, model TEXT, capabilities TEXT, home TEXT,
  max_wind_m_s REAL, notes TEXT);
CREATE TABLE hist_incidents (incident_id TEXT PRIMARY KEY, opened_at TEXT, closed_at TEXT, device TEXT, targets TEXT,
  title TEXT, symptom TEXT, diagnosis TEXT, resolution TEXT, loss_kwh REAL, cost_rm REAL, status TEXT, source TEXT);
CREATE TABLE hist_tasks (task_id TEXT PRIMARY KEY, incident_id TEXT, kind TEXT, assignee TEXT, created_at TEXT,
  done_at TEXT, params TEXT, result TEXT, status TEXT, source TEXT);
CREATE TABLE hist_tickets (ticket_id TEXT PRIMARY KEY, incident_id TEXT, vendor_id TEXT, asset_id TEXT, opened_at TEXT,
  symptom TEXT, evidence TEXT, replies TEXT, closed_at TEXT, status TEXT, source TEXT);
CREATE TABLE hist_approvals (approval_id TEXT PRIMARY KEY, incident_id TEXT, item TEXT, amount_rm REAL, requested_by TEXT,
  approver TEXT, decided_at TEXT, decision TEXT, note TEXT, source TEXT);
CREATE TABLE clock (id INTEGER PRIMARY KEY CHECK (id = 1), sim_now TEXT NOT NULL, speed REAL NOT NULL,
  paused INTEGER NOT NULL, variant TEXT NOT NULL DEFAULT 'main');
CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT);
""".format(pvu=", ".join(f"pv{k}_u REAL" for k in range(1, 19)),
           pvi=", ".join(f"pv{k}_i REAL" for k in range(1, 19)))

TRUTH_SCHEMA = """
CREATE TABLE faults (fault_id TEXT PRIMARY KEY, scenario TEXT, kind TEXT, targets TEXT, start_at TEXT, end_at TEXT,
  root_cause TEXT, params TEXT, branches TEXT);
CREATE TABLE branches (branch TEXT PRIMARY KEY, config TEXT);
CREATE TABLE active_branch (id INTEGER PRIMARY KEY CHECK (id = 1), branch TEXT NOT NULL);
CREATE TABLE interventions (id INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT NOT NULL, targets TEXT NOT NULL,
  effective_at TEXT NOT NULL, until TEXT, params TEXT, source_task_id TEXT, off_script INTEGER NOT NULL DEFAULT 0,
  created_at TEXT);
CREATE TABLE clock (id INTEGER PRIMARY KEY CHECK (id = 1), sim_now TEXT NOT NULL, speed REAL NOT NULL, paused INTEGER NOT NULL);
"""

OBS = {  # table -> key columns for variant override
    'inverter_5min': ('ts', 'dev'), 'optimizer_5min': ('ts', 'opt_id'), 'emi_5min': ('ts', 'dev'),
    'meter_5min': ('ts', 'dev'), 'ess_5min': ('ts', 'dev'), 'acd_5min': ('ts', 'dev'),
    'weather_obs': ('ts',), 'weather_forecast': ('issued_at', 'valid_at')}

def views_sql():
    out = []
    for tb, keys in OBS.items():
        tcol = 'issued_at' if tb == 'weather_forecast' else 'ts'
        join = " AND ".join(f"o.{k} = x.{k}" for k in keys)
        out.append(f"""CREATE VIEW v_{tb} AS
SELECT x.* FROM {tb} x, clock c
WHERE x.{tcol} <= c.sim_now
  AND (x.branch = c.variant
       OR (x.branch = 'main' AND NOT EXISTS (SELECT 1 FROM {tb} o WHERE {join} AND o.branch = c.variant)));""")
    out.append("""CREATE VIEW v_alarms AS
SELECT alarm_id, dev, alarm_name, cause, level, raised_at,
  CASE WHEN cleared_at <= c.sim_now THEN cleared_at END AS cleared_at,
  CASE WHEN cleared_at <= c.sim_now THEN 'cleared' ELSE 'active' END AS status
FROM alarms, clock c WHERE raised_at <= c.sim_now;""")
    out.append("""CREATE VIEW v_hist_incidents AS SELECT incident_id,opened_at,
      CASE WHEN closed_at<=c.sim_now THEN closed_at END closed_at,device,targets,title,symptom,
      CASE WHEN closed_at<=c.sim_now THEN diagnosis END diagnosis,
      CASE WHEN closed_at<=c.sim_now THEN resolution END resolution,
      CASE WHEN closed_at<=c.sim_now THEN loss_kwh END loss_kwh,
      CASE WHEN closed_at<=c.sim_now THEN cost_rm END cost_rm,
      CASE WHEN closed_at<=c.sim_now THEN status ELSE 'open' END status,source
      FROM hist_incidents x,clock c WHERE opened_at<=c.sim_now;""")
    out.append("""CREATE VIEW v_hist_tasks AS SELECT task_id,incident_id,kind,assignee,created_at,
      CASE WHEN done_at<=c.sim_now THEN done_at END done_at,params,
      CASE WHEN done_at<=c.sim_now THEN result END result,
      CASE WHEN done_at<=c.sim_now THEN status ELSE 'scheduled' END status,source
      FROM hist_tasks x,clock c WHERE created_at<=c.sim_now;""")
    out.append("""CREATE VIEW v_hist_tickets AS SELECT ticket_id,incident_id,vendor_id,asset_id,opened_at,symptom,evidence,
      (SELECT json_group_array(json(value)) FROM json_each(x.replies) WHERE json_extract(value,'$.ts')<=c.sim_now) replies,
      CASE WHEN closed_at<=c.sim_now THEN closed_at END closed_at,
      CASE WHEN closed_at<=c.sim_now THEN status ELSE 'open' END status,source
      FROM hist_tickets x,clock c WHERE opened_at<=c.sim_now;""")
    out.append('CREATE VIEW v_hist_approvals AS SELECT x.* FROM hist_approvals x,clock c WHERE decided_at<=c.sim_now;')
    return "\n".join(out)

INDEX_SQL = """
CREATE INDEX ix_inv ON inverter_5min(ts, dev, branch);
CREATE INDEX ix_inv_dev ON inverter_5min(dev, ts);
CREATE INDEX ix_opt ON optimizer_5min(ts, opt_id, branch);
CREATE INDEX ix_opt_id ON optimizer_5min(opt_id, ts);
CREATE INDEX ix_emi ON emi_5min(ts, dev, branch);
CREATE INDEX ix_meter ON meter_5min(ts, dev, branch);
CREATE INDEX ix_ess ON ess_5min(ts, dev, branch);
CREATE INDEX ix_acd ON acd_5min(ts, dev, branch);
CREATE INDEX ix_wobs ON weather_obs(ts, branch);
CREATE INDEX ix_wfc ON weather_forecast(issued_at, valid_at, branch);
"""

# ------------------------------------------------------------------ forecast
def forecasts(all_w, plans):
    """hourly issue, next 24 h. all_w[i] = (cloud[288], rain[288], wind[288])."""
    hourly = []
    for i in range(NDAYS):
        c, r, w = all_w[i]
        for h in range(24):
            sl = slice(h * 12, h * 12 + 12)
            hourly.append((i, h, float(np.mean(c[sl])), float(np.sum(r[sl])), float(np.mean(w[sl]))))
    rows = []
    rng = np.random.default_rng([SEED, 5])
    fa = {}
    for i, p in enumerate(plans):
        if p.get('false_alarm'):
            fa[i] = p['false_alarm']
    N = len(hourly)
    # Last day's forecasts still cover 24 hours. The terminal weather regime is
    # the explicit forecast extrapolation beyond the observation horizon.
    hourly.extend((NDAYS,h,*hourly[N-24+h][2:]) for h in range(24))
    for n in range(N):
        i, h = hourly[n][0], hourly[n][1]
        issued = f"{day(i).isoformat()}T{h:02d}:00:00+08:00"
        for lead in range(1, 25):
            m = n + lead
            j, hh, cl, rmm, wnd = hourly[m]
            err = 4 + 1.1 * lead
            cf = int(np.clip(cl + rng.normal(0, err), 0, 100))
            if rmm > 0.2:
                prob = 92 - 1.2 * lead + rng.normal(0, 6)
                fmm = rmm * rng.uniform(0.6, 1.4)
            else:
                prob = 8 + 0.8 * lead + abs(rng.normal(0, 6)) + (cl > 60) * 15
                fmm = 0.0
            # deliberate false alarm (forecast rain, none falls)
            if j in fa and fa[j][0] <= hh < fa[j][1] and (m - n) <= 20:
                prob = 72 + rng.normal(0, 4); fmm = 2.5 + rng.uniform(0, 2)
            # 12/5 main: nothing rainy in the 6 h after an issue between 06:00 and 12:00
            if j == D(12, 5) and rmm <= 0.2:
                prob = min(prob, 15)
            rows.append((issued, f"{day(j).isoformat()}T{hh:02d}:00:00+08:00", cf, int(np.clip(prob, 0, 100)),
                         round(float(fmm), 1), round(max(0.0,float(wnd + rng.normal(0, 0.6))), 1), 'main'))
    return rows

def rain_branch_forecast(main_rows):
    """rain branch: from 12/5 08:00 forecasts say 11:00-13:00 80% rain."""
    out = []
    t0 = f"{day(D(12, 5)).isoformat()}T08:00:00+08:00"
    tend = f"{day(D(12, 5)).isoformat()}T13:00:00+08:00"
    for (iss, val, cf, prob, mm, w, br) in main_rows:
        if t0 <= iss < tend and val.startswith(day(D(12, 5)).isoformat()) and val[11:13] in ('11', '12'):
            out.append((iss, val, max(cf, 85), 80, 2.0, w, 'rain'))
    return out

# ------------------------------------------------------------------ static tables
def ts_of(m, d, hh, mm=0):
    return f"2026-{m:02d}-{d:02d}T{hh:02d}:{mm:02d}:00+08:00"

def static_tables():
    vendors = [
        ('V-JINKO', 'Jinko Solar (Malaysia) Sdn Bhd', 'pv_module', 'warranty-portal / email', 20, 48),
        ('V-HUAWEI', 'Huawei Digital Power Malaysia', 'inverter_optimizer_ess', 'service ticket / hotline', 6, 24),
        ('V-SUNBRIGHT', 'SunBright Cleaning Sdn Bhd', 'cleaning', 'whatsapp / phone', 2, 6),
        ('V-GREENCUT', 'GreenCut Landscaping', 'vegetation', 'phone', 24, 72),
        ('V-TNB', 'TNB Grid Operations', 'utility', 'grid dispatch notice', None, None),
    ]
    fields = [
        ('D-01', 'drone', 'DJI Matrice 30T', json.dumps(['rgb','thermal']), 'site-shed', 8.0, 'flight ~6 min per block; no flight in rain'),
        ('D-02', 'drone', 'DJI Matrice 30T', json.dumps(['rgb', 'thermal']), 'site-shed', 8.0, 'thermal needs POA >= 400 W/m2'),
        ('R-09', 'cleaning_robot', 'Ecoppia-class waterless robot', json.dumps(['dry_clean', 'brush']), 'row-INV-09', None,
         'one 6-string block ~13 min; RM 300 per block via SunBright'),
    ]
    assets = []
    inst = '2024-03-15'
    for inv in range(1, NI + 1):
        assets.append((f"INV-{inv:02d}", 'inverter', 'SUN2000-185KTL-H1', f"HW24{inv:04d}A7", 'V-HUAWEI', 'PLANT-01',
                       inst, '2034-03-14', json.dumps({'strings': NS, 'ac_kw': 185})))
        for p in range(1, NS + 1):
            assets.append((f"STR-{inv:02d}-{p:02d}", 'string', '22 x JKM580N-72HL4-V', None, 'V-JINKO', f"INV-{inv:02d}",
                           inst, None, json.dumps({'modules': NM, 'kwp': 12.76})))
            for m in range(1, NM + 1):
                assets.append((f"MOD-{inv:02d}-{p:02d}-{m:02d}", 'module', 'JKM580N-72HL4-V',
                               f"JK2403{inv:02d}{p:02d}{m:02d}{(inv * 7919 + p * 104729 + m * 1299709) % 9973:04d}",
                               'V-JINKO', f"STR-{inv:02d}-{p:02d}", inst, '2036-03-14',
                               json.dumps({'wp': 580, 'product_warranty_years': 12, 'power_warranty_years': 30})))
                if inv == 12:
                    assets.append((f"OPT-12-{p:02d}-{m:02d}", 'optimizer', 'SUN2000-600W-P',
                                   f"HWOP{p:02d}{m:02d}24", 'V-HUAWEI', f"MOD-12-{p:02d}-{m:02d}", '2025-06-10',
                                   '2050-06-09', json.dumps({'retrofit': True})))
    assets += [
        ('EMI-01', 'emi', 'SMA Sunny SensorBox-class EMI', 'EMI2403001', 'V-HUAWEI', 'PLANT-01', inst, '2029-03-14', '{}'),
        ('METER-01', 'meter', 'DTSU666-HW (11 kV CT/VT)', 'MT2403001', 'V-HUAWEI', 'PLANT-01', inst, '2029-03-14', '{}'),
        ('ESS-01', 'ess', 'LUNA2000 1 MWh / 500 kW', 'ES2403001', 'V-HUAWEI', 'PLANT-01', '2025-01-20', '2035-01-19',
         json.dumps({'capacity_kwh': 1000, 'power_kw': 500})),
        ('ACD-01', 'acd', 'Aux distribution board', 'AC2403001', None, 'PLANT-01', inst, None, '{}'),
        ('PLANT-01', 'plant', 'Virtual Solar Farm 2.76 MWp', None, None, None, inst, None,
         json.dumps({'lat': LAT, 'lon': LON, 'tilt_deg': 12, 'kwp_dc': round(KWP, 2), 'kw_ac': 2220,
                     'tariff_rm_per_kwh': 0.22})),
    ]
    alarms = [
        ('ALM-0909-01', 'INV-05', 'PV String Abnormal', 'PV14 current 0 A while peers normal (possible open circuit)', 'major',
         ts_of(9, 9, 10, 0), ts_of(9, 10, 11, 0), 'cleared'),
        ('ALM-0914-01', 'INV-08', 'Low Insulation Resistance', 'Low insulation resistance; morning dew suspected', 'minor',
         ts_of(9, 14, 6, 50), ts_of(9, 14, 7, 30), 'cleared'),
        ('ALM-0926-01', 'INV-06', 'Grid Overvoltage', 'Transient grid voltage excursion', 'warning',
         ts_of(9, 26, 15, 10), ts_of(9, 26, 15, 15), 'cleared'),
        ('ALM-1009-01', 'INV-01', 'Low Insulation Resistance', 'Low insulation resistance; morning dew suspected', 'minor',
         ts_of(10, 9, 6, 45), ts_of(10, 9, 7, 25), 'cleared'),
        ('ALM-1027-01', 'INV-11', 'High Internal Temperature', 'Internal temperature above derating threshold; output limited',
         'major', ts_of(10, 27, 12, 10), ts_of(10, 29, 14, 30), 'cleared'),
        ('ALM-1103-01', 'INV-10', 'Low Insulation Resistance', 'Low insulation resistance; morning dew suspected', 'minor',
         ts_of(11, 3, 6, 55), ts_of(11, 3, 7, 35), 'cleared'),
        ('ALM-1108-01', 'INV-03', 'Device Communication Interrupted', 'No data from SmartLogger for INV-03', 'major',
         ts_of(11, 8, 10, 5), ts_of(11, 8, 10, 45), 'cleared'),
    ]
    H = 'historical'
    inc = [
        ('HI-0909', ts_of(9, 9, 10, 25), ts_of(9, 10, 11, 30), 'INV-05', json.dumps(['STR-05-14']),
         'INV-05 PV14 current dropped to zero', 'PV14 current 0 A from 10:00, other 17 strings normal; alarm PV String Abnormal',
         'Burnt MC4 connector on PV14 (open circuit) found on site', 'Technician replaced connector 9/10 ~11:00; current restored',
         78.0, 120.0, 'closed', H),
        ('HI-0918', ts_of(9, 18, 11, 40), ts_of(9, 18, 14, 20), 'PLANT-01', json.dumps(['INV-01..INV-12']),
         'Whole-plant output capped at 1,500 kW', 'All 12 inverters state 513; each capped at 125 kW; available sunlight can reduce output below the cap',
         'Grid operator curtailment (dispatch notice)', 'Recorded reason only; no dispatch', 1350.0, 0.0, 'closed', H),
        ('HI-1004', ts_of(10, 4, 18, 0), ts_of(10, 6, 16, 0), 'INV-03', json.dumps([f"STR-03-{p:02d}" for p in range(1, 7)]),
         'INV-03 block PV01-06 losing output day by day', 'Peer ratio has declined over the last three dry windy days; nearby construction dust; inspection requested',
         'Drone D-01 RGB: heavy dust soiling (coverage ~75%)', 'Cleaning by SunBright/R-09 10/6 14:00, recovered to ~99%',
         62.0, 300.0, 'closed', H),
        ('HI-1015', ts_of(10, 15, 9, 30), ts_of(10, 17, 16, 0), 'INV-02', json.dumps(['STR-02-01', 'STR-02-02']),
         'INV-02 PV01-02 low every morning', 'Peer ratio ~44% only 07:40-08:50, normal rest of day; no alarm',
         'Drone D-01: shadow from grown tree line on east fence (shading, not soiling)', 'Tree trimmed 10/17 afternoon; no cleaning',
         9.0, 450.0, 'closed', H),
        ('HI-1027', ts_of(10, 27, 12, 20), ts_of(10, 29, 15, 0), 'INV-11', json.dumps(['INV-11']),
         'INV-11 over-temperature derating', 'Internal temp ~78 C at noon vs peers ~52 C; output limited to ~100 kW (peers ~130 kW)',
         'Cooling fan failure (vendor RMA)', 'Warranty ticket to Huawei; fan replaced on site 10/29 ~14:00; temp back to ~50 C',
         280.0, 0.0, 'closed', H),
        ('HI-1108', ts_of(11, 8, 10, 10), ts_of(11, 8, 10, 50), 'INV-03', json.dumps(['INV-03']),
         'INV-03 telemetry interrupted', 'All INV-03 fields NULL since 10:05; meter and other devices still reporting; communication alarm active',
         'SmartLogger RS485 hiccup; logger self-rebooted', 'Confirmed via meter balance no energy lost; no dispatch', 0.0, 0.0,
         'closed', H),
        ('HI-1121', ts_of(11, 21, 18, 0), ts_of(11, 24, 11, 30), 'INV-07', json.dumps([f"STR-07-{p:02d}" for p in range(10, 16)]),
         'INV-07 block PV10-15 mild soiling', 'Peer ratio about 95% at opening; inspection found soiling; forecast heavy rain 11/22 available for decision',
         'Soiling; 25 mm rain on 11/22 only removed ~40% of the loss (ratio 90% -> 94%)',
         'Cleaned by SunBright/R-09 11/24 10:30, recovered to ~99%. Lesson: rain alone is not reliable cleaning here',
         48.0, 300.0, 'closed', H),
    ]
    tasks = [
        ('HT-0909-1', 'HI-0909', 'site_repair', 'technician', ts_of(9, 9, 10, 40), ts_of(9, 10, 11, 0),
         json.dumps({'target': 'STR-05-14'}), 'Burnt MC4 connector replaced', 'done', H),
        ('HT-1004-1', 'HI-1004', 'drone_inspection', 'D-01', ts_of(10, 5, 10, 0), ts_of(10, 5, 10, 7),
         json.dumps({'mode': 'rgb', 'targets': [f"STR-03-{p:02d}" for p in range(1, 7)]}),
         json.dumps({'finding': 'soiling', 'coverage_pct': 75, 'note': 'construction dust'}), 'done', H),
        ('HT-1004-2', 'HI-1004', 'cleaning', 'R-09', ts_of(10, 6, 13, 45), ts_of(10, 6, 14, 0),
         json.dumps({'targets': [f"STR-03-{p:02d}" for p in range(1, 7)]}), 'Recovered to ~99% of peers', 'done', H),
        ('HT-1015-1', 'HI-1015', 'drone_inspection', 'D-01', ts_of(10, 16, 8, 0), ts_of(10, 16, 8, 6),
         json.dumps({'mode': 'rgb', 'targets': ['STR-02-01', 'STR-02-02']}),
         json.dumps({'finding': 'shading', 'source': 'tree line east fence'}), 'done', H),
        ('HT-1015-2', 'HI-1015', 'tree_trimming', 'V-GREENCUT', ts_of(10, 16, 9, 0), ts_of(10, 17, 15, 30),
         '{}', 'Trees trimmed; morning ratio back to ~100% from 10/18', 'done', H),
        ('HT-1027-1', 'HI-1027', 'site_repair', 'V-HUAWEI technician', ts_of(10, 28, 9, 0), ts_of(10, 29, 14, 0),
         json.dumps({'target': 'INV-11'}), 'Cooling fan replaced under warranty', 'done', H),
        ('HT-1121-1', 'HI-1121', 'drone_inspection', 'D-01', ts_of(11, 21, 10, 0), ts_of(11, 21, 10, 6),
         json.dumps({'mode': 'rgb', 'targets': [f"STR-07-{p:02d}" for p in range(10, 16)]}),
         json.dumps({'finding': 'soiling', 'coverage_pct': 55}), 'done', H),
        ('HT-1121-2', 'HI-1121', 'cleaning', 'R-09', ts_of(11, 24, 10, 15), ts_of(11, 24, 10, 30),
         json.dumps({'targets': [f"STR-07-{p:02d}" for p in range(10, 16)]}), 'Recovered to ~99% of peers', 'done', H),
    ]
    tickets = [
        ('HK-1027', 'HI-1027', 'V-HUAWEI', 'INV-11', ts_of(10, 27, 13, 0), 'Over-temperature derating, temp +25 C vs peers',
         json.dumps(['inverter temperature trend 10/27', 'alarm ALM-1027-01']),
         json.dumps([{'ts': ts_of(10, 27, 18, 30), 'text': 'Received. Likely cooling fan. Technician visit 10/29.', 'action': 'schedule_visit'},
                     {'ts': ts_of(10, 29, 14, 10), 'text': 'Fan replaced under warranty. Please monitor 24 h.', 'action': 'resolved'}]),
         ts_of(10, 29, 15, 0), 'closed', H),
    ]
    approvals = [
        ('HA-0909', 'HI-0909', 'Connector replacement (labour + parts)', 120.0, 'Ravi', 'Aisyah', ts_of(9, 9, 10, 45), 'approved', '', H),
        ('HA-1004', 'HI-1004', 'Block cleaning INV-03 PV01-06', 300.0, 'Ravi', 'Aisyah', ts_of(10, 6, 13, 30), 'approved',
         'Loss ~RM 14/day and rising; payback ~3 weeks', H),
        ('HA-1015', 'HI-1015', 'Tree trimming east fence', 450.0, 'Ravi', 'Aisyah', ts_of(10, 16, 8, 50), 'approved',
         'Cleaning rejected: shading confirmed', H),
        ('HA-1121a', 'HI-1121', 'Wait for forecast rain instead of cleaning', 0.0, 'Ravi', 'Aisyah', ts_of(11, 21, 18, 20), 'approved',
         'Forecast 25 mm on 11/22', H),
        ('HA-1121b', 'HI-1121', 'Block cleaning INV-07 PV10-15', 300.0, 'Ravi', 'Aisyah', ts_of(11, 24, 10, 0), 'approved',
         'Rain recovered only ~40%', H),
    ]
    return vendors, fields, assets, alarms, inc, tasks, tickets, approvals

def truth_tables():
    f = []
    def add(fid, scen, kind, targets, s, e, cause, params, br='all'):
        f.append((fid, scen, kind, json.dumps(targets), s, e, cause, json.dumps(params), br))
    iso = lambda i: day(i).isoformat()
    add('F-MAIN-SOIL', 'main', 'soiling', [f"STR-09-{p:02d}" for p in range(7, 13)], ts_of(12, 2, 0), None,
        'Dust + overnight dew bonding (dry spell 12/2-12/5)',
        {'daily_multiplier': {iso(k): v for k, v in MAIN_SOIL.items()}, 'rain_removal': 0.0,
         'note': 'shading branch: same strings, 12/5 ratio recovers 14:30-15:30 (billboard shadow moves off)'},
        'main,ess_bait,partial,rain,comm')
    add('F-SHADE-BILLBOARD', 'main', 'shading', [f"STR-09-{p:02d}" for p in range(7, 13)], ts_of(12, 2, 0), None,
        'New billboard south of row INV-09 (shading branch only)', {'cleaning_effect': 0.0}, 'shading')
    add('F-CRACK', 'main', 'micro_crack', ['MOD-12-03-14', 'OPT-12-03-14'], ts_of(11, 25, 0), None,
        'Micro-crack in module 14 of INV-12.PV03, developing hotspot',
        {'power_ratio_by_day': {iso(k): v for k, v in CRACK_R.items()}, 'power_ratio_after': 0.65,
         'temp_delta_peak_by_day': {iso(k): v for k, v in CRACK_T.items()}, 'temp_delta_peak_after': 18.0,
         'activation': 'ratio fully applies at POA >= 400 W/m2; temp delta fully at POA >= 500',
         'string_effect': '1 - (1 - r)/22'})
    add('F-H-0909', 'historical', 'open_circuit', ['STR-05-14'], ts_of(9, 9, 10), ts_of(9, 10, 11), 'Burnt MC4 connector', {})
    add('F-H-0918', 'historical', 'curtailment', ['PLANT-01'], ts_of(9, 18, 11, 30), ts_of(9, 18, 14), 'Grid dispatch', {'limit_kw': 1500})
    add('F-H-1002', 'historical', 'soiling', [f"STR-03-{p:02d}" for p in range(1, 7)], ts_of(10, 2, 0), ts_of(10, 6, 14),
        'Construction dust', {'daily_multiplier': {iso(k): v for k, v in INV03_SOIL.items()}, 'after_cleaning': 0.99})
    add('F-H-1015', 'historical', 'shading', ['STR-02-01', 'STR-02-02'], ts_of(10, 15, 7, 40), ts_of(10, 17, 15, 30),
        'Tree line grew into array shadow (mornings)', {'multiplier': 0.44, 'window': '07:40-08:50'})
    add('F-H-1027', 'historical', 'fan_failure', ['INV-11'], ts_of(10, 27, 11), ts_of(10, 29, 14),
        'Cooling fan failure', {'temp_peak_c': 80, 'derate_kw': 100})
    add('F-H-1108', 'historical', 'comm_loss', ['INV-03'], ts_of(11, 8, 10, 5), ts_of(11, 8, 10, 45), 'Logger RS485 hiccup', {})
    add('F-H-1120', 'historical', 'soiling', [f"STR-07-{p:02d}" for p in range(10, 16)], ts_of(11, 20, 0), ts_of(11, 24, 10, 30),
        'Dry spell soiling', {'peak_loss': 0.095, 'rain_11_22_removal': 0.4, 'after_cleaning': 0.99})
    add('F-COMM-BRANCH', 'main', 'comm_loss', ['INV-03'], ts_of(12, 5, 11, 20), ts_of(12, 5, 12, 0), 'Logger hiccup (comm branch only)', {}, 'comm')

    S = [f"STR-09-{p:02d}" for p in range(7, 13)]
    crack_vendor = {'ticket_reply': {'delay_h': 'scripted', 'at': ts_of(12, 4, 15, 0),
                                     'text': 'Claim accepted for MOD-12-03-14 (micro-crack, hotspot +18 C). Technician visit 12/5 14:00 to replace module.',
                                     'action': 'schedule_visit', 'visit_at': ts_of(12, 5, 14, 0)},
                    'insufficient_evidence_reply': {'delay_h': 4,
                                                    'text': 'Insufficient evidence, please provide thermal image / IV curve.'},
                    'technician': {'arrive': ts_of(12, 5, 14, 0), 'isolate': ['STR-12-03'], 'done': ts_of(12, 5, 15, 0)}}
    base = {'drone': {'flight_min': 6}, 'cleaning': {'duration_min': 13, 'cost_rm': 300}, 'vendor': crack_vendor,
            'cleaning_effect_meaning': 'per string: fraction of the soiling loss removed by cleaning (1 = full recovery, 0 = no change)',
            'thermal_result': {'targets': ['STR-12-03'], 'hotspots': [{'string_id': 'STR-12-03', 'module_idx': 14, 'delta_c': 18.2,
                                                                       'bbox': [412, 188, 470, 262], 'note': 'cell-level crack pattern visible'}]}}
    def br(name, insp, eff, extra=None):
        c = json.loads(json.dumps(base))
        c['inspection'] = insp; c['cleaning_effect'] = eff
        if extra: c.update(extra)
        return (name, json.dumps(c, ensure_ascii=False))
    branches = [
        br('main', {'targets': S, 'finding': 'soiling', 'coverage_pct': 79, 'confidence': 0.91,
                    'media': [{'media_id': 'MED-D02-1205-01', 'type': 'video'}]}, {s: 1.0 for s in S}),
        br('ess_bait', {'targets': S, 'finding': 'soiling', 'coverage_pct': 79}, {s: 1.0 for s in S},
           {'note': 'uses main data; bait = 10:30 ESS charging lowers meter export'}),
        br('partial', {'targets': S, 'finding': 'soiling', 'coverage_pct': 79},
           {s: (0.0 if s in ('STR-09-08', 'STR-09-11') else 1.0) for s in S},
           {'note': 'PV08/PV11 stubborn dirt: cleaning leaves them at ~80%'}),
        br('shading', {'targets': S, 'finding': 'shading', 'source': 'new billboard south of row', 'confidence': 0.86},
           {s: 0.0 for s in S}, {'note': 'cleaning has no effect; obs variant rows (branch=shading) on 12/5'}),
        br('rain', {'targets': S, 'finding': 'soiling', 'coverage_pct': 79}, {s: 1.0 for s in S},
           {'rain_removal': 0.0, 'note': 'obs variant rows (branch=rain) on 12/5: light rain 11:20-12:30 ~2 mm; forecast 80% from 08:00'}),
        br('comm', {'targets': S, 'finding': 'soiling', 'coverage_pct': 79}, {s: 1.0 for s in S},
           {'note': 'obs variant rows (branch=comm): INV-03 NULL 12/5 11:20-11:55'}),
    ]
    return f, branches

# ------------------------------------------------------------------ main
def main():
    os.makedirs(OUT, exist_ok=True)
    data_p = os.path.join(OUT, 'vsf_data.db'); truth_p = os.path.join(OUT, 'vsf_truth.db')
    for pth in (data_p, truth_p):
        if os.path.exists(pth): os.remove(pth)
    con = sqlite3.connect(data_p)
    con.executescript(DATA_SCHEMA)
    plans = build_plans()
    ess = build_ess(); load = build_load()
    cum = (1_000_000.0, 1_000_000.0)
    branch_offsets = {}
    ks = []
    allw = []
    ins = {
        'inverter_5min': "INSERT INTO inverter_5min VALUES (" + ",".join("?" * 48) + ")",
        'optimizer_5min': "INSERT INTO optimizer_5min VALUES (?,?,?,?,?,?,?,?,?)",
        'emi_5min': "INSERT INTO emi_5min VALUES (?,?,?,?,?,?,?,?,?,?)",
        'weather_obs': "INSERT INTO weather_obs VALUES (?,?,?,?,?,?,?,?,?)",
        'meter_5min': "INSERT INTO meter_5min VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
        'ess_5min': "INSERT INTO ess_5min VALUES (?,?,?,?,?,?,?,?,?)",
        'acd_5min': "INSERT INTO acd_5min VALUES (?,?,?,?)",
    }
    calib = []
    for i in range(NDAYS):
        p = plans[i]; d = day(i)
        nz = Noise(i)
        sunv = sun(d)
        w = weather_series(i, p)
        e = ess[i]
        ess_net = (e['p'].sum()) * 5 / 60
        target_ac = (p['target'] + load[i].sum() * 5 / 60 + ess_net) / 0.988
        lo, hi = 0.15, 2.0
        for _ in range(40):
            k = (lo + hi) / 2
            if healthy_ac_total(sunv, w, k, nz) < target_ac: lo = k
            else: hi = k
        k = (lo + hi) / 2
        ks.append(k)
        S = simulate(i, p, k, 'main', ess, load, nz)
        allw.append((S['cloud'], S['w']['rain'], S['w']['wind']))
        rows = {
            'inverter_5min': rows_inverter(i, S, nz, 'main'),
            'optimizer_5min': rows_optimizer(i, S, nz, 'main'),
            'emi_5min': rows_emi(i, S, nz, 'main'),
            'weather_obs': rows_weather(i, S, p, 'main'),
        }
        rm, re_, ra, cum_new = rows_meter_ess_acd(i, S, ess, load, nz, cum, 'main')
        rows['meter_5min'], rows['ess_5min'], rows['acd_5min'] = rm, re_, ra
        for tb, rr in rows.items():
            con.executemany(ins[tb], rr)
        # Branch lifetime registers remain on their own trajectory even after
        # the single-day weather/shading variant falls back to main physics.
        for bname, (export_delta,import_delta) in branch_offsets.items():
            if abs(export_delta)+abs(import_delta)>1e-9:
                continued=[r[:10]+(round(r[10]+export_delta,3),round(r[11]+import_delta,3),bname) for r in rm]
                con.executemany(ins['meter_5min'],continued)
        calib.append((d.isoformat(), p['kind'], round(p['target']), round(k, 4)))
        # ---- branch variants (12/5)
        if i == D(12, 5):
            for bname in ('rain', 'shading', 'comm'):
                pb = rain_branch(p) if bname == 'rain' else p
                Sb = simulate(i, pb, k, bname, ess, load, nz)
                vb = {
                    'inverter_5min': rows_inverter(i, Sb, nz, bname),
                    'optimizer_5min': rows_optimizer(i, Sb, nz, bname),
                    'emi_5min': rows_emi(i, Sb, nz, bname),
                    'weather_obs': rows_weather(i, Sb, pb, bname),
                }
                bm, be, ba, bcum = rows_meter_ess_acd(i, Sb, ess, load, nz, cum, bname)
                branch_offsets[bname]=(bcum[0]-cum_new[0],bcum[1]-cum_new[1])
                vb['meter_5min'], vb['ess_5min'], vb['acd_5min'] = bm, be, ba
                for tb, rr in vb.items():
                    base_rows = {r[:-1] for r in rows[tb]}
                    diff = [r for r in rr if r[:-1] not in base_rows]
                    con.executemany(ins[tb], diff)
        cum = cum_new
        if i % 10 == 0:
            print('day', d, p['kind'], 'k=%.3f' % k, flush=True)
    fc = forecasts(allw, plans)
    con.executemany("INSERT INTO weather_forecast VALUES (?,?,?,?,?,?,?)", fc)
    con.executemany("INSERT INTO weather_forecast VALUES (?,?,?,?,?,?,?)", rain_branch_forecast(fc))
    vendors, fields, assets, alarms, inc, tasks, tickets, approvals = static_tables()
    con.executemany("INSERT INTO vendors VALUES (?,?,?,?,?,?)", vendors)
    con.executemany("INSERT INTO field_assets VALUES (?,?,?,?,?,?,?)", fields)
    con.executemany("INSERT INTO assets VALUES (?,?,?,?,?,?,?,?,?)", assets)
    con.executemany("INSERT INTO alarms VALUES (?,?,?,?,?,?,?,?)", alarms)
    con.executemany("INSERT INTO hist_incidents VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)", inc)
    con.executemany("INSERT INTO hist_tasks VALUES (?,?,?,?,?,?,?,?,?,?)", tasks)
    con.executemany("INSERT INTO hist_tickets VALUES (?,?,?,?,?,?,?,?,?,?,?)", tickets)
    con.executemany("INSERT INTO hist_approvals VALUES (?,?,?,?,?,?,?,?,?,?)", approvals)
    con.execute("INSERT INTO clock VALUES (1, '2026-12-05T09:45:00+08:00', 1.0, 1, 'main')")
    con.executemany("INSERT INTO meta VALUES (?,?)", [
        ('spec', 'Virtual Solar Farm — Dummy Data 生成规格 v2'), ('seed', str(SEED)),
        ('interval_convention', 'Five-minute intervals labelled by end; integrals include the labelled completed interval'),
        ('range', '2026-09-01T00:00:00+08:00 .. 2026-12-07T23:55:00+08:00'), ('tz', '+08:00'),
        ('string_ref', 'Vmp 905 V / Imp 14.1 A at STC (22 x 580 W); ~850 V / 10 A at ~700 W/m2 operating point'),
        ('inverter_state', '512 grid-connected, 513 power-limited (grid curtailment), 2 standby/no irradiation (night)'),
        ('optimizer_rows', 'INV-12 only; 15-min before 2026-11-20, 5-min after; no rows when POA <= 5 W/m2 (optimizers unpowered)'),
        ('array_azimuth_deg', '0'),
        ('forecast_tail', 'Beyond final observation date: extrapolate terminal-day weather regime, still issue 24 hourly leads'),
        ('revision', 'full-dataset-audit-2026-12-03'),
        ('calibration', json.dumps(calib)),
    ])
    from historical_energy import reconcile
    reconcile(con, sys.modules[__name__])
    con.executescript(INDEX_SQL)
    con.executescript(views_sql())
    con.commit()
    con.execute("VACUUM")
    con.close()
    # ---- truth
    tc = sqlite3.connect(truth_p)
    tc.executescript(TRUTH_SCHEMA)
    faults, branches = truth_tables()
    tc.executemany("INSERT INTO faults VALUES (?,?,?,?,?,?,?,?,?)", faults)
    tc.executemany("INSERT INTO branches VALUES (?,?)", branches)
    tc.execute("INSERT INTO active_branch VALUES (1, 'main')")
    tc.execute("INSERT INTO clock VALUES (1, '2026-12-05T09:45:00+08:00', 1.0, 1)")
    tc.commit(); tc.close()
    print('done', OUT)

if __name__ == '__main__':
    main()

