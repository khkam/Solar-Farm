# Virtual Solar Farm: mock data and mock FusionSolar API

A physics-based simulator of a 2.76 MWp plant in Selangor that answers in the shape of the
Huawei FusionSolar (SmartPVMS) northbound API. The agents talk to it exactly as they would talk
to a real plant; swap the base URL later and the same code reads real data.

```
pip install -r requirements.txt
python generate.py --scenario demo --out out          # static dataset (about 10 s)
python examples/monitor_rule.py out/history           # the wake-up rule over that history
VSF_SPEED=60 uvicorn server:app --port 8000           # live mock API, 1 real second = 1 sim minute
```

## The plant

| Item | Value |
|---|---|
| Station | `NE=51000001`, Demo Plant A (virtual), 3.03 N 101.58 E, UTC+8 |
| Modules | 580 W mono, 22 per string, fixed tilt 12 deg facing south |
| Inverters | 12 x 185 kW string inverters (`INV-01`..`INV-12`), 18 PV inputs, 9 MPPTs (2 strings each) |
| Strings | 216 (12 x 18); 4,752 modules; DC/AC 1.24 |
| Other devices | `EMI-01` weather station, `METER-01` 11 kV grid meter, `ESS-01` 1 MWh / 0.5 MW battery, `ACD-01` 400 V auxiliary AC distribution |
| Optimizers | 396 on INV-12 (one per module), named `OPT-12-<string>-<module>`, e.g. `OPT-12-03-14` |
| Tariff | 0.22 MYR/kWh (illustrative, in `config/plant.json`) |

Everything comes from a model, not random numbers: sun position, a clear-sky model with humid
equatorial haze, passing cumulus and afternoon thunderstorms, module temperature, string I-V
behaviour, inverter efficiency and derating, auxiliary load, battery schedule, and soiling that
builds up every day and washes off with rain. Typical output is 4 to 5 kWh/kWp on sunny days and
about 2 on overcast days (14-day average 4.3), which is realistic for Malaysia.

## The demo scenario (`config/scenarios.json`)

History starts 15 Nov 2026. The live clock starts **29 Nov 09:45**.

| Fault | When | What the data shows | Alarm? |
|---|---|---|---|
| `F-0105` shading, INV-02 PV1-2 | every morning 07:36-08:54 | current dips about 50% before 09:00, normal after | no |
| `F-0101` string open, INV-05 PV14 | 18 Nov 09:20-15:45 | pv14_i = 0 | yes, "Abnormal string" |
| `F-0102` curtailment 1.5 MW | 19 Nov 11:30-14:00 | inverters capped at 125 kW each, state 513 most of the window | no |
| `F-0103` comm loss, INV-03 | 22 Nov 10:05-10:40 | all values null, state 45056 | yes |
| `F-0104` fan fault, INV-11 | 24 Nov 11:00-16:30 | temperature climbs, state 514, output capped | yes, fan + temperature |
| `F-0150` hotspot, INV-12 PV03 module 14 | from 27 Nov 10:00 | string only 1.6% low (no rule fires); optimizer OPT-12-03-14 at -35% power and +18 C | no |
| **`F-0142` soiling, INV-09 PV7-12** | **from 26 Nov 06:00, dry spell** | **current ratio vs peers 0.97 → 0.91 → 0.85 → 0.80** | **no** |

The soiling incident raises no alarm, as in a real plant: only analytics can find it. With the rule in
`examples/monitor_rule.py` (string current below 85% of its own 7-day baseline for 30 min, 10:00-15:00)
the only strings that fire in 14 days are INV-05 PV14 on 18 Nov and INV-09 PV7-12 at **29 Nov 10:25**,
40 sim-minutes after the live clock starts. The shading and curtailment decoys do not fire, but an
agent that looks at raw ratios will see them and has to explain them away.

Numbers for the story, taken from the data: INV-09 PV7-12 lose about **64 kWh on 28 Nov and 86 kWh
on 29 Nov** (MYR 14-19 a day at the illustrative tariff); irradiance at detection is about 590 W/m2.

## Files written by `generate.py`

| Path | Contents |
|---|---|
| `history/inverter_5min.csv.gz` | every 5 min, 12 inverters: full `dataItemMap` (state, AC side, `pv1..pv18_u/_i`, `mppt_*_cap`, energies) |
| `history/emi_5min.csv.gz`, `meter_5min.csv.gz`, `ess_5min.csv.gz`, `ac_distribution_5min.csv.gz` | same for the other devices |
| `history/optimizer_5min.csv.gz` | 396 optimizers on INV-12, 06:00-20:00 only (about 950k rows) |
| `kpi/station_day.csv`, `kpi/station_hour.csv` | daily and hourly plant KPIs (yield, irradiation, PR, on-grid energy) |
| `alarms.json` | alarms raised in the window, active and cleared |
| `fixtures/*.json` | ready-made API responses at the story moment (29 Nov 10:30), for front-end work without a server |
| `truth/faults.json`, `truth/soiling_by_string.csv`, `truth/weather_daily.csv` | ground truth for judging. **Never give these to the agents.** |

## Live API (`server.py`)

FusionSolar-shaped (all `POST`, JSON body, response `{success, data, failCode, params, message}`):

| Endpoint | Body | Notes |
|---|---|---|
| `/thirdData/login` | `{userName, systemCode}` | returns header `xsrf-token`; send it as `XSRF-TOKEN`. `VSF_AUTH=0` disables auth |
| `/thirdData/stations` | `{pageNo, pageSize}` | Plant List API: `plantCode, plantName, plantAddress, longitude, latitude, capacity, contactPerson, contactMethod, gridConnectionDate` in `data.list` |
| `/thirdData/getStationList` | `{}` | legacy plant list, kept for compatibility |
| `/thirdData/getDevList` | `{stationCodes}` | `id, devDn, devName, devTypeId, esnCode, model, softwareVersion, invType, optimizerNumber, latitude, longitude` |
| `/thirdData/getStationRealKpi` | `{stationCodes}` | `day_power, month_power, total_power, day_income, total_income, real_health_state` |
| `/thirdData/getDevRealKpi` | `{devIds or sns or devDn, devTypeId}` | 1 inverter, 10 EMI, 17 meter, 41 ESS, 46 optimizer, 60010 AC distribution; max 100 devices of one type |
| `/thirdData/getDevHistoryKpi` | `{devIds, devTypeId, startTime, endTime}` | 5-min points, max 10 devices, max 3 days |
| `/thirdData/getKpiStationHour`, `/getKpiStationDay` | `{stationCodes, collectTime}` | |
| `/thirdData/getAlarmList` | `{stationCodes, beginTime?, endTime?}` | active alarms |

Optimizer keys (devTypeId 46, this mock's own; the northbound reference lists none): `optimizer_status` (0 offline,
1 normal, 2 faulty, 3 disconnected), `input_voltage`, `input_current`, `output_voltage`, `output_current`,
`output_power` (W), `temperature`, `day_cap` (kWh), `run_state`. AC distribution keys (60010, as documented):
`ac_voltage`, `ac_current`, `ac_frequency`, `active_power` (kW).

**Field system** (drones, robots, crews, weather): a separate surface the backend calls like a vendor fleet API.

| Endpoint | Use |
|---|---|
| `GET /field/assets` | drones, robots, crew, with status and battery |
| `POST /field/drone_inspections {inverter, strings, drone?}` | inspection; result after 6 sim-min: `soiling` / `shading` / `damaged_connector` / `hotspot` (names the module) / `no_anomaly` |
| `POST /field/cleanings {inverter, strings, work_order?}` | robot cleaning; the dust really goes away |
| `GET /field/tasks/{id}` | task status and result |
| `GET /field/weather_forecast?hours=6` | rain probability and cloud cover |

Simulator control (demo console, not part of FusionSolar):

| Endpoint | Use |
|---|---|
| `GET /sim/state`, `POST /sim/clock {speed, paused, set_time}`, `POST /sim/fast_forward {hours}` | clock for the demo |
| `GET /sim/faults`, `POST /sim/faults {type, inverter, strings, ...}`, `POST /sim/faults/{id}/end` | judges can inject a fault live |
| `POST /sim/actions/drone_inspect {inverter, strings}` → `GET /sim/actions/{id}` | Field Ops tool; result after 6 sim-min: `soiling` / `shading` / `damaged_connector` / `no_anomaly` + image key |
| `POST /sim/actions/clean {inverter, strings, work_order}` | cleaning robot; the dust really goes away and output recovers |
| `GET /sim/weather_forecast?hours=6` | rain probability, for "fly now or tomorrow" |
| `GET /sim/events` | Server-Sent Events: ticks, alarms, faults, actions, for the 3D front end |
| `GET /sim/truth` | ground truth; for the judge screen only |

Fault types you can inject: `soiling`, `shading`, `string_open`, `curtailment`, `comm_loss`,
`inverter_overtemp`, `inverter_trip`, `dc_switch_off`, `meter_drift`.

## How close to the real API

Checked against the SmartPVMS 24.2.0 Northbound API Reference: the response envelope, the
real-time plant keys, the device keys for types 1, 10, 17 and 41, the `inverter_state` codes, and
the request limits. Approximated and worth confirming against your doc version before you point
the agents at a real plant: the login flow and token header, the fields of the plant list, device
list, alarm list and hourly/daily KPI responses, and the `failCode` numbers (mock codes 20001-20005
are this server's own). The alarm ids (`SIM-xxxx`) are illustrative, not Huawei's catalogue. The meter
reports `active_power` in kW as in 24.2; set `"active_power_unit": "W"` in `config/plant.json` to
match 25.1 and later.
