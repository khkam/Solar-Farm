import csv
import json

import pytest

from vsf_platform.clock import timestamp,iso
from vsf_platform.config import Settings
from vsf_platform.data import HistorySource


@pytest.fixture
def history(tmp_path):
    folder=tmp_path/'input'
    (folder/'history').mkdir(parents=True)
    inv=[]
    emi=[]
    for date in ['2026-11-26','2026-11-27','2026-11-28','2026-11-29']:
        start=timestamp(date+'T09:45:00+08:00')
        for i in range(40):
            ts=start+i*300
            raw=dict(collectTime=ts*1000,devName='INV-09',inverter_state=512,active_power=110,mppt_power=115.2,
                     efficiency=95.5,day_cap=100+i*110/12,total_cap=10000+i*110/12,temperature=45)
            for pv in range(1,19):
                raw[f'pv{pv}_u']=800
                raw[f'pv{pv}_i']=6.4 if date=='2026-11-29' and 7<=pv<=12 else 8
            inv.append(raw)
            emi.append(dict(collectTime=ts*1000,devName='EMI-01',radiant_line=600,radiant_total=6,temperature=30,pv_temperature=45,wind_speed=1))
    for kind,rows in [('inverter',inv),('emi',emi)]:
        with (folder/'history'/f'{kind}_5min.csv').open('w',newline='') as stream:
            writer=csv.DictWriter(stream,fieldnames=rows[0])
            writer.writeheader(); writer.writerows(rows)
    (folder/'scenario.json').write_text(json.dumps({'faults':[dict(type='soiling',targets=[f'INV-09.PV{i:02d}' for i in range(7,13)],
        start='2026-11-29T00:00:00+08:00',loss_ratio=.2)]}))
    source=HistorySource(folder,cache_dir=tmp_path/'cache')
    source.field_weather_at=lambda at:dict(ts=iso(at),condition='clear',rain_mm=0,wind_speed_m_s=1,gust_m_s=1)
    settings=Settings(database=tmp_path/'platform.sqlite',data_dir=folder,clock_start=timestamp('2026-11-29T09:45:00+08:00'),
                      paused=True,tokens={r:'test-'+r for r in ['pe','ops','mgr','human']})
    yield settings,source
    source.close()


@pytest.fixture
def platform(history):
    from vsf_platform.service import Platform
    settings,source=history
    platform=Platform(settings,source)
    yield platform
    platform.close()
