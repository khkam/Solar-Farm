"""Daily reference statistics, independent of private scenario facts."""
import math
from collections import defaultdict
from datetime import datetime
from statistics import median

from .clock import TZ


def historical_baselines(rows, at):
    end = datetime.fromtimestamp(at, TZ).replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
    daily = defaultdict(lambda: defaultdict(dict))
    for row in rows:
        ts, ratio = row['ts'], row['peer_ratio']
        if end-14*86400 <= ts < end and ratio is not None and math.isfinite(ratio):
            daily[row['id']][datetime.fromtimestamp(ts, TZ).date()][ts] = ratio
    result = {}
    for sid, days in daily.items():
        values = sorted(median(samples.values()) for samples in days.values() if len(samples) >= 24)
        if len(values) >= 3:
            result[sid] = values[math.ceil(.9*len(values))-1]
    return result
