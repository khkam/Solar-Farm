"""The Platform Engineer's wake-up rule, run over the generated history.

For every PV string:  ratio = string current / plant-wide median string current (same 5-min point).
Baseline = that string's median ratio over the previous 7 days (10:00-15:00).
Alarm when ratio / baseline stays below 0.85 for 30 minutes, 10:00-15:00, irradiance > 300 W/m2,
inverter grid-connected (state 512). Normalising by the string's own baseline removes fixed
mismatch; the time window keeps the morning shade on INV-02 PV1-PV2 out; the state filter keeps
curtailment and derating out. Whatever still fires is a candidate for the agent to explain.

    python examples/monitor_rule.py out/history
"""
import sys
from pathlib import Path

import pandas as pd

THRESHOLD, POINTS = 0.85, 6          # 6 x 5 min = 30 min

hist = Path(sys.argv[1] if len(sys.argv) > 1 else "out/history")
inv = pd.read_csv(hist / "inverter_5min.csv.gz")
emi = pd.read_csv(hist / "emi_5min.csv.gz")[["collectTime", "radiant_line"]]
inv = inv.merge(emi, on="collectTime")
inv["t"] = pd.to_datetime(inv["localTime"].str[:19])
inv = inv[(inv["t"].dt.hour >= 10) & (inv["t"].dt.hour < 15) & (inv["radiant_line"] > 300) & (inv["inverter_state"] == 512)]

cur = inv.melt(id_vars=["t", "devName"], value_vars=[c for c in inv.columns if c.startswith("pv") and c.endswith("_i")],
               var_name="pv", value_name="i")
cur["pv"] = cur["pv"].str.extract(r"pv(\d+)_i").astype(int)
cur["ratio"] = cur["i"] / cur.groupby("t")["i"].transform("median")
cur["date"] = cur["t"].dt.date
daily = cur.groupby(["devName", "pv", "date"])["ratio"].median().rename("day_ratio").reset_index()
daily["baseline"] = daily.groupby(["devName", "pv"])["day_ratio"].transform(lambda s: s.shift(1).rolling(7, min_periods=3).median())
cur = cur.merge(daily[["devName", "pv", "date", "baseline"]], on=["devName", "pv", "date"]).sort_values(["devName", "pv", "t"])
cur["norm"] = cur["ratio"] / cur["baseline"]
cur["low"] = cur["norm"] < THRESHOLD
cur["fire"] = cur.groupby(["devName", "pv"])["low"].transform(lambda s: s.rolling(POINTS).sum()) == POINTS

hits = cur[cur["fire"]].groupby(["devName", "pv"]).agg(first=("t", "min"), worst_vs_baseline=("norm", "min")).reset_index()
print(f"Strings below {THRESHOLD:.0%} of their own baseline for 30 min:\n", hits.round({"worst_vs_baseline": 3}).to_string(index=False))
d9 = cur[(cur["devName"] == "INV-09") & cur["pv"].between(7, 12)]
print("\nINV-09 PV7-PV12, median ratio vs peers by day:\n", d9.groupby("date")["ratio"].median().round(3).to_string())
