"""Write a static dataset for the scenario: 5-minute history per device, daily/hourly KPIs,
alarms, ground truth, and ready-made API responses at the story moment.

    python generate.py --scenario demo --out out/
"""
import argparse
import datetime as dt
import json
from pathlib import Path

import pandas as pd

from vsf_sim.engine import Simulator
from vsf_sim import fusionsolar as fs


def iso(ts, tz):
    return dt.datetime.fromtimestamp(ts, tz).isoformat()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--scenario", default="demo")
    ap.add_argument("--out", default="out")
    ap.add_argument("--until", default=None, help="ISO time to stop history (default: scenario story_time)")
    args = ap.parse_args()
    sim = Simulator(args.scenario)
    topo = fs.Topology(sim)
    out = Path(args.out)
    for sub in ("history", "kpi", "truth", "fixtures"):
        (out / sub).mkdir(parents=True, exist_ok=True)
    story = dt.datetime.fromisoformat(sim.scn.get("story_time", sim.scn["clock_start"])).timestamp()
    until = dt.datetime.fromisoformat(args.until).timestamp() if args.until else story
    start = sim.midnight(sim.epoch)
    times = list(range(start, int(until) + 1, 300))

    # 5-minute history per device type
    day_times = [t for t in times if 6 <= dt.datetime.fromtimestamp(t, sim.tz).hour < 20]
    for tid, name in ((fs.DEV_INVERTER, "inverter"), (fs.DEV_EMI, "emi"), (fs.DEV_METER, "meter"), (fs.DEV_ESS, "ess"),
                      (fs.DEV_ACD, "ac_distribution"), (fs.DEV_OPT, "optimizer")):
        rows = []
        for dev in [d for d in topo.devices if d["devTypeId"] == tid]:
            for t in (day_times if tid == fs.DEV_OPT else times):
                rows.append({"collectTime": t * 1000, "localTime": iso(t, sim.tz), "devId": dev["id"], "devName": dev["devName"],
                             **fs.device_items(sim, topo, dev, t)})
        df = pd.DataFrame(rows)
        if tid == fs.DEV_INVERTER:   # keep only the PV inputs that exist; unused ones are always 0
            drop = [c for c in df.columns if (c.startswith("pv") and int(c[2:].split("_")[0]) > sim.SPI) or c == "mppt_10_cap"]
            df = df.drop(columns=drop)
        df.to_csv(out / "history" / f"{name}_5min.csv.gz", index=False, compression="gzip")
        print(name, len(df), "rows")

    # plant KPIs
    days = []
    d = sim.epoch
    while sim.midnight(d) + 86400 <= until:
        days.append(d)
        d += dt.timedelta(days=1)
    pd.DataFrame([{"date": x.isoformat(), **fs.daily_kpi(sim, x)["dataItemMap"], "weather": sim.day(x).weather["regime"]} for x in days]) \
        .to_csv(out / "kpi" / "station_day.csv", index=False)
    pd.DataFrame([{"localTime": iso(r["collectTime"] / 1000, sim.tz), **r["dataItemMap"]} for x in days for r in fs.hourly_kpi(sim, x)]) \
        .to_csv(out / "kpi" / "station_hour.csv", index=False)

    # alarms (active and cleared, as of `until`)
    alarms = [{**{k: v for k, v in a.items() if not k.startswith("_")}, "raiseLocalTime": iso(a["raiseTime"] / 1000, sim.tz)}
              for a in fs.alarms_at(sim, until, include_cleared=True)]
    (out / "alarms.json").write_text(json.dumps(alarms, indent=2, ensure_ascii=False))

    # ground truth (do not give to agents)
    (out / "truth" / "faults.json").write_text(json.dumps(
        [{k: v for k, v in f.items() if not k.startswith("_")} for f in sim.faults], indent=2, ensure_ascii=False))
    srows = []
    for x in days + [sim.local_date(until)]:
        day = sim.day(x)
        k = min(13 * 60, int((until - day.t0) // 60)) if x == sim.local_date(until) else 13 * 60
        for n in range(sim.N):
            for j in range(sim.SPI):
                srows.append({"date": x.isoformat(), "time": "13:00" if k == 780 else "now", "inverter": f"INV-{n + 1:02d}",
                              "pv": j + 1, "soiling_loss": round(float(day.soil[k, n * sim.SPI + j]), 4)})
    pd.DataFrame(srows).to_csv(out / "truth" / "soiling_by_string.csv", index=False)
    pd.DataFrame([{"date": x.isoformat(), "regime": sim.day(x).weather["regime"],
                   "rain_mm": round(float(sim.day(x).weather["rain_mm_h"].sum() / 60), 1),
                   "storm": sim.day(x).weather["storm"]} for x in days]).to_csv(out / "truth" / "weather_daily.csv", index=False)

    # API fixtures at the story moment
    now_ms = int(story * 1000)
    fx = out / "fixtures"
    fx.joinpath("getStationList.json").write_text(json.dumps(fs.envelope(topo.station_list(), {}, now_ms), indent=1))
    rows = topo.stations()
    fx.joinpath("stations.json").write_text(json.dumps(fs.envelope(
        {"list": rows, "pageNo": 1, "pageSize": 100, "total": len(rows), "pageCount": 1}, {"pageNo": 1}, now_ms), indent=1))
    fx.joinpath("getDevList.json").write_text(json.dumps(fs.envelope(topo.dev_list(), {"stationCodes": topo.station_code}, now_ms), indent=1))
    fx.joinpath("getStationRealKpi.json").write_text(json.dumps(fs.envelope(
        [{"stationCode": topo.station_code, "dataItemMap": fs.station_items(sim, story)}], {"stationCodes": topo.station_code}, now_ms), indent=1))
    for tid, name in ((1, "inverters"), (10, "emi"), (17, "meter"), (41, "ess"), (60010, "ac_distribution"), (46, "optimizers_INV-12_PV03")):
        devs = [d for d in topo.devices if d["devTypeId"] == tid]
        if tid == 46:
            devs = [d for d in devs if d["devName"].startswith("OPT-12-03-")]
        data = [{"devId": d["id"], "sn": d["esnCode"], "dataItemMap": fs.device_items(sim, topo, d, story)} for d in devs]
        fx.joinpath(f"getDevRealKpi_{name}.json").write_text(json.dumps(fs.envelope(
            data, {"devIds": ",".join(str(d["id"]) for d in devs), "devTypeId": tid}, now_ms), indent=1))
    inv9 = next(d for d in topo.devices if d["devName"] == "INV-09")
    hist = [{"devId": inv9["id"], "sn": inv9["esnCode"], "collectTime": t * 1000, "dataItemMap": fs.device_items(sim, topo, inv9, t)}
            for t in range(int((story - 3 * 86400) // 300 * 300 + 300), int(story) + 1, 300)]
    fx.joinpath("getDevHistoryKpi_INV-09_3d.json").write_text(json.dumps(fs.envelope(
        hist, {"devIds": str(inv9["id"]), "devTypeId": 1, "startTime": int((story - 3 * 86400) * 1000), "endTime": now_ms}, now_ms)))
    fx.joinpath("getAlarmList.json").write_text(json.dumps(fs.envelope(
        [{k: v for k, v in a.items() if not k.startswith("_")} for a in fs.alarms_at(sim, story)], {"stationCodes": topo.station_code}, now_ms), indent=1))
    print("story moment", iso(story, sim.tz), "| days", len(days), "| alarms", len(alarms))


if __name__ == "__main__":
    main()
