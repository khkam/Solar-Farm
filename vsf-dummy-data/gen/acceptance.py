"""Observable-data acceptance rules. No truth database access."""
import datetime as dt
import math
import statistics


def daily_median(points):
    values = {ts: value for ts, value in points if value is not None and math.isfinite(value)}
    return statistics.median(values.values()) if len(values) >= 24 else None


def baseline(daily, day):
    end = dt.date.fromisoformat(day)
    start = (end - dt.timedelta(days=14)).isoformat()
    values = sorted(v for d,v in daily.items() if start <= d < day and v is not None and math.isfinite(v))
    return values[math.ceil(.9*len(values))-1] if len(values) >= 3 else None


def first_run(points, recovery=False):
    count = 0
    previous = None
    for ts, value in sorted(points):
        now = dt.datetime.fromisoformat(ts)
        good = (10 <= now.hour < 15 and value is not None and math.isfinite(value)
                and (value >= .9 if recovery else value < .85))
        if previous is not None and now-previous != dt.timedelta(minutes=5):
            count = 0
        count = count+1 if good else 0
        if count == 6:
            return ts
        previous = now
    return None


def optimizer_hit(values, interval_minutes):
    return (len(values)*interval_minutes >= 120
            and statistics.median(p for p,t in values) < .8
            and statistics.median(t for p,t in values) > 10
            and sum(p < .8 and t > 10 for p,t in values)*interval_minutes >= 120)
