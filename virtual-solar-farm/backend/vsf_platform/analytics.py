"""Fixed, pure detection rules. No database, real clock or agent-tunable settings."""
from collections import defaultdict
from datetime import datetime

from .clock import TZ


def evaluate(rows: list[dict], *, recovery=False) -> list[dict]:
    grouped = defaultdict(list)
    for row in rows:
        grouped[row['string_id']].append(row)
    hits = []
    for target, points in grouped.items():
        points = sorted(points, key=lambda r: r['ts'])[-6:]
        if len(points) != 6 or any(b['ts']-a['ts'] != 300 for a,b in zip(points,points[1:])):
            continue
        def eligible(point):
            hour = datetime.fromtimestamp(point['ts'], TZ).hour
            ratio = point.get('baseline_ratio')
            return (10 <= hour < 15 and point.get('comparable') and ratio is not None
                    and (ratio >= .9 if recovery else ratio < .85))
        if all(eligible(point) for point in points):
            hits.append(dict(rule='string_below_baseline', targets=[target], started_at=points[0]['ts'],
                             metric='baseline_ratio', value=min(p['baseline_ratio'] for p in points),
                             threshold=.9 if recovery else .85))
    return hits
