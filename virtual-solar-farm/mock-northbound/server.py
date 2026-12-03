"""Mock FusionSolar northbound API + simulator control for the Virtual Solar Farm demo.

Run:  uvicorn server:app --port 8000          (scenario via VSF_SCENARIO=demo|clean)
Auth: POST /thirdData/login returns an `xsrf-token` header; send it back as `XSRF-TOKEN`.
      Set VSF_AUTH=0 to skip auth while developing.
"""
import asyncio
import datetime as dt
import json
import os
import secrets
import time
import uuid

from fastapi import FastAPI, Header, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse

from vsf_sim.engine import Simulator
from vsf_sim import fusionsolar as fs

SCENARIO = os.environ.get("VSF_SCENARIO", "demo")
AUTH = os.environ.get("VSF_AUTH", "1") != "0"

sim = Simulator(SCENARIO)
topo = fs.Topology(sim)
TOKENS = set()
EVENTS = []          # append-only event log, streamed over SSE
ACTIONS = {}         # field tasks (drone flights, cleaning)


class Clock:
    def __init__(self, start_ts, speed=1.0):
        self.base_sim, self.base_real, self.speed, self.paused = start_ts, time.monotonic(), speed, False

    def now(self):
        if self.paused:
            return self.base_sim
        return self.base_sim + (time.monotonic() - self.base_real) * self.speed

    def set(self, speed=None, paused=None, at=None):
        cur = self.now()
        self.base_sim, self.base_real = (at if at is not None else cur), time.monotonic()
        if speed is not None:
            self.speed = float(speed)
        if paused is not None:
            self.paused = bool(paused)


clock = Clock(dt.datetime.fromisoformat(sim.scn["clock_start"]).timestamp(), float(os.environ.get("VSF_SPEED", "1")))
app = FastAPI(title="Virtual Solar Farm: mock FusionSolar northbound API", version="0.1")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"], expose_headers=["xsrf-token"])


def now_ms():
    return int(clock.now() * 1000)


def emit(kind, **data):
    EVENTS.append({"seq": len(EVENTS) + 1, "type": kind, "time": dt.datetime.fromtimestamp(clock.now(), sim.tz).isoformat(), **data})


def fail(params, code, msg):
    return fs.envelope(None, params, now_ms(), ok=False, fail_code=code, message=msg)


async def body(req: Request):
    try:
        return await req.json()
    except Exception:
        return {}


def authed(token):
    return (not AUTH) or (token in TOKENS)


def split(v):
    return [x.strip() for x in str(v or "").split(",") if x.strip()]


# ------------------------------------------------------------------ FusionSolar-shaped endpoints
@app.post("/thirdData/login")
async def login(req: Request, response: Response):
    b = await body(req)
    tok = "n-" + secrets.token_hex(24)
    TOKENS.add(tok)
    response.headers["xsrf-token"] = tok
    response.set_cookie("XSRF-TOKEN", tok)
    return fs.envelope(None, {"userName": b.get("userName")}, now_ms())


@app.post("/thirdData/getStationList")
async def station_list(req: Request, xsrf_token: str | None = Header(None)):
    b = await body(req)
    if not authed(xsrf_token):
        return fail(b, 305, "USER_MUST_RELOGIN")
    return fs.envelope(topo.station_list(), b, now_ms())


@app.post("/thirdData/stations")
async def stations(req: Request, xsrf_token: str | None = Header(None)):
    """Plant List API (replaces getStationList). Paginated."""
    b = await body(req)
    if not authed(xsrf_token):
        return fail(b, 305, "USER_MUST_RELOGIN")
    page, size = int(b.get("pageNo", 1) or 1), min(int(b.get("pageSize", 100) or 100), 100)
    rows = topo.stations()
    data = {"list": rows[(page - 1) * size: page * size], "pageNo": page, "pageSize": size,
            "total": len(rows), "pageCount": max(1, -(-len(rows) // size))}
    return fs.envelope(data, b, now_ms())


@app.post("/thirdData/getDevList")
async def dev_list(req: Request, xsrf_token: str | None = Header(None)):
    b = await body(req)
    if not authed(xsrf_token):
        return fail(b, 305, "USER_MUST_RELOGIN")
    codes = split(b.get("stationCodes"))
    data = [d for d in topo.dev_list() if d["stationCode"] in codes] if codes else topo.dev_list()
    return fs.envelope(data, b, now_ms())


@app.post("/thirdData/getStationRealKpi")
async def station_real(req: Request, xsrf_token: str | None = Header(None)):
    b = await body(req)
    if not authed(xsrf_token):
        return fail(b, 305, "USER_MUST_RELOGIN")
    codes = split(b.get("stationCodes"))
    if not codes or len(codes) > 100:
        return fail(b, 20001, "stationCodes is required, at most 100 plants")
    data = [{"stationCode": c, "dataItemMap": fs.station_items(sim, clock.now())} for c in codes if c == topo.station_code]
    return fs.envelope(data, b, now_ms())


def resolve_devices(b):
    ids, sns, dns = split(b.get("devIds")), split(b.get("sns")), split(b.get("devDn"))
    devs = ([topo.by_id.get(int(i)) for i in ids if i.isdigit()] + [topo.by_sn.get(s) for s in sns]
            + [topo.by_dn.get(x) for x in dns])
    return [d for d in devs if d]


@app.post("/thirdData/getDevRealKpi")
async def dev_real(req: Request, xsrf_token: str | None = Header(None)):
    b = await body(req)
    if not authed(xsrf_token):
        return fail(b, 305, "USER_MUST_RELOGIN")
    devs, tid = resolve_devices(b), int(b.get("devTypeId", 0) or 0)
    if not devs or len(devs) > 100:
        return fail(b, 20002, "devIds or sns required, at most 100 devices")
    if any(d["devTypeId"] != tid for d in devs):
        return fail(b, 20003, "all devices must match devTypeId")
    ts = clock.now()
    data = [{"devId": d["id"], "sn": d["esnCode"], "dataItemMap": fs.device_items(sim, topo, d, ts)} for d in devs]
    return fs.envelope(data, b, now_ms())


@app.post("/thirdData/getDevHistoryKpi")
async def dev_history(req: Request, xsrf_token: str | None = Header(None)):
    b = await body(req)
    if not authed(xsrf_token):
        return fail(b, 305, "USER_MUST_RELOGIN")
    devs, tid = resolve_devices(b), int(b.get("devTypeId", 0) or 0)
    if not devs or len(devs) > 10:
        return fail(b, 20004, "devIds or sns required, at most 10 devices")
    if any(d["devTypeId"] != tid for d in devs):
        return fail(b, 20003, "all devices must match devTypeId")
    s, e = int(b.get("startTime", 0)) / 1000, int(b.get("endTime", 0)) / 1000
    e = min(e, clock.now())
    if e <= s or e - s > 3 * 86400:
        return fail(b, 20005, "time window must be positive and at most 3 days")
    start = max(s, sim.midnight(sim.epoch))
    first = int((start + 299) // 300 * 300)
    data = []
    for d in devs:
        for t in range(first, int(e) + 1, 300):
            data.append({"devId": d["id"], "sn": d["esnCode"], "collectTime": t * 1000, "dataItemMap": fs.device_items(sim, topo, d, t)})
    return fs.envelope(data, b, now_ms())


@app.post("/thirdData/getKpiStationHour")
async def kpi_hour(req: Request, xsrf_token: str | None = Header(None)):
    b = await body(req)
    if not authed(xsrf_token):
        return fail(b, 305, "USER_MUST_RELOGIN")
    ts = int(b.get("collectTime", now_ms())) / 1000
    d = sim.local_date(min(ts, clock.now()))
    now_ = clock.now()
    rows = [r for r in fs.hourly_kpi(sim, d) if r["collectTime"] / 1000 <= now_]
    return fs.envelope(rows, b, now_ms())


@app.post("/thirdData/getKpiStationDay")
async def kpi_day(req: Request, xsrf_token: str | None = Header(None)):
    b = await body(req)
    if not authed(xsrf_token):
        return fail(b, 305, "USER_MUST_RELOGIN")
    ts = min(int(b.get("collectTime", now_ms())) / 1000, clock.now())
    d = sim.local_date(ts)
    today = sim.local_date(clock.now())
    cur, rows = max(d.replace(day=1), sim.epoch), []
    while cur.month == d.month and cur < today:
        rows.append(fs.daily_kpi(sim, cur))
        cur += dt.timedelta(days=1)
    return fs.envelope(rows, b, now_ms())


@app.post("/thirdData/getAlarmList")
async def alarm_list(req: Request, xsrf_token: str | None = Header(None)):
    b = await body(req)
    if not authed(xsrf_token):
        return fail(b, 305, "USER_MUST_RELOGIN")
    begin = int(b["beginTime"]) / 1000 if b.get("beginTime") else None
    end = int(b["endTime"]) / 1000 if b.get("endTime") else None
    rows = [{k: v for k, v in a.items() if not k.startswith("_")} for a in fs.alarms_at(sim, clock.now(), begin, end)]
    return fs.envelope(rows, b, now_ms())


# ------------------------------------------------------------------ simulator control (not part of FusionSolar)
@app.get("/sim/state")
def sim_state():
    ts = clock.now()
    d, k = sim.index(ts)
    day = sim.day(d)
    return {"scenario": sim.scenario_name, "time": dt.datetime.fromtimestamp(ts, sim.tz).isoformat(), "time_ms": int(ts * 1000),
            "speed": clock.speed, "paused": clock.paused, "plant_ac_kw": round(float(day.inv_ac[k].sum()), 1),
            "poa_w_m2": round(float(day.poa[k]), 1), "weather_regime": day.weather["regime"],
            "inverters": [{"devName": f"INV-{n + 1:02d}", "state": int(day.inv_state[k, n]), "ac_kw": round(float(day.inv_ac[k, n]), 2)} for n in range(sim.N)],
            "events_seq": len(EVENTS)}


@app.post("/sim/clock")
async def sim_clock(req: Request):
    b = await body(req)
    at = dt.datetime.fromisoformat(b["set_time"]).timestamp() if b.get("set_time") else None
    clock.set(b.get("speed"), b.get("paused"), at)
    emit("clock", speed=clock.speed, paused=clock.paused)
    return sim_state()


@app.get("/sim/faults")
def list_faults():
    return [{k: v for k, v in f.items() if not k.startswith("_")} for f in sim.faults]


@app.post("/sim/faults")
async def inject_fault(req: Request):
    """Body: {type, inverter?, strings?, start? (ISO, default now), end?, ...type params}"""
    b = await body(req)
    b.setdefault("id", "F-" + uuid.uuid4().hex[:6].upper())
    b.setdefault("start", dt.datetime.fromtimestamp(clock.now(), sim.tz).isoformat())
    b.setdefault("end", None)
    defaults = {"soiling": {"rate_per_day": 0.06, "rain_washoff_per_mm": 0.0}, "shading": {"hours": [7.5, 9.0], "depth": 0.5},
                "curtailment": {"cap_kw": 1500}, "inverter_overtemp": {"extra_c": 26}, "meter_drift": {"pct": 3}}
    for k, v in defaults.get(b["type"], {}).items():
        b.setdefault(k, v)
    f = sim.add_fault(b)
    emit("fault_injected", fault={k: v for k, v in f.items() if not k.startswith("_")})
    return {k: v for k, v in f.items() if not k.startswith("_")}


@app.post("/sim/faults/{fault_id}/end")
def end_fault(fault_id: str):
    sim.end_fault(fault_id, clock.now())
    emit("fault_ended", fault_id=fault_id)
    return {"ok": True}


@app.post("/sim/fast_forward")
async def fast_forward(req: Request):
    """Jump the clock forward, e.g. {"hours": 72} to let soiling build up."""
    b = await body(req)
    clock.set(at=clock.now() + float(b.get("hours", 1)) * 3600)
    emit("clock_jump", hours=b.get("hours", 1))
    return sim_state()


@app.get("/sim/truth")
def truth():
    """Ground truth for judging and debugging. Never hand this to the agents."""
    return sim.truth_at(clock.now())


# ---- physical-world tools for the Field Ops agent (simulated) ----
def _finding(inverter, strings, ts):
    d, k = sim.index(ts)
    day = sim.day(d)
    idx = [sim.sidx(inverter, s) for s in strings]
    soil = float(day.soil[k, idx].mean())
    act = [f for f in sim.faults if f.get("inverter") == inverter and set(f.get("strings", [])) & set(strings)
           and f["_start"] <= ts and (f["_end"] is None or ts < f["_end"])]
    types = {f["type"] for f in act}
    hot = [f for f in sim.faults if f["type"] == "module_hotspot" and f["inverter"] == inverter and f["string"] in strings
           and f["_start"] <= ts and (f["_end"] is None or ts < f["_end"])]
    if "string_open" in types:
        return {"finding": "damaged_connector", "detail": "Melted MC4 connector visible at the string junction.", "image": "connector_burnt"}
    if hot:
        h = hot[0]
        return {"finding": "hotspot", "detail": f"Thermal camera shows one module about 20 C hotter than its neighbours: PV{h['string']:02d}, module {h['module']}. Likely cracked cell.",
                "module": f"OPT-{inverter:02d}-{h['string']:02d}-{h['module']:02d}", "cracks": True, "hotspots": 1, "image": "thermal_hotspot"}
    if "shading" in types:
        return {"finding": "shading", "detail": "Shadow from a nearby pole crosses the modules in the morning.", "image": "pole_shadow"}
    if soil > 0.08:
        return {"finding": "soiling", "coverage_pct": round(min(99, soil * 380), 0), "detail": "Even dust film across the modules. No cracks, no hot spots.",
                "cracks": False, "hotspots": 0, "image": "soiling_heavy" if soil > 0.18 else "soiling_light"}
    return {"finding": "no_anomaly", "detail": "Modules look clean. No visible damage.", "image": "clean"}


@app.post("/sim/actions/drone_inspect")
async def drone_inspect(req: Request):
    b = await body(req)
    inv, strings = int(b["inverter"]), [int(x) for x in b.get("strings", range(1, sim.SPI + 1))]
    t0 = clock.now()
    task = {"id": "T-" + uuid.uuid4().hex[:5].upper(), "type": "drone_inspect", "drone": b.get("drone", "D-02"),
            "target": {"inverter": inv, "strings": strings}, "started": t0, "completes": t0 + 6 * 60,
            "result": _finding(inv, strings, t0)}
    ACTIONS[task["id"]] = task
    emit("action_started", task=_task_view(task))
    return _task_view(task)


@app.post("/sim/actions/clean")
async def clean(req: Request):
    b = await body(req)
    inv, strings = int(b["inverter"]), [int(x) for x in b["strings"]]
    t0 = clock.now()
    dur = 4 * 60 + 90 * len(strings)
    sim.add_clean(inv, strings, t0 + dur)
    task = {"id": "T-" + uuid.uuid4().hex[:5].upper(), "type": "clean", "robot": b.get("robot", f"R-{inv:02d}"),
            "work_order": b.get("work_order"), "target": {"inverter": inv, "strings": strings},
            "started": t0, "completes": t0 + dur, "result": {"cleaned": True}}
    ACTIONS[task["id"]] = task
    emit("action_started", task=_task_view(task))
    return _task_view(task)


@app.get("/sim/actions/{task_id}")
def action(task_id: str):
    return _task_view(ACTIONS[task_id])


def _task_view(t):
    done = clock.now() >= t["completes"]
    v = {k: v for k, v in t.items() if k not in ("started", "completes", "result", "_announced")}
    v.update(status="completed" if done else "in_progress",
             started=dt.datetime.fromtimestamp(t["started"], sim.tz).isoformat(),
             completes=dt.datetime.fromtimestamp(t["completes"], sim.tz).isoformat())
    if done:
        v["result"] = t["result"]
    return v


@app.get("/sim/weather_forecast")
def forecast(hours: int = 6):
    """Hourly rain probability for the next hours, from the simulated weather (slightly blurred)."""
    ts, out = clock.now(), []
    for i in range(hours):
        t = ts + i * 3600
        d, k = sim.index(t)
        day = sim.day(d)
        w = day.weather
        hr = slice(k, min(k + 60, len(w["rain_mm_h"])))
        p = 0.9 if w["rain_mm_h"][hr].max() > 2 else (0.35 if w["cloud"][hr].mean() > 0.6 else 0.08)
        out.append({"hour": dt.datetime.fromtimestamp(t, sim.tz).strftime("%Y-%m-%dT%H:00%z"), "rain_probability": p,
                    "cloud_cover": round(float(w["cloud"][hr].mean()), 2)})
    return out


# ---- the same handlers exposed as the "field system" the backend talks to ----
app.add_api_route("/field/drone_inspections", drone_inspect, methods=["POST"], tags=["field"])
app.add_api_route("/field/cleanings", clean, methods=["POST"], tags=["field"])
app.add_api_route("/field/tasks/{task_id}", action, methods=["GET"], tags=["field"])
app.add_api_route("/field/weather_forecast", forecast, methods=["GET"], tags=["field"])


@app.get("/field/assets", tags=["field"])
def assets():
    busy = {t.get("drone") or t.get("robot") for t in ACTIONS.values() if clock.now() < t["completes"]}
    out = [{"asset_id": "D-01", "type": "drone", "battery": 0.64}, {"asset_id": "D-02", "type": "drone", "battery": 0.86}]
    out += [{"asset_id": f"R-{n:02d}", "type": "cleaning_robot", "battery": 0.9} for n in range(1, sim.N + 1)]
    out += [{"asset_id": "CREW-A", "type": "crew", "battery": None}]
    for a in out:
        a["status"] = "busy" if a["asset_id"] in busy else "available"
    return out


# ---- live stream for the 3D front end ----
@app.get("/sim/events")
async def events(request: Request, since: int = 0):
    async def gen():
        seq, seen_alarms = since, set()
        while not await request.is_disconnected():
            for e in EVENTS[seq:]:
                yield f"data: {json.dumps(e)}\n\n"
            seq = len(EVENTS)
            ts = clock.now()
            for a in fs.alarms_at(sim, ts):
                key = (a["_faultId"], a["alarmId"])
                if key not in seen_alarms:
                    seen_alarms.add(key)
                    yield f"data: {json.dumps({'type': 'alarm', 'alarm': {k: v for k, v in a.items() if not k.startswith('_')}})}\n\n"
            for t in ACTIONS.values():
                if ts >= t["completes"] and not t.get("_announced"):
                    t["_announced"] = True
                    emit("action_completed", task=_task_view(t))
            d, k = sim.index(ts)
            day = sim.day(d)
            yield f"data: {json.dumps({'type': 'tick', 'time_ms': int(ts * 1000), 'plant_ac_kw': round(float(day.inv_ac[k].sum()), 1), 'poa': round(float(day.poa[k]), 1)})}\n\n"
            await asyncio.sleep(1.0)
    return StreamingResponse(gen(), media_type="text/event-stream")
