"""Plant simulator: one day at a time, 1-minute steps, every quantity derived from
weather + physics + an editable list of faults and field actions. Deterministic per seed."""
import copy
import datetime as dt
import json
import math
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from .solar import sun_position, irradiance
from .weather import weather_day, rng_for

STEP_S = 60
STEPS = 86400 // STEP_S
ROOT = Path(__file__).resolve().parent.parent

# inverter_state codes (FusionSolar northbound, Table 5-1)
ST_NO_IRRADIANCE = 40960
ST_STARTING = 256
ST_GRID = 512
ST_LIMITED = 513
ST_DERATING = 514
ST_FAULT = 768
ST_DC_SWITCH_OFF = 774
ST_COMM_LOST = 45056


def parse_ts(s):
    return dt.datetime.fromisoformat(s).timestamp() if s else None


@dataclass
class DayResult:
    date: dt.date
    t0: int                      # epoch s of local midnight
    weather: dict
    poa: np.ndarray              # (T,)
    ghi: np.ndarray
    ta: np.ndarray
    tm: np.ndarray               # module back temperature
    s_v: np.ndarray              # (T,S) string voltage V
    s_i: np.ndarray              # (T,S) string current A
    soil: np.ndarray             # (T,S) fractional soiling loss (truth)
    inv_dc: np.ndarray           # (T,N) kW
    inv_ac: np.ndarray           # (T,N) kW
    inv_q: np.ndarray            # (T,N) kVar
    inv_state: np.ndarray        # (T,N) int
    inv_temp: np.ndarray         # (T,N) C
    inv_comm: np.ndarray         # (T,N) bool
    grid_v: np.ndarray           # (T,) AC line voltage at inverter terminals
    freq: np.ndarray             # (T,)
    day_cap: np.ndarray          # (T,N) kWh
    mppt_cap: np.ndarray         # (T,N,M) kWh, today only
    meter_p: np.ndarray          # (T,) kW, + export / - import (true)
    meter_exp: np.ndarray        # (T,) kWh today
    meter_imp: np.ndarray        # (T,) kWh today
    ess_p: np.ndarray            # (T,) kW, + charging
    ess_soc: np.ndarray          # (T,) 0..1
    ess_chg: np.ndarray          # (T,) kWh today
    ess_dis: np.ndarray          # (T,) kWh today
    radiant_total: np.ndarray    # (T,) MJ/m2 today
    open_idx: np.ndarray         # (N,) first running step or -1
    close_idx: np.ndarray        # (N,) step after last running step or -1
    soil_end: np.ndarray         # (S,) carried to tomorrow
    soc_end: float
    totals_before: dict          # cumulative counters at local midnight
    s_cap: np.ndarray = None     # (T,S) kWh per string, today
    tc: np.ndarray = None        # (T,) cell temperature C
    aux_kw: np.ndarray = None    # (T,) plant auxiliary load kW


class Simulator:
    def __init__(self, scenario="demo", plant_path=None, scenarios_path=None):
        self.plant = json.loads(Path(plant_path or ROOT / "config/plant.json").read_text())
        all_scn = json.loads(Path(scenarios_path or ROOT / "config/scenarios.json").read_text())
        self.scenario_name = scenario
        self.scn = copy.deepcopy(all_scn[scenario])
        self.seed = self.scn.get("seed", 1)
        self.utc_off = self.plant["station"]["utc_offset_h"]
        self.tz = dt.timezone(dt.timedelta(hours=self.utc_off))
        self.epoch = dt.date.fromisoformat(self.scn["epoch"])
        self.faults = [self._norm_fault(f) for f in self.scn["faults"]]
        self.actions = []            # field actions (cleaning) that change the physical state
        self.overrides = dict(self.scn.get("weather_overrides", {}))
        a, inv = self.plant["array"], self.plant["inverter"]
        self.N = inv["count"]
        self.SPI = a["strings_per_inverter"]
        self.S = self.N * self.SPI
        self.M = inv["mppt_count"]
        r = rng_for(self.seed, "static")
        self.mismatch = np.clip(r.normal(1.0, a["mismatch_sd"], self.S), 0.95, 1.04)
        self.inv_bias = np.clip(r.normal(1.0, 0.004, self.N), 0.99, 1.01)
        self.soil_init = r.uniform(0.004, 0.012, self.S)
        cod = dt.date.fromisoformat(self.plant["station"]["cod"])
        days_before = (self.epoch - cod).days
        kwp_inv = self.SPI * a["modules_per_string"] * self.plant["module"]["pmax_w"] / 1000
        self.base_inv_total = days_before * 3.85 * kwp_inv * r.uniform(0.97, 1.0, self.N)
        self.base_meter_exp = float(self.base_inv_total.sum() * 0.985)
        self.base_meter_imp = days_before * 26.0
        self.base_ess = (days_before * 150.0, days_before * 138.0)
        self._cache = {}

    # ---------- faults & actions ----------
    def _norm_fault(self, f):
        f = dict(f)
        f["_start"] = parse_ts(f.get("start"))
        f["_end"] = parse_ts(f.get("end"))
        return f

    def add_fault(self, f):
        f = self._norm_fault(f)
        self.faults.append(f)
        self.invalidate()
        return f

    def end_fault(self, fault_id, at_ts):
        for f in self.faults:
            if f["id"] == fault_id and (f["_end"] is None or f["_end"] > at_ts):
                f["_end"] = at_ts
                f["end"] = dt.datetime.fromtimestamp(at_ts, self.tz).isoformat()
        self.invalidate()

    def add_clean(self, inverter, strings, at_ts):
        self.actions.append({"type": "clean", "inverter": inverter, "strings": list(strings), "_t": at_ts})
        for f in self.faults:
            if f["type"] == "soiling" and f.get("inverter") == inverter and set(f.get("strings", [])) & set(strings):
                if f["_start"] <= at_ts and (f["_end"] is None or f["_end"] > at_ts):
                    f["_end"] = at_ts
                    f["end"] = dt.datetime.fromtimestamp(at_ts, self.tz).isoformat()
                    f["resolved_by"] = "clean"
        self.invalidate()

    def module_factors(self, inverter, string, ts):
        """Relative output share of each module in a string (optimizer level) and hotspot flags."""
        nmod = self.plant["array"]["modules_per_string"]
        r = rng_for(self.seed, "modules", inverter, string)
        f = np.clip(r.normal(1.0, self.plant.get("optimizers", {}).get("module_sd", 0.015), nmod), 0.94, 1.05)
        hot = np.zeros(nmod, bool)
        for x in self.faults:
            if x["type"] == "module_hotspot" and x["inverter"] == inverter and x["string"] == string \
                    and x["_start"] <= ts and (x["_end"] is None or ts < x["_end"]):
                f[x["module"] - 1] *= 1 - x["loss"]
                hot[x["module"] - 1] = True
        return f, hot

    def invalidate(self):
        self._cache.clear()

    def sidx(self, inverter, string):
        return (inverter - 1) * self.SPI + (string - 1)

    def active(self, f, t):
        """Boolean mask over t (epoch s array) where fault f is active."""
        m = t >= f["_start"]
        if f["_end"] is not None:
            m &= t < f["_end"]
        return m

    # ---------- time helpers ----------
    def local_date(self, ts):
        return dt.datetime.fromtimestamp(ts, self.tz).date()

    def midnight(self, d):
        return int(dt.datetime(d.year, d.month, d.day, tzinfo=self.tz).timestamp())

    def index(self, ts):
        d = self.local_date(ts)
        return d, int((ts - self.midnight(d)) // STEP_S)

    # ---------- the model ----------
    def day(self, d):
        if d in self._cache:
            return self._cache[d]
        if d < self.epoch:
            raise ValueError(f"{d} is before the simulation epoch {self.epoch}")
        prev = self.day(d - dt.timedelta(days=1)) if d > self.epoch else None
        res = self._simulate(d, prev)
        self._cache[d] = res
        return res

    def _simulate(self, d, prev):
        P, a, mod, inv = self.plant, self.plant["array"], self.plant["module"], self.plant["inverter"]
        st = P["station"]
        t0 = self.midnight(d)
        t = t0 + np.arange(STEPS) * STEP_S + STEP_S / 2
        h = (np.arange(STEPS) * STEP_S) / 3600.0
        iso = d.isoformat()
        wx = weather_day(self.seed, iso, STEPS, STEP_S, self.overrides.get(iso))
        zen, az = sun_position(t, st["latitude"], st["longitude"])
        ghi, poa = irradiance(zen, az, wx["clear_index"], a["tilt_deg"], a["azimuth_deg"], a["albedo"])
        r = rng_for(self.seed, "noise", iso)
        poa = poa * (1 + 0.004 * r.standard_normal(STEPS)) * (poa > 0)
        ta, ws, rain = wx["ta"], wx["ws"], wx["rain_mm_h"]
        tm = ta + poa * np.exp(mod["sapm_a"] + mod["sapm_b"] * ws)
        tc = tm + poa / 1000.0 * 3.0

        # ---- soiling (stateful across days) ----
        soil = np.empty((STEPS, self.S))
        s = (prev.soil_end.copy() if prev is not None else self.soil_init.copy())
        base_rate = a["baseline_soiling_per_day"] * STEP_S / 86400
        base_wash = a["rain_washoff_per_mm"]
        rate = np.zeros((STEPS, self.S))
        wash = np.full(self.S, base_wash)
        for f in self.faults:
            if f["type"] == "soiling":
                m = self.active(f, t)
                for k in f["strings"]:
                    j = self.sidx(f["inverter"], k)
                    rate[m, j] += f["rate_per_day"] * STEP_S / 86400
                    wash[j] = f.get("rain_washoff_per_mm", base_wash)
        cleans = {}
        for act in self.actions:
            if act["type"] == "clean" and t0 <= act["_t"] < t0 + 86400:
                k = int((act["_t"] - t0) // STEP_S)
                cleans.setdefault(k, []).extend(self.sidx(act["inverter"], x) for x in act["strings"])
        rain_mm_step = rain * STEP_S / 3600
        for k in range(STEPS):
            s += base_rate + rate[k]
            if rain_mm_step[k] > 0:
                s *= np.clip(1 - wash * rain_mm_step[k], 0, 1)
            if k in cleans:
                s[cleans[k]] = 0.002
            np.clip(s, 0, 0.7, out=s)
            soil[k] = s
        soil_end = s.copy()

        # ---- irradiance reaching each string ----
        g = poa[:, None] * (1 - soil) * self.mismatch[None, :]
        for f in self.faults:
            if f["type"] == "shading":
                m = self.active(f, t)
                h0, h1 = f["hours"]
                w = np.clip(np.minimum((h - h0) / 0.25, (h1 - h) / 0.25), 0, 1) * m
                for k in f["strings"]:
                    j = self.sidx(f["inverter"], k)
                    g[:, j] *= 1 - f["depth"] * w
            elif f["type"] == "module_hotspot":
                m = self.active(f, t)
                j = self.sidx(f["inverter"], f["string"])
                g[:, j] *= 1 - f["loss"] / a["modules_per_string"] * m
        nmod = a["modules_per_string"]
        tcs = tc[:, None]
        gl = np.maximum(g, 1.0)
        imp = mod["imp"] * g / 1000 * (1 + mod["alpha_isc"] * (tcs - 25))
        vmp_mod = mod["vmp"] * (1 + (mod["beta_voc"] - 0.0004) * (tcs - 25)) * np.clip(1 + 0.032 * np.log(gl / 1000), 0.55, 1.03)
        voc_str = nmod * mod["voc"] * (1 + mod["beta_voc"] * (tcs - 25)) * np.clip(1 + 0.025 * np.log(gl / 1000), 0.6, 1.02)
        dark = g < 3
        s_v = np.where(dark, 0.0, nmod * vmp_mod)
        s_i = np.where(dark, 0.0, imp)
        for f in self.faults:
            if f["type"] == "string_open":
                m = self.active(f, t)
                for k in f["strings"]:
                    j = self.sidx(f["inverter"], k)
                    s_i[m, j] = 0.0

        # ---- inverters ----
        rated = inv["rated_kw"]
        p_str = s_v * s_i * (1 - a["dc_wiring_loss"]) / 1000.0           # kW
        dc = p_str.reshape(STEPS, self.N, self.SPI).sum(-1)
        sun = poa > 18
        on_idx = np.argmax(sun) if sun.any() else STEPS
        off_idx = STEPS - np.argmax(sun[::-1]) if sun.any() else 0
        starting = np.zeros(STEPS, bool)
        starting[on_idx:min(on_idx + 6, STEPS)] = True
        x = dc / rated
        eta = np.clip(0.987 - 0.035 * np.exp(-x / 0.07), 0, 0.99) * self.inv_bias[None, :]
        ac_raw = dc * eta
        extra_temp = np.zeros((STEPS, self.N))
        cap = np.full((STEPS, self.N), float(rated))
        limited = np.zeros((STEPS, self.N), bool)
        tripped = np.zeros((STEPS, self.N), bool)
        dcoff = np.zeros((STEPS, self.N), bool)
        comm = np.ones((STEPS, self.N), bool)
        for f in self.faults:
            m = self.active(f, t)
            if not m.any():
                continue
            if f["type"] == "inverter_overtemp":
                n = f["inverter"] - 1
                since = np.clip((t - f["_start"]) / 1800, 0, 1)
                extra_temp[:, n] += f.get("extra_c", 20) * since * m
            elif f["type"] == "curtailment":
                per = f["cap_kw"] / self.N
                cap[m] = np.minimum(cap[m], per)
                limited[m] |= ac_raw[m] > per
            elif f["type"] == "inverter_trip":
                tripped[m, f["inverter"] - 1] = True
            elif f["type"] == "dc_switch_off":
                dcoff[m, f["inverter"] - 1] = True
            elif f["type"] == "comm_loss":
                comm[m, f["inverter"] - 1] = False
        temp = ta[:, None] + 4.5 + 21.0 * np.clip(x, 0, 1.1) + extra_temp
        temp = np.where(sun[:, None], temp, ta[:, None] + 1.5 + 0.3 * extra_temp)
        d0, d1 = inv["derate_start_c"], inv["derate_full_c"]
        derate_cap = rated * np.clip(1 - 0.55 * (temp - d0) / (d1 - d0), 0.45, 1.0)
        derating = derate_cap < np.minimum(ac_raw, cap)
        cap = np.minimum(cap, derate_cap)
        ac = np.minimum(ac_raw, cap)
        off = tripped | dcoff | ~sun[:, None] | starting[:, None]
        ac = np.where(off, 0.0, ac)
        f_scale = np.where(ac_raw > 1e-6, ac / np.maximum(ac_raw, 1e-6), 0.0)
        f_scale = np.where(off & ~(tripped | dcoff), 0.0, f_scale)
        fs = np.repeat(f_scale, self.SPI, axis=1)
        opened = np.repeat(tripped | dcoff, self.SPI, axis=1)
        s_v = np.where(opened & (s_v > 0), voc_str, s_v * (1 + 0.06 * (1 - np.clip(fs, 0, 1)) * (fs > 0)))
        s_i = np.where(opened, 0.0, s_i * np.clip(fs, 0, 1))
        p_str = s_v * s_i * (1 - a["dc_wiring_loss"]) / 1000.0
        dc = p_str.reshape(STEPS, self.N, self.SPI).sum(-1)
        state = np.full((STEPS, self.N), ST_GRID)
        state[limited & (ac >= cap - 0.5)] = ST_LIMITED
        state[derating & (ac >= cap - 0.5)] = ST_DERATING
        state[starting] = ST_STARTING
        state[~sun] = ST_NO_IRRADIANCE
        state[tripped & sun[:, None]] = ST_FAULT
        state[dcoff & sun[:, None]] = ST_DC_SWITCH_OFF
        state[~comm] = ST_COMM_LOST
        pf = inv["power_factor"]
        q = ac * math.tan(math.acos(pf))
        grid_v = inv["ac_line_v"] * (1 + 0.006 * np.sin(2 * np.pi * h / 24 + 1.2) + 0.002 * r.standard_normal(STEPS)
                                     + 0.004 * (ac.sum(1) / (rated * self.N)))
        freq = 50 + 0.015 * r.standard_normal(STEPS)
        dt_h = STEP_S / 3600
        day_cap = np.cumsum(ac * dt_h, axis=0)
        s_cap = np.cumsum(p_str * dt_h, axis=0)
        mppt_p = p_str.reshape(STEPS, self.N, self.M, self.SPI // self.M).sum(-1)
        mppt_cap = np.cumsum(mppt_p * dt_h, axis=0)
        open_idx = np.full(self.N, -1)
        close_idx = np.full(self.N, -1)
        for n in range(self.N):
            run = np.where(state[:, n] == ST_STARTING)[0]
            if run.size:
                open_idx[n] = run[0]
            if off_idx < STEPS:
                close_idx[n] = off_idx

        # ---- ESS + meter ----
        E = P["ess"]
        ess_p = np.zeros(STEPS)
        soc = np.zeros(STEPS)
        c = prev.soc_end if prev is not None else 0.4
        eff = math.sqrt(E["round_trip_eff"])
        plant_ac = ac.sum(1)
        if E["enabled"]:
            for k in range(STEPS):
                p = 0.0
                if E["charge_window_h"][0] <= h[k] < E["charge_window_h"][1] and c < E["soc_max"]:
                    p = min(E["charge_kw"], 0.2 * plant_ac[k])
                elif E["discharge_window_h"][0] <= h[k] < E["discharge_window_h"][1] and c > E["soc_min"]:
                    p = -E["discharge_kw"]
                c += (p * eff if p > 0 else p / eff) * dt_h / E["capacity_kwh"]
                c = min(max(c, 0.0), 1.0)
                ess_p[k] = p
                soc[k] = c
        aux = np.where(sun, P["aux_kw"]["day"], P["aux_kw"]["night"])
        meter_p = plant_ac * (1 - P["meter"]["loss_frac"]) - aux - ess_p
        meter_exp = np.cumsum(np.clip(meter_p, 0, None) * dt_h)
        meter_imp = np.cumsum(np.clip(-meter_p, 0, None) * dt_h)
        ess_chg = np.cumsum(np.clip(ess_p, 0, None) * dt_h)
        ess_dis = np.cumsum(np.clip(-ess_p, 0, None) * dt_h)
        radiant_total = np.cumsum(poa * STEP_S) / 1e6

        if prev is None:
            tb = {"inv": self.base_inv_total.copy(), "mppt": np.repeat(self.base_inv_total[:, None] * 1.02 / self.M, self.M, 1),
                  "meter_exp": self.base_meter_exp, "meter_imp": self.base_meter_imp,
                  "ess_chg": self.base_ess[0], "ess_dis": self.base_ess[1]}
        else:
            pt = prev.totals_before
            tb = {"inv": pt["inv"] + prev.day_cap[-1], "mppt": pt["mppt"] + prev.mppt_cap[-1],
                  "meter_exp": pt["meter_exp"] + prev.meter_exp[-1], "meter_imp": pt["meter_imp"] + prev.meter_imp[-1],
                  "ess_chg": pt["ess_chg"] + prev.ess_chg[-1], "ess_dis": pt["ess_dis"] + prev.ess_dis[-1]}

        return DayResult(d, t0, wx, poa, ghi, ta, tm, s_v, s_i, soil, dc, ac, q, state, temp, comm, grid_v, freq,
                         day_cap, mppt_cap, meter_p, meter_exp, meter_imp, ess_p, soc, ess_chg, ess_dis,
                         radiant_total, open_idx, close_idx, soil_end, c, tb, s_cap=s_cap, tc=tc, aux_kw=aux)

    # ---------- convenience ----------
    def day_energy(self, d):
        """Plant yield (sum of inverter day_cap) for a full day, kWh."""
        return float(self.day(d).day_cap[-1].sum())

    def month_energy(self, ts):
        d, k = self.index(ts)
        first = d.replace(day=1)
        tot = float(self.day(d).day_cap[k].sum())
        cur = max(first, self.epoch)
        while cur < d:
            tot += self.day_energy(cur)
            cur += dt.timedelta(days=1)
        if first < self.epoch:  # month started before the simulated window
            tot += (self.epoch - first).days * self.base_inv_total.sum() / max(1, (self.epoch - dt.date.fromisoformat(self.plant["station"]["cod"])).days)
        return tot

    def truth_at(self, ts):
        """Ground truth the API never exposes: soiling per string and active faults."""
        d, k = self.index(ts)
        day = self.day(d)
        act = [ {kk: v for kk, v in f.items() if not kk.startswith("_")} for f in self.faults
                if f["_start"] <= ts and (f["_end"] is None or ts < f["_end"])]
        return {"time": dt.datetime.fromtimestamp(ts, self.tz).isoformat(), "active_faults": act,
                "weather_regime": day.weather["regime"], "rain_mm_h": float(day.weather["rain_mm_h"][k]),
                "soiling_loss": {f"INV-{n + 1:02d}": [round(float(x), 4) for x in day.soil[k, n * self.SPI:(n + 1) * self.SPI]]
                                 for n in range(self.N)}}
