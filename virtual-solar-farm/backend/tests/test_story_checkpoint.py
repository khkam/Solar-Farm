import json
import sqlite3
from vsf_platform.service import Platform
from vsf_platform.checkpoint import save_checkpoint,restore_checkpoint


def test_story_records_and_active_isolation_survive_checkpoint(history,tmp_path):
    settings,source=history
    p=Platform(settings,source)
    report=p.call('mgr','submit_report',dict(plant_id='plant-a',date='2026-11-29',content='Observed maintenance plan.'))
    assert report['ok']
    isolation=p.call('ops','request_isolation',dict(target='INV-09.PV07',reason='repair',duration_minutes=60))['data']
    assert p.call('mgr','decide_isolation',dict(isolation_id=isolation['isolation_id'],decision='approve'))['ok']
    actions=p.scene.actions.copy()
    at=p.now();p.close()
    save_checkpoint(settings.database,tmp_path/'snapshot',expected_time=at)
    with sqlite3.connect(settings.database) as db:
        db.execute('DELETE FROM reports');db.execute('DELETE FROM isolations')
        db.execute("UPDATE meta SET value='[]' WHERE key='actions'")
    restore_checkpoint(settings.database,tmp_path/'snapshot')
    p=Platform(settings,source)
    try:
        assert len(p.call('mgr','list_reports',dict(plant_id='plant-a'))['data']['items'])==1
        assert p.scene.actions==actions
        p.advance_to(at+300)
        row=p.call('pe','get_device_realtime',dict(device_id='INV-09.PV07'))['data']
        assert row['status']=='planned_outage' and row['current_a']==0
    finally:p.close()
