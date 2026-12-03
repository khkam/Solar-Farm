"""Offline acceptance check against the existing deterministic physics data.

No model/API key is used. Run from backend: python examples/verify_reference.py
"""
import json
import sys
import tempfile
import time
from collections import defaultdict, deque
from pathlib import Path
from statistics import median

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from vsf_platform.analytics import evaluate
from vsf_platform.clock import TZ, iso, timestamp
from vsf_platform.data import DataEngine, HistorySource
from vsf_platform.store import Store


def main():
    start=time.monotonic()
    Path('var').mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir='var',prefix='reference-') as folder:
        source=HistorySource()
        db=Store(Path(folder)/'reference.sqlite')
        try:
            data=DataEngine(db,source)
            data.publish_until(timestamp('2026-11-29T10:30:00+08:00'))
            windows=defaultdict(lambda:deque(maxlen=6))
            first={}
            rows=db.read('SELECT id,ts,baseline_ratio,comparable FROM string_5m WHERE baseline_ratio<0.85 AND comparable=1 ORDER BY ts,id')
            for row in rows:
                target=row['id']
                windows[target].append(dict(string_id=target,ts=row['ts'],baseline_ratio=row['baseline_ratio'],comparable=True))
                if target not in first and evaluate(list(windows[target])):
                    first[target]=iso(row['ts'])
            expected={'INV-05.PV14',*[f'INV-09.PV{i:02d}' for i in range(7,13)]}
            assert set(first)==expected,first
            assert all(first[f'INV-09.PV{i:02d}']=='2026-11-29T10:25:00+08:00' for i in range(7,13)),first
            loss=sum(data.latest('string',f'INV-09.PV{i:02d}',timestamp('2026-11-28T23:55:00+08:00'))['est_loss_today_kwh'] for i in range(7,13))
            assert 54.9<=loss<=67.1,loss
            ratios={}
            for day in range(26,30):
                lower=timestamp(f'2026-11-{day}T10:00:00+08:00')
                upper=min(timestamp(f'2026-11-{day}T14:55:00+08:00'),data.last)
                values=db.read('SELECT peer_ratio FROM string_5m WHERE id BETWEEN ? AND ? AND ts BETWEEN ? AND ? AND comparable=1',
                    ('INV-09.PV07','INV-09.PV12',lower,upper))
                ratios[str(day)]=round(median(v['peer_ratio'] for v in values),3)
            result=dict(ok=True,first_detections=first,loss_28_nov_kwh=round(loss,2),daily_peer_ratios=ratios,elapsed_seconds=round(time.monotonic()-start,2))
            Path('var/reference-verification.json').write_text(json.dumps(result,indent=2),encoding='utf-8')
            print(json.dumps(result,indent=2),flush=True)
        finally:
            source.close(); db.close()


if __name__=='__main__': main()
