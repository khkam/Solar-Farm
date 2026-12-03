"""Shape simulator output like the FusionSolar / SmartPVMS northbound API.

Verified against the SmartPVMS 24.2.0 Northbound API Reference (support.huawei.com, EDOC1100358266):
  - response envelope {success, data, failCode, params{..., currentTime}, message}
  - getStationRealKpi keys, getDevRealKpi keys per devTypeId (1, 10, 17, 41), inverter_state codes
  - limits: 100 plants / 100 devices per real-time call; history 10 devices, 3 days, 5-minute points
Approximated (field names follow common client implementations, confirm against your doc version):
  - login / token header, getStationList, getDevList, getAlarmList, getKpiStationHour/Day fields, failCodes
"""
import datetime as dt
import hashlib

import numpy as np

from .engine import STEP_S, ST_COMM_LOST

DEV_INVERTER, DEV_EMI, DEV_METER, DEV_ESS, DEV_OPT, DEV_ACD = 1, 10, 17, 41, 46, 60010


def _r(x, n=3):
    return None if x is None else round(float(x), n)


class Topology:
    def __init__(self, sim):
        self.sim = sim
        st = sim.plant["station"]
        self.station_code = st["stationCode"]
        base = 1000000033554900
        self.devices = []
        for n in range(sim.N):
            self.devices.append({"id": base + n + 1, "devName": f"INV-{n + 1:02d}", "devTypeId": DEV_INVERTER,
                                 "esnCode": f"SIMINV{n + 1:04d}{self._h(n)}", "model": sim.plant["inverter"]["model"],
                                 "index": n})
        self.devices.append({"id": base + 101, "devName": "EMI-01", "devTypeId": DEV_EMI, "esnCode": "SIMEMI0001A7", "model": "Environmental monitoring instrument (simulated)", "index": 0})
        self.devices.append({"id": base + 201, "devName": "METER-01", "devTypeId": DEV_METER, "esnCode": "SIMMTR0001B2", "model": "Grid meter, 11 kV (simulated)", "index": 0})
        if sim.plant["ess"]["enabled"]:
            self.devices.append({"id": base + 301, "devName": "ESS-01", "devTypeId": DEV_ESS, "esnCode": "SIMESS0001C9", "model": "C&I ESS 1 MWh / 0.5 MW (simulated)", "index": 0})
        acd = sim.plant.get("ac_distribution", {})
        if acd.get("enabled"):
            self.devices.append({"id": base + 401, "devName": "ACD-01", "devTypeId": DEV_ACD, "esnCode": "SIMACD0001D4", "model": "AC output power distribution, 400 V (simulated)", "index": 0})
        opt = sim.plant.get("optimizers")
        self.opt_inverter = opt["inverter"] if opt else None
        if opt:
            nmod = sim.plant["array"]["modules_per_string"]
            for st_no in range(1, sim.SPI + 1):
                for m in range(1, nmod + 1):
                    self.devices.append({"id": base + 10000 + st_no * 100 + m, "devName": f"OPT-{opt['inverter']:02d}-{st_no:02d}-{m:02d}",
                                         "devTypeId": DEV_OPT, "esnCode": f"SIMOPT{opt['inverter']:02d}{st_no:02d}{m:02d}{self._h(st_no * 100 + m)}",
                                         "model": opt["model"], "index": (opt["inverter"], st_no, m)})
        for d in self.devices:
            d["devDn"] = f"NE={51100000 + (d['id'] - base)}"
        self.by_id = {d["id"]: d for d in self.devices}
        self.by_dn = {d["devDn"]: d for d in self.devices}
        self.by_sn = {d["esnCode"]: d for d in self.devices}

    @staticmethod
    def _h(n):
        return hashlib.md5(str(n).encode()).hexdigest()[:4].upper()

    def station_list(self):
        st, p = self.sim.plant["station"], self.sim.plant
        kwp = self.sim.S * p["array"]["modules_per_string"] * p["module"]["pmax_w"] / 1000
        return [{"stationCode": st["stationCode"], "stationName": st["stationName"], "stationAddr": st["stationAddr"],
                 "capacity": round(kwp / 1000, 4), "buildState": None, "combineType": None, "aidType": 0,
                 "stationLinkman": "Demo Ops", "linkmanPho": None, "latitude": st["latitude"], "longitude": st["longitude"]}]

    def stations(self):
        """/thirdData/stations (Plant List API, paginated). Fields per the 25.x reference."""
        st, p = self.sim.plant["station"], self.sim.plant
        kwp = self.sim.S * p["array"]["modules_per_string"] * p["module"]["pmax_w"] / 1000
        return [{"plantCode": st["stationCode"], "plantName": st["stationName"], "plantAddress": st["stationAddr"],
                 "longitude": st["longitude"], "latitude": st["latitude"], "capacity": round(kwp / 1000, 4),
                 "contactPerson": "Demo Ops", "contactMethod": "ops@example.com",
                 "gridConnectionDate": f"{st['cod']}T00:00:00+08:00"}]

    def dev_list(self):
        st = self.sim.plant["station"]
        n_opt = len([d for d in self.devices if d["devTypeId"] == DEV_OPT])
        return [{"id": d["id"], "devDn": d["devDn"], "devName": d["devName"], "devTypeId": d["devTypeId"], "esnCode": d["esnCode"],
                 "stationCode": self.station_code, "model": d["model"], "softwareVersion": "V100R001C00SPC1xx (sim)",
                 "invType": d["model"] if d["devTypeId"] == DEV_INVERTER else None,
                 "optimizerNumber": (n_opt if d["devTypeId"] == DEV_INVERTER and d["index"] + 1 == self.opt_inverter else 0)
                 if d["devTypeId"] == DEV_INVERTER else None,
                 "latitude": st["latitude"], "longitude": st["longitude"]} for d in self.devices]


def _noise(*keys):
    h = hashlib.blake2b("|".join(map(str, keys)).encode(), digest_size=8).digest()
    return np.random.default_rng(int.from_bytes(h, "little"))


def inverter_items(sim, day, k, n, ms_now):
    p = sim.plant
    if not day.inv_comm[k, n]:
        keys = inverter_keys(p)
        out = {key: None for key in keys}
        out["inverter_state"] = ST_COMM_LOST
        out["run_state"] = 0
        return out
    rng = _noise(day.date, k, n)
    ac, dc = float(day.inv_ac[k, n]), float(day.inv_dc[k, n])
    v_line = float(day.grid_v[k]) * (1 + 0.0015 * rng.standard_normal())
    pf = p["inverter"]["power_factor"] if ac > 0 else 0.0
    i_ph = ac * 1000 / (np.sqrt(3) * v_line * max(pf, 1e-6)) if ac > 0 else 0.0
    out = {
        "inverter_state": int(day.inv_state[k, n]),
        "ab_u": _r(v_line * (1 + 0.001 * rng.standard_normal()), 1), "bc_u": _r(v_line * (1 + 0.001 * rng.standard_normal()), 1),
        "ca_u": _r(v_line * (1 + 0.001 * rng.standard_normal()), 1),
        "a_u": _r(v_line / np.sqrt(3), 1), "b_u": _r(v_line / np.sqrt(3) * (1 + 0.001 * rng.standard_normal()), 1),
        "c_u": _r(v_line / np.sqrt(3) * (1 + 0.001 * rng.standard_normal()), 1),
        "a_i": _r(i_ph * (1 + 0.004 * rng.standard_normal())), "b_i": _r(i_ph * (1 + 0.004 * rng.standard_normal())),
        "c_i": _r(i_ph * (1 + 0.004 * rng.standard_normal())),
        "efficiency": _r(100 * ac / dc, 2) if dc > 0.5 and ac > 0 else 0.0,
        "temperature": _r(day.inv_temp[k, n], 1),
        "power_factor": _r(pf),
        "elec_freq": _r(day.freq[k], 2),
        "active_power": _r(ac),
        "reactive_power": _r(day.inv_q[k, n]),
        "day_cap": _r(day.day_cap[k, n], 2),
        "total_cap": _r(day.totals_before["inv"][n] + day.day_cap[k, n], 2),
        "mppt_power": _r(dc),
        "mppt_total_cap": _r(day.totals_before["mppt"][n].sum() + day.mppt_cap[k, n].sum(), 2),
    }
    spi, maxpv = sim.SPI, p["inverter"]["max_pv_keys"]
    for j in range(maxpv):
        if j < spi:
            s = n * spi + j
            out[f"pv{j + 1}_u"] = _r(day.s_v[k, s] * (1 + 0.002 * rng.standard_normal()), 1)
            out[f"pv{j + 1}_i"] = _r(max(0.0, day.s_i[k, s] * (1 + 0.004 * rng.standard_normal()) + 0.01 * rng.standard_normal()) if day.s_i[k, s] > 0 else 0.0, 2)
        else:
            out[f"pv{j + 1}_u"] = 0.0
            out[f"pv{j + 1}_i"] = 0.0
    for m in range(p["inverter"]["max_mppt_keys"]):
        out[f"mppt_{m + 1}_cap"] = _r(day.totals_before["mppt"][n, m] + day.mppt_cap[k, n, m], 2) if m < sim.M else None
    oi, ci = int(day.open_idx[n]), int(day.close_idx[n])
    out["open_time"] = int((day.t0 + oi * STEP_S) * 1000) if oi >= 0 and oi <= k else None
    out["close_time"] = int((day.t0 + ci * STEP_S) * 1000) if ci >= 0 and ci <= k else None
    out["run_state"] = 1
    return out


def inverter_keys(p):
    keys = ["inverter_state", "ab_u", "bc_u", "ca_u", "a_u", "b_u", "c_u", "a_i", "b_i", "c_i", "efficiency", "temperature",
            "power_factor", "elec_freq", "active_power", "reactive_power", "day_cap", "total_cap", "mppt_power", "mppt_total_cap"]
    keys += [f"pv{j}_{x}" for j in range(1, p["inverter"]["max_pv_keys"] + 1) for x in ("u", "i")]
    keys += [f"mppt_{m}_cap" for m in range(1, p["inverter"]["max_mppt_keys"] + 1)]
    return keys + ["open_time", "close_time", "run_state"]


def emi_items(sim, day, k):
    w = day.weather
    return {"temperature": _r(day.ta[k], 1), "pv_temperature": _r(day.tm[k], 1),
            "wind_speed": _r(w["ws"][k], 1), "wind_direction": _r(w["wd"][k], 0),
            "radiant_total": _r(day.radiant_total[k], 3), "radiant_line": _r(day.poa[k], 1),
            "horiz_radiant_line": None, "horiz_radiant_total": None, "run_state": 1}


def meter_items(sim, day, k, drift=1.0):
    p = sim.plant["meter"]
    rng = _noise("m", day.date, k)
    pw = float(day.meter_p[k]) * drift
    v = p["line_v"] * (1 + 0.004 * np.sin(k / 200) + 0.001 * rng.standard_normal())
    pf = 0.995 if abs(pw) > 1 else 0.9
    i = abs(pw) * 1000 / (np.sqrt(3) * v * pf)
    unit = 1000.0 if p.get("active_power_unit", "kW") == "W" else 1.0
    q = abs(pw) * np.tan(np.arccos(pf)) * (1 if pw >= 0 else -1)
    return {"ab_u": _r(v, 1), "bc_u": _r(v * (1 + 0.001 * rng.standard_normal()), 1), "ca_u": _r(v * (1 + 0.001 * rng.standard_normal()), 1),
            "a_u": _r(v / np.sqrt(3), 1), "b_u": _r(v / np.sqrt(3), 1), "c_u": _r(v / np.sqrt(3), 1),
            "a_i": _r(i), "b_i": _r(i), "c_i": _r(i),
            "active_power": _r(pw * unit), "power_factor": _r(pf), "reactive_power": _r(q), "total_apparent_power": _r(abs(pw) / pf),
            "active_power_a": _r(pw / 3), "active_power_b": _r(pw / 3), "active_power_c": _r(pw / 3),
            "reactive_power_a": None, "reactive_power_b": None, "reactive_power_c": None,
            "active_cap": _r((day.totals_before["meter_exp"] + day.meter_exp[k]) * drift, 2),
            "reverse_active_cap": _r(day.totals_before["meter_imp"] + day.meter_imp[k], 2),
            "forward_reactive_cap": None, "reverse_reactive_cap": None, "grid_frequency": None}


def ess_items(sim, day, k):
    e = sim.plant["ess"]
    p = float(day.ess_p[k])
    return {"ch_discharge_power": _r(p * 1000, 1), "battery_soc": _r(day.ess_soc[k] * 100, 1), "battery_soh": e["soh"],
            "charge_cap": _r(day.totals_before["ess_chg"] + day.ess_chg[k], 2),
            "discharge_cap": _r(day.totals_before["ess_dis"] + day.ess_dis[k], 2), "run_state": 1}


def optimizer_items(sim, day, k, inv, st_no, m, ts):
    """Optimizer (devTypeId 46). The northbound reference lists no optimizer keys; these are this mock's own."""
    a, opt = sim.plant["array"], sim.plant["optimizers"]
    j = sim.sidx(inv, st_no)
    v_str, i_str = float(day.s_v[k, j]), float(day.s_i[k, j])
    p_str = v_str * i_str * (1 - a["dc_wiring_loss"])
    if p_str < 1 or day.poa[k] < 5:
        return {"optimizer_status": 0, "input_voltage": 0.0, "input_current": 0.0, "output_voltage": 0.0, "output_current": 0.0,
                "output_power": 0.0, "temperature": _r(day.ta[k], 1), "day_cap": _r(_opt_energy(sim, day, k, inv, st_no, m, ts), 3), "run_state": 0}
    f, hot = sim.module_factors(inv, st_no, ts)
    share = f[m - 1] / f.sum()
    p_out = p_str * share
    p_in = p_out / opt["efficiency"]
    rng = _noise("opt", day.date, k, inv, st_no, m)
    v_in = v_str / a["modules_per_string"] * (0.9 if hot[m - 1] else 1.0) * (1 + 0.004 * rng.standard_normal())
    i_out = max(i_str, 0.01)
    temp = float(day.tc[k]) + 3 + 6 * p_in / sim.plant["module"]["pmax_w"] + (19 if hot[m - 1] else 0) + 0.4 * rng.standard_normal()
    return {"optimizer_status": 1, "input_voltage": _r(v_in, 1), "input_current": _r(p_in / v_in, 2),
            "output_voltage": _r(p_out / i_out, 1), "output_current": _r(i_out, 2), "output_power": _r(p_out, 1),
            "temperature": _r(temp, 1), "day_cap": _r(_opt_energy(sim, day, k, inv, st_no, m, ts), 3), "run_state": 1}


def _opt_energy(sim, day, k, inv, st_no, m, ts):
    f, _ = sim.module_factors(inv, st_no, ts)
    return float(day.s_cap[k, sim.sidx(inv, st_no)]) * f[m - 1] / f.sum()


def acd_items(sim, day, k):
    """AC output power distribution (devTypeId 60010): plant auxiliary supply."""
    c = sim.plant["ac_distribution"]
    rng = _noise("acd", day.date, k)
    p = float(day.aux_kw[k]) * (1 + 0.05 * rng.standard_normal())
    v = c["line_v"] * (1 + 0.005 * rng.standard_normal())
    return {"ac_voltage": _r(v, 1), "ac_current": _r(p * 1000 / (3 ** 0.5 * v * c["power_factor"]), 2),
            "ac_frequency": _r(day.freq[k], 2), "active_power": _r(p, 3)}


def meter_drift(sim, ts):
    f = 1.0
    for x in sim.faults:
        if x["type"] == "meter_drift" and x["_start"] <= ts and (x["_end"] is None or ts < x["_end"]):
            f *= 1 - x.get("pct", 3) / 100
    return f


def device_items(sim, topo, dev, ts):
    d, k = sim.index(ts)
    day = sim.day(d)
    t = dev["devTypeId"]
    if t == DEV_INVERTER:
        return inverter_items(sim, day, k, dev["index"], int(ts * 1000))
    if t == DEV_EMI:
        return emi_items(sim, day, k)
    if t == DEV_METER:
        return meter_items(sim, day, k, meter_drift(sim, ts))
    if t == DEV_ESS:
        return ess_items(sim, day, k)
    if t == DEV_OPT:
        inv, st_no, m = dev["index"]
        return optimizer_items(sim, day, k, inv, st_no, m, ts)
    if t == DEV_ACD:
        return acd_items(sim, day, k)
    raise ValueError(t)


def station_items(sim, ts):
    d, k = sim.index(ts)
    day = sim.day(d)
    tariff = sim.plant["station"]["tariff_per_kwh"]
    day_power = float(day.day_cap[k].sum())
    total = float(day.totals_before["inv"].sum() + day_power)
    state = day.inv_state[k]
    health = 3
    if (state == 768).any() or (state == 774).any():
        health = 2
    if (~day.inv_comm[k]).all():
        health = 1
    if any(a["status"] == 1 and a["lev"] <= 2 for a in alarms_at(sim, ts)):
        health = 2
    return {"day_power": f"{day_power:.3f}", "month_power": f"{sim.month_energy(ts):.3f}", "total_power": f"{total:.3f}",
            "day_income": f"{day_power * tariff:.3f}", "total_income": f"{total * tariff:.3f}", "real_health_state": health}


# ---------- alarms (catalog is illustrative, not Huawei's alarm numbering) ----------
ALARM_CATALOG = {
    "string_open": [("SIM-2011", "Abnormal string", 2, "String current is zero while irradiance is present", "Check the string fuse, connectors and cables of the reported PV input.")],
    "inverter_overtemp": [("SIM-2063", "Abnormal fan", 2, "Internal cooling fan stopped or runs below rated speed", "Inspect and replace the inverter fan module."),
                          ("SIM-2064", "High internal temperature", 4, "Inverter derates output to protect itself", "Check the fan and ventilation around the inverter.")],
    "inverter_trip": [("SIM-2062", "Low insulation resistance", 1, "Insulation resistance of the PV array to ground is too low", "Check PV strings and cables for damaged insulation or water ingress.")],
    "comm_loss": [("SIM-1001", "Device communication interrupted", 2, "Data logger cannot reach the device", "Check RS485/PLC cabling and the data logger.")],
    "dc_switch_off": [("SIM-2031", "DC switch off", 3, "DC switch is in the OFF position", "Confirm whether maintenance is in progress; switch on when safe.")],
}
LEVEL_NAME = {1: "critical", 2: "major", 3: "minor", 4: "warning"}


def alarms_at(sim, ts, begin=None, end=None, include_cleared=False):
    topo_names = {n: f"INV-{n:02d}" for n in range(1, sim.N + 1)}
    st = sim.plant["station"]
    out = []
    for f in sim.faults:
        cat = ALARM_CATALOG.get(f["type"])
        if not cat or f["_start"] > ts:
            continue
        cleared = f["_end"] is not None and f["_end"] <= ts
        if cleared and not include_cleared:
            continue
        raise_ts = f["_start"]
        if f["type"] == "inverter_overtemp":
            raise_ts = f["_start"] + 1500
        if begin and raise_ts < begin or end and raise_ts > end or raise_ts > ts:
            continue
        inv = f.get("inverter")
        for i, (aid, name, lev, cause, fix) in enumerate(cat):
            item = {"stationCode": st["stationCode"], "stationName": st["stationName"],
                    "devName": topo_names.get(inv, "SmartLogger-01"), "devTypeId": 1, "esnCode": f"SIMINV{inv:04d}{Topology._h(inv - 1)}" if inv else None,
                    "alarmId": aid, "alarmName": name, "alarmCause": cause, "alarmType": 2, "causeId": 1,
                    "lev": lev, "status": 2 if cleared else 1, "raiseTime": int((raise_ts + i * 60) * 1000),
                    "repairSuggestion": fix, "_faultId": f["id"]}
            if f["type"] == "string_open":
                item["alarmCause"] += f" (PV{', PV'.join(map(str, f['strings']))})"
            out.append(item)
    return out


def hourly_kpi(sim, d):
    """getKpiStationHour-like rows for local date d (field names approximated)."""
    day = sim.day(d)
    tariff = sim.plant["station"]["tariff_per_kwh"]
    rows = []
    kwp = sim.S * sim.plant["array"]["modules_per_string"] * sim.plant["module"]["pmax_w"] / 1000
    per_h = 3600 // STEP_S
    for hh in range(24):
        sl = slice(hh * per_h, (hh + 1) * per_h)
        e = float((day.inv_ac[sl].sum() * STEP_S / 3600))
        rad = float(day.poa[sl].sum() * STEP_S / 3600 / 1000)
        rows.append({"collectTime": int((day.t0 + hh * 3600) * 1000), "stationCode": sim.plant["station"]["stationCode"],
                     "dataItemMap": {"radiation_intensity": _r(rad, 4), "theory_power": _r(rad * kwp, 3), "inverter_power": _r(e, 3),
                                     "ongrid_power": _r(float(np.clip(day.meter_p[sl], 0, None).sum() * STEP_S / 3600), 3),
                                     "power_profit": _r(e * tariff, 3)}})
    return rows


def daily_kpi(sim, d):
    day = sim.day(d)
    tariff = sim.plant["station"]["tariff_per_kwh"]
    kwp = sim.S * sim.plant["array"]["modules_per_string"] * sim.plant["module"]["pmax_w"] / 1000
    e = float(day.day_cap[-1].sum())
    rad = float(day.poa.sum() * STEP_S / 3600 / 1000)
    return {"collectTime": int(day.t0 * 1000), "stationCode": sim.plant["station"]["stationCode"],
            "dataItemMap": {"installed_capacity": _r(kwp, 3), "radiation_intensity": _r(rad, 4), "theory_power": _r(rad * kwp, 3),
                            "inverter_power": _r(e, 3), "ongrid_power": _r(float(day.meter_exp[-1]), 3),
                            "use_power": _r(float(day.meter_imp[-1]), 3), "performance_ratio": _r(100 * e / max(rad * kwp, 1e-6), 2),
                            "power_profit": _r(e * tariff, 3)}}


def envelope(data, params, now_ms, ok=True, fail_code=0, message=None):
    return {"success": ok, "data": data if ok else None, "failCode": fail_code,
            "params": {**params, "currentTime": now_ms}, "message": message}
