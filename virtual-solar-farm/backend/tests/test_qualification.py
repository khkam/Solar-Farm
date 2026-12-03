import csv
from datetime import timedelta, datetime

from vsf_platform.clock import TZ, timestamp
from vsf_platform.config import Settings
from vsf_platform.data import HistorySource
from vsf_platform.service import Platform


def test_ninety_calendar_days_bounded_queries_and_energy_pagination(tmp_path):
    folder=tmp_path/'input'/'history'; folder.mkdir(parents=True)
    rows=[]
    first=datetime(2026,8,31,10,tzinfo=TZ)
    for day in range(90):
        for i in range(6):
            at=first+timedelta(days=day,minutes=i*5)
            rows.append(dict(collectTime=int(at.timestamp())*1000,devName='INV-01',inverter_state=512,
                active_power=100,day_cap=10+i,total_cap=10000+day*15+i,pv1_u=800,pv1_i=8))
    with (folder/'inverter_5min.csv').open('w',newline='') as stream:
        writer=csv.DictWriter(stream,fieldnames=rows[0]); writer.writeheader(); writer.writerows(rows)
    source=HistorySource(folder.parent,cache_dir=tmp_path/'cache')
    settings=Settings(database=tmp_path/'state.sqlite',clock_start=int(at.timestamp()),paused=True)
    platform=Platform(settings,source)
    try:
        window=dict(start_time=first.isoformat(),end_time=at.isoformat())
        coarse=platform.call('pe','query_history',dict(ids=['INV-01'],metrics=['ac_power_kw'],interval='1d',**window))
        assert coarse['ok'] and coarse['total']==90 and coarse['truncated']
        assert len(coarse['data']['series'][0]['points'])==48
        fine=platform.call('pe','query_history',dict(ids=['INV-01'],metrics=['ac_power_kw'],interval='5m',**window))
        assert fine['error']['code']=='invalid_argument'
        page=platform.call('pe','get_energy_report',dict(plant_id='plant-a',interval='1d',**window))['data']
        assert len(page['items'])==50 and page['total']==90 and page['next_cursor']
        rest=platform.call('pe','get_energy_report',dict(plant_id='plant-a',interval='1d',cursor=page['next_cursor'],**window))['data']
        assert len(rest['items'])==40 and not rest['next_cursor']
    finally:
        platform.close(); source.close()
